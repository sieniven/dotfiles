"""Tests for the checks ported from the Claude harness's hard-rule work:
amend, secret reads, chain broadcasts, and the per-role rules in
agent_policy.py. In Codex an "ask" is a deny that names the approval command.

Run: python3 -m unittest discover -s codex/hooks/tests -v
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_guards import HOOKS, run_hook  # noqa: E402

sys.path.insert(0, HOOKS)
import agent_policy  # noqa: E402
from _common import OBSERVE_BY_DEFAULT  # noqa: E402

ENFORCE = {"CODEX_HOOKS_ENFORCE": "bash-guard,edit-guard"}


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.dir = tempfile.mkdtemp()

    def outcome(self, decision, reason):
        """None, "deny", or "ask" for a deny the user can lift with authorize.py."""
        if decision is None:
            return None
        return "ask" if "authorize.py" in reason else decision

    def bash(self, command, agent=None, enforce=True, key="agent_type"):
        e = {"HOME": self.home, "CODEX_GUARD_DIRECT_TESTS": "0", "CODEX_SSH_DEV_HOSTS": "devbox"}
        e.update(ENFORCE if enforce else {})
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.dir, "session_id": "s", "turn_id": "t"}
        if agent:
            payload.update({key: agent, "agent_id": "a1"})
        return self.outcome(*run_hook("bash_guard.py", payload, e))

    def file(self, tool, tool_input, agent=None, enforce=True):
        # The test's own directories sit under the system temp dir, so the scratch rule gets a stand-in
        # that cannot hold them: on macOS that dir resolves under /private/var/folders/.
        e = {"HOME": self.home, "CODEX_AGENT_TMP_DIRS": "/tmp/banned/,/private/tmp/banned/"}
        e.update(ENFORCE if enforce else {})
        payload = {"tool_name": tool, "tool_input": tool_input, "cwd": self.dir, "session_id": "s", "turn_id": "t"}
        if agent:
            payload.update({"agent_type": agent, "agent_id": "a1"})
        return self.outcome(*run_hook("edit_guard.py", payload, e))

    def touch(self, rel, text="x\n"):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        return path


class GlobalChecksTest(Base):
    def test_new_checks_only_observe_until_enforced(self):
        for cmd in ["git commit --amend -m x", "cat .env", "cast send 0xabc 'f()'"]:
            self.assertIsNone(self.bash(cmd, enforce=False), cmd)

    def test_amend_asks(self):
        self.assertEqual(self.bash("git commit --amend --no-edit"), "ask")
        self.assertIsNone(self.bash("git commit -m 'explain --amend'"))

    def test_secret_files_are_not_read(self):
        for cmd in ["cat .env", "grep KEY deploy/.env.prod", "bash -c 'tail wallet-keypair.json'"]:
            self.assertEqual(self.bash(cmd), "deny", cmd)
        for cmd in ["cat .env.example", "cat id_ed25519.pub", "ls .env", "source .env"]:
            self.assertIsNone(self.bash(cmd), cmd)
        self.assertIsNone(self.bash("cat .env", agent="xlayer-devnet"))

    def test_broadcasts_ask_unless_the_rpc_is_local(self):
        for cmd in ["cast send 0xabc 'f()' --rpc-url https://eth.example", "forge script script/Deploy.s.sol --broadcast",
                    "solana program deploy target/deploy/p.so", "anchor deploy --provider.cluster devnet"]:
            self.assertEqual(self.bash(cmd), "ask", cmd)
        for cmd in ["cast send 0xabc 'f()' --rpc-url http://localhost:8545", "cast call 0xabc 'f()'", "forge test",
                    "anchor deploy --provider.cluster localnet"]:
            self.assertIsNone(self.bash(cmd), cmd)
        self.assertEqual(self.bash("cast send 0xabc 'f()' --rpc-url https://eth.example", agent="sc-auditor"), "deny")


class RoleRulesTest(Base):
    def test_roles_told_not_to_push_are_denied_outright(self):
        # The root session's push is an approval request; a role on the list gets no approval path.
        self.assertEqual(self.bash("git push -u origin feat/x"), "ask")
        self.assertEqual(self.bash("git push -u origin feat/x", agent="implementer"), "deny")
        self.assertEqual(self.bash("gh pr create --title t --body b", agent="implementer"), "deny")
        self.assertIsNone(self.bash("gh pr create --title t --body b"))
        self.assertIsNone(self.bash("git commit -m x", agent="implementer"))

    def test_the_role_is_read_under_any_known_key(self):
        for key in ("agent_type", "agent_role", "agent_name", "subagent_type"):
            self.assertEqual(self.bash("git commit -m x", agent="verifier", key=key), "deny", key)

    def test_roles_told_not_to_commit_cannot(self):
        for agent in ("sc-auditor", "verifier", "trading-system-debugger", "engine-middleware-debugger"):
            self.assertEqual(self.bash("git commit -m x", agent=agent), "deny", agent)

    def test_readers_and_debuggers_may_pull_from_a_host(self):
        for agent in ("logs-reader", "trading-system-debugger", "engine-middleware-debugger"):
            self.assertIsNone(self.bash("ssh prod-1 'tail -n 500 /var/log/node.log'", agent=agent), agent)
            self.assertIsNone(self.bash("scp prod-1:/var/log/node.log ./node.log", agent=agent), agent)

    def test_host_changes_ask_from_day_one(self):
        self.assertFalse({"bash-guard:agent-host"} & OBSERVE_BY_DEFAULT)
        a = "host-isolation-implementer"
        for cmd in ["sudo reboot", "sysctl -w kernel.timer_migration=0", "grubby --update-kernel=ALL --args='isolcpus=2-5'",
                    "ssh devbox 'sudo reboot'"]:
            self.assertEqual(self.bash(cmd, agent=a, enforce=False), "ask", cmd)
        for cmd in ["sysctl -a", "grubby --info=ALL", "cat /proc/cmdline"]:
            self.assertIsNone(self.bash(cmd, agent=a, enforce=False), cmd)
        self.assertIsNone(self.bash("sysctl -w kernel.timer_migration=0"))

    def test_per_role_command_rules(self):
        self.assertEqual(self.bash("terraform apply -auto-approve", agent="infrastructure-implementer"), "ask")
        self.assertIsNone(self.bash("terraform plan", agent="infrastructure-implementer"))
        self.assertEqual(self.bash("just control mm watch", agent="strategy-deployment-implementer"), "deny")
        self.assertEqual(self.bash("just start mm", agent="strategy-deployment-implementer"), "ask")
        self.assertIsNone(self.bash("timeout 20 just logs mm", agent="strategy-deployment-implementer"))
        self.assertEqual(self.bash("polycli loadtest", agent="xlayer-devnet"), "deny")
        self.assertEqual(self.bash("docker rm -f op-geth", agent="xlayer-devnet"), "deny")
        self.assertIsNone(self.bash("docker rm -f op-geth"))

    def test_scratch_and_create_only(self):
        self.assertEqual(self.file("Write", {"file_path": "/tmp/banned/probe.rs", "content": "x"}, agent="implementer"), "ask")
        self.assertIsNone(self.file("Write", {"file_path": "/tmp/banned/probe.rs", "content": "x"}))
        existing = self.touch("src/Vault.sol")
        self.assertEqual(self.file("Write", {"file_path": existing, "content": "x"}, agent="sc-auditor"), "deny")
        patch = "*** Begin Patch\n*** Add File: %s\n+x\n*** End Patch\n" % existing
        self.assertEqual(self.file("apply_patch", {"command": patch}, agent="sc-auditor"), "deny")
        new = "*** Begin Patch\n*** Add File: test/AuditVault.t.sol\n+x\n*** End Patch\n"
        self.assertIsNone(self.file("apply_patch", {"command": new}, agent="sc-auditor"))
        self.assertIsNone(self.file("Edit", {"file_path": self.touch("strategy/signal.py"), "old_string": "x", "new_string": "y"},
                                    agent="quant-trading-researcher"))

    def test_every_named_role_exists(self):
        agents = os.path.join(os.path.dirname(HOOKS), "agents")
        for name in sorted(agent_policy.AGENTS):
            self.assertTrue(os.path.exists(os.path.join(agents, name + ".toml")), name)


if __name__ == "__main__":
    unittest.main()

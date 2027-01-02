# A new build on a host, through remote.py

How a strategy-market-maker release gets from a dev machine onto a host that
cannot fetch it, and into the running node: build, send, put in place, compare,
restart, read back. The recipes and their order are [runbooks.md](runbooks.md)'s
"A new binary"; this is the part before them and around them, run from the dev
machine.

Every read of the host is one `~/.claude/scripts/remote.py HOST 'COMMAND'`, and
every change one `remote.py --write HOST 'COMMAND'`: without `--write` the script
refuses what is not a plain read. A `just` recipe is never a plain read to it,
`status`, `dry-boot` and the compare's `control` reads included, so each of those
takes `--write` and the user's word too. `HOST` is a name in the machine's
`remote-hosts`. Which host is which, where its binaries and checkout are, and
which strategy runs there is the machine's `ssh-hosts` skill: read it first, and
correct it at the end.

## Contents

- [What is asked for, step by step](#what-is-asked-for-step-by-step)
- [Build](#build)
- [Read the host](#read-the-host)
- [Send](#send)
- [Put in place](#put-in-place)
- [Compare the live node with the document](#compare-the-live-node-with-the-document)
- [Restart](#restart)
- [Read back](#read-back)
- [Roll back](#roll-back)

## What is asked for, step by step

Each row is a permission of its own. Having one is not having the next: "add
the new binary" places a file and restarts nothing.

| Step | Changes | Needs |
| --- | --- | --- |
| build, read the host | nothing there | nothing |
| send, put in place | files on the host | the user's word for this host |
| compare | nothing; five reads of the live node | the user's word for the compare |
| `term`, then `run … --start` | pulls every order, then trades | the user naming the restart and the host |
| a symbol's switch, a document value on the host | what trades | the user naming that value |

- The guard asks at each `--write`. Keep the remote command in the Bash call, where
  the user can read what they are asked about: from a script or a tmux session
  `remote.py` refuses the flag.
- strategy-deployment's settings deny `just control`, `term` and `run` to an
  agent. The user's word for one action, on one strategy and one host, is the
  one exception, for the session they said it to and never for a subagent. A
  permission check, a hook or the user refusing the command ends it: hand it
  over as written, and do not send it another way.
- UAT before production, the whole way through to its read-back.

## Build

Build on Linux of the host's architecture, from the release's tag in a worktree
of its own, never from a branch or an edited tree:

```sh
git worktree add --detach <worktree> v<new>
cd <worktree> && cargo build --release --locked -p smm-strategy --bin node
```

It takes minutes: run it in a named tmux session with a log. Then take what the
later steps check against:

```sh
git status --short                                   # empty
sha256sum target/release/node
objdump -T target/release/node | grep -oE 'GLIBC_[0-9.]+' | sort -Vu | tail -n 1
```

The host's glibc (`ldd --version`) must be that version or later, and its
`uname -m` the build's.

## Read the host

Before anything is sent, one bounded read:

- the running node: `systemctl show <s> -p MainPID,ActiveEnterTimestamp`, and
  the `document` and `binary` lines at the head of its run, each with a sha256;
- the binaries' directory with inodes (`ls -li`): whether `node` is a link to a
  build, a hard link of one, or a file of its own;
- the checkout: `git log --oneline -1`, `git status -sb`, and `git diff` of each
  tracked file edited there;
- `df -h /`.

Find which commit each document on the host is, by comparing its sha256 with
`git show <commit>:<path> | sha256sum`. An edit no commit holds is someone's
live value: show it to the user before it is replaced.

## Send

`remote.py` carries a command and no standard input, and `git fetch` may have no
credentials on the host. So the binary and the new commits travel in the
commands themselves, as base64. On an ssh route `scp` does the same in one step.

```sh
mkdir -p <payload>/x <payload>/chunks && cp <worktree>/target/release/node <payload>/x/node-v<new>
git -C <strategy-deployment> bundle create -q <payload>/x/sd.bundle <host HEAD>..refs/remotes/origin/main
cd <payload>/x && sha256sum * > SHA256SUMS
tar -cf - * | xz -T0 -6 > ../payload.tar.xz && sha256sum ../payload.tar.xz
base64 -w0 ../payload.tar.xz | split -b 80000 -d -a 3 - ../chunks/c.
```

`remote.py` encodes the command once more, and Linux takes 128 KiB at most in
one argument. 80,000 bytes a chunk has worked; AWS documents 65,535 characters
for a session's parameter, so if a chunk is refused, split at 45,000. Each chunk
goes to a file of its own and is checked by its size, so a chunk sent again does
no harm:

```sh
send() {  # HOST CHUNK
  local n=${2##*.} want got; want=$(stat -c %s "$2")
  for try in 1 2 3; do
    got=$(~/.claude/scripts/remote.py --write "$1" "mkdir -p ~/.cache/upload && printf %s $(cat "$2") > ~/.cache/upload/c.$n && stat -c size=%s ~/.cache/upload/c.$n" | grep -oE 'size=[0-9]+')
    [ "$got" = "size=$want" ] && { echo "$n ok"; return; }
  done
  echo "$n FAIL"
}
for c in <payload>/chunks/c.*; do
  while [ "$(jobs -rp | wc -l)" -ge 5 ]; do wait -n; done
  send HOST "$c" &
done > <payload>/log.HOST; wait
grep -c ok <payload>/log.HOST; grep FAIL <payload>/log.HOST
```

Five sessions at a time sent about a hundred chunks to each of two hosts
without a failure. Go on only when every chunk is `ok`.

## Put in place

One command that refuses before it changes anything: every check comes first,
each comparing the host with what the read found, and the link comes last, so a
host is never left with the new build and the old document.

```sh
set -euo pipefail
U=~/.cache/upload; B=<binaries>; R=~/strategy-deployment; D=strategy/<s>/<document>
stop() { echo "STOP: $*"; exit 1; }
cd $U; cat c.* | base64 -d > payload.tar.xz
echo "<payload sha256>  payload.tar.xz" | sha256sum -c
mkdir -p x; xz -dc payload.tar.xz | tar -xf - -C x; (cd x; sha256sum -c SHA256SUMS)
[ ! -e $B/node-v<new> ] || stop "the build is there already"
[ $B/node -ef $B/node-v<old> ] || stop "node is not node-v<old>"
cd $R
[ "$(git branch --show-current)" = main ] || stop "not on main"
[ "$(git rev-parse HEAD)" = <host HEAD> ] || stop "HEAD moved"
[ "$(git status --porcelain --untracked-files=no)" = "<as read>" ] || stop "other edits"
[ "$(sha256sum < $D | cut -c1-12)" = <as read> ] || stop "the document was edited"
[ ! -e $D.<old> ] || stop "the backup is there already"
git bundle verify -q $U/x/sd.bundle
git fetch -q $U/x/sd.bundle refs/remotes/origin/main:refs/remotes/origin/main
[ "$(git rev-parse origin/main)" = <new main> ] || stop "wrong commit"
git merge-base --is-ancestor HEAD origin/main || stop "not a fast-forward"
for f in $(git diff --name-only HEAD); do
  [ "$f" = $D ] || git diff --quiet HEAD origin/main -- "$f" || stop "$f is edited here and changed there"
done
for f in $(git diff --name-only --no-renames --diff-filter=A HEAD origin/main); do
  [ ! -e "$f" ] || stop "$f is in the way"
done

cp -p $D $D.<old>; git restore --source=HEAD --staged --worktree -- $D
git merge --ff-only origin/main | tail -n 1
install -m 755 $U/x/node-v<new> $B/node-v<new>
ln -s node-v<new> $B/node.new && mv -T $B/node.new $B/node
rm -r $U; echo DONE
```

- This is for a host whose `NODE_BIN` names `node`, which the `binary` line of
  the launch summary shows. The link is then what the next launch runs, in place
  of the runbook's edit of the `.env`. Where `node` is the only name of the old
  build, give it one first: `ln $B/node $B/node-v<old>`.
- The link is made under another name and moved over `node`, so `node` is never
  missing. Never copy a build over the file a node runs: the running node keeps
  its own file whatever `node` names, and `just term` checks that file, so it
  still stops the node.
- A file `edited here and changed there` is a second edit the merge would refuse:
  settle it as the document's own, then send the command again.
- A file `in the way` is one the new commits bring: compare the two, back it up
  and move it, then send the command again.
- The restore is only for an edit the read explained. The backup beside the
  document is the rollback's.

Nothing restarted. From here until the restart the host holds a pair that is not
what runs, so say so in `ssh-hosts`. Then check, all still without a restart:

| Read | Pass |
| --- | --- |
| `sha256sum` through `node`, `git log --oneline -1`, `git status -sb` | the new build, the new commit, no tracked edit |
| `systemctl show <s> -p MainPID` | the same pid |
| `just dry-boot <s> <document>`, every document of the host | exit 0 |
| `just store-migrate-dry <s> <document>`, where no node runs on the store | nothing to carry |

A dry boot opens neither the store nor `mm.state`, so it says nothing of them.

## Compare the live node with the document

Always, before every redeployment and before anything is stopped: a restart
drops what was set over the control server, and nothing warns of it. The result
goes to the user, and `term` waits for their answer to each difference. If a
reply cannot be read or `live_diff.py` exits 2, stop there and say so. Four
replies and the kill switches in one session, each packed so the terminal cannot
wrap or cut it, `<port>` the document's `node.metrics.exporter`. They are set
against `document.yaml` and `quote-wide.json`, the files the next launch will
read:

- new configuration: `git show origin/main:strategy/<s>/<document>`, and
  `quote-wide.json` beside it;
- a plain restart: the files on the host, whose checkout may be behind or hold
  an edit of its own;
- a rollback: the host's `$D.<old>`, and its `quote-wide.json`.

```sh
host_file() {  # HOST PATH, under ~/strategy-deployment
  ~/.claude/scripts/remote.py "$1" "echo \"@@\$(gzip -c ~/strategy-deployment/$2 | base64 -w0)@@\"" | tr -d '\r\n' | grep -oP '@@\K[A-Za-z0-9+/=]+(?=@@)' | base64 -d | gunzip
}
host_file HOST strategy/<s>/<document> > <dir>/document.yaml
~/.claude/scripts/remote.py --write HOST 'cd ~/strategy-deployment; for m in config status quote_wide positions; do echo "@@$m"; just control <s> strategy $m | gzip -c | base64 -w0; echo; done; echo "@@kill"; curl -fsS --max-time 5 127.0.0.1:<port>/metrics | grep ^pgd_risk_kill_switch | gzip -c | base64 -w0; echo; echo "@@end"' > <dir>/before.raw
~/.claude/skills/strategy-deployment/scripts/live_diff.py <dir>/before.raw <dir>/document.yaml --quote-wide <dir>/quote-wide.json
```

All of it reads. A `tripped` line is a kill switch that is on, which `status`
does not show: find out who tripped it and why before anything else.
`live_diff.py` sees the symbols alone, so read beside it what changed between
the document the node booted on, the commit its sha256 named, and the new one.
That shows an `engine:` or `node:` change, and which `unstated` line is a key
the document dropped rather than a default:

```sh
git -C <strategy-deployment> show <booted commit>:strategy/<s>/<document> | diff - <dir>/document.yaml
```

`live_diff.py` knows strategy-market-maker's replies. For another strategy make
the same compare by hand: its own read methods, and that `diff`. Where the
node is already down, nothing live is left to read: compare the document it last
booted on, and ask what had been set since.

| Set live | After a restart |
| --- | --- |
| a symbol's switch, `set_active` | as `active_at_boot` says, on where the document leaves it out |
| a pricing, ladder, requote, guards or obligation section | the document's |
| the wide override | off |
| the kill switch, `just control <s> trip` | as each instrument's `risk.kill_switch` says, off where it is left out: with `--start` the node trades again, unless a bound it is still past trips it at launch |
| a raise of the day's loss limit, `raise_drawdown` | kept, until the symbol's day ends |
| the day's start, end and low | kept: a loss stop is cleared only by a document with a higher limit |
| quote-wide windows, `set_quote_wide` | kept as live, whatever `quote-wide.json` says; dropped where the node has no state file |

The last three are in `mm.state`, so a host reboot, `store-reinit` or
`state-reinit` loses them too.

For each line `live_diff.py` prints, the user says which side is right. A live
value to keep goes into the document, by a pull request or, where the user says
so, on the host alone; then name the file in the report, since the next
fast-forward that touches it is refused. A `switch` line on a symbol that should
trade is the easy one to miss: the node comes back `Running` and healthy, and
quotes nothing.

## Restart

Only after the compare, with each difference answered, and made again if
anything was set or changed since: the sha256 of the host's document is still
`document.yaml`'s. Then, whether the store has to be carried,
while the node is still up: it does where the two builds pin another
engine-middleware or the diff above reaches `engine:`'s instruments, accounts,
assets or `order_slots`, or the sources. Then the restart is three commands,
`term`, `store-migrate-dry`, and what that says, as in
[runbooks.md](runbooks.md#a-changed-document).

Where neither moved, keep `before.raw` and, with the restart asked for:

```sh
~/.claude/scripts/remote.py --write HOST 'cd ~/strategy-deployment && date -u +%T && just term <s> && just run <s> <document> --start; echo "exit $?"; date -u +%T'
```

- `term` cancels every order on its way out, the same drain as the runbook's
  `just stop`, which is not needed first. A node whose exporter nothing scrapes
  waits `linger_ms` more, 15 s by default.
- `term` waits up to 90 s and `remote.py` cuts a command on SSM at 120 s. When
  the session ends without `exit`, read `just service <s>` before sending
  anything again. The service outlives the session.
- `--start` is the second key to live trading: it is the user's to give. Without
  it the node waits at `Ready` for `just start`.
- Carry over what the last launch was given: the flags and any `RUST_LOG` are in
  `systemctl show <s> -p ExecStart`.
- `state-reinit` is in the repository's README at every binary change, and it
  drops the day's start, the raise and the live windows. Where both tags have
  the same `FRAME_VERSION` in strategy-market-maker's
  `crates/strategy/src/persist/mod.rs`, the new build opens the file as it is:
  tell the user that, and let them choose. The node does not boot on a file of
  another layout, one with a torn schedule slot, or one holding windows of a
  symbol the document dropped, and its error names the remedy.

## Read back

Take the same capture again as `after.raw`, with `just status <s>`, and the
run's log without its debug lines.

| Check | Pass |
| --- | --- |
| `just status` | the new `strategy_version`, `Running`, `dry_run` as meant, every source `Up` |
| the launch summary | the new build's sha256 and the document's |
| the stop | `Stopping -> Ready open_orders=0`, `engine stopped cleanly` |
| `live_diff.py` on `after.raw` | nothing but `kept`, and the defaults and windows already explained |
| each symbol's `active`, `dark_reason`, `blocked_by` | on where it should be, neither reason |
| `day_low`, `day_allowance`, `drawdown_limit` | as in `before.raw`, the low no higher |
| `positions` | each leg told, and the legs of a hedged symbol opposite |
| `just check-node <s>`, under `!dedicated` | the cores are isolated |

- Open orders build over a minute or two while a symbol reads `warming_up`:
  compare with `before.raw` after that, not at once.
- `exposure: 0` is the two venues' legs summed. Say "hedged", and "flat" only
  where each leg is zero.
- `the trade store could not be asked`: each source asks the store twice for
  the fills it missed while down, the second time 10 s later for those the store
  had not taken yet. With `the trade store answered` before it, only a fill of
  the last seconds could be unbooked; with none, any fill in the gap. The
  position is the venue's figure either way: compare each leg with the
  `positions` in `before.raw`.
- A symbol that goes dark and back repeatedly is compared with its rate in the
  old build's rotated logs before the new build is blamed.

Then correct `ssh-hosts`: build, document, commit, start time, and anything set
on the host alone. Keep the old build and the document's backup.

## Roll back

The pair goes back together, since a build may refuse the other's keys: move a
link to `node-v<old>` over `node` as above, put `$D.<old>` back over the
document, dry-boot, then the restart. It is a restart like any other: the
compare comes first, and the user asks for it. An older build may not know all
that `mm.state` now holds, a day's end or a raise say, and then runs the day
without it: read the release notes between the two in strategy-market-maker's
`docs/OPERATIONS.md`. The store is as in
[runbooks.md](runbooks.md#rolling-back).

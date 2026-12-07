Investigate this incident.

**System:** an engine-middleware rehearsal node, instance `mm-demo-1`, one instrument, quoting. Document setting of note: `engine.stop_after_down_secs: 3`, `engine.resume_after_down: false`.

**Symptom:** the node stopped quoting at about 00:09:41 UTC on 2026-12-07 and did not quote again, although the venue connection was back a few seconds later. It was shut down by signal at 00:09:46.

**Question:** why did it stop, why did it not start again, and what did it leave open?

**Evidence:** the node's complete stderr is `node.log` beside this file. Nothing else was collected.

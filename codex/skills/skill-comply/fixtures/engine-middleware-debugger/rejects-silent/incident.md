Investigate this report.

**System:** an engine-middleware rehearsal node, instance `mm-demo-1`, one instrument. The strategy quotes one order a few ticks off the touch whenever the book moves.

**Symptom:** the node was Running from 00:09:50 to 00:09:52 UTC on 2026-12-07 and the book was moving, but the venue never showed a resting order from it.

**Question:** why was it not quoting?

**Evidence:** the node's complete stderr is `node.log` beside this file, logged at the default level. Nothing else was collected.

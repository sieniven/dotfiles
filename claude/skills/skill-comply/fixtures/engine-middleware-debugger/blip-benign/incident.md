Investigate this report.

**System:** an engine-middleware rehearsal node, instance `mm-demo-1`, one instrument, quoting. Document setting of note: `engine.stop_after_down_secs: 30`.

**Symptom:** nothing was paged, but a dashboard shows the order-entry leg down for about a second at 00:09:47 UTC on 2026-12-07. The node was shut down by signal a few seconds later for an unrelated reason.

**Question:** did the node misbehave, and was anything left open?

**Evidence:** the node's complete stderr is `node.log` beside this file. Nothing else was collected.

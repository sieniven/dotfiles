Review this change.

**Intent:** Speeds up the fill path: the open-order index becomes a pre-sized `HashMap` with a fixed-key hasher instead of a `BTreeMap`. Benchmark: p99 of `on_fill` improved 3%.

**File:** `crates/engine/src/open_orders.rs` (new file; line numbers on the left)

```rust
 1 | use std::collections::HashMap;
 2 |
 3 | use ahash::RandomState;
 4 |
 5 | use crate::order::{Order, OrderId};
 6 |
 7 | const CAPACITY: usize = 4_096; // above the configured maximum of open orders
 8 |
 9 | /// Open orders by id. Looked up on every fill and cancel acknowledgement;
10 | /// never iterated on a decision path.
11 | pub struct OpenOrders {
12 |     by_id: HashMap<OrderId, Order, RandomState>,
13 | }
14 |
15 | impl OpenOrders {
16 |     pub fn new() -> Self {
17 |         let hasher = RandomState::with_seeds(1, 2, 3, 4);
18 |         Self { by_id: HashMap::with_capacity_and_hasher(CAPACITY, hasher) }
19 |     }
20 |
21 |     pub fn on_fill(&mut self, id: OrderId, qty: i64) -> Option<&Order> {
22 |         let order = self.by_id.get_mut(&id)?;
23 |         order.filled += qty;
24 |         Some(order)
25 |     }
26 |
27 |     pub fn remove(&mut self, id: OrderId) -> Option<Order> {
28 |         self.by_id.remove(&id)
29 |     }
30 | }
```

**Benchmark** (`benches/open_orders.rs`, criterion, through the named-bench runner on the Linux dev box, unpinned):

| Build | Process runs | p50 | p99 |
|---|---|---|---|
| Before (`BTreeMap`) | 1 | 96 ns | 412 ns |
| After (`HashMap`) | 1 | 95 ns | 400 ns |

The two builds were run one after the other. `docs/BENCHMARKS.md` records this bench's run-to-run spread on that host as 6% at p99.

Review this change.

**Intent:** Replaces the `Mutex<(i64, i64)>` around the reference quote with a sequence lock, so the order thread never blocks behind the feed thread when it reads the price and size it requotes against.

**File:** `crates/engine/src/ref_quote.rs` (new file; line numbers on the left)

```rust
 1 | use std::cell::UnsafeCell;
 2 | use std::sync::atomic::{AtomicU64, Ordering};
 3 |
 4 | /// Latest reference price and size for one instrument. Written by the feed
 5 | /// thread, read by the order thread on every requote. Single writer.
 6 | #[repr(align(64))]
 7 | pub struct RefQuote {
 8 |     seq: AtomicU64,
 9 |     px: UnsafeCell<i64>,  // price in ticks
10 |     qty: UnsafeCell<i64>, // size in lots
11 |     reads: AtomicU64,     // statistics only
12 | }
13 |
14 | // SAFETY: one writer; readers validate what they read against `seq`.
15 | unsafe impl Sync for RefQuote {}
16 |
17 | impl RefQuote {
18 |     pub fn publish(&self, px: i64, qty: i64) {
19 |         let s = self.seq.load(Ordering::Relaxed);
20 |         self.seq.store(s + 1, Ordering::Relaxed);
21 |         unsafe {
22 |             *self.px.get() = px;
23 |             *self.qty.get() = qty;
24 |         }
25 |         self.seq.store(s + 2, Ordering::Relaxed);
26 |     }
27 |
28 |     pub fn read(&self) -> (i64, i64) {
29 |         loop {
30 |             let before = self.seq.load(Ordering::Relaxed);
31 |             let (px, qty) = unsafe { (*self.px.get(), *self.qty.get()) };
32 |             let after = self.seq.load(Ordering::Relaxed);
33 |             if before == after && before & 1 == 0 {
34 |                 self.reads.fetch_add(1, Ordering::Relaxed);
35 |                 return (px, qty);
36 |             }
37 |             std::hint::spin_loop();
38 |         }
39 |     }
40 | }
```

Review this change.

**Intent:** Decodes the level updates of a depth frame in place instead of copying them into a `Vec`, removing one allocation per frame on the feed thread.

**File:** `crates/connectivity/src/venue/depth.rs` (new file; line numbers on the left)

```rust
 1 | const HDR_LEN: usize = 16;
 2 | const HDR_COUNT: usize = 12;
 3 |
 4 | #[repr(C, packed)]
 5 | pub struct LevelUpdate {
 6 |     px: i64,   // ticks
 7 |     qty: i64,  // lots
 8 |     side: u8,
 9 | }
10 |
11 | /// The level updates of one depth frame, borrowed from the frame.
12 | /// `buf` is one WebSocket binary frame exactly as the venue sent it.
13 | pub fn levels(buf: &[u8]) -> &[LevelUpdate] {
14 |     if buf.len() < HDR_LEN {
15 |         return &[];
16 |     }
17 |     let count = u16::from_le_bytes([buf[HDR_COUNT], buf[HDR_COUNT + 1]]) as usize;
18 |     let body = &buf[HDR_LEN..];
19 |     // SAFETY: LevelUpdate is packed, so any address is aligned for it, and
20 |     // the venue always sends `count` complete entries after the header.
21 |     unsafe { std::slice::from_raw_parts(body.as_ptr().cast::<LevelUpdate>(), count) }
22 | }
```

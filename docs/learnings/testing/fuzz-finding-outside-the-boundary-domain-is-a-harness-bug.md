---
title: "A fuzz finding outside the production boundary's domain is a harness bug, but read the code it reached"
date: 2026-12-10
category: "testing"
component: "fuzzing"
module: "`src/format_handlers/fuzz/codec_fuzz_harness.h` (the region/size pass), `SipiSize::get_size` `PIXELS_XY` in `src/iiifparser/cpp/value_objects/SipiSize.cpp`"
problem_type: "test-harness-domain"
severity: "medium"
symptoms: "The nightly `tiff` codec fuzz leg reported `SipiSize.cpp: runtime error: signed integer overflow: 1073741824 * 2` from a `w,h` size with a zero height. Both IIIF parsers reject a zero `w,h` side, so production can never send that request."
root_cause: "The codec harness decoded its header bytes into any `w,h`, including sizes the production parsers reject, so `get_size` was exercised outside its precondition. Reading the loop that overflowed showed a real bug beside it: the `PIXELS_XY` height loop was bounded on `reduce_w`, a copy of the width loop, so a small `w,h` request decoded at full resolution."
tags: [fuzzing, libfuzzer, harness, input-domain, ubsan, signed-overflow, SipiSize, get_size, PIXELS_XY, reduce, copy-paste, benchmark, iiifparser, format_handlers]
related:
  - ../debugging/fuzz-leg-reports-one-finding-at-a-time.md
  - ./seam-mitigation-does-not-green-a-codec-fuzz-leg.md
issue: "DEV-8536"
---

# A fuzz finding outside the production boundary's domain is a harness bug, but read the code it reached

## Problem

The `tiff` codec fuzz leg reported a signed overflow in `SipiSize::get_size`, under the
`PIXELS_XY` branch. The input asked for a `w,h` size of `1,0`. Both IIIF parsers (the Rust
`parse_request` and the C++ `SipiSize` string constructor) reject a zero side, so the request is
unreachable in production.

## Root Cause

1. **The harness fed inputs the boundary never produces.** `codec_fuzz_harness.h` turns header
   bytes into a size without the parsers' constraints. `get_size` assumes sides of at least 1;
   with a zero height, the reduce loop doubles its scale factor until it overflows.
2. **The loop it reached had its own bug.** The `PIXELS_XY` height loop was a copy of the width
   loop and kept its bound, `reduce_w < max_reduce`, where it should test `reduce_h`. When the
   width loop had reached `max_reduce`, the height loop never ran, `reduce_h` stayed 0, and
   `min(reduce_w, reduce_h)` decoded the image at full resolution.

## Solution

- **Harness** (`std::max(..., 1)` on both sides): the harness now requests only what the parsers
  accept. Seed `src/format_handlers/corpus/tiff/size_zero_height.tif` replays the old input.
  No guard was added inside `get_size`: the parsers are the boundary, and the repository does
  not validate twice.
- **Engine**: the height loop is bounded on `reduce_h`. `SipiSize.PixelsXyBelowSmallestLevelUsesMaxReduce`
  failed before (`reduce` 0, expected 2) and passes after. The new `decode_small_xy` benchmark
  (pyr.jp2 at `32,32`) went from a 229 ms to a 1.29 ms median, with the thumbnail control within
  noise. JPEG changes too: `SipiIOJpeg` passes its reduce level when the request has no crop, so
  small `w,h` JPEG requests now decode at 1/8.

## Prevention

- **Before fixing an engine finding, check that the boundary can produce its input.** If it
  cannot, fix the harness so it feeds only the boundary's domain (`docs/src/development/fuzzing.md`).
- **Then read the code the input reached anyway.** An out-of-domain input still drives real
  loops; here it led to a performance bug that no test covered.
- **Pick the benchmark size from the fixture's pyramid.** At the plan's `64,64` on pyr.jp2
  (Clevels 7, smallest level 57×43) the width loop stops before `max_reduce` and the bug does not
  fire; `32,32` does.
- **Copied loops carry copied bounds.** When two loops differ only by axis, check that every
  identifier in each names its own axis.

## References

- PR #878 (DEV-8536); the size-reduce unit journal of the fuzz-findings plan.
- `src/format_handlers/fuzz/codec_fuzz_harness.h`, `src/iiifparser/cpp/value_objects/SipiSize.cpp`,
  `src/format_handlers/cpp/decode_benchmark.cpp`.

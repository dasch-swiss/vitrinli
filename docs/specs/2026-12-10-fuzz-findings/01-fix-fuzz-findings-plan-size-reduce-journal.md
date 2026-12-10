---
plan: docs/specs/2026-12-10-fuzz-findings/01-fix-fuzz-findings-plan.md
target_repo: /Users/subotic/_github.com/dasch-swiss/vitrinli
base_commit: 5dd0f1ea61a3475461e0d285884afc794c442855
branch: impl/fuzz-findings-size-reduce
started: 2026-12-10
problem: >
  DEV-8536: the codec fuzz harness asked SipiSize::get_size for a zero-sized
  w,h side, which the IIIF parsers reject, overflowing sf_h/sf_w; and the
  PIXELS_XY height loop tests reduce_w instead of reduce_h, so a small w,h
  request on a JPEG 2000 decodes at full resolution.
unit: size-reduce
unit_state: done
curated_from: 0726d50a437f86b147bce5d1a92ba7ec430d556d
started_from: 17cea0b5b3425c54b0255598605f9a6c77a3ed6c
status: complete
---

# Execution Journal: 01-fix-fuzz-findings-plan (size-reduce)

## Repos

| repo | base_commit | branch | merge_strategy | status | pr |
|------|-------------|--------|----------------|--------|----|
| vitrinli | 5dd0f1e | impl/fuzz-findings-size-reduce | rebase | in-progress | https://github.com/dasch-swiss/vitrinli/pull/878 |

## Phases

| phase | status | phase_base | review_fix_rounds |
|-------|--------|------------|-------------------|
| 3 | reviewed | vitrinli@5dd0f1e | 1 |

## Chunk queue

| id | repo | files | depends_on | checkboxes | acceptance | context | replaces |
|----|------|-------|------------|------------|------------|---------|----------|
| 3.1 | vitrinli | src/format_handlers/corpus/tiff/size_zero_height.tif, src/format_handlers/fuzz/codec_fuzz_harness.h | — | "seed", "replay before fix", "clamp" | seed replays without `runtime error` under --config=fuzz after the clamp, with one before | codec_fuzz_harness.h § region/size pass; docs/src/development/fuzzing.md | — |
| 3.2 | vitrinli | src/format_handlers/cpp/decode_benchmark.cpp | — | "decode_small_xy + baseline" | benchmark case runs; baseline recorded | decode_benchmark.cpp; docs/src/development/benchmarking.md | — |
| 3.3 | vitrinli | src/iiifparser/cpp/value_objects/sipisize_test.cpp, src/iiifparser/cpp/value_objects/SipiSize.cpp | 3.2 | "test before fix", "loop condition", "bench compare" | test fails on unfixed code, passes after; goldens regenerated if shifted | SipiSize.cpp § PIXELS_XY | — |

## Chunks

| id | repo | status | commit(s) | summary | blocker |
|----|------|--------|-----------|---------|---------|
| 3.1 | vitrinli | complete | 44d3bb51 | harness clamps size_w/size_h to >=1; seed size_zero_height.tif (header 0,0,1,1 / 1,0 over the 1x1 RGB seed). Before: `SipiSize.cpp:201:14: runtime error: signed integer overflow: 1073741824 * 2`; after: 0 runtime errors | none |
| 3.2 | vitrinli | complete | 6f3633c4 | decode_small_xy (pyr.jp2 at `32,32`); baseline on unfixed code, 20 reps: median 229 ms wall / 168 ms CPU (cv 15.4% / 3.9%); decode_thumb/jp2 control 5.24 ms / 4.26 ms (cv 59.9% / 9.7%) | none |
| 3.3 | vitrinli | complete | 499f9376 | height loop bounded on reduce_h. Test before fix: `sipisize_test.cpp:159: Expected equality: reduce Which is: 0` (expected 2); after: pass. Bench after: decode_small_xy 1.29 ms wall / 0.633 ms CPU, -99.4% / -99.6%, p=0.0000; thumb control +2.2% wall (p=0.086), +6.2% CPU < baseline cv 9.7%. `just bazel-test` 81/81 green, no golden shifted | none |

## Deferrals

## Deviations

## Side findings

- Phase 3: the seed uses size_w=1, not the plan's 64: the only small valid TIFF seed is 1x1, and a width above the image throws "Upscaling not allowed" before the height loop runs.
- Phase 3: decode_small_xy uses `32,32`, not the plan's `64,64`: pyr.jp2 is Clevels=7 (smallest level 57x43), so at `64,64` the width loop stops on the size at reduce 6 and never reaches max_reduce; the bug does not fire.
- Phase 3: one 20-repetition `just bench decode` run filtered to `decode_small_xy|decode_thumb/jp2|decode_tile/jp2` exited 134 (an `std::abort` on a failed `read`) under load average ~22; single-repetition runs of each and the 20-repetition run without decode_tile passed. Not reproduced; not investigated further.
- Phase 3: the plan says JPEG passes `reduce = -1`; it does not. `SipiIOJpeg` passes 3 when the request has no crop, so the fix also changes small `w,h` JPEG requests (decoded at 1/8 instead of 1/1). The fix commit body says so; the JPEG path has no benchmark case.
- Phase 3 review: pre-existing, outside this change: `PIXELS_XY` with `^w,h` above the source in both sides leaves `exact_match_w/h` true and sets `redonly = true` while upscaling (SipiSize.cpp, the upscale branches). Not verified whether a caller masks it.
- Phase 3 review: pre-existing doc drift: docs/src/development/fuzzing.md says the harness skips `read` above 512 MiB; `kMaxHarnessDecodeBytes` is 64 MiB.
- Phase 3 review, refuted or out of scope: a zero-side guard inside `get_size` (no defense-in-depth, both parsers reject zero); an output-size abort in decode_small_xy (the unfixed code also returns 32x32, so it would not detect a regression); the reviewer's claim that SetBytesProcessed understated bytes (measured: 3072 B/iteration, 32x32x3), though bytes now come from the decoded image like the other cases; clamping the harness to 32000; "future pass" wording in pre-existing harness text.

## Closeout

- root_cause: the codec fuzz harness asked `SipiSize::get_size` for a zero `w,h` side, which both IIIF parsers reject, and the `PIXELS_XY` height loop was bounded on `reduce_w`, so when the width loop reached `max_reduce` the height loop never ran and a small `w,h` request decoded at full resolution.
- investigation: the seed reproduced the overflow before the clamp (`signed integer overflow: 1073741824 * 2`). The plan's `64,64` benchmark size does not trigger the bug on pyr.jp2 (Clevels 7, smallest level 57x43); `32,32` does. The plan's claim that JPEG passes `reduce = -1` was wrong: `SipiIOJpeg` passes its level when the request has no crop.
- solution: the harness clamps both sides to at least 1 (seed `size_zero_height.tif`); the height loop tests `reduce_h`. `decode_small_xy` median 229 ms to 1.29 ms; small `w,h` JPEG requests now decode at 1/8. No approval golden shifted.
- prevention: `SipiSize.PixelsXyBelowSmallestLevelUsesMaxReduce`, the `decode_small_xy` benchmark, and the harness rule in `docs/src/development/fuzzing.md` (feed only what the boundary produces). Learning: `docs/learnings/testing/fuzz-finding-outside-the-boundary-domain-is-a-harness-bug.md`.

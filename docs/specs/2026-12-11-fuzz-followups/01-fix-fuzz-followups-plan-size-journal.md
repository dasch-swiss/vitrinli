---
plan: docs/specs/2026-12-11-fuzz-followups/01-fix-fuzz-followups-plan.md
target_repo: /Users/subotic/_github.com/dasch-swiss/vitrinli
base_commit: ce35c25c670ad9c079add45985702e0c5d663e9d
branch: impl/fuzz-followups-size
started: 2026-12-11
unit: size
unit_state: done
curated_from: 27f6301d00dc903a131073c9d7debc46f73321ee
started_from: 4ffd17d9fb0f4647b5eef6dc71292b076c6bec2a
problem: >
  DEV-8540: a ^w,h size with a side larger than the image leaves that side's
  exact-match flag true, so SipiSize::get_size returns redonly == true and
  SipiIOJ2k::read_image skips scale_with: a JPEG 2000 source serves the
  unscaled image. DEV-8541: red:N with N >= 31 shifts 1 << reduce out of
  range (undefined behaviour) and hands a reduce_p above 30 to the readers.
symptoms:
  - "/iiif/3/lena512.jp2/full/^1024,1024/0/default.jpg returns 512x512"
  - "red:31 executes 1 << 31 on int"
status: complete
---

# Execution Journal: 01-fix-fuzz-followups-plan (unit size)

## Phases

| phase | status | phase_base | review_fix_rounds |
|-------|--------|------------|-------------------|
| 3 | reviewed | vitrinli@ce35c25c | 1 |

## Chunk queue

| id  | files | depends_on | checkboxes | acceptance | context | replaces |
|-----|-------|------------|------------|------------|---------|----------|
| 3.1 | src/iiifparser/cpp/value_objects/SipiSize.cpp, src/iiifparser/cpp/value_objects/sipisize_test.cpp, test/e2e/tests/iiif_compliance.rs | — | PixelsXyUpscaleIsNotReduceOnly, ReduceAboveThirtyClampsTheShift, exact-match false on upscaled side, clamp reduce to 30, size_upscale_exact decodes 1024x1024, benchmark, lint gates | REQ-5, REQ-6: both unit tests fail before and pass after; size_upscale_exact 512x512 before, 1024x1024 after | SipiSize.cpp § get_size PIXELS_XY, REDUCE; iiif_compliance.rs § size_upscale_exact | — |

## Chunks

| id | status | commit(s) | summary | blocker |
|----|--------|-----------|---------|---------|
| 3.1 | complete | 34c96552 | upscaled side not an exact match; REDUCE shift clamped to 30; unit tests fail before/pass after; size_upscale_exact 512x512 -> 1024x1024; decompression_bomb_rejection on an advanced-mode server asserting 413 (c1) | none |

## Deferrals

- Phase 3: review round 1 dropped or deferred: red:N >= 2^31 wrap (plan Out of Scope); one-axis
  ^w, / ^,h derived axis (pre-existing: PIXELS_X/Y upscale was never reduce-only, so JP2
  already scaled it; not touched here); float ceil above 2^24 and int sf_w above 2^31
  (pre-existing, unrealistic dims); HEAD vs GET on a 1x1 red:N target (pre-existing);
  test/_test_data/cache_*/ not gitignored (pre-existing, shared with two sibling tests);
  ARCH-MAP iiifparser refresh and a named reduce-shift constant (final's dune-map step;
  KISS); tightening the sibling size_upscale_* 501 hedges (outside the plan).

## Deviations

## Side findings

- Phase 3: benchmark, before/after on the same -c opt build, 20 repetitions, machine load
  average 12-16 (parallel unit tabs). parse ParseSize: median -1.9% (U-test green, below 3%:
  noise). decode 'jp2|small_xy': geomean +8.7% wall / +5.0% CPU; per benchmark CPU median
  tile/jp2/256 +9.8% (baseline CV 14.3%), tile/jp2/1024 +0.1%, thumb/jp2 +2.3% (CV 6.1%),
  small_xy +5.2% (CV 2.3%, p 0.0000), full_subsampled_jp2 +0.6%. No delta exceeds its
  baseline CV except small_xy, whose baseline CV is above 2% (recorded, not a finding per the
  plan); small_xy requests 32,32, a downscale that never enters the changed nx > img_w branch.
- Phase 3: `just bench` fails with "No such file or directory" for the benchmark binary when
  the -c opt build is a disk-cache hit: .bazelrc sets --remote_download_minimal, so the
  top-level binary is not materialized. Worked around with the recipe's steps plus
  --remote_download_toplevel. Pre-existing, not changed here.
- Phase 3: an extreme ^w,h upscale is bounded only by the memory budget, whose envelope
  auto-detects host RAM: an upscale that fits is admitted and computed (measured:
  ^100000,100000 on lena512.tif runs past a 30 s client timeout on a 64 GiB host). Budget
  behaviour as designed; no follow-up (c1).
- Phase 3: lint gates `just bazel-rustfmt-check`, `just bazel-clippy-check` and
  `just bazel-test` (81 of 81) green on 34c96552.

## Owner decisions

- 2026-12-11, provisional, c1 (corrected): the DEV-8540 fix makes `^100000,100000` on
  lena512.jp2 a real 1e5 x 1e5 upscale; `security.rs::decompression_bomb_rejection` timed out
  (it passed only because the J2K reader skipped `scale_with`). The same request on lena512.tif
  times out on the unchanged TIFF path. Cause: the shipped default admission mode is
  `advanced` (SipiConf.h), and `--memory-limit 0` auto-detects host RAM; on this 64 GiB host
  the ~30 GB estimate fits the full lane, so the scale is admitted and runs past the client
  timeout. With an envelope below the estimate the budget refuses it with 413. The first
  version of this card said the default was `basic` and nothing bounded the upscale: wrong.
  Options: A run the test against its own server with a fixed 1 GiB `--memory-limit` (advanced
  mode explicit) and assert 413, no follow-up issue; B add an output-size cap for `^` sizes
  here; C drop the upscale from the test. Taken: A.
  answered: 2026-12-11, A only (at final; basic mode's missing byte cap is the operator's choice, no follow-up).

## Closeout

- root_cause: in the `PIXELS_XY` case of `SipiSize::get_size` a `^w,h` side larger than the image kept its exact-match flag true, so the size came back reduce-only and `SipiIOJ2k::read_image` skipped `scale_with`: a JPEG 2000 source was served at its own size. `red:N` with N >= 31 shifted `1 << reduce` out of range and handed a reduce_p above 30 to the readers.
- investigation: `size_upscale_exact` checked only the status; `decompression_bomb_rejection` passed only because the reader skipped the scale, and with the fix its outcome depended on the host-RAM-sized memory envelope (c1).
- solution: an upscaled side is not an exact match; the REDUCE case clamps the shift to 30 once. `size_upscale_exact` decodes 1024x1024; the bomb test runs its own advanced-mode server with a fixed 1 GiB envelope and asserts 413. `redonly_p` and `DecodeDims::reduce_only` document that an upscale is never reduce-only.
- prevention: `SipiSize.PixelsXyUpscaleIsNotReduceOnly`, `SipiSize.PixelsXyExactFullSizeStaysReduceOnly`, `SipiSize.ReduceAboveThirtyClampsTheShift` (asan-ubsan), the e2e dimension assertion, the ARCH-MAP iiifparser rule, `docs/learnings/testing/a-test-of-an-extreme-request-can-pass-because-of-the-bug.md`.

---
plan: docs/specs/2026-12-10-fuzz-findings/01-fix-fuzz-findings-plan.md
target_repo: /Users/subotic/_github.com/dasch-swiss/vitrinli
base_commit: 5dd0f1ea61a3475461e0d285884afc794c442855
branch: impl/fuzz-findings-tiff-cielab
started: 2026-12-10
unit: tiff-cielab
unit_state: done
curated_from: 6fe809cec991f876e5006eafe6701652e0ce2234
started_from: 5dd0f1ea61a3475461e0d285884afc794c442855
problem: >
  The nightly fuzzer found a heap overflow in SipiIOTiff::read_image: a TIFF
  that declares the CIELab photometric interpretation with fewer than 3 samples
  per pixel reaches the CIELab conversion loop, which reads and writes 3
  channels per pixel past the buffer (DEV-8534). The same shape is reachable
  from a JPEG 2000 file declaring CIELab over fewer than 3 components.
status: complete
---

# Execution Journal: 01-fix-fuzz-findings-plan (unit tiff-cielab)

## Repos

| repo     | base_commit | branch                         | merge_strategy | status      | pr |
|----------|-------------|--------------------------------|----------------|-------------|----|
| vitrinli | 5dd0f1e     | impl/fuzz-findings-tiff-cielab | rebase         | in-progress | https://github.com/dasch-swiss/vitrinli/pull/876 |

## Phases

| phase | status      | phase_base       | review_fix_rounds |
|-------|-------------|------------------|-------------------|
| 1     | reviewed    | vitrinli@5dd0f1e | 1                 |

## Chunk queue

| id  | repo     | files | depends_on | checkboxes | acceptance | context | replaces |
|-----|----------|-------|------------|------------|------------|---------|----------|
| 1.1 | vitrinli | generate_malformed_images.cpp, malformed/README.md, malformed_tiff_test.cpp, SipiIO.h, SipiIOTiff.cpp, corpus/tiff/ | — | reproducer query; fixture; test; validator + TIFF call; J2K fixture/test or drop; crash seed | CieLab test fails unfixed, passes fixed; J2K reachable or dropped with proof | SipiIOTiff.cpp read_image photometric read; SipiIOJ2k.cpp colour switch | — |

## Chunks

| id | repo | status | commit(s) | summary | blocker |
|----|------|--------|-----------|---------|---------|
| 1.1 | vitrinli | complete | 8bc031b7 | validate_cielab_channels + TIFF call, fixture, test, crash seed; J2K dropped (Kakadu rejects earlier) | none |

### Notes: evidence

- Reproducer `crash-a78175006aad65d5ce33f03ad6acb31ef3f9d81c` (run 48221484254, `fuzz-crashes-tiff`): `sipi query` reports nx=1 ny=1 nc=1 bps=8 photo=CIELAB. ASan: heap-buffer-overflow READ at SipiIOTiff.cpp:1656 (CIELab loop) via run_decode full read.
- Red: `MalformedTiff.CieLabWithOneSampleRejectsCleanly` on unfixed code: the test process dies inside `read` after `[ RUN ]`, no gtest verdict. Green after the fix (formats_test, 165 tests).
- J2K: `gray_with_icc.jp2` (1 component) with `colr` replaced by enumerated CS 14, tried plain, with the 7 CIELab parameters, with a `cmap` mapping 3 channels to component 0, and both. Every variant fails at SipiIOJ2k.cpp:639 "no usable codestream" (Kakadu: channels of the colour space cannot be associated with codestream components), before the colour switch. J2K call, fixture and test dropped per plan.

### Notes: phase 1 review

- `just bazel-test`: 81/81 pass.
- Reviewers: cpp, consistency, code-simplicity, dune, reference, performance (sonnet). One verified Warning fixed (5aa04590, fixture added to `fuzz_seeds_tiff`). Refuted by measurement: cpp Warning that a CIELab JP2 over fewer than 3 components reaches the TIFF writer's CIELab loop (Kakadu rejects all four constructed variants first; the write loop is out of scope in the plan). Suggestions not taken: split the test in two, fold the photometric check into the helper, ARCH-MAP mention, test-file header wording.

## Deferrals

## Deviations

## Side findings

## Owner decisions

## Closeout

- root_cause: `SipiIOTiff::read_image` trusted the CIELab photometric interpretation without checking samples per pixel; the CIELab conversion loop indexes 3 channels per pixel, so a 1-sample CIELab TIFF read and wrote past the decode buffer.
- investigation: the nightly reproducer (`sipi query`: nx=1 ny=1 nc=1, photo CIELAB) gave a heap-buffer-overflow READ in the conversion loop. The J2K twin was built four ways (enumerated CS 14, with and without the CIELab parameters and a `cmap` over component 0); Kakadu rejected every variant before the colour switch, so the J2K check was dropped with that proof, as the plan allowed.
- solution: `validate_cielab_channels` (`SipiIO.h`) returns `kMalformedInput` for CIELab under 3 channels; `SipiIOTiff::read_image` calls it before any pixel decode. Fixture `tiff_cielab_one_sample.tif` from the generator, also in `fuzz_seeds_tiff`; the crash input as corpus seed `cielab_one_sample_overflow.tif`.
- prevention: `MalformedTiff.CieLabWithOneSampleRejectsCleanly` (dies inside `read` without the fix), replayed by the tiff fuzz legs under the CI sanitizer job.

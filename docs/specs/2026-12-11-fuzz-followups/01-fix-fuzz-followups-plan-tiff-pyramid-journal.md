---
plan: docs/specs/2026-12-11-fuzz-followups/01-fix-fuzz-followups-plan.md
target_repo: /Users/subotic/_github.com/dasch-swiss/vitrinli
base_commit: ce35c25c670ad9c079add45985702e0c5d663e9d
branch: impl/fuzz-followups-tiff-pyramid
started: 2026-12-11
problem: >
  DEV-8537: SipiIOTiff::read_image sizes its pixel buffer and element type from
  the first IFD, then decodes a selected pyramid level with that level's own
  bits per sample. An 8-bit first IFD with a 16-bit level overflows the buffer
  (strip memcpy, tiled TIFFReadTile); the reverse half-fills it. The fix rejects
  a level whose decoded element width differs, without rejecting valid
  pyramids (JPEG YCbCr, mixed compression, bitonal, planar).
symptoms:
  - heap-buffer-overflow in read_standard_data / read_tiled_data on a sized read of a crafted pyramid TIFF
status: complete
unit: tiff-pyramid
unit_state: done
curated_from: b01b3c683585e2f3a1bd5df6d33fafc0d811aba9
started_from: ce35c25c670ad9c079add45985702e0c5d663e9d
---

# Execution Journal: 01-fix-fuzz-followups-plan (unit tiff-pyramid)

## Repos

| repo | base_commit | branch | merge_strategy | status | pr |
|------|-------------|--------|----------------|--------|----|
| vitrinli | ce35c25c | impl/fuzz-followups-tiff-pyramid | rebase | in-progress | https://github.com/dasch-swiss/vitrinli/pull/882 |

## Phases

| phase | status | phase_base | review_fix_rounds |
|-------|--------|------------|-------------------|
| 1 | reviewed | vitrinli@ce35c25c | 1 |

## Chunk queue

| id | repo | files | depends_on | checkboxes | acceptance | context | replaces |
|----|------|-------|------------|------------|------------|---------|----------|
| 1.1 | vitrinli | test/unit/fixtures/generate_malformed_images.cpp, test/_test_data/images/malformed/*.tif + README.md, src/format_handlers/cpp/malformed_tiff_test.cpp, src/format_handlers/cpp/tiff_pyramid_level_test.cpp, src/format_handlers/BUILD.bazel, src/format_handlers/corpus/tiff/pyramid_level_bps_mismatch.tif, src/format_handlers/cpp/SipiIOTiff.cpp | — | all Phase 1 checkboxes | three MalformedTiff.PyramidLevel* tests reject; ValidPyramidsDecodeAtEveryLevel green before and after; fuzz replay green; bench recorded | SipiIOTiff.cpp read_image set_geometry/select_pyramid_level, plan § Proposed Solution | — |

## Chunks

| id | repo | status | commit(s) | summary | blocker |
|----|------|--------|-----------|---------|---------|
| 1.1 | vitrinli | complete | 042649dd | element-width check at pyramid-level selection; 3 malformed fixtures + tests, valid-pyramid regression test, fuzz seed | none |
| 1.2 | vitrinli | complete | 92549597 | owner c1: reject a pyramid level at a bits/sample the readers do not unpack (kUnsupportedFormat); 2 fixtures + tests, reproduced first | none |

## Deferrals

- [settled] Phase 1: a pyramid level whose bits per sample is outside {1, 4, 8, 12, 16} but in the first IFD's element-width class (e.g. 32 under a 16-bit first IFD, or 2/3/5/6/7 under 8) passes the new check; the strip reader's `switch (bps)` copies nothing and the read returns an all-zero image with success (the tiled reader rejects it). Not memory-unsafe. Found by the phase review (cpp-reviewer); left out because the plan decided "Compare nothing else" for the DEV-8537 check. For `final`: a follow-up issue, or an owner decision to validate the level's bits per sample in the same block.
  settled: 2026-12-11, owner decision c1 (reproduce, then reject); reproduced (both fixtures decoded to all-zero images with success) and fixed in 92549597

## Deviations

## Side findings

- Phase 1: stack-on re-review (cpp, on 195e9840), no Critical or Warning. Suggestions left for `final`: (a) the root cause of the all-zero decode is the `default:;` in `read_standard_data`'s four per-depth switches; returning `kUnsupportedFormat` there would cover every path and let `read_image` drop its 1/4/8/12/16 list (today only the pyramid path can reach an unlisted depth, since the first IFD's depth is limited to 1/8/16 by read_image's own switch); (b) the "1, 4, 8 stay valid" comment holds for strip levels; a tiled 1- or 4-bit level is rejected later by `read_tiled_data`, loudly.

- Phase 1: pre-fix results on macOS without ASan: `PyramidLevelBitDepthMismatchRejectsCleanly` and `PyramidLevelNarrowerBitDepthRejectsCleanly` returned a wrong success; `PyramidLevelBitDepthMismatchTiledRejectsCleanly` crashed the test process (and the strip case corrupted the heap enough to kill a run of all three). `TiffPyramidLevel.ValidPyramidsDecodeAtEveryLevel` passed before the fix, as the plan predicted.
- Phase 1: benchmark `just bench decode --benchmark_filter=pyr_ --benchmark_repetitions=20`, before (fix reverted) and after on the same machine, other units running in parallel: no significant delta on `decode_thumb/pyr_*` (U-test p 0.49-0.97); the only green U-tests are `decode_tile/pyr_none/1024` (median -1.1%) and `decode_tile/pyr_zstd/1024` (median -1.8%), both improvements under 3%, noise. OVERALL_GEOMEAN +0.7% (time), +1.3% (CPU). Baseline CVs above 2% on several small cases (parallel units), recorded for the PR.

## Notes: Phase 1 review

- Gates after the fix round: `just bazel-build` green. `just bazel-coverage` fails locally with 38 of 81 targets (every Rust unit target under src/scripting/rust and src/server/rust, the e2e targets, and //src/iiifparser/fuzz:parse_request_fuzz): the Rust test binaries pass all their tests, then segfault (status 139) in the coverage runner at exit. The full run on the base revision (origin/plan/fuzz-followups, ce35c25c) fails the identical 38 targets; run alone, `//src/scripting/rust:config_parse_test` and `//test/e2e:server` pass on both base and branch. Pre-existing and environmental (local macOS, other units building in parallel); no C++/format_handlers target fails. Reported `failed` per the unit rules; the phase itself is reviewed.
- 2026-12-11, owner: the `bazel-coverage` failure is pre-existing; curate and send ready. The c1 fix (92549597) landed after the phase review: covered by its own before/after tests, the format, image and fuzz-replay targets; it had no reviewer pass of its own, so `final`'s stack review is its first.

- `just bazel-test` green (81/81) on 042649dd. Reviewers (sonnet): cpp, consistency, code-simplicity, reference, dune (with the devops and performance passes folded in). No Critical. Fixed in round 1 (fixup into 042649dd): precondition comments on `read_standard_data` / `read_tiled_data` (dune), `<algorithm>` include and the rejection message asserted (cpp), history clauses trimmed from two test comments (simplicity). Refuted by reading the code and commit: consistency's "set_geometry capture wording" (the body makes no such claim) and "pre-fix results unrecorded" (commit body and journal carry them); cpp's level-0 `TIFFSetDirectory` result (the plan checks it for levels other than 0 only). Deferred: one cpp Warning (see Deferrals).

## Owner decisions

- 2026-12-11, c1 (asked in this tab, after the phase review): should a pyramid level's bits per sample also be limited to what the readers unpack (1, 4, 8, 12, 16)? Answer: reproduce first, then add the check (option 1). This extends the plan's "Compare nothing else" for DEV-8537; it changes no behaviour the plan kept (valid pyramids still decode).

## Closeout

- root_cause: `SipiIOTiff::read_image` sizes the decode buffer and picks its element type from the first IFD, then a sized read decodes the selected pyramid level, whose readers re-read the level's own tags. Their guards count elements, not bytes, so a level of the other element width overflowed (strip memcpy, tiled TIFFReadTile) or half-filled the buffer. Separately, the strip reader's per-depth switches ended in `default:;`, so a level at a depth they do not unpack (32 under 16, 2 under 8) returned an all-zero image with success.
- investigation: three malformed fixtures reproduced the overflow (the tiled one crashed the test process on macOS without ASan); a test-time valid-pyramid table (JPEG YCbCr, mixed, bitonal, planar) passed before the fix, as predicted. The phase review found the unsupported-depth case (owner c1: reject it). The final review added a 16-bit-wide valid pyramid and, on the owner's final c1, moved the depth rejection from a list in `read_image` into the readers' switches.
- solution: at level selection (level > 0) `read_image` checks `TIFFSetDirectory` and rejects a level whose decoded element width differs (kMalformedInput); every per-depth switch in `read_standard_data` rejects a depth without a case (kUnsupportedFormat). Five malformed fixtures and tests, the valid-pyramid regression test, a fuzz seed.
- prevention: `MalformedTiff.PyramidLevel*` (also under asan-ubsan), `TiffPyramidLevel.ValidPyramidsDecodeAtEveryLevel` (8- and 16-bit widths, mutation-checked), the corpus seed, the ARCH-MAP format_handlers rule, `docs/learnings/architecture/a-switch-default-that-copies-nothing-returns-a-blank-image.md`.

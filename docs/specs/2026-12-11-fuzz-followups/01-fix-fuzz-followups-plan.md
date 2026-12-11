---
title: "fix: six follow-ups from the fuzz-findings review (TIFF pyramid overflow, Kakadu finish, upscaling size, red:N shift, fuzzing guide)"
type: fix
date: 2026-12-11
author: "Ivan Subotic"
status: draft
repository: dasch-swiss/vitrinli
repositories: []
linear: DEV-8537, DEV-8538, DEV-8540, DEV-8541, DEV-8542, DEV-8543
---

# fix: six follow-ups from the fuzz-findings review

## Overview

The reviews of the fuzz-findings stack (PRs #875 to #879) found six more defects. This plan fixes all six in four units:

- **DEV-8537 (High, security):** a pyramid TIFF whose selected level has a higher bit depth than the first IFD overflows the decode buffer.
- **DEV-8538:** a Kakadu error from the stripe decompressor's `finish()` in `SipiIOJ2k::read_image` can escape and terminate sipi.
- **DEV-8543:** `SipiIOJ2k.cpp` has two different local structs named `KduReadTeardown`.
- **DEV-8540:** a `^w,h` request with a side larger than the image is marked reduce-only. A JPEG 2000 source is then served at its own size, not the requested size.
- **DEV-8541:** `red:N` with `N >= 31` makes `SipiSize::get_size` shift out of range.
- **DEV-8542:** the fuzzing guide states the codec harness's decode cap as 512 MiB; the constant is 64 MiB.

## Problem Statement / Motivation

DEV-8537 is a heap overflow a crafted file plus a sized IIIF request can reach. DEV-8540 is a visible production bug: `lena512.jp2/full/^1024,1024/0/default.jpg` returns a 512×512 image, and the existing e2e test checks only the status code. DEV-8538 has no reproducer, but its outcome would be the same process crash DEV-8535 fixed. DEV-8541, DEV-8542 and DEV-8543 are small and are fixed while their code is fresh.

## Proposed Solution

**DEV-8537.** `read_image` sizes the buffer and picks its element type from the first IFD (`set_geometry` at `src/format_handlers/cpp/SipiIOTiff.cpp:1150-1156`). After `select_pyramid_level` and `TIFFSetDirectory(tif, level)` (1499-1500), it reuses those values (1503). `read_standard_data` and `read_tiled_data` re-read the level's own tags (665-673, 890-922). Their size guards (708, 958) count elements, not bytes:

- An 8-bit first IFD and a 16-bit level of the same sample count pass the guard. The strip path's 16-bit `memcpy` (745, and 778 for separate planes) then writes twice the row width into a `uint8_t` buffer.
- In the tiled path, `tilebuf` is `plane_elems = tile_size >> 1` elements of `uint8_t` (943, 964), but `TIFFReadTile` (991) writes `tile_size` bytes.

The fix is at the point the level is selected. For a level other than 0, `read_image` checks the result of `TIFFSetDirectory(tif, level)` (ignored today), then reads the level's samples per pixel, bits per sample and planar configuration. If any differs from the first IFD's raw tag values, it returns `kMalformedInput` before any pixel is decoded. The issue's own Expected section chose rejection.

- **Raw values, captured early.** The first IFD's values are locals in an inner scope (`tiff_nc`, `tiff_bps` at 1151-1154; planar configuration at 1221). They are captured before any rewrite, so the check never compares against `img`'s photometric or channel state, which the JPEG/YCbCr handling changes.
- **Photometric interpretation is not compared.** Memory safety depends on the sample count, the bit depth and the planar layout only. A JPEG-compressed pyramid can legitimately differ in photometric handling per level, so rejecting it would break valid files. This narrows the issue's Expected section, which also named photometric.

**DEV-8538 and DEV-8543.** In `read_image`, the two explicit `decompressor.finish()` calls (1141 in the unsupported-bps `default:` case, 1145 after the switch) sit outside any `try`, and the guard's `teardown()` (506-520) calls `finish()` itself when the decompressor is still active.

- The success-path `finish()` moves into a `try`. Its `catch (kdu_exception &exc)` stores `exc` in the guard and returns `kMalformedInput`, the same shape as the `pull_stripe` catches (1072-1077).
- The `default:` case drops its explicit `finish()`. The guard finishes the active decompressor.
- In `teardown()`, the guard's own `finish()` sits in a `try`. Its `catch (kdu_exception &e)` runs `if (env.exists()) { env.handle_exception(e); env.destroy(); }` and then `decompressor.reset()`, the same order as the recorded-exception branch (510), which also gates on `env.exists()`. Teardown then continues with the codestream and the source.
- After the success-path `finish()` throws, its catch stores `exc`, so `teardown()` takes the recorded-exception branch. With worker threads, that branch resets the decompressor. Single-threaded (`env` absent), the branch is skipped and the guard's `is_active()` check calls `finish()` once more, now inside the new `try`. Either way no second throw escapes.
- `handle_exception`, `env.destroy()` and `reset()` do not report through Kakadu's error handler on a normal teardown. If the phase review finds one that can, the unit sends a decision card (Dependencies & Risks).
- The `read_shape` guard (1225-1242), which tears down only the codestream and its source, is renamed `KduCodestreamTeardown`. The `read_image` guard keeps its name, which `ARCH-MAP.md` and the Kakadu teardown learning use.

**DEV-8540.** In the `PIXELS_XY` case of `SipiSize::get_size` (`src/iiifparser/cpp/value_objects/SipiSize.cpp:165-226`), a side larger than the image with upscaling allowed leaves `exact_match_w` or `exact_match_h` at `true`. Both sides larger, or one larger and one an exact reduce-0 match (`^1024,512` on 512×512), give `redonly = true`. `SipiIOJ2k::read_image` then skips `scale_with` (1191). The other readers scale whenever the size is not `FULL`, so only JPEG 2000 sources serve the wrong size. The fix sets the exact-match flag to `false` for a side larger than the image.

**DEV-8541.** `red:N` is parsed at `SipiSize.cpp:52-58` with only a lower bound. The `REDUCE` case computes `1 << reduce` (341). The fix clamps only the shift to 30 at that line; `reduce` itself and `reduce_p = std::min(reduce, max_reduce)` (345) are unchanged. A shift of 30 already gives 1×1 for any image the dimension cap admits (`kMaxDecodeDim` is 2^17, `src/image/cpp/SipiIO.h:32`). A value too large for `int` wraps in the `static_cast` at 57 and becomes 0 at 58; that is not changed here. The production Rust parser does not produce `red:N` from a URL (`src/iiifparser/rust/parse.rs:202-204`); the path is reachable through `sipi convert --reduce` and the seam and `SipiSize(int)` constructors.

**DEV-8542.** `docs/src/development/fuzzing.md:117-118` says 512 MiB. `kMaxHarnessDecodeBytes` (`src/format_handlers/fuzz/codec_fuzz_harness.h:141`) is 64 MiB. The guide names the constant and its value.

## Alternative Approaches Considered

| Option | Why not |
|---|---|
| DEV-8537: ignore a mismatched level and decode from the first IFD | `select_pyramid_level` maps a vector index to an IFD index, so dropping entries breaks the mapping, and the issue's Expected section asks for rejection of what is a malformed or crafted file. |
| DEV-8537: also reject a level whose photometric interpretation differs | Photometric does not affect buffer sizes, and JPEG-compressed pyramids may differ in it per level; rejecting would fail valid files with no safety gain. |
| DEV-8537: size the buffer from each level's own tags | The image's channel count and bit depth are set once from the first IFD and flow into the colour pipeline, the ICC handling and the writers. A level that changes them mid-read is not a supported shape. |
| DEV-8538: wrap every Kakadu call in the guard in `catch (...)` | Swallowing an unknown exception in a destructor hides state the process cannot reason about. Only `finish()` reaches Kakadu's error handler on a normal teardown. |
| DEV-8540: make `SipiIOJ2k` scale whenever the decoded size differs from the request | Fixes one caller and leaves `get_size` returning a wrong `redonly`, which `compute_decode_dims` also stores. |
| DEV-8541: reject `red:N` above a limit in each constructor | Four entry points feed the `REDUCE` case (the string parser, `SipiSize(int)`, the seam constructor, and `sipi convert --reduce`). One clamp at the only shift covers all four, the same way `select_pyramid_level` clamps at 31 (`SipiIOTiff.cpp:1058`). |

## Technical Considerations

- **Kakadu is licensed and its source is private.** Commits, PRs, tests and comments name its API (`kdu_stripe_decompressor::finish`, `kdu_thread_env::handle_exception`) and never quote its source or name its files.
- **Hot-path benchmark rule (CLAUDE.md).** Every unit that changes `src/format_handlers/*` or `iiifparser` records a before/after run on the same `-c opt` binary, following `docs/src/development/benchmarking.md` § The before/after workflow: `just bench <tier> --benchmark_filter=<filter> --benchmark_repetitions=20 --benchmark_out=<scratch>/before.json --benchmark_out_format=json`, the same with `after.json` after the change, then `just bench-compare <scratch>/before.json <scratch>/after.json`. The tiers and filters are named in each phase. `decode_thumb` on the `pyr_*` TIFFs selects a pyramid level, so it covers the DEV-8537 check. Expect no significant delta. A green delta above the baseline CV is a phase-review finding.
- **The DEV-8538 path has no reproducer.** The DEV-8535 input throws in `pull_stripe`, not in `finish()`. The proof is the code review in the phase review, plus `J2kErrorText.RejectedMidDecodeFailsCleanly` (threaded) and the J2K fuzz corpus replay staying green.
- **Fixtures.** `test/unit/fixtures/generate_malformed_images.cpp` writes only single-IFD TIFFs today. The new emitters write a second directory with `TIFFWriteDirectory`. Level 1 is half the first IFD's size, so `SipiSize("32,32")` on a 64×64 file gives `reduce = 1` and selects it. Fixtures and corpus seeds are Git LFS. Each fixture gets a README row in `test/_test_data/images/malformed/README.md`.
- **Fuzz seed.** The codec harness's 16-byte header carries region and size (`codec_fuzz_harness.h:109`, 226-245). A seed with `size_w = size_h = 32` followed by the strip fixture's bytes drives the harness into the mismatched level.
- **Rust gates.** The DEV-8540 e2e change is Rust: run `just bazel-rustfmt-check` and `just bazel-clippy-check` before committing it.
- **Commits.** One commit per module per phase: `fix(format_handlers)` for Phases 1 and 2, `fix(iiifparser)` for Phase 3 (its e2e test is about that concern), `docs(format_handlers)` for Phase 4.

## Implementation Phases

#### Phase 1: A pyramid TIFF level that differs from the first IFD is rejected (DEV-8537)

depends on: none

- [ ] Add `tiff_pyramid_level_bps_mismatch.tif` (strips; first IFD 64×64, 1 sample, 8-bit; second IFD 32×32, 1 sample, 16-bit) and `tiff_pyramid_level_bps_mismatch_tiled.tif` (the same with 16×16 tiles) to `test/unit/fixtures/generate_malformed_images.cpp`. Generate them with `bazel run //test/unit/fixtures:generate_malformed_images -- test/_test_data/images/malformed/`, and add their README rows.
- [ ] Add `MalformedTiff.PyramidLevelBitDepthMismatchRejectsCleanly` and `MalformedTiff.PyramidLevelBitDepthMismatchTiledRejectsCleanly` to `src/format_handlers/cpp/malformed_tiff_test.cpp`. Each reads its fixture with `SipiSize("32,32")` and expects `kMalformedInput`. Regression they catch: the strip `memcpy` and the tiled `TIFFReadTile` writing past a buffer sized for 8-bit samples. Run them before the fix and record the result (a wrong success, a crash, or an ASan report).
- [ ] In `SipiIOTiff::read_image`, capture the first IFD's raw samples per pixel, bits per sample and planar configuration. For a level other than 0, check the result of `TIFFSetDirectory(tif, level)`, compare the level's three tags with the captured values, and return `kMalformedInput` naming the level and the differing tag.
- [ ] Add `SipiIoTiff.PyramidLevelsStillDecode` (or extend the existing pyramid test in `formats_test`): `pyr-zstd.tif` and `pyr-webp.tif` read with a size that selects level 1 or deeper succeed with the expected dimensions. Regression it catches: the new check rejecting a valid pyramid.
- [ ] Commit the seed `src/format_handlers/corpus/tiff/pyramid_level_bps_mismatch.tif` (LFS): the harness header with full region and `size_w = size_h = 32`, then the strip fixture's bytes. Run `bazel test //src/format_handlers/fuzz:tiff_decode_fuzz`.
- [ ] Benchmark (Technical Considerations): tier `decode`, filter `pyr_`. Record both runs and the comparison for the PR.
- [ ] `just bazel-test` green.
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

#### Phase 2: No Kakadu error from a JPEG 2000 read's teardown escapes, and each guard has its own name (DEV-8538, DEV-8543)

depends on: none

- [ ] In `SipiIOJ2k::read_image`, move the success-path `decompressor.finish()` into a `try` whose `catch (kdu_exception &exc)` stores `exc` in `kdu_teardown` and returns `kMalformedInput` with a "stripe decompressor finish failed" message.
- [ ] Drop the explicit `decompressor.finish()` from the unsupported-bps `default:` case.
- [ ] In `KduReadTeardown::teardown()`, catch a `kdu_exception` from its own `finish()` and take it through the recorded-exception abort order: `env.handle_exception`, `env.destroy()`, `decompressor.reset()`. Then continue the rest of the teardown.
- [ ] Rename the `read_shape` guard to `KduCodestreamTeardown`, with no behaviour change.
- [ ] Update the "open follow-up" in `docs/learnings/architecture/kakadu-teardown-order-and-pod-templates-accepting-std-string.md` (Gotcha 3) to the end state.
- [ ] Benchmark (Technical Considerations): tier `decode`, filter `'jp2|small_xy'`. Record both runs and the comparison for the PR.
- [ ] `just bazel-test` green, with `J2kErrorText.RejectedMidDecodeFailsCleanly` and `bazel test //src/format_handlers/fuzz:j2k_decode_fuzz //src/format_handlers/fuzz:j2k_roundtrip_fuzz` passing.
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

#### Phase 3: An upscaling `^w,h` is never reduce-only, and `red:N` never shifts out of range (DEV-8540, DEV-8541)

depends on: none

- [ ] Add `SipiSize.PixelsXyUpscaleIsNotReduceOnly` to `src/iiifparser/cpp/value_objects/sipisize_test.cpp`: `^1024,1024` and `^1024,512` on 512×512 give `redonly == false`, `reduce == 0`, and the requested `w` and `h`. Regression it catches: a side above the image counted as an exact reduce match. Run it before the fix and record the failure.
- [ ] Add `SipiSize.ReduceAboveThirtyClampsTheShift`: `red:31` and `red:64` on 400×300 give `w == 1` and `h == 1`. Regression it catches: `1 << reduce` with `reduce >= 31`. Run it before the fix and record the result.
- [ ] In `SipiSize::get_size`, set `exact_match_w` (`exact_match_h`) to `false` when `nx > img_w` (`ny > img_h`) with upscaling allowed.
- [ ] In the `REDUCE` case, clamp the shift to 30 before computing `sf`.
- [ ] In `test/e2e/tests/iiif_compliance.rs`, make `size_upscale_exact` require status 200 and decode the body with `image::load_from_memory`, asserting 1024×1024. Run `bazel test //test/e2e:iiif_compliance --test_output=streamed` before the fix (expect 512×512) and after. If the server answers 501, record why in the PR and keep the dimension check for the 200 case.
- [ ] Benchmark (Technical Considerations): tier `decode`, filter `'jp2|small_xy'`, and tier `parse`, filter `ParseSize`. Record both runs and the comparisons for the PR.
- [ ] `just bazel-rustfmt-check` and `just bazel-clippy-check` green; `just bazel-test` green.
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

#### Phase 4: The fuzzing guide states the codec harness's decode cap (DEV-8542)

depends on: none

- [ ] In `docs/src/development/fuzzing.md` § The decode-size budget, state the cap as `kMaxHarnessDecodeBytes`, 64 MiB, and the reason the harness's comment gives (`codec_fuzz_harness.h:133-140`). Check the rest of the file for other mentions of the figure.
- [ ] `grep -n '512 MiB' docs/src/development/fuzzing.md` returns nothing; `just docs-build` green.
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

## Tabs

Up to 4 units in parallel.

```yaml
plan_branch: plan/fuzz-followups
max_parallel: 4
units:
  - unit: tiff-pyramid
    phases: [1]
    depends_on: []
    base: plan
    branch: impl/fuzz-followups-tiff-pyramid
  - unit: j2k-teardown
    phases: [2]
    depends_on: []
    base: plan
    branch: impl/fuzz-followups-j2k-teardown
  - unit: size
    phases: [3]
    depends_on: []
    base: plan
    branch: impl/fuzz-followups-size
  - unit: fuzz-doc
    phases: [4]
    depends_on: []
    base: plan
    branch: impl/fuzz-followups-fuzz-doc
  - unit: final
```

## Human Actions

| Id | Action | Who | When | Why not the agent |
|----|--------|-----|------|-------------------|
| H1 | Read the plan PR, then answer the start card | Ivan Subotic | before start | Accepting the plan is the owner's |
| H2 | Run `gh stack merge --rebase <top PR>` on the plan's top PR | Ivan Subotic | after ship | Merging is the owner's |
| H3 | Ask the operators to deploy the release that carries the fixes | Ivan Subotic | after ship | Deploying is operator-only (CLAUDE.md, Infrastructure boundary) |

## Requirements

- REQ-1 (Unwanted-behaviour): If a sized read selects a TIFF pyramid level whose samples per pixel, bits per sample or planar configuration differs from the first IFD's, then `SipiIOTiff` shall reject the read with `ErrorCode::kMalformedInput` before decoding any pixel. Check: `MalformedTiff.PyramidLevelBitDepthMismatchRejectsCleanly` and `…TiledRejectsCleanly`, also under the CI `asan-ubsan` job, and the `pyramid_level_bps_mismatch.tif` seed replayed by `//src/format_handlers/fuzz:tiff_decode_fuzz`; `SipiIoTiff.PyramidLevelsStillDecode` shows valid pyramids unaffected.
- REQ-2 (Unwanted-behaviour): If Kakadu throws from the stripe decompressor's `finish()` during `SipiIOJ2k::read_image`, then `read_image` shall return `ErrorCode::kMalformedInput` without terminating the process. Check: there is no reproducer (Technical Considerations), so the check is structural: `grep -n 'finish()' src/format_handlers/cpp/SipiIOJ2k.cpp` lists only calls inside a `try` whose catch stores the exception, or inside `teardown()`'s own `try`; the phase review confirms it. `J2kErrorText.RejectedMidDecodeFailsCleanly` stays green.
- REQ-3 (Ubiquitous): The `read_image` teardown guard shall let no exception escape its destructor. Check: structural, as for REQ-2: the only Kakadu call in `teardown()` that reports through the error handler on a normal teardown (`finish()`) is inside a `try`; the phase review confirms it.
- REQ-4 (Ubiquitous): Each Kakadu teardown guard in `SipiIOJ2k.cpp` shall have a distinct name. Check: `grep -n 'struct Kdu.*Teardown' src/format_handlers/cpp/SipiIOJ2k.cpp` lists two different names.
- REQ-5 (Unwanted-behaviour): If a `^w,h` size has a side larger than the image, then `SipiSize::get_size` shall return `redonly == false` and the requested width and height. Check: `SipiSize.PixelsXyUpscaleIsNotReduceOnly`, and `size_upscale_exact` decoding 1024×1024 from `lena512.jp2`.
- REQ-6 (Unwanted-behaviour): If a `red:N` size has `N >= 31`, then `SipiSize::get_size` shall compute the reduced size without an out-of-range shift. Check: `SipiSize.ReduceAboveThirtyClampsTheShift`, also under the CI `asan-ubsan` job.
- REQ-7 (Ubiquitous): The fuzzing guide shall state the codec harness's decode cap as `kMaxHarnessDecodeBytes` and its value. Check: `grep -n 'kMaxHarnessDecodeBytes' docs/src/development/fuzzing.md` shows 64 MiB, and `grep -n '512 MiB' docs/src/development/fuzzing.md` returns nothing.

## Out of Scope

- `PIXELS_X` and `PIXELS_Y` with a side above the image return `reduce_p = -1` (`SipiSize.cpp` `PIXELS_X`, the `sf_w /= 2; reduce_w--` after a loop that never ran). Both consumers tolerate it: `select_pyramid_level` returns level 0 for `reduce <= 0`, and `SipiIOJ2k::read_image` clamps a negative reduce to 0 (727). Not changed here.
- Bounding `red:N` at parse time in the C++ parser, the CLI and the seam.
- Sizing TIFF buffers from each level's own tags.
- Rejecting a pyramid level whose photometric interpretation differs from the first IFD's.
- A `red:N` value too large for `int`, which wraps to 0 at parse time.
- The 184-byte Kakadu leak in the J2K fuzz legs (DEV-7620) and the related unit-test leak (DEV-8116).
- Deploying the fixes.

## Normative Sources

1. The owner's decisions:
   - 2026-12-10: Kakadu is licensed and its source is private, so plans, commits and PRs name its API and never quote its source or name its files; the fix PRs need not hide what they fix.
   - 2026-12-11: plan DEV-8537, DEV-8538 and DEV-8540 to DEV-8543 together with eng-plan-rex.
2. DEV-8537, DEV-8538, DEV-8540, DEV-8541, DEV-8542 and DEV-8543 in Linear (team DEV).
3. CLAUDE.md and CONVENTIONS.md (Scope Discipline, the commit rules, the benchmark rule, the Rust lint gates).
4. `docs/src/development/fuzzing.md`: the harness feeds only inputs the production boundary can produce; a finding's reproducer goes into the corpus.
5. Kakadu's API documentation for `kdu_thread_entity::handle_exception`, `kdu_stripe_decompressor::finish` and `kdu_stripe_decompressor::reset`.
6. The learnings named in References.

## Dependencies & Risks

- **DEV-8537 may not reproduce as an overflow on macOS without ASan.** The tests assert `kMalformedInput`, so they fail before the fix either way. The CI `asan-ubsan` job is where the overflow is visible.
- **DEV-8540 changes no other test.** The approval tests use no upscaling size, and `size_upscale_exact` is the only `^w,h` e2e case. A `^w,h` with one side larger and the other reduced already returned `redonly = false`, and is unchanged.
- **DEV-8538 has no reproducer.** If the phase review finds a Kakadu call in `teardown()` other than `finish()` that can raise on a normal teardown, the unit sends a decision card rather than adding a `catch (...)`.
- **The four units touch disjoint files** except `SipiIOJ2k.cpp` (Phase 2 only), so stacking needs no conflict resolution.

## Success Metrics

- All seven requirement checks pass in CI, the `asan-ubsan` job included.
- `size_upscale_exact` decodes 1024×1024 where it decoded 512×512 before the fix.
- The benchmark runs show no significant delta (CLAUDE.md decision rule).

## References

- `src/format_handlers/cpp/SipiIOTiff.cpp`: `set_geometry` 1150-1156, `read_resolutions` 1030-1051, `select_pyramid_level` 1053-1070, level selection 1497-1503, `read_standard_data` 657 (guard 708, `memcpy` 745 and 778), `read_tiled_data` 877 (943, 958, 964, 991).
- `src/format_handlers/cpp/SipiIOJ2k.cpp`: `KduReadTeardown` 496-523, `decompressor.start` catch 1034, `pull_stripe` catches 1073, 1103, 1133, explicit `finish()` 1141 and 1145, `scale_with` skipped on `redonly` 1191, `read_shape` guard 1225-1242.
- `src/iiifparser/cpp/value_objects/SipiSize.cpp`: `red:N` parse 52-58, `PIXELS_XY` 165-226, `REDUCE` shift 341.
- `src/iiifparser/rust/parse.rs:173-176` (`^` sets upscaling), 202-216 (`red:N` unreachable from a URL).
- `test/e2e/tests/iiif_compliance.rs:1326-1342` (`size_upscale_exact`).
- `src/format_handlers/fuzz/codec_fuzz_harness.h:109`, 133-141, 226-245.
- `test/unit/fixtures/generate_malformed_images.cpp:34-42` (the generator table).
- Learnings: `docs/learnings/architecture/kakadu-teardown-order-and-pod-templates-accepting-std-string.md` (Gotcha 3), `docs/learnings/testing/fuzz-finding-outside-the-boundary-domain-is-a-harness-bug.md`, `docs/learnings/debugging/fuzz-leg-reports-one-finding-at-a-time.md`.

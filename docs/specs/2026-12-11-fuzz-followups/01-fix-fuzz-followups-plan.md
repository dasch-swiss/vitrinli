---
title: "fix: six follow-ups from the fuzz-findings review (TIFF pyramid overflow, Kakadu finish, upscaling size, red:N shift, fuzzing guide)"
type: fix
date: 2026-12-11
author: "Ivan Subotic"
status: implemented
repository: dasch-swiss/vitrinli
repositories: []
linear: DEV-8537, DEV-8538, DEV-8540, DEV-8541, DEV-8542, DEV-8543
---

# fix: six follow-ups from the fuzz-findings review

## Overview

The reviews of the fuzz-findings stack (PRs #875 to #879) found six more defects. This plan fixes all six in four units:

- **DEV-8537 (High, security):** a pyramid TIFF whose selected level has a higher bit depth than the first IFD overflows the decode buffer.
- **DEV-8540 (High, a bug in production):** a `^w,h` request with a side larger than the image is marked reduce-only. A JPEG 2000 source is then served at its own size, not the requested size.
- **DEV-8538:** a Kakadu error from the stripe decompressor's `finish()` in `SipiIOJ2k::read_image` can escape and terminate sipi.
- **DEV-8543:** `SipiIOJ2k.cpp` has two different local structs named `KduReadTeardown`.
- **DEV-8541:** `red:N` with `N >= 31` makes `SipiSize::get_size` shift out of range.
- **DEV-8542:** the fuzzing guide states the codec harness's decode cap as 512 MiB; the constant is 64 MiB.

## Problem Statement / Motivation

DEV-8537 is a heap overflow a crafted file plus a sized IIIF request can reach. DEV-8540 is a visible production bug: `lena512.jp2/full/^1024,1024/0/default.jpg` returns a 512×512 image, and the existing e2e test checks only the status code. DEV-8538 has no reproducer, but its outcome would be the same process crash DEV-8535 fixed. DEV-8541, DEV-8542 and DEV-8543 are small and are fixed while their code is fresh.

## Proposed Solution

**DEV-8537.** `read_image` sizes the buffer and picks its element type from the first IFD (`set_geometry` at `src/format_handlers/cpp/SipiIOTiff.cpp:1150-1156`). After `select_pyramid_level` and `TIFFSetDirectory(tif, level)` (1499-1500), it reuses those values (1503). `read_standard_data` and `read_tiled_data` re-read the level's own tags (665-673, 890-922). Their size guards (708, 958) count elements, not bytes:

- An 8-bit first IFD and a 16-bit level of the same sample count pass the guard. The strip path's 16-bit `memcpy` (745, and 781 for separate planes) then writes twice the row width into a `uint8_t` buffer.
- In the tiled path, `tilebuf` is `plane_elems = tile_size >> 1` elements of `uint8_t` (943, 964), but `TIFFReadTile` (991) writes `tile_size` bytes.

The fix is at the point the level is selected. For a level other than 0, `read_image` checks the result of `TIFFSetDirectory(tif, level)` (ignored today). It then reads the level's bits per sample the way the readers do (`TIFF_GET_FIELD` default 8) and compares its **decoded element width** with the first IFD's: 1 to 8 bits decode into `uint8_t`, 12 and 16 into `uint16_t` (the `ps` switch at 1528-1540 and `psiz` in the readers). If the widths differ, it returns `kMalformedInput` naming the level and both bit depths, before any pixel is decoded. The issue's Expected section chose rejection, and so does this plan.

Why only the element width. The check rejects exactly the shapes the decode cannot handle, and nothing else:

- **Bit depth across classes is the only unguarded case.** A first IFD at 8 bits and a level at 12 or 16 overflows: the 12- and 16-bit `memcpy` calls of all four strip branches (742-861) write `psiz = 2` bytes per sample into a `uint8_t` buffer, and the tiled path's `tilebuf` holds `tile_size >> 1` bytes (943, 964) while `TIFFReadTile` writes `tile_size` (991). The reverse, a 16-bit first IFD and an 8-bit level, stays in bounds but fills the buffer with half-written samples. Both are rejected.
- **Bit depth inside one class is safe and correct.** A 1-bit or 4-bit level under an 8-bit first IFD, or the reverse, is expanded to 8 bits by `one2eight` or `four2eight` into the same `uint8_t` buffer. Bitonal masters with 8-bit grey overviews are a real producer shape. Comparing the raw tag would reject them, and would also misfire on a first IFD with no BitsPerSample tag (read_image defaults it to 1 at 1153, the readers to 8).
- **Samples per pixel is already rejected.** Both readers compare the buffer's element count with the level's own `nc` (708, 958) and return `kMalformedInput`. The new check does not repeat it.
- **Planar configuration is safe.** Both readers read it per level (660, 880) and size their own planar buffers (`inbuf` from `out.size()`, `planebuf` from `plane_elems`). Rejecting a mismatch would fail a file that decodes correctly today.
- **Photometric interpretation and compression are not compared.** They do not affect buffer sizes. The readers apply the level's own photometric to 1-bit and 4-bit data, and `set_jpeg_colormode_if_jpeg` (1026, called after the switch at 1501) makes every JPEG level decode to RGB.

**JPEG-compressed pyramids are never rejected.** JPEG in TIFF stores 8 (or 12) bits per sample, contiguous, the same samples per pixel at every level. What varies between JPEG levels, or between a JPEG level and an uncompressed one, is the photometric interpretation (YCbCr against RGB), the subsampling and the compression. None of those is compared. A JPEG pyramid that this check rejects needs a 12-bit JPEG level under an 8-bit first IFD, which overflows exactly like any other 12-bit level and is rightly rejected; a 12-bit first IFD is already refused as unsupported by the `ps` switch. Phase 1 proves this with test-time pyramids, because the repository holds no JPEG pyramid: the only multi-IFD fixture in the test graph is `test/_test_data/images/unit/lena512_pyramid.tif` (uncompressed, 8-bit grey, tiled), and the `pyr-*.tif` images are benchmark fixtures from the `dsp-ci-assets` release that only `just bench` fetches.

**DEV-8538 and DEV-8543.** In `read_image`, the two explicit `decompressor.finish()` calls (1141 in the unsupported-bps `default:` case, 1145 after the switch) sit outside any `try`, and the guard's `teardown()` (505-520) calls `finish()` itself when the decompressor is still active.

- The success-path `finish()` moves into a `try`. Its `catch (kdu_exception &exc)` stores `exc` in the guard and returns `kMalformedInput`, the same shape as the `pull_stripe` catches (1072-1077).
- The `default:` case drops its explicit `finish()`. The guard finishes the active decompressor.
- In `teardown()`, the guard's own `finish()` (515) sits in a `try`. Its `catch (kdu_exception &e)` runs `if (env.exists()) { env.handle_exception(e); env.destroy(); }` and then `decompressor.reset()`, the same order as the recorded-exception branch (509-513), which is unchanged. Teardown then continues with the codestream and the source.
- After the success-path `finish()` throws, its catch stores `exc`, so `teardown()` takes the recorded-exception branch. With worker threads, that branch resets the decompressor. Single-threaded (`env` absent), the branch is skipped and the guard's `is_active()` check may call `finish()` once more, now inside the new `try`. Kakadu's API documentation describes a repeated `finish()` as harmless, and the Kakadu teardown learning records a single-threaded `finish()` after an exception as clean in 20 of 20 runs. Either way no second throw escapes. The single-threaded path runs only where `kdu_get_num_processors()` reports fewer than 2 cores (`kakadu_thread_count`, `SipiIOJ2k.cpp:81-86`); every multicore host, production and CI included, reads threaded.
- No other call in `teardown()` is known to report through Kakadu's error handler on a normal teardown; Kakadu's API documentation is silent on `env.destroy()`, `codestream.destroy()` and the `close()` calls (Dependencies & Risks).
- The `read_shape` guard (1225-1242), which tears down only the codestream and its source, is renamed `KduCodestreamTeardown`. The `read_image` guard keeps its name, which `ARCH-MAP.md` and the Kakadu teardown learning use.

**DEV-8540.** In the `PIXELS_XY` case of `SipiSize::get_size` (`src/iiifparser/cpp/value_objects/SipiSize.cpp:165-226`), a side larger than the image with upscaling allowed leaves `exact_match_w` or `exact_match_h` at `true`. Both sides larger, or one larger and one an exact reduce-0 match (`^1024,512` or `^512,1024` on 512×512), give `redonly = true`. `SipiIOJ2k::read_image` then skips `scale_with` (1191). The other readers scale whenever the size is not `FULL`, so only JPEG 2000 sources serve the wrong size. The fix sets the exact-match flag to `false` for a side larger than the image.

**DEV-8541.** `red:N` is parsed at `SipiSize.cpp:52-58` with only a lower bound. The `REDUCE` case computes `1 << reduce` (341). The fix clamps `reduce` to 30 at the top of the `REDUCE` case, so both the shift (341) and `reduce_p = std::min(reduce, max_reduce)` (345) see the clamped value; a `reduce_p` of 31 or more would otherwise reach the readers. A shift of 30 already gives 1×1 for any image the dimension cap admits (`kMaxDecodeDim` is 2^17, `src/image/cpp/SipiIO.h:32`). A value too large for `int` wraps in the `static_cast` at 57 and becomes 0 at 58; that is not changed here. The production Rust parser does not produce `red:N` from a URL (`src/iiifparser/rust/parse.rs:202-204`); the path is reachable through `sipi convert --reduce` and the seam and `SipiSize(int)` constructors.

**DEV-8542.** `docs/src/development/fuzzing.md:117-118` says 512 MiB. `kMaxHarnessDecodeBytes` (`src/format_handlers/fuzz/codec_fuzz_harness.h:141`) is 64 MiB. The guide names the constant and its value.

## Alternative Approaches Considered

| Option | Why not |
|---|---|
| DEV-8537: ignore a mismatched level and decode from the first IFD | `select_pyramid_level` maps a vector index to an IFD index, so dropping entries breaks the mapping, and the issue's Expected section asks for rejection of what is a malformed or crafted file. |
| DEV-8537: compare samples per pixel, raw bits per sample and planar configuration (the first draft of this plan) | Samples per pixel is already rejected by the readers' element-count guards. Raw bit depth rejects bitonal pyramids with 8-bit overviews, which decode correctly. Planar configuration is handled per level. Each would fail valid files with no safety gain. |
| DEV-8537: also reject a level whose photometric interpretation differs | Photometric does not affect buffer sizes, and JPEG-compressed pyramids differ in it per level (YCbCr against RGB); rejecting would fail valid files with no safety gain. |
| DEV-8537: on a mismatch, decode from level 0 instead of rejecting | Hides a malformed file behind a slower correct-looking answer, and the issue's Expected section chose rejection. No valid producer shape reaches the check, so a fallback would only serve crafted files. |
| DEV-8537: size the buffer from each level's own tags | The image's channel count and bit depth are set once from the first IFD and flow into the colour pipeline, the ICC handling and the writers. A level that changes them mid-read is not a supported shape. |
| DEV-8538: wrap every Kakadu call in the guard in `catch (...)` | Swallowing an unknown exception in a destructor hides state the process cannot reason about. `finish()` is the one teardown call known to reach Kakadu's error handler; the others are a phase-review question (Dependencies & Risks). |
| DEV-8540: make `SipiIOJ2k` scale whenever the decoded size differs from the request | Fixes one caller and leaves `get_size` returning a wrong `redonly`, which `compute_decode_dims` also stores. |
| DEV-8541: reject `red:N` above a limit in each constructor | Four entry points feed the `REDUCE` case (the string parser, `SipiSize(int)`, the seam constructor, and `sipi convert --reduce`). One clamp at the only shift covers all four, the same way `select_pyramid_level` clamps at 31 (`SipiIOTiff.cpp:1058`). |

## Technical Considerations

- **Kakadu is licensed and its source is private.** Commits, PRs, tests and comments name its API (`kdu_stripe_decompressor::finish`, `kdu_thread_env::handle_exception`) and never quote its source or name its files.
- **Hot-path benchmark rule (CLAUDE.md).** Every unit that changes `src/format_handlers/*` or `iiifparser` records a before/after run on the same `-c opt` binary, following `docs/src/development/benchmarking.md` § The before/after workflow: `just bench <tier> --benchmark_filter=<filter> --benchmark_repetitions=20 --benchmark_out=<scratch>/before.json --benchmark_out_format=json`, the same with `after.json` after the change, then `just bench-compare <scratch>/before.json <scratch>/after.json`. The tiers and filters are named in each phase. `decode_thumb` on the `pyr_*` TIFFs selects a pyramid level, so it covers the DEV-8537 check. Expect no significant delta. A green delta above the baseline CV is a phase-review finding. Units run in parallel on one machine, so a baseline CV above 2% is recorded in the PR, not a finding; the `decode` tier fetches the `sipi-bench-fixtures-v1` release from `dsp-ci-assets` through `gh`, the same authentication every build already needs for Kakadu. Phase 2's change is on the teardown path only; its run is expected to be noise.
- **The DEV-8538 path has no reproducer, and none is planned.** The DEV-8535 input throws in `pull_stripe`, not in `finish()`. Kakadu documents `finish()` as returning a status, not throwing; a throw can only come from an error-level message through `KduSipiError::flush` (`SipiIOJ2k.cpp:337-358`), and no input is known to raise one after every stripe was pulled. An injected-throw seam would wrap the Kakadu calls in an abstraction the change does not otherwise need (CLAUDE.md, Scope discipline). The `try` blocks are defensive code at a process-crash boundary. The proof is the phase review, plus `J2kErrorText.RejectedMidDecodeFailsCleanly` (threaded) and the J2K fuzz corpus replay staying green.
- **Fixtures.** `test/unit/fixtures/generate_malformed_images.cpp` writes only single-IFD TIFFs today. The new emitters (Phase 1) write a second directory with `TIFFWriteDirectory`. Level 1 is half the first IFD's size, so `SipiSize("32,32")` on a 64×64 file gives `reduce = 1` and selects it. Fixtures and corpus seeds are Git LFS. Each fixture gets a README row in `test/_test_data/images/malformed/README.md`.
- **Fuzz seed.** The codec harness's 16-byte header carries region and size (`codec_fuzz_harness.h:109`, 226-245). A seed with `size_w = size_h = 32` followed by the strip fixture's bytes drives the harness into the mismatched level.
- **Rust gates.** The DEV-8540 e2e change is Rust: run `just bazel-rustfmt-check` and `just bazel-clippy-check` before committing it.
- **Commits.** One commit per module per phase: `fix(format_handlers)` for Phases 1 and 2, `fix(iiifparser)` for Phase 3 (its e2e test is about that concern), `docs(format_handlers)` for Phase 4. Fixtures, README rows, corpus seeds, tests and the learning edit go in their phase's one commit, never a separate `test(...)` or `docs(...)` commit.

## Implementation Phases

#### Phase 1: A pyramid TIFF level of a different element width is rejected; valid pyramids, JPEG ones included, still decode (DEV-8537)

depends on: none

- [ ] Add three emitters to `test/unit/fixtures/generate_malformed_images.cpp`, each a 64×64 first IFD and a 32×32 second IFD written with `TIFFWriteDirectory`, 1 sample: `tiff_pyramid_level_bps_mismatch.tif` (strips, 8-bit then 16-bit), `tiff_pyramid_level_bps_mismatch_tiled.tif` (the same with 16×16 tiles) and `tiff_pyramid_level_bps_narrower.tif` (strips, 16-bit then 8-bit). Generate them with `bazel run //test/unit/fixtures:generate_malformed_images -- test/_test_data/images/malformed/`, commit them through Git LFS, and add their README rows to `test/_test_data/images/malformed/README.md`.
- [ ] Add `MalformedTiff.PyramidLevelBitDepthMismatchRejectsCleanly`, `MalformedTiff.PyramidLevelBitDepthMismatchTiledRejectsCleanly` and `MalformedTiff.PyramidLevelNarrowerBitDepthRejectsCleanly` to `src/format_handlers/cpp/malformed_tiff_test.cpp`. Each reads its fixture with `SipiSize("32,32")` and expects `kMalformedInput`. Regressions they catch: the strip `memcpy` and the tiled `TIFFReadTile` writing past a buffer sized for 8-bit samples, and a 16-bit buffer half filled from an 8-bit level. Run them before the fix and record each result (a wrong success, a crash, or an ASan report).
- [ ] Add `src/format_handlers/cpp/tiff_pyramid_level_test.cpp` to the `formats_test` sources (add `@tiff//:tiff` to its deps if the include needs it). It writes each pyramid with libtiff into `TEST_TMPDIR` at test time, as `tiff_codecs_test.cpp` does, so no binary fixture is needed. `TiffPyramidLevel.ValidPyramidsDecodeAtEveryLevel` reads each after `SipiIOTiff::initLibrary()` with no size (level 0), `SipiSize("32,32")` (level 1) and `SipiSize("16,16")` (level 2). For each read it asserts success, the requested dimensions, that `tiff_pyramid_reduced_decodes_total` advanced by one for levels 1 and 2, and the level's pixel value. Dimensions alone prove nothing, because `read_image` scales to the requested size whatever level it decoded, so each level is filled with its own flat colour (tolerance 3 for JPEG levels). The pyramids, each 64×64, 32×32, 16×16 RGB 8-bit unless named, `ROWSPERSTRIP` 16 for strips:
  - JPEG YCbCr at every level (`PHOTOMETRIC_YCBCR`, `JPEGQUALITY` 90, `TIFFTAG_JPEGCOLORMODE` set to `JPEGCOLORMODE_RGB` before writing; libtiff's default 2×2 subsampling), tiled 16×16 at level 0 and in strips below;
  - mixed: a JPEG YCbCr level 0, an uncompressed RGB level 1, a `COMPRESSION_ADOBE_DEFLATE` RGB level 2 (photometric and compression differ per level);
  - bitonal: a 1-bit MINISBLACK level 0 in strips (the tiled reader takes only 8 and 16 bits) and 8-bit grey levels below (same element width, different bit depth);
  - planar: a contiguous level 0, an `ADOBE_DEFLATE` `PLANARCONFIG_SEPARATE` level 1 and an uncompressed separate level 2, so both separate branches of `read_standard_data` run.
  A scratch libtiff program wrote and read all four during the review, and a trace of `read_image` predicts all four decode at the plan commit, so this test is a regression guard for the fix, not a reproducer.
  Regression it catches: the new check rejecting a valid pyramid, JPEG-compressed ones in particular. Write and run it before the fix; a case that already fails at the plan commit is a separate defect, recorded in the PR and dropped from the test, never fixed by widening this phase. `SipiImage.PyramidTiffReadsFullAndReduced` (`src/image/cpp/sipiimage_test.cpp:84`, on `lena512_pyramid.tif`) must stay green.
- [ ] In `SipiIOTiff::read_image`, capture the first IFD's decoded element width (bits per sample ≤ 8 against 12 or 16) next to `set_geometry` (1150-1156). For a level other than 0, check the result of `TIFFSetDirectory(tif, level)` and return `kMalformedInput` when it fails. Read the level's bits per sample with `TIFF_GET_FIELD` and default 8, as the readers do, and return `kMalformedInput` naming the level and both bit depths when its element width differs. Compare nothing else (Proposed Solution).
- [ ] Commit the seed `src/format_handlers/corpus/tiff/pyramid_level_bps_mismatch.tif` (LFS): the 16-byte harness header (`codec_fuzz_harness.h:109`) with full region and `size_w = size_h = 32`, then the strip fixture's bytes. Run `bazel test //src/format_handlers/fuzz:tiff_decode_fuzz`.
- [ ] Benchmark (Technical Considerations): tier `decode`, filter `pyr_`. Record both runs and the comparison for the PR.
- [ ] `just bazel-test` green. The phase edits `src/format_handlers/BUILD.bazel`, so `just bazel-build` and `just bazel-coverage` are green too (CLAUDE.md, Build completeness invariant).
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

#### Phase 2: No Kakadu error from a JPEG 2000 read's teardown escapes, and each guard has its own name (DEV-8538, DEV-8543)

depends on: none

- [ ] In `SipiIOJ2k::read_image`, move the success-path `decompressor.finish()` into a `try` whose `catch (kdu_exception &exc)` stores `exc` in `kdu_teardown` and returns `kMalformedInput` with a "stripe decompressor finish failed" message.
- [ ] Drop the explicit `decompressor.finish()` from the unsupported-bps `default:` case.
- [ ] In `KduReadTeardown::teardown()`, wrap the guard's own `finish()` (515) in a `try` whose `catch (kdu_exception &e)` runs the recorded-exception abort order: `if (env.exists()) { env.handle_exception(e); env.destroy(); }`, then `decompressor.reset()`. Then continue the rest of the teardown. The recorded-exception branch (509-513) is unchanged.
- [ ] Rename the `read_shape` guard to `KduCodestreamTeardown`, with no behaviour change, and the comment in `read_shape` that names it (`SipiIOJ2k.cpp:1359`). The comments at 484, 645 and 656, `ARCH-MAP.md:132` and the learning name the `read_image` guard and stay.
- [ ] Update the "open follow-up" in `docs/learnings/architecture/kakadu-teardown-order-and-pod-templates-accepting-std-string.md` (Gotcha 3) to the end state.
- [ ] Benchmark (Technical Considerations): tier `decode`, filter `'jp2|small_xy'`. Record both runs and the comparison for the PR.
- [ ] `just bazel-test` green, with `J2kErrorText.RejectedMidDecodeFailsCleanly` (also run with `--runs_per_test=20`, the concurrency check the Kakadu teardown learning asks for) and `bazel test //src/format_handlers/fuzz:j2k_decode_fuzz //src/format_handlers/fuzz:j2k_roundtrip_fuzz` passing.
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

#### Phase 3: An upscaling `^w,h` is never reduce-only, and `red:N` never shifts out of range (DEV-8540, DEV-8541)

depends on: none

- [ ] Add `SipiSize.PixelsXyUpscaleIsNotReduceOnly` to `src/iiifparser/cpp/value_objects/sipisize_test.cpp`: `^1024,1024`, `^1024,512` and `^512,1024` on 512×512 give `redonly == false`, `reduce == 0`, and the requested `w` and `h`. Regression it catches: a side above the image counted as an exact reduce match. Run it before the fix and record the failure.
- [ ] Add `SipiSize.ReduceAboveThirtyClampsTheShift`: `red:31` and `red:64` on 400×300 give `w == 1`, `h == 1` (`ceilf` at 345-346 keeps them at 1) and `reduce_p == 30`. Regression it catches: `1 << reduce` with `reduce >= 31`, and a `reduce_p` above 30 handed to the readers. The `reduce_p` assertion fails before the fix on any build (it is 31 and 64 today); the shift itself is undefined behaviour that only the CI `asan-ubsan` job reports.
- [ ] In `SipiSize::get_size`, set `exact_match_w` (`exact_match_h`) to `false` when `nx > img_w` (`ny > img_h`) with upscaling allowed.
- [ ] In the `REDUCE` case, clamp `reduce` to 30 once, before both `sf = 1 << reduce` (341) and `reduce_p = std::min(reduce, max_reduce)` (345 area).
- [ ] In `test/e2e/tests/iiif_compliance.rs`, make `size_upscale_exact` require status 200 and decode the body with `image::load_from_memory`, asserting 1024×1024. The e2e crate already depends on `image` (`test/e2e/BUILD.bazel:58`), and no e2e config restricts upscaling, so the `|| 501` hedge goes. Run `bazel test //test/e2e:iiif_compliance --test_output=streamed` before the fix (expect 512×512) and after.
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

- REQ-1 (Unwanted-behaviour): If a sized read selects a TIFF pyramid level whose bits per sample decode to a different element width (8-bit against 16-bit samples) than the first IFD's, then `SipiIOTiff` shall reject the read with `ErrorCode::kMalformedInput` before decoding any pixel. Check: the three `MalformedTiff.PyramidLevel…` tests, also under the CI `asan-ubsan` job, and the `pyramid_level_bps_mismatch.tif` seed replayed by `//src/format_handlers/fuzz:tiff_decode_fuzz`.
- REQ-1a (Ubiquitous): `SipiIOTiff` shall decode every level of a pyramid whose levels differ only in photometric interpretation, compression, planar configuration or bit depth within one element width, JPEG YCbCr pyramids included. Check: `TiffPyramidLevel.ValidPyramidsDecodeAtEveryLevel` and `SipiImage.PyramidTiffReadsFullAndReduced`.
- REQ-2 (Unwanted-behaviour): If Kakadu throws from the stripe decompressor's `finish()` during `SipiIOJ2k::read_image`, then `read_image` shall return `ErrorCode::kMalformedInput` without terminating the process. Check: there is no reproducer (Technical Considerations), so the check is structural: `grep -n 'finish()' src/format_handlers/cpp/SipiIOJ2k.cpp` lists exactly two calls (the success path and `teardown()`), each inside a `try` block, and no comment contains the literal `finish()`; the phase review confirms the enclosing blocks. `J2kErrorText.RejectedMidDecodeFailsCleanly` stays green.
- REQ-3 (Ubiquitous): The `read_image` teardown guard shall let no exception escape its destructor. Check: structural, as for REQ-2: `finish()`, the one call in `teardown()` known to reach the error handler, is inside a `try`; the phase review confirms it and checks the other teardown calls (Dependencies & Risks).
- REQ-4 (Ubiquitous): Each Kakadu teardown guard in `SipiIOJ2k.cpp` shall have a distinct name. Check: `grep -n 'struct Kdu.*Teardown' src/format_handlers/cpp/SipiIOJ2k.cpp` lists two different names.
- REQ-5 (Unwanted-behaviour): If a `^w,h` size has a side larger than the image, then `SipiSize::get_size` shall return `redonly == false` and the requested width and height. Check: `SipiSize.PixelsXyUpscaleIsNotReduceOnly`, and `size_upscale_exact` decoding 1024×1024 from `lena512.jp2`.
- REQ-6 (Unwanted-behaviour): If a `red:N` size has `N` from 31 to `INT_MAX`, then `SipiSize::get_size` shall compute the reduced size without an out-of-range shift and return `reduce_p` of at most 30. Check: `SipiSize.ReduceAboveThirtyClampsTheShift`, also under the CI `asan-ubsan` job.
- REQ-7 (Ubiquitous): The fuzzing guide shall state the codec harness's decode cap as `kMaxHarnessDecodeBytes` and its value. Check: `grep -n 'kMaxHarnessDecodeBytes' docs/src/development/fuzzing.md` shows 64 MiB, `grep -n '512 MiB' docs/src/development/fuzzing.md` returns nothing, and `just docs-build` is green.

## Out of Scope

- `PIXELS_X` and `PIXELS_Y` with a side above the image return `reduce_p = -1` (`SipiSize.cpp` `PIXELS_X`, the `sf_w /= 2; reduce_w--` after a loop that never ran). Both consumers tolerate it: `select_pyramid_level` returns level 0 for `reduce <= 0`, and `SipiIOJ2k::read_image` clamps a negative reduce to 0 (727). Not changed here.
- Bounding `red:N` at parse time in the C++ parser, the CLI and the seam.
- Sizing TIFF buffers from each level's own tags.
- Comparing samples per pixel (already rejected by the readers), planar configuration, photometric interpretation or compression between pyramid levels.
- `read_resolutions` treating every IFD in the chain as a pyramid level, label and macro images included, whatever their `SubfileType`.
- A `red:N` value too large for `int`, which wraps to 0 at parse time.
- The 184-byte Kakadu leak in the J2K fuzz legs (DEV-7620) and the related unit-test leak (DEV-8116).
- Deploying the fixes.

## Normative Sources

1. The owner's decisions:
   - 2026-12-10: Kakadu is licensed and its source is private, so plans, commits and PRs name its API and never quote its source or name its files; the fix PRs need not hide what they fix.
   - 2026-12-11: plan DEV-8537, DEV-8538 and DEV-8540 to DEV-8543 together with eng-plan-rex.
   - 2026-12-11: valid JPEG-compressed pyramids must not be rejected by the DEV-8537 fix; DEV-8540 is a production bug, set to High.
2. DEV-8537, DEV-8538, DEV-8540, DEV-8541, DEV-8542 and DEV-8543 in Linear (team DEV).
3. CLAUDE.md and CONVENTIONS.md (Scope Discipline, the commit rules, the benchmark rule, the Rust lint gates).
4. `docs/src/development/fuzzing.md`: the harness feeds only inputs the production boundary can produce; a finding's reproducer goes into the corpus.
5. Kakadu's API documentation for `kdu_thread_entity::handle_exception`, `kdu_stripe_decompressor::finish` and `kdu_stripe_decompressor::reset`.
6. The learnings named in References.

## Dependencies & Risks

- **DEV-8537 may not reproduce as an overflow on macOS without ASan.** The tests assert `kMalformedInput`, so they fail before the fix either way. The CI `asan-ubsan` job is where the overflow is visible.
- **DEV-8540 changes only the `redonly` flag.** `w`, `h` and `reduce_p` are unchanged for every input, and only `SipiIOJ2k.cpp:1191` reads `redonly` (`compute_decode_dims` copies it into `reduce_only`, which only tests read). The memory estimate, the decode limits, the canonical URL and the cache key use the decode dimensions or `w`/`h`, so none moves. It changes no other test. The approval tests use no upscaling size, and `size_upscale_exact` is the only `^w,h` e2e case. A `^w,h` with one side larger and the other reduced already returned `redonly = false`, and is unchanged.
- **DEV-8538 has no reproducer.** Kakadu's API documentation does not say whether `env.destroy()`, `codestream.destroy()` or the source `close()` calls can raise through the error handler on a normal read teardown. If the phase review finds evidence that one can, the unit sends a decision card rather than adding a `catch (...)`.
- **The four units touch disjoint files** except `SipiIOJ2k.cpp` (Phase 2 only), so stacking needs no conflict resolution.

## Success Metrics

- All eight requirement checks pass in CI, the `asan-ubsan` job included.
- `size_upscale_exact` decodes 1024×1024 where it decoded 512×512 before the fix.
- The benchmark runs show no significant delta (CLAUDE.md decision rule).

## References

- `src/format_handlers/cpp/SipiIOTiff.cpp`: `set_geometry` 1150-1156, `read_resolutions` 1030-1051, `select_pyramid_level` 1053-1070, level selection 1497-1503, `read_standard_data` 657 (guard 708, 12- and 16-bit `memcpy` 742-861), `read_tiled_data` 877 (943, 958, 964, 991).
- `src/format_handlers/cpp/SipiIOJ2k.cpp`: `KduReadTeardown` 496-523, `decompressor.start` catch 1034, `pull_stripe` catches 1073, 1103, 1133, explicit `finish()` 1141 and 1145, `scale_with` skipped on `redonly` 1191, `read_shape` guard 1225-1242.
- `src/iiifparser/cpp/value_objects/SipiSize.cpp`: `red:N` parse 52-58, `PIXELS_XY` 165-226, `REDUCE` shift 341.
- `src/iiifparser/rust/parse.rs:173-176` (`^` sets upscaling), 202-216 (`red:N` unreachable from a URL).
- `test/e2e/tests/iiif_compliance.rs:1326-1342` (`size_upscale_exact`).
- `src/format_handlers/fuzz/codec_fuzz_harness.h:109`, 133-141, 226-245.
- `test/unit/fixtures/generate_malformed_images.cpp:34-42` (the generator table).
- Learnings: `docs/learnings/architecture/kakadu-teardown-order-and-pod-templates-accepting-std-string.md` (Gotcha 3), `docs/learnings/testing/fuzz-finding-outside-the-boundary-domain-is-a-harness-bug.md`, `docs/learnings/debugging/fuzz-leg-reports-one-finding-at-a-time.md`.

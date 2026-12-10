---
title: "fix: three nightly fuzz findings (CIELab TIFF overflow, Kakadu teardown crash, size reduce loop)"
type: fix
date: 2026-12-10
author: "Ivan Subotic"
status: implemented
repository: dasch-swiss/vitrinli
repositories: []
linear: DEV-8534, DEV-8535, DEV-8536
---

# fix: three nightly fuzz findings

## Overview

The nightly `fuzz.yml` job has failed on most nights since 11 November. This plan fixes three of its findings, one unit each, in parallel:

- **DEV-8534:** a CIELab TIFF that declares fewer than 3 samples per pixel makes `SipiIOTiff::read_image` read and write past the pixel buffer.
- **DEV-8535:** a JPEG 2000 file that Kakadu rejects in the middle of a decode crashes sipi with a segfault inside `kdu_codestream::destroy()`.
- **DEV-8536:** two defects in the `w,h` (`PIXELS_XY`) case of `SipiSize::get_size`.
  - `get_size` overflows `int` when the codec fuzz harness asks for a size with a zero side, which the IIIF parser never lets through.
  - The height loop tests the width counter. So when a request is smaller than a JPEG 2000 file's smallest reduce level, the reduce level comes out 0 and the file is decoded at full resolution.

## Problem Statement / Motivation

- **DEV-8534 corrupts memory.** Any user who can upload a file can trigger it.
- **DEV-8535 stops the server.** A segfault ends the whole sipi process, so one malformed file takes down image delivery for everyone until the restart.
- **DEV-8536 wastes memory and time on small JPEG 2000 requests, and adds noise to the fuzz job.** A small `w,h` thumbnail of a large JPEG 2000 file is decoded at full resolution, then scaled down. Production can't reach the overflow, but it makes the `tiff` and `jpeg` legs report undefined behaviour.
- **The nightly job hides new findings.** The fuzz job is red most nights, so a new finding is invisible.
- **The findings are already public.** The nightly fuzz job has published the stack traces and crash inputs in the public workflow logs and artifacts for weeks. The owner decided on 2026-12-10 that the fix commits and PRs need not hide what they fix.

## Proposed Solution

One unit per issue. Each unit:
- pins the defect as a regression test that fails on `main`;
- fixes it where the bad value enters;
- commits the crash input, or a crafted seed when the fuzzer's input is not needed, into the seed corpus of the target that found it.

- **DEV-8534:** reject a CIELab image whose sample count is below 3 in the TIFF reader's header checks, before any pixel is decoded. The JPEG 2000 reader sets CIELab from the colour space with any component count, so the same check runs there too. Otherwise such an image could reach the TIFF writer's CIELab loop, which has the same indexing.
- **DEV-8535:** abort the decode in the order Kakadu's API documentation prescribes for a multithreaded `kdu_stripe_decompressor`: pass the caught exception to the thread env, finish the decompressor, and only then destroy the env and the codestream. Today the code does none of this on the exception paths:
  - it never calls `handle_exception`;
  - it never `finish()`es the decompressor after a failed `pull_stripe`;
  - the decompressor is declared after the teardown guard, so on an error return its destructor runs first.

  That destructor calls `reset()`, which Kakadu documents as valid only once the thread env is destroyed or its work has finished and the codestream was terminated. Neither holds at that point: the worker threads may still hold tiles, and then `codestream.destroy()` closes them.
- **DEV-8536:**
  - **Harness:** the codec fuzz harness clamps a zero `w` or `h` to 1. The Rust IIIF parser (`src/iiifparser/rust/parse.rs`, "IIIF size … cannot be zero") and the C++ string constructor (`SipiSize.cpp`, "IIIF … cannot be zero") both reject zero. So, per `docs/src/development/fuzzing.md`, the harness feeds only inputs the production boundary can produce.
  - **Loop condition:** the `PIXELS_XY` height loop tests `reduce_h`, so a `w,h` request below the smallest level decodes at the largest available reduce level.

## Alternative Approaches Considered

| Option | Why not |
|---|---|
| Guard the CIELab pixel loop (`if (nc < 3) skip`) | That puts the check in the inner loop instead of at the boundary (CONVENTIONS.md, Scope Discipline). It would still accept the malformed image and tag it as Lab. |
| Catch the segfault, or isolate Kakadu reads in a subprocess | Treats the symptom and adds a process boundary to every read. Kakadu documents the abort sequence, so follow it. |
| Only reorder the declarations, so the decompressor outlives the guard | `reset()` would then close tiles on a codestream that has already been destroyed. The new order is needed, but on its own it does not fix the crash: the exception must reach the env, and `finish()` must run inside the guard while the env is alive. |
| `SipiSize::get_size` rejects a zero size | Validation below the boundary. Both parsers already reject zero, and `serve_image.cpp` `rebuild_size` builds sizes only from parsed values. A second check would be defense in depth (CONVENTIONS.md, Scope Discipline). |
| Fix only the loop condition for DEV-8536 | Does not remove the reported overflow. The width loop overflows too (UBSan at `SipiSize.cpp:178` as well as `:201`), and TIFF, PNG and JPEG pass `reduce = -1`, which `get_size` turns into `INT_MAX`. So no reduce bound stops a loop whose target side is 0. |
| One unit for all three fixes | They touch independent code with no shared contract. Parallel units finish sooner, and each PR reviews on its own. |

## Technical Considerations

- **DEV-8534, the check:**
  - Add `validate_cielab_channels(nc, filepath)` as an `inline` function next to `validate_decode_dims` in `src/image/cpp/SipiIO.h`.
    - It returns `std::expected<void, SipiValueError>`, marked `[[nodiscard]]`.
    - It fails with `ErrorCode::kMalformedInput` when `nc < 3`, and the message names `nc` and the file.
    - `nc` is the samples per pixel for TIFF and the output component count for J2K.
  - `SipiIOTiff::read_image` calls it only when the photometric tag is CIELab, right after it reads the tag (`SipiIOTiff.cpp`, the `TIFFTAG_PHOTOMETRIC` read after `validate_decode_dims`). It wraps the error with `with_tiff_diagnostic` like the other header errors.
    - This also covers `read_metadata` (`decode_pixels == false`), which today accepts such a file and tags it Lab.
    - The check runs even when the file has its own ICC profile. In that case the CIELab loop is skipped (it sits inside `if (img->getIcc() == nullptr)`), but the file is still malformed.
  - `SipiIOJ2k::read_image` calls it in the `JP2_CIELab_SPACE` case of the colour-space switch.
    - The reader takes `nc` from the codestream (`get_num_components(true)`) and `numcol` from the channel definition.
    - `jp2_channel_of` falls back to the identity mapping when a colour points at a missing component, so nothing upstream rejects 3 Lab colours over 1 component.
  - The CIELab loops in `read_image` and `write` stay as they are.
- **DEV-8534, the tests:**
  - **TIFF fixture:** add a case to `test/unit/fixtures/generate_malformed_images.cpp` that writes `tiff_cielab_one_sample.tif`: `PHOTOMETRIC_CIELAB`, `SamplesPerPixel` 1, 8 bits. libtiff writes this without complaint; it validates channel counts only for ExtraSamples. Check the file into `test/_test_data/images/malformed/` (LFS) with a README row.
  - **TIFF test:** `MalformedTiff.CieLabWithOneSampleRejectsCleanly` in `src/format_handlers/cpp/malformed_tiff_test.cpp` asserts `kMalformedInput` from both `read` and `read_metadata`. On the unfixed code both calls succeed, so the test fails without a sanitizer. Assert on the error, never on printed ICC text, which carries a wall-clock date (`docs/learnings/testing/icc-date-is-wall-clock-in-printed-metadata.md`).
  - **J2K fixture:** hand-edit a copy of a single-component JP2. Take `test/_test_data/images/unit/gray_with_icc.jp2` if it has one component, else make one with `sipi convert` from a grayscale TIFF.
    - Replace its `colr` box with an enumerated-method box for colour space 14 (CIELab). Try it first without the optional CIELab parameters, then with them if Kakadu needs them.
    - Fix the `colr` and enclosing `jp2h` box lengths.
    - `//test/_test_data:images` globs `images/**`, so the BUILD files don't change. This follows the hand-edit precedent in `test/_test_data/images/malformed/README.md` (`palette_undersized_lut.jp2`).
  - **J2K test:** `MalformedTiff.J2kCieLabOneComponentRejectsCleanly` in `src/format_handlers/cpp/malformed_tiff_test.cpp`, next to the other JP2 cases, expects `kMalformedInput` from `read`.
  - **If Kakadu rejects the edited file earlier,** the J2K check is unreachable. The unit then drops the J2K call, the fixture and the test, and says so in the commit body. Proof: on unfixed code, the edited file fails the read before the colour switch.
- **DEV-8535, the fix:**
  - **Abort sequence:** extend `KduReadTeardown` in `SipiIOJ2k::read_image` so it owns the abort sequence, in this order:
    1. if a `kdu_exception` was caught after `decompressor.start`, `env.handle_exception(exc)` when `env.exists()`;
    2. `decompressor.finish()` if it was started;
    3. `env.destroy()`;
    4. `codestream.destroy()`, `input->close()`, then `jpx_in.close()`, as today.
  - **Destruction order:** declare the decompressor before the guard, so the guard is destroyed first and the decompressor's destructor later finds it already finished, where `reset()` does nothing.
  - **A `started` flag:** the guard sets it right after `start` returns, and every explicit `finish()` clears it. So the guard finishes exactly once, and this also covers the early returns after `start` (the `checked_buf_size` failures in the `switch (bps)`).
  - **Recording the exception:** each `catch (kdu_exception& exc)` after `start` records `exc` in the guard before it returns.
  - **The `catch` around `env.create()`, `add_thread` and `start`:** it records `exc` for `handle_exception` only when `env.exists()`. It does not finish, because `started` was never set.
  - The `default:` and success paths keep their explicit `finish()`.
  - `SipiIOJ2k::read_shape` creates no env and no decompressor, so its teardown does not change.
  - **Exceptions that escape uncaught:** some Kakadu calls after `codestream.create` run outside any `try`. A `kdu_exception` from one of them leaves `read_image` uncaught. The guard still destroys the codestream, but no env or decompressor exists yet at that point. The calls are:
    - `get_comment` and `get_text`;
    - `access_siz`, `apply_input_restrictions`, `get_num_components`, `get_dims` and `get_bit_depth`;
    - `jpx_in.access_layer` and the `jpx_layer` / `jp2_colour` / `jp2_channels` / `jp2_palette` queries: `access_colour`, `access_channels`, `get_num_colours`, `get_num_luts`, `get_num_entries`, `get_space` and `get_icc_profile`;
    - `jp2_channel_of`;
    - `palette.get_lut`.
- **DEV-8535, the decision rule.** The unit records the evidence in its journal.
  1. **Reproduce.** Download `fuzz-crashes-j2k_roundtrip` from run 47978704696 (expires 2027-01-07). Replay it through the harness: copy it into `src/format_handlers/corpus/j2k/`, then `bazel test //src/format_handlers/fuzz:j2k_roundtrip_fuzz`.
     - The input starts with the harness's 16-byte region/size header.
     - For a production replay, run `just bazel-build`, then `./bazel-bin/src/cli/sipi convert` on both the whole input and the input without its header (`tail -c +17`), writing to the scratchpad.
     - The crash is a null dereference (SEGV), so it reproduces without a sanitizer.
     - If it doesn't reproduce, run `gh run list --workflow fuzz.yml --status failure -L 30`, download each run's j2k artifacts, and replay them.
     - If none reproduces, send `blocked`.
  2. **Find the throwing call** in a debugger, or by logging which `catch` runs.
     - Inside the decode `try` blocks (`start`, `pull_stripe`, `pull_upsampled`): apply the abort sequence above.
     - From an uncaught call listed above: send a decision card with the call and the crash. Recommend wrapping it in the existing `try` pattern, returning `kMalformedInput`, then retesting. Keep working on that recommendation.
  3. **The crash persists after the documented sequence:** the defect is in Kakadu. The unit does not work around it. It measures the leak it would cause by skipping `codestream.destroy()` once in a scratch build, and does not commit that build. Then it sends `blocked` with the throwing call, the crash signature and the leak size. The owner chooses the workaround:
     - accept the leak;
     - reject such files at ingest;
     - report the defect to Kakadu;
     - move JPEG 2000 decode out of process.

     Skipping the destroy is never applied unattended: every request for a stored bad file would leak again, and nothing reclaims that memory, so it would become a slow outage.
- **DEV-8536, the fix:**
  - `src/format_handlers/fuzz/codec_fuzz_harness.h`: the region/size pass clamps `size_w` and `size_h` to at least 1 before it builds the `SipiSize`. The comment cites the parsers' zero rejection.
  - `SipiSize.cpp`, `PIXELS_XY`: the height loop condition becomes `(h > ny) && (reduce_h < max_reduce)`.
  - **What the typo does:** when the width loop stops because `reduce_w` reached `max_reduce`, the height loop never runs. `reduce_h` stays 0, so `reduce_p = min(reduce_w, reduce_h) = 0`.
    - TIFF, PNG and JPEG pass `reduce = -1` (no cap), so it doesn't touch them.
    - `SipiIOJ2k::read_image` passes the file's `maximal_reduce`. A `w,h` request smaller than the smallest level therefore decodes the full resolution.
    - **Test:** `SipiSize.PixelsXyBelowSmallestLevelUsesMaxReduce` in `src/iiifparser/cpp/value_objects/sipisize_test.cpp`: a 1000x1000 image, `max_reduce` 2, size `10,10`. It expects `reduce == 2`, and the unfixed code gives 0.
    - **Goldens:** the fix changes the pixels of such J2K requests, decoded from a reduced level instead of scaled from full size. An approval or e2e golden that shifts is regenerated in the same commit, and the body names it.
  - **Regression test:** a seed in `src/format_handlers/corpus/tiff/` whose 16-byte header sets `size_h = 0`, above a small valid TIFF.
    - On the unfixed harness, the CI `asan-ubsan` job (`halt_on_error=1`) fails on the replay `//src/format_handlers/fuzz:tiff_decode_fuzz`.
    - After the fix it replays clean.
    - **Local proof:** `--config=fuzz` links UBSan on macOS too (`.bazelrc`, the fuzz section). So run the seed with `just bazel-build-fuzz`, then `./bazel-bin/src/format_handlers/fuzz/tiff_decode_fuzz_bin <seed>`, and grep for `runtime error` before and after the fix. That config does not set `halt_on_error`, so read the output, not the exit code.
- **ASan is Linux-only.** The `asan`/`ubsan` configs do not support Darwin (`.bazelrc`, the sanitizer section), and units run on macOS. `--config=fuzz` does link UBSan on macOS.
  - The local proof that a test fails on the unfixed code uses the plain build. DEV-8534 returns a success where an error is expected, with a small overrun that may not crash. DEV-8535 shows a SEGV, which the unit runs about 20 times before the fix to record how often it fires, since the multithreaded crash can be flaky.
  - The sanitizer proof is the `asan-ubsan / amd64` job of `ci.yml` on the unit's draft PR. `final` checks it as part of "CI green on every layer".
- **Shared file:** Phases 1 and 2 both edit `SipiIOJ2k.cpp`. Phase 1 touches only the `JP2_CIELab_SPACE` case, and Phase 2 only the teardown guard, the decompressor declaration and the `catch` blocks after `start`. A conflict is resolved at the stacking rebase.
- **Commits:**
  - Phases 1 and 2: `fix(format_handlers): …`.
  - Phase 3: `fix(iiifparser): …` for the loop condition and `test(format_handlers): …` for the harness clamp and its seed.
  - Each commit carries its test and fix together.
  - The body names the finding plainly and paraphrases Kakadu's documentation in its own words.
  - Each unit runs its new test before applying the fix, and records the failing output in its journal.
  - No Rust changes, so the Rust lint gates do not apply.
- **Benchmark rule (CLAUDE.md, hot-path changes):**
  - DEV-8534 adds one check per image header, and DEV-8535 changes only error paths and the teardown. Neither changes per-pixel work, so those units run no benchmark. Each PR's Decisions section says so in one line, and the `eng:review:performance-reviewer` checks the claim.
  - **DEV-8536 is the exception:** the loop condition changes which J2K level a small `w,h` request decodes, a hot-path change.
    - `src/format_handlers/cpp/decode_benchmark.cpp` gets a case `decode_small_xy`: `PIXELS_XY` `64,64` on the full `pyr.jp2`, below its smallest level.
    - The PR shows a before/after `just bench decode` and `just bench-compare` on the same `-c opt` binary (`docs/src/development/benchmarking.md`).
- **Seed corpus:**
  - Crash inputs go into `src/format_handlers/corpus/tiff/` or `corpus/j2k/`, following crash triage step 4 in `docs/src/development/fuzzing.md`.
  - Both paths are Git LFS (`git check-attr filter` reports `lfs`).
  - The decode and roundtrip targets of one format share that corpus.
  - `bazel test //src/format_handlers/fuzz:<target>` replays it on every platform, and under the sanitizers in CI.

## Implementation Phases

#### Phase 1: A CIELab image with fewer than 3 channels is rejected (DEV-8534)

depends on: none

- [ ] Download the reproducer, `gh run download 48221484254 -n fuzz-crashes-tiff`. Run `./bazel-bin/src/cli/sipi query <input>` (after `just bazel-build`) to confirm it is a CIELab TIFF with fewer than 3 samples per pixel, and record that in the journal. If the artifact is gone or is something else, the generated fixture of the next step is the reproducer.
- [ ] Add the `tiff_cielab_one_sample.tif` case to `test/unit/fixtures/generate_malformed_images.cpp`, generate it with `bazel run //test/unit/fixtures:generate_malformed_images`, and add its README row.
- [ ] Add `MalformedTiff.CieLabWithOneSampleRejectsCleanly` to `src/format_handlers/cpp/malformed_tiff_test.cpp`, asserting `kMalformedInput` from `read` and `read_metadata`. Regression it catches: the CIELab loop writing past the pixel buffer when `nc < 3`. Run it before the fix and record the failure.
- [ ] Add `validate_cielab_channels` to `src/image/cpp/SipiIO.h` and call it from `SipiIOTiff::read_image` after the photometric tag is read.
- [ ] Build the hand-edited single-component CIELab JP2 fixture and the J2K test, both described in Technical Considerations. Then call `validate_cielab_channels` in the `JP2_CIELab_SPACE` case of `SipiIOJ2k::read_image`, or drop all three if Kakadu rejects the file earlier. Regression it catches: a CIELab J2K with `nc < 3` reaching the TIFF writer's CIELab loop.
- [ ] Commit the crash input into `src/format_handlers/corpus/tiff/` (LFS), under a name that says what it reproduces.
- [ ] `just bazel-test` green.
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

#### Phase 2: A JPEG 2000 file Kakadu rejects mid-decode fails cleanly (DEV-8535)

depends on: none

- [ ] Reproduce, following step 1 of the DEV-8535 decision rule in Technical Considerations. Record the command, the input and the crash signature in the journal.
- [ ] Find the throwing call (step 2) and record it.
- [ ] Commit the crash input into `src/format_handlers/corpus/j2k/` (LFS), under a name that says what it reproduces.
- [ ] Check in the input that crashes the production replay as `test/_test_data/images/malformed/j2k_rejected_mid_decode.jp2` (LFS). That is the whole input, or the input without its 16-byte header, whichever crashed. Add its README row. If only the harness's region pass crashes, record the harness header's region and size in the README row.
- [ ] Add a test `J2kErrorText.RejectedMidDecodeFailsCleanly` to `src/format_handlers/cpp/j2k_error_text_test.cpp`. It reads that fixture through `SipiIOJ2k::read` and expects `kMalformedInput`, not a crash. Use the harness's region and size when the crash needs them. Regression it catches: the segfault in `kdu_codestream::destroy()` after a Kakadu exception. Run it before the fix and record the crash.
- [ ] Apply the fix in `src/format_handlers/cpp/SipiIOJ2k.cpp`, following the DEV-8535 fix and decision rule in Technical Considerations.
- [ ] `just bazel-test` green, with the new test and `bazel test //src/format_handlers/fuzz:j2k_decode_fuzz //src/format_handlers/fuzz:j2k_roundtrip_fuzz` passing.
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

#### Phase 3: The codec harness asks only for sizes the parser accepts, and a small `w,h` request decodes at the deepest reduce level (DEV-8536)

depends on: none

- [ ] Add the seed `src/format_handlers/corpus/tiff/size_zero_height.tif` (LFS): the 16-byte harness header with `size_w = 64`, `size_h = 0`, followed by the bytes of the smallest valid TIFF seed. Regression it catches: the harness asking `get_size` for a zero side, which overflows `sf_h`/`sf_w`.
- [ ] Before the fix, replay the seed with the `--config=fuzz` binary (Technical Considerations) and record the `runtime error` lines.
- [ ] Clamp `size_w` and `size_h` to at least 1 in `src/format_handlers/fuzz/codec_fuzz_harness.h`, with a comment that the IIIF parsers reject zero.
- [ ] Add `decode_small_xy` to `src/format_handlers/cpp/decode_benchmark.cpp`, and record a `just bench decode` baseline on the unfixed code (`docs/src/development/benchmarking.md`).
- [ ] Add `SipiSize.PixelsXyBelowSmallestLevelUsesMaxReduce` to `src/iiifparser/cpp/value_objects/sipisize_test.cpp`. Regression it catches: a `w,h` request below the smallest level decoding at reduce 0. Run it before the fix and record the failure.
- [ ] Change the `PIXELS_XY` height loop condition in `src/iiifparser/cpp/value_objects/SipiSize.cpp` to `(h > ny) && (reduce_h < max_reduce)`. Regenerate any approval or e2e golden that shifts.
- [ ] Run `just bench decode` again and compare with `just bench-compare`. Record both runs for the PR.
- [ ] `just bazel-test` green.
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

## Tabs

Up to 3 units in parallel.

```yaml
plan_branch: plan/fuzz-findings
max_parallel: 3
units:
  - unit: tiff-cielab
    phases: [1]
    depends_on: []
    base: plan
    branch: impl/fuzz-findings-tiff-cielab
  - unit: j2k-teardown
    phases: [2]
    depends_on: []
    base: plan
    branch: impl/fuzz-findings-j2k-teardown
  - unit: size-reduce
    phases: [3]
    depends_on: []
    base: plan
    branch: impl/fuzz-findings-size-reduce
  - unit: final
```

## Human Actions

| Id | Action | Who | When | Why not the agent |
|----|--------|-----|------|-------------------|
| H1 | Read the plan PR, then answer the start card | Ivan Subotic | before start | Accepting the plan is the owner's |
| H2 | Run `gh stack merge --rebase <top PR>` on the plan's top PR | Ivan Subotic | after ship | Merging is the owner's |
| H3 | Ask the operators to deploy the release that carries the fixes | Ivan Subotic | after ship | Deploying is operator-only (CLAUDE.md, Infrastructure boundary) |

## Requirements

- REQ-1 (Unwanted-behaviour): If a TIFF declares the CIELab photometric interpretation with fewer than 3 samples per pixel, then `SipiIOTiff` shall reject it with `ErrorCode::kMalformedInput` before decoding any pixel. Check: `MalformedTiff.CieLabWithOneSampleRejectsCleanly`, also under the CI `asan-ubsan` job.
- REQ-2 (Unwanted-behaviour): If a JPEG 2000 file declares a CIELab colour space over fewer than 3 components, then `SipiIOJ2k` shall reject it with `ErrorCode::kMalformedInput`. Check: the Phase 1 J2K test, or the unit's recorded proof that Kakadu rejects such a file earlier.
- REQ-3 (Unwanted-behaviour): If Kakadu throws during a `SipiIOJ2k` decode, then `SipiIOJ2k::read` shall return an error result without crashing the process. Check: `J2kErrorText.RejectedMidDecodeFailsCleanly`, and the committed input replayed by `//src/format_handlers/fuzz:j2k_roundtrip_fuzz` under the CI `asan-ubsan` job.
- REQ-4 (Ubiquitous): The codec fuzz harness shall request only `w,h` sizes with both sides at least 1. Check: the `size_zero_height.tif` seed replayed by `//src/format_handlers/fuzz:tiff_decode_fuzz` under the CI `asan-ubsan` job.
- REQ-5 (Unwanted-behaviour): If a `w,h` size is smaller than the image reduced by `max_reduce`, then `SipiSize::get_size` shall return `max_reduce` as the reduce level. Check: `SipiSize.PixelsXyBelowSmallestLevelUsesMaxReduce`, and the `decode_small_xy` before/after in the PR.

## Out of Scope

- The 184-byte Kakadu leak in the J2K fuzz legs (DEV-7620) and the related unit-test leak (DEV-8116).
- The out-of-memory and Kakadu float-to-int findings seen once each in November.
- A suspected overflow in `SipiIOTiff::read_image`, found during this plan's review, not by the fuzzer.
  - The decode buffer and its element type come from the first IFD's samples per pixel and bits per sample. `read_standard_data` and `read_tiled_data` read those tags again from the selected pyramid level.
  - `read_standard_data` checks that the buffer's sample count matches the level's channel count. It does not check the bit depth: its 16-bit branch copies twice the row's samples' width into a `uint8_t` buffer when the level is 16-bit and the first IFD is 8-bit.
  - It goes to its own issue, linked to DEV-8534.
- Moving the nightly fuzz job out of the public repository, and filing an issue automatically for each nightly finding.
- The CIELab loop in `SipiIOTiff::write`. It becomes safe through REQ-1 and REQ-2, since every CIELab image comes through a reader.
- Deploying the fix.

## Normative Sources

1. The owner's decisions of 2026-12-10:
   - plan all three issues with eng-plan-rex;
   - the PRs need not hide what they fix;
   - Kakadu is licensed and its source is private, so plans, commits and PRs name its API and paraphrase it, and never quote its source or name its files.
2. DEV-8534, DEV-8535, DEV-8536 in Linear (team DEV).
3. CLAUDE.md and CONVENTIONS.md (Scope Discipline, the commit rules, the benchmark rule).
4. `docs/src/development/fuzzing.md`: the harness feeds only inputs the production boundary can produce; crash triage commits the reproducer into the corpus.
5. Kakadu's API documentation for `kdu_thread_entity::handle_exception`, `kdu_stripe_decompressor::finish` and `kdu_stripe_decompressor::reset`.
6. The learnings named in References.

## Dependencies & Risks

- **The crash inputs expire.** The DEV-8535 input expires 2027-01-07 and the DEV-8534 input 2027-01-08. Each unit downloads its input first and commits it to the corpus.
- **DEV-8535 may come from an uncaught call, or from Kakadu itself.** An uncaught call gets a decision card, and the unit keeps working on the recommendation. A Kakadu defect blocks the unit until the owner picks a workaround. Every candidate either leaks on each request for the bad file, rejects files, or adds a process boundary, so it is the owner's call. The other two units are not affected.
- **The J2K CIELab check may be unreachable.** Phase 1 then drops it with recorded proof.
- **A fixed leg may show the next finding.** libFuzzer stops at the first finding per run (`docs/learnings/debugging/fuzz-leg-reports-one-finding-at-a-time.md`). After the merge, the first nightly run shows what is next. It is triaged then, not in this plan.

## Success Metrics

- The new TIFF and J2K tests fail on `main` and pass on their branches. The new seeds replay clean under the CI `asan-ubsan` job.
- The first nightly `fuzz.yml` run after the merge reports none of these signatures:
  - `heap-buffer-overflow` in `SipiIOTiff::read_image`;
  - a SEGV under `kdu_codestream::destroy`;
  - signed overflow in `SipiSize.cpp`.

## References

- `src/format_handlers/cpp/SipiIOTiff.cpp`:
  - `read_image`: the header reads up to the `TIFFTAG_PHOTOMETRIC` read, the `CIELAB` case of the photometric switch, and the pyramid level selection (`select_pyramid_level`);
  - `read_standard_data`, `read_tiled_data`;
  - `write`, its `CIELAB` loop.
- `src/format_handlers/cpp/SipiIOJ2k.cpp`:
  - `read_image`: `KduReadTeardown`, the `JP2_CIELab_SPACE` case, `kdu_stripe_decompressor decompressor` and its `catch` blocks;
  - `jp2_channel_of`;
  - `read_shape`.
- `src/image/cpp/SipiIO.h` (`validate_decode_dims`)
- `src/iiifparser/cpp/value_objects/SipiSize.cpp`:
  - the zero checks in the string constructor;
  - the `PIXELS_XY` case of `get_size`;
  - the `INT_MAX` substitution for `reduce == -1`.
- `src/iiifparser/rust/parse.rs` (zero-size rejection)
- `src/ffi/cpp/serve_image.cpp` (`rebuild_size`)
- `src/format_handlers/fuzz/codec_fuzz_harness.h` (the region/size pass)
- `.bazelrc` (sanitizer section: Darwin unsupported; `test:ubsan` `halt_on_error=1`)
- `test/_test_data/images/malformed/README.md` (hand-edited JP2 precedent)
- `docs/learnings/architecture/kakadu-teardown-order-and-pod-templates-accepting-std-string.md`
- `docs/learnings/debugging/fuzz-leg-reports-one-finding-at-a-time.md`
- `docs/learnings/testing/icc-date-is-wall-clock-in-printed-metadata.md`
- Fuzz runs: 48221484254 (`fuzz-crashes-tiff`), 47978704696 (`fuzz-crashes-j2k_roundtrip`), 44451259584 (SipiSize, `tiff` and `jpeg` legs)

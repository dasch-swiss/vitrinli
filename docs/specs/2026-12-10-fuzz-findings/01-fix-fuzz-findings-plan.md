---
title: "fix: three nightly fuzz findings (CIELab TIFF overflow, Kakadu teardown crash, size reduce loop)"
type: fix
date: 2026-12-10
author: "Ivan Subotic"
status: draft
repository: dasch-swiss/vitrinli
repositories: []
linear: DEV-8534, DEV-8535, DEV-8536
---

# fix: three nightly fuzz findings

## Overview

The nightly `fuzz.yml` job has failed on most nights since 11 November. Each red leg is a real defect the fuzzer keeps finding. This plan fixes three of them, one unit each, in parallel:

- **DEV-8534:** a CIELab TIFF that declares fewer than 3 samples per pixel makes `SipiIOTiff::read_image` read and write past the pixel buffer.
- **DEV-8535:** a JPEG 2000 file that Kakadu rejects in the middle of a read crashes sipi with a segfault inside `kdu_codestream::destroy()`.
- **DEV-8536:** in `SipiSize::get_size`, the `w,h` (`PIXELS_XY`) height-reduction loop is bounded by the width counter, so a tall image overflows `sf_h`.

## Problem Statement / Motivation

- **DEV-8534 corrupts memory.** Any user who can upload a file can trigger it. A heap write past the buffer can crash sipi or corrupt other state.
- **DEV-8535 stops the server.** A segfault ends the whole sipi process, so one malformed file takes down image delivery for everyone until the restart.
- **DEV-8536 is undefined behaviour.** It causes a signed overflow, and the height reduce level can exceed `max_reduce`.
- **The nightly job hides new findings.** The fuzz job is red most nights, so a new finding is invisible.
- **The findings are already public.** The nightly fuzz job has published the stack traces and crash inputs in the public workflow logs and artifacts for weeks. The owner decided on 2026-12-10 that the fix commits and PRs need not hide what they fix.

## Proposed Solution

One unit per issue. Each unit:

1. pins the crash as a regression test that fails on `main`;
2. fixes the defect at the boundary where the bad value enters;
3. commits the fuzzer's crash input into the seed corpus of the target that found it;
4. dispatches `fuzz.yml` on its branch, and checks that its finding is gone from the legs that reported it.

- **DEV-8534:**
  - **Header check:** reject a CIELab image whose sample count is below 3, in the TIFF reader's header checks, before any pixel is decoded. This also covers `read_metadata`.
  - **J2K check:** the JPEG 2000 reader accepts a CIELab colour space with any channel count (`SipiIOJ2k.cpp`, the CIELab colour-space branch). Such an image would reach the TIFF writer's CIELab loop, which has the same flaw. So the same check runs there too.
  - **One function:** both readers call one free function, so the two checks cannot drift.
- **DEV-8535:**
  - **First, find the cause from the reproducer.** The leading hypothesis is Kakadu's own contract. Kakadu's API documentation for `kdu_thread_entity::handle_exception` says that when a `kdu_exception` is caught in a multithreaded environment, the catcher must call `handle_exception(exc_code)`, then the group owner must `destroy()` the thread env, before destroying resources that were in use. `SipiIOJ2k.cpp` never calls `handle_exception`.
  - **Other candidates:**
    - `kdu_stripe_decompressor` is never `finish()`ed on the exception paths, and its destructor `reset()`s against a live codestream.
    - A defect in Kakadu itself.
  - **The fix follows the confirmed cause,** by the decision rule in Technical Considerations.
- **DEV-8536:** bound the height loop by `reduce_h`.

## Alternative Approaches Considered

| Option | Why not |
|---|---|
| Guard the CIELab pixel loop (`if (nc < 3) skip`) | Defense in the inner loop instead of validation at the boundary (CONVENTIONS.md, Scope Discipline). It would still accept and tag a malformed image as Lab. |
| Catch the segfault, or isolate Kakadu reads in a subprocess | Treats the symptom, and adds a process boundary for every read. Kakadu documents the correct teardown, so follow it. |
| One unit for all three fixes | They touch independent code (`format_handlers` TIFF, `format_handlers` J2K, `iiifparser`) with no shared contract. Parallel units finish sooner, and each PR reviews on its own. |
| Fix in the fuzz harness (the decode-deadline seam) | The harness calls the readers below the FFI seam. A seam-level change cannot make a codec fuzz leg green (`docs/learnings/testing/seam-mitigation-does-not-green-a-codec-fuzz-leg.md`). |

## Technical Considerations

- **DEV-8534, the check:**
  - Add `validate_cielab_channels(nc, filepath)` as a free function next to `validate_decode_dims` in `src/image/cpp/SipiIO.h`. The return type is `std::expected<void, SipiValueError>`, marked `[[nodiscard]]`. It fails with `ErrorCode::kMalformedInput` when `nc < 3`, and the message names `nc` and the file.
  - `SipiIOTiff::read_image` calls it right after it reads the photometric tag (about line 1166), wrapped with `with_tiff_diagnostic` like the other header errors.
  - `SipiIOJ2k::read_image` calls it where it sets `PhotometricInterpretation::CIELAB` from the colour space (about line 945).
  - The CIELab pixel loops stay as they are: the check guarantees `nc >= 3` before them.
- **DEV-8534, the test:**
  - Add a fixture generator case to `//test/unit/fixtures:generate_malformed_images`: a CIELab TIFF with `SamplesPerPixel` 1, at 8 bits.
  - Check the generated file into `test/_test_data/images/malformed/`, with a README row.
  - Add a test `MalformedTiff.CieLabWithOneSampleRejectsCleanly` in `src/format_handlers/cpp/malformed_tiff_test.cpp`. It asserts `ErrorCode::kMalformedInput` from both `read` and `read_metadata`.
  - The proof that no out-of-bounds write remains is the same test under the `asan-ubsan` CI job. Assert on the error, never on printed ICC text, which carries a wall-clock date (`docs/learnings/testing/icc-date-is-wall-clock-in-printed-metadata.md`).
- **DEV-8535, decision rule:** the unit decides from evidence, in this order, and records the evidence in its journal:
  1. **Reproduce.** Download `fuzz-crashes-j2k_roundtrip` from run 47978704696, which expires 2027-01-07. Replay the input against the production binary (`./bazel-bin/src/cli/sipi query <input>`), then against the fuzz binary (`just bazel-build-fuzz`, then `./bazel-bin/src/format_handlers/fuzz/j2k_roundtrip_fuzz_bin <input>`).
     - If the input no longer reproduces on `main`, take a `fuzz-crashes-j2k` or `fuzz-crashes-j2k_roundtrip` artifact from a later failing run with the same crash signature: a SEGV in `kdu_codestream::destroy`.
     - To find one, run `gh run list --workflow fuzz.yml --status failure -L 30`, then download each run's j2k artifacts and replay them.
     - If none reproduces, send `blocked`.
     - Reproduction on the fuzz binary alone counts. The regression test then reads the input through `SipiIOJ2k::read` with the harness's arguments.
  2. **Find the failing call.** Note which `catch` fires before the crash.
  3. **Fix by cause:**
     - Apply H1, retest, and go to the next hypothesis only while the input still crashes.
     - **H1, the leading hypothesis.** The crash follows a `kdu_exception` caught while the stripe decompressor has a thread env. The fix: every `catch (kdu_exception&)` reached after `env.create()` calls `env.handle_exception(exc)`. The teardown keeps env-before-codestream.
     - **H2.** The crash persists after H1 and the decompressor was never finished. Then `finish()` the decompressor in the teardown before `env.destroy()`. Do this with a guard object declared so that it is destroyed before `kdu_teardown`, following the RAII-guard precedent in `docs/learnings/architecture/kakadu-teardown-order-and-pod-templates-accepting-std-string.md`.
     - **H3.** The crash persists with H1 and H2, so the defect is in Kakadu. Then don't call `codestream.destroy()` for a codestream whose read failed before any stripe was pulled. Record the bounded leak this leaves, as a comment at the call and in the commit body. The j2k leak legs may report at most this one new leak next to the known 184 bytes, and the PR names its size.
  - **Cards:** the unit takes H1, H2 and H3 without asking. It sends a decision card only when the evidence fits none of them.
- **DEV-8536, the fix:**
  - The height loop condition becomes `reduce_h < max_reduce`.
  - New tests in `src/iiifparser/cpp/value_objects/sipisize_test.cpp` (`iiifparser_test`), constructed with `SipiSize(SipiSize::PIXELS_XY, false, 0.0F, 0, nx, ny)` the way the fuzz harness builds them:
    - a size whose height reduction would pass `max_reduce` while the width stops early;
    - an image height of 2^31 or more with a small `ny`.
  - The tests assert `reduce <= max_reduce` on the returned reduce level, so they fail on the unfixed code without a sanitizer.
  - **Checked, no change:** when upscaling, the `PIXELS_X` / `PIXELS_Y` path can set `sf_w` to 0 and the reduce level to -1. In that case it never divides by `sf_w`, and `get_size` clamps a negative reduce to 0.
- **`validate_cielab_channels`:** an `inline` function in the header. `nc` is the samples per pixel for TIFF and the component count for J2K. Each caller adds its own context to the error (`with_tiff_diagnostic` in the TIFF reader).
- **Shared file:** Phases 1 and 2 both edit `SipiIOJ2k.cpp`. Phase 1 touches only the CIELab colour-space branch, and Phase 2 only the teardown and its `catch` blocks. A conflict is resolved at the stacking rebase.
- **Commits:** `fix(format_handlers): …` for Phases 1 and 2, and `fix(iiifparser): …` for Phase 3. Each unit has one commit per module, with the test and the fix in the same commit. The body names the finding plainly. Each unit proves that its new test fails on the unfixed code by running the test before applying the fix, and records the output in its journal. No Rust changes, so the Rust lint gates do not apply.
- **Kakadu text:** PRs and commits paraphrase Kakadu's documented contract in their own words.
- **Benchmark rule (CLAUDE.md, hot-path changes):**
  - DEV-8534 adds one check per image header, outside the pixel loop.
  - DEV-8535 changes only error paths.
  - DEV-8536 changes one loop condition that runs at most `max_reduce` times per request.
  - None changes per-pixel work, so no unit runs `just bench`. Each PR's Decisions section says so in one line. The `eng:review:performance-reviewer` for `src/format_handlers/**` checks that claim.
- **Seed corpus:** each unit commits the fuzzer's crash input as one file into `src/format_handlers/corpus/tiff/` or `corpus/j2k/` (crash triage step 4 in `docs/src/development/fuzzing.md`). These paths are Git LFS, so `git lfs` must track the file. Check with `git check-attr filter`. The decode and roundtrip targets of one format share that corpus. That makes the plain `cc_fuzz_test` replay, `bazel test //src/format_handlers/fuzz:<target>`, a regression test on every platform. DEV-8536 has no artifact of its own; its unit test is the regression test.
- **Public text:** commit messages and PRs describe the defect plainly. No hiding is needed (Normative Source 1).

## Implementation Phases

#### Phase 1: A CIELab TIFF with fewer than 3 samples per pixel is rejected (DEV-8534)

depends on: none

- [ ] Download the reproducer, `gh run download 48221484254 -n fuzz-crashes-tiff`, and confirm it fails under ASan with `heap-buffer-overflow` in the CIELab branch of `SipiIOTiff::read_image`: `bazel test --config=asan --config=ubsan //src/format_handlers/fuzz:tiff_decode_fuzz` after copying it into `src/format_handlers/corpus/tiff/`. Record the result in the journal. If the artifact is gone or does not reproduce, the generated fixture of the next step is the reproducer. If that fixture also passes on `main`, send `blocked`.
- [ ] Add the 1-sample CIELab TIFF case to `test/unit/fixtures/generate_malformed_images.cpp`, generate `test/_test_data/images/malformed/tiff_cielab_one_sample.tif`, and add its README row.
- [ ] Add `MalformedTiff.CieLabWithOneSampleRejectsCleanly` to `src/format_handlers/cpp/malformed_tiff_test.cpp`, asserting `kMalformedInput` from `read` and `read_metadata`. Regression it catches: the CIELab loop writing past the pixel buffer when `nc < 3`. Confirm it fails on the unfixed code.
- [ ] Add `validate_cielab_channels` to `src/image/cpp/SipiIO.h`, and call it from `SipiIOTiff::read_image` after the photometric tag is read and from `SipiIOJ2k::read_image` where CIELab is set from the colour space.
- [ ] Add a J2K test in `src/format_handlers/cpp/` that reads a CIELab JPEG 2000 file with 1 component and expects `kMalformedInput`. Generate the fixture in `//test/unit/fixtures:generate_malformed_images` with Kakadu: one component, a `jp2_colour` of type `JP2_CIELab_SPACE`. If Kakadu refuses to write that combination, the J2K check is unreachable: drop the J2K call and the test, and say why in the commit body. Regression it catches: a CIELab image with `nc < 3` from the J2K reader reaching the TIFF writer's CIELab loop.
- [ ] Commit the crash input into `src/format_handlers/corpus/tiff/` (LFS), under a name that says what it reproduces.
- [ ] `just bazel-test` green, and `bazel test --config=asan --config=ubsan //src/format_handlers:formats_test //src/format_handlers/fuzz:tiff_decode_fuzz //src/format_handlers/fuzz:tiff_roundtrip_fuzz` green on Linux (CI `asan-ubsan`), with the new test failing before the fix.
- [ ] `gh workflow run fuzz.yml --ref <unit branch>`, then confirm the `tiff` and `tiff_roundtrip` legs report no `heap-buffer-overflow` in `SipiIOTiff.cpp`. A different finding on those legs is filed as a new DEV issue labelled vitrinli and named in the PR, not fixed here.
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

#### Phase 2: A JPEG 2000 file Kakadu rejects mid-read fails cleanly (DEV-8535)

depends on: none

- [ ] Reproduce per step 1 of the decision rule in Technical Considerations, and record the command, the input and the crash signature in the journal.
- [ ] Find the failing call and the `catch` that runs before the crash (step 2). Record it.
- [ ] Apply the fix for the confirmed cause, H1, H2 or H3 (step 3), in `src/format_handlers/cpp/SipiIOJ2k.cpp`. Apply the same change to `SipiIOJ2k::read_shape`'s teardown if it shares the cause.
- [ ] Commit the crash input into `src/format_handlers/corpus/j2k/` (LFS) under a name that says what it reproduces, so `bazel test //src/format_handlers/fuzz:j2k_decode_fuzz` and `:j2k_roundtrip_fuzz` replay it.
- [ ] Add a test in `src/format_handlers/cpp/` that reads the input through `SipiIOJ2k::read` and expects an error result (`kMalformedInput`), not a crash, following `MalformedTiff.MinIsBlackThreeChannelJpxWriteFailsCleanly`. Regression it catches: the segfault in `kdu_codestream::destroy()` after a Kakadu exception. Confirm it crashes on the unfixed code.
- [ ] `just bazel-test` green, and the new test plus `//src/format_handlers/fuzz:j2k_decode_fuzz` and `:j2k_roundtrip_fuzz` green under `--config=asan --config=ubsan` on Linux (CI `asan-ubsan`).
- [ ] `gh workflow run fuzz.yml --ref <unit branch>`, then confirm the `j2k` and `j2k_roundtrip` legs report no SEGV under `kdu_codestream::destroy`. The known 184-byte leak (DEV-7620) and any new finding are not fixed here: a new finding is filed as a DEV issue labelled vitrinli and named in the PR.
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

#### Phase 3: The `w,h` height reduction stops at `max_reduce` (DEV-8536)

depends on: none

- [ ] Add tests to `src/iiifparser/cpp/value_objects/sipisize_test.cpp`: a `PIXELS_XY` size whose height reduction would pass `max_reduce` while the width loop stops early, and an image height of at least 2^31 with a small `ny`. Regression they catch: `sf_h` overflowing and `reduce_h` passing `max_reduce`. Confirm they fail (UBSan or the reduce value) on the unfixed code.
- [ ] Change the height loop condition in the `PIXELS_XY` case of `src/iiifparser/cpp/value_objects/SipiSize.cpp` to `reduce_h < max_reduce`.
- [ ] Add a test for upscaled `PIXELS_X` and `PIXELS_Y` with `w < nx` at reduce level 0. Fix it in the same commit if it fails; otherwise say in the commit body that it holds.
- [ ] `just bazel-test` green, and `bazel test --config=asan --config=ubsan //src/iiifparser/cpp/value_objects:iiifparser_test` green on Linux (CI `asan-ubsan`).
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

- REQ-1 (Unwanted-behaviour): If a TIFF declares CIELab photometric interpretation with fewer than 3 samples per pixel, then `SipiIOTiff` shall reject it with `ErrorCode::kMalformedInput` before decoding any pixel. Check: `MalformedTiff.CieLabWithOneSampleRejectsCleanly`, under the CI `asan-ubsan` job.
- REQ-2 (Unwanted-behaviour): If a JPEG 2000 file declares a CIELab colour space with fewer than 3 components, then `SipiIOJ2k` shall reject it with `ErrorCode::kMalformedInput`. Check: the J2K CIELab test of Phase 1.
- REQ-3 (Unwanted-behaviour): If Kakadu throws while `SipiIOJ2k` reads a file, then `SipiIOJ2k::read` shall return an error result and the process shall keep running. Check: the Phase 2 test, and the committed crash input replayed by `//src/format_handlers/fuzz:j2k_decode_fuzz` under ASan/UBSan.
- REQ-4 (Ubiquitous): `SipiSize::get_size` for a `PIXELS_XY` size shall bound the height reduce level by `max_reduce`. Check: the Phase 3 tests, green under UBSan.
- REQ-5 (Ubiquitous): For each fixed finding, the fuzz targets that reported it shall replay its crash input without a finding. Check: the committed input replayed by `bazel test //src/format_handlers/fuzz:<target>` under the CI `asan-ubsan` job. Also run `fuzz.yml` on the pushed unit branch, record the run id, and confirm the finding's signature is absent. Another finding on that leg does not fail this check.

## Out of Scope

- The 184-byte Kakadu leak in the J2K fuzz legs (DEV-7620) and the related unit-test leak (DEV-8116).
- The out-of-memory and Kakadu float-to-int findings seen once each in November.
- Moving the nightly fuzz job out of the public repository, and filing an issue automatically for each nightly finding.
- The CIELab loop in `SipiIOTiff::write`: it becomes safe through REQ-1 and REQ-2, since every CIELab image comes through a reader. It is not changed.
- Deploying the fix.

## Normative Sources

1. The owner's decisions of 2026-12-10: plan all three issues with eng-plan-rex, and the PRs need not hide what they fix.
2. DEV-8534, DEV-8535, DEV-8536 in Linear (team DEV).
3. CLAUDE.md and CONVENTIONS.md (Scope Discipline, the commit rules, the benchmark rule).
4. Kakadu's API documentation for `kdu_thread_entity::handle_exception` and `kdu_stripe_decompressor::finish`. Kakadu is licensed and its source is private: plans, commits and PRs name its API and paraphrase it, never quote its source or name its files.
5. `docs/src/development/fuzzing.md` (crash triage), and the learnings named above.

## Dependencies & Risks

- **The crash inputs expire.** The DEV-8535 input expires 2027-01-07 and the DEV-8534 input 2027-01-08. Each unit downloads its input in its first step and commits it to the corpus.
- **DEV-8535 may not be in our code.** If H1 and H2 fail, H3 leaves a bounded leak per rejected file. The unit records it, and it stays visible in the leak legs.
- **A fixed leg may show the next finding.** libFuzzer stops at the first finding per run (`docs/learnings/debugging/fuzz-leg-reports-one-finding-at-a-time.md`). A unit's leg can stay red for another reason. That doesn't block the unit: the new finding is filed and named in the PR.
- **ASan doesn't run on macOS.** The macOS ASan header path is gapped, so the sanitizer proof for each unit comes from the Linux `asan-ubsan` CI job.

## Success Metrics

- The three new regression tests fail on `main` and pass on their branches, under `asan-ubsan` CI.
- On a `fuzz.yml` run dispatched on each branch, the legs `tiff`, `tiff_roundtrip`, `j2k` and `j2k_roundtrip` report none of the three signatures:
  - `heap-buffer-overflow` in `SipiIOTiff.cpp`;
  - SEGV under `kdu_codestream::destroy`;
  - signed overflow in `SipiSize.cpp`.

## References

- `src/format_handlers/cpp/SipiIOTiff.cpp:1150-1170` (header reads), `:1640-1686` (CIELab loops)
- `src/format_handlers/cpp/SipiIOJ2k.cpp:494-513` (`KduReadTeardown`), `:945-949` (CIELab colour space), `:1007-1133` (decompressor and its catches), `:1212-1229` (`read_shape` teardown)
- `src/image/cpp/SipiIO.h:55-70` (`validate_decode_dims`)
- `src/iiifparser/cpp/value_objects/SipiSize.cpp:165-226` (`PIXELS_XY`), `sipisize_test.cpp`
- `src/format_handlers/fuzz/codec_fuzz_harness.h:258` (how the harness builds the size)
- `docs/learnings/architecture/kakadu-teardown-order-and-pod-templates-accepting-std-string.md`
- `docs/learnings/debugging/fuzz-leg-reports-one-finding-at-a-time.md`
- `docs/learnings/testing/seam-mitigation-does-not-green-a-codec-fuzz-leg.md`
- `docs/learnings/testing/icc-date-is-wall-clock-in-printed-metadata.md`
- Fuzz runs: 48221484254 (`fuzz-crashes-tiff`), 47978704696 (`fuzz-crashes-j2k_roundtrip`), 44451259584 (SipiSize)

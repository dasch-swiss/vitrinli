---
plan: docs/specs/2026-12-11-fuzz-followups/01-fix-fuzz-followups-plan.md
target_repo: /Users/subotic/_github.com/dasch-swiss/vitrinli
base_commit: ce35c25c670ad9c079add45985702e0c5d663e9d
branch: impl/fuzz-followups-j2k-teardown
started: 2026-12-11
unit: j2k-teardown
unit_state: done
curated_from: b025b0b096f50db814acfc3edef3d2a8de95af3a
started_from: 5b617b0dc2a327f255f82f4a03d27259b3484656
problem: >
  DEV-8538: a Kakadu error from the stripe decompressor's finish() in
  SipiIOJ2k::read_image can escape (outside any try, or from the guard's
  destructor) and terminate sipi. DEV-8543: SipiIOJ2k.cpp has two different
  local structs named KduReadTeardown.
symptoms: []
status: complete
---

# Execution Journal: 01-fix-fuzz-followups-plan (unit j2k-teardown)

## Phases

| phase | status | phase_base | review_fix_rounds |
|-------|--------|------------|-------------------|
| 2 | reviewed | vitrinli@ce35c25c | 0 |

## Chunk queue

| id  | files | depends_on | checkboxes | acceptance | context | replaces |
|-----|-------|------------|------------|------------|---------|----------|
| 2.1 | src/format_handlers/cpp/SipiIOJ2k.cpp, docs/learnings/architecture/kakadu-teardown-order-and-pod-templates-accepting-std-string.md | — | finish() in try (success path), drop default: finish(), teardown() finish() in try, rename read_shape guard, learning Gotcha 3, benchmark, tests | REQ-2, REQ-3, REQ-4 greps; J2kErrorText.RejectedMidDecodeFailsCleanly x20 and j2k fuzz replays green | SipiIOJ2k.cpp § KduReadTeardown, read_image, read_shape | — |

## Chunks

| id | status | commit(s) | summary | blocker |
|----|--------|-----------|---------|---------|
| 2.1 | complete | ed97791d | finish() in try on the success path and in KduReadTeardown::teardown(); default: leaves finish to the guard; read_shape guard renamed KduCodestreamTeardown; learning Gotcha 3 end state | none |

## Deferrals

- Phase 2: dune-reviewer (Warning): `ARCH-MAP.md:132` describes the KduReadTeardown abort order but not the new property that no kdu_exception escapes teardown(), nor that the finish-throw path is review-enforced only (no reproducer). The entry stays accurate and the plan keeps it unchanged; goes to final's `/dune:dune-map update` (Ship order step 3).

## Deviations

## Side findings

- Phase 2: `just bench decode` fails on the base revision too: under `--remote_download_minimal` the opt binary is not downloaded (`./bazel-bin/src/format_handlers/decode_benchmark: No such file`). Worked around with `bazel build -c opt --remote_download_toplevel //src/format_handlers:decode_benchmark` before each run.
- Phase 2 benchmark (tier decode, filter 'jp2|small_xy', load average 15-18 from parallel units). Sequential before/after runs (20 reps) showed a uniform +3% to +22% wall shift on every benchmark, load. Interleaved re-run, 5 rounds x 4 reps per binary: decode_tile/jp2/256 -1.6% (CV 3.1%), decode_tile/jp2/1024 +0.9% (CV 2.1%), decode_thumb/jp2 +1.7% (CV 2.4%), decode_small_xy +3.4% (CV 3.2%, p 0.04), decode_full_subsampled_jp2 +0.1% (CV 1.5%), wall medians. Every baseline CV above 2%, so recorded for the PR, not a finding (plan, Technical Considerations); the change adds only try blocks on the teardown path.

## Phase 2 review

- `just bazel-test`: 81/81 pass. `formats_test --test_filter='J2kErrorText.*' --runs_per_test=20` pass; `j2k_decode_fuzz`, `j2k_roundtrip_fuzz` replays pass. REQ-2 grep: two `finish()` calls (518 teardown, 1156 success path), each in a try, no comment with the literal. REQ-4 grep: KduReadTeardown, KduCodestreamTeardown.
- Reviewers (sonnet): cpp, consistency, code-simplicity, dune, reference, performance. No verified Critical or Warning. Refuted: cpp Warning on the single-threaded second finish (the plan decides it: a repeated finish is documented harmless, learning records 20/20 clean; changing it would also move the pre-existing pull_stripe path, a deviation). Reference findings on the learning's `kdu_teardown` mentions: refuted, still the instance name in read_shape. Not taken (Suggestions): log_err in the new catch (siblings already mixed: the start catch does not log), merging the duplicated abort sequence (changes the single-threaded path), learning trims.

## Closeout

- root_cause: in `SipiIOJ2k::read_image` the success-path `decompressor.finish()` and the one in the unsupported-bps `default:` sat outside any `try`, and the `KduReadTeardown` guard's own `finish()` ran in a destructor; a Kakadu error raised from finish (through `KduSipiError::flush`) would escape and terminate the process. The `read_shape` guard shared the name `KduReadTeardown` with a different struct.
- investigation: no input is known to make finish throw after every stripe was pulled, so there is no reproducer; the proof is structural (two finish calls, each in a `try`) plus the threaded `J2kErrorText.RejectedMidDecodeFailsCleanly` x20 and the J2K fuzz corpus replays.
- solution: the success-path finish sits in a `try` whose catch stores the exception in the guard and returns kMalformedInput; the `default:` case leaves finishing to the guard; the guard's finish sits in a `try` whose catch takes the recorded-exception abort order. The `read_shape` guard is `KduCodestreamTeardown`.
- prevention: the ARCH-MAP format_handlers rule (no kdu_exception from finishing escapes; review-enforced), the Kakadu teardown learning's Gotcha 3 at its end state.

## Stack on

- Rebased onto impl/fuzz-followups-tiff-pyramid@5b617b0d, no conflicts; range-diff shows every commit unchanged, so the Phase 2 review stands. formats_test J2kErrorText x20 and //src/format_handlers/... (12 tests) pass.
- Stacked as draft PR #884 (https://github.com/dasch-swiss/vitrinli/pull/884), base impl/fuzz-followups-tiff-pyramid, stack #883.

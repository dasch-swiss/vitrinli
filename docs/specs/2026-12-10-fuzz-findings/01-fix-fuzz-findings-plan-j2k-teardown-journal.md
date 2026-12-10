---
plan: docs/specs/2026-12-10-fuzz-findings/01-fix-fuzz-findings-plan.md
target_repo: /Users/subotic/_github.com/dasch-swiss/vitrinli
base_commit: 5dd0f1ea61a3475461e0d285884afc794c442855
branch: impl/fuzz-findings-j2k-teardown
started: 2026-12-10
problem: >
  The nightly fuzz job (run 47978704696, j2k_roundtrip leg) found a SEGV under
  kdu_codestream::destroy() after Kakadu throws mid-decode in SipiIOJ2k::read_image
  (DEV-8535). The read teardown destroys the codestream without first aborting the
  thread env and finishing the stripe decompressor.
symptoms:
  - SEGV (null dereference) under kdu_codestream::destroy in the j2k_roundtrip fuzz leg
status: complete
unit: j2k-teardown
unit_state: done
curated_from: 3c204d6b378422a04a0567e96e76f10c6c9b444f
started_from: abec1dff2aee714049979e2a8fbb9a34a8343222
final_state: shipped
final_curated_from: plan@154ecc6d, tiff-cielab@4702f2af, size-reduce@235dabe8, j2k-teardown@49ff63ce
---

# Execution Journal: 01-fix-fuzz-findings-plan (unit j2k-teardown)

## Repos

| repo | base_commit | branch | merge_strategy | status | pr |
|------|-------------|--------|----------------|--------|----|
| vitrinli | 5dd0f1ea | impl/fuzz-findings-j2k-teardown | rebase | in-progress | https://github.com/dasch-swiss/vitrinli/pull/879 |

## Phases

| phase | status | phase_base | review_fix_rounds |
|-------|--------|------------|-------------------|
| 2 | reviewed | vitrinli@5dd0f1ea | 1 |

## Chunk queue

| id | repo | files | depends_on | checkboxes | acceptance | context | replaces |
|----|------|-------|------------|------------|------------|---------|----------|
| 2.1 | vitrinli | journal only | — | "Reproduce", "Find the throwing call" | crash reproduced, throwing call recorded | plan § DEV-8535 decision rule | — |
| 2.2 | vitrinli | src/format_handlers/corpus/j2k/*, test/_test_data/images/malformed/{j2k_rejected_mid_decode.jp2,README.md}, src/format_handlers/cpp/j2k_error_text_test.cpp, src/format_handlers/cpp/SipiIOJ2k.cpp | 2.1 | "Commit the crash input", "Check in the input", "Add a test", "Apply the fix" | test fails before, passes after; fuzz replays clean | SipiIOJ2k.cpp § KduReadTeardown, read_image catch blocks | — |
| 2.3 | vitrinli | — | 2.2 | "just bazel-test green" | just bazel-test + j2k fuzz replays green | — | — |

## Chunks

| id | repo | status | commit(s) | summary | blocker |
|----|------|--------|-----------|---------|---------|
| 2.1 | vitrinli | complete | — | reproduced the teardown SEGV and found the throwing call (pull_stripe, 8-bit path) | none |
| 2.2 | vitrinli | complete | eea32bbb | abort-order teardown in KduReadTeardown, concurrent regression test, fixture + j2k seed | none |
| 2.3 | vitrinli | complete | — | just bazel-test 81/81 green; j2k_decode_fuzz and j2k_roundtrip_fuzz replays pass | none |

### Notes: Phase 2 reproduction

- Input: `fuzz-crashes-j2k_roundtrip` of run 47978704696, `crash-37df149670566fd1102a2c4f2131583abca43fb1` (2250 B). A second artifact from the merge step, `crash-0ed384b1…` (770 B), has the same signature; not committed (one reproducer suffices).
- The roundtrip harness has no 16-byte header; the whole input is the file. Without its first 16 bytes it is not recognised as JP2 (`no registered format handler`), so the fixture is the whole input.
- CI signature (Linux x86_64, UBSan): SEGV at address 0 in `kd_precinct_ref::close` <- `kd_codestream::~kd_codestream` <- `kdu_codestream::destroy` <- `KduReadTeardown::teardown` <- `SipiIOJ2k::read_image`.
- Throwing call: `decompressor.pull_stripe` in the 8-bit case (the catch logging "stripe decode failed"); Kakadu reports corrupt tag-tree data in a packet header. It sits inside the decode `try`, so decision rule step 2 applies the abort sequence; no card.
- Cause: the stripe decompressor is declared after the guard, so on that return its destructor (`reset`) runs first with the worker threads live and the exception unhandled; then `env.destroy()` and `codestream.destroy()` run against a codestream the aborted workers left inconsistent. Kakadu's documented abort sequence: `handle_exception` on the env, then `finish`, then `env.destroy`, then the codestream.
- Local replay (macOS arm64, 16 cores, fastbuild): `bazel test //src/format_handlers/fuzz:j2k_roundtrip_fuzz` with the input in the corpus passed (1 replay). `./bazel-bin/src/cli/sipi convert <input> out.tif`: 0/40, then 2/300 SIGSEGV with the same stack (macOS `.ips` reports).
- Unfixed `J2kErrorText.RejectedMidDecodeFailsCleanly`: 500 sequential reads failed 1/5 runs; 8 threads x 100 reads failed 2/10 runs (`--runs_per_test=10`), killed by the crash mid-test.

## Deferrals

### Notes: Phase 2 fix

- Plan sequence applied first (handle_exception, finish, env.destroy, codestream.destroy, decompressor declared before the guard): `J2kErrorText.*` still failed 10/20 runs, same SEGV in `kdu_codestream::destroy`.
- Scratch: single-threaded decode (`num_threads = 0`, not committed) with the plan sequence: 20/20 clean. The crash needs the worker threads.
- Kakadu's `reset` notes allow reset after an aborted multithreaded decode once the env is destroyed. Order handle_exception, env.destroy, decompressor.reset, codestream.destroy: 20/20, then 60/60 test runs clean; `sipi convert` 0/300 signals.
- Decision rule step 3 measures a leak only for a skip-destroy workaround; this order skips nothing, so no leak measurement.

## Deviations

- [settled] Phase 2: card c2. Decided behaviour (plan, DEV-8535 fix, abort sequence): handle_exception, finish, env.destroy, codestream.destroy. As committed: after a recorded exception with an env, handle_exception, env.destroy, decompressor.reset, then codestream.destroy; without one, finish while the env exists, as planned. Why: the planned order still crashed 10/20 runs; the committed one is clean 60/60 and 0/300 in production. Commit: the phase 2 fix commit.
  settled: 2026-12-10, owner chose A (the committed order), commit 119cf4e4

## Side findings

- Phase 2: pre-existing, not fixed (scope discipline, no defense-in-depth): the explicit `decompressor.finish()` on the success and unsupported-bps paths sits outside any `try`, and the guard's Kakadu calls run in a destructor; a Kakadu error there would escape or terminate. No reproducer; the single-threaded scratch run (finish in the guard after a pull_stripe throw) did not terminate. Candidate for its own issue.
- Phase 2: for `final`: `RejectedMidDecodeFailsCleanly` runs 800 reads on 8 threads; check its wall time in the CI `asan-ubsan` job (3.7 s for 20 local fastbuild runs).
- Phase 2: the `read_shape` teardown struct shares the name `KduReadTeardown` with the decode guard but has no env, decompressor or exception; a rename would help readers. Out of scope.

### Notes: Phase 2 review

- Reviewers (sonnet): cpp, consistency, code-simplicity, dune, reference, performance. No Critical.
- Fixed (fixup 72e86e24): the test now also requires the stripe-decode error text, so a rejection before decode cannot pass it; `exc` recorded unconditionally at the start catch (the guard checks the env); guard and env comments trimmed to the invariant, including the obligation that every catch after start records `exc`; README row without history wording or an unsourced rate; `fuzzing.md` and the j2k corpus BUILD docstring no longer call the growth tier empty.
- Dropped: removing the explicit `finish()` calls (the plan keeps them); dropping the corpus/fixture duplicate (the plan asks for both); a catch helper and the struct rename (refactor); throwing teardown calls in the destructor and the unguarded success `finish()` (pre-existing, see Side findings); single-thread `finish()` terminating (measured: no).
- Performance: claim verified, the success path adds only O(1) checks; no benchmark.
### Notes: final review

- Reviewers (sonnet) over `main...2fd028dd`: cpp, consistency, code-simplicity, dune, reference, security, performance, devops. No Critical.
- Fixed: the README row and this journal quoted a Kakadu diagnostic; both now paraphrase it (owner rule: name Kakadu's API, never quote it).
- Carded: c3, the explicit `finish()` outside any `try` (cpp, security, consistency).
- Refuted: a CIELab JPEG 2000 over fewer than 3 components reaching the TIFF writer (cpp, consistency, dune), by the tiff-cielab unit's four constructed variants, all rejected by Kakadu before the colour switch. `finish()` after a single-threaded `pull_stripe` throw (security), by this unit's `num_threads = 0` scratch run, 20/20 clean.
- Dropped under scope discipline: a zero-side guard in `SipiSize` instead of the harness clamp (dune; `fuzzing.md` has the harness feed only what the production boundary produces, and both parsers reject a zero side), a catch helper, the `KduReadTeardown` rename, extracting the `SipiSize` reduce loop, inlining `validate_cielab_channels`, removing the explicit `finish()` calls.
- Refuted, simplicity follow-up: dropping `size_zero_height.tif` (it is the REQ-4 check) and the corpus copy of the j2k fixture (the plan asks for both). Collapsing the threaded test's result collection and trimming the benchmark comment are style, not defects.
- Settled by CI: `//src/format_handlers:formats_test` (with `RejectedMidDecodeFailsCleanly`) passed in 52.2 s under the `asan-ubsan` job, inside the 300 s default timeout; the j2k and tiff fuzz replays passed there too.
- CI on every layer, 2026-12-10: all tests pass (linux-amd64, linux-arm64, darwin-arm64, asan-ubsan). `dependency-audit` fails on serde_json RUSTSEC-2026-0649/0650/0659, and the linux `test` jobs fail only in `image-scan` (libc6 CVE-2026-136270, High, Debian base image). The docs-only plan layer #875 fails the same three, so the cause is `main` and the advisory data, not this stack. Card c4.
- To state in #878: small `w,h` requests decode at a deeper reduce level, JPEG included; `just bazel-test` 81/81, no golden shifted.
- Follow-ups filed 2026-12-10 (owner: the next work): DEV-8538 (c3), DEV-8539 (TIFF pyramid bit depth, out of scope in the plan), DEV-8540 (`^w,h` redonly), DEV-8541 (`red:N` shift), DEV-8542 (fuzzing.md decode cap), DEV-8543 (`KduReadTeardown` rename).
- Pre-existing, noted: `1 << reduce` unbounded in the C++ parser's `red:N` path (`SipiSize.cpp`), not used in production.


## Owner decisions

- 2026-12-10, answered: 2026-12-10, A, c1: the teardown guard finishes the stripe decompressor when `decompressor.is_active()`, not on a hand-kept `started` flag (plan, DEV-8535 fix). Taken: A (`is_active()`). Alternative: B, the plan's flag. Why: it finishes on every path where `start` left the decompressor active, a throwing `start` included, as Kakadu requires before the codestream is destroyed, and no flag is cleared at the explicit `finish()` calls.
- 2026-12-10, answered: 2026-12-10, A, c2: abort order after a Kakadu exception with worker threads. Taken: A (handle_exception, env.destroy, decompressor.reset, codestream.destroy). Alternatives: B, the plan's order (still crashes); C, block as a Kakadu defect. See Deviations.
- 2026-12-10, answered: 2026-12-10, A, c3 (final review): the explicit `decompressor.finish()` on the success and unsupported-bps paths of `SipiIOJ2k::read` sits outside any `try`, and the teardown guard runs Kakadu calls in its destructor. If `finish()` throws with worker threads, the exception leaves `read` with `exc` unset, and the guard's second `finish()` may throw during unwinding (terminate). Raised by the cpp and security reviewers; pre-existing on `main`; no reproducer (the 2250-byte input throws in `pull_stripe`, not `finish`). Taken: A, file its own issue linked to DEV-8535, no change in this stack. Alternatives: B, wrap both `finish()` calls in the same catch that records `exc` (about 10 lines, no test possible without a reproducer); C, B plus catching inside the guard's teardown.
- 2026-12-10, answered: 2026-12-10, A, c4 (before-merge gate): CI is red on every layer, the docs-only #875 included, only in `dependency-audit` (serde_json RUSTSEC-2026-0649/0650/0659) and `image-scan` (libc6 CVE-2026-136270, Debian base image); every test job passes. Taken: A, a separate PR on `main` bumps serde_json and the base image, then `final` syncs the stack onto it, re-runs CI and marks it ready; the stack stays draft meanwhile. Opened from the final tab (owner's choice): #880, serde_json 1.0.157 and the Debian snapshot 2026-12-10 (libc6 deb12u15); macOS gates `bazel-build`, `bazel-test` 81/81, rustfmt, clippy, audit green (`bazel-coverage` cannot pass on macOS, DEV-7726). Gotcha: a `CARGO_BAZEL_REPIN=1` build records `ENV:CARGO_BAZEL_REPIN 1` and a stale `Cargo.Bazel.lock` hash in `MODULE.bazel.lock`; run a plain build afterwards and commit the lock it writes. Alternatives: B, add the bumps as a layer on this stack (outside the plan's scope); C, mark ready with the scans red and say so in each Test plan.

## Closeout

- root_cause: after `pull_stripe` threw with `kdu_thread_env` workers running, the read teardown finished or reset the stripe decompressor while the env was alive, then destroyed the codestream, which the aborted workers had left inconsistent; `codestream.destroy()` dereferenced null under some thread timings.
- investigation: reproduced 2/300 with `sipi convert` and in a threaded test (8 x 100 reads). The plan's abort sequence (handle_exception, finish, env.destroy, codestream.destroy) still crashed 10/20; single-threaded it was clean, so the crash needs workers. Kakadu's `reset` notes allow a reset after an aborted multithreaded decode once the env is gone; that order was clean 60/60 and 0/300 (card c2, owner chose it).
- solution: `KduReadTeardown` owns the order (handle_exception, env.destroy, decompressor.reset, then codestream.destroy) when a catch recorded a `kdu_exception`, and finishes an active decompressor otherwise (card c1, `is_active()`); the decompressor is declared before the guard. Fixture `j2k_rejected_mid_decode.jp2` and corpus seed `kdu_teardown_after_decode_error.jp2`.
- prevention: `J2kErrorText.RejectedMidDecodeFailsCleanly` (threaded, requires the stripe-decode error text), the j2k corpus replay, the ARCH-MAP `format_handlers` boundary rule, and the extended learning `docs/learnings/architecture/kakadu-teardown-order-and-pod-templates-accepting-std-string.md`. Open follow-up (c3, A): the explicit `finish()` outside any `try`, as its own issue.

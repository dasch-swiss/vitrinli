---
plan: docs/specs/2026-12-13-convert-memory/01-test-convert-memory-harness-plan.md
target_repo: /Users/subotic/_github.com/dasch-swiss/vitrinli
base_commit: 84a79bc4d7d04cb42d6cf473f8f04593f3d11fb3
branch: impl/convert-memory-harness
started: 2026-12-13
unit: harness
unit_state: done
final_state: 8
started_from: 527e0e2dd8292a21aa153568bb4b0665ef9593f8
curated_from: a0128f6d950bcb2a53b8b7d37f56b525d657977c
problem: >
  Nothing measures how much memory sipi convert needs for a given image shape.
  Production must ingest TIFFs of 4 GB and more (DEV-8565), and a probe showed
  peaks of 1.2 to 4.3 times the decoded size, decided mostly by how well the
  content compresses. DEV-8488 asks for a repeatable measurement; the owner
  wants it as a local Bazel target, outside CI.
status: complete
---

# Execution Journal: 01-test-convert-memory-harness-plan, unit harness

## Phases

| phase | status | phase_base | review_fix_rounds |
|-------|--------|------------|-------------------|
| 1 | reviewed | vitrinli@84a79bc4 | 1 |

## Chunk queue

- 1.1: `//src/cli/rust:sipi` visible to `//tools/measure-convert-memory`
- 1.2: the harness: script, BUILD target, recipe, documentation
- 1.3: measurements and proofs (tiff-variants, 4gb-tiffs, extra buffer, failure paths)

## Chunks

| id | repo | status | commit(s) | summary | blocker |
|----|------|--------|-----------|---------|---------|
| 1.1 | vitrinli | complete | d3f71f67 | `//src/cli/rust:sipi` visible to the harness package | none |
| 1.2 | vitrinli | complete | a5e62e5f | script, `manual` py_binary, recipe, three documentation edits | none |
| 1.3 | vitrinli | complete | — | both reports recorded, extra-buffer and failure-path proofs hold (Notes) | none |

## Deferrals

- [settled] Phase 1: `ARCH-MAP.md` is stale for `cli`: the "Used by" line omits `//tools/measure-convert-memory`, a consumer of `//src/cli/rust:sipi`, and the fingerprint changed. Goes to `final`, whose ship order runs `/dune:dune-map update`.
  settled: 2026-12-13, `final` refreshed the `cli` entry, and the `image` entry, which was stale on `main` since `324053ea`.

## Deviations

## Side findings

- [settled] Phase 1: `just bazel-coverage` fails on macOS with exit 3 on this branch and on its base `84a79bc4`, with the same 38 of 81 targets (all `//test/e2e`, the `//src/scripting/rust` tests, `//src/server/rust:sipi_unit_test`, `parse_request_fuzz`).
  Cause as far as traced: instrumented processes segfault at exit while the LLVM profile runtime writes the profile (`initializeValueProfRuntimeRecord` under `lprofWriteDataImpl`, in the macOS crash report of `image_test`); in `config_parse_test` all assertions pass first. The crash reports also name `sipi`, `runtime_test` and `bindings_test`. Why the runtime reads a bad record is not traced.
  CI runs coverage on Linux only (`coverage.yml`, ubuntu-24.04), so it would not see this. Not caused by this unit; nothing was changed for it.
  settled: 2026-12-13, `057106a3` on `main` drops the macOS coverage run from the build check; the branch is rebased onto it at the owner's request. `started_from` is the replayed plan commit.
  Other gates on this branch: `just commit-lint`, `just bazel-rustfmt-check`, `just bazel-clippy-check`, `just bazel-test` (81 pass) and `just bazel-build` pass. The phase review had not run then.

## Owner decisions

- 2026-12-13: after the `failed` report on macOS coverage, the owner asked to rebase onto `origin/main`, where `057106a3` no longer asks for that run. The unit goes on without it.

## Notes

### Phase 1: reports

`just measure-convert-memory tiff-variants`:

```text
OS:     macOS-27.2.1-arm64-arm-64bit
CPUs:   16
sipi:   sipi 10.2.0, <bazel-bin>/tools/measure-convert-memory/measure-convert-memory.runfiles/_main/src/cli/rust/sipi
Python: 3.12.12, <bazel-bin>/tools/measure-convert-memory/measure-convert-memory.runfiles/rules_python++python+python_3_12_aarch64-apple-darwin/bin/python3
RGB 8-bit, strips, compresses-poorly: peak 3.26 × decoded size, output 0.58 × decoded size (decoded 300,000,000 bytes, peak 977,436,672 bytes, 1.9 s)
RGB 8-bit, strips, compresses-well: peak 1.44 × decoded size, output 0.04 × decoded size (decoded 300,000,000 bytes, peak 431,210,496 bytes, 0.4 s)
RGB 16-bit, strips, compresses-poorly: peak 4.28 × decoded size, output 0.81 × decoded size (decoded 600,000,000 bytes, peak 2,568,355,840 bytes, 4.4 s)
RGB 16-bit, strips, compresses-well: peak 1.27 × decoded size, output 0.03 × decoded size (decoded 600,000,000 bytes, peak 759,382,016 bytes, 0.6 s)
grey 8-bit, strips, compresses-poorly: peak 3.72 × decoded size, output 0.57 × decoded size (decoded 100,000,000 bytes, peak 372,408,320 bytes, 0.6 s)
grey 8-bit, strips, compresses-well: peak 1.56 × decoded size, output 0.02 × decoded size (decoded 100,000,000 bytes, peak 155,992,064 bytes, 0.2 s)
RGB 8-bit, tiles, compresses-poorly: peak 3.26 × decoded size, output 0.58 × decoded size (decoded 300,000,000 bytes, peak 977,338,368 bytes, 1.9 s)
RGB 8-bit, tiles, compresses-well: peak 1.44 × decoded size, output 0.04 × decoded size (decoded 300,000,000 bytes, peak 431,177,728 bytes, 0.4 s)
RGB 8-bit, strips, separate planes, compresses-poorly: peak 4.67 × decoded size, output 0.58 × decoded size (decoded 300,000,000 bytes, peak 1,402,404,864 bytes, 2.0 s)
RGB 8-bit, strips, separate planes, compresses-well: peak 3.44 × decoded size, output 0.04 × decoded size (decoded 300,000,000 bytes, peak 1,031,208,960 bytes, 0.6 s)
RGB 8-bit, tiles, separate planes, compresses-poorly: peak 3.26 × decoded size, output 0.58 × decoded size (decoded 300,000,000 bytes, peak 977,207,296 bytes, 2.2 s)
RGB 8-bit, tiles, separate planes, compresses-well: peak 1.44 × decoded size, output 0.04 × decoded size (decoded 300,000,000 bytes, peak 431,128,576 bytes, 0.5 s)
RGB 8-bit, strips, BigTIFF, compresses-poorly: peak 3.26 × decoded size, output 0.58 × decoded size (decoded 300,000,000 bytes, peak 977,387,520 bytes, 1.8 s)
RGB 8-bit, strips, BigTIFF, compresses-well: peak 1.44 × decoded size, output 0.04 × decoded size (decoded 300,000,000 bytes, peak 431,259,648 bytes, 0.4 s)
RGB 8-bit, strips, orientation 6, compresses-poorly: peak 3.77 × decoded size, output 0.58 × decoded size (decoded 270,000,000 bytes, peak 1,019,232,256 bytes, 2.2 s)
RGB 8-bit, strips, orientation 6, compresses-well: peak 2.47 × decoded size, output 0.04 × decoded size (decoded 270,000,000 bytes, peak 667,959,296 bytes, 0.8 s)
```

`just measure-convert-memory 4gb-tiffs`:

```text
OS:     macOS-27.2.1-arm64-arm-64bit
CPUs:   16
sipi:   sipi 10.2.0, <bazel-bin>/tools/measure-convert-memory/measure-convert-memory.runfiles/_main/src/cli/rust/sipi
Python: 3.12.12, <bazel-bin>/tools/measure-convert-memory/measure-convert-memory.runfiles/rules_python++python+python_3_12_aarch64-apple-darwin/bin/python3
RGB 8-bit, strips, BigTIFF, compresses-poorly: peak 3.07 × decoded size, output 0.58 × decoded size (decoded 4,332,000,000 bytes, peak 13,287,882,752 bytes, 28.6 s)
RGB 16-bit, strips, BigTIFF, compresses-poorly: peak 4.17 × decoded size, output 0.81 × decoded size (decoded 4,309,440,000 bytes, peak 17,973,805,056 bytes, 32.2 s)
```

Every case with a row in the plan's table agrees within 0.3 (largest difference 0.12: orientation 6, `compresses-well`, 2.47 against 2.35).

### Phase 1: proofs

A 300,000,000-byte `mmap` buffer, every page written, in `src/cli/cpp/cli_app.cpp`, reverted afterwards. Base case RGB 8-bit strips:

| Buffer held across | `compresses-poorly` | `compresses-well` |
|---|---|---|
| nothing | 3.26 | 1.44 |
| `read_source_with_deadline` | 3.26 | 2.19 |
| `img.write` | 4.26 | 2.44 |

Failure paths, both exit 1 and print no ratio:

- `--timeout 0.01`: `RGB 8-bit, strips, compresses-poorly: FAILED, exceeded the time limit of 0.01 s`, all 16 cases.
- Fixture cut to half its size: `RGB 8-bit, strips, compresses-poorly: FAILED, exit code 1`, followed by sipi's stderr.

Writer check beyond the plan: at 1001 × 779, for 8 and 16 bits, RGB and grey and both contents, `sipi compare` finds tiles, separate planes and BigTIFF identical to classic contiguous strips (40 comparisons).

### Phase 1: review

Six reviewers (consistency, dune, code-simplicity, reference, devops, python), no Critical, one fix round.

- Fixed: an unreadable `--json` report is now a named failure and no longer ends the run with a traceback (checked with a fake `sipi`); `KeyboardInterrupt` uses a plain `try`.
- Measured: on Linux (`python:3.12-slim`, arm64) `/bin/true` spawned after a fixture reports 67 to 74 MiB, the parent's own peak. It is a floor, not an addition, and every case decodes to 100 MB or more, so no reading changes. A comment in the script states the limit. The harness itself has not run on Linux.
- Deferred: the `ARCH-MAP.md` update.
- Not done: a grep gate against use in CI. Optional, and the plan does not ask for it.

### Phase 1: stacked

The plan branch already stood at `started_from`, so the rebase changed nothing. The re-review of the curated commits (consistency, python, reference) found no Critical or Warning. Not taken: catching `TypeError` for a `--json` report that is not an object, which `sipi` never writes. PR: https://github.com/dasch-swiss/vitrinli/pull/890

### final

- Review of the whole stack against `main`: consistency, code-simplicity, dune, reference, devops and python. No Critical. One Warning, splitting `measure()` into helpers, is refuted: it names no defect, and the function is one sequence with no second caller. One suggestion taken: the page description in `docs/mkdocs.yml` names the new section.
- `just measure-convert-memory tiff-variants` ran again on the stacked head: all 16 ratios as in the first report, within 0.01.
- `eng.yaml` lists no `ship` steps for these files. No card and no deviation is open.
- The learning is `docs/learnings/testing/the-fixture-content-decides-what-a-peak-memory-measurement-can-see.md`.
- The 16-bit `4gb-tiffs` case varies between runs: 3.80, 4.17, 4.28, 4.32 and 4.32 in five runs on one machine; the 8-bit case gave 3.07 each time. The cause is not traced. The benchmarking guide asks for repeated runs and the highest reading.
- Not done: a run of the harness on Linux. No Docker daemon was running on this machine.

## Closeout

- root_cause: nothing in the repository measured the memory of a whole `sipi convert`; the microbenchmarks measure time, and the allocator replay measures the server under load.
- investigation: a probe showed that the content, not only the shape, decides the peak (1.35 against 3.31 times the decoded size for one shape). An extra decoded-size buffer then showed that each content hides what the other exposes. `just bazel-coverage` failed on macOS on the base revision too; `057106a3` on `main` dropped it from the build check.
- solution: `//tools/measure-convert-memory`, a `manual` `py_binary` behind `just measure-convert-memory`: generated TIFFs, one process per convert, peak from `wait4`, two contents per shape, a fixture check, and a named failure with exit code 1 instead of a ratio.
- prevention: run the harness before and after a change to the convert path, on one machine; prove a new measurement with an added buffer of known size.

---
title: "test: measure the peak memory of sipi convert per image shape, locally"
type: test
date: 2026-12-13
author: "Ivan Subotic"
status: implemented
repository: dasch-swiss/vitrinli
repositories: []
linear: DEV-8488
---

# test: measure the peak memory of sipi convert per image shape, locally

## Overview

`just measure-convert-memory` runs `sipi convert` the way ingest does, over generated TIFFs of every relevant shape. It prints the peak resident memory of each convert as a multiple of the decoded pixel size. It is a Bazel target, `//tools/measure-convert-memory`, tagged `manual` and wrapped by a `just` recipe, like `just bench-compare`. CI does not run it.

The harness only measures. It is the before/after check for DEV-8566 (Kakadu writes its output in steps) and DEV-8567 (streaming the TIFF into the compressor).

## Problem Statement / Motivation

Production must ingest TIFFs of 4 GB and more (DEV-8565). `sipi convert` needs 3 to 4.5 times the decoded pixel size, and nothing in the repository measures that. Nobody can say which part of the peak is avoidable, or prove that a change lowered it.

## Measured before planning

A throwaway probe on 13 December 2026, at `324053ea`, on macOS arm64 with 16 cores and a `-c opt` binary. Command: `sipi convert in.tif out.jp2 --json --format jpx --topleft`. Uncompressed TIFFs; peak from `wait4`. `compresses-poorly` is a gradient with four bits of noise, closer to a photograph; `compresses-well` is a gradient without noise.

| Case (10,000 × 10,000 unless stated) | Output / decoded | Peak / decoded |
|---|---|---|
| RGB 8-bit strips, `compresses-poorly` | 0.60 | 3.31 |
| RGB 8-bit strips, `compresses-well` | 0.01 | 1.35 |
| RGB 16-bit strips, `compresses-poorly` | 0.83 | 4.31 |
| RGB 16-bit strips, `compresses-well` | 0.02 | 1.23 |
| RGB 8-bit tiles, `compresses-well` | 0.01 | 1.34 |
| RGB 8-bit separate-plane strips, `compresses-well` | 0.00 | 3.33 |
| RGB 8-bit, orientation 6, `compresses-poorly` | 0.61 | 3.70 |
| RGB 8-bit, orientation 6, `compresses-well` | 0.01 | 2.35 |
| Grey 8-bit strips, `compresses-well` | 0.00 | 1.50 |
| RGB 8-bit strips, `compresses-poorly`, 2,000 × 2,000 | 0.61 | 6.1 |
| RGB 8-bit BigTIFF, `compresses-poorly`, 38,000 × 38,000 | 0.60 | 3.12 (12.6 GiB) |
| RGB 16-bit BigTIFF, `compresses-poorly`, 26,800 × 26,800 | 0.83 | 4.27 (17.1 GiB) |

What follows from it:

1. **The content of the fixture decides the result.** The same image shape needs 1.35 or 3.31 times its decoded size, depending only on how well it compresses. A gradient alone hides most of the peak.
2. **Both contents are needed.** With `compresses-poorly` content the peak comes during compression, and an extra full-size buffer during decode stays below it, unseen. `compresses-well` content shows that buffer, and hides the compressor's memory.
3. **The reading is stable.** At 10,000 × 10,000, repeated runs agreed to 0.01, so one run per case is enough.
4. **Small images are no use.** At 2,000 × 2,000 the fixed cost of the process dominates.
5. **The method reproduces DEV-8478**, which read 13.4 and 17.5 GiB for the two large files on Linux with other content.
6. **Compressed data seems to be the largest part of the `compresses-poorly` peak.** About 2 of the 3.3 appear only with that content, for an output of 0.6. This is an observation for DEV-8566, not a proven cause.

## Proposed Solution

**`//tools/measure-convert-memory`**, a `py_binary` over `measure_convert_memory.py`, standard library only. It runs on the Python toolchain Bazel pins, and has `//src/cli/rust:sipi` as `data`, so Bazel builds the binary it measures:

- **Fixtures.** It writes each uncompressed TIFF into a `tempfile.TemporaryDirectory`, pixel data first, then the one IFD, then the IFD offset in the header. It removes fixture and output before the next case.
- **Content.** Each row is a slice of a prepared block of bytes, 2 MiB in size, at an offset that depends on y: a gradient with four bits of seeded noise for `compresses-poorly`, a plain gradient for `compresses-well`, whose offset moves slowly with y so that neighbouring rows stay alike. Offsets are whole pixels. Tiles and separate planes are cut from the same rows, so every layout holds the same picture. Computing each sample in Python would take minutes per file; slicing takes well under a second for 300 MB.
- **Measurement.** It starts `sipi convert <in> <out> --json --format jpx --topleft` with stdout and stderr going to files, and polls `os.wait4(pid, os.WNOHANG)` until the child ends or its time limit passes. `wait4` gives the resource usage of that one child. `ru_maxrss` is in bytes on macOS and in KiB on Linux.
- **Report.** A header with OS, CPU count, sipi version and Python path, then one line per case: decoded bytes, peak bytes, peak / decoded, output / decoded, seconds. A line reads like `RGB 8-bit, tiles, compresses-poorly: peak 3.3 × decoded size`.

**`just measure-convert-memory <images>`** is `bazel run -c opt --stamp //tools/measure-convert-memory -- <images>`. Without `--stamp`, sipi reports its version as `0.0.0-unstamped`, and a report does not say which build it measured. `tiff-variants` is the default; `4gb-tiffs` runs the 4.3 GB files.

## Alternative Approaches Considered

| Option | Why not |
|---|---|
| A Rust test under `test/e2e` with a CI ceiling, as DEV-8488 first asked | The owner keeps the check out of CI for now. A report run by hand is a program, not a test; in Rust it also needs an `unsafe` `wait4` call |
| A plain script started by the recipe, like `tools/loadtest/loadgen.py` | Uses whatever `python3` the machine has, and Bazel does not know which `sipi` it measures |
| A gradient fixture only | Hides the compressor's memory: 1.35 against 3.31 |
| A noisy fixture only | Hides an extra buffer during decode |
| `RUSAGE_CHILDREN` | Reports the largest child so far, so one case would hide the next |
| A stored baseline file that the script compares with | The numbers depend on the machine. Before and after are two runs on one machine, compared by eye, as with `just loadtest-decode` |

## Technical Considerations

- **Failures are not measurements.** A convert that exits non-zero, dies by a signal or exceeds its time limit has no ratio. The script names the case and the cause, prints the child's stderr, goes on with the next case, and exits 1 at the end.
- **Fixture check.** `--json` reports `width`, `height`, `channels` and `bps` of the decoded image after rotation. The script compares them with the case, so a writer that produces another shape than the case names is a failure. So is a `compresses-poorly` output below 0.1 of the decoded size, or a `compresses-well` output above it: a blank image, or a gradient that does not compress, would otherwise pass as a measurement.
- **Time limit.** `os.wait4` has no timeout, hence the polling. At the limit the script kills the child and then waits for it with a blocking `wait4`. It never calls `Popen.wait()` or `Popen.poll()`: they reap the child, and its resource usage is lost.
- **Fixture geometry.** Edge tiles are stored at the full 256 × 256, padded with zeros. Strips have 16 rows, the last one fewer when the height needs it. Separate planes are stored one plane after the other. Decoded bytes are width × height × samples × bytes per sample, never the padded size.
- **Decode deadline.** The offline verbs stop a decode after 120 s (`kDefaultDecodeTimeoutMs`, `src/ffi/cpp/engine_context.h:34`). The 4.3 GB converts took about 30 s in total.
- **CPU count.** Kakadu starts one thread per processor (`kakadu_thread_count()`, `src/format_handlers/cpp/SipiIOJ2k.cpp:81`), which may change the peak. The report states the count, and runs from different machines are not compared.
- **Finding `sipi`.** The target passes `--sipi $(rootpath //src/cli/rust:sipi)` in `args`; `bazel run` starts the program in its runfiles tree.
- **Python.** The script runs on the Python 3.12 that Bazel pins. The start script Bazel generates needs some `python3` on the PATH, as `just bench-compare` already does.
- **Visibility.** `//src/cli/rust:sipi` is visible only to `//src` and `//test/e2e` (`src/cli/rust/BUILD.bazel:165-168`). The new package is added to that list.
- **Not in CI.** CI's recipes name `//src/...`, `//test/unit/...`, `//test/approval/...` and `//test/e2e/...`, never `//tools/...`. The `manual` tag also keeps the target out of `//...`. `rules_python` is a dev dependency, which holds for the root module only; `tools/benchmark` already relies on it.

## Implementation Phases

#### Phase 1: The local harness

depends on: none

- [ ] Add `tools/measure-convert-memory/measure_convert_memory.py` and `tools/measure-convert-memory/BUILD.bazel`: the `py_binary` `measure-convert-memory` with `main = "measure_convert_memory.py"`, `tags = ["manual"]`, `testonly = True`, and `sipi` as `data` and argument. Add the package to the visibility of `//src/cli/rust:sipi`.
- [ ] Write the streaming TIFF writer: classic TIFF and BigTIFF, 8 and 16 bits, 1 and 3 samples, strips and 256 × 256 tiles, contiguous and separate planes, the Orientation tag, and the contents `compresses-poorly` and `compresses-well`. It holds at most one strip or one row of tiles in memory.
- [ ] Add the measurement, the fixture check, the failure handling and the report described above. A `--timeout` option sets the time limit per convert, 600 s by default.
- [ ] Add the set `tiff-variants` at 10,000 × 10,000. The base case is RGB, 8-bit, strips, contiguous, classic, orientation 1. Each other case changes one property: 16-bit, grey, tiles, separate-plane strips, separate-plane tiles, BigTIFF, and orientation 6, stored at 10,000 × 9,000 and reported by `--json` as 9,000 × 10,000. Every case runs first as `compresses-poorly`, then as `compresses-well`.
- [ ] Add the set `4gb-tiffs`, `compresses-poorly` BigTIFF strips: 38,000 × 38,000 8-bit RGB and 26,800 × 26,800 16-bit RGB. Before it starts, the script checks for 10 GB of free space in the temporary directory and 24 GiB of physical memory, and stops with a clear message when either is missing.
- [ ] Add the recipe `measure-convert-memory` to the `justfile`, next to `bench-compare`, as `measure-convert-memory images='tiff-variants' *FLAGS=''`, so `just measure-convert-memory tiff-variants --timeout 0.01` works. Its comment says "local dev loop, never CI-gated" and what `4gb-tiffs` needs.
- [ ] Run `just measure-convert-memory tiff-variants` and `just measure-convert-memory 4gb-tiffs`. Each case that the table above also holds agrees within 0.3, or the PR description names the case and the likely cause; orientation 6 is compared with the 10,000 × 10,000 readings. The 2,000 × 2,000 row is not reproduced. Cases without a row are recorded only. Both reports go into the PR description.
- [ ] Prove that both contents are needed, in the local working tree only, in `src/cli/cpp/cli_app.cpp`. Map an extra buffer of the decoded size with `mmap`, write to every page, and `munmap` it afterwards, so no allocator keeps it. First hold it across `read_source_with_deadline` (line 341): the `compresses-well` base case rises by at least 0.5, the `compresses-poorly` one by less than 0.3. Then hold it across `img.write` (line 539) instead: the `compresses-poorly` base case rises by at least 0.7. Record the ratios in the PR description. Revert with `git checkout -- src/cli/cpp/cli_app.cpp`; `git status --short src` then prints nothing for it.
- [ ] Prove the failure paths: `--timeout 0.01`, and a fixture truncated by a temporary local edit, each give a named failure, no ratio, and exit code 1.
- [ ] Document it: a section "Measuring convert memory" in `docs/src/development/benchmarking.md` beside "Concurrent-load measurement" (when to run it, how to read `compresses-poorly` against `compresses-well`, before and after on one machine, never CI-gated); a row in the "Performance Regression Detection" table of `docs/src/development/testing-strategy.md`, whose heading then says four tiers; and `tools/measure-convert-memory/` in the path column of the `memory` module in `CONVENTIONS.md`.
- [ ] Commits: `build(cli)` for the visibility of `//src/cli/rust:sipi`, then `test(memory)` for the target, the recipe and the documentation.
- [ ] Verify: the gate of `eng.yaml`, `just commit-lint && just bazel-rustfmt-check && just bazel-clippy-check && just bazel-test`. Because BUILD files change, also `just bazel-build` and `just bazel-coverage`. `bazel query 'attr(tags, manual, //tools/measure-convert-memory:all)'` lists the target, and `grep -rn measure-convert-memory .github` finds nothing. `git diff --name-only` against the plan branch lists nothing under `.github/` or `test/`, under `src/` only `src/cli/rust/BUILD.bazel`, and no image.
- [ ] Phase review: adversarial review of this phase's commits; verified findings fixed before the next phase starts

## Tabs

Up to 1 unit in parallel.

```yaml
plan_branch: plan/convert-memory
max_parallel: 1
units:
  - unit: harness
    phases: [1]
    depends_on: []
    base: plan
    branch: impl/convert-memory-harness
  - unit: final
```

## Human Actions

| Id | Action | Who | When | Why not the agent |
|----|--------|-----|------|-------------------|
| H1 | Read the plan PR, then answer the start card | Ivan Subotic | before start | Accepting the plan is the owner's |
| H2 | Run `gh stack merge --rebase <top PR>` on the plan's top PR | Ivan Subotic | after ship | Merging is the owner's |

## Requirements

- REQ-1 (Event-driven): When a case runs, the harness shall report the peak resident memory of the `sipi convert` process, the decoded pixel bytes and their ratio. Check: the report of `just measure-convert-memory tiff-variants`.
- REQ-2 (Ubiquitous): The harness shall measure each convert on its own. Check: in `tiff-variants`, a `compresses-well` case that runs after a `compresses-poorly` one reports its own, lower ratio.
- REQ-3 (Unwanted-behaviour): If a convert fails, is killed or exceeds its time limit, then the harness shall name the case and the cause, report no ratio, and exit 1. Check: the failure-path proof of Phase 1.
- REQ-4 (Ubiquitous): The harness shall cover 8 and 16 bits, RGB and grey, strips and tiles, contiguous and separate planes, classic TIFF and BigTIFF, and one rotated orientation. Check: the cases in the `tiff-variants` report, each confirmed by the fixture check.
- REQ-5 (Ubiquitous): The harness shall show an extra full-size pixel buffer, during decode and during compression. Check: the two proofs of Phase 1.
- REQ-6 (Event-driven): When the owner runs `just measure-convert-memory 4gb-tiffs`, the harness shall measure one 8-bit and one 16-bit file of about 4.3 GB. Check: the recorded report.
- REQ-7 (Ubiquitous): The harness shall not run in CI. Check: the target is tagged `manual`, the stack changes nothing under `.github/`, and no workflow calls the recipe.
- REQ-8 (Ubiquitous): The harness shall run through Bazel, with the pinned Python and the `sipi` of the same build. Check: the report header names Python 3.12 from Bazel's toolchain, and `--sipi` points into the runfiles tree.

## Out of Scope

- A CI gate or ceiling on the ratio. The owner decided on 13 December 2026 to keep the check out of CI for now.
- Reducing the peak: DEV-8566 and DEV-8567.
- The ingest side: DEV-8568 and DEV-8124.
- Compressed input TIFFs, JPEG and PNG input, and the server's decode path.

## Normative Sources

1. The owner's decisions of 13 December 2026: the harness is a Bazel target, and it does not run in CI; production must ingest TIFFs of 4 GB and more (DEV-8565).
2. DEV-8488, as updated on 13 December 2026.
3. `CLAUDE.md`, `CONVENTIONS.md` and `docs/src/development/commit-conventions.md`.

## Dependencies & Risks

- **Nothing stops a regression by itself.** A change that raises the peak is noticed only when someone runs the harness. The benchmarking guide therefore names it as the check for changes to the convert path.
- **macOS is not production.** Linux links another allocator (mimalloc), so a peak measured on a Mac is an estimate. The script runs on both; a claim about production needs a Linux run.
- **A full machine reads too low.** When the system compresses or swaps the child's pages, peak resident memory no longer shows all it needs. The benchmarking guide says to run the harness with enough free memory, above all `4gb-tiffs`.

## Success Metrics

- Baseline: the table in "Measured before planning", reproduced by the harness within 0.3 for every case both hold.
- Both buffer proofs and both failure proofs behave as stated.

## References

- `tools/benchmark/BUILD.bazel` and the `bench-compare` recipe in the `justfile`: the pattern this follows
- `src/cli/cpp/cli_app.cpp:341-432`: decode deadline and `--topleft`; line 539: the write
- `src/format_handlers/cpp/SipiIOJ2k.cpp:1972-2026`: the compressor calls
- `src/format_handlers/cpp/SipiIOTiff.cpp:762-802`: separate-plane strips use extra full-size buffers
- `docs/src/development/allocator-replay.md`: the other local memory measurement, for the server under load
- `docs/learnings/workflow/just-bench-misses-the-binary-under-remote-download-minimal.md`: why the recipe uses `bazel run`

---
title: "The fixture's content decides what a peak-memory measurement can see"
date: 2026-12-13
category: "testing"
component: "memory"
module: "`measure()`, `wait_for()` and `Picture` in `tools/measure-convert-memory/measure_convert_memory.py`"
problem_type: "measurement-blind-spot"
severity: "medium"
symptoms: "The same 10,000 x 10,000 8-bit RGB TIFF needed 1.44 or 3.26 times its decoded size in `sipi convert`, depending only on its content. A decoded-size buffer added to the decode did not change the 3.26 reading at all."
root_cause: "Peak resident memory is the maximum over the phases of a process. Content that compresses poorly puts the peak into the JPEG 2000 compression, so a buffer held during decode stays below it. Content that compresses well leaves the compressor small, so it hides the compressor's memory."
tags: [memory, peak-rss, ru_maxrss, wait4, rusage-children, fixture, jpeg2000, kakadu, convert, benchmark]
related:
  - ./a-test-of-an-extreme-request-can-pass-because-of-the-bug.md
issue: "DEV-8488"
---

# The fixture's content decides what a peak-memory measurement can see

## Problem

`just measure-convert-memory` reports the peak resident memory of one
`sipi convert` as a multiple of the decoded size. The image shape alone does
not determine that number: a smooth gradient and the same gradient with noise
differ by more than a factor of two. A harness with one of the two contents
reports plausible, repeatable numbers and misses a whole class of regressions.

## Root Cause

A peak is a maximum over phases, not a sum. Only the phase that holds the
maximum is visible; memory added to any other phase is not, until it exceeds
the maximum. The content moves the maximum between decode and compression.

Shown with a 300,000,000-byte buffer (the decoded size) mapped into
`convert`, every page written, for 8-bit RGB strips on macOS arm64:

| Buffer held across | `compresses-poorly` | `compresses-well` |
|---|---|---|
| nothing | 3.26 | 1.44 |
| decode | 3.26 | 2.19 |
| write | 4.26 | 2.44 |

## Solution

Every image shape in `tiff-variants` runs with both contents, and the two
are read together: a rise in `compresses-well` alone points at decode or the
pixel operators, a rise in both at the write. The harness checks the output
size against the content's expected side of 0.1, so a fixture that lost its
noise is a failure and not a reading.

Three traps of the reading itself:

- **`RUSAGE_CHILDREN` holds the largest child so far**, so one case hides every
  smaller case after it. `os.wait4(pid, ...)` gives the usage of that one
  child. `Popen.wait()` and `Popen.poll()` reap the child and lose it, which
  is why the harness starts the child with `os.posix_spawn`.
- **On Linux the child's `ru_maxrss` starts at the parent's own peak**, because
  exec carries it over: `/bin/true` started after a fixture was written
  reported 67 to 74 MiB. It is a floor, not an addition, so each case must
  decode to well above it.
- **The unit differs**: bytes on macOS, KiB on Linux.

## Prevention

- Before trusting a peak-memory harness, add a buffer of known size to each
  phase and check that at least one case reports it. A harness that was never
  shown a regression proves nothing.
- Choose fixtures by the phase whose memory they expose, not only by shape.
- Compare runs from one machine only. The peak depends on Kakadu's thread
  count, one per processor, and on the allocator.

## References

- `docs/src/development/benchmarking.md`, "Measuring convert memory"

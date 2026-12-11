---
title: "A test of an extreme request can pass because of the bug a fix removes"
date: 2026-12-11
category: "testing"
component: "iiifparser"
module: "`SipiSize::get_size` `PIXELS_XY` in `src/iiifparser/cpp/value_objects/SipiSize.cpp`, `SipiIOJ2k::read_image` (the `redonly` scale skip), `test/e2e/tests/iiif_compliance.rs` `size_upscale_exact`, `test/e2e/tests/security.rs` `decompression_bomb_rejection`"
problem_type: "test-asserts-status-not-output"
severity: "high"
symptoms: "`/iiif/3/lena512.jp2/full/^1024,1024/0/default.jpg` returned a 512x512 image with status 200, and `size_upscale_exact` passed. After the fix, `decompression_bomb_rejection` (`^100000,100000` on the same file) timed out on a 64 GiB host."
root_cause: "In `get_size`, a `^w,h` side larger than the image left its exact-match flag true, so the size came back reduce-only and the JPEG 2000 reader skipped `scale_with`. The upscale e2e test checked only the status code. The bomb test passed only because the reader skipped the scale; with the scale running, its outcome depended on the memory envelope, which auto-detects host RAM."
tags: [e2e, assertions, iiif, size, upscale, reduce-only, jpeg2000, kakadu, memory-budget, admission-mode, host-dependent, iiifparser]
related:
  - ./fuzz-finding-outside-the-boundary-domain-is-a-harness-bug.md
  - ./timeout-e2e-must-be-bounded.md
issue: "DEV-8540"
---

# A test of an extreme request can pass because of the bug a fix removes

## Problem

`SipiSize::get_size` returns a `redonly` flag: true when the Decode level
alone yields the requested size. `SipiIOJ2k::read_image` is the only reader
that reads it, and it skips its scale step when the flag is set. For `^w,h`,
a side larger than the image kept its exact-match flag `true`, so
`^1024,1024`, `^1024,512` and `^512,1024` on a 512x512 image came back
reduce-only. A JPEG 2000 source was served at its own size. TIFF, PNG and
JPEG scale whenever the size is not `FULL`, so only JPEG 2000 was wrong.

Two tests hid it:

- `size_upscale_exact` asserted the status (`200 || 501`), never the
  decoded dimensions.
- `decompression_bomb_rejection` asked for `^100000,100000` on
  `lena512.jp2` and passed. It passed because the reader skipped the scale,
  not because anything refused the request.

## Root Cause

The bug produced a well-formed response, so only an assertion on the
output could see it. With the fix, the bomb request really scales. The
memory budget's estimate counts the scaled output, but the envelope
(`--memory-limit 0`) is sized from host RAM. On a 64 GiB host the ~30 GB
estimate fit the full lane, so the request was admitted and ran past the
client timeout. On a smaller host it would have been refused. The test's
outcome depended on the machine.

## Solution

- `get_size` sets the exact-match flag to `false` for a side larger than the
  image. `redonly_p` and `DecodeDims::reduce_only` say so in their doc
  comments.
- `size_upscale_exact` requires status 200 and decodes the body with
  `image::load_from_memory`, asserting 1024x1024. It got 512x512 before the
  fix.
- `decompression_bomb_rejection` starts its own server with
  `--admission-mode advanced` and a fixed `--memory-limit 1073741824`, and
  asserts 413. The fixed envelope makes the outcome independent of the host.
  `advanced` is already the shipped default (`SipiConf.h`), and it is named
  so a change of default cannot silently move the test to `basic`, which
  admits an over-budget request.

## Prevention

- An e2e test of an image request asserts what the image is (its
  dimensions, a pixel, its format), not only the status. A status-only test
  passes for every wrong image.
- When a fix makes a previously skipped step run, re-read every test that
  sends an extreme input down that path. A test that "rejects" an extreme
  request may be passing because the work was never done.
- A test whose outcome rests on a resource limit pins the limit. An
  auto-detected limit (host RAM, CPU count) makes the result depend on the
  machine.
- Read a default from the code before reasoning from it. The size unit's
  first decision card said the default admission mode was `basic`; the code
  ships `advanced`, and the card was corrected before the owner answered.

## Verification

Run on 2026-12-11 on this branch:

```
$ grep -n 'admission_mode_str' src/ffi/cpp/SipiConf.h
63:  std::string admission_mode_str{ "advanced" };   //!< "basic", "advanced" (shipped default: advanced)
```

The Rust shell reads the mode back from the engine and falls back to
`Basic` only when the engine is not installed
(`src/server/rust/src/routes.rs`, `ffi::admission_mode()`).

## References

- `ARCH-MAP.md`, the iiifparser boundary rule on reduce-only.
- DEV-8540, DEV-8541.

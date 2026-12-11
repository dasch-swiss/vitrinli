---
title: "A switch default that copies nothing turns an unsupported input into a successful blank image"
date: 2026-12-11
category: "architecture"
component: "format_handlers"
module: "`SipiIOTiff::read_image` (pyramid-level selection), `read_standard_data` / `read_tiled_data` in `src/format_handlers/cpp/SipiIOTiff.cpp`"
problem_type: "buffer-sized-from-other-header"
severity: "high"
symptoms: "A sized read of a crafted two-IFD TIFF (8-bit first IFD, 16-bit level) overflowed the decode buffer: the strip reader's 16-bit memcpy wrote twice the row width, the tiled reader's TIFFReadTile wrote twice its tile buffer. A level at 32 bits under a 16-bit first IFD, or 2 bits under 8, returned an all-zero image with success."
root_cause: "read_image sizes the buffer and picks its element type from the first IFD, then decodes the selected pyramid level, whose readers re-read the level's own tags. Their guards count elements, not bytes, so a level of the other element width passed them. The readers' per-depth switches ended in `default:;`, so a depth with no case copied nothing and the read reported success."
tags: [tiff, pyramid, ifd, buffer-overflow, element-width, bits-per-sample, switch-default, single-source, security, format_handlers]
related:
  - ./input-caps-do-not-bound-copied-parse-state.md
  - ../testing/fuzz-finding-outside-the-boundary-domain-is-a-harness-bug.md
issue: "DEV-8537"
---

# A switch default that copies nothing turns an unsupported input into a successful blank image

## Problem

A pyramid TIFF holds one IFD per level. `SipiIOTiff::read_image` reads the
first IFD, sizes the decode buffer and picks its element type (`uint8_t`
for 1 to 8 bits, `uint16_t` for 12 and 16), then a sized read selects a
level with `TIFFSetDirectory` and decodes it. The readers re-read that
level's own tags. Two defects followed:

- **Element width.** The readers' size guards compare element counts with
  the buffer, so an 8-bit first IFD and a 16-bit level of the same sample
  count pass them. The strip reader's 16-bit `memcpy` then wrote two bytes
  per sample into a `uint8_t` buffer; the tiled reader's `tilebuf` held
  `TIFFTileSize() >> 1` bytes while `TIFFReadTile` wrote `TIFFTileSize()`.
- **Unsupported depth.** A level at 32 bits under a 16-bit first IFD, or 2
  bits under 8, has the same element width. The strip reader's four
  `switch (bps)` statements handle 1, 4, 8, 12 and 16 and ended in
  `default:;`, so they copied nothing, and the read returned an all-zero
  image with success.

## Investigation

The plan compared only the element width, the one property that changes
the buffer size. The phase review found the unsupported-depth case, and the
owner chose to reject it. The first version put the accepted set
`{1, 4, 8, 12, 16}` in `read_image` next to the element-width check. The
final stack review flagged it: the same set now lived in `read_image` and
in four reader switches. A change to one switch (say, adding 2-bit support)
would be silently overridden by the copy in `read_image`. The rejection
moved into the switches themselves.

## Solution

- At level selection (level > 0), `read_image` checks `TIFFSetDirectory`
  and compares the level's decoded element width (bits per sample `<= 8`
  against 12/16, read with the readers' default of 8) with the first IFD's.
  A mismatch is `kMalformedInput`, before any pixel decode.
- Every per-depth switch in `read_standard_data` returns
  `kUnsupportedFormat` from its `default:`. `read_tiled_data` already
  rejects anything but 8 and 16 before sizing a buffer.
- Nothing else is compared, so valid pyramids still decode: depths within
  one width (a 1-bit bitonal master with 8-bit overviews), different
  compression, photometric or planar configuration per level, JPEG YCbCr
  levels. `TiffPyramidLevel.ValidPyramidsDecodeAtEveryLevel` writes such
  pyramids, 8- and 16-bit wide, and checks each level's own flat colour,
  since `read_image` scales to the requested size whatever level it
  decoded, so dimensions alone prove nothing.

## Prevention

- A `switch` over an input-derived value either handles a case or rejects
  it. `default:;` (or `default: break;`) in a decode loop turns "I can't
  read this" into a successful read of uninitialised or zeroed data.
- Put a rejection where the set of supported values lives. A caller-side
  copy of the reader's case list drifts the first time the reader grows a
  case.
- When a buffer is sized from one header and filled from another, compare
  the properties that determine the bytes written (element width, not
  element count). An element-count guard does not catch a wider element.
- A guard against over-rejection needs fixtures that differ only in the
  property being compared, for each class (8-bit-wide and 16-bit-wide), and
  a mutation run that proves the guard test fails when the check rejects
  too much.

## References

- `ARCH-MAP.md`, the format_handlers rule on sized TIFF reads.
- `test/_test_data/images/malformed/README.md`, the `tiff_pyramid_level_bps_*` rows.
- DEV-8537.

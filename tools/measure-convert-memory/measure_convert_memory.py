"""Measures the peak resident memory of `sipi convert` per image shape.

Writes one uncompressed TIFF per case, converts it to JPEG 2000 and reports the
peak memory of that one process as a multiple of the decoded pixel bytes. How to
read the report: docs/src/development/benchmarking.md, "Measuring convert memory".
"""

import argparse
import json
import os
import platform
import random
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path

CONTENTS = ("compresses-poorly", "compresses-well")
# Output / decoded size that separates the two contents.
CONTENT_BOUNDARY = 0.1

BLOCK_BYTES = 2 * 1024 * 1024
GRADIENT_PERIOD = 512
ROWS_PER_STRIP = 16
TILE_EDGE = 256

SHORT, LONG, LONG8 = 3, 4, 16
TYPE_FORMAT = {SHORT: "H", LONG: "I", LONG8: "Q"}

GB = 1000**3
GIB = 1024**3


@dataclass(frozen=True)
class Case:
    width: int = 10_000
    height: int = 10_000
    samples: int = 3
    bits: int = 8
    tiled: bool = False
    separate_planes: bool = False
    bigtiff: bool = False
    orientation: int = 1

    @property
    def decoded_bytes(self):
        return self.width * self.height * self.samples * self.bits // 8

    @property
    def decoded_shape(self):
        """Width, height, channels and bits of the image after its rotation."""
        size = (self.width, self.height)
        if self.orientation >= 5:
            size = size[::-1]
        return (*size, self.samples, self.bits)

    def __str__(self):
        parts = [
            f"{'RGB' if self.samples == 3 else 'grey'} {self.bits}-bit",
            "tiles" if self.tiled else "strips",
        ]
        if self.separate_planes:
            parts.append("separate planes")
        if self.bigtiff:
            parts.append("BigTIFF")
        if self.orientation != 1:
            parts.append(f"orientation {self.orientation}")
        return ", ".join(parts)


BASE = Case()
IMAGES = {
    "tiff-variants": [
        BASE,
        replace(BASE, bits=16),
        replace(BASE, samples=1),
        replace(BASE, tiled=True),
        replace(BASE, separate_planes=True),
        replace(BASE, separate_planes=True, tiled=True),
        replace(BASE, bigtiff=True),
        replace(BASE, height=9_000, orientation=6),
    ],
    "4gb-tiffs": [
        replace(BASE, width=38_000, height=38_000, bigtiff=True),
        replace(BASE, width=26_800, height=26_800, bits=16, bigtiff=True),
    ],
}


class CaseFailed(Exception):
    def __init__(self, cause, stderr=""):
        super().__init__(cause)
        self.stderr = stderr


class Picture:
    """The rows of one image, cut from a prepared block of pixels.

    The gradient repeats every GRADIENT_PERIOD pixels and the block starts at
    its phase 0, so an offset moved by whole periods changes only the noise.
    """

    def __init__(self, case, content):
        self.noisy = content == "compresses-poorly"
        self.width = case.width
        self.sample_bytes = case.bits // 8
        self.samples = case.samples
        pixels = BLOCK_BYTES // (self.samples * self.sample_bytes)
        self.spare_periods = (pixels - self.width) // GRADIENT_PERIOD - 1

        peak = (1 << case.bits) - 1
        noise_levels = (1 << case.bits) // 16
        half = GRADIENT_PERIOD // 2
        ramp = [
            min(x, GRADIENT_PERIOD - 1 - x) * (peak - noise_levels) // half
            for x in range(GRADIENT_PERIOD)
        ]
        values = [
            ramp[(x + 40 * s) % GRADIENT_PERIOD]
            for x in range(pixels)
            for s in range(self.samples)
        ]
        if self.noisy:
            rng = random.Random(0)
            values = [v + int(rng.random() * noise_levels) for v in values]
        sample_format = "B" if case.bits == 8 else "H"
        self.block = struct.pack(f"<{len(values)}{sample_format}", *values)

    def planes(self, separate):
        """The block and its pixel size, whole or split by sample."""
        if not separate:
            return [(self.block, self.samples * self.sample_bytes)]
        samples = memoryview(self.block).cast("B" if self.sample_bytes == 1 else "H")
        return [
            (samples[s :: self.samples].tobytes(), self.sample_bytes)
            for s in range(self.samples)
        ]

    def row(self, plane, pixel_bytes, y):
        offset = y // 8 % GRADIENT_PERIOD
        if self.noisy:
            offset += y * 7919 % self.spare_periods * GRADIENT_PERIOD
        return plane[offset * pixel_bytes : (offset + self.width) * pixel_bytes]


def strips(case, picture):
    for plane, pixel_bytes in picture.planes(case.separate_planes):
        for top in range(0, case.height, ROWS_PER_STRIP):
            bottom = min(top + ROWS_PER_STRIP, case.height)
            yield b"".join(
                picture.row(plane, pixel_bytes, y) for y in range(top, bottom)
            )


def tiles(case, picture):
    for plane, pixel_bytes in picture.planes(case.separate_planes):
        tile_row_bytes = TILE_EDGE * pixel_bytes
        across = -(-case.width // TILE_EDGE)
        for top in range(0, case.height, TILE_EDGE):
            rows = [
                picture.row(plane, pixel_bytes, y) if y < case.height else b""
                for y in range(top, top + TILE_EDGE)
            ]
            for left in range(0, across * tile_row_bytes, tile_row_bytes):
                yield b"".join(
                    row[left : left + tile_row_bytes].ljust(tile_row_bytes, b"\0")
                    for row in rows
                )


def write_tiff(path, case, content):
    offsets, byte_counts = [], []
    with open(path, "wb") as f:
        f.write(b"\0" * (16 if case.bigtiff else 8))
        for chunk in (tiles if case.tiled else strips)(case, Picture(case, content)):
            offsets.append(f.tell())
            byte_counts.append(len(chunk))
            f.write(chunk)
        f.write(b"\0" * (-f.tell() % 8))
        ifd_offset = f.tell()
        f.write(ifd(case, ifd_offset, offsets, byte_counts))
        f.seek(0)
        if case.bigtiff:
            f.write(struct.pack("<2sHHHQ", b"II", 43, 8, 0, ifd_offset))
        else:
            f.write(struct.pack("<2sHI", b"II", 42, ifd_offset))


def ifd(case, ifd_offset, offsets, byte_counts):
    """The directory, followed by the values too long to sit in an entry."""
    offset_type = LONG8 if case.bigtiff else LONG
    if case.tiled:
        layout = [
            (322, LONG, [TILE_EDGE]),  # TileWidth
            (323, LONG, [TILE_EDGE]),  # TileLength
            (324, offset_type, offsets),  # TileOffsets
            (325, LONG, byte_counts),  # TileByteCounts
        ]
    else:
        layout = [
            (273, offset_type, offsets),  # StripOffsets
            (278, LONG, [ROWS_PER_STRIP]),  # RowsPerStrip
            (279, LONG, byte_counts),  # StripByteCounts
        ]
    tags = sorted(
        [
            (256, LONG, [case.width]),  # ImageWidth
            (257, LONG, [case.height]),  # ImageLength
            (258, SHORT, [case.bits] * case.samples),  # BitsPerSample
            (259, SHORT, [1]),  # Compression: none
            (262, SHORT, [2 if case.samples == 3 else 1]),  # Photometric
            (274, SHORT, [case.orientation]),  # Orientation
            (277, SHORT, [case.samples]),  # SamplesPerPixel
            (284, SHORT, [2 if case.separate_planes else 1]),  # PlanarConfig
            *layout,
        ]
    )

    count_format, word_format, word = ("Q", "Q", 8) if case.bigtiff else ("H", "I", 4)
    directory = struct.pack(f"<{count_format}", len(tags))
    entry_bytes = 4 + 2 * word
    long_values_offset = ifd_offset + len(directory) + len(tags) * entry_bytes + word
    long_values = b""
    for tag, kind, values in tags:
        packed = struct.pack(f"<{len(values)}{TYPE_FORMAT[kind]}", *values)
        if len(packed) > word:
            position = long_values_offset + len(long_values)
            long_values += packed + b"\0" * (-len(packed) % 8)
            packed = struct.pack(f"<{word_format}", position)
        directory += struct.pack(f"<HH{word_format}", tag, kind, len(values))
        directory += packed.ljust(word, b"\0")
    return directory + b"\0" * word + long_values


def wait_for(pid, timeout):
    """Reaps the child; returns its exit code and usage, or None at the limit.

    `wait4` on the pid is the only call that yields the usage of this one
    child. `RUSAGE_CHILDREN` holds the maximum over all children so far.
    """
    deadline = time.monotonic() + timeout
    while True:
        reaped, status, usage = os.wait4(pid, os.WNOHANG)
        if reaped:
            return os.waitstatus_to_exitcode(status), usage
        if time.monotonic() >= deadline:
            os.kill(pid, signal.SIGKILL)
            os.wait4(pid, 0)
            return None
        time.sleep(0.002)


def measure(sipi, case, content, timeout):
    with tempfile.TemporaryDirectory(prefix="convert-memory-") as directory:
        source, target, out, err = (
            os.path.join(directory, name)
            for name in ("in.tif", "out.jp2", "stdout", "stderr")
        )
        write_tiff(source, case, content)

        create = os.O_WRONLY | os.O_CREAT
        argv = [sipi, "convert", source, target, "--json", "--format", "jpx", "--topleft"]
        started = time.monotonic()
        pid = os.posix_spawn(
            sipi,
            argv,
            os.environ,
            file_actions=[
                (os.POSIX_SPAWN_OPEN, 1, out, create, 0o600),
                (os.POSIX_SPAWN_OPEN, 2, err, create, 0o600),
            ],
        )
        finished = wait_for(pid, timeout)
        seconds = time.monotonic() - started

        stderr = Path(err).read_text(errors="replace")
        if finished is None:
            raise CaseFailed(f"exceeded the time limit of {timeout:g} s", stderr)
        exit_code, usage = finished
        if exit_code < 0:
            raise CaseFailed(f"killed by {signal.Signals(-exit_code).name}", stderr)
        if exit_code > 0:
            raise CaseFailed(f"exit code {exit_code}", stderr)

        try:
            image = json.loads(Path(out).read_text())["image"]
            shape = tuple(image[key] for key in ("width", "height", "channels", "bps"))
        except (ValueError, KeyError) as error:
            raise CaseFailed(f"unreadable --json report: {error!r}", stderr) from error
        if shape != case.decoded_shape:
            raise CaseFailed(
                "fixture check: width, height, channels and bits are "
                f"{shape}, expected {case.decoded_shape}",
                stderr,
            )
        output_ratio = os.path.getsize(target) / case.decoded_bytes
        if (output_ratio < CONTENT_BOUNDARY) != (content == "compresses-well"):
            raise CaseFailed(
                f"fixture check: the output is {output_ratio:.2f} × decoded size, "
                f"on the wrong side of {CONTENT_BOUNDARY} for this content",
                stderr,
            )

        # macOS reports ru_maxrss in bytes, Linux in KiB. On Linux it is never
        # below this script's own peak, about 75 MiB, so a case has to decode to
        # more than that.
        peak = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
        return (
            f"peak {peak / case.decoded_bytes:.2f} × decoded size, "
            f"output {output_ratio:.2f} × decoded size "
            f"(decoded {case.decoded_bytes:,} bytes, peak {peak:,} bytes, "
            f"{seconds:.1f} s)"
        )


def require_room_for_4gb_tiffs():
    directory = tempfile.gettempdir()
    free = shutil.disk_usage(directory).free
    if free < 10 * GB:
        sys.exit(f"4gb-tiffs needs 10 GB free in {directory}, found {free / GB:.1f} GB")
    memory = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    if memory < 24 * GIB:
        sys.exit(f"4gb-tiffs needs 24 GiB of memory, found {memory / GIB:.1f} GiB")


def main():
    parser = argparse.ArgumentParser(prog="measure-convert-memory")
    parser.add_argument("--sipi", required=True, help="the sipi binary to measure")
    parser.add_argument("images", choices=IMAGES, help="the set of images to convert")
    parser.add_argument(
        "--timeout",
        type=float,
        default=600,
        help="time limit per convert, in seconds (default: %(default)s)",
    )
    options = parser.parse_args()
    if options.images == "4gb-tiffs":
        require_room_for_4gb_tiffs()

    sipi = os.path.abspath(options.sipi)
    version = subprocess.run(
        [sipi, "--version"], check=True, capture_output=True, text=True
    ).stdout.strip()
    print(f"OS:     {platform.platform()}")
    print(f"CPUs:   {os.cpu_count()}")
    print(f"sipi:   {version}, {sipi}")
    print(f"Python: {platform.python_version()}, {sys.executable}", flush=True)

    contents = CONTENTS if options.images == "tiff-variants" else CONTENTS[:1]
    failed = False
    for case in IMAGES[options.images]:
        for content in contents:
            try:
                result = measure(sipi, case, content, options.timeout)
            except CaseFailed as failure:
                failed = True
                result = f"FAILED, {failure}"
                if failure.stderr:
                    result += f"\n{failure.stderr.rstrip()}"
            print(f"{case}, {content}: {result}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)

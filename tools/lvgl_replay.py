"""Exercise SDL/LVGL pointer input and compare captures with the reference pixels."""

import argparse
import functools
import hashlib
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib


SIZE = 468
SCENARIOS = {
    "toggle": ("idle", "running", "paused", "resumed"),
    "reset": ("reset-running", "reset-paused"),
}
REFERENCE = {
    "idle": "a6ff5f05ae3c99119593d904956fdd4d565811138ab9c5ff299be8108ae93fd6",
    "running": "775833d6a22944f92877218c141f08c0b020e29c43e17f7417d93513030dd16e",
    "paused": "2957677230dabacb8c3b9a19112f5c9e6a78c78f8bc174b853d089173ef9beb0",
    "resumed": "fb0a3ccb1a4086f2f0cae6679e69f8635fa4d7c61b087ad5c0ed5504ab3109ae",
    "reset-running": "948fa0285e5fd3b9d5ff987537a83c420ea8adbff222c077926d7f7dbeacab6b",
    "reset-paused": "a6ff5f05ae3c99119593d904956fdd4d565811138ab9c5ff299be8108ae93fd6",
}


def png_chunk(kind: bytes, data: bytes) -> bytes:
    payload = kind + data
    return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload))


@functools.lru_cache(maxsize=4)
def circular_alpha_mask(size: int) -> bytes:
    """Return a cached per-pixel alpha mask for a circular display of diameter ``size``."""
    center = (size - 1) / 2.0
    radius = size / 2.0
    mask = bytearray(size * size)
    for y in range(size):
        dy = y - center
        row_offset = y * size
        for x in range(size):
            dist = math.hypot(x - center, dy)
            if dist <= radius - 0.5:
                mask[row_offset + x] = 255
            elif dist < radius + 0.5:
                mask[row_offset + x] = max(0, min(255, round(255.0 * (radius + 0.5 - dist))))
    return bytes(mask)


def write_png(path: Path, pixels: bytes, *, circular: bool = True, size: int = SIZE) -> None:
    """Write RGB565 pixels as a round RGBA PNG (default) or square RGB PNG."""
    expected_bytes = size * size * 2
    if len(pixels) != expected_bytes:
        raise ValueError(f"Expected {expected_bytes} RGB565 bytes for {size}x{size}, got {len(pixels)}")

    if circular:
        mask = circular_alpha_mask(size)
        rgba = bytearray(size * size * 4)
        for index, (pixel,) in enumerate(struct.iter_unpack("<H", pixels)):
            alpha = mask[index]
            if alpha == 0:
                continue
            red = (pixel >> 11) & 31
            green = (pixel >> 5) & 63
            blue = pixel & 31
            out = index * 4
            rgba[out] = (red << 3) | (red >> 2)
            rgba[out + 1] = (green << 2) | (green >> 4)
            rgba[out + 2] = (blue << 3) | (blue >> 2)
            rgba[out + 3] = alpha
        stride = size * 4
        scanlines = b"".join(b"\x00" + rgba[start:start + stride] for start in range(0, len(rgba), stride))
        color_type = 6
    else:
        rgb = bytearray()
        for (pixel,) in struct.iter_unpack("<H", pixels):
            red = (pixel >> 11) & 31
            green = (pixel >> 5) & 63
            blue = pixel & 31
            rgb.extend(((red << 3) | (red >> 2), (green << 2) | (green >> 4), (blue << 3) | (blue >> 2)))
        stride = size * 3
        scanlines = b"".join(b"\x00" + rgb[start:start + stride] for start in range(0, len(rgb), stride))
        color_type = 2

    header = struct.pack(">IIBBBBB", size, size, 8, color_type, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", zlib.compress(scanlines))
        + png_chunk(b"IEND", b"")
    )


def run_replay(executable: Path, output: Path, *, circular: bool = True) -> None:
    output.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "SDL_VIDEODRIVER": "dummy"}
    failures = []
    with tempfile.TemporaryDirectory() as temp:
        first = Path(temp) / "first"
        second = Path(temp) / "second"
        first.mkdir()
        second.mkdir()
        for scenario, captures in SCENARIOS.items():
            for folder in (first, second):
                subprocess.run(
                    [str(executable), "--scenario", scenario, str(folder)],
                    env=env,
                    check=True,
                    timeout=30,
                )
            for name in captures:
                pixels = (first / f"{name}.rgb565").read_bytes()
                if len(pixels) != SIZE * SIZE * 2:
                    failures.append(f"{name} has {len(pixels)} bytes, expected {SIZE * SIZE * 2}")
                    continue
                write_png(output / f"{name}.png", pixels, circular=circular)
                if pixels != (second / f"{name}.rgb565").read_bytes():
                    failures.append(f"{name} produced different pixels on identical runs")
                digest = hashlib.sha256(pixels).hexdigest()
                if digest != REFERENCE[name]:
                    failures.append(f"{name} pixel hash {digest} differs from {REFERENCE[name]}")
                else:
                    print(f"{name}: {digest}", flush=True)
    if failures:
        raise ValueError("\n".join(failures))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--shape",
        choices=("round", "square"),
        default="round",
        help="Output round circular RGBA PNGs (default) or raw square RGB PNGs.",
    )
    args = parser.parse_args()
    try:
        run_replay(args.executable.resolve(), args.output.resolve(), circular=(args.shape == "round"))
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        parser.exit(1, f"LVGL replay failed: {error}\n")
    print(f"LVGL replay passed. Captures saved to {args.output.resolve()}")


if __name__ == "__main__":
    main()

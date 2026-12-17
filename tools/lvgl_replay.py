"""Exercise SDL/LVGL pointer input and compare captures with the reference pixels."""

import argparse
import functools
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from typing import Any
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


def compile_json_trace(trace_data: dict[str, Any]) -> str:
    """Compile a versioned JSON input trace (version == 1) into ``SWTRACE 1`` lines."""
    if int(trace_data.get("version") or 0) != 1:
        raise ValueError(f"Unsupported trace version: {trace_data.get('version')!r}")
    events = trace_data.get("events")
    if not isinstance(events, list) or not events:
        raise ValueError("Trace must contain a non-empty 'events' list.")

    lines = ["SWTRACE 1"]
    for ev in events:
        op = str(ev.get("op") or "").upper()
        t = int(ev["t"])
        if op in {"DOWN", "UP", "MOVE"}:
            lines.append(f"{op} {t} {int(ev['x'])} {int(ev['y'])}")
        elif op in {"KEY_A", "KEY_B", "STEP"}:
            lines.append(f"{op} {t}")
        elif op == "CAPTURE":
            lines.append(f"CAPTURE {t} {ev['name']}")
        else:
            raise ValueError(f"Unsupported trace op: {op!r}")
    return "\n".join(lines) + "\n"


def _parse_trace_summary(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for line in text.splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            out[k.strip()] = int(v.strip())
    return out


def run_trace_file(executable: Path, trace_json: Path, output: Path, *, circular: bool = True) -> dict[str, Any]:
    """Replay a versioned JSON trace twice and verify deterministic outputs."""
    data = json.loads(trace_json.read_text(encoding="utf-8"))
    compiled = compile_json_trace(data)
    output.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "SDL_VIDEODRIVER": "dummy"}

    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        trace_file = tmp / "compiled.trace"
        trace_file.write_text(compiled, encoding="utf-8", newline="\n")
        first, second = tmp / "first", tmp / "second"
        first.mkdir()
        second.mkdir()
        for folder in (first, second):
            subprocess.run([str(executable), "--trace", str(trace_file), str(folder)], env=env, check=True, timeout=30)

        sum1 = _parse_trace_summary((first / "trace_result.txt").read_text(encoding="utf-8"))
        sum2 = _parse_trace_summary((second / "trace_result.txt").read_text(encoding="utf-8"))
        if sum1 != sum2:
            raise ValueError(f"Non-deterministic trace summary: {sum1} != {sum2}")

        frames: list[str] = []
        for frame in sorted(first.glob("*.rgb565")):
            p1 = frame.read_bytes()
            p2 = (second / frame.name).read_bytes()
            if len(p1) != SIZE * SIZE * 2:
                raise ValueError(f"{frame.name} has {len(p1)} bytes, expected {SIZE * SIZE * 2}")
            if p1 != p2:
                raise ValueError(f"{frame.name} produced different pixels on identical runs")
            write_png(output / f"{frame.stem}.png", p1, circular=circular)
            frames.append(frame.stem)
    return {"summary": sum1, "frames": frames}


def run_replay(executable: Path, output: Path, *, circular: bool = True, include_extended: bool = True) -> None:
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

        if include_extended:
            for folder in (first, second):
                subprocess.run(
                    [str(executable), "--scenario", "extended", str(folder)],
                    env=env,
                    check=True,
                    timeout=30,
                )
            sum1 = _parse_trace_summary((first / "trace_result.txt").read_text(encoding="utf-8"))
            sum2 = _parse_trace_summary((second / "trace_result.txt").read_text(encoding="utf-8"))
            if sum1 != sum2:
                failures.append(f"extended summary differs across identical runs: {sum1} != {sum2}")
            ext1 = (first / "extended.rgb565").read_bytes()
            ext2 = (second / "extended.rgb565").read_bytes()
            if len(ext1) != SIZE * SIZE * 2 or ext1 != ext2:
                failures.append("extended replay frame mismatch across identical runs")
            else:
                write_png(output / "extended.png", ext1, circular=circular)
                print(f"extended: toggles={sum1.get('toggles')} resets={sum1.get('resets')} elapsed_ms={sum1.get('elapsed_ms')}", flush=True)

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
    parser.add_argument(
        "--trace",
        type=Path,
        default=None,
        help="Optional versioned JSON input trace to replay twice deterministically.",
    )
    args = parser.parse_args()
    try:
        if args.trace is not None:
            res = run_trace_file(args.executable.resolve(), args.trace.resolve(), args.output.resolve(), circular=(args.shape == "round"))
            print(json.dumps(res, indent=2), flush=True)
        else:
            run_replay(args.executable.resolve(), args.output.resolve(), circular=(args.shape == "round"))
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        parser.exit(1, f"LVGL replay failed: {error}\n")
    print(f"LVGL replay passed. Captures saved to {args.output.resolve()}")


if __name__ == "__main__":
    main()

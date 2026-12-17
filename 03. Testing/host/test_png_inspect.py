from __future__ import annotations

from pathlib import Path
import json
import struct
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import lvgl_replay  # noqa: E402
import png_inspect  # noqa: E402


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else (b if pb <= pc else c)


def _encode_filtered_rgba_png(width: int, height: int, pixels: bytes, filters: list[int], *, split_idat: bool = False, interlace: int = 0) -> bytes:
    stride = width * 4
    encoded = bytearray()
    prev = bytes(stride)
    for y in range(height):
        filt = filters[y % len(filters)]
        row = pixels[y * stride:(y + 1) * stride]
        encoded.append(filt)
        if filt == 0:
            encoded.extend(row)
        elif filt == 1:
            for i, val in enumerate(row):
                left = row[i - 4] if i >= 4 else 0
                encoded.append((val - left) & 0xFF)
        elif filt == 2:
            for i, val in enumerate(row):
                encoded.append((val - prev[i]) & 0xFF)
        elif filt == 3:
            for i, val in enumerate(row):
                left = row[i - 4] if i >= 4 else 0
                encoded.append((val - ((left + prev[i]) >> 1)) & 0xFF)
        elif filt == 4:
            for i, val in enumerate(row):
                left = row[i - 4] if i >= 4 else 0
                up = prev[i]
                up_left = prev[i - 4] if i >= 4 else 0
                encoded.append((val - _paeth(left, up, up_left)) & 0xFF)
        prev = row

    comp = zlib.compress(bytes(encoded))
    idat_chunks = (
        lvgl_replay.png_chunk(b"IDAT", comp[: len(comp) // 2]) + lvgl_replay.png_chunk(b"IDAT", comp[len(comp) // 2 :])
        if split_idat and len(comp) > 4
        else lvgl_replay.png_chunk(b"IDAT", comp)
    )
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, interlace)
    return png_inspect.PNG_SIGNATURE + lvgl_replay.png_chunk(b"IHDR", ihdr) + idat_chunks + lvgl_replay.png_chunk(b"IEND", b"")


class PngInspectTests(unittest.TestCase):
    def test_decodes_filters_0_through_4_and_split_idat(self):
        w, h = 6, 5
        raw_pixels = bytearray()
        for y in range(h):
            for x in range(w):
                is_corner = (x in (0, w - 1) and y in (0, h - 1))
                raw_pixels.extend((10 + x * 20, 40 + y * 30, 180, 0 if is_corner else 255))
        data = _encode_filtered_rgba_png(w, h, bytes(raw_pixels), [0, 1, 2, 3, 4], split_idat=True)
        decoded = png_inspect.parse_png_bytes(data, decode_pixels=True)
        self.assertEqual((decoded.width, decoded.height, decoded.color_type), (w, h, 6))
        self.assertEqual(decoded.pixels, bytes(raw_pixels))
        self.assertEqual(decoded.pixel(0, 0)[3], 0)
        self.assertEqual(decoded.pixel(w - 1, h - 1)[3], 0)
        self.assertEqual(decoded.pixel(2, 2)[3], 255)

    def test_rejects_opaque_corner_interlaced_and_invalid_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "opaque.png"
            opaque_pixels = b"\xff\x00\x00\xff" * (4 * 4)
            p.write_bytes(_encode_filtered_rgba_png(4, 4, opaque_pixels, [1, 4]))
            with self.assertRaisesRegex(ValueError, "corner"):
                png_inspect.verify_round_rgba_png(p, size=4)

        interlaced = _encode_filtered_rgba_png(4, 4, b"\x00" * 64, [0], interlace=1)
        with self.assertRaisesRegex(ValueError, "Interlaced"):
            png_inspect.parse_png_bytes(interlaced)

        with self.assertRaisesRegex(ValueError, "not a PNG"):
            png_inspect.parse_png_bytes(b"not-a-png")

        # Verify a valid round 4x4 RGBA image plus any starter dial captures present in the checkout
        with tempfile.TemporaryDirectory() as tmp:
            round_p = Path(tmp) / "valid_round.png"
            round_pixels = bytearray([0, 0, 0, 255] * 16)
            for idx in (0, 3, 12, 15):
                round_pixels[idx * 4:idx * 4 + 4] = b"\x00\x00\x00\x00"
            round_p.write_bytes(_encode_filtered_rgba_png(4, 4, bytes(round_pixels), [0, 1]))
            png_inspect.verify_round_rgba_png(round_p, size=4)

        status = json.loads((ROOT / "project-status.json").read_text(encoding="utf-8"))
        for name in ("01_watch_idle.png", "02_watch_running.png", "03_watch_paused.png"):
            shot = ROOT / "qa_screenshots" / name
            if status.get("kind") == "template" or shot.is_file():
                png_inspect.verify_round_rgba_png(shot, size=468)

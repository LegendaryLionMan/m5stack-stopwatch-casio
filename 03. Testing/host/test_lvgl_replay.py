import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import lvgl_replay


def parse_png(data: bytes):
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    ihdr = None
    idat = bytearray()
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", payload)
        elif kind == b"IDAT":
            idat.extend(payload)
        elif kind == b"IEND":
            break
        pos += 12 + length
    assert ihdr is not None
    width, height, bit_depth, color_type, *_ = ihdr
    channels = {2: 3, 6: 4}[color_type]
    raw = zlib.decompress(bytes(idat))
    stride = 1 + width * channels
    assert len(raw) == stride * height
    return width, height, bit_depth, color_type, channels, raw, stride


class LvglReplayTests(unittest.TestCase):
    def _build_test_frame(self) -> bytes:
        size = lvgl_replay.SIZE
        red_rgb565 = 0xF800
        green_rgb565 = 0x07E0
        buf = bytearray(size * size * 2)
        for y in range(size):
            for x in range(size):
                dist = math.hypot(x - (size - 1) / 2.0, y - (size - 1) / 2.0)
                pixel = green_rgb565 if dist < size / 2.0 - 4 else red_rgb565
                struct.pack_into("<H", buf, (y * size + x) * 2, pixel)
        return bytes(buf)

    def test_write_png_outputs_round_rgba_with_transparent_corners(self):
        pixels = self._build_test_frame()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "round.png"
            lvgl_replay.write_png(out, pixels)
            width, height, bit_depth, color_type, channels, raw, stride = parse_png(out.read_bytes())

        self.assertEqual((width, height, bit_depth, color_type), (468, 468, 8, 6))

        def pixel_at(x: int, y: int) -> tuple[int, ...]:
            offset = y * stride + 1 + x * channels
            return tuple(raw[offset:offset + channels])

        for corner in ((0, 0), (467, 0), (0, 467), (467, 467)):
            self.assertEqual(pixel_at(*corner), (0, 0, 0, 0), f"Corner {corner} must be transparent")

        self.assertEqual(pixel_at(234, 234), (0, 255, 0, 255))

        center = (lvgl_replay.SIZE - 1) / 2.0
        radius = lvgl_replay.SIZE / 2.0
        for y in range(0, lvgl_replay.SIZE, 3):
            for x in range(0, lvgl_replay.SIZE, 3):
                dist = math.hypot(x - center, y - center)
                if dist >= radius + 0.5:
                    self.assertEqual(pixel_at(x, y)[3], 0)
                elif dist <= radius - 0.5:
                    self.assertEqual(pixel_at(x, y)[3], 255)

    def test_write_png_supports_explicit_square_rgb_mode(self):
        pixels = self._build_test_frame()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "square.png"
            lvgl_replay.write_png(out, pixels, circular=False)
            width, height, bit_depth, color_type, channels, raw, stride = parse_png(out.read_bytes())

        self.assertEqual((width, height, bit_depth, color_type), (468, 468, 8, 2))
        self.assertEqual(tuple(raw[1:1 + channels]), (255, 0, 0))
        center_offset = 234 * stride + 1 + 234 * channels
        self.assertEqual(tuple(raw[center_offset:center_offset + channels]), (0, 255, 0))

    def test_write_png_rejects_wrong_buffer_length(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                lvgl_replay.write_png(Path(tmp) / "bad.png", b"\x00\x00")

    def test_compile_json_trace_and_double_replay_determinism(self):
        compiled = lvgl_replay.compile_json_trace({
            "version": 1,
            "events": [
                {"op": "DOWN", "t": 100, "x": 160, "y": 336},
                {"op": "MOVE", "t": 200, "x": 10, "y": 10},
                {"op": "UP", "t": 250, "x": 10, "y": 10},
                {"op": "KEY_A", "t": 300},
                {"op": "CAPTURE", "t": 500, "name": "drag"},
            ],
        })
        self.assertIn("SWTRACE 1", compiled)
        self.assertIn("MOVE 200 10 10", compiled)
        with self.assertRaisesRegex(ValueError, "Unsupported trace version"):
            lvgl_replay.compile_json_trace({"version": 99, "events": []})

        frame = self._build_test_frame()
        mismatch = False
        def fake_subproc(cmd, **_kw):
            out = Path(cmd[3])
            run_id = out.name
            out.mkdir(parents=True, exist_ok=True)
            (out / "extended.rgb565").write_bytes(frame)
            val = "999" if (mismatch and run_id == "second") else "240"
            (out / "trace_result.txt").write_text(f"version=1\nrunning=1\nelapsed_ms={val}\ntoggles=3\nresets=1\n", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0)

        with tempfile.TemporaryDirectory() as tmp:
            trace_json = Path(tmp) / "t.json"
            trace_json.write_text(json.dumps({"version": 1, "events": [{"op": "STEP", "t": 100}, {"op": "CAPTURE", "t": 100, "name": "extended"}]}), encoding="utf-8")
            with mock.patch.object(lvgl_replay.subprocess, "run", side_effect=fake_subproc):
                res = lvgl_replay.run_trace_file(Path("dummy.exe"), trace_json, Path(tmp) / "out")
                self.assertEqual(res["summary"]["toggles"], 3)
                mismatch = True
                with self.assertRaisesRegex(ValueError, "Non-deterministic"):
                    lvgl_replay.run_trace_file(Path("dummy.exe"), trace_json, Path(tmp) / "out2")

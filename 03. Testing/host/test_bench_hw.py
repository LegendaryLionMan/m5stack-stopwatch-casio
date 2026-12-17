from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import bench_hw  # noqa: E402


class _FakeSerialObj:
    def __init__(self, script: list[bytes]):
        self._script = list(script)
        self.written: list[bytes] = []
        self.closed = False
        self.port = ""
        self.dtr = False
        self.rts = False

    def open(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    def write(self, data: bytes) -> int:
        self.written.append(data)
        return len(data)

    def readline(self) -> bytes:
        if self._script:
            return self._script.pop(0)
        return b""


class _FakeSerialMod:
    def __init__(self, script: list[bytes]):
        self._obj = _FakeSerialObj(script)

    def Serial(self, *_args, **_kwargs):
        return self._obj


class BenchHwTests(unittest.TestCase):
    def test_redacts_secrets_immediately_across_outputs_and_failures(self):
        sample_wpa = "demo-wpa2-fixture-value"
        sample_tok = "0123456789abcdef0123456789abcdef"
        script = [
            b"StopWatch ready: 468 x 468\n",
            f"WPA2: {sample_wpa}\n".encode(),
            f"Setup key: {sample_tok}\n".encode(),
            f'SW1 {{"id":7,"ok":true,"setup_key":"{sample_tok}"}}\n'.encode(),
        ]
        fake_mod = _FakeSerialMod(script)
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "bench.json"
            res = bench_hw.collect_serial(
                "COM99",
                duration_s=0.2,
                do_reset=True,
                command='{"id":7,"cmd":"hello"}',
                serial_mod=fake_mod,
            )
            serialized = json.dumps(res, indent=2)
            self.assertNotIn(sample_wpa, serialized)
            self.assertNotIn(sample_tok, serialized)
            out_json.write_text(serialized, encoding="utf-8")
            self.assertIn("StopWatch ready: 468 x 468", res["lines"])

            # Error path with embedded secret is also redacted
            bad_mod = _FakeSerialMod([
                f'SW1 {{"id":8,"ok":false,"error":"WPA2: {sample_wpa}"}}\n'.encode(),
            ])
            with self.assertRaises(RuntimeError) as ctx:
                bench_hw.collect_serial(
                    "COM99", duration_s=0.1, do_reset=False,
                    command='{"id":8,"cmd":"hello"}', serial_mod=bad_mod,
                )
            self.assertNotIn(sample_wpa, str(ctx.exception))

    def test_cmd_requires_correlated_ok_true_reply(self):
        # Unrelated id fails
        unrelated = _FakeSerialMod([b'SW1 {"id":999,"ok":true,"data":{}}\n'])
        with self.assertRaisesRegex(RuntimeError, "timed out without correlated SW1 reply"):
            bench_hw.collect_serial(
                "COM9", duration_s=0.05, do_reset=False,
                command='{"id":5,"cmd":"hello"}', serial_mod=unrelated,
            )

        # Malformed SW1 fails
        malformed = _FakeSerialMod([b"SW1 {not-json\n"])
        with self.assertRaisesRegex(RuntimeError, "malformed SW1 JSON"):
            bench_hw.collect_serial(
                "COM9", duration_s=0.05, do_reset=False,
                command='{"id":5,"cmd":"hello"}', serial_mod=malformed,
            )

        # ok: false fails
        rejected = _FakeSerialMod([b'SW1 {"id":5,"ok":false,"error":"bad"}\n'])
        with self.assertRaisesRegex(RuntimeError, "rejected"):
            bench_hw.collect_serial(
                "COM9", duration_s=0.05, do_reset=False,
                command='{"id":5,"cmd":"hello"}', serial_mod=rejected,
            )

        # Correlated ok: true succeeds
        ok_mod = _FakeSerialMod([
            b'SW1 {"id":99,"ok":true,"data":{}}\n',
            b'SW1 {"id":5,"ok":true,"data":{"protocol":1}}\n',
        ])
        res = bench_hw.collect_serial(
            "COM9", duration_s=0.2, do_reset=False,
            command='{"id":5,"cmd":"hello"}', serial_mod=ok_mod,
        )
        self.assertEqual(len(res["json_replies"]), 2)

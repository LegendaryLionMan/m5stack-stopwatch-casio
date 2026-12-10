"""tools/bench_hw.py — Portable C152 USB serial diagnostics & benchmark runner.

Captures boot/benchmark lines over HWCDC (115200 baud), recovers ESP32-S3 from
accidental download-mode DTR/RTS resets via ``esptool watchdog_reset``, sends
optional ``SW1 {...}`` JSON commands, and compares saved JSON metrics.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any


def resolve_esptool() -> list[str]:
    candidates: list[Path] = []
    env_core = os.environ.get("PLATFORMIO_CORE_DIR", "").strip()
    if env_core:
        candidates.append(Path(env_core) / "packages" / "tool-esptoolpy" / "esptool.py")
    pio_bin = shutil.which("pio") or shutil.which("platformio")
    if pio_bin:
        try:
            proc = subprocess.run(
                [pio_bin, "system", "info", "--json-output"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                info = json.loads(proc.stdout)
                core_dir = info.get("core_dir", {}).get("value", "")
                if core_dir:
                    candidates.append(Path(core_dir) / "packages" / "tool-esptoolpy" / "esptool.py")
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    candidates.append(Path.home() / ".platformio" / "packages" / "tool-esptoolpy" / "esptool.py")
    for path in candidates:
        if path.is_file():
            return [sys.executable, str(path)]
    for name in ("esptool.py", "esptool"):
        found = shutil.which(name)
        if found:
            return [sys.executable, found] if found.endswith(".py") else [found]
    raise FileNotFoundError("Could not locate esptool via PlatformIO (tool-esptoolpy) or PATH.")


def open_port(port: str, baud: int = 115200, *, do_reset: bool = True):
    try:
        import serial  # type: ignore[import-not-found]
    except ImportError as error:
        raise RuntimeError("Install pyserial (`pip install pyserial`) to communicate over USB COM ports.") from error

    ser = serial.Serial(port, baud, timeout=0.25)
    if do_reset:
        ser.dtr = False
        ser.rts = True
        time.sleep(0.12)
        ser.rts = False
        ser.dtr = True
        deadline = time.monotonic() + 2.0
        saw_download = False
        while time.monotonic() < deadline:
            raw = ser.readline()
            if not raw:
                continue
            txt = raw.decode("utf-8", "replace").rstrip()
            if "waiting for download" in txt:
                saw_download = True
                break
            if "StopWatch ready" in txt:
                break
        if saw_download:
            ser.close()
            esptool_cmd = resolve_esptool()
            proc = subprocess.run(
                [
                    *esptool_cmd,
                    "--port",
                    port,
                    "--before",
                    "no_reset",
                    "--after",
                    "watchdog_reset",
                    "read_mac",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip()
                raise RuntimeError(f"Failed to kick ESP32-S3 out of download mode on {port}: {detail}")
            time.sleep(1.0)
            ser = serial.Serial(port, baud, timeout=0.25)
    return ser


def collect_serial(
    port: str,
    *,
    baud: int = 115200,
    duration_s: float = 4.0,
    do_reset: bool = True,
    command: str | None = None,
) -> dict[str, Any]:
    ser = open_port(port, baud, do_reset=do_reset)
    lines: list[str] = []
    bench_metrics: dict[str, Any] = {}
    json_replies: list[Any] = []
    try:
        if command:
            payload = command if command.startswith("SW1 ") else f"SW1 {command}"
            ser.write((payload.rstrip() + "\n").encode("utf-8"))
        deadline = time.monotonic() + duration_s
        while time.monotonic() < deadline:
            raw = ser.readline()
            if not raw:
                continue
            txt = raw.decode("utf-8", "replace").rstrip()
            if not txt:
                continue
            lines.append(txt)
            if txt.startswith("SW1 "):
                try:
                    json_replies.append(json.loads(txt[4:]))
                except json.JSONDecodeError:
                    pass
            if txt.startswith("BENCH "):
                try:
                    bench_metrics.update(json.loads(txt[6:]))
                except json.JSONDecodeError:
                    pass
    finally:
        ser.close()
    return {
        "port": port,
        "baud": baud,
        "lines": lines,
        "json_replies": json_replies,
        "metrics": bench_metrics,
    }


def compare_reports(current: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    cur = current.get("metrics") or {}
    base = baseline.get("metrics") or {}
    diffs: list[str] = []
    for key in sorted(set(cur) & set(base)):
        if isinstance(cur[key], (int, float)) and isinstance(base[key], (int, float)):
            delta = cur[key] - base[key]
            pct = f" ({(delta / base[key]) * 100:+.1f}%)" if base[key] else ""
            diffs.append(f"{key}: {base[key]} -> {cur[key]} ({delta:+g}{pct})")
    return diffs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="Serial port (e.g. COM3 or /dev/ttyACM0).")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--duration", type=float, default=4.0, help="Capture window in seconds.")
    parser.add_argument("--label", default="run", help="Optional run label stored in JSON output.")
    parser.add_argument("--no-reset", action="store_true", help="Do not pulse DTR/RTS on open.")
    parser.add_argument("--cmd", default=None, help="Optional SW1 JSON payload to send after connect.")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path.")
    parser.add_argument("--compare", type=Path, default=None, help="Optional baseline JSON to compare metrics.")
    args = parser.parse_args(argv)

    result = collect_serial(
        args.port,
        baud=args.baud,
        duration_s=args.duration,
        do_reset=not args.no_reset,
        command=args.cmd,
    )
    result["label"] = args.label
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    for line in result["lines"]:
        print(line)
    if args.compare is not None and args.compare.is_file():
        baseline = json.loads(args.compare.read_text(encoding="utf-8"))
        for diff in compare_reports(result, baseline):
            print(f"COMPARE {diff}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

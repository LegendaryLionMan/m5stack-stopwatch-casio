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
import re
import shutil
import subprocess
import sys
import time
from typing import Any


_SECRET_PATTERNS = (
    (re.compile(r"(?im)^(\s*WPA2\s*:\s*)(.+)$"), r"\1[REDACTED]"),
    (re.compile(r"(?im)^(\s*Setup\s*key\s*:\s*)(.+)$"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(X-Setup-Key\s*[:=]\s*)([A-Za-z0-9._-]+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(Authorization\s*:\s*Bearer\s+)([^\s,;]+)"), r"\1[REDACTED]"),
    (re.compile(r'(?i)("(?:setup_?[Kk]ey|wpa2|passphrase|password)"\s*:\s*")([^"]*)(")'), r"\1[REDACTED]\3"),
)


def redact_serial_line(line: str) -> str:
    """Scrub hotspot WPA2/setup credentials immediately on read before buffering or output."""
    redacted = line
    for pattern, repl in _SECRET_PATTERNS:
        redacted = pattern.sub(repl, redacted)
    return redacted


def _decode_serial_line(raw: bytes) -> str:
    return redact_serial_line(raw.decode("utf-8", "replace").rstrip())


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


def esptool_version(esptool_cmd: list[str]) -> tuple[int, ...]:
    """Return the parsed (major, minor) tuple for the resolved esptool binary."""
    try:
        proc = subprocess.run(
            [*esptool_cmd, "version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
        match = re.search(r"\bv?(\d+)\.(\d+)", output)
        if match:
            return (int(match.group(1)), int(match.group(2)))
    except (OSError, subprocess.SubprocessError):
        pass
    return (5, 0)


def esptool_reset_args(
    major_version: int,
    *,
    before: str = "no_reset",
    after: str = "watchdog_reset",
    command: str = "read_mac",
) -> list[str]:
    """Format esptool CLI reset arguments for v5+ (kebab-case) vs v4 (underscore)."""
    norm = (lambda s: s.replace("_", "-")) if major_version >= 5 else (lambda s: s)
    return ["--before", norm(before), "--after", norm(after), norm(command)]


def open_reopened_port(serial_mod: Any, port: str, baud: int, *, timeout_s: float = 5.0) -> Any:
    """Poll briefly until the ESP32-S3 USB-Serial/JTAG port re-enumerates after reset."""
    time.sleep(0.3)
    deadline = time.monotonic() + timeout_s
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            ser = serial_mod.Serial(None, baud, timeout=0.25, dsrdtr=False, rtscts=False)
            ser.port = port
            ser.dtr = False
            ser.rts = False
            ser.open()
            return ser
        except (OSError, Exception) as error:
            last_error = error
            time.sleep(0.05)
    raise RuntimeError(f"Timed out waiting for {port} to re-enumerate: {last_error}")


def open_port(
    port: str,
    baud: int = 115200,
    *,
    do_reset: bool = True,
    startup_lines: list[str] | None = None,
    serial_mod: Any = None,
):
    if serial_mod is None:
        try:
            import serial  # type: ignore[import-not-found]
            serial_mod = serial
        except ImportError as error:
            raise RuntimeError("Install pyserial (`pip install pyserial`) to communicate over USB COM ports.") from error

    ser = serial_mod.Serial(None, baud, timeout=0.25, dsrdtr=False, rtscts=False)
    ser.port = port
    ser.dtr = False
    ser.rts = False
    ser.open()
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
            txt = _decode_serial_line(raw)
            if txt and startup_lines is not None:
                startup_lines.append(txt)
            if "waiting for download" in txt:
                saw_download = True
                break
            if "StopWatch ready" in txt:
                break
        if saw_download:
            ser.close()
            esptool_cmd = resolve_esptool()
            major = esptool_version(esptool_cmd)[0]
            proc = subprocess.run(
                [
                    *esptool_cmd,
                    "--port",
                    port,
                    *esptool_reset_args(major),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            detail = redact_serial_line(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip())
            # Windows USB-Serial/JTAG disconnects mid-close right after watchdog reset fires.
            if proc.returncode != 0 and "Hard resetting with a watchdog" not in detail:
                raise RuntimeError(f"Failed to kick ESP32-S3 out of download mode on {port}: {detail}")
            ser = open_reopened_port(serial_mod, port, baud)
    return ser


def collect_serial(
    port: str,
    *,
    baud: int = 115200,
    duration_s: float = 4.0,
    do_reset: bool = True,
    command: str | None = None,
    serial_mod: Any = None,
) -> dict[str, Any]:
    lines: list[str] = []
    ser = open_port(port, baud, do_reset=do_reset, startup_lines=lines, serial_mod=serial_mod)
    bench_metrics: dict[str, Any] = {}
    json_replies: list[Any] = []
    expected_id: Any = None
    if command:
        payload = command if command.startswith("SW1 ") else f"SW1 {command}"
        try:
            cmd_obj = json.loads(payload[4:])
            if isinstance(cmd_obj, dict) and "id" in cmd_obj:
                expected_id = cmd_obj["id"]
        except json.JSONDecodeError as error:
            ser.close()
            raise RuntimeError(f"Invalid --cmd JSON payload: {error}") from error

    correlated_reply: dict[str, Any] | None = None
    malformed_sw1 = False
    try:
        if command:
            payload = command if command.startswith("SW1 ") else f"SW1 {command}"
            ser.write((payload.rstrip() + "\n").encode("utf-8"))
        deadline = time.monotonic() + duration_s
        while time.monotonic() < deadline:
            raw = ser.readline()
            if not raw:
                continue
            txt = _decode_serial_line(raw)
            if not txt:
                continue
            lines.append(txt)
            if txt.startswith("SW1 "):
                try:
                    parsed = json.loads(txt[4:])
                    if isinstance(parsed, dict):
                        json_replies.append(parsed)
                        if command and (expected_id is None or parsed.get("id") == expected_id):
                            correlated_reply = parsed
                            if parsed.get("ok") is True:
                                break
                    else:
                        malformed_sw1 = True
                except json.JSONDecodeError:
                    malformed_sw1 = True
            if txt.startswith("BENCH "):
                try:
                    bench_metrics.update(json.loads(txt[6:]))
                except json.JSONDecodeError:
                    pass
    finally:
        ser.close()

    if command:
        if correlated_reply is None:
            reason = "malformed SW1 JSON" if malformed_sw1 else "timed out without correlated SW1 reply"
            raise RuntimeError(f"SW1 command check failed ({reason}) for id={expected_id!r}.")
        if correlated_reply.get("ok") is not True:
            err_msg = correlated_reply.get("error") or "command returned ok=false"
            raise RuntimeError(f"SW1 command rejected (id={expected_id!r}): {redact_serial_line(str(err_msg))}")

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

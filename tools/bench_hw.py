import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import serial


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
                    candidates.append(
                        Path(core_dir) / "packages" / "tool-esptoolpy" / "esptool.py"
                    )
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
    raise FileNotFoundError(
        "Could not locate esptool via PlatformIO toolchain (tool-esptoolpy) or PATH."
    )


def open_port(port: str, do_reset: bool) -> serial.Serial:
    ser = serial.Serial(port, 115200, timeout=0.25)
    if do_reset:
        ser.dtr = False
        ser.rts = True
        time.sleep(0.12)
        ser.rts = False
        ser.dtr = True
        t0 = time.monotonic()
        saw_download = False
        while time.monotonic() - t0 < 2.0:
            raw = ser.readline()
            if not raw:
                continue
            txt = raw.decode("utf-8", "replace").rstrip()
            if "waiting for download" in txt:
                saw_download = True
                break
            if "CASIO-style watch face ready" in txt:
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
                raise RuntimeError(
                    f"esptool watchdog_reset failed (exit {proc.returncode}): {detail}"
                )
            time.sleep(0.6)
            ser = serial.Serial(port, 115200, timeout=0.25)
            ser.dtr = True
            ser.rts = False
    else:
        ser.dtr = True
        ser.rts = False
    return ser


def drain(ser: serial.Serial, seconds: float = 0.15) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        ser.readline()


def send_cmd(ser: serial.Serial, payload: dict, timeout: float = 2.0, retries: int = 2) -> dict:
    line = json.dumps(payload, separators=(",", ":")) + "\n"
    seen = []
    for attempt in range(retries):
        ser.write(line.encode("utf-8"))
        ser.flush()
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            raw = ser.readline()
            if not raw:
                continue
            txt = raw.decode("utf-8", "replace").strip()
            if txt.startswith("@JSON:"):
                try:
                    obj = json.loads(txt[6:])
                    if obj.get("cmd") == payload.get("cmd"):
                        if "name" in payload and "name" in obj:
                            if obj.get("name") == payload.get("name"):
                                return obj
                        else:
                            return obj
                except json.JSONDecodeError:
                    pass
            if txt:
                seen.append(txt)
        # Nudge USB-Serial/JTAG FIFO cleanly before retry.
        ser.write(b"\n")
        ser.flush()
        time.sleep(0.1)
    raise TimeoutError(f"Timed out waiting for @JSON reply to {payload}; serial={seen}")


def wait_until_ready_and_wifi_idle(
    ser: serial.Serial,
    ping_timeout_s: float = 18.0,
    wifi_idle_timeout_s: float = 22.0,
) -> None:
    ping_deadline = time.monotonic() + ping_timeout_s
    while time.monotonic() < ping_deadline:
        try:
            res = send_cmd(ser, {"cmd": "ping"}, timeout=1.0)
            if res.get("ok"):
                break
        except TimeoutError:
            time.sleep(0.2)
    else:
        raise TimeoutError(
            f"Watch did not answer @JSON ping within {ping_timeout_s:.1f}s"
        )

    # Wait for initial boot Wi-Fi/NTP/weather burst to finish sleeping (~5-14 s)
    # so steady-state benchmarks aren't overlapped by Wi-Fi association.
    cfg = send_cmd(ser, {"cmd": "get_config"}, timeout=1.5).get("config", {})
    if not cfg.get("ssid", ""):
        time.sleep(0.2)
        return
    wifi_deadline = time.monotonic() + wifi_idle_timeout_s
    last_st = {}
    last_logs = []
    while time.monotonic() < wifi_deadline:
        last_logs = send_cmd(ser, {"cmd": "get_logs"}, timeout=1.5).get("logs", [])
        joined = " | ".join(last_logs)
        if any(tag in joined for tag in ("WiFi sleep", "WiFi timeout", "SAFE MODE")):
            last_st = send_cmd(ser, {"cmd": "get_status"}, timeout=1.5)
            if not last_st.get("wifi", False):
                time.sleep(0.2)
                return
        time.sleep(0.4)
    raise TimeoutError(
        f"Timed out waiting for Wi-Fi radio idle within {wifi_idle_timeout_s:.1f}s "
        f"(status={last_st}, logs={last_logs})"
    )


def run_workload_idle_clock(ser: serial.Serial) -> dict:
    send_cmd(ser, {"cmd": "action", "name": "bench_clock"})
    time.sleep(0.25)
    drain(ser, 0.05)
    send_cmd(ser, {"cmd": "action", "name": "reset_perf"})
    time.sleep(3.0)
    return send_cmd(ser, {"cmd": "get_perf"})


def run_workload_chrono(ser: serial.Serial) -> dict:
    send_cmd(ser, {"cmd": "action", "name": "chrono_start"})
    time.sleep(0.25)
    drain(ser, 0.05)
    send_cmd(ser, {"cmd": "action", "name": "reset_perf"})
    time.sleep(3.0)
    perf = send_cmd(ser, {"cmd": "get_perf"})
    send_cmd(ser, {"cmd": "action", "name": "chrono_stop"})
    send_cmd(ser, {"cmd": "action", "name": "bench_clock"})
    return perf


def run_workload_mode_burst(ser: serial.Serial) -> dict:
    send_cmd(ser, {"cmd": "action", "name": "bench_clock"})
    time.sleep(0.25)
    drain(ser, 0.05)
    send_cmd(ser, {"cmd": "action", "name": "reset_perf"})
    for _ in range(5):
        send_cmd(ser, {"cmd": "action", "name": "mode"})
        time.sleep(0.45)
        send_cmd(ser, {"cmd": "action", "name": "el"})
        time.sleep(0.45)
    perf = send_cmd(ser, {"cmd": "get_perf"})
    send_cmd(ser, {"cmd": "action", "name": "bench_clock"})
    return perf


def print_summary(results: dict, baseline: dict | None = None) -> None:
    print(f"\n=== Hardware Benchmark: {results['label']} ({results['port']}) ===")
    hdr = f"{'Workload':<15} {'FPS':>6} {'Fast/Full':>9} {'Draw avg/max':>13} {'LVGL avg/max':>13} {'Flush avg/max':>14} {'KB/f':>6} {'LoopMax':>8} {'DRAM':>6}"
    print(hdr)
    print("-" * len(hdr))
    for name in ("idle_clock", "chrono_running", "mode_el_burst"):
        w = results["workloads"][name]
        kb = (w["flush_avg_px"] * 2.0) / 1024.0
        fast_full = f"{w['draw_fast']}/{w['draw_full']}"
        d_us = f"{w['draw_avg_us']}/{w['draw_max_us']}"
        l_us = f"{w['lvgl_avg_us']}/{w['lvgl_max_us']}"
        f_us = f"{w['flush_avg_us']}/{w['flush_max_us']}"
        print(
            f"{name:<15} {w['flush_fps']:6.1f} {fast_full:>9} {d_us:>13} {l_us:>13} {f_us:>14} {kb:6.1f} {w['loop_max_us']:7d}u {w['dram_kb']:4d}K"
        )
        if baseline and name in baseline.get("workloads", {}):
            b = baseline["workloads"][name]
            def pct(new_v: float, old_v: float) -> str:
                if old_v <= 0:
                    return "n/a"
                return f"{((new_v - old_v) / old_v) * 100.0:+.1f}%"

            print(
                f"  vs {baseline['label']:<10} "
                f"FPS:{pct(w['flush_fps'], b['flush_fps'])}  "
                f"DrawAvg:{pct(w['draw_avg_us'], b['draw_avg_us'])}  "
                f"LvglAvg:{pct(w['lvgl_avg_us'], b['lvgl_avg_us'])}  "
                f"FlushAvg:{pct(w['flush_avg_us'], b['flush_avg_us'])}  "
                f"LoopMax:{pct(w['loop_max_us'], b['loop_max_us'])}  "
                f"DRAM:{w['dram_kb'] - b['dram_kb']:+d}K"
            )


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark M5Stack StopWatch ESP32-S3 hardware over COM serial")
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--label", default="run")
    ap.add_argument("--out", default="")
    ap.add_argument("--compare", default="")
    ap.add_argument("--no-reset", action="store_true")
    args = ap.parse_args()

    ser = open_port(args.port, do_reset=not args.no_reset)
    try:
        wait_until_ready_and_wifi_idle(ser)
        probe = send_cmd(ser, {"cmd": "get_perf"})
        if not probe.get("ok"):
            print("ERROR: Firmware does not expose get_perf. Flash -e m5stack-stopwatch-bench first.", file=sys.stderr)
            return 2

        workloads = {
            "idle_clock": run_workload_idle_clock(ser),
            "chrono_running": run_workload_chrono(ser),
            "mode_el_burst": run_workload_mode_burst(ser),
        }
    finally:
        ser.close()

    results = {
        "label": args.label,
        "port": args.port,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "workloads": workloads,
    }
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    baseline = None
    if args.compare:
        baseline = json.loads(Path(args.compare).read_text(encoding="utf-8"))

    print_summary(results, baseline)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

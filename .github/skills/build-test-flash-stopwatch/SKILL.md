---
name: build-test-flash-stopwatch
description: Run the repeatable native QA, ESP32-S3 build, COM-port flash, and on-device verification workflow for this StopWatch project.
---

# Build, Test, and Flash the StopWatch

Use this skill to validate and deploy a change or app based on this project.
Run commands from the project root (`m5stack-stopwatch-casio`) and discover your device port with
`pio device list` before flashing or monitoring.

## 1. Run native feature and visual QA

Run using Windows PowerShell (`powershell.exe`, which provides `System.Drawing`
for BMP-to-PNG conversion):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1
```

This builds the `native` simulator, runs the `--qa-tests` suite, captures two
independent `--qa-shots` replays, verifies byte-identical PNGs across runs, and
compares them against checked-in files in `qa_screenshots/`.

If you intentionally changed the watch face UI (`src/ui/watch_face.cpp`):

1. Inspect the freshly generated shots at 1:1 scale first (e.g. via
   `.\.pio\build\native\program.exe --qa-shots <temp_dir>` or interactive preview).
2. Update references only after confirming zero collisions/clipping:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1 -UpdateReferences
   ```
3. Re-run `tools\qa_native.ps1` without `-UpdateReferences` to confirm
   deterministic matching passes.

## 2. Build the device firmware

Ensure local config exists before building hardware targets:

```powershell
if (-not (Test-Path include\watch_config.h)) {
    Copy-Item include\watch_config.h.example include\watch_config.h
}
pio run -e m5stack-stopwatch
```

The target is the ESP32-S3 StopWatch (`board = esp32s3box`, `qio_opi` memory
configuration, 16 MB flash partition). Do not assume a `native` build proves
the device target compiles cleanly.

## 3. Flash to the device

```powershell
pio device list
pio run -e m5stack-stopwatch -t upload --upload-port COM3
```

Replace `COM3` with the port shown by `pio device list`. If the StopWatch
requires download mode, hold its power button for ~2 seconds until the green
LED lights, release, and retry upload. Confirm `esptool` completes cleanly and
prints `Hash of data verified`.

## 3.5 Optional Hardware Performance Benchmarking (Only During Tuning)

Production `m5stack-stopwatch` builds compile with `STOPWATCH_BENCH=0` (zero timer/serial profiling overhead). When benchmarking optimizations, flash `-e m5stack-stopwatch-bench` (`-D STOPWATCH_BENCH=1`), run automated A/B workloads via `tools\bench_hw.py` (`get_perf` JSON metrics over `COM3`), keep only measurable wins, and re-flash `m5stack-stopwatch` afterwards:

```powershell
pio run -e m5stack-stopwatch-bench -t upload --upload-port COM3
python tools\bench_hw.py --port COM3 --label baseline --out baseline.json
# apply ONE optimization, re-flash -e m5stack-stopwatch-bench, then compare:
python tools\bench_hw.py --port COM3 --label opt1 --compare baseline.json
# restore zero-overhead production firmware when done:
pio run -e m5stack-stopwatch -t upload --upload-port COM3
```

## 4. Validate the running app

- Read serial immediately at 115200 baud interactively:
  `pio device monitor -p COM3 -b 115200`
- For non-blocking automated capture (8 s boot + first `[casio]` heartbeat)
  with Python's `pyserial` next to `pio.exe`, assert `DTR=True` (`s.dtr=True`,
  `s.rts=False`) because ESP32-S3 USB-Serial/JTAG (`HWCDC`) holds output until
  DTR is asserted. Pulse `dtr=False, rts=True` (100 ms) then `rts=False,
  dtr=True` to trigger a clean `SPI_FAST_FLASH_BOOT` reset without entering
  bootloader download mode:
  ```powershell
  $py = Join-Path (Split-Path (Split-Path (Get-Command pio).Source)) "python.exe"
  & $py -c "import serial, time; s=serial.Serial('COM3',115200,timeout=0.2); s.dtr=False; s.rts=True; time.sleep(0.1); s.rts=False; s.dtr=True; end=time.time()+8;
while time.time()<end:
    d=s.read(512)
    if d: print(d.decode('utf-8','replace'), end='', flush=True)
s.close()"
  ```
- Confirm expected startup logs: `[boot] reset_reason=...`, IO-expander
  detection, `StopWatch display: board=..., panel=468 x 468`,
  `First LVGL flush reached the StopWatch display.`, ready banner
  (`CASIO-style watch face ready (BLE=off, WiFi=5m duty cycle).`), background
  SNTP + weather completion (`[wifi] sync done (ntp=ok); radio sleeping for 5 min.`),
  and recurring `[casio]` heartbeats (`dram=~250K`, `wifi=sleep`, `cpu=80/240`).
- Perform a cold power-off/power-on cycle after flashing.
- Visually verify the physical screen; also confirm button `A` (instant mode
  cycle), button `B` (instant Chrono/Timer start-pause or crisp short-release /
  hold actions), and Chrono centiseconds run smoothly without lag. A successful
  build, upload, detected panel, or LVGL flush does not prove physical pixels
  are visible.
- If the screen stays black or resets, save the full serial log from power-on
  and follow
  [diagnose-stopwatch-black-screen](../diagnose-stopwatch-black-screen/SKILL.md).

## Completion criteria

- Confirm documentation is synchronized in the same change cycle using
  [maintain-stopwatch-docs](../maintain-stopwatch-docs/SKILL.md) (`README.md`,
  `quick-reference.html` / `stopwatch-user-qrc`, `AGENTS.md`, and matching skills)
  before committing or reporting done.
- Report native QA results, device build status, flash/hash status, serial
  startup/runtime evidence, and whether physical screen visibility was checked.
  Never claim an on-device feature or display fix solely from simulator output
  or a successful upload.

---
name: diagnose-stopwatch-black-screen
description: Collect and interpret M5Stack StopWatch boot, reset, expander, and LVGL display diagnostics when the screen is black.
---

# Diagnose a Black StopWatch Screen

Use this skill when the M5Stack StopWatch screen is black, especially after
power cycling or flashing.

## Capture a useful log

1. Connect the watch with a data-capable USB cable and find the active port:
   ```powershell
   pio device list
   ```
2. Start the serial monitor at 115200 baud before power-cycling the watch:
   ```powershell
   pio device monitor -p COM3 -b 115200
   ```
3. Keep the complete output from the ROM boot banner through startup and
   recurring `[casio]` diagnostics. Note whether the screen stayed physically
   black during that exact boot.
4. Avoid resetting or reflashing before capturing the failing boot; doing so
   can overwrite intermittent cold-start evidence.

## Interpret the log

- `Could not start the StopWatch internal I2C bus`: internal `In_I2C` (`SDA 47`
  / `SCL 48`) failed to start before IO-expander probing.
- `Could not find the StopWatch IO expander after retries` or repeated probe
  failures: `M5IOE1` did not answer at `0x4F` or `0x6F`. Verify the cold-start
  `100 ms` delay and `20 × 50 ms` retry sequence in
  [m5stack-stopwatch-display-bringup](../m5stack-stopwatch-display-bringup/SKILL.md).
- `Could not enable StopWatch display GPIO ...`: `gpio4`, `gpio5`, or `gpio8`
  configuration failed on `M5IOE1`, leaving the AMOLED unpowered or in reset.
- `M5StopWatch: OPI-PSRAM is disabled` or `Could not allocate both LVGL draw buffers`:
  check `board_build.arduino.memory_type = qio_opi` and `-D BOARD_HAS_PSRAM` in
  `platformio.ini`; `CO5300` panel rendering depends on OPI PSRAM.
- `M5Unified did not initialize a display panel` / `Display setup failed; stopping before UI startup`:
  a required setup step failed and firmware halted safely before creating UI.
- Zero panel brightness / stuck AOD: check `M5.Display.getBrightness()` (normal active brightness is `160–255`, AOD is `28`) and verify `[casio] ... aod=off` in serial heartbeats rather than accidentally remaining dimmed.
- `[boot] reset_reason=panic/exception`: the prior boot crashed; capture the
  ESP-IDF panic/backtrace printed before reboot. Watchdog resets (`interrupt-watchdog`,
  `task-watchdog`, `watchdog`) and `brownout` are reported separately.
- `USB_UART_CHIP_RESET` in the ROM banner: indicates a USB/UART reset pulse,
  not automatically a firmware crash; inspect `[boot] reset_reason=...` below it.
- `panel=468 x 468`, `First LVGL flush reached the StopWatch display.`, and
  recurring `[casio]` lines: firmware and LVGL are active and sending frames,
  not proof of visible pixels—inspect the physical panel.

## Fix and verify

1. Compare initialization against `src/hw/device_display.cpp` and
   `m5stack-stopwatch-display-bringup`.
2. Preserve `M5IOE1` setup (`gpio4`, `gpio5`, `gpio8`) before `M5.begin()`,
   `qio_opi`, actual panel dimensions (`468 × 468`), `lv_display_flush_ready()`,
   and single-source LVGL tick progression.
3. Verify native QA and ESP32 build:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1
   pio run -e m5stack-stopwatch
   ```
4. Flash only after the device build succeeds, capture a fresh boot log, and
   visually confirm the physical panel after a cold power cycle.
5. State explicitly which layer is verified: application loop, LVGL flush,
   panel output, or visible physical screen. Do not conflate them.

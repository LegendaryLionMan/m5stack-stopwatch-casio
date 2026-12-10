---
name: create-a-new-app
description: Create a new M5Stack StopWatch app using this repository as the proven M5Unified, LVGL, and hardware-startup template.
---

# Create a New M5Stack StopWatch App

Use this skill when starting a new app for the M5Stack StopWatch from this
project. Preserve the verified board bring-up and display pipeline; replace or
extend the app's model, features, and UI only after the hardware path is kept
intact.

## Choose the focused workflow

- For app structure and feature implementation, follow this skill and [AGENTS.md](../../../AGENTS.md).
- For panel power, I2C, and LVGL initialization, use
  [m5stack-stopwatch-display-bringup](../m5stack-stopwatch-display-bringup/SKILL.md).
- For power telemetry, AMOLED AOD, and battery light sleep, use
  [stopwatch-power-aod](../stopwatch-power-aod/SKILL.md).
- For speaker tunes, vibration motor haptics, and `BMI270` IMU gestures, use
  [stopwatch-sensors-haptics](../stopwatch-sensors-haptics/SKILL.md).
- For NVS config persistence, flash core dumps, Web Serial, and SoftAP portals, use
  [stopwatch-provisioning-nvs](../stopwatch-provisioning-nvs/SKILL.md).
- For circular layout, overlap checks, and visual QA, use
  [design-stopwatch-layout](../design-stopwatch-layout/SKILL.md).
- For wearer Quick Reference Cards and HTML configurators, use
  [stopwatch-user-qrc](../stopwatch-user-qrc/SKILL.md).
- For automatic doc updates across every change, follow
  [maintain-stopwatch-docs](../maintain-stopwatch-docs/SKILL.md).
- For native QA, device build, upload, and final verification, use
  [build-test-flash-stopwatch](../build-test-flash-stopwatch/SKILL.md).
- For boot logs, reset causes, and a black screen, use
  [diagnose-stopwatch-black-screen](../diagnose-stopwatch-black-screen/SKILL.md).

## Proven hardware requirements

The StopWatch can boot and reach LVGL's flush callback while its screen remains
black if the display-related IO expander pins are not enabled. Preserve these
invariants when building the app:

- Initialize the internal I2C bus on SDA 47 / SCL 48 and retry the IO expander
  at its default address (`0x4F`) and `0x6F` before `M5Unified` starts.
- Configure expander pins `gpio4`, `gpio5`, and `gpio8` as outputs and drive
  them high before `M5.begin()`.
- Preserve `board_build.arduino.memory_type = qio_opi`, use the dimensions
  reported by `M5.Display`, and keep LVGL tick advancement consistent with the
  working loop.

Do not move `M5.begin()` ahead of this expander sequence or omit any of the
three pins when reusing this board's startup. These are StopWatch-specific
panel power/reset requirements, not generic `M5Unified` boilerplate.

## Display and LVGL integration

- Keep `board_build.arduino.memory_type = qio_opi` in `platformio.ini`; the
  StopWatch target needs OPI PSRAM for its `CO5300` AMOLED framebuffer.
- Query `M5.Display.width()` and `M5.Display.height()` after `M5.begin()` and
  pass those exact values to `lv_display_create()`. Both ESP32 hardware and the
  native SDL simulator run at `468 × 468`; avoid assuming hardcoded offsets
  without verifying on native captures.
- Keep `LV_BUILD_EXAMPLES` and `LV_BUILD_DEMOS` set to `0`, keep
  `#define LV_DEF_REFR_PERIOD 16` (~60 Hz refresh/input responsiveness) in both
  `include/esp32/lv_conf.h` and `include/native/lv_conf.h`, and keep
  `LV_COLOR_FORMAT_RGB565` on the ESP32 target.
- Cache static dial backdrops and ghost layers once in PSRAM buffers, precompute
  polygon edge normals instead of running per-pixel `sqrtf()`, and use even-aligned
  `lv_obj_invalidate_area()` partial redraws (`LcdFastKey`) for fast sub-second counters.
- Allocate two partial render buffers (48 scan lines), preferring PSRAM and
  falling back to internal 8-bit-capable RAM.
- In the flush callback, send the RGB565 area through
  `M5.Display.pushImage(...)`, then always call `lv_display_flush_ready()`.
- Poll hardware with `M5.update()`. Advance LVGL time once per loop using elapsed
  milliseconds (`lv_tick_inc(now - last_tick_ms)`) before `lv_timer_handler()`.
  Do not combine multiple LVGL tick sources.
- Keep any display/touch setup failure explicit in serial diagnostics; do not
  continue into UI startup with invalid dimensions, buffers, or input devices.

## New-app implementation sequence

1. Read `platformio.ini`, `src/hw/device_display.cpp`, `src/main_esp32.cpp`,
   `src/main_native.cpp`, and `tools/qa_native.ps1` before changing architecture.
   Keep both `native` and `m5stack-stopwatch` PlatformIO environments (without
   stale source exclusions for non-existent files).
2. Keep pure state, parsing, and formatting logic in `src/watch/` independent
   of Arduino, `M5Unified`, and LVGL so `--qa-tests` compiles natively.
3. Keep hardware APIs in `src/hw/` and `src/main_esp32.cpp`; boost CPU to `240 MHz`
   before UI updates, use instant `wasPressed()` / short-release input handlers
   (never stalling primary UI on multi-click timers), route TLS/HTTP fetches to a
   Core 0 task (`WiFi.mode(WIFI_OFF)` between 5-minute sync bursts), and keep
   Bluetooth disabled by default unless needed.
4. Test both configured and offline/unconfigured behavior; display explicit
   unavailable markers instead of invented data.
5. Follow `build-test-flash-stopwatch` and verify physical screen visibility on a
   cold power cycle before claiming the screen works.

Keep secrets in gitignored `include/watch_config.h` (copying from
`include/watch_config.h.example`), never commit credentials, and **always apply
[maintain-stopwatch-docs](../maintain-stopwatch-docs/SKILL.md) automatically in
the same change cycle** so these docs stay flawlessly aligned without user prompting:

- `README.md`: developer build, hardware pins, configuration, QA scripts, flashing, and troubleshooting.
- `quick-reference.html`: **wearer-only Watch Quick Reference Card** for every app built from this template—annotated dial layout diagram pointing to real screen elements, physical left/right/power buttons and touch controls, mode overview screenshots, and icon cheat sheet (no developer setup or CLI jargon).
- `AGENTS.md` & `.github/skills/*`: update hardware invariants, rendering guidelines, power/radio patterns, or verification checks whenever they evolve.

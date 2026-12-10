---
name: stopwatch-device-bringup
description: Bring up the M5Stack StopWatch C152 panel or diagnose black-screen, missing display, expander, and PSRAM failures on startup.
---

# StopWatch display bring-up

1. Read the [board notes](../../../04.%20Documentation/DEVELOPMENT.md), the device entry point (`02. Implementation/firmware/src/main_esp32.cpp` in starter projects), and `platformio.ini`. Confirm the target and board revision before using the pinout.
2. Capture serial output from the failing boot when possible and record the physical screen state. Locate the failure at internal I²C, expander detection or writes, M5Unified board detection, panel geometry, or drawing. If logs stop early, identify the last observed stage before changing startup timing.
3. Preserve the C152 power sequence when changing the display path. The starter starts internal I²C, probes M5IOE1, and sets the panel-related expander pins before `M5.begin()`. Keep OPI PSRAM and derive layout from runtime display dimensions. For LVGL ports, check buffer allocation and stride, use one tick source, and close every flush with `lv_display_flush_ready()`.
4. Build with `python tools/project.py verify`. For LVGL visual checks, `tools/lvgl_replay.py` generates round `468×468` circular RGBA PNG captures matching the circular C152 glass (`python tools/project.py verify --native-only --module lvgl --capture-dir <dir>` to save and inspect captures outside tracked folders). If flashing is in scope, record the selected target, startup logs, and visible output from a cold USB boot and a battery boot when available. A flush or ready log establishes a software milestone. Verify visible pixels separately.

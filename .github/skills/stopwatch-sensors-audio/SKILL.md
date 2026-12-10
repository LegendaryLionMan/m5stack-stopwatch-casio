---
name: stopwatch-sensors-audio
description: Add BMI270 IMU gestures/steps, M5IOE1 haptics, ES8311 + AW8737A speaker/microphone audio, or RX8130 UTC RTC + DST alarm handling on M5Stack StopWatch C152.
---

# StopWatch Sensors, Haptics, Audio & RTC

Follow [Playbook Sections 1, 3 & 4](../../../04.%20Documentation/HARDWARE-PLAYBOOK.md) and review [m5stack/M5StopWatch-UserDemo](https://github.com/m5stack/M5StopWatch-UserDemo), [casio](https://github.com/LegendaryLionMan/m5stack-stopwatch-casio), [ampwatch](https://github.com/LegendaryLionMan/m5stack-stopwatch-ampwatch), and [pixelpocketcolor](https://github.com/LegendaryLionMan/m5stack-stopwatch-pixelpocketcolor) for hardware-verified examples.

1. **No Bluetooth Classic / A2DP on `ESP32-S3R8`**:
   - `ESP32-S3R8` supports BLE only (no BR/EDR Classic audio). Keep NimBLE disabled (`~82 KB` DRAM saved) unless BLE HID/GATT is explicitly required, and route audio to the onboard `ES8311` codec + `AW8737A` amp (`M5.Speaker`).
2. **Speaker Virtual-Channel Isolation (`ES8311` + `AW8737A`)**:
   - Register `M5.Speaker.setBufferReleaseCallback(...)` strictly **before** any `M5.Speaker.tone()` or `playRaw()`.
   - Keep streaming PCM on virtual channel `0` and UI tones/chimes/alarms on virtual channel `1`. Never call global `M5.Speaker.stop()` while channel `0` is streaming (`M5.Speaker.stop(1)` only), and run decoding/network audio tasks on Core `0` backed by an OPI PSRAM ring buffer (`256 KiB`).
3. **`BMI270` IMU & `M5IOE1` Haptics**:
   - Leave `BMI270` sampling active during dim `#000000` AOD if supporting raise-to-wake, step-powered care, or shake/wrist-flick shortcuts (as proven in **PIXELPOCKET COLOUR**), while pacing I²C polling so touch stays responsive.
   - Keep haptic pulses non-blocking (state-machine timer, never `delay()` inside the LVGL loop) and verify perceived patterns on a worn watch.
4. **`RX8130` UTC RTC & Timezones**:
   - Store UTC in `M5.Rtc` (`gmtime_r`) paired with POSIX `TZ` (`setenv("TZ", tz, 1); tzset();`) after `M5.begin()`, SNTP sync, and runtime config edits so local alarms survive offline reboots and DST transitions.

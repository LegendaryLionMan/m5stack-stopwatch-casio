# Changelog

All notable changes to **Casio F-91W Smart Watch Face for M5Stack StopWatch (`ESP32-S3`)** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/).

## [v1.0.0] - 2026-11-30

### Added
- **Casio F-91W Hybrid AMOLED UI (`468×468`)**: Cobalt-blue chamfered octagonal canopy, reflective warm LCD palette (`#CDD3CB`) with electroluminescent cyan backlight glow (`#4CE0EC`), 7-segment `HH:MM` + inline `SS`, 14-segment weekday/date, battery cell gauge, chime bell, left/right telemetry wings, lunar phase sphere, fixed `°C` pill, and WMO day/night weather icons.
- **Five Interactive Watch Modes**:
  - **Clock**: 24H time, relative humidity (`%RH`), sunrise/sunset/wind, and cycling `NOW` / `+3H` / `+6H` / `+12H` forecasts (`Open-Meteo` HTTPS).
  - **Alarm**: Daily wake alarm with Night Quiet Hours (`23:00–06:59`) and battery light-sleep RTC alarm wakeup.
  - **Chrono**: Live `MM:SS.cs` stopwatch (~49 FPS) with 5 rolling lap splits, wrist-shake lap capture, and `.00` bullseye celebration tune.
  - **Timer**: Pomodoro countdown presets (`1m`, `3m`, `5m`, `25m`) with live `END` clock and chiptune/piezo completion alert.
  - **System (3 Pages)**: Page 1 Health/Power diagnostics, Page 2 24-entry RAM `LogRing`, Page 3 SoftAP hotspot (`CASIO-SW-XXXX` / `192.168.4.1`) & feedback overview.
- **Sensors, Haptics & Low-Power Radios**:
  - `BMI270` wrist tilt-to-wake, Chrono shake-to-lap, and cadence-filtered step counting; non-blocking `ES8311` speaker melodies and `M5IOE1` vibration feedback.
  - Bluetooth disabled by default (`~250 KB` free internal DRAM); Wi-Fi + SNTP/Open-Meteo runs on Core 0 every 5 minutes before powering the radio off.
  - Burn-in-safe `#000000` Always-On Display (25 s) followed by USB-safe battery light sleep (`GPIO 1`/`2` wakeup).
- **Wearer Hub (`quick-reference.html`) & Persistent Provisioning**: Print-ready Quick Reference Card + Web Serial (`115200 baud` `@JSON`) & SoftAP REST (`/api/*`) configurator backed by NVS `Preferences` and 3-strike crash Safe Mode.
- **Hardware Performance Optimization & Profiling Harness**:
  - Pre-baked PSRAM Normal/EL static backdrops + `0–9`/`-`/` ` digit sprite cache, multi-rect even-aligned `PartialRectList` invalidation, unchanged-label gating, trimmed `RGB565`/`A8` LVGL configuration (`-63 KB` Flash), IRAM LVGL handlers, `0 ms` `wasPressed()` inputs, and adaptive loop delay pacing.
  - Compile-gated micro-benchmark suite (`m5stack-stopwatch-bench` + `tools/bench_hw.py`) and deterministic SDL2 visual QA (`tools/qa_native.ps1`).

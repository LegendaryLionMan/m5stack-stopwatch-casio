---
name: stopwatch-user-qrc
description: Author owner-friendly printable Quick Reference Cards and all-in-one Web Serial/Wi-Fi HTML hubs for M5Stack StopWatch apps without leaking developer jargon.
---

# StopWatch Owner QRC & All-in-One HTML Hub

Use this skill whenever creating or updating user-facing manuals, Quick Reference Cards (`quick-reference.html`), or browser companion hubs for an M5Stack StopWatch project.

## 1. Strict Audience Split (Dev vs Wearer)

- **`README.md` (Developer Guide)**: PlatformIO commands, partition tables, GPIO pin maps, native LVGL/SDL QA scripts, JSON/serial protocol docs, module architecture (`src/hw/`, `src/ui/`, `src/watch/`).
- **`quick-reference.html` (Wearer Hub — Strictly Non-Developer)**:
  - Zero mentions of `PlatformIO`, `COM ports`, `GPIO`, `ESP-IDF`, `lv_canvas`, `NVS`, `JSON schemas`, or file paths on the printable Quick Reference tab.
  - Written in plain, scannable language for someone strapping the watch on their wrist.

## 2. All-in-One 3-Tab Hub Structure

1. **Tab 1 — Quick Reference Card (`QRC`, Print-First Default)**:
   - Interactive / annotated bezel-free `468×468` dial diagram (`<svg viewBox="0 0 840 490">` framing `qa_screenshots/01_connected.png` cleanly between left/right callout columns, with leader lines pointing to Battery + Charging bolt, Chime bell icon, Humidity/Rain/Wall clock, Hero HH:MM:SS, Sunrise/Sunset/Wind/Lap/Preset row, 24-block Progress Bar, Wi-Fi RSSI, Steps/IMU, Moon Phase & Forecast pill).
   - Clear physical button & gesture cards matching the low-latency firmware: Left button (`MODE`), Right button (`Instant Press` / `Tap` / `Hold` per Mode — never slow multi-click descriptions), Touchscreen (`EL Backlight` + `Row-3 Quick Band` for Lap/Reset/Alarm adjust + `Silence`), Wrist Tilt-Wake, Shake-Lap, and battery-saving radio notes in plain language (no CPU/DMA/PSRAM jargon).
   - Clean `@media print` CSS that hides navigation/interactive buttons and lays out the QRC on a crisp single page!

2. **Tab 2 — Live Watch Setup Hub**:
   - Works over **Web Serial** (`navigator.serial` in Chrome/Edge over USB-C cable) **OR** the WPA2-protected **Watch Hotspot (`http://192.168.4.1`)** using the per-session Setup Key shown on System Page 3, **plus** a fallback button to generate a ready-to-paste `watch_config.h` snippet.
   - Lets the wearer pick Public City presets (Zurich, Geneva, London, New York, Tokyo) or custom coordinates + POSIX timezone, Wi-Fi credentials (including UTF-8 SSIDs and open networks), toggle Speaker/Haptics/Hourly Chime/Tilt-Wake, and set AOD/Sleep/EL/Timer defaults.

3. **Tab 3 — Live Diagnostics & Event Log**:
   - Shows live watch telemetry pills (Battery %/mV/charging state, step count, Wi-Fi RSSI/AP SSID, free DRAM, CPU clock, safe mode / core dump alert) and live 64-byte/line `LogRing` stream.
   - Includes one-click hardware test buttons (`Test Beep`, `Test Vibrate`, `Flash EL Light`, `Toggle Portal`, `Record Lap`).

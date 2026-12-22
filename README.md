<p align="center">
  <img src="docs/header-banner.png" alt="CASIO F-91W Classic Watch Face for M5Stack StopWatch (ESP32-S3)" width="100%">
</p>

<h1 align="center">Casio F-91W Smart Watch Face for M5Stack StopWatch</h1>

<p align="center">
  A responsive, retro LCD-inspired digital watch face and everyday utility firmware built for the <strong>M5Stack StopWatch (ESP32-S3R8 · 468×468 AMOLED)</strong> — combining authentic F-91W charm, ~49 FPS stopwatch centiseconds, live local weather &amp; astronomy, wrist motion controls, and a browser-based Setup Hub.
</p>

<p align="center">
  <a href="https://github.com/LegendaryLionMan/m5stack-stopwatch-casio/releases/tag/v1.1.5"><img src="https://img.shields.io/badge/release-v1.1.5-e8b642?style=for-the-badge" alt="Release v1.1.5"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2a78f4?style=for-the-badge" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/hardware-M5Stack%20StopWatch%20(ESP32--S3)-0f1b2e?style=for-the-badge" alt="ESP32-S3">
  <img src="https://img.shields.io/badge/UI-LVGL%209.6%20%2B%20M5GFX-137f8e?style=for-the-badge" alt="LVGL 9">
</p>

<p align="center">
  <a href="#screen-elements-map">Screen Map</a> ·
  <a href="#watch-modes-at-a-glance">Watch Modes</a> ·
  <a href="#everyday-controls">Controls</a> ·
  <a href="#quick-setup-no-coding-required">Web Setup Hub</a> ·
  <a href="#quick-start-for-developers">Quick Start</a> ·
  <a href="#versioning--releases">Releases</a>
</p>

---

<!-- screen-map:start -->
## Screen Elements Map

<p align="center">
  <img src="docs/screen-elements-map.png" width="100%" alt="Casio F-91W · Clock · live view with numbered features listed below">
</p>

<details>
<summary>Read the numbered screen guide</summary>

1. **Mode** — Press Left to cycle through clock, alarm, chrono, timer and system.
2. **Battery and humidity** — The three-cell icon shows charge. %RH shows relative humidity.
3. **Wi-Fi signal** — Check reception beside the Wi-Fi icon during a sync.
4. **Time and chime** — Read hours, minutes and seconds. The bell marks the hourly chime.
5. **Backlight** — Tap the upper or main dial for the blue backlight.
6. **Moon phase** — The small sphere shows the current lunar phase.
7. **City and date** — Find the city above the weekday and day of the month.
8. **Time format** — 24H indicates a 24-hour clock. Other modes use this space for status.
9. **Steps and Bluetooth** — Read the step count below the Bluetooth symbol.
10. **Sun and wind** — Check sunrise, sunset and wind speed above the 24-hour strip.
11. **Forecast** — Press Right to cycle through now, +3 h, +6 h and +12 h.
12. **Temperature** — The lower display pairs degrees Celsius with a weather icon.

Tap the screen or press either button to silence a ringing alarm or timer. In chrono mode, press Right to start or pause.

</details>
<!-- screen-map:end -->

---

## Watch Modes at a Glance

Press the **Left Button (`BtnA`)** at any time to cycle through all five modes, or tap the glass to trigger the cyan Electroluminescent (**EL**) backlight glow:

| Clock (+3H Storm Forecast) | Stopwatch (EL Glow + Laps) | Pomodoro Countdown Timer |
| :---: | :---: | :---: |
| <img src="qa_screenshots/02_forecast_3h.png" width="220" alt="Clock 3H Forecast"> | <img src="qa_screenshots/03_stopwatch_el.png" width="220" alt="Stopwatch EL"> | <img src="qa_screenshots/04_timer.png" width="220" alt="Pomodoro Timer"> |
| **CLOCK**: 24H time, `%RH`, sun times, wind/rain, lunar sphere, and `NOW/+3H/+6H/+12H` weather. | **CHRONO**: ~49 FPS `MM:SS.cs` centiseconds, 5 rolling lap splits, wrist-shake lap, `.00` fanfare. | **TIMER**: Quick `1m`, `3m`, `5m`, `25m` countdowns with finish clock (`END`) & chiptune alert. |

| Daily Wake Alarm | System Status (3 Pages) | Always-On Display (AOD) |
| :---: | :---: | :---: |
| <img src="qa_screenshots/08_alarm.png" width="220" alt="Daily Alarm"> | <img src="qa_screenshots/05_system_diag.png" width="220" alt="System Diagnostics"> | <img src="qa_screenshots/06_aod_dim.png" width="220" alt="AMOLED Dim AOD"> |
| **ALARM**: Daily `HH:MM` DST-aware wake alarm & battery light-sleep timer wake (hourly chime quiet hours `23:00–06:59`). | **SYSTEM**: Page 1 battery/VBUS/RAM/PSRAM/CPU/IMU health, Page 2 5-line (`44 B` LCD slice) view of the 24-entry `64 B` log ring, Page 3 WPA2 Wi-Fi Hotspot & Setup Key. | **AOD**: Ultra-low-power `#000000` burn-in-safe dim screen before battery light sleep. |

---

## Everyday Controls

| Input | Clock Mode | Alarm Mode | Chrono Mode | Timer Mode | System Mode |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Left Button (`BtnA`)** | Next mode (`ALARM`) | Next mode (`CHRONO`) | Next mode (`TIMER`) | Next mode (`SYSTEM`) | Back to `CLOCK` |
| **Right Button Tap (`BtnB`)** | Step weather (`NOW → +3H → +6H → +12H`) | Toggle Alarm `ON / OFF` | **0 ms** instant `Start / Pause` | **0 ms** instant `Start / Pause` | Next page (`1/3 → 2/3 → 3/3`) |
| **Right Button Hold (~0.4s)** | Trigger `"CASIo"` LCD test | `+15m` quick adjust | Reset to `00:00.00` | Cycle preset (`1m/3m/5m/25m`) | Mute audio (Pg1) / Clear logs (Pg2) / Toggle Hotspot (Pg3) |
| **Tap Main Glass** | Toggle cyan EL backlight | Toggle cyan EL backlight | Toggle cyan EL backlight | Toggle cyan EL backlight | Toggle cyan EL backlight |
| **Tap Lower Row-3 Band** | Toggle EL backlight | Left: `+1H` · Right: `+5M` | Record / cycle `LAP 1..5` | Reset countdown timer | Toggle EL backlight |
| **Wrist Motion (`BMI270`)** | Raise wrist to wake AOD & light dial | Raise wrist to wake | Flick wrist to record a Lap Split | Raise wrist to wake | Raise wrist to wake |

> When a **Daily Alarm** or **Timer** is ringing, pressing either button or tapping anywhere on the screen silences it immediately.

---

## Quick Setup (No Coding Required)

Open **[`quick-reference.html`](quick-reference.html)** directly in Chrome or Edge to manage your watch:

1. **Print or keep the Quick Reference Card** (Tab 1) — clean visual map and wearer cheat-sheet with zero developer jargon.
2. **Configure over USB or Wi-Fi** (Tab 2) — set your **City label**, **coordinates** (for Open-Meteo weather &amp; sunrise/sunset), **POSIX timezone** (applied immediately, including offline/RTC), **Wi-Fi credentials** (supports UTF-8 SSIDs and open networks), **Alarm time**, **Hourly chime / Night Quiet Hours**, and **AOD/Sleep/EL (`2–30 s`) timers** (validated and saved persistently in NVS flash).
   - **USB Cable**: click **USB Link (Chrome/Edge)** (`115200 baud`).
   - **Phone Hotspot**: hold `BtnB` on `SYSTEM` page 3 (`PORT 3/3`) to launch the WPA2-protected `CASIO-SW-XXXX` hotspot, join with the on-watch password, browse `http://192.168.4.1`, and unlock with the on-watch **Setup Key** (not exposed on the station interface).
3. **Inspect Live Telemetry &amp; Event Logs** (Tab 3) — monitor battery `%` &amp; `mV` (with USB charging indicator), IMU step count, Wi-Fi IP/RSSI or AP SSID, free DRAM &amp; CPU MHz, crash strikes/safe mode/coredump status, trigger buzzer/LCD tests, and view the full 24-entry (`64`-byte/line) RAM `LogRing` (whereas the watch LCD shows USB VBUS &amp; PSRAM on System Page 1 and the 5 most recent `44`-byte lines on System Page 2).

---

## Quick Start for Developers

### Prerequisites

- [PlatformIO Core](https://platformio.org/) (`pio`)
- Python 3 (and `pyserial` for `tools/bench_hw.py` / COM checks)
- For the desktop preview simulator (`[env:native]`): MSYS2 UCRT64 **SDL2** at `C:/msys64/ucrt64` + Windows PowerShell (`powershell.exe`)

### Build, Test & Flash

```powershell
# 0. Clone and enter the project folder
git clone https://github.com/LegendaryLionMan/m5stack-stopwatch-casio.git
cd m5stack-stopwatch-casio

# 1. Run deterministic unit tests + SDL screenshot regression checks
powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1

# 2. Launch interactive 468x468 desktop simulator
pio run -e native
.\.pio\build\native\program.exe

# 3. Prepare local build defaults (gitignored) and flash ESP32-S3 StopWatch
if (-not (Test-Path include\watch_config.h)) {
    Copy-Item include\watch_config.h.example include\watch_config.h
}
pio run -e m5stack-stopwatch -t upload --upload-port COM3
pio device monitor -p COM3 -b 115200
```

---

## Technical Deep Dive (Expandable)

<details>
<summary><strong>1. Architecture, Reusable Template Structure &amp; AI Agent Skills</strong></summary>

This repository (`m5stack-stopwatch-casio`) also serves as a clean starter template for building new **M5Stack StopWatch (`ESP32-S3R8`)** apps while preserving display bring-up, USB-safe battery sleep, NVS crash protection, and deterministic desktop QA. See [AGENTS.md](AGENTS.md) for non-negotiable hardware invariants.

| Layer | Files | Purpose |
| :--- | :--- | :--- |
| **Agent Guide** | [`AGENTS.md`](AGENTS.md) | Hardware invariants (`M5IOE1`, `qio_opi`, USB sleep guard), perf rules & doc gate |
| **App Interface** | [`src/app/watch_app.h`](src/app/watch_app.h) | Lifecycle hooks (`on_start`, `on_tick`, `on_button`, `on_touch`, `on_shake`, `on_sleep`, `on_wake`, `on_exit`) |
| **Pure Model** | [`src/watch/watch_state.h`](src/watch/watch_state.h), [`watch_state.cpp`](src/watch/watch_state.cpp) | Date/lunar/weather JSON math, `ChronoSession`, `CountdownTimer`, Alarm &amp; `LogRing` |
| **Watch Face UI** | [`src/ui/watch_face.h`](src/ui/watch_face.h), [`watch_face.cpp`](src/ui/watch_face.cpp) | PSRAM-backed `468×468` LVGL 9 dial, pre-baked digit sprites, multi-rect partial redraws |
| **Display & Touch** | [`src/hw/device_display.h`](src/hw/device_display.h), [`device_display.cpp`](src/hw/device_display.cpp) | `M5IOE1` power rails (`gpio4/5/8`), `CO5300` AMOLED QSPI flush, PSRAM LVGL buffers |
| **Audio, Haptics, IMU** | [`src/hw/device_feedback.h`](src/hw/device_feedback.h), [`device_feedback.cpp`](src/hw/device_feedback.cpp) | Non-blocking `M5IOE1` vibe, `ES8311` + `AW8737A` tones/chiptune, `BMI270` tilt/shake/steps |
| **Power & Sleep** | [`src/hw/device_power.h`](src/hw/device_power.h), [`device_power.cpp`](src/hw/device_power.cpp) | `M5PM1` telemetry, adaptive `80/240 MHz` CPU scaling, USB-safe `GPIO 1/2` light sleep |
| **Storage & Guard** | [`src/hw/device_storage.h`](src/hw/device_storage.h), [`device_storage.cpp`](src/hw/device_storage.cpp) | NVS `Preferences` persistence (`casio_cfg`), 3-strike Safe Mode, `esp_core_dump` inspection |
| **Portal & Serial** | [`src/hw/device_portal.h`](src/hw/device_portal.h), [`device_portal.cpp`](src/hw/device_portal.cpp) | `115200 baud` `@JSON` CLI + SoftAP captive portal (`192.168.4.1`) &amp; CORS REST API |
| **Firmwares** | [`src/main_esp32.cpp`](src/main_esp32.cpp), [`src/main_native.cpp`](src/main_native.cpp) | ESP32-S3 runtime orchestrator vs native SDL2 desktop simulator &amp; QA runner |
| **Profiling & QA** | [`tools/bench_hw.py`](tools/bench_hw.py), [`tools/qa_native.ps1`](tools/qa_native.ps1) | Hardware COM benchmark runner (`STOPWATCH_BENCH=1`) + PNG pixel-exact QA suite |

#### Included Agent Skills (`.github/skills/`)

- [StopWatch project workflow](.github/skills/stopwatch-project/SKILL.md) · [Display bring-up](.github/skills/stopwatch-device-bringup/SKILL.md) · [UI layout &amp; circular QA](.github/skills/stopwatch-ui-layout/SKILL.md) · [Build, test, and flash](.github/skills/build-test-flash-stopwatch/SKILL.md)
- [Power &amp; telemetry](.github/skills/stopwatch-power-telemetry/SKILL.md) · [Sensors, audio &amp; RTC](.github/skills/stopwatch-sensors-audio/SKILL.md) · [Storage &amp; Safe Mode](.github/skills/stopwatch-storage-safemode/SKILL.md) · [Quick Reference](.github/skills/stopwatch-quick-reference/SKILL.md)
- [Maintain docs &amp; release](.github/skills/maintain-project-docs/SKILL.md) · [Boilerplate upgrade](.github/skills/boilerplate-upgrade/SKILL.md) · [Boilerplate contribute](.github/skills/boilerplate-contribute/SKILL.md)

</details>

<details>
<summary><strong>2. Hardware Performance Optimizations &amp; Measured ESP32-S3 Benchmarks</strong></summary>

Measured directly on `M5Stack StopWatch (ESP32-S3)` over `COM3` with `tools/bench_hw.py` (`STOPWATCH_BENCH=1` in `m5stack-stopwatch-bench`, compiled out cleanly in `m5stack-stopwatch`):

| Workload | Baseline | Optimized | Improvement |
| :--- | :--- | :--- | :--- |
| **`idle_clock`** | `5.0 FPS` · Draw `432 us` · LVGL `314 us` · LoopMax `44.0 ms` | **`1.0 FPS`** (exact 1 Hz ticks) · Draw **`116 / 203 us`** · LVGL **`16 us`** · LoopMax **`5.3 ms`** | **-73.1% Draw · -94.9% LVGL · -88.0% LoopMax** (`0` spurious label flushes) |
| **`chrono_running`** | `43.3 FPS` (`4` full draws) · Draw `3135 / 35108 us` · LoopMax `99.9 ms` | **`49.3 FPS`** (`0` full draws) · Draw **`239 / 1198 us`** · LoopMax **`10.0 ms`** | **+13.9% FPS · -92.4% DrawAvg · -90.0% LoopMax** |
| **`mode_el_burst`** | Draw `30.1 / 104.2 ms` · LVGL `1.18 ms` · LoopMax `181.0 ms` | Draw **`11.9 / 37.3 ms`** · LVGL **`0.33 ms`** · LoopMax **`117.2 ms`** | **-60.5% DrawAvg · -72.0% LVGLAvg · -63 KB Flash** (`~250 KB` free DRAM) |

Key hardware-verified techniques:
- **Boot-prebaked PSRAM sprite banks &amp; backdrop pool**: Pre-renders Normal and EL static bezels/ghosts (`s_lcd_static_pool`) and `'0'..'9'`/`'-'`/`' '` hero (`52×88`) + `sec/cs` (`30×48`) sprites (`DigitSpriteCache`) once at startup (`create()`), with LVGL partial RGB565 buffers sized via `lv_draw_buf_width_to_stride(panel_width, cf) * kBufferLines` (`44,928 B` at `468 × 48`) in OPI PSRAM.
- **Even-aligned multi-rect partial invalidation (`PartialRectList`)**: Independently patches changed `MM:SS` digits, colon, individual `sec/cs` digits, and Row-4 bar deltas strictly on even `CO5300` display coordinates.
- **Unchanged-widget gating**: `compute_outer_ui_sig()`, `WeatherBayKey` (`compute_weather_bay_key()`), `UiStyleCache`, and `set_label_text_if_changed()` skip redundant LVGL label/style invalidations during idle frames.
- **Trimmed LVGL &amp; IRAM entrypoints**: Disables unused `LV_DRAW_SW_SUPPORT_*` formats in [`include/esp32/lv_conf.h`](include/esp32/lv_conf.h) (keeping `RGB565` and `A8`, saving ~63 KB flash), places `lv_tick_inc` / `lv_timer_handler` / `lv_display_flush_ready` in `IRAM_ATTR` via [`include/esp32/lv_attr_esp32.h`](include/esp32/lv_attr_esp32.h), and uses selective `-O2` (`WATCH_HOT_FN`) on tight rasterizers.
- **Zero-stall Core-0 radios &amp; adaptive loop delay**: Bluetooth stays disabled (`~250 KB` DRAM free during bench / `~228–255 KB` free heap in idle release); Wi-Fi + TLS Open-Meteo (`16 KiB` decoded body cap, `WeatherTaskArgs` freed before `vTaskDelete(nullptr)`) + SNTP sync runs every 5 minutes in Core-0 background bursts before turning off; loop yields dynamically via `lv_timer_handler()` return time when resting (`80 MHz` floor preserves `80 MHz` APB QSPI/I2C timing; `240 MHz` burst before UI transitions).

</details>

<details>
<summary><strong>3. Provisioning APIs (`@JSON` Web Serial, SoftAP REST &amp; <code>watch_config.h</code>)</strong></summary>

- **USB Web Serial (`115200 baud`, 2 KB HWCDC buffers)**: Send newline-delimited JSON commands (`{"cmd":"ping"}`, `{"cmd":"get_config"}`, `{"cmd":"set_config",...}`, `{"cmd":"get_status"}`, `{"cmd":"get_logs"}`, `{"cmd":"action","name":"beep"}`), optionally with `"id"` echoed in `@JSON:{...}` replies; up to **5 saved Wi-Fi networks** are configured via `wifi_networks` (legacy single-SSID `ssid`/`pass` remains compatible), passwords are always masked (`"wifi_set"` / `"has_pass"`), and `get_status` includes `year`, `month`, `day`, `rtc_utc`, `wifi_ssid`, `wifi_count`, `fw_version` (injected from `tools/branding.json` via `tools/fw_version_flags.py`), and `heap_bytes` (plus `ap_pass`/`setup_key` strictly over USB Serial when SoftAP is active, never over HTTP). During 5-minute sync bursts with multiple saved networks (and SoftAP off), the watch runs an async scan and connects to the strongest visible saved SSID first.
- **SoftAP HTTP Portal**: Hold `BtnB` on `SYSTEM` page 3 (`PORT 3/3`) to launch WPA2-protected `CASIO-SW-XXXX` (`http://192.168.4.1`) with a fresh per-session password and Setup Key shown on the watch LCD (`GET/POST /api/config`, `/api/status`, `/api/logs`, `/api/scan`, `/api/action` require `X-Setup-Token` or `Authorization: Bearer` over the SoftAP interface only — never exposed on the station interface). Note: pre-AP Wi-Fi scan results are cached safely before calling `WiFi.softAP()`.
- **Local compile defaults &amp; NVS keys**: Copy [`include/watch_config.h.example`](include/watch_config.h.example) to gitignored `include/watch_config.h` (`WATCH_APP_NAME`, `WATCH_AP_PREFIX`, `WATCH_DEFAULT_CITY`, `WATCH_WIFI_SSID`, `WATCH_WIFI_PASSWORD`, optional `WATCH_WIFI_SSID_2..5`/`WATCH_WIFI_PASSWORD_2..5`, `WATCH_LATITUDE`, `WATCH_LONGITUDE`, `WATCH_TIMEZONE`). Saved `Preferences` NVS keys in namespace `"casio_cfg"` (`init`, `city`, `lat`, `lon`, `tz`, `ssid`, `pass`, `wifi_n`, `w_s0..4`, `w_p0..4`, `haptic`, `spk`, `chime`, `tilt`, `aod_s`, `sleep_s`, `preset`, `el_s`, `alarm_en`, `alarm_h`, `alarm_m`, `quiet_h`, `retro`) override compile defaults at boot (legacy single-SSID installs auto-migrate to slot 0), while namespace `"casio_boot"` persists `strikes` and `rtc_utc` (legacy local-RTC -> UTC upgrade migration).

</details>

<details>
<summary><strong>4. Desktop Simulator Controls &amp; Benchmark Workflow</strong></summary>

In the interactive SDL2 simulator (`.\.pio\build\native\program.exe`):
- **`A`**: Cycle mode (`CLOCK → ALARM → CHRONO → TIMER → SYSTEM`)
- **`B`**: Instant Chrono/Timer Start-Pause, or Clock Forecast / Alarm Toggle / System Subpage
- **`S`**: Alarm `+5m`, Chrono Lap Split, or Timer Preset cycle
- **`R`**: Alarm `+1h` or Chrono/Timer Reset
- **`Click / L`**: Toggle cyan EL backlight glow
- **`O`**: Toggle simulated AMOLED AOD preview
- **`P`**: Capture `watch_face.bmp` in the working directory (`Esc` quits)

To benchmark firmware optimizations on hardware with `STOPWATCH_BENCH=1`, flash `-e m5stack-stopwatch-bench`, compare A/B runs via `tools/bench_hw.py`, and re-flash `m5stack-stopwatch` for zero profiling overhead:

```powershell
pio run -e m5stack-stopwatch-bench -t upload --upload-port COM3
python tools\bench_hw.py --port COM3 --label baseline --out baseline.json
python tools\bench_hw.py --port COM3 --label test --compare baseline.json
pio run -e m5stack-stopwatch -t upload --upload-port COM3
```

</details>

---

## Verification & Unfinished On-Device Checks

- **Completed locally & on `COM3`**:
  - Native QA (`tools\qa_native.ps1`): 26 unit tests covering DST-aware Zurich alarms, spring-gap/fall-back resolution, collision-free alarm latches, legacy local-RTC upgrade conversion, UTF-8/open SSID config parsing, timer/chrono/AOD formatting, FIFO action queueing, and `WeatherBayKey` invalidation, plus deterministic replay of all 8 screenshots in `qa_screenshots/`.
  - Browser JS (`quick-reference.html` & `kPortalHtml`) & benchmark tool (`tools/bench_hw.py`) harnesses verifying Web Serial `id` correlation, DOM XSS safety, `esptool` resolution/failure handling, and open-SSID / separate monotonic deadlines.
  - Both ESP32 builds (`m5stack-stopwatch` and `m5stack-stopwatch-bench`) and live `COM3` checks: legacy local-time `M5.Rtc` migration (`RTC migrated->UTC`) before SNTP, subsequent UTC cold reboot, `get_status` / masked `get_config` / invalid input rejection, immediate offline TZ switch, completed Core-0 weather bursts, SoftAP `portal_on`/`portal_off` STA reconciliation, FIFO `mode` queueing, and `tools\bench_hw.py --port COM3`.
- **Unfinished physical hardware checks** *(accepted as not executed over USB serial)*:
  - Forced TLS/HTTP weather failure fetch on hardware (`WeatherTaskArgs` cleanup on error paths verified by code inspection).
  - Completely air-gapped / Wi-Fi-deprovisioned legacy-RTC cold boot (verified via native tests and pre-SNTP boot window on `COM3`, leaving saved NVS Wi-Fi credentials intact).
  - Unplugged battery light sleep & GPIO / RTC alarm wakeups (`VBUS < 4000 mV` cannot run while powered over USB `COM3`).
  - Connecting an external Wi-Fi client to the `CASIO-SW` WPA2 SoftAP (`http://192.168.4.1`) to exercise `401` / `403` / `X-Setup-Token` portal flows over RF.
  - Hands-on physical button (`BtnA`/`BtnB`) timing/hold-after-wake guards, touchscreen Row-3 taps, IMU wrist gestures, speaker/haptic output, and direct visual AMOLED inspection.

---

## Versioning & Releases

This project follows [Semantic Versioning](https://semver.org/) (`vMAJOR.MINOR.PATCH`) using **Git tags** and **[GitHub Releases](https://github.com/LegendaryLionMan/m5stack-stopwatch-casio/releases)**.

- Current release: **[`v1.1.5`](https://github.com/LegendaryLionMan/m5stack-stopwatch-casio/releases/tag/v1.1.5)** — see [`CHANGELOG.md`](CHANGELOG.md) for the complete release notes and verified hardware metrics.
- Release tags (`v*`) package clean source archives without local credentials (`include/watch_config.h` is strictly excluded).

## License

Licensed under the [MIT License](LICENSE).

## Optional project sharing

After the first public stable release, the owner can [prepare a review package](04.%20Documentation/PUBLICATION.md) for GitHub, M5Burner, M5Ware, Hackaday and LVGL.
Each run is optional and covers one release. No community posts or firmware uploads happen automatically.

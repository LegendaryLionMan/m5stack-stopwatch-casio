# Changelog

All notable changes to **Casio F-91W Smart Watch Face for M5Stack StopWatch (`ESP32-S3`)** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [v1.1.5] - 2026-12-22

### Added
- **Multi-Wi-Fi Credential Storage & Strongest-RSSI Roaming**: Store up to 5 saved Wi-Fi networks (`wifi_networks[]` in config JSON, `wifi_n` + `w_s0..4`/`w_p0..4` in NVS `"casio_cfg"`, and optional `WATCH_WIFI_SSID_2..5` / `WATCH_WIFI_PASSWORD_2..5` compile fallbacks) with seamless upgrade from legacy single-SSID NVS installs, async non-blocking strongest-RSSI scanning (skipping scans while SoftAP is active), per-SSID password retention & masking (`has_pass`), DOM-safe management UIs in `quick-reference.html` and the on-watch SoftAP portal (with **Edit**, **Up**, and **Remove** controls that never carry a password across an SSID rename), connected `wifi_ssid` / `wifi_count` status fields, and native/Playwright regressions.
- **World City Presets Dropdown & QRC Theme Toggle**: Replaced the 5 static city preset buttons in `quick-reference.html` with a grouped 34-city dropdown (and added a 14-city dropdown to the on-watch SoftAP portal) that auto-fills label, latitude, longitude, and POSIX timezone; added a persistent Light/Dark mode toggle to the QRC header (`localStorage` + `prefers-color-scheme`) while forcing light output in `@media print`.
- **QRC Travel & Diagnostics Upgrades**: Added **Use My Location** (`navigator.geolocation` + offline IANA-to-POSIX timezone lookup), password-free **Export/Import Backup (.json)** preserving saved password flags for matching SSIDs, an **Unsaved changes** dirty indicator on **Save Directly to Watch**, and Tab 3 **Auto-Refresh (2s)** + **Download Logs (.txt)** controls in `quick-reference.html`.
- **Interactive Offline Simulator & Diagnostics Pack (Phase A)**: Added **Tab 4: Try Watch** (`468×468` interactive HTML5 Canvas Casio F-91W simulator mirroring all 5 modes, EL glow, AOD dim, laps, timer, alarm, Row-3 touch, and `CASIo` test 100% offline), show/hide password buttons, clickable Wi-Fi scan chips, build-time `fw_version` (`tools/fw_version_flags.py`), watch clock drift & next-alarm countdown, USB-only offline SoftAP Wi-Fi QR code SVG (`ap_pass`/`setup_key` never exposed over HTTP), **Copy Snippet**, and keyboard shortcuts (`Ctrl+S`, `Alt+1..4`, `Esc`).
- **Single-File C++ LVGL 9.6 WebAssembly Simulator (Phase B)**: Added `src/main_wasm.cpp`, `tools/wasm_simulator_template.html`, `tools/build_wasm_sim.py` (`-sSINGLE_FILE=1` offline build + local `--host-check`), guarded `LV_USE_SDL` in `include/native/lv_conf.h`, and optional `--simulator` staging in `tools/build_pages_hub.py` and `.github/workflows/pages.yml`.

### Pull requests
- feat: multi-Wi-Fi roaming, QRC simulator & UX pack, and WASM LVGL target (#17)

## [v1.1.4] - 2026-12-22

### Changed
- fix(setup): strict setup JSON parsing and hotspot 401/403 recovery (#13)

## [v1.1.3] - 2026-12-22

- Add optional, release-verified sharing drafts for GitHub, M5Burner, M5Ware, Hackaday and LVGL. Keep distribution manual.

### Pull requests
- Casio F-91W • Prepare optional sharing packages after a public release (#12)

## [v1.1.2] - 2026-12-22

- Generate the numbered README and offline card from one dial capture. Check visual drift, printed output and accessible tap targets in CI.
- Render the connected clock at 2240 × 720 in the existing docs path on each release.

### Pull requests
- Casio F-91W • Add a numbered screen guide and check release artwork (#11)

### Fixed
- **Strict Setup JSON Parsing & Hotspot Recovery**: Added `watch::parse_setup_json()` ([`src/watch/setup_json.h`](src/watch/setup_json.h)) to reject trailing garbage and non-objects across config, HTTP `/api/action`, and USB `@JSON` requests; switched `device_portal.cpp` command/action comparisons to `JsonString` and tightened `\r\n` / 511-byte serial framing; added epoch-guarded hotspot session cleanup and recovery on `401`/`403` in `quick-reference.html` with companion Playwright coverage in `03. Testing/companion/hotspot.test.cjs`.

## [v1.1.1] - 2026-12-17

### Changed
- **Boilerplate Upgrade (`v1.7.2` → `v1.7.8`)**:
  - Synced managed tooling, host tests, workflows (`auto-release.yml`, `deps-check.yml`, `pages.yml`, `security-scan.yml`), skills, and docs from `legendarylionman-m5stack-stopwatch-boilerplate` `v1.7.8` (excluding optional `companion/index.html` because `companion_index` is `null` and starter 5-profile `firmware-selector.html` because Casio defines custom `m5stack-stopwatch` / `m5stack-stopwatch-bench` environments).
  - Added [`04. Documentation/WRITING-GUIDE.md`](04.%20Documentation/WRITING-GUIDE.md), [`VISUAL-GUIDE.md`](04.%20Documentation/VISUAL-GUIDE.md), [`GLOSSARY.md`](04.%20Documentation/GLOSSARY.md), and `tools/check_documentation.py` wired into `.github/workflows/verify.yml`.
  - Updated `.github/workflows/release.yml` with tag-SHA binding across `verify-tag`, `security-gate`, and `package-firmware`, and synced `05. Go-Live/RELEASE.md` and `AGENTS.md` with release-on-merge and OTA/Fresh Install safety flows.

### Pull requests
- chore(boilerplate): upgrade to stopwatch boilerplate v1.7.8 (#9)

## [v1.1.0] - 2026-12-16

### Changed
- Synced StopWatch boilerplate `v1.7.2`: added blocking release security gate (`tools/security_gate.py`, credentials + `.gitignore` verification, CycloneDX SBOM, SLSA build provenance), opt-in dependency health & update checks (`tools/deps_check.py`, `tools/deps-policy.json`, Dependabot), ESP32-S3 Flash/DRAM budget scorecard (`tools/firmware_budget.py`), `security-and-deps` skill parity, hardened `.gitignore`, and unified `auto-release.yml` on-merge automation.
- Synced boilerplate `v1.7.1` (`04. Documentation/STACK-REFERENCE.md`, `lvgl.io/docs/open` & C152 full-stack docs/skills, `tools/bench_hw.py` `esptool v5` reset handling, `tools/check_owner_card.py` Playwright fallback, and `tools/build_pages_hub.py` + `pages.yml` ESP Web Tools hub).
- Upgraded managed boilerplate tools, host tests, skills, and `.githooks/pre-push` to [`v1.6.0`](https://github.com/LegendaryLionMan/legendarylionman-m5stack-stopwatch-boilerplate/releases/tag/v1.6.0), pinned `platformio.ini` dependencies (`@0.3.0` / `@9.6.0` / `@7.4.3`) with `tools/lvgl_sdl_flags.py`, added `.github/workflows/release.yml` + cross-platform SDL2 `verify.yml` / `tools/qa_native.ps1`, pruned superseded duplicate skills, and synced GitHub `m5stack-stopwatch` topic + branch cleanup.

### Pull requests
- ci: deploy Owner Hub to GitHub Pages (#1)
- chore: sync boilerplate v1.4.1 tooling, skills, multi-LLM lock & verify CI (#2)
- chore(boilerplate): upgrade to v1.5.0 (bidirectional online freshness) (#3)
- chore(boilerplate): upgrade to v1.6.0 (fleet hardening, pinned deps & SDL2 CI) (#4)
- chore: sync boilerplate v1.7.1 full-stack docs, esptool v5 bench & ESP Web Tools hub (#5)
- chore(security): sync StopWatch boilerplate v1.7.2 security gate & auto-release (#6)

## [v1.0.1] - 2026-12-02

### Fixed
- **Alarm Scheduling, DST & Input Guards**: Fixed hour/midnight carry and armed-state preservation in `alarm_cycle_minute_step()`, unified awake and light-sleep alarms around full-date `AlarmKey` / `AlarmOccurrence` latches, added DST-aware POSIX `TZ` sleep calculation (spring gap -> post-gap instant, fall-back -> first occurrence), checked `esp_light_sleep_start()` / wakeup-setup results with full cleanup/display restore on rejection, blocked `BtnB.wasHold()` when `wasPressed()` woke AOD or dismissed an alert, and kept `hourly_chime` independent of System speaker mute.
- **Upgrade-Safe RTC Transition**: Added `"casio_boot"` / `rtc_utc` tracking and `reconcile_rtc_on_boot()` so upgrades from legacy local-time `M5.Rtc` firmware convert cleanly to UTC on first boot and remain timezone-consistent across subsequent boots and SNTP syncs.
- **Provisioning Security, NVS Reliability & Web Serial**: Added WPA2-PSK SoftAP protection, per-session Setup Key (`X-Setup-Token` / `Authorization: Bearer`) and SoftAP-only (`403`) guards, one-time HTTP handler registration, `s_active_ctx` cleanup, DOM-safe rendering in `kPortalHtml` and `quick-reference.html`, UTF-8 SSID & open-network support without cross-SSID password reuse, atomic config persistence checks, active timer preservation across saves, ordered FIFO `PortalEvents` action queueing, and `id`-based Web Serial reply correlation.
- **Core-0 Weather, Memory & Display Formatting**: Synchronized Core-0 weather payload & `LogRing` access, freed `WeatherTaskArgs` before `vTaskDelete(nullptr)`, enforced a `16 KiB` cap on decoded chunked/unknown-length HTTP bodies, fixed `WeatherBayKey` invalidation (full sun times, `time_valid`, lunar phase), sized ESP32 LVGL draw buffers from RGB565 stride (`44,928 B` for `468 × 48`), fixed `mm:ss.cs` formatting (`24:18.50`), Chrono splits >24 min, AOD battery bar scaling (`0–20`), `2..30 s` EL clamping, IMU step reset state, and cold-boot crash-strike preservation with coredumps.
- **Docs & Tooling**: Corrected QRC lap controls, synced README/AGENTS/skill docs, fixed `tools/bench_hw.py` `esptool` discovery/error reporting and separate monotonic ping/wifi deadlines, and documented unfinished physical hardware checks in [README.md](README.md#verification--unfinished-on-device-checks).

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

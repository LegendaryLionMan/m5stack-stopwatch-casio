# AI Agent Quick-Start Guide — M5Stack StopWatch Template

Use [stopwatch-project-publisher](.agents/skills/stopwatch-project-publisher/SKILL.md) only for explicit post-release sharing requests.
Follow the [publication guide](04.%20Documentation/PUBLICATION.md). Never activate sharing from a merge, tag or release event.
Keep drafts local unless the owner requests a public artifact. Obtain separate approval for external submissions.

This repository (`m5stack-stopwatch-casio`) is a production-ready hardware + desktop-QA starter template for **M5Stack StopWatch (`ESP32-S3R8`)** watch apps. When asked to build a new watch app from this template, follow this structure strictly so display bring-up, USB serial debugging, battery sleep, NVS storage, and visual QA remain intact.

## 1. Non-Negotiable Hardware Invariants

1. **PSRAM & Display Power Sequencing ([`src/hw/device_display.cpp`](src/hw/device_display.cpp))**:
   - Keep `board_build.arduino.memory_type = qio_opi` and `board_build.partitions = default_16MB.csv` in [`platformio.ini`](platformio.ini).
   - Initialize `m5::In_I2C.begin(I2C_NUM_0, 47, 48)` and probe `M5IOE1` (`0x4F` / `0x6F`) to drive `gpio4`, `gpio5`, and `gpio8` HIGH **before** calling `M5.begin()`. Without those expander pins HIGH, the `CO5300` AMOLED stays black even while LVGL flushes cleanly.
   - Panel resolution is `468 × 468` (both ESP32 and native SDL). Pass `M5.Display.width()` / `M5.Display.height()` into `lv_display_create()`, set `LV_COLOR_FORMAT_RGB565`, and size draw buffers from `lv_draw_buf_width_to_stride(panel_width, cf) * kBufferLines` (`44,928` bytes per buffer at `468 × 48` RGB565).
   - Allocate LVGL buffers (`kBufferLines = 48`) and static canvases in OPI PSRAM first (`MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT`).
2. **USB-Safe Battery Light Sleep ([`src/hw/device_power.cpp`](src/hw/device_power.cpp))**:
   - **NEVER** call `esp_light_sleep_start()` while USB VBUS is present (`vbus_mv >= 4000`), or ESP32-S3's internal USB-Serial/JTAG drops host serial ports. Use dim black `#000000` AOD (`setCpuFrequencyMhz(80)`) while USB-powered or during the initial idle stage.
   - On battery, check wake-source setup (`gpio_wakeup_enable(GPIO_NUM_1/2, GPIO_INTR_LOW_LEVEL)`, `esp_sleep_enable_gpio_wakeup()`, and optional `esp_sleep_enable_timer_wakeup()`), sleep panel (`M5.Display.sleep()`), check `esp_light_sleep_start()`, always clean up wake sources and restore the display (`WakeCause::Rejected` if setup/sleep fails so alarms stay active awake; `WakeCause::Button` only for `ESP_SLEEP_WAKEUP_GPIO`).
3. **SoftAP Captive Portal Safety ([`src/hw/device_portal.cpp`](src/hw/device_portal.cpp))**:
   - **NEVER** call `WiFi.scanNetworks()` while SoftAP is running. Scan once before calling `WiFi.softAP()` and serve cached SSIDs on `/api/scan`.
   - Protect SoftAP with a fresh per-session WPA2 passphrase and protect `/api/*` with a per-session Setup Key (`X-Setup-Token` / `Authorization: Bearer`), rejecting station-interface requests (`403`) and registering HTTP handlers once.
4. **Secrets & NVS Safety**:
   - `include/watch_config.h` is gitignored. Never commit Wi-Fi passwords or personal coordinates.
   - Password fields exported via JSON must always be masked (`wifi_set: true/false`), and SSID changes must never reuse a previous network's password implicitly.

## 2. Performance, Rendering & Radio Standards

Follow these verified ESP32-S3 optimizations in every new app so animations, centisecond counters, and buttons stay instant:

1. **LVGL Pacing & Partial-Area Canvas Rendering (`include/esp32/lv_conf.h`, `include/esp32/lv_attr_esp32.h`, `src/ui/watch_face.cpp`)**:
   - Keep `#define LV_DEF_REFR_PERIOD 16` (`~60 Hz`) in both `include/esp32/lv_conf.h` and `include/native/lv_conf.h` (never revert to `33` ms).
   - Keep `include/esp32/lv_conf.h` trimmed to needed software formats (`LV_DRAW_SW_SUPPORT_RGB565=1`, `A8=1`, unused formats `0`, saving ~63 KB Flash) and keep `LV_ATTRIBUTE_CUSTOM_INCLUDE "lv_attr_esp32.h"` placing `LV_ATTRIBUTE_TICK_INC`, `LV_ATTRIBUTE_TIMER_HANDLER`, and `LV_ATTRIBUTE_FLUSH_READY` in `IRAM_ATTR`.
   - Keep LVGL partial buffers (`kBufferLines = 48`) in OPI PSRAM and M5GFX's default `auto_display = true`: A/B benchmarking via `tools\bench_hw.py` verified internal DMA SRAM costs `-88 KB` DRAM for `0%` steady Chrono FPS gain, and `setAutoDisplay(false)` forces `Panel_AMOLED_Framebuffer::_range_mod` to QSPI-transmit the bounding-box union of disjoint dirty rects (nearly doubling Chrono `flush_max_us`).
   - Pre-bake Normal and EL static backdrop layers (`s_lcd_static_pool[3][2]`) and `0..9`/`-`/` ` digit sprite banks (`DigitSpriteCache`, `52×88` hero + `30×48` sec/cs in PSRAM) at boot (`create()`), precompute outward edge normals once per polygon, and apply selective `__attribute__((optimize("O2")))` (`WATCH_HOT_FN`) on tight software rasterizers so mode/EL transitions avoid runtime ghost rebuilds.
   - Use `LcdFastKey` (covering mode, EL, `timer_end_min`, weather/telemetry) + multi-rect `PartialRectList` (`lv_obj_invalidate_area()` with **even `CO5300` screen coordinates**) for changed `MM:SS` digits, colon, `sec`/`cs` digits, and Row-4 delta blocks, and skip LVGL label/style updates on unchanged frames via `compute_outer_ui_sig()`, `UiStyleCache`, and `set_label_text_if_changed()` (`0` spurious label flushes when idle).
   - Use tight loop pacing (`kFastUiRefreshMs = 20` ms, `delay(1)`) while running fast counters/timers or within 4 s of user input, `lv_timer_handler()` adaptive delay (`2..10 ms` idle clock, `2..20 ms` AOD) when resting, and keep the CPU floor at `80 MHz` (never `40 MHz`, which halves APB to `40 MHz` and breaks M5GFX QSPI / internal I2C timing).
2. **Instant Button & Touch Latency (`src/main_esp32.cpp`)**:
   - Always boost CPU to `240 MHz` (`mark_user_activity()` -> `set_cpu_mhz(240)`) **before** rendering mode transitions so updates never rasterize at `80 MHz` idle.
   - Set fast button thresholds (`setDebounceThresh(8)`, `setHoldThresh(380)`) and avoid `wasSingleClicked()` / `wasDoubleClicked()` (which stall waiting `_msecHold` after release):
     - Use `wasPressed()` (`0 ms` lag) for Mode cycles, Chrono/Timer Start-Pause, and alarm/timer silence.
     - When short taps and holds share one button (e.g., Clock Forecast / `CASIo` test, System Subpage / Hold Action), trigger short actions on `wasReleased() && !wasReleasedAfterHold()` and consume `wasPressed()` when waking AOD/silencing alarms.
     - Route secondary shortcuts (`LAP`, Timer Reset, Alarm `+1H`/`+5M`) to direct **touchscreen zones** (`on_row3_tapped`) rather than multi-click button timeouts.
3. **Zero-Stall Radios (BLE OFF & Core-0 5-Minute Wi-Fi/SNTP Bursts)**:
   - Keep Bluetooth/NimBLE disabled unless explicitly required (`~82 KB` extra internal DRAM stays free and avoids RF coexistence jitter).
   - **Never** run blocking `WiFiClientSecure` / `HTTPClient` calls on Core 1 (`loop()`): pin TLS/HTTP fetches to a Core 0 FreeRTOS task (`stack=8192`), copy task arguments and `.reset()` heap owners (`WeatherTaskArgs`) before TLS/HTTP work and strictly before calling `vTaskDelete(nullptr)`, synchronize payload publication and shared `LogRing` access cleanly across cores, and enforce the `16 KiB` body cap on actual decoded bytes (including chunked/unknown-length responses).
   - Run Wi-Fi in periodic duty-cycled bursts (`kWifiSyncIntervalMs = 5 min`), waiting for **both** background API completion and a genuine SNTP callback (`sntp_set_time_sync_notification_cb` / `SNTP_SYNC_STATUS_COMPLETED`, calling `setenv("TZ", ..., 1); tzset();` at boot and after `M5.begin()` / config updates, storing UTC via `gmtime_r` into `M5.Rtc` with `casio_boot/rtc_utc` + `reconcile_rtc_on_boot()` to migrate legacy local-time RTCs — never trusting `getLocalTime() >= 2020` alone across warm resets), then tear down `WiFi.disconnect(true, true)` / `WiFi.mode(WIFI_OFF)` unless the Web Portal SoftAP is active.

## 3. Reusable Platform Modules vs App Modules

Keep files under `src/hw/*` and `src/app/*` untouched (or extend cleanly) across new StopWatch apps, and replace/customize `src/watch/*`, `src/ui/*`, and `quick-reference.html`:

| Layer | Files | Purpose | Customize for New App? |
| :--- | :--- | :--- | :--- |
| **Display & Touch** | `src/hw/device_display.*` | `M5IOE1` power, `M5Unified`, PSRAM LVGL flush, touch | **No** (preserve verbatim) |
| **Audio, Haptics, IMU** | `src/hw/device_feedback.*` | Non-blocking buzzer tones, vibration PWM, `BMI270` tilt/shake/steps | **Extend** tunes/gestures only |
| **Power & Sleep** | `src/hw/device_power.*` | `M5PM1` telemetry, adaptive `80/240 MHz`, USB-safe light sleep | **No** |
| **NVS & Crash Guard** | `src/hw/device_storage.*` | `Preferences` persistence, 3-strike safe mode, `esp_core_dump` | **Extend** `WatchConfig` keys |
| **Web Serial & Portal** | `src/hw/device_portal.*` | `115200 baud` `@JSON` CLI + SoftAP/HTTP REST `/api/*` | **Extend** custom actions only |
| **App Interface** | `src/app/watch_app.h` | Lifecycle hooks for multi-app tile carousels (`WatchApp`) | **Reuse** |
| **Pure Model (Native)** | `src/watch/watch_state.*` | Zero-Arduino logic, timers, alarms, JSON, `LogRing` | **Customize** per app |
| **Watch Dial UI** | `src/ui/watch_face.*` | LVGL 9 PSRAM canvas & widgets (dirty-cached draws) | **Customize** per app |
| **Firmwares** | `src/main_esp32.cpp`, `src/main_native.cpp` | Hardware orchestrator vs desktop SDL simulator + QA shots | **Customize** handlers |
| **Owner HTML Hub** | `quick-reference.html` | Printable QRC + Web Serial/HTTP Configurator + Live Logs | **Customize** per app |

## 4. Mandatory Verification Loop

1. Always verify logic and layout natively before touching hardware:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1 -UpdateReferences
   ```
2. Visually inspect regenerated screenshots in `qa_screenshots/*.png` at 1:1 scale for text clipping, overlap, or off-center rings, then confirm clean replay determinism:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1
   ```
3. Build, flash, and capture live `COM` serial diagnostics (`[boot]`, `First LVGL flush`, `[casio]`, and `@JSON` Web Serial ping; set `Serial.setRxBufferSize(2048)` / `Serial.setTxBufferSize(2048)` before `Serial.begin(115200)` so `HWCDC` never trips its 256-byte TX ring buffer on multi-Wi-Fi JSON responses):
   ```powershell
   pio run -e m5stack-stopwatch -t upload --upload-port COM3
   ```
   When benchmarking performance optimizations, flash `-e m5stack-stopwatch-bench` (`-D STOPWATCH_BENCH=1`, off in release) and run `python tools\bench_hw.py --port COM3` to compare `FPS`, `draw_us`, `lvgl_us`, `flush_us`, `loop_max_us`, and `dram_kb` before flashing clean `m5stack-stopwatch` back.
4. **Automatic Documentation Sync Gate (Mandatory Without Asking)**:
   Whenever you change UI, buttons/touch, telemetry, config/API keys, hardware power/display behavior, radios, or performance code, follow `maintain-project-docs` and update all matching docs **in the same change cycle** before committing or finishing:
   - **`quick-reference.html`** (via `stopwatch-quick-reference` — wearer-friendly QRC/controls + Tab 2/3 JSON/API fields, zero dev jargon).
   - **`README.md`** (developer specs, controls, build/QA commands, `@JSON`/REST endpoints).
   - **`AGENTS.md` & `.github/skills/*`** (whenever hardware invariants, rendering rules, or optimizations change).
   Keep `include/watch_config.h` secrets and personal coordinates/SSIDs out of all documentation.
   - Follow [`04. Documentation/WRITING-GUIDE.md`](04.%20Documentation/WRITING-GUIDE.md), [`VISUAL-GUIDE.md`](04.%20Documentation/VISUAL-GUIDE.md), and [`GLOSSARY.md`](04.%20Documentation/GLOSSARY.md); run `python tools/check_documentation.py` (blocking) and `python tools/check_documentation.py --advisory` before commits.
5. **Release-on-Merge Gate (Never Bump Versions Manually in PRs)**:
   Describe changes under `## [Unreleased]` in `CHANGELOG.md`. Do **not** manually bump versions, push release tags, or run `gh release create` inside pull requests (`verify.yml` enforces `tools/auto_release.py guard`, and `.github/workflows/auto-release.yml` bumps/tags automatically on merge).

## 5. Included Agent Skills (`.github/skills/`)

Read relevant skills before modifying matching subsystems:
- `stopwatch-project` · `maintain-project-docs` · `boilerplate-upgrade` · `boilerplate-contribute`
- `stopwatch-device-bringup` · `stopwatch-ui-layout` · `stopwatch-power-telemetry`
- `stopwatch-sensors-audio` · `stopwatch-storage-safemode` · `stopwatch-quick-reference`
- `build-test-flash-stopwatch`

## 6. Boilerplate Sync & Online Freshness

- Start every session with `python tools/project.py status` and `python tools/project.py doctor` (automatically checks online `origin/main`, latest upstream boilerplate release, and GitHub `in-work` locks). Pull/rebase first if behind `origin/main`, and use `git config --local core.hooksPath .githooks` so `.githooks/pre-push` blocks pushes to stale branches or directly to `main`.
- Use [stopwatch-project](.agents/skills/stopwatch-project/SKILL.md), [boilerplate-upgrade](.agents/skills/boilerplate-upgrade/SKILL.md), and [boilerplate-contribute](.agents/skills/boilerplate-contribute/SKILL.md); coordinate concurrent edits or physical watch flashing with `python tools/project.py lock` / `unlock`.

## Screen guide and artwork (VIS-001)

Use [stopwatch-screen-map](.agents/skills/stopwatch-screen-map/SKILL.md) and [stopwatch-visual-audit](.agents/skills/stopwatch-visual-audit/SKILL.md).
Follow the configured paths in project-status.json. The release hook uses `tools/check_visuals.py --render-banner` for this app.

**Warning.** Regeneration overwrites tracked assets. Keep the eight native captures. The README uses six alternate states and the main map uses the connected clock.

Run `python tools/check_visuals.py` and `python tools/check_owner_card.py --responsive` before handoff. Keep the README guide and QRC generated from one source.

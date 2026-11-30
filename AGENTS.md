# AI Agent Quick-Start Guide — M5Stack StopWatch Template

This repository is a production-ready hardware + desktop-QA starter template for **M5Stack StopWatch (`ESP32-S3R8`)** watch apps. When asked to build a new watch app from this template, follow this structure strictly so display bring-up, USB serial debugging, battery sleep, NVS storage, and visual QA remain intact.

## 1. Non-Negotiable Hardware Invariants

1. **PSRAM & Display Power Sequencing ([`src/hw/device_display.cpp`](src/hw/device_display.cpp))**:
   - Keep `board_build.arduino.memory_type = qio_opi` and `board_build.partitions = default_16MB.csv` in [`platformio.ini`](platformio.ini).
   - Initialize `m5::In_I2C.begin(I2C_NUM_0, 47, 48)` and probe `M5IOE1` (`0x4F` / `0x6F`) to drive `gpio4`, `gpio5`, and `gpio8` HIGH **before** calling `M5.begin()`. Without those expander pins HIGH, the `CO5300` AMOLED stays black even while LVGL flushes cleanly.
   - Panel resolution is `468 × 468` (both ESP32 and native SDL). Pass `M5.Display.width()` / `M5.Display.height()` into `lv_display_create()`.
   - Allocate LVGL buffers (`kBufferLines = 48`) and static canvases in OPI PSRAM first (`MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT`).
2. **USB-Safe Battery Light Sleep ([`src/hw/device_power.cpp`](src/hw/device_power.cpp))**:
   - **NEVER** call `esp_light_sleep_start()` while USB VBUS is present (`vbus_mv >= 4000`), or ESP32-S3's internal USB-Serial/JTAG drops host serial ports. Use dim black `#000000` AOD (`setCpuFrequencyMhz(80)`) while USB-powered or during the initial idle stage.
   - On battery, sleep panel (`M5.Display.sleep()`), arm digital light-sleep GPIO wakeup (`gpio_wakeup_enable(GPIO_NUM_1/2, GPIO_INTR_LOW_LEVEL)` + `esp_sleep_enable_gpio_wakeup()`, avoiding `EXT1` RTC mux holdover), and optionally arm an RTC alarm wake timer.
3. **SoftAP Captive Portal Safety ([`src/hw/device_portal.cpp`](src/hw/device_portal.cpp))**:
   - **NEVER** call `WiFi.scanNetworks()` while SoftAP is running. Scan once before calling `WiFi.softAP()` and serve cached SSIDs on `/api/scan`.
4. **Secrets & NVS Safety**:
   - `include/watch_config.h` is gitignored. Never commit Wi-Fi passwords or personal coordinates.
   - Password fields exported via JSON must always be masked (`wifi_set: true/false`).

## 2. Reusable Platform Modules vs App Modules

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

## 3. Mandatory Verification Loop

1. Always verify logic and layout natively before touching hardware:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1 -UpdateReferences
   ```
2. Visually inspect regenerated screenshots in `qa_screenshots/*.png` at 1:1 scale for text clipping, overlap, or off-center rings, then confirm clean replay determinism:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1
   ```
3. Build, flash, and capture live `COM` serial diagnostics (`[boot]`, `First LVGL flush`, `[casio]`, and `@JSON` Web Serial ping):
   ```powershell
   pio run -e m5stack-stopwatch -t upload --upload-port COM3
   ```

## 4. Included Agent Skills (`.github/skills/`)

Read relevant skills before modifying matching subsystems:
- `create-a-new-app` · `m5stack-stopwatch-display-bringup` · `design-stopwatch-layout`
- `stopwatch-power-aod` · `stopwatch-sensors-haptics` · `stopwatch-provisioning-nvs`
- `stopwatch-user-qrc` · `build-test-flash-stopwatch` · `diagnose-stopwatch-black-screen`

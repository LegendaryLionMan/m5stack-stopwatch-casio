# Casio-inspired M5Stack StopWatch face

A classic LCD-style digital watch face for the M5Stack StopWatch (`ESP32-S3R8`).
It uses a dual-target PlatformIO / LVGL 9 setup that keeps the watch data model
and UI independent of device APIs so all core logic and visual checks run
deterministically on desktop before flashing hardware.

The face renders a full-screen pure-black dial with an electric cobalt-blue chamfered octagonal Casio F-91W canopy, warm reflective LCD (`#CDD3CB`) with Casio electroluminescent (`EL`) cyan backlight glow (`#4CE0EC`), beveled hexagonal seven-segment `HH:MM` with hollow ghost `8` outlines and inline smaller `SS` digits (`24H` badge), 14-segment weekday/date strip, 3-cell battery gauge with charging lightning bolt, hourly chime bell indicator, relative humidity, Wi-Fi RSSI and BLE + BMI270 step-counter wings, sunrise/sunset/wind telemetry, a 24-segment hour bar, and a bottom lunar phase + Celsius (`°C`) temperature pill + multi-color WMO weather icon. In addition to Clock and Stopwatch (`Chrono` with 5 rolling lap splits, wrist-shake split, and a `.00` bullseye celebration fanfare), the watch includes a Daily Wake Alarm (`ALARM` mode with battery-sleep RTC wakeup), Pomodoro Countdown Timer (`1m`, `3m`, `5m`, `25m`) with optional 8-bit chiptune melody, Night Quiet Hours (`23:00–06:59`), a hold-right-button Casio `"CASIo"` LCD segment-test Easter egg, a 3-subpage System view (Diagnostics, 24-line RAM `LogRing`, SoftAP/Web Portal info), and an ultra-low-OPR AMOLED Always-On Display (`AOD`) + USB-safe light-sleep mode.

See [AGENTS.md](AGENTS.md) when cloning this repository as an **AI-ready template** for new M5Stack StopWatch apps, and [quick-reference.html](quick-reference.html) for the dedicated all-in-one wearer hub (printable **Quick Reference Card**, **Web Serial / Wi-Fi Watch Configurator**, and **Live Telemetry & Logs Console**). Developer build, architecture, provisioning APIs, and flashing workflows live below.

## Visual QA gallery

| Clock | Stopwatch (EL Backlight) | Timer | AMOLED AOD |
| :---: | :---: | :---: | :---: |
| ![Clock](qa_screenshots/01_connected.png) | ![Stopwatch EL](qa_screenshots/03_stopwatch_el.png) | ![Timer](qa_screenshots/04_timer.png) | ![AOD](qa_screenshots/06_aod_dim.png) |

## Project structure

- `AGENTS.md`: top-level template guide for coding AI agents (hardware invariants, reusable vs app layers, mandatory verification loop).
- `src/app/watch_app.h`: clean reusable `WatchApp` lifecycle interface (`on_start`, `on_tick`, `on_button`, `on_touch`, `on_shake`, `on_sleep`, `on_wake`, `on_exit`) for future swipe carousels and launchers.
- `src/watch/watch_state.h`, `src/watch/watch_state.cpp`: date/time validation, lunar phase math, WMO weather code labels, Open-Meteo JSON parser (`current`, `hourly`, `daily`), `ChronoSession` lap/bullseye helpers, `CountdownTimer`, Daily Alarm & Quiet-Hours math, 24-entry RAM `LogRing`, and `WatchConfig` JSON serializer/validator with password masking.
- `src/ui/watch_face.h`, `src/ui/watch_face.cpp`: LVGL 9 PSRAM-backed `468×468` Casio F-91W hybrid chrome with precomputed edge normals, boot-prebaked Normal/EL static backdrop pool (`s_lcd_static_pool`), pre-rasterized PSRAM `0–9`/`-`/` ` hero+sec digit sprite cache (`DigitSpriteCache`), selective `-O2` hot rasterizers (`WATCH_HOT_FN`), multi-rect even-aligned `PartialRectList` invalidation (`MM:SS`, colon, `sec`/`cs`, Row-4 bar blocks), unchanged-label/style skip (`compute_outer_ui_sig` + `UiStyleCache`), dirty-cached wings/lunar bay, Daily Alarm, Chrono + Laps, Timer, System subpages, AMOLED dim AOD screen, `"CASIo"` segment test, and EL glow.
- `src/hw/device_display.h`, `src/hw/device_display.cpp`: StopWatch internal I2C (`SDA 47` / `SCL 48`), `M5IOE1` panel power pins (`gpio4`, `gpio5`, `gpio8`), `M5Unified`, PSRAM/internal LVGL draw buffers, flush, and touch input.
- `src/hw/device_feedback.h`, `src/hw/device_feedback.cpp`: non-blocking `M5IOE1` vibration haptics, `ES8311` + `AW8737A` speaker tone sequencer (classic piezo + 8-bit chiptune fanfares), and `BMI270` 22 Hz wrist-raise tilt detector, double-impulse shake detector, and cadence-filtered step counter.
- `src/hw/device_power.h`, `src/hw/device_power.cpp`: `M5PM1` battery/VBUS voltage & charging telemetry, adaptive `80/240 MHz` CPU clock control, and USB-safe `esp_light_sleep_start()` waking on `GPIO 1/2` buttons or armed Alarm RTC timer.
- `src/hw/device_storage.h`, `src/hw/device_storage.cpp`: NVS `Preferences` runtime persistence (`casio_cfg`) layered cleanly over `watch_config.h` defaults (`WATCH_DEFAULT_CITY`), 3-strike boot-loop Safe Mode guard (`casio_boot`), and `esp_core_dump` flash summary inspection/erasure.
- `src/hw/device_portal.h`, `src/hw/device_portal.cpp`: always-on `115200 baud` USB JSON line protocol (`@JSON:{...}` replies) plus on-demand SoftAP captive portal (`WATCH_AP_PREFIX` / `192.168.4.1`) and CORS REST API (`/api/status`, `/api/config`, `/api/logs`, `/api/scan`, `/api/action`).
- `src/main_esp32.cpp`: ESP32-S3 firmware orchestrator featuring 1 KB HWCDC serial buffers, instant `wasPressed()` / short-release input handlers, Row-3 touch quick actions, BLE disabled (`~250 KB` idle DRAM), Core-0 background Open-Meteo HTTPS tasks + SNTP-gated 5-minute Wi-Fi bursts, `M5PM1` telemetry (`getBatteryVoltage`, `getVBUSVoltage`, `isCharging`), adaptive `80/240 MHz` CPU scaling, `lv_timer_handler()` adaptive idle/AOD loop yield, CO5300 AOD, and USB-safe battery `esp_light_sleep_start()` waking on `GPIO 1`/`2`.
- `src/main_native.cpp`: SDL2 simulator (`--qa-tests`, `--qa-shots`, live GUI).
- `include/watch_config.h.example`, `include/open_meteo_root_ca.h`, `include/esp32/lv_conf.h`, `include/esp32/lv_attr_esp32.h`, `include/native/lv_conf.h`, `include/perf_bench.h`: configuration, CA cert, trimmed LVGL RGB565/A8 formats + IRAM hot handler attributes (`lv_attr_esp32.h`), and compile-time gated microsecond benchmark hooks (`STOPWATCH_BENCH=0` in release).
- `src/hw/perf_bench.cpp` and `tools/bench_hw.py`: on-device `esp_timer_get_time()` A/B profiler (active only on `m5stack-stopwatch-bench`) and automated `COM` port benchmark runner (`idle_clock`, `chrono_running`, `mode_el_burst`).
- `tools/qa_native.ps1` and `qa_screenshots/`: deterministic visual QA runner and checked-in PNG references.

## Reusable project skills

Workspace skills under `.github/skills/`:

- [Create a new app](.github/skills/create-a-new-app/SKILL.md): project structure, model/UI separation, and implementation sequence.
- [Display bring-up](.github/skills/m5stack-stopwatch-display-bringup/SKILL.md): StopWatch-specific `M5IOE1`, I2C, `CO5300` AMOLED, `M5Unified`, and LVGL setup.
- [Design a watch layout](.github/skills/design-stopwatch-layout/SKILL.md): circular/inner-ring clearances, overlap checks, font measurements, and QA.
- [Power, AOD & sleep](.github/skills/stopwatch-power-aod/SKILL.md): `M5PM1` telemetry, `#000000` burn-in-safe AOD, adaptive CPU, and USB-safe light sleep on `GPIO 1/2`.
- [Sensors, audio & haptics](.github/skills/stopwatch-sensors-haptics/SKILL.md): non-blocking `ES8311` speaker chimes, `M5IOE1` vibration motor, and `BMI270` tilt/shake/steps.
- [Provisioning, NVS & safe mode](.github/skills/stopwatch-provisioning-nvs/SKILL.md): `Preferences` config, `esp_core_dump` crash guard, Web Serial JSON, and SoftAP portal (safe pre-AP scanning).
- [User QRC & HTML hub](.github/skills/stopwatch-user-qrc/SKILL.md): dual-audience QRC rules + 3-tab Web Serial / HTTP configurator template.
- [Maintain documentation](.github/skills/maintain-stopwatch-docs/SKILL.md): automatic change-to-doc sync triggers across `README.md`, `quick-reference.html`, `AGENTS.md`, and skills.
- [Build, test, and flash](.github/skills/build-test-flash-stopwatch/SKILL.md): repeatable native QA, device build, upload, and physical acceptance checks.
- [Diagnose a black screen](.github/skills/diagnose-stopwatch-black-screen/SKILL.md): serial log capture, reset/exception interpretation, and recovery verification.

## Build and preview (native)

Requires PlatformIO Core, Python 3, SDL2 at the MSYS2 UCRT64 paths configured
in `platformio.ini`, and Windows PowerShell (`powershell.exe`) for `tools\qa_native.ps1`.

```powershell
pio run -e native
.\.pio\build\native\program.exe --qa-tests
.\.pio\build\native\program.exe --qa-shots qa_screenshots
.\.pio\build\native\program.exe
powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1
```

In the interactive simulator:

- **A** (Left button): cycle mode (`CLOCK` → `ALARM` → `CHRONO` → `TIMER` → `SYSTEM`).
- **B** (Right button): instant Chrono/Timer Start-Pause (`0 ms` press trigger) or Forecast / Alarm ON-OFF / System Subpage `1/3 -> 2/3 -> 3/3`.
- **S**: cycle Alarm minutes +5m (Alarm), record/cycle Chrono Lap Split (Chrono), or cycle Timer Preset (Timer).
- **R**: cycle Alarm hour +1h (Alarm) or reset Stopwatch / Timer.
- **Click / Touch** (or **L**): toggle Casio EL cyan backlight (on ESP32 hardware, tapping the lower Row-3 telemetry band also triggers Chrono Laps, Timer Reset, and Alarm `+1H`/`+5M`).
- **O**: toggle simulated AMOLED Always-On Display (AOD) preview.
- **P**: capture `watch_face.bmp` in the working directory.
- **Esc**: quit the simulator.

On ESP32 hardware, **Bluetooth is disabled** and **Wi-Fi wakes every 5 minutes** in a non-blocking background burst (NTP + Open-Meteo sync on Core 0) before turning the radio off between updates.

When intentionally changing `src/ui/watch_face.cpp`, inspect regenerated
captures at 1:1 scale first, then update checked-in PNG references and verify:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1 -UpdateReferences
powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1
```

## Device build and flash (ESP32-S3)

Keep `board_build.arduino.memory_type = qio_opi` in `platformio.ini`; OPI PSRAM
is required by the StopWatch `CO5300` AMOLED framebuffer.

```powershell
if (-not (Test-Path include\watch_config.h)) {
    Copy-Item include\watch_config.h.example include\watch_config.h
}
pio device list
pio run -e m5stack-stopwatch
pio run -e m5stack-stopwatch -t upload --upload-port COM3
pio device monitor -p COM3 -b 115200
```

When tuning performance optimizations, flash the isolated benchmark build (`-D STOPWATCH_BENCH=1`, compiled out of `m5stack-stopwatch` production builds), capture a baseline and A/B diff with `tools/bench_hw.py`, then re-flash the clean `m5stack-stopwatch` release target when done:

```powershell
pio run -e m5stack-stopwatch-bench -t upload --upload-port COM3
python tools\bench_hw.py --port COM3 --label baseline --out baseline.json
python tools\bench_hw.py --port COM3 --label test --compare baseline.json
pio run -e m5stack-stopwatch -t upload --upload-port COM3
```

### Live Configuration (`quick-reference.html` / NVS / `watch_config.h`)

Open `quick-reference.html` in Chrome or Edge to configure the watch interactively:

- **USB Web Serial** (`115200 baud`): send `{"cmd":"ping"}`, `{"cmd":"get_config"}`, `{"cmd":"set_config",...}`, `{"cmd":"get_status"}`, `{"cmd":"get_logs"}`, `{"cmd":"action","name":"beep"}` — responses arrive as `@JSON:{...}`.
- **SoftAP / Wi-Fi Portal**: hold `BtnB` on `SYSTEM` page 3 (`PORT 3/3`) to toggle the `CASIO-SW-XXXX` hotspot (`http://192.168.4.1`) or browse its local Wi-Fi IP (`GET/POST /api/config`, `/api/status`, `/api/logs`, `/api/action`).
- **Local Compile Fallback**: copy `include/watch_config.h.example` to `include/watch_config.h` (`WATCH_WIFI_SSID`, `WATCH_WIFI_PASSWORD`, `WATCH_LATITUDE`, `WATCH_LONGITUDE`, `WATCH_TIMEZONE`). Keep personal secrets out of git history; `Preferences` NVS keys (`casio_cfg`) override compile defaults once saved.

## License

Licensed under the [MIT License](LICENSE).

# Casio-inspired M5Stack StopWatch face

A classic LCD-style digital watch face for the M5Stack StopWatch (`ESP32-S3R8`).
It uses a dual-target PlatformIO / LVGL 9 setup that keeps the watch data model
and UI independent of device APIs so all core logic and visual checks run
deterministically on desktop before flashing hardware.

The face renders a full-screen pure-black dial with an electric cobalt-blue chamfered octagonal Casio F-91W canopy, warm reflective LCD (`#CDD3CB`) with Casio electroluminescent (`EL`) cyan backlight glow (`#4CE0EC`), beveled hexagonal seven-segment `HH:MM` with hollow ghost `8` outlines and inline smaller `SS` digits (`24H` badge), 14-segment weekday/date strip, battery gauge, relative humidity, Wi-Fi RSSI and BLE wings, sunrise/sunset/wind telemetry, a 24-segment hour bar, and a bottom lunar phase + Celsius (`°C`) temperature pill + multi-color WMO weather icon. Hourly forecast offsets (`NOW` → `+3H` → `+6H` → `+12H`) and current humidity/wind query the public Open-Meteo HTTPS API (`forecast_hours=16&forecast_days=1`) using pinned ISRG Root X1 CA verification and require Wi-Fi plus valid coordinates. Checked-in config defaults contain blank Wi-Fi credentials and `999.0` sentinel coordinates; until configured and connected, the face explicitly shows unavailable placeholders (`--:-- --`, `--°C`) rather than inventing data.

See [quick-reference.html](quick-reference.html) for the dedicated end-user Watch Quick Reference Card (annotated dial anatomy, button/touch controls, modes gallery, and icon cheat sheet). Developer build, configuration, and flashing workflows live below in this README.

## Project structure

- `src/watch/watch_state.h`, `src/watch/watch_state.cpp`: date/time validation,
  lunar phase math, WMO weather code labels, and Open-Meteo JSON parser (`current`, `hourly`, `daily`).
- `src/ui/watch_face.h`, `src/ui/watch_face.cpp`: LVGL 9 PSRAM-backed `468×468`
  Casio F-91W hybrid chrome, beveled ghosted 7/14-segment LCD canvas, wings, lunar/weather bay, Chrono & System modes, and EL glow.
- `src/hw/device_display.h`, `src/hw/device_display.cpp`: StopWatch internal I2C
  (`SDA 47` / `SCL 48`), `M5IOE1` panel power pins (`gpio4`, `gpio5`, `gpio8`),
  `M5Unified`, PSRAM/internal LVGL draw buffers, flush, and touch input.
- `src/main_esp32.cpp`: ESP32-S3 firmware loop (BLE radio init, Wi-Fi reconnects,
  NTP sync with `RX8130` RTC write-back/fallback, Open-Meteo HTTPS fetch, buttons).
- `src/main_native.cpp`: SDL2 simulator (`--qa-tests`, `--qa-shots`, live GUI).
- `include/watch_config.h.example`, `include/open_meteo_root_ca.h`,
  `include/esp32/lv_conf.h`, `include/native/lv_conf.h`: configuration and CA cert.
- `tools/qa_native.ps1` and `qa_screenshots/`: deterministic visual QA runner
  and checked-in PNG references.

## Reusable project skills

These workspace skills under `.github/skills/` document how to maintain or
extend this repository for M5Stack StopWatch apps:

- [Create a new app](.github/skills/create-a-new-app/SKILL.md): project
  structure, model/UI separation, and implementation sequence.
- [Display bring-up](.github/skills/m5stack-stopwatch-display-bringup/SKILL.md):
  StopWatch-specific `M5IOE1`, I2C, `CO5300` AMOLED, `M5Unified`, and LVGL setup.
- [Design a watch layout](.github/skills/design-stopwatch-layout/SKILL.md):
  circular and inner-ring clearances, overlap checks, font measurements, and QA.
- [Build, test, and flash](.github/skills/build-test-flash-stopwatch/SKILL.md):
  repeatable native QA, device build, upload, and physical acceptance checks.
- [Diagnose a black screen](.github/skills/diagnose-stopwatch-black-screen/SKILL.md):
  serial log capture, reset/exception interpretation, and recovery verification.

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

In the interactive simulator (and hardware):

- **A** (Left button): cycle mode (`CLOCK` → `CHRONO` Stopwatch → `SYSTEM` Diagnostics).
- **B** (Right button): cycle hourly forecast (`NOW` → `+3H` → `+6H` → `+12H`) in Clock/System, or Start/Pause in Chrono (long-press hold resets Chrono on hardware; press **R** in simulator).
- **Click / Touch** (or **L**): toggle Casio EL cyan backlight (5 s auto-off on device).
- **P**: capture `watch_face.bmp` in the working directory.
- **Esc**: quit the simulator.

When intentionally changing `src/ui/watch_face.cpp`, inspect the regenerated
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

Run native tests and visual QA before flashing. Replace `COM3` with the port
shown by `pio device list`. If upload cannot connect, hold the StopWatch power
button for ~2 seconds until the green LED lights, release, and retry upload.

### Configuration (`include/watch_config.h`)

Copy `include/watch_config.h.example` to the gitignored local
`include/watch_config.h`:

- `WATCH_WIFI_SSID` / `WATCH_WIFI_PASSWORD`: compiled locally into firmware
  (never committed). Left blank by default.
- `WATCH_LATITUDE` / `WATCH_LONGITUDE`: valid coordinates (`-90..90`,
  `-180..180`) enable Open-Meteo forecast polling every 15 minutes (with 60 s
  retry on transient failure). Default `999.0` disables forecast requests.
- `WATCH_TIMEZONE`: POSIX TZ rule (default `CET-1CEST,M3.5.0,M10.5.0/3`). When
  Wi-Fi synchronizes NTP, firmware updates the `RX8130` hardware RTC so offline
  clock operation persists while backup power holds.

### Display hardware notes

Before `M5.begin()`, `watch::hw::begin_display()` waits 100 ms for cold-start
stabilization, initializes internal I2C (`SDA 47`, `SCL 48`), probes `M5IOE1` at
its default address (`0x4F`) and `0x6F` for up to 20 attempts, and enables panel
pins `gpio4`, `gpio5`, and `gpio8`. LVGL uses exact `M5.Display` dimensions
(`468 × 468` on device) directly.

## Visual reference

The restrained LCD layout takes cues from the Casio F-91W digital watch: high-contrast
segmented digits, compact weekday/date strip, and technical bezel framing. It is
an original implementation rather than a reproduction of Casio artwork.
Reference: [Casio F-91W](https://en.wikipedia.org/wiki/Casio_F-91W).

# M5Stack StopWatch C152 Hardware & Optimization Playbook

Distilled from production builds and hardware benchmarks across **Casio F-91W Watch Face**, **Bear Watch**, **AMP Watch**, **PIXELPOCKET COLOUR**, official **`m5stack/M5StopWatch-UserDemo`** & **`m5stack/M5StopWatch-PowerDemo`**, and [**LVGL 9.6 Open Docs (`lvgl.io/docs/open`)**](https://lvgl.io/docs/open). See [STACK-REFERENCE.md](STACK-REFERENCE.md) for the complete C152 pinmap, I²C addresses, `16 MB` partition table, and upstream documentation links. Use these patterns whenever adding rich UI, radios, sensors, audio, persistence, or release packaging to a new StopWatch app.

---

## 1. C152 Peripheral Quick-Map

| Subsystem | Chip / Spec | Key Invariant |
| :--- | :--- | :--- |
| **MCU & Memory** | `ESP32-S3R8`, 16 MB QIO Flash, 8 MB OPI PSRAM | Keep `board_build.arduino.memory_type = qio_opi` and `board_build.partitions = default_16MB.csv`; keep `board_build.flash_mode = qio` while letting PlatformIO upload the bootloader in `dio`. |
| **Display** | `CO5300` round AMOLED (`468×468` drawable / `466` spec) | QSPI `CS=39, SCK=40, TE=38, D0..D3=41/42/46/45`; query `M5.Display.width()`/`height()` at runtime, keep pixels inside circular safe area (`r = 234`, inscribed square `330×330`), and align flushes to even `CO5300` coordinates (`TE=38` supports vsync). |
| **I/O Expander** | `M5IOE1` on internal I²C (`GPIO47`/`48`, `0x4F`/`0x6F`) | Initialize `m5::In_I2C` and set `G4` (touch reset), `G5` (OLED reset), `G8` (OLED power) HIGH **before** `M5.begin()`. Also drives haptic PWM and rear `2.54 mm` mux (`PYG1`). |
| **PMIC** | `M5PM1` (`0x6E`, charge state on `G2`) | Read battery % (**estimated** from M5PM1 battery voltage — no coulomb counter; use external current measurement for true mA/µA figures), battery mV, USB VBUS mV, and charge state via `M5.Power`; `m5stack/M5StopWatch-PowerDemo` measures `8.89 µA` in `L0` shutdown (`RX8130` backup powered), `20.49 µA` in `L1` standby (`BMI270` any-motion disabled; `37.56 µA` LP any-motion / `670.94 µA` full IMU), and `90.06 µA` @ 3.7 V in `L2` **ESP32-S3 Deep Sleep**. **Hardware safety:** early `v1.0` body stickers mislabeled a `5V IN` pin as `BAT` (fixed in `v1.0.1`). |
| **Touch** | `CST820B` (`TP_INT=13`, C152) / multitouch (C152-V11) | Reset via `M5IOE1` `G4`; prefer interrupt-driven / `>= 44 px` touch zones and direct glass shortcuts over tight I²C polling. |
| **Buttons & Expansion** | `BtnA` (`GPIO 2`), `BtnB` (`GPIO 1`), Power (`M5PM1`), `HY2.0-4P` Port A (`G10`/`G11`) + rear `2.54 mm 7P+6P` | `GPIO1`/`GPIO2` low-level wake sources in battery sleep. Use `M5UnitUnified` for external Grove I²C/UART units on Port A. |
| **IMU** | `BMI270` 6-axis accel/gyro (`0x68`) | Supports hardware step counting and any-motion wake (`37.56 µA` LP / `670.94 µA` full-feature in `L1` standby); rate-limit I²C reads alongside touch. |
| **Audio** | `ES8311` (`0x18`) + `AW8737A` amp + MEMS mic (`I2S: MCLK=18, BCLK=17, ASDOUT=16, LRCK=15, DSDIN=21`) | **ESP32-S3R8 has BLE only — NO Bluetooth Classic / A2DP**. Route playback/capture to the onboard codec (`M5.Speaker` / `M5.Mic`, switching half-duplex cleanly). |
| **RTC** | `RX8130CE` external RTC (`0x32`) | Store UTC in `M5.Rtc` (`gmtime_r`) paired with POSIX `TZ` (`setenv("TZ", ..., 1); tzset();`). Clear periodic/timer interrupt flags on resume so sleep wakes do not loop. |

---

## 2. LVGL 9.6 & M5GFX Performance Rules

> **Starter vs. Playbook scope:** The starter `display_esp32.cpp` ships with synchronous `M5.Display.pushImage()`. Adopt dual PSRAM buffers and `pushImageDMA()` below when scaling derived apps; benchmark figures (`49.3 FPS` running chrono, `-92.4%` draw time, `~250 KB` free DRAM) are from physical `ESP32-S3` derived builds (`STOPWATCH_BENCH=1`):

1. **60 Hz LVGL Refresh & Trimmed Formats**: Set `#define LV_DEF_REFR_PERIOD 16` in both ESP32 and native `lv_conf.h`. On ESP32 (`ESP_PLATFORM` / `ARDUINO`), disable unused `LV_DRAW_SW_SUPPORT_*` formats (keep `RGB565=1`, `A8=1`), saving `~63 KB` flash while leaving native SDL2 untrimmed.
2. **IRAM Hot Paths & Selective `-O2`**: Define `#define LV_ATTRIBUTE_CUSTOM_INCLUDE "lv_attr_esp32.h"` on ESP32 to place `lv_tick_inc`, `lv_timer_handler`, and `lv_display_flush_ready` in `IRAM_ATTR` (enabled by default in the boilerplate `lv_conf.h`), and annotate tight software rasterizers with `__attribute__((optimize("O2")))`.
3. **Dual OPI PSRAM Partial Buffers, Global Rounder Callback & `auto_display = true`**: Allocate two `468 × 48` `RGB565` buffers (`44,928 B` each via `lv_draw_buf_width_to_stride()`) in OPI PSRAM (`MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT`) and pass both to `lv_display_set_buffers(...)` (pairing cleanly with `M5.Display.pushImageDMA()`). Register an `LV_EVENT_INVALIDATE_AREA` callback via `lv_display_add_event_cb()` to globally align every dirty rect to even `CO5300` coordinates (`x1 &= ~1`, `y1 &= ~1`, `x2 |= 1`, `y2 |= 1`). Keep M5GFX's default `auto_display = true` — disabling it forces `Panel_AMOLED_Framebuffer::_range_mod` to QSPI-transmit the bounding-box union of disjoint dirty rects (nearly doubling flush peak time).
4. **LVGL 9.6 Native Features, Pre-Baked Caches & Burn-In-Safe AOD**: Check [`https://lvgl.io/docs/open`](https://lvgl.io/docs/open) before building custom UI primitives — prefer `lv_observer` / `lv_subject_t` for reactive state binding, `lv_scale` (`ROUND_INNER`/`ROUND_OUTER`) for circular ticks/gauges, `lv_group` for physical `BtnA`/`BtnB` focus navigation, `lv_anim_timeline` for choreographed transitions, and `LV_USE_SYSMON` / `LV_USE_PERF_MONITOR` during bench tuning. Pre-bake static bezels and digit sprite banks (`DigitSpriteCache`) in PSRAM at startup (`0` idle flushes), advance fixed-pool `ui_fx` animations from simulated frame time (`--ux-tour`), cascade circular menu text (`small font -> shrink -> ellipsis`), and keep AOD on pure `#000000` with subtle 1-minute pixel drift (**PIXELPOCKET COLOUR** pattern).

---

## 3. CPU Scaling, Zero-Lag Input & USB-Safe Sleep

1. **Keep CPU Floor at `80 MHz`**: Never downclock below `80 MHz` — `40 MHz` halves the APB bus clock and breaks M5GFX QSPI and internal I²C timing. Boost to **`240 MHz` before** rendering mode transitions so frames never rasterize at `80 MHz`.
2. **Zero-Lag Button Patterns**:
   - Configure fast debouncing (`setDebounceThresh(8)`, `setHoldThresh(380)`).
   - Avoid `wasSingleClicked()` / `wasDoubleClicked()` (which stall waiting `_msecHold` after release).
   - Use `wasPressed()` (`0 ms` lag) for instant mode cycling, Start/Pause, and alarm silencing; when short tap and hold share one button, fire the short action on `wasReleased() && !wasReleasedAfterHold()`.

```mermaid
flowchart LR
  Press["Btn B Pressed"] --> HoldCheck{"Held >= 1.6 s?"}
  HoldCheck -- "No (short press)" --> Rel["Released -> Reset elapsed timer to 00:00.0<br/>(keeps running or paused state)"]
  HoldCheck -- "Yes (setup-ap only)" --> AP["Toggle ephemeral WPA2 Watch Hotspot<br/>(no timer reset on release)"]
```

**Button gesture summary:** Button A starts or pauses immediately (`wasPressed()`); Button B resets on release (`< 1.6 s`), while holding Button B for `~1.6 s` on `setup-ap` toggles the Watch Hotspot without resetting elapsed time.
3. **USB-Safe Battery Light Sleep**:
   - **Never** enter `esp_light_sleep_start()` while USB VBUS is present (`vbus_mv >= 4000`), or ESP32-S3's internal USB-Serial/JTAG drops the host port. Use dim `#000000` burn-in-safe AOD at `80 MHz` on USB.
   - On battery, configure `gpio_wakeup_enable(GPIO_NUM_1/2, GPIO_INTR_LOW_LEVEL)` + `esp_sleep_enable_gpio_wakeup()` (and optional timer wakeup), call `M5.Display.sleep()`, run `esp_light_sleep_start()`, and always clean up wake sources and restore display brightness on return (`WakeCause::Rejected` if setup fails).

---

## 4. Compute, Radios, Audio (`ES8311`) & USB Serial Invariants

1. **BLE Budget (`NimBLE`) & Wireless (`ESP-NOW`)**: Keep Bluetooth/NimBLE disabled unless BLE is an explicit app requirement (`~82 KB` extra internal DRAM stays free without RF coexistence jitter). When BLE HID/GATT is needed, use Espressif's lean **NimBLE** stack rather than Bluedroid; for sub-10 ms watch-to-watch or local trigger packets without Wi-Fi STA power cost, use **ESP-NOW**.
2. **Core-0 Tasks, `ESP-DSP` & `ULP-RISC-V`**: Never block Core 1 (`loop()` / LVGL / buttons) with `WiFiClientSecure`, `HTTPClient`, or audio decoding. Run network/audio tasks on Core 0 (`stack = 8192–10240`), copy task args and free heap structs before `vTaskDelete(nullptr)`, cap decoded HTTP bodies (`16 KiB` or apply `ArduinoJson` `DeserializationOption::Filter`), accelerate FFT/EQ math with **ESP-DSP** (`PIE` SIMD), and use a lock-free `256 KiB` PSRAM ring buffer for streaming audio. Explore **ULP-RISC-V** for deep-sleep GPIO/sensor monitoring.
3. **Virtual Audio Channel Isolation & Mic Switching (`ES8311` + `AW8737A`)**: Register `M5.Speaker.setBufferReleaseCallback` strictly **before** any `M5.Speaker.tone()` or `playRaw()`. Keep streaming PCM on Channel `0` and UI chimes/tones on Channel `1`; **never** call global `M5.Speaker.stop()` while Channel `0` is streaming (use `M5.Speaker.stop(kUiChannel)`). `ES8311` shares I²S between `M5.Mic` and `M5.Speaker`, so finish/stop half-duplex recording cleanly before starting playback.
4. **Wi-Fi SoftAP & Duty-Cycled STA**: When running a captive portal, **always** run `WiFi.scanNetworks()` once *before* `WiFi.softAP()`, generate a per-session WPA2 passphrase + 32-char Setup Key (`X-Setup-Key` / `Authorization: Bearer`), and reject station-interface API requests (`403`). When streaming is inactive, duty-cycle STA bursts (e.g. 5-min SNTP/API sync -> `WiFi.disconnect(true, true)` / `WIFI_OFF`).
5. **HWCDC USB Serial Buffer Size**: Call `Serial.setRxBufferSize(1024)` and `Serial.setTxBufferSize(1024)` before `Serial.begin(115200)` so `@JSON` / `SW1 {...}` responses never clip on ESP32-S3's default `256`-byte TX ring buffer.

---

## 5. Storage, Crash Guard & Hardware Bench Workflow

1. **Layered Config & Secrets**: Ship committed `watch_config.h.example` and keep real credentials in gitignored `watch_config.h` (never printed or exported). Mask Wi-Fi passwords as `wifi_set: true/false` in status JSON and clear old passwords when SSID changes.
2. **3-Strike Safe Mode, Dual-Slot CRC NVS, `16 MB` Partitions & LogRing** *(Optional Production Patterns)*: Notice the starter firmware does not enable automatic Safe Mode, OTA rollback verification, or `spiffs` asset loading by default. When implementing persistent apps, track consecutive early crashes in a boot NVS namespace (`strikes`), pair dual `6.25 MB` OTA slots (`app0`/`app1`) with explicit rollback checks (`esp_ota_mark_app_valid_cancel_rollback`), store large `.ttf` fonts/Lottie/WAV in `3.375 MB` `spiffs` (`0xc90000`), and keep dual NVS save slots protected by `CRC-32` + an in-RAM `LogRing`.
3. **Hardware Benchmarking, Packaging & Web Flasher**:
   - Add an optional `-D STOPWATCH_BENCH=1` PlatformIO build environment (off in release) emitting `BENCH {...}` metrics and benchmark via `python tools/bench_hw.py --port COMx --out baseline.json --compare ...` (redacts `WPA2:`/`Setup key:` lines immediately, retains startup lines, handles `esptool v5` flags, and verifies correlated `SW1` replies).
   - Package flashable `*-firmware.bin` (app-only), `*-merged.bin` (Fresh Install — overwrites `0x9000–0xDFFF` NVS), `release-metadata.json`, and `SHA256SUMS.txt` via `python tools/release_package.py --version vX.Y.Z --all`. Browser flashing via `.github/workflows/pages.yml` requires explicit Fresh Install NVS-wipe acknowledgement; use `python tools/flash_update.py` (`project.py update`) for verified data-preserving OTA-slot updates.

## Screen guide review

If a control changes, compare the numbered guide with its firmware action. A simulator capture alone cannot confirm touch or button behavior on hardware.

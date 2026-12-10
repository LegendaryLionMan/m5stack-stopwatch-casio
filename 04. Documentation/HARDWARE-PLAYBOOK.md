# M5Stack StopWatch C152 Hardware & Optimization Playbook

Distilled from production builds and hardware benchmarks across **Casio F-91W Watch Face**, **Bear Watch**, **AMP Watch**, **PIXELPOCKET COLOUR**, and official **`m5stack/M5StopWatch-UserDemo`** & **`m5stack/M5StopWatch-PowerDemo`**. Use these patterns whenever adding rich UI, radios, sensors, audio, persistence, or release packaging to a new StopWatch app.

---

## 1. C152 Peripheral Quick-Map

| Subsystem | Chip / Spec | Key Invariant |
| :--- | :--- | :--- |
| **MCU & Memory** | `ESP32-S3R8`, 16 MB QIO Flash, 8 MB OPI PSRAM | Keep `board_build.arduino.memory_type = qio_opi` and `board_build.partitions = default_16MB.csv`; keep `board_build.flash_mode = qio` while letting PlatformIO upload the bootloader in `dio`. |
| **Display** | `CO5300` round AMOLED (`468×468` drawable / `466` spec) | Query `M5.Display.width()` / `height()` at runtime; use `RGB565` and keep pixels inside circular safe area (`r = 234`, inscribed square `330×330`). |
| **I/O Expander** | `M5IOE1` on internal I²C (`GPIO47`/`48`, `0x4F`/`0x6F`) | Initialize `m5::In_I2C` and set `G4` (touch reset), `G5` (OLED reset), `G8` (OLED power) HIGH **before** `M5.begin()`. Also drives haptic PWM. |
| **PMIC** | `M5PM1` (charge state on `G2`) | Read battery %, battery mV, USB VBUS mV, and charge state via `M5.Power`; `M5StopWatch-PowerDemo` measures `8.89 µA` in L0 shutdown and `20.49 µA` in L1 standby. |
| **Touch** | `CST820` (C152) / multitouch (C152-V11) | Reset via `M5IOE1` `G4`; prefer large `≥ 44 px` touch zones and direct glass shortcuts over slow button multi-clicks. |
| **Buttons** | Programmable `BtnA` (Left), `BtnB` (Right), Power | `GPIO1`/`GPIO2` low-level wake sources in battery light sleep. |
| **IMU** | `BMI270` 6-axis accel/gyro | Keep active during dim `#000000` AOD if supporting raise-to-wake or wrist-flick lap/scroll actions; rate-limit I²C reads alongside touch. |
| **Audio** | `ES8311` codec + `AW8737A` amp + onboard mic | **ESP32-S3R8 has BLE only — NO Bluetooth Classic / A2DP**. Route all playback to the onboard codec (`M5.Speaker`). |
| **RTC** | `RX8130` external RTC | Store UTC in `M5.Rtc` (`gmtime_r`) paired with POSIX `TZ` (`setenv("TZ", ..., 1); tzset();`) rather than trusting `getLocalTime()` alone across warm resets. |

---

## 2. LVGL 9.6 & M5GFX Performance Rules

Proven on physical `ESP32-S3` hardware via `tools/bench_hw.py` (`STOPWATCH_BENCH=1`, reaching **`49.3 FPS`** running chrono with **`-92.4%` draw time** and **`~250 KB`** free DRAM):

1. **60 Hz LVGL Refresh & Trimmed Formats**: Set `#define LV_DEF_REFR_PERIOD 16` in both ESP32 and native `lv_conf.h`. On ESP32 (`ESP_PLATFORM` / `ARDUINO`), disable unused `LV_DRAW_SW_SUPPORT_*` formats (keep `RGB565=1`, `A8=1`), saving `~63 KB` flash while leaving native SDL2 untrimmed.
2. **IRAM Hot Paths & Selective `-O2`**: Define `#define LV_ATTRIBUTE_CUSTOM_INCLUDE "lv_attr_esp32.h"` on ESP32 to place `lv_tick_inc`, `lv_timer_handler`, and `lv_display_flush_ready` in `IRAM_ATTR` (enabled by default in the boilerplate `lv_conf.h`), and annotate tight software rasterizers with `__attribute__((optimize("O2")))`.
3. **OPI PSRAM Dual Partial Buffers + `auto_display = true`**: Allocate `468 × 48` `RGB565` buffers (`44,928 B` each via `lv_draw_buf_width_to_stride()`) in OPI PSRAM (`MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT`). Keep M5GFX's default `auto_display = true` — disabling it forces `Panel_AMOLED_Framebuffer::_range_mod` to QSPI-transmit the bounding-box union of disjoint dirty rects (nearly doubling flush peak time).
4. **Pre-Baked Sprite Caches, Rim Arcs, Fixed-Pool FX & Burn-In-Safe AOD**: Pre-bake static bezels and digit sprite banks (`DigitSpriteCache`) in PSRAM at startup, gate unchanged frames (`compute_outer_ui_sig()` / `set_label_text_if_changed()` -> `0` idle flushes), and call `lv_obj_invalidate_area()` on **even `CO5300` coordinates** only for changed digits/bars. Use curved rim arcs for circular gauges, advance animations from fixed-pool effect layers (`ui_fx`) synced to simulated frame time (`--ux-tour` for pixel-exact QA), cascade circular menu text cleanly (`small font -> shrink -> ellipsis`), and keep Always-On Display (AOD) on pure `#000000` with subtle 1-minute pixel drift to prevent AMOLED burn-in (as proven in **PIXELPOCKET COLOUR**).

---

## 3. CPU Scaling, Zero-Lag Input & USB-Safe Sleep

1. **Keep CPU Floor at `80 MHz`**: Never downclock below `80 MHz` — `40 MHz` halves the APB bus clock and breaks M5GFX QSPI and internal I²C timing. Boost to **`240 MHz` before** rendering mode transitions so frames never rasterize at `80 MHz`.
2. **Zero-Lag Button Patterns**:
   - Configure fast debouncing (`setDebounceThresh(8)`, `setHoldThresh(380)`).
   - Avoid `wasSingleClicked()` / `wasDoubleClicked()` (which stall waiting `_msecHold` after release).
   - Use `wasPressed()` (`0 ms` lag) for instant mode cycling, Start/Pause, and alarm silencing; when short tap and hold share one button, fire the short action on `wasReleased() && !wasReleasedAfterHold()`.
3. **USB-Safe Battery Light Sleep**:
   - **Never** enter `esp_light_sleep_start()` while USB VBUS is present (`vbus_mv >= 4000`), or ESP32-S3's internal USB-Serial/JTAG drops the host port. Use dim `#000000` burn-in-safe AOD at `80 MHz` on USB.
   - On battery, configure `gpio_wakeup_enable(GPIO_NUM_1/2, GPIO_INTR_LOW_LEVEL)` + `esp_sleep_enable_gpio_wakeup()` (and optional timer wakeup), call `M5.Display.sleep()`, run `esp_light_sleep_start()`, and always clean up wake sources and restore display brightness on return (`WakeCause::Rejected` if setup fails).

---

## 4. Radios, Audio (`ES8311`) & USB Serial Invariants

1. **BLE Budget**: Keep Bluetooth/NimBLE disabled unless BLE is an explicit app requirement (`~82 KB` extra internal DRAM stays free without RF coexistence jitter).
2. **Core-0 Background Tasks for Wi-Fi / TLS / Audio**: Never block Core 1 (`loop()` / LVGL / buttons) with `WiFiClientSecure`, `HTTPClient`, or audio decoding. Run network/audio tasks on Core 0 (`stack = 8192–10240`), copy task args and free heap structs before `vTaskDelete(nullptr)`, cap decoded HTTP bodies (e.g. `16 KiB` for JSON feeds), and use a lock-free `256 KiB` PSRAM ring buffer for streaming audio.
3. **Virtual Audio Channel Isolation (AMP Watch)**: Register `M5.Speaker.setBufferReleaseCallback` strictly **before** any `M5.Speaker.tone()` or `playRaw()`. Keep streaming PCM on Channel `0` and UI chimes/tones on Channel `1`; **never** call global `M5.Speaker.stop()` while Channel `0` is streaming (use `M5.Speaker.stop(kUiChannel)`).
4. **Wi-Fi SoftAP & Duty-Cycled STA**: When running a captive portal, **always** run `WiFi.scanNetworks()` once *before* `WiFi.softAP()`, generate a per-session WPA2 passphrase + 32-char Setup Key (`X-Setup-Key` / `Authorization: Bearer`), and reject station-interface API requests (`403`). When streaming is inactive, duty-cycle STA bursts (e.g. 5-min SNTP/API sync -> `WiFi.disconnect(true, true)` / `WIFI_OFF`).
5. **HWCDC USB Serial Buffer Size**: Call `Serial.setRxBufferSize(1024)` and `Serial.setTxBufferSize(1024)` before `Serial.begin(115200)` so `@JSON` / `SW1 {...}` responses never clip on ESP32-S3's default `256`-byte TX ring buffer.

---

## 5. Storage, Crash Guard & Hardware Bench Workflow

1. **Layered Config & Secrets**: Ship committed `watch_config.h.example` and keep real credentials in gitignored `watch_config.h` (never printed or exported). Mask Wi-Fi passwords as `wifi_set: true/false` in status JSON and clear old passwords when SSID changes.
2. **3-Strike Safe Mode, Dual-Slot CRC NVS & LogRing**: Track consecutive early crashes in a boot NVS namespace (`strikes`); after 3 strikes within the stability window, boot into Safe Mode (disabling optional radios/heavy UI while keeping USB serial/portal recovery reachable) and inspect `esp_core_dump`. For stateful apps (like **PIXELPOCKET COLOUR**), keep dual NVS save slots protected by `CRC-32` + backup fallback across flashes, plus an in-RAM `24`-entry `LogRing` inspectable from the USB Web Serial companion.
3. **Hardware Benchmarking & Packaging**:
   - Add an optional `-D STOPWATCH_BENCH=1` PlatformIO build environment (off in release) emitting `BENCH {...}` metrics and benchmark via `python tools/bench_hw.py --port COMx --out baseline.json --compare ...` (automatically recovers from DTR/RTS download mode via `esptool watchdog_reset`).
   - Package flashable merged `.bin` images + `SHA256SUMS.txt` via `python tools/release_package.py --version vX.Y.Z --all`.

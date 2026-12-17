# M5Stack StopWatch C152 — Full-Stack Hardware & Docs Reference

Single curated portal for official documentation, exact C152 pin/bus mappings, LVGL 9.6 capabilities, ESP32-S3 SoC features, serialization, and browser flashing tools. Consult these upstream docs before designing new UI patterns, adding peripherals, or writing custom hardware workarounds.

---

## 1. Official Documentation Portal

| Layer | Official Docs & Repo | When to Read |
| :--- | :--- | :--- |
| **StopWatch C152 Hardware** | [M5Stack StopWatch Manual](https://docs.m5stack.com/en/core/StopWatch) · [M5StopWatch-UserDemo](https://github.com/m5stack/M5StopWatch-UserDemo) · [M5StopWatch-PowerDemo](https://github.com/m5stack/M5StopWatch-PowerDemo) | Pinout, download mode, `v1.0` vs `v1.0.1` hardware diffs, factory bring-up, `L0`/`L1`/`L2`/`L3A` currents. |
| **M5Stack Libraries (`0.3.0`)** | [M5Unified Docs & Source](https://github.com/m5stack/M5Unified) · [M5GFX Docs & Source](https://github.com/m5stack/M5GFX) · [M5PM1](https://github.com/m5stack/M5PM1) · [M5IOE1](https://github.com/m5stack/M5IOE1) · [M5UnitUnified](https://github.com/m5stack/M5UnitUnified) | `M5.Display.pushImageDMA()`, `M5.Touch`, `M5.Power`, `M5.Rtc` (`RX8130`), `M5.Imu` (`BMI270`), `M5.Speaker`/`M5.Mic`, Grove units. |
| **LVGL `9.6.0` UI Engine** | **[LVGL Open Docs (`lvgl.io/docs/open`)](https://lvgl.io/docs/open)** · [lvgl/lvgl](https://github.com/lvgl/lvgl) | `LV_EVENT_INVALIDATE_AREA`, partial buffers, `lv_observer`, `lv_scale`, `lv_group`, `lv_anim_timeline`, `TinyTTF`, `ThorVG`/`lv_lottie`, `LV_USE_SYSMON`. |
| **ESP32-S3 Silicon & IDF** | [ESP32-S3 Datasheet (PDF)](https://www.espressif.com/sites/default/files/documentation/esp32-s3_datasheet_en.pdf) · [TRM (PDF)](https://www.espressif.com/sites/default/files/documentation/esp32-s3_technical_reference_manual_en.pdf) · [ESP-IDF S3 Guide](https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/index.html) | Memory map, QIO/OPI timing, light/deep sleep wakeups, HWCDC USB-Serial/JTAG, OPI PSRAM, PIE SIMD, core dumps. |
| **ESP-DSP, ULP, NimBLE, ESP-NOW** | [ESP-DSP](https://docs.espressif.com/projects/esp-dsp/en/latest/) · [ULP-RISC-V](https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/api-reference/system/ulp.html) · [NimBLE](https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/api-reference/bluetooth/nimble/index.html) · [ESP-NOW](https://docs.espressif.com/projects/esp-now/en/latest/esp32/index.html) | Hardware FFT/EQ SIMD, ultra-low-power sensor polling, lightweight BLE 5.0 HID/GATT, sub-10 ms P2P watch messaging. |
| **Serialization (`7.4.3`)** | [ArduinoJson v7 Docs](https://arduinojson.org/) | Dynamic `JsonDocument`, `DeserializationOption::Filter`, `NestingLimit`, Assistant code generator. |
| **Flashing & Browser Tools** | [ESP Web Tools](https://esphome.github.io/esp-web-tools/) · [esptool](https://github.com/espressif/esptool) | One-click browser Web Serial flashing (`manifest.json` + `*-merged.bin` at offset `0`) and `esptool v5` CLI recovery. |

---

## 2. StopWatch C152 Hardware Pinmap & Bus Architecture

- **MCU & Memory**: `ESP32-S3R8` (`240 MHz` dual-core Xtensa LX7 + PIE SIMD + ULP-RISC-V), `40 MHz` crystal, `16 MB` QIO Flash, `8 MB` OPI PSRAM, native USB-Serial/JTAG (`VID_303A:PID_1001`), `450 mAh` LiPo.
- **Download Mode Recovery**: Hold the power button ~2 s until the internal green indicator LED lights up, then release (or use `esptool v5 --before default-reset --after no-reset` and `--before no-reset --after watchdog-reset`).
- **Critical Hardware Revision Safety (`v1.0` vs `v1.0.1`)**: On early `v1.0` body stickers, a pin labeled `BAT` is actually `5V IN` external power input — **never** connect a raw LiPo battery directly to that pin. Fixed to `*BAT` / `BAT` on `v1.0.1`.

### Display, Audio, Buttons & Touch GPIO Map

| Subsystem | Signal / Pin | ESP32-S3 GPIO / Route | Notes |
| :--- | :--- | :--- | :--- |
| **CO5300 AMOLED (`466` spec / `468×468` drawable)** | `CS`, `SCK`, `TE`, `D0..D3` | `CS=39`, `SCK=40`, `TE=38`, `D0=41`, `D1=42`, `D2=46`, `D3=45` | `PYG5` (`M5IOE1 G5`) resets panel; `G8` enables OLED rail. `TE` (`GPIO 38`) exposes vertical tearing sync. |
| **CST820B Touch** | `SDA`, `SCL`, `TP_INT` | `SDA=47`, `SCL=48`, `TP_INT=13` | `PYG4` (`M5IOE1 G4`) resets touch. Poll/wake via `TP_INT` instead of tight I²C polling. |
| **I²S Audio (`ES8311` + `AW8737A` + MEMS Mic)** | `MCLK`, `BCLK`, `ASDOUT`, `LRCK`, `DSDIN` | `18`, `17`, `16`, `15`, `21` | Drives 1318 `8Ω 1W` cavity speaker + MEMS mic; audio power (`PYB_AU_EN`) & amp routed via `M5IOE1`. Half-duplex switch between `M5.Mic` & `M5.Speaker`. |
| **Physical Buttons** | `Key A (Yellow)`, `Key B (Blue)`, `Power` | `Key A=GPIO 2`, `Key B=GPIO 1`, `Power=M5PM1` | `GPIO 1` & `GPIO 2` support low-level wake from battery light sleep (`gpio_wakeup_enable`). |
| **Grove Port A (`HY2.0-4P`) & Rear Bus** | `PORT.A`, `2.54 mm 7P+6P` | `G10`/`G11` on Grove A (`5V`, `GND`); rear pins via `M5IOE1` `PYG1` mux | Use `M5UnitUnified` for external I²C/UART sensors on Port A. |

### Internal I²C Bus (`SDA = GPIO 47`, `SCL = GPIO 48`) Address Map

```mermaid
flowchart LR
  Boot["Reset / Cold Boot"] --> I2C["m5::In_I2C begin (GPIO 47/48)"]
  I2C --> Exp["M5IOE1 (0x4F): Set G4=touch rst, G5=OLED rst, G8=OLED en HIGH"]
  Exp --> M5["M5.begin() -> Probe M5PM1 (0x6E), CO5300 AMOLED, CST820B, BMI270, ES8311, RX8130CE"]
  M5 --> Ready["Emit StopWatch ready (panel width/height & PSRAM)"]
```

**Boot sequence summary:** Start internal `I²C` (`GPIO 47`/`48`), assert `M5IOE1` (`0x4F`) outputs `G4`, `G5`, and `G8` HIGH before calling `M5.begin()`, then initialize peripherals and print `StopWatch ready` with detected geometry and PSRAM.

| 7-bit Address | Device | Role |
| :--- | :--- | :--- |
| **`0x18`** | `ES8311` | Ultra-low-power mono audio codec (DAC speaker + ADC MEMS mic). |
| **`0x32`** | `RX8130CE` | Precision external RTC with calendar alarms & periodic timer wake interrupts. |
| **`0x4F`** *(alt `0x6F`)* | `M5IOE1` | Custom I/O expander (`PYG1..10`), panel/touch/audio power sequencing, haptic vibration motor PWM, muxing. |
| **`0x68`** | `BMI270` | 6-axis IMU (accelerometer/gyro, hardware step counter, raise-to-wake, any-motion interrupt). |
| **`0x6E`** | `M5PM1` | Multi-level PMIC (charging, VBUS/VBAT ADC, independent non-cascaded power rails). |

### M5PM1 Non-Cascaded Power States (`450 mAh` Battery, `m5stack/M5StopWatch-PowerDemo`)

> **Starter vs. PowerDemo scope:** The starter `m5stack-stopwatch` / `power` firmware remains active (`45.69 mA` @ 3.7 V in PowerDemo normal 1 Hz AMOLED mode) and does **not** automatically enter deep/light sleep or `L0`/`L1` standby; the rails and sleep transitions below are hardware capabilities documented for derived apps.

| Level | State | Measured Current (`PowerDemo` @ 3.7 V / 4.2 V) | Active Rails & Wake Sources |
| :--- | :--- | :--- | :--- |
| **`L0`** | Shutdown / Off | `8.89 µA` / `9.08 µA` | `M5PM1` `L0` shutdown with `RX8130CE` backup domain powered; physical button wake. |
| **`L1`** | Standby (`BMI270` + `RX8130`) | `20.49 µA` / `20.67 µA` *(any-motion off)*<br>`37.56 µA` *(LP any-motion)* · `670.94 µA` *(full IMU)* | `M5PM1` `L1` standby powers `BMI270` + `RX8130CE`; wakes via RTC alarm/timer (`20.44 µA`) or IMU any-motion interrupt. |
| **`L2`** | ESP32-S3 Deep Sleep | `90.06 µA` / `51.65 µA` *(BMI270 suspended)*<br>`73.91 µA` *(LP IMU)* · `57.06 µA` *(RTC alarm)* | `ESP32-S3` in **Deep Sleep** with `M5PM1` `L2` configuration + I²C idle sleep; GPIO/RTC/IMU wake. *(Light Sleep with RAM retention is a higher-current ESP32 sleep mode — never enter while USB VBUS is attached.)* |
| **Active** | Normal / Display Load | `45.69 mA` *(50% AMOLED, 1 Hz)*<br>`154.45 mA` *(100% static white frame)* | `ESP32-S3` running at `80–240 MHz`; turn off unused peripheral load switches via `M5PM1`/`M5IOE1`. |

### `16 MB` Flash Partition Layout (`default_16MB.csv`)

| Name | Type / Subtype | Offset | Size | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **`nvs`** | `data` / `nvs` | `0x009000` | `20 KB` (`0x5000`) | Versioned settings, dual-slot CRC saves, 3-strike Safe Mode counters. |
| **`otadata`** | `data` / `ota` | `0x00e000` | `8 KB` (`0x2000`) | Active OTA slot tracking (`app0` / `app1` rollback). |
| **`app0` / `app1`** | `app` / `ota_0`, `ota_1` | `0x010000` / `0x650000` | `6.25 MB` each | Dual firmware slots enabling safe Wi-Fi/BLE OTA updates with automatic rollback. |
| **`spiffs`** | `data` / `spiffs` | `0xc90000` | `3.375 MB` (`0x360000`) | Large UI assets (`.ttf` fonts for TinyTTF, Lottie JSON, WAV clips) kept out of firmware `.bin`. |
| **`coredump`** | `data` / `coredump` | `0xff0000` | `64 KB` (`0x010000`) | Persistent ESP-IDF crash dump inspected via `esp_core_dump` after Safe Mode recovery. |

---

## 3. Maximizing Each Software Layer

### A. LVGL `9.6.0` Capabilities ([`lvgl.io/docs/open`](https://lvgl.io/docs/open))
> **Starter vs. Optional Playbook Patterns:** The starter `m5stack-stopwatch-lvgl` firmware uses single PSRAM partial buffer + blocking `M5.Display.pushImage()` in `display_esp32.cpp` without `LV_EVENT_INVALIDATE_AREA` or OTA rollback/Safe Mode/sleep hooks active out of the box. Adopt the advanced patterns below when scaling derived apps.

1. **Global CO5300 Alignment via `LV_EVENT_INVALIDATE_AREA`**: Register a rounder event callback on `lv_display_t` (`x1 &= ~1`, `y1 &= ~1`, `x2 |= 1`, `y2 |= 1`, clamped to screen bounds) instead of hand-rounding every widget invalidation call.
2. **Dual PSRAM Partial Buffers + Optional DMA (`pushImageDMA`)**: Optionally allocate two `468 × 48` `RGB565` OPI PSRAM buffers (`lv_display_set_buffers(..., buf_a, buf_b, bytes, LV_DISPLAY_RENDER_MODE_PARTIAL)`) so LVGL rasterizes into the next buffer while `M5.Display.pushImageDMA()` flushes the previous dirty rect (starter `display_esp32.cpp` defaults to synchronous `pushImage()`).
3. **Reactive State with `lv_observer` / `lv_subject_t`**: Bind portable watch state directly to UI widgets (`lv_subject_add_observer_obj` / `lv_label_bind_text`) so widgets update cleanly only when values change.
4. **Native Round Widgets & Physical Controls**: Use `lv_scale` (`LV_SCALE_MODE_ROUND_INNER` / `ROUND_OUTER`) for circular ticks and gauges, `lv_group` to steer focus/edit actions from `BtnA`/`BtnB` alongside touch, and `lv_anim_timeline` for coordinated transitions.
5. **Rich Typography & Vector Assets**: Store `.ttf` fonts (`TinyTTF`) or `lv_lottie` JSON (`ThorVG` — requires `ARGB8888` layer buffer) in the `3.375 MB` `spiffs`/`LittleFS` partition rather than bloating flash code.
6. **Live Diagnostics**: Temporarily enable `LV_USE_SYSMON = 1` + `LV_USE_PERF_MONITOR` / `LV_USE_MEM_MONITOR` during `STOPWATCH_BENCH=1` profiling (kept off in release).

### B. ESP32-S3 Compute, Connectivity & Storage
- **ESP-DSP + PIE SIMD**: Accelerate FFT spectrum bars (`ampwatch`-style visualizers), audio filters, and matrix math using vector instructions on Xtensa LX7.
- **ULP-RISC-V**: Offload ultra-low-power wake checks in `C` when building multi-day sensor loggers.
- **NimBLE (`BLE 5.0 LE`) & `ESP-NOW`**: Prefer NimBLE over Bluedroid whenever BLE GATT/HID is needed (and keep it off otherwise to preserve `~82 KB` internal DRAM). Use connectionless `ESP-NOW` for sub-10 ms watch-to-watch or local trigger remotes without Wi-Fi STA overhead.
- **ArduinoJson v7 (`7.4.3`)**: Use `DeserializationOption::Filter` when parsing large weather/REST responses to drop unwanted JSON keys during streaming parse, and enforce `DeserializationOption::NestingLimit`.
- **Browser Flashing (`ESP Web Tools`)**: `tools/build_pages_hub.py` automatically wires `*-merged.bin` GitHub Release assets into a same-origin GitHub Pages `<esp-web-install-button manifest="manifest.json">` card (Chrome/Edge Web Serial over HTTPS).

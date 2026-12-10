---
name: stopwatch-power-aod
description: Implement M5Stack StopWatch CO5300 AMOLED Always-On Display, M5PM1 power telemetry, adaptive ESP32-S3 CPU scaling, and USB-safe light sleep wakeup.
---

# StopWatch Power, AMOLED AOD & Sleep

Use this skill whenever adding power monitoring, Always-On Display (AOD), display blanking, or ESP32-S3 light sleep to an M5Stack StopWatch firmware project.

## 1. PMIC Telemetry (`M5PM1` via `M5.Power`)

`board_M5StopWatch` uses the `M5PM1` PMIC on internal I2C (`GPIO 47/48`):

- `M5.Power.getBatteryLevel()` -> `0..100` (`-1` if invalid/unavailable)
- `M5.Power.getBatteryVoltage()` -> millivolts (`int16_t`, typical `3300..4200`)
- `M5.Power.getVBUSVoltage()` -> USB VBUS millivolts (`int16_t`; `>= 4000` when USB-C plugged in)
- `M5.Power.isCharging()` -> `bool` charging state

Throttle PMIC I2C polling to ~1 Hz (`1000 ms`) so I2C bus bandwidth stays clear for the IMU and touch controller.

## 2. Two-Stage AMOLED Sleep Pipeline (AOD -> Display Off / Light Sleep)

1. **Stage 1 — Ultra-Low-OPR AOD (`aod_timeout_s`, e.g. 25 s)**:
   - Hide all decorative arcs, chrome frames, wings, and status badges so the screen is `>= 92%` pure `#000000` black (AMOLED pixels consume nearly zero current when black).
   - Render only dim cyan/ice-gray `HH:MM` (+ optional thin battery bar) with a 2–3 px periodic X/Y offset (`minute % 3`, `minute % 2`) to prevent static phosphor/OLED burn-in.
   - Lower panel brightness (`M5.Display.setBrightness(28)`).
   - Drop CPU frequency (`setCpuFrequencyMhz(80)`).
   - Touch screen, `BtnA`, `BtnB`, or `BMI270` wrist tilt immediately exits AOD and restores `base_brightness` + `240 MHz`.

2. **Stage 2 — Panel Sleep & ESP32-S3 Light Sleep (`sleep_timeout_s`, Battery Only)**:
   - **CRITICAL USB RULE**: Never enter `esp_light_sleep_start()` while USB VBUS is present (`vbus_mv >= 4000`). Light sleep suspends ESP32-S3's internal USB-Serial/JTAG peripheral and drops host COM ports (`COM3` / Web Serial). Stay in Stage-1 AOD while USB-powered.
   - On battery only (and when Stopwatch/Timer/Portal/EL are inactive):
     - Call `stop_all_feedback()` and `M5.Display.sleep()` (sends CO5300 SLPIN `0x10`).
     - Arm **digital GPIO wakeup** (`#include <driver/gpio.h>`, `<esp_sleep.h>`):
       - `BtnA` = `GPIO_NUM_2` (active-LOW)
       - `BtnB` = `GPIO_NUM_1` (active-LOW)
       ```cpp
       gpio_wakeup_enable(GPIO_NUM_1, GPIO_INTR_LOW_LEVEL);
       gpio_wakeup_enable(GPIO_NUM_2, GPIO_INTR_LOW_LEVEL);
       esp_sleep_enable_gpio_wakeup();
       esp_light_sleep_start();
       esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_GPIO);
       gpio_wakeup_disable(GPIO_NUM_1);
       gpio_wakeup_disable(GPIO_NUM_2);
       ```
     - Check every `esp_err_t` returned by `gpio_wakeup_enable`, `esp_sleep_enable_gpio_wakeup`, `esp_sleep_enable_timer_wakeup`, and `esp_light_sleep_start()`. If an armed alarm's timer cannot be installed or sleep is rejected, clean up wake sources, restore the display, and return `WakeCause::Rejected` so the watch stays awake and preserves alarm handling. Report `WakeCause::Button` only when `esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_GPIO`.
     - Prefer `gpio_wakeup_enable` + `esp_sleep_enable_gpio_wakeup()` over `EXT1` for light sleep because it keeps `GPIO1/GPIO2` in normal digital IOMUX mode so `M5.BtnA` and `M5.BtnB` work immediately on resume. (Note: `M5.Power.lightSleep()` leaves `wakeupPin = 255` on StopWatch, so configure ESP-IDF wakeup explicitly.)
     - After `esp_light_sleep_start()` returns, call `M5.Display.wakeup()`, reset `lv_tick_inc` and loop pacing baselines (`millis()`), flush `M5.update()`, refresh RTC + PMIC state, and redraw LVGL immediately.

## 3. Adaptive CPU Frequency Scaling & Loop Pacing

- Scale CPU to `240 MHz` only during active bursts: stopwatch/timer ticking, Wi-Fi HTTP requests, active web portal, or within 4 s of user input (boost **before** UI redraw on button/touch events).
- Scale CPU to `80 MHz` during idle clock or AOD (`setCpuFrequencyMhz(80)`). Keep the floor at `80 MHz` (never `40 MHz`, which drops the ESP32-S3 APB clock below 80 MHz and breaks M5GFX QSPI / internal I2C timing).
- Keep `delay(1)` while active or running Chrono/Timer for 1 ms button polling, and yield adaptively using `lv_timer_handler()`'s return interval when resting (`2..10 ms` idle clock, `2..20 ms` AOD).

## 4. Radio Duty Cycling & SNTP Time Sync

- **Bluetooth OFF by Default**: Unless your app explicitly requires BLE peripherals, omit BLE/NimBLE initialization cleanly. Keeping BLE off recovers ~80 KB internal SRAM (`~250 KB` free DRAM idle) and eliminates radio coexistence latency.
- **Core-0 Non-Blocking 5-Minute Wi-Fi Bursts (`WIFI_STA -> Sync -> WIFI_OFF`)**:
  - Trigger Wi-Fi connection bursts on boot, after network config changes, and on a 5-minute interval (`kWifiSyncIntervalMs = 300000`) rather than keeping `Wi-Fi` connected continuously.
  - Pin `WiFiClientSecure` / `HTTPClient` HTTPS fetches to a **Core 0** FreeRTOS task (`xTaskCreatePinnedToCore(..., 0)`, stack `8192`) using a bounded stream (`16 KiB` cap on decoded body bytes including chunked/unknown-length responses) and synchronize result publication with a spinlock/mutex so TLS handshakes never freeze Core 1 or race across cores.
  - Call `setenv("TZ", tz, 1); tzset();` at boot, right after `M5.begin()` (`setSystemTimeFromRtc()`), and whenever `timezone` changes; store UTC (`gmtime_r`) into `M5.Rtc` and require `sntp_packet_received` / `sntp_get_sync_status() == SNTP_SYNC_STATUS_COMPLETED` (with a `~5 s` timeout fallback) before calling `WiFi.disconnect(true, true)` / `WiFi.mode(WIFI_OFF)`. **Pitfall**: Never treat `getLocalTime() >= 2020` alone as proof of NTP completion—warm resets preserve stale POSIX epochs and would sleep Wi-Fi before SNTP arrives.

---
name: stopwatch-provisioning-nvs
description: Persist M5Stack StopWatch settings in NVS Preferences, guard against boot loops with esp_core_dump and safe mode, and serve Web Serial + SoftAP/Wi-Fi configuration portals.
---

# StopWatch Provisioning, NVS Config & Crash Recovery

Use this skill to make any StopWatch project user-configurable without hardcoding secrets, resilient to crashes, and inspectable over USB and Wi-Fi.

## 1. Layered Configuration (`watch_config.h` -> NVS `Preferences`)

- Compile-time fallback lives in gitignored `include/watch_config.h` (copied from `include/watch_config.h.example`).
- Runtime overrides live in ESP32 NVS namespace `"casio_cfg"` via `<Preferences.h>`:
  - Store `city`, `lat`, `lon`, `tz`, `ssid`, `pass`, `haptic`, `spk`, `chime`, `tilt`, `aod_s`, `sleep_s`, `preset`, `el_s`.
  - Use a sentinel key `"init"` (`bool`): only override compile defaults when `init == true`.
  - Export config via `format_watch_config_json(..., mask_password = true)` which **never prints plaintext `wifi_password`** — emit `"wifi_set": true/false` instead, and keep the existing password if an incoming JSON patch omits `pass` or sends `""`.
  - Expose `"reset_config"` to clear `"casio_cfg"` cleanly back to factory/compile defaults.

## 2. Boot-Strike Crash Guard & Flash Core Dump Inspection

- Partition table `default_16MB.csv` includes `coredump (0xFF0000, 64 KB)` with `CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH=1`.
- Early in `setup()` (`begin_storage(esp_reset_reason())`):
  - Check `esp_core_dump_image_check()` and call `esp_core_dump_get_summary(&summary)` to extract `exc_task` and `exc_pc`.
  - Track consecutive crash resets (`ESP_RST_PANIC`, `ESP_RST_INT_WDT`, `ESP_RST_TASK_WDT`, `ESP_RST_WDT`) in NVS namespace `"casio_boot"`.
  - Cold `ESP_RST_POWERON` clears strikes; otherwise `mark_boot_healthy()` clears strikes once `loop()` stays stable for `>= 10 s`.
  - If `strikes >= 3`, enter **Safe Mode**: skip Wi-Fi, BLE, and portal bring-up, display a `[SAFE MODE]` banner + diagnostics/coredump status on screen, and expose `erase_coredump` once resolved.

## 3. Dual Provisioning Channel (USB Web Serial + HTTP/SoftAP Portal)

1. **Always-On USB Serial JSON (`115200 baud`)**:
   - Parse non-blocking `\n`-terminated JSON lines starting with `{`: `ping`, `get_status`, `get_config`, `set_config`, `get_logs`, `action`.
   - Prefix replies with `@JSON:{...}\n` so regular human/diagnostic logs (`[casio] ...`) never break Web Serial parsers in Chromium browsers.

2. **On-Demand SoftAP Captive Portal + LAN HTTP REST API**:
   - Toggleable from System -> Portal (or USB command) so battery isn't wasted keeping an idle AP running.
   - **Critical ESP32 Wi-Fi Trap**: Never call `WiFi.scanNetworks()` while SoftAP is running (causes beacon loss & station disconnects). Run a single short scan *before* enabling SoftAP and cache top APs for `/api/scan`.
   - Serve `WebServer(80)` + `DNSServer(53)` (redirecting unknown hosts to `http://192.168.4.1/` in AP mode), a self-contained mobile web page at `/`, and CORS-enabled JSON endpoints `/api/status`, `/api/config`, `/api/logs`, `/api/action`.

## 4. RAM Log Ring & Telemetry

- Keep a fixed 24-line RAM `LogRing` (`kLogRingCapacity = 24`, `44 bytes/line`, zero heap fragmentation) mirrored to both the watch LCD (`System` Logs subpage) and `/api/logs` + USB `get_logs`.
- Log `[casio]` every 5 s with `dram`, `psram`, task `hwm`, `cpu` MHz, `bat` mV/charging, `vbus` mV, `steps`, `wifi`, and `aod`.

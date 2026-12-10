---
name: stopwatch-provisioning-nvs
description: Persist M5Stack StopWatch settings in NVS Preferences, guard against boot loops with esp_core_dump and safe mode, and serve Web Serial + SoftAP/Wi-Fi configuration portals.
---

# StopWatch Provisioning, NVS Config & Crash Recovery

Use this skill to make any StopWatch project user-configurable without hardcoding secrets, resilient to crashes, and inspectable over USB and Wi-Fi.

## 1. Layered Configuration (`watch_config.h` -> NVS `Preferences`)

- Compile-time fallback lives in gitignored `include/watch_config.h` (copied from `include/watch_config.h.example`).
- Runtime overrides live in ESP32 NVS namespace `"casio_cfg"` via `<Preferences.h>`:
  - Store `init`, `city`, `lat`, `lon`, `tz`, `ssid`, `pass`, `haptic`, `spk`, `chime`, `tilt`, `aod_s`, `sleep_s`, `preset`, `el_s` (`2..30` s), `alarm_en`, `alarm_h`, `alarm_m`, `quiet_h`, `retro`.
  - Validate and persist changes atomically before mutating live config or returning success (`save_watch_config` verifies every `Preferences` write and `reset_watch_config_defaults` verifies `clear()`).
  - Preserve valid UTF-8 `ssid` bytes (up to 32 bytes) and reject unsupported/invalid credential input with explicit errors; export config via `format_watch_config_json(..., mask_password = true)` which emits `"wifi_set": true/false` without plaintext `wifi_password`, retains existing password only for the same SSID (unless `clear_pass`/`wifi_open` is set), clears password on SSID change (supporting open networks), and clears stale station state when `ssid` is empty.
  - Expose `"reset_config"` to clear `"casio_cfg"` cleanly back to factory/compile defaults.

## 2. Boot-Strike Crash Guard & Flash Core Dump Inspection

- Partition table `default_16MB.csv` includes `coredump (0xFF0000, 64 KB)` with `CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH=1`.
- Early in `setup()` (`begin_storage(esp_reset_reason())`):
  - Check `esp_core_dump_image_check()` first and call `esp_core_dump_get_summary(&summary)` to extract `exc_task` and `exc_pc`.
  - Track consecutive crash resets (`ESP_RST_PANIC`, `ESP_RST_INT_WDT`, `ESP_RST_TASK_WDT`, `ESP_RST_WDT`) and RTC format state (`rtc_utc` flag migrating legacy local-time `M5.Rtc` values once to UTC) in NVS namespace `"casio_boot"` so upgrades and config resets preserve clock time.
  - Cold `ESP_RST_POWERON` / `ESP_RST_EXT` clears strikes **only when no core dump remains in flash**; otherwise `mark_boot_healthy()` clears strikes once `loop()` stays stable for `>= 10 s`.
  - If `strikes >= 3`, enter **Safe Mode**: skip Wi-Fi, BLE, and portal bring-up, display a `[SAFE MODE]` banner + diagnostics/coredump status on screen, and expose `erase_coredump` once resolved.

## 3. Dual Provisioning Channel (USB Web Serial + HTTP/SoftAP Portal)

1. **Always-On USB Serial JSON (`115200 baud`)**:
   - Parse non-blocking `\n`-terminated JSON lines starting with `{`: `ping`, `get_status`, `get_config`, `set_config`, `get_logs`, `action` (preserving action arrival order and multiplicity via fixed FIFO queue).
   - Echo optional `"id"` field in `@JSON:{...}\n` replies so Web Serial callers correlate responses without timeout bleed, while staying compatible with clients omitting `"id"`.

2. **On-Demand WPA2 SoftAP Captive Portal (`http://192.168.4.1`)**:
   - Toggleable from `System -> PORT 3/3` (or USB command) so battery isn't wasted keeping an idle AP running, and closing the portal reconciles the station radio with the 5-minute duty-cycle policy.
   - **Critical ESP32 Wi-Fi Trap**: Never call `WiFi.scanNetworks()` while SoftAP is running (causes beacon loss & station disconnects). Run a single short scan *before* enabling SoftAP and cache top APs for `/api/scan`.
   - Protect SoftAP with a fresh per-session WPA2 passphrase and protect all `/api/*` reads and mutations with a per-session Setup Key (`X-Setup-Token` or `Authorization: Bearer`) shown on `System` Page 3 (`PORT 3/3`), enforcing SoftAP-only interface checks (`403` on station interface), single handler registration, DOM-safe text/value rendering (`createElement` + `textContent`), and `s_active_ctx = nullptr` cleanup after `handleClient()`.

## 4. RAM Log Ring & Telemetry

- Keep a spinlock-synchronized 24-line RAM `LogRing` (`kLogRingCapacity = 24`, `kLogLineBytes = 64` bytes/line, zero heap fragmentation) served in full to `/api/logs` + USB `get_logs`, and copied as a shorter 5-line × 44-byte slice (`State::log_lines[5][44]`) for the watch LCD (`System` Page 2).
- Log `[casio]` every 5 s with `up`, `dram`, `psram`, task `hwm`, `cpu` MHz, `bat` %/mV/charging, `vbus` mV, `steps`, `wifi`, and `aod`.

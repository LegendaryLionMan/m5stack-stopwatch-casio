---
name: stopwatch-storage-safemode
description: Implement versioned NVS Preferences persistence, gitignored watch_config.h secret layering, 3-strike Safe Mode crash recovery, core-dump inspection, and HWCDC serial/SoftAP safety on M5Stack StopWatch C152.
---

# StopWatch Persistence, Secret Layering & Crash Recovery

Follow [Playbook Sections 4 & 5](../../../04.%20Documentation/HARDWARE-PLAYBOOK.md#5-storage-crash-guard--hardware-bench-workflow) and [SECURITY.md](../../../SECURITY.md).

1. **Layered Configuration & Secret Safety**:
   - Commit a sanitized `watch_config.h.example` and keep real Wi-Fi/API credentials strictly in gitignored `watch_config.h` (`tools/security_audit.py` blocks tracked secret files).
   - Store user overrides in NVS (`Preferences`) with an explicit schema `init`/version key so firmware upgrades migrate legacy values cleanly without losing settings.
   - Always mask credentials in USB/HTTP status payloads (`wifi_set` / `has_pass: true/false`), retain passwords per exact SSID only (never copy across SSIDs), and keep SoftAP setup keys ephemeral in RAM only.
2. **3-Strike Safe Mode, Dual-Slot CRC NVS & LogRing**:
   - Maintain a boot-strike counter in a dedicated NVS namespace (`strikes`); increment on boot and clear once the main loop stays stable (e.g., 10 s). After 3 consecutive crash boots, enter **Safe Mode** (skip optional Wi-Fi/audio/heavy assets and expose USB serial + SoftAP recovery). Inspect `esp_core_dump` summaries during diagnostics.
   - For rich app state, store dual NVS save slots protected with `CRC-32` and backup recovery across firmware updates, paired with a `24`-entry in-RAM `LogRing` readable over USB Web Serial.
3. **HWCDC USB Serial & SoftAP Ordering**:
   - Call `Serial.setRxBufferSize(2048)` and `Serial.setTxBufferSize(2048)` before `Serial.begin(115200)` so multi-Wi-Fi JSON lines never truncate on ESP32-S3's default `256`-byte TX ring buffer.
   - Always run `WiFi.scanNetworks()` once **before** starting `WiFi.softAP()`, and restrict SoftAP `/api/*` writes to the AP interface (`X-Setup-Key` / `Authorization: Bearer`).

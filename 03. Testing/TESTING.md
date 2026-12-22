# Casio F-91W Testing & Evidence

## PUB-001 · Publication checks

Run `python -B -m unittest discover -s "03. Testing/host" -p test_publication.py`.
Cover eligibility, release identity, asset integrity, wrong profiles, listing ownership, update scope and the manual workflow.
If preparing a real package, follow [the review checklist](../04.%20Documentation/PUBLICATION.md).
Record hardware installation separately. No automatic test publishes firmware.

Run `python tools/project.py doctor`, `python -B -m unittest discover -s "03. Testing/host"`, and `powershell -ExecutionPolicy Bypass -File tools/qa_native.ps1`.

<!-- project-evidence-log -->

## Project evidence

| Date | Scope | Result |
| --- | --- | --- |
| 2026-12-22 | Phase A QRC simulator & UX pack + Phase B WASM LVGL 9.6 single-file target (`feat/multi-wifi-roaming`) | Passed 4/4 companion Playwright tests (`hotspot.test.cjs`), 105/105 host tests (3 skips), 28/28 native QA + deterministic screenshots, `build_wasm_sim.py --host-check` (`468x468 non_black_px=100288`), security/doc/visual checks, both ESP32-S3 builds (`24.4–24.5%` Flash, `17.5–17.6%` DRAM), and `COM3` flash/verification (`fw_version=1.1.4`, USB-only `ap_pass`/`setup_key` gated to AP-on serial, both saved Wi-Fi networks preserved masked, `rtc_utc=True`, `246K` DRAM / `5958K` PSRAM). Real two-house AP roaming and Emscripten CI build (`pages.yml`) remain pending. |
| 2026-12-22 | QRC travel & diagnostics upgrades (`quick-reference.html` on `feat/multi-wifi-roaming`) | Passed 3/3 companion Playwright tests (`hotspot.test.cjs`: geolocation + TZ, password-free backup/restore retaining matching SSID `hasPass`, unsaved-changes dirty badge, 2s auto-refresh toggle, and `.txt` log download), 102/102 host tests (3 skips), 28/28 native QA + deterministic screenshots, and security/doc/visual checks. Firmware unchanged (`quick-reference.html` only); prior `COM3` flash of updated `kPortalHtml` remains skipped while `COM3` is busy (`Access is denied`). |
| 2026-12-22 | QRC/Portal UX: editable Wi-Fi list, 34-city/14-city dropdowns & light/dark toggle (`feat/multi-wifi-roaming`) | Passed 28/28 native QA tests + deterministic screenshots, 2/2 companion Playwright tests (`hotspot.test.cjs`: Edit/rename password isolation, Lisbon preset dropdown, dark/light toggle), 102/102 host tests (3 skips), security/doc/visual checks, and both ESP32-S3 builds (`24.4–24.5%` Flash, `17.5–17.6%` DRAM). Updated `kPortalHtml` firmware build succeeded; `COM3` flash skipped because `COM3` was busy (`Access is denied`, likely open in browser USB Link). |
| 2026-12-22 | Multi-Wi-Fi credential storage & strongest-RSSI roaming (`feat/multi-wifi-roaming`) | Passed 28/28 native QA tests + deterministic screenshots (caught & fixed empty `wifi_networks: []` re-seed bug), 2/2 companion Playwright tests (`hotspot.test.cjs` including XSS-safe multi-Wi-Fi add/remove/save), 102/102 host tests (3 skips), security/doc/visual checks, both ESP32-S3 builds (`24.4%` Flash, `17.5–17.6%` DRAM), and sanitized `COM3` hardware test (legacy migration into `wifi_networks`, masked exports, append/remove dummy network preserving original `has_pass`, async scan observed, `226K` DRAM / `5944K` PSRAM). Real two-house AP roaming pending owner confirmation. |
| 2026-12-22 | Strict setup JSON (`src/watch/setup_json.h`) & hotspot 401/403 recovery (`quick-reference.html`) | Passed 27/27 native QA tests + deterministic screenshots, 86 host tests (3 template-only skips), companion Playwright test (`03. Testing/companion/hotspot.test.cjs`), both ESP32 builds, firmware budget (`24.2%` Flash / `17.0%` DRAM), and `COM3` hardware checks (strict JSON/trailing garbage/embedded NUL & CR, secret masking, 5 mode cycles, SoftAP on/off reconciliation, cold reboot `rtc_utc=true`, and release restore with `250K` DRAM / `5958K` PSRAM). Wi-Fi AP unreachable (`reason=201`), so live SNTP/weather fetch was skipped in this run. |

## VIS-001 · Visual regression checks

Run `python tools/check_visuals.py` and `python tools/check_owner_card.py --responsive`.
Inspect the README at normal display size. Verify all controls against firmware before claiming hardware acceptance.

2026-12-17 · VIS-001 on a1cd191 with the proposed guide changes. Windows and Chromium passed six viewport checks from 360 to 1440 px, keyboard printing and one A4 page. The visual audit and documentation check passed. Device behavior remains unverified.

---
name: maintain-stopwatch-docs
description: Automatically synchronize README.md, quick-reference.html, AGENTS.md, and .github/skills/ whenever StopWatch code, UI, buttons, config, radios, or performance rules change—without waiting for the user to ask.
---

# Automatic StopWatch Documentation Sync

Apply this skill **automatically on every code or configuration change** in this repository before committing or reporting completion, without waiting for the user to ask for documentation updates.

## 1. Change-to-Documentation Trigger Matrix

| What You Changed | Required Documentation Updates (Same Change Cycle) |
| :--- | :--- |
| **Watch UI, layout, modes, icons, or screenshots** (`src/ui/watch_face.*`, `src/main_native.cpp`) | 1. Regenerate & inspect all `qa_screenshots/*.png` at 1:1 via `tools\qa_native.ps1 -UpdateReferences`, then re-run `tools\qa_native.ps1`.<br>2. Update `quick-reference.html` SVG callouts (`viewBox="0 0 840 490"`), mode cards, and gallery captions (follow `stopwatch-user-qrc`—zero dev jargon).<br>3. Update the dial/feature summary in `README.md`. |
| **Physical buttons, touch zones, alarms, sounds, haptics, or IMU gestures** (`src/main_esp32.cpp`, `src/hw/device_feedback.*`) | 1. Update physical button & touch cards on Tab 1 of `quick-reference.html` in plain wearer language.<br>2. Update interactive controls + hardware behavior in `README.md`.<br>3. If input timing/debounce/wake behavior changed, update `stopwatch-sensors-haptics/SKILL.md`. |
| **NVS keys, `WatchConfig`, Web Serial `@JSON`, or SoftAP REST `/api/*`** (`src/watch/watch_state.*`, `src/hw/device_storage.*`, `src/hw/device_portal.*`) | 1. Update Tab 2 (`Configure Watch`) inputs & Tab 3 (`Live Status & Logs`) handlers in `quick-reference.html`, keeping `wifi_password` masked.<br>2. Update JSON/HTTP endpoint lists and `watch_config.h` keys in `README.md` + `stopwatch-provisioning-nvs/SKILL.md`. |
| **Display power/PSRAM, AOD/sleep, CPU scaling, radios, SNTP, or FPS optimizations** (`src/hw/device_display.*`, `src/hw/device_power.*`, `include/*/lv_conf.h`, Wi-Fi/BLE/loop timing) | 1. Document verified hardware invariants and optimization standards in `AGENTS.md`.<br>2. Update the matching subsystem skill (`m5stack-stopwatch-display-bringup`, `design-stopwatch-layout`, `stopwatch-power-aod`, `build-test-flash-stopwatch`, or `diagnose-stopwatch-black-screen`). |
| **Build targets, pins, libraries, or QA scripts** (`platformio.ini`, `tools/qa_native.ps1`) | 1. Update build/flash commands and architecture notes in `README.md`.<br>2. Update `AGENTS.md` and `build-test-flash-stopwatch/SKILL.md`. |
| **Git commits / pushes to remote** (`main`, releases) | 1. Ask the user whether to bump the version (defaulting to incrementing at least the `PATCH` digit, e.g. `v1.0.1 -> v1.0.2`, on every push).<br>2. Update `README.md` release badge & link, date the entry in `CHANGELOG.md`, push branch + `v*` tag, and publish the matching GitHub Release via `gh`. |

## 2. Hard Rules for Doc Updates

1. **Same Turn / Same Commit**: Never defer doc updates to "a later pass"—ship matching docs alongside the code change they describe.
2. **Strict Audience Separation**: Keep developer concepts (`PlatformIO`, `GPIO`, `PSRAM`, `DMA`, `LV_DEF_REFR_PERIOD`, `NVS`, `COM` ports, JSON commands) in `README.md`, `AGENTS.md`, and `.github/skills/`; keep `quick-reference.html` Tab 1 strictly wearer-friendly.
3. **Code-Verified Accuracy Only**: Verify every GPIO pin, config key, button timing, serial banner, and command name directly in the modified source files before writing docs—never document planned or assumed behavior as implemented.
4. **No Secret Leakage**: Never copy personal Wi-Fi SSIDs, passwords, LAN IPs, or private coordinates from local `include/watch_config.h` or serial logs into `README.md`, `quick-reference.html`, `AGENTS.md`, or skills.
5. **Version Bump on Push**: Always ask the user before pushing to bump the semantic version (at minimum `+1` patch) so every remote push has a trackable tag and GitHub Release.

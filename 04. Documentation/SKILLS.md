# StopWatch skill inventory

Skills under `.agents/skills/` travel with the template and are mirrored byte-for-byte under `.github/skills/`. Each skill links to the source of truth for the active app.

| Template skill | Origin | Reusable scope |
|---|---|---|
| [stopwatch-visual-audit](../.agents/skills/stopwatch-visual-audit/SKILL.md) | Fleet visual checks | Audit banners, release hooks, badge and gallery consistency. |
| [stopwatch-screen-map](../.agents/skills/stopwatch-screen-map/SKILL.md) | Shared map generator | Maintain dial coordinates, accessible descriptions and offline QRC callouts. |
| [stopwatch-project](../.agents/skills/stopwatch-project/SKILL.md) | Written for this boilerplate. | Project kickoff (`init`/`new`), stage handoff, requirements, test evidence, and release preparation. |
| [maintain-project-docs](../.agents/skills/maintain-project-docs/SKILL.md) | StopWatch doc-sync & SemVer gate. | Automatic doc-sync trigger matrix, banner/QA gallery refresh, tidy handoff, and SemVer version parity. |
| [boilerplate-upgrade](../.agents/skills/boilerplate-upgrade/SKILL.md) | Cross-boilerplate lineage & upgrade workflow. | Version status checks, changelog upgrade-notes review, safe 3-way manifest upgrades, pre-boilerplate adoption, and registry updates. |
| [boilerplate-contribute](../.agents/skills/boilerplate-contribute/SKILL.md) | Bidirectional learning loop (Sibling → Boilerplate). | Promoting verified C152 fixes, LVGL/QA techniques, CI improvements, and zero-fork hooks safely back upstream via PR or learning issue. |
| [stopwatch-quick-reference](../.agents/skills/stopwatch-quick-reference/SKILL.md) | Adapted from Casio's `stopwatch-user-qrc`; companion patterns checked against Radio Watch and Bear Watch HTML. | Offline owner card, print checks, and setup or diagnostics controls backed by firmware capabilities. |
| [stopwatch-device-bringup](../.agents/skills/stopwatch-device-bringup/SKILL.md) | Consolidates Casio's `m5stack-stopwatch-display-bringup` and `diagnose-stopwatch-black-screen`. | C152 power-up sequence, startup evidence, and conditional LVGL checks (including round circular RGBA replay captures). |
| [stopwatch-power-telemetry](../.agents/skills/stopwatch-power-telemetry/SKILL.md) | Adapted from Casio's `stopwatch-power-aod`; backed by `M5StopWatch-PowerDemo`. | M5Unified power data, `80/240 MHz` scaling, USB versus battery operation, and physical sleep and wake checks. |
| [stopwatch-ui-layout](../.agents/skills/stopwatch-ui-layout/SKILL.md) | Harvested from Casio, Bear Watch, AMP Watch, PIXELPOCKET COLOUR, and [`lvgl.io/docs/open`](https://lvgl.io/docs/open). | Circular `468×468` safe area, dual OPI PSRAM buffers, global `LV_EVENT_INVALIDATE_AREA` rounder, `lv_observer`/`lv_scale`/`lv_group`, pre-baked sprites, and `#000000` AOD. |
| [stopwatch-sensors-audio](../.agents/skills/stopwatch-sensors-audio/SKILL.md) | Harvested from `M5StopWatch-UserDemo`, Casio, AMP Watch, and [STACK-REFERENCE.md](STACK-REFERENCE.md). | `BMI270` IMU gestures/`L1` wake, `M5IOE1` haptics, `ES8311` + `AW8737A` virtual-channel & half-duplex `M5.Mic`/`M5.Speaker` audio (no A2DP), `HY2.0-4P`, and `RX8130` UTC RTC. |
| [stopwatch-project-publisher](../.agents/skills/stopwatch-project-publisher/SKILL.md) | Optional after release. | Prepare a public M5Stack StopWatch release for GitHub, M5Burner, M5Ware, Hackaday and LVGL only on explicit request. |
| [stopwatch-showcase-assets](../.agents/skills/stopwatch-showcase-assets/SKILL.md) | Optional after release. | Review release-specific StopWatch screenshots, banners and feature maps for sharing. Use when checking a publication package. |
| [stopwatch-m5burner-release](../.agents/skills/stopwatch-m5burner-release/SKILL.md) | Optional after release. | Check a released C152 merged firmware candidate before optional distribution through M5Burner. |
| [stopwatch-publication-audit](../.agents/skills/stopwatch-publication-audit/SKILL.md) | Optional after release. | Audit existing StopWatch listings for duplication, version drift or missing approval before a release announcement. |
| [stopwatch-storage-safemode](../.agents/skills/stopwatch-storage-safemode/SKILL.md) | Harvested from Casio and Bear Watch. | Versioned NVS persistence, `watch_config.h` secret safety, 3-strike Safe Mode, `esp_core_dump`, and 1 KB `HWCDC` buffering. |

The Casio originals live in the sibling `m5stack-stopwatch-casio` repository under `.github/skills/`. The device and power skills point to optional workflows. Activating a skill guides the task and leaves the choice of which peripherals or transports to implement with the project's requirements.

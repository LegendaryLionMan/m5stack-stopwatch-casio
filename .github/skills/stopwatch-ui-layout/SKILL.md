---
name: stopwatch-ui-layout
description: Design and optimize circular 468x468 LVGL 9.6 watch faces for M5Stack StopWatch C152 (safe-area geometry, PSRAM partial buffers, even CO5300 invalidation, pre-baked sprites, burn-in-safe AOD, and round RGBA QA).
---

# StopWatch Circular UI & LVGL 9.6 Optimization

Follow [Playbook Section 2](../../../04.%20Documentation/HARDWARE-PLAYBOOK.md#2-lvgl-96--m5gfx-performance-rules), [STACK-REFERENCE.md](../../../04.%20Documentation/STACK-REFERENCE.md), the official [**LVGL 9.6 Open Docs (`https://lvgl.io/docs/open`)**](https://lvgl.io/docs/open), and the LVGL display view (`02. Implementation/firmware/src/modules/display_view.cpp` in starter projects).

1. **Circular Safe-Area Geometry (`468×468`, `r = 234`)**:
   - Keep critical text, indicators, and touch buttons inside the inscribed safe area (`~330×330` centered, or `r <= 210` from `(234, 234)`). Keep interactive touch targets `>= 44×44 px` (or full curved bands along the bezel).
   - Export deterministic `468×468` round RGBA printscreens (`color_type = 6`, transparent corners) via `tools/lvgl_replay.py` and `tools/qa_capture.py`.
2. **LVGL 9.6 & M5GFX Performance Rules**:
   - Set `#define LV_DEF_REFR_PERIOD 16` (`~60 Hz`) in `lv_conf.h`. Trim unused `LV_DRAW_SW_SUPPORT_*` formats on ESP32 only (keep `RGB565` and `A8`).
   - Allocate **dual** `468 × 48` `RGB565` draw buffers (`44,928 B` each via `lv_draw_buf_width_to_stride()`) in OPI PSRAM (`MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT`), pairing cleanly with `M5.Display.pushImageDMA()`.
   - Register a global `LV_EVENT_INVALIDATE_AREA` callback (`lv_display_add_event_cb`) so every dirty rect aligns outward to **even `CO5300` coordinates** (`x1 &= ~1`, `y1 &= ~1`, `x2 |= 1`, `y2 |= 1`). Keep M5GFX's default `auto_display = true`.
   - Place hot LVGL hooks (`lv_tick_inc`, `lv_timer_handler`, `lv_display_flush_ready`) in `IRAM_ATTR` (`lv_attr_esp32.h`) and apply selective `-O2` on tight software rasterizers.
3. **Full LVGL 9.6 Capability Usage, Zero-Waste Redraws & Burn-In-Safe AOD**:
   - Consult [`https://lvgl.io/docs/open`](https://lvgl.io/docs/open) before writing custom UI boilerplate: use `lv_observer` / `lv_subject_t` for reactive state binding, `lv_scale` (`ROUND_INNER` / `ROUND_OUTER`) for circular dial ticks/gauges, `lv_group` for physical `BtnA`/`BtnB` focus navigation, `lv_anim_timeline` for coordinated transitions, `TinyTTF`/`ThorVG` (`lv_lottie` from `spiffs` at `0xc90000` when needed), and `LV_USE_SYSMON` / `LV_USE_PERF_MONITOR` during `STOPWATCH_BENCH=1` profiling.
   - Pre-bake static bezels and digit sprite banks in PSRAM at boot (`create()`), gate unchanged frames so idle frames emit `0` flushes, drive `ui_fx` animations from deterministic tick deltas (`--ux-tour`), cascade tight circular menu labels (`small font -> shrink -> ellipsis`), and use pure `#000000` backgrounds with subtle 1-minute pixel drift for dimmed AOD.

If the display, artwork or card changes, use [stopwatch-screen-map](../stopwatch-screen-map/SKILL.md) for callouts and [stopwatch-visual-audit](../stopwatch-visual-audit/SKILL.md) before handoff.

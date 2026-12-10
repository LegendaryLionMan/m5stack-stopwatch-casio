---
name: stopwatch-ui-layout
description: Design and optimize circular 468x468 LVGL 9.6 watch faces for M5Stack StopWatch C152 (safe-area geometry, PSRAM partial buffers, even CO5300 invalidation, pre-baked sprites, burn-in-safe AOD, and round RGBA QA).
---

# StopWatch Circular UI & LVGL 9.6 Optimization

Follow [Playbook Section 2](../../../04.%20Documentation/HARDWARE-PLAYBOOK.md#2-lvgl-96--m5gfx-performance-rules) and the LVGL display view (`02. Implementation/firmware/src/modules/display_view.cpp` in starter projects).

1. **Circular Safe-Area Geometry (`468×468`, `r = 234`)**:
   - Keep critical text, indicators, and touch buttons inside the inscribed safe area (`~330×330` centered, or `r <= 210` from `(234, 234)`). Keep interactive touch targets `>= 44×44 px` (or full curved bands along the bezel).
   - Export deterministic `468×468` round RGBA printscreens (`color_type = 6`, transparent corners) via `tools/lvgl_replay.py` and `tools/qa_capture.py`.
2. **LVGL 9.6 & M5GFX Performance Rules**:
   - Set `#define LV_DEF_REFR_PERIOD 16` (`~60 Hz`) in `lv_conf.h`. Trim unused `LV_DRAW_SW_SUPPORT_*` formats (keep `RGB565` and `A8`).
   - Allocate `468 × 48` dual `RGB565` draw buffers (`44,928 B` each via `lv_draw_buf_width_to_stride()`) in OPI PSRAM (`MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT`).
   - Keep M5GFX's default `auto_display = true` (disabling it forces `Panel_AMOLED_Framebuffer` to QSPI-flush the bounding-box union of disjoint dirty rects).
   - Place hot LVGL hooks (`lv_tick_inc`, `lv_timer_handler`, `lv_display_flush_ready`) in `IRAM_ATTR` and apply selective `-O2` on software rasterizers.
3. **Zero-Waste Partial Redraws, Fixed-Pool FX & Burn-In-Safe AOD**:
   - Pre-bake static bezels, curved rim arcs, and digit sprite banks in PSRAM at boot (`create()`), gate unchanged frames so idle frames emit `0` label/style flushes, and invalidate only changed areas on **even `CO5300` coordinates**.
   - Keep animations/bursts in fixed-size pools driven by deterministic tick deltas (`--ux-tour` replayable), cascade tight circular menu labels (`small font -> shrink -> ellipsis`), and use pure `#000000` backgrounds with subtle 1-minute pixel drift for dimmed Always-On Display (AOD).

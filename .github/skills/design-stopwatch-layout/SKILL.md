---
name: design-stopwatch-layout
description: Design and refine polished LVGL watch faces for the 468x468 M5Stack StopWatch, with circular and inner-bezel clearance, readability, and overlap checks.
---

# Design a StopWatch Layout

Use this skill when creating or improving a face, dashboard, or settings screen
for this M5Stack StopWatch. Aim for a deliberate, glanceable design that fits
the round display and stays inside every decorative ring within the embedded
LVGL rendering budget.

## 1. Learn the constraints before drawing

- Read `src/ui/watch_face.cpp`, `src/ui/watch_face.h`, `src/main_native.cpp`,
  and `src/hw/device_display.cpp` before changing the layout.
- The hardware panel reports `468 × 468`; the native preview also runs at `468 × 468`.
  Keep coordinates inside the `468 × 468` dial cleanly centered around `(234, 234)`
  rather than relying on arbitrary offsets without verifying on native captures.
- Preserve the working `M5Unified`, IO-expander, PSRAM, LVGL flush, and tick
  paths. A visual redesign must not change hardware bring-up.
- Inventory every required value and interaction first: time/date, weekdays,
  Wi-Fi, Bluetooth, battery, weather, sunrise/sunset, and physical buttons `A`/`B`.
  Give the time the strongest visual hierarchy; keep supporting data compact
  and legible.

## 2. Establish a visual direction

- Analyze any user-provided reference for composition, hierarchy, materials,
  typography, and color roles. Treat it as inspiration; do not copy unrelated
  product marks, logos, or distinctive artwork.
- Define a small palette and type scale before positioning widgets. Ensure text
  colors maintain readable contrast on both dark dial backgrounds and lighter
  LCD inset panels (avoid pale gray text on sage LCD backgrounds).
- Use LVGL primitives for bezel rings, LCD panels, index pips, dividers, and
  seven-segment digits. Keep a `1–2 px` gap between seven-segment bars with
  exact vertical symmetry so inactive ghost segments never bleed behind active bars.
- Check font capabilities directly in compiled LVGL font sources (e.g.,
  `lv_font_montserrat_*.c` includes ASCII, `0xB0` degree `°`, `0x2022` bullet,
  and FontAwesome `LV_SYMBOL_*` icons) before placing glyphs.
- Keep generated artwork optional. The round display is small and the UI must
  remain crisp; avoid decorative imagery when native LVGL shapes read better.

## 3. Plan coordinates and prevent overlap

Before creating LVGL objects, build a compact layout map containing each
element's ID, `x`, `y`, `width`, `height`, font, line height, and intentional
containment exceptions. Check every constraint numerically:

1. **No unintended bounding-box overlaps**:
   ```text
   a.x < b.x + b.width  AND  a.x + a.width > b.x
   AND
   a.y < b.y + b.height AND  a.y + a.height > b.y
   ```
   Leave at least `4 px` between unrelated sibling elements (`2 px` minimum for
   tightly paired label/value stacks), and verify top/bottom vertical centering
   using the font's actual `line_height` inside padded pills (`pad_top`).
2. **Circular safe area AND inner dial ring clearance**:
   Check not only the outer `466 px` safe area (`r <= 233`), but also the inner
   radius of every decorative dial ring (`dial_radius - border_width`, e.g.
   `202 px` in `watch_face.cpp`)! All four corners of every interior label and
   control (and the rounded corner arc points of any LCD card) must satisfy:
   ```text
   (corner.x - center.x)^2 + (corner.y - center.y)^2
       <= (inner_ring_radius - edge_margin)^2
   ```
   Decorative bezel elements (such as corner rivets) must sit strictly inside
   their bezel track between outer dial radius and inner bezel border.
3. **Worst-case string measurements**:
   Check actual glyph advance widths for longest strings (`SNOW SHOWERS`,
   `MOSTLY CLEAR`, `NO FORECAST`, `SUN 29 NOV 2026`, `-128°F`, `100%`, `SEC 44  24H`).
   Never rely on parent clipping to hide a collision or ring intersection.

## 4. Use MMX CLI for assets only when helpful

When an illustration, texture, or distinctive icon would materially improve
the design, invoke the `mmx-cli` skill and follow its instructions rather than
guessing CLI flags. Never send source code, Wi-Fi credentials, private
configuration, or secrets to external tools.

- Ask for no embedded text, logos, or UI labels; render those with LVGL.
- Prefer simple assets readable at final watch scale and inspect flash/RAM impact.

## 5. Render, inspect, and iterate

1. Keep screenshot replay states (`--qa-shots`) deterministic: if adding 1 Hz
   blinks or animations, make sure the seeded test seconds (`44`, even) render
   deterministically.
2. Run the native preview and generate connected, alternate-format, and offline
   screenshots (`tools\qa_native.ps1` or `--qa-shots`).
3. Inspect every `468 × 468` image at 1:1 scale for clipped circular edges,
   ring intersections, overlapping labels, low contrast, pill vertical centering,
   and dynamic string overflow.
4. Check all content states: unknown time, 12/24-hour time (leading-zero blanking
   below 10:00 in 12H), `AM`/`PM`/`24H`, `°C`/`°F` (both online and `--°C`/`--°F`
   offline), longest weather descriptions, missing sun times, and `0%`/`<=20%`/`100%`
   battery states.
5. After inspecting the new screenshots, update references with Windows PowerShell:
   `powershell -NoProfile -ExecutionPolicy Bypass -File tools\qa_native.ps1 -UpdateReferences`,
   then re-run without `-UpdateReferences` to verify byte-identical determinism.
6. Build and flash using
   [build-test-flash-stopwatch](../build-test-flash-stopwatch/SKILL.md) and
   inspect the actual device display after a cold power cycle.

## 6. Rendering Speed & Fast Partial Redraws

- Set `#define LV_DEF_REFR_PERIOD 16` (`~60 Hz`) in both
  `include/esp32/lv_conf.h` and `include/native/lv_conf.h`.
- **Bake static canvas layers once**: Pre-render chrome rings, bezels, hollow
  ghost `8` segments, and inactive progress borders into cached PSRAM buffers
  (`s_lcd_static_buf`), copying the baked background and drawing only lit shapes.
- **No per-pixel `sqrtf()` in polygon rasterizers**: Precompute outward unit
  edge normals once per polygon (`fill_convex_poly`) and write opaque `uint16_t`
  spans directly using 32-bit fills where possible.
- **Dirty-rect partial canvas invalidation**: For high-frequency ticks (Chrono
  centiseconds, Timer centiseconds, clock seconds), track a full dynamic key
  (`LcdFastKey` covering mode, run state, telemetry, weather hash, AOD) so when
  only the small counter strip changes, you patch and call
  `lv_obj_invalidate_area()` on its tight **even-aligned `CO5300` box** rather
  than flushing the whole canvas every frame.

## Acceptance checklist

- [ ] Centered `468 × 468` composition cleanly fits the native preview and ESP32 panel.
- [ ] Every required feature, mode indicator, and button hint is visible and clear.
- [ ] Zero bounding-box overlaps and zero inner-dial-ring collisions.
- [ ] Worst-case strings and offline/warning states remain crisp and unclipped.
- [ ] Native feature tests and deterministic screenshot checks pass.
- [ ] Physical device display visually verified before claiming success.

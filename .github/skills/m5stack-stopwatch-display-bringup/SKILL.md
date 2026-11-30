---
name: m5stack-stopwatch-display-bringup
description: Initialize the M5Stack StopWatch panel and LVGL display using the proven IO-expander, M5Unified, and PSRAM sequence.
---

# M5Stack StopWatch Display Bring-up

Use this skill when creating or porting an app for the M5Stack StopWatch, or
when the display is black despite the firmware booting. These are
StopWatch-specific board requirements.

## StopWatch hardware profile

Verified against `M5Unified` and `M5GFX` (`board_M5StopWatch`):

- **Display**: `CO5300` QSPI AMOLED (`468 × 468` reported by `M5.Display`,
  `offset_x = 6`, backed by `Panel_AMOLED_Framebuffer` when OPI PSRAM is active).
- **Internal I2C & expanders**: `I2C_NUM_0` on `SDA 47` / `SCL 48`; `M5IOE1` IO
  expander at default `0x4F` (or fallback `0x6F`); `M5PM1` PMIC at `0x6E`.
- **Buttons, RTC, touch**: `BtnA` on `GPIO 2`, `BtnB` on `GPIO 1`; `RX8130`
  internal RTC (`VBAT: 10 µF` capacitor); `CST820` (`0x15`) or `CST9217` (`0x5A`)
  capacitive touch controller.

## Required startup order

1. Allow 100 ms for cold-start power stabilization.
2. Start the internal I2C bus on SDA 47 and SCL 48:
   `m5::In_I2C.begin(I2C_NUM_0, 47, 48)`.
3. Probe `m5::M5IOE1_Class` at the default address (`0x4F`) and then `0x6F`.
   Retry both addresses up to 20 times, waiting 50 ms between unsuccessful
   probes. Log each failure; do not silently continue without the expander.
4. Before `M5.begin()`, enable expander pins `gpio4`, `gpio5`, and `gpio8`:
   call `setHighImpedance(pin, false)`, `setDirection(pin, true)`, then
   `digitalWrite(pin, true)` for each pin. Treat any failed call as a startup
   error.
5. Wait 50 ms after enabling the pins, then call `M5.begin(M5.config())`.

Do not initialize `M5Unified` before powering the panel through the expander.
Missing the expander step can leave the display black even when LVGL reaches
its flush callback.

## LVGL display path

- Keep `board_build.arduino.memory_type = qio_opi` for the ESP32-S3 target;
  without OPI PSRAM, `M5GFX` logs a direct-drawing warning and large panel
  buffers fail to allocate.
- After `M5.begin()`, read `M5.Display.width()` and `M5.Display.height()` and
  pass those exact values (`468 × 468`) to `lv_display_create()`. Design the UI
  face at `468 × 468` (matching the native SDL preview) rather than hardcoding
  shrunk bounds.
- Use LVGL v9 APIs with `LV_COLOR_FORMAT_RGB565` and `#define LV_DEF_REFR_PERIOD 16`
  (`include/esp32/lv_conf.h` & `include/native/lv_conf.h`), with two partial
  buffers of 48 lines each. Trim unused `LV_DRAW_SW_SUPPORT_*` formats and
  place `LV_ATTRIBUTE_TICK_INC`/`TIMER_HANDLER`/`FLUSH_READY` in `IRAM_ATTR` via
  `include/esp32/lv_attr_esp32.h`. Keep draw buffers in OPI PSRAM
  (`MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT`, falling back to internal 8-bit RAM):
  A/B testing confirmed internal DMA SRAM buffers cost `88 KB` DRAM (`~250 KB`
  idle -> `163 KB`) for `0%` steady Chrono FPS gain.
- Keep `lv_obj_invalidate_area()` partial redraw rectangles on **even `CO5300` coordinates** (`x1`, `y1`, width, height) for glitch-free sub-second refreshes.
- In the flush callback, keep M5GFX's default `auto_display = true` and send the
  RGB565 area via `M5.Display.pushImage(..., reinterpret_cast<const lgfx::rgb565_t *>(pixels))`,
  calling `lv_display_flush_ready()` on every flush. Avoid `setAutoDisplay(false)`
  for multi-rect updates because `Panel_AMOLED_Framebuffer::_range_mod` coalesces
  disjoint dirty regions into one large QSPI bounding box.
- Poll `M5Unified` using `M5.update()`. Advance LVGL once per loop with elapsed
  milliseconds (`lv_tick_inc(now - last_tick_ms)`) before `lv_timer_handler()`.
  Do not enable a second LVGL tick source.
- Render the initial UI frame (`lv_timer_handler()`) at the end of `setup()`
  before any blocking network operations in `loop()`.
- Stop UI startup with a clear serial error if bus setup, expander setup,
  panel dimensions, draw buffers, or LVGL display creation fail.

## Verify bring-up

Build the hardware target, flash it, and verify both:

1. Serial reports `[boot] reset_reason=...`, IO expander detection, the
   `468 × 468` panel dimensions, `First LVGL flush reached the StopWatch display.`,
   and recurring `[casio]` loop diagnostics (`dram=...`, `psram=...`, `cpu=...`, `bat=...`).
2. The physical screen visibly renders after a cold power cycle.

The first condition confirms only that software reached the display driver. It
is not proof of visible pixels. For black-screen diagnosis, use
[diagnose-stopwatch-black-screen](../diagnose-stopwatch-black-screen/SKILL.md).

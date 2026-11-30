#pragma once

#include "watch/watch_state.h"

#include <cstdint>

#include "lvgl.h"

namespace watch {
namespace ui {

enum class FaceMode : uint8_t {
    Clock = 0,
    Alarm = 1,
    Stopwatch = 2,
    Timer = 3,
    System = 4,
};

void create(lv_obj_t * parent);
void set_state(const State & state);
void cycle_mode();
void set_mode(FaceMode mode);
FaceMode current_mode();
void cycle_forecast_page();
uint8_t current_forecast_page();
void set_el_backlight(bool on);
void toggle_el_backlight();
bool el_backlight_active();
void set_row3_tap_cb(void (*cb)(bool right_side));

}  // namespace ui
}  // namespace watch

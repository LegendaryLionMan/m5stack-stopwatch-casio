#pragma once

#include "watch/watch_state.h"

#include <cstdint>

#include "lvgl.h"

namespace watch {
namespace ui {

enum class FaceMode : uint8_t {
    Clock = 0,
    Stopwatch = 1,
    Timer = 2,
    System = 3,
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

}  // namespace ui
}  // namespace watch

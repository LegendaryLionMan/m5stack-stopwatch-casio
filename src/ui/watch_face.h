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

struct WeatherBayKey {
    bool valid = false;
    uint8_t forecast_page = 0;
    bool time_valid = false;
    uint8_t moon_phase = 3;
    uint8_t target_hour = 14;
    bool sun_times_valid = false;
    uint16_t sunrise_minute = 0;
    uint16_t sunset_minute = 0;
    bool wx_valid = false;
    uint8_t wx_code = 255;

    bool operator==(const WeatherBayKey & o) const {
        return valid == o.valid && forecast_page == o.forecast_page &&
               time_valid == o.time_valid && moon_phase == o.moon_phase &&
               target_hour == o.target_hour &&
               sun_times_valid == o.sun_times_valid &&
               sunrise_minute == o.sunrise_minute &&
               sunset_minute == o.sunset_minute && wx_valid == o.wx_valid &&
               wx_code == o.wx_code;
    }
    bool operator!=(const WeatherBayKey & o) const { return !(*this == o); }
};

WeatherBayKey compute_weather_bay_key(const State & state, uint8_t forecast_page);
uint32_t weather_bay_render_count();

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

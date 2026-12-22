#include <stdint.h>
#include <stdio.h>
#include <string.h>

#ifdef __EMSCRIPTEN__
#include <emscripten/emscripten.h>
#else
#ifndef EMSCRIPTEN_KEEPALIVE
#define EMSCRIPTEN_KEEPALIVE
#endif
#endif

#include "lvgl.h"
#include "ui/watch_face.h"
#include "watch/watch_state.h"

namespace {

constexpr int kPanelSize = 468;
constexpr int kDrawBufLines = 48;

uint8_t s_rgba[kPanelSize * kPanelSize * 4] = {};
uint8_t s_draw_buf[kPanelSize * kDrawBufLines * 4] = {};
lv_display_t * s_disp = nullptr;

watch::State s_state;
watch::WatchConfig s_cfg;
watch::ChronoSession s_chrono;
watch::CountdownTimer s_timer;

bool s_initialized = false;
uint32_t s_now_ms = 0;
uint32_t s_seg_test_until_ms = 0;
uint32_t s_el_until_ms = 0;
bool s_prev_el = false;
bool s_dirty = true;

void sync_models() {
    snprintf(s_state.city, sizeof(s_state.city), "%s",
             s_cfg.city[0] != '\0' ? s_cfg.city : "ZURICH");
    s_state.sound_enabled = s_cfg.speaker_enabled;
    s_state.haptic_enabled = s_cfg.haptic_enabled;
    s_state.hourly_chime = s_cfg.hourly_chime;
    s_state.tilt_wake_enabled = s_cfg.tilt_wake_enabled;
    s_state.alarm_enabled = s_cfg.alarm_enabled;
    s_state.alarm_hour = s_cfg.alarm_hour;
    s_state.alarm_minute = s_cfg.alarm_minute;
    s_state.quiet_hours = s_cfg.quiet_hours;
    s_state.retro_melody = s_cfg.retro_melody;

    s_state.stopwatch_running = s_chrono.running;
    s_state.stopwatch_ms = s_chrono.elapsed_ms;
    s_state.lap_count = s_chrono.lap_count;
    s_state.lap_view = s_chrono.view_lap;
    for (size_t i = 0; i < watch::kMaxChronoLaps; ++i) {
        s_state.laps_ms[i] = s_chrono.laps_ms[i];
    }

    s_state.timer_running = s_timer.running;
    s_state.timer_finished = s_timer.finished;
    s_state.timer_remaining_ms = s_timer.remaining_ms;
    s_state.timer_preset_idx = s_timer.preset_idx;
    watch::copy_recent_logs_to_state(&s_state);
}

void push_ui() {
    sync_models();
    watch::ui::set_state(s_state);
    s_dirty = false;
}

void on_row3_tapped(bool right_side) {
    s_state.aod_active = false;
    const auto mode = watch::ui::current_mode();
    if (mode == watch::ui::FaceMode::Stopwatch) {
        if (s_chrono.running) {
            if (watch::chrono_record_lap(&s_chrono)) {
                watch::log_push_fmt("Lap %u: %lu.%02lus",
                                    static_cast<unsigned>(s_chrono.lap_count),
                                    static_cast<unsigned long>(s_chrono.elapsed_ms / 1000U),
                                    static_cast<unsigned long>((s_chrono.elapsed_ms / 10U) % 100U));
            }
        } else if (s_chrono.lap_count > 0U) {
            watch::chrono_cycle_lap(&s_chrono);
        }
    } else if (mode == watch::ui::FaceMode::Timer) {
        watch::timer_init(&s_timer, s_cfg.timer_preset_idx);
    } else if (mode == watch::ui::FaceMode::Alarm) {
        if (right_side) {
            watch::alarm_cycle_minute_step(&s_cfg, 5);
        } else {
            watch::alarm_cycle_hour(&s_cfg);
        }
    } else {
        watch::ui::toggle_el_backlight();
    }
    s_dirty = true;
}

void flush_cb(lv_display_t * disp, const lv_area_t * area, uint8_t * px_map) {
    const lv_color_format_t cf = lv_display_get_color_format(disp);
    const int32_t w = area->x2 - area->x1 + 1;
    const int32_t h = area->y2 - area->y1 + 1;
    const int32_t stride = static_cast<int32_t>(
        lv_draw_buf_width_to_stride(static_cast<uint32_t>(w), cf));

    for (int32_t y = 0; y < h; ++y) {
        const int32_t dst_y = area->y1 + y;
        if (dst_y < 0 || dst_y >= kPanelSize) continue;
        uint8_t * dst_row = s_rgba + (dst_y * kPanelSize + area->x1) * 4;
        const uint8_t * src_row = px_map + y * stride;
        for (int32_t x = 0; x < w; ++x) {
            const int32_t dst_x = area->x1 + x;
            if (dst_x < 0 || dst_x >= kPanelSize) continue;
            uint8_t r = 0, g = 0, b = 0;
            if (cf == LV_COLOR_FORMAT_RGB565) {
                const uint16_t p = static_cast<uint16_t>(src_row[x * 2]) |
                                   (static_cast<uint16_t>(src_row[x * 2 + 1]) << 8);
                r = static_cast<uint8_t>(((p >> 11) & 0x1FU) * 255U / 31U);
                g = static_cast<uint8_t>(((p >> 5) & 0x3FU) * 255U / 63U);
                b = static_cast<uint8_t>((p & 0x1FU) * 255U / 31U);
            } else {
                // LVGL XRGB8888 / ARGB8888 on little-endian stores B, G, R, A/X.
                b = src_row[x * 4];
                g = src_row[x * 4 + 1];
                r = src_row[x * 4 + 2];
            }
            dst_row[x * 4] = r;
            dst_row[x * 4 + 1] = g;
            dst_row[x * 4 + 2] = b;
            dst_row[x * 4 + 3] = 255;
        }
    }
    lv_display_flush_ready(disp);
}

void seed_demo_state() {
    s_state = watch::State{};
    s_cfg = watch::WatchConfig{};
    snprintf(s_cfg.city, sizeof(s_cfg.city), "%s", "ZURICH");
    s_state.time_valid = true;
    s_state.year = 2026;
    s_state.month = 11;
    s_state.day = 29;
    s_state.weekday = 0;
    s_state.hour = 15;
    s_state.minute = 59;
    s_state.second = 24;
    s_state.wifi_connected = true;
    s_state.wifi_rssi = -54;
    s_state.battery_valid = true;
    s_state.battery_percent = 92;
    s_state.battery_mv = 4120;
    s_state.vbus_mv = 4980;
    s_state.imu_available = true;
    s_state.step_count = 1240;
    s_state.free_dram_kb = 230;
    s_state.free_psram_kb = 5950;
    s_state.stack_hwm_words = 1420;
    s_state.cpu_mhz = 240;
    s_state.weather.current_valid = true;
    s_state.weather.sun_times_valid = true;
    s_state.weather.humidity_valid = true;
    s_state.weather.wind_valid = true;
    s_state.weather.precip_valid = true;
    s_state.weather.temperature_c = 4.2f;
    s_state.weather.weather_code = 2;
    s_state.weather.humidity_percent = 76;
    s_state.weather.wind_kmh = 14;
    s_state.weather.precip_prob = 20;
    s_state.weather.sunrise_minute = 7 * 60 + 52;
    s_state.weather.sunset_minute = 16 * 60 + 36;
    s_state.weather.hourly[0] = {true, 3.1f, 95, 85, 19};
    s_state.weather.hourly[1] = {true, 1.4f, 63, 70, 22};
    s_state.weather.hourly[2] = {true, -0.6f, 73, 55, 4};
    watch::timer_init(&s_timer, 3);
    watch::log_clear();
    watch::log_push("WASM LVGL ready");
    watch::log_push("Wx OK 4C 76%");
}

}  // namespace

extern "C" {

EMSCRIPTEN_KEEPALIVE
int sim_init() {
    if (s_initialized) return 1;
    memset(s_rgba, 0, sizeof(s_rgba));
    seed_demo_state();
    lv_init();
    s_disp = lv_display_create(kPanelSize, kPanelSize);
    if (s_disp == nullptr) return 0;
    lv_display_set_flush_cb(s_disp, flush_cb);
    const lv_color_format_t cf = lv_display_get_color_format(s_disp);
    const uint32_t buf_bytes =
        lv_draw_buf_width_to_stride(kPanelSize, cf) * kDrawBufLines;
    const uint32_t use_bytes =
        buf_bytes <= sizeof(s_draw_buf) ? buf_bytes : static_cast<uint32_t>(sizeof(s_draw_buf));
    lv_display_set_buffers(s_disp, s_draw_buf, nullptr, use_bytes,
                           LV_DISPLAY_RENDER_MODE_PARTIAL);
    watch::ui::set_row3_tap_cb(on_row3_tapped);
    watch::ui::create(lv_screen_active());
    push_ui();
    lv_timer_handler();
    s_initialized = true;
    return 1;
}

EMSCRIPTEN_KEEPALIVE
uint8_t * sim_fb_ptr() {
    return s_rgba;
}

EMSCRIPTEN_KEEPALIVE
int sim_fb_size() {
    return kPanelSize;
}

EMSCRIPTEN_KEEPALIVE
void sim_tick(uint32_t dt_ms) {
    if (!s_initialized) return;
    if (dt_ms > 1000U) dt_ms = 1000U;
    s_now_ms += dt_ms;
    lv_tick_inc(dt_ms);

    if (s_state.segment_test_active &&
        static_cast<int32_t>(s_now_ms - s_seg_test_until_ms) >= 0) {
        s_state.segment_test_active = false;
        s_dirty = true;
    }

    const bool el_now = watch::ui::el_backlight_active();
    if (el_now && !s_prev_el) {
        s_el_until_ms = s_now_ms + static_cast<uint32_t>(s_cfg.el_backlight_s) * 1000U;
    } else if (el_now && static_cast<int32_t>(s_now_ms - s_el_until_ms) >= 0) {
        watch::ui::set_el_backlight(false);
        s_dirty = true;
    }
    s_prev_el = watch::ui::el_backlight_active();

    if (s_chrono.running) {
        s_chrono.elapsed_ms += dt_ms;
        s_dirty = true;
    }
    if (watch::timer_tick(&s_timer, dt_ms)) {
        watch::ui::set_mode(watch::ui::FaceMode::Timer);
        watch::log_push("Timer finished!");
        s_dirty = true;
    } else if (s_timer.running) {
        s_dirty = true;
    }

    if (s_dirty) {
        push_ui();
    }
    lv_timer_handler();
}

EMSCRIPTEN_KEEPALIVE
void sim_btn_a() {
    if (!s_initialized) return;
    if (s_state.aod_active || s_timer.finished) {
        s_state.aod_active = false;
        if (s_timer.finished) watch::timer_init(&s_timer, s_cfg.timer_preset_idx);
        s_dirty = true;
        return;
    }
    watch::ui::cycle_mode();
    s_dirty = true;
}

EMSCRIPTEN_KEEPALIVE
void sim_btn_b_short() {
    if (!s_initialized) return;
    if (s_state.aod_active || s_timer.finished) {
        s_state.aod_active = false;
        if (s_timer.finished) watch::timer_init(&s_timer, s_cfg.timer_preset_idx);
        s_dirty = true;
        return;
    }
    const auto mode = watch::ui::current_mode();
    if (mode == watch::ui::FaceMode::Stopwatch) {
        s_chrono.running = !s_chrono.running;
    } else if (mode == watch::ui::FaceMode::Timer) {
        watch::timer_toggle(&s_timer);
    } else if (mode == watch::ui::FaceMode::Alarm) {
        s_cfg.alarm_enabled = !s_cfg.alarm_enabled;
        watch::log_push_fmt("Alarm %02u:%02u %s", s_cfg.alarm_hour,
                            s_cfg.alarm_minute, s_cfg.alarm_enabled ? "ON" : "OFF");
    } else if (mode == watch::ui::FaceMode::System) {
        s_state.sys_subpage = static_cast<uint8_t>((s_state.sys_subpage + 1U) % 3U);
    } else {
        watch::ui::cycle_forecast_page();
    }
    s_dirty = true;
}

EMSCRIPTEN_KEEPALIVE
void sim_btn_b_hold() {
    if (!s_initialized) return;
    s_state.aod_active = false;
    const auto mode = watch::ui::current_mode();
    if (mode == watch::ui::FaceMode::Stopwatch) {
        watch::chrono_reset(&s_chrono);
        watch::log_push("Chrono reset");
    } else if (mode == watch::ui::FaceMode::Timer) {
        watch::timer_cycle_preset(&s_timer);
        s_cfg.timer_preset_idx = s_timer.preset_idx;
    } else if (mode == watch::ui::FaceMode::Alarm) {
        watch::alarm_cycle_minute_step(&s_cfg, 15);
    } else if (mode == watch::ui::FaceMode::System) {
        if (s_state.sys_subpage == 0U) {
            s_cfg.speaker_enabled = !s_cfg.speaker_enabled;
            watch::log_push(s_cfg.speaker_enabled ? "Sound ON" : "Sound MUTED");
        } else if (s_state.sys_subpage == 1U) {
            watch::log_clear();
            watch::log_push("Logs cleared");
        } else {
            watch::log_push("Portal preview");
        }
    } else {
        watch::ui::set_mode(watch::ui::FaceMode::Clock);
        s_state.segment_test_active = true;
        s_seg_test_until_ms = s_now_ms + 2500U;
        watch::log_push("CASIo segment test");
    }
    s_dirty = true;
}

EMSCRIPTEN_KEEPALIVE
void sim_tap(int x, int y) {
    if (!s_initialized) return;
    if (y >= 260 && y <= 332) {
        on_row3_tapped(x >= kPanelSize / 2);
    } else {
        watch::ui::toggle_el_backlight();
        s_dirty = true;
    }
}

EMSCRIPTEN_KEEPALIVE
void sim_toggle_el() {
    if (!s_initialized) return;
    watch::ui::toggle_el_backlight();
    s_dirty = true;
}

EMSCRIPTEN_KEEPALIVE
void sim_toggle_aod() {
    if (!s_initialized) return;
    s_state.aod_active = !s_state.aod_active;
    if (s_state.aod_active) watch::ui::set_el_backlight(false);
    s_dirty = true;
}

EMSCRIPTEN_KEEPALIVE
void sim_flick_lap() {
    if (!s_initialized) return;
    if (watch::ui::current_mode() == watch::ui::FaceMode::Stopwatch && s_chrono.running) {
        if (watch::chrono_record_lap(&s_chrono)) {
            watch::log_push_fmt("Lap %u recorded", static_cast<unsigned>(s_chrono.lap_count));
            s_dirty = true;
        }
    }
}

EMSCRIPTEN_KEEPALIVE
void sim_seg_test() {
    if (!s_initialized) return;
    s_state.aod_active = false;
    watch::ui::set_mode(watch::ui::FaceMode::Clock);
    s_state.segment_test_active = true;
    s_seg_test_until_ms = s_now_ms + 2500U;
    watch::log_push("CASIo segment test");
    s_dirty = true;
}

EMSCRIPTEN_KEEPALIVE
void sim_set_clock(int year, int month, int day, int weekday,
                   int hour, int minute, int second) {
    if (!s_initialized) return;
    if (!watch::valid_date(year, month, day) || !watch::valid_time(hour, minute, second)) {
        return;
    }
    s_state.time_valid = true;
    s_state.year = static_cast<uint16_t>(year);
    s_state.month = static_cast<uint8_t>(month);
    s_state.day = static_cast<uint8_t>(day);
    s_state.weekday = static_cast<uint8_t>(weekday % 7);
    s_state.hour = static_cast<uint8_t>(hour);
    s_state.minute = static_cast<uint8_t>(minute);
    s_state.second = static_cast<uint8_t>(second);
    s_dirty = true;
}

EMSCRIPTEN_KEEPALIVE
void sim_set_city(const char * city) {
    if (!s_initialized || city == nullptr) return;
    snprintf(s_cfg.city, sizeof(s_cfg.city), "%s", city);
    s_dirty = true;
}

EMSCRIPTEN_KEEPALIVE
void sim_set_alarm(int enabled, int hour, int minute) {
    if (!s_initialized) return;
    s_cfg.alarm_enabled = (enabled != 0);
    s_cfg.alarm_hour = static_cast<uint8_t>(hour % 24);
    s_cfg.alarm_minute = static_cast<uint8_t>(minute % 60);
    s_dirty = true;
}

}  // extern "C"

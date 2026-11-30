#include "perf_bench.h"

#if STOPWATCH_BENCH
#include <esp_timer.h>

namespace watch {
namespace bench {
namespace {

int64_t s_window_start_us = 0;
uint32_t s_loop_count = 0;
uint64_t s_loop_sum_us = 0;
uint32_t s_loop_max_us = 0;

uint32_t s_draw_count = 0;
uint32_t s_draw_fast = 0;
uint32_t s_draw_full = 0;
uint64_t s_draw_sum_us = 0;
uint32_t s_draw_max_us = 0;

uint32_t s_lvgl_count = 0;
uint64_t s_lvgl_sum_us = 0;
uint32_t s_lvgl_max_us = 0;

uint32_t s_flush_count = 0;
uint32_t s_flush_frames = 0;
uint64_t s_flush_sum_us = 0;
uint32_t s_flush_max_us = 0;
uint64_t s_flush_sum_px = 0;

}  // namespace

void reset() {
    s_window_start_us = esp_timer_get_time();
    s_loop_count = 0;
    s_loop_sum_us = 0;
    s_loop_max_us = 0;
    s_draw_count = 0;
    s_draw_fast = 0;
    s_draw_full = 0;
    s_draw_sum_us = 0;
    s_draw_max_us = 0;
    s_lvgl_count = 0;
    s_lvgl_sum_us = 0;
    s_lvgl_max_us = 0;
    s_flush_count = 0;
    s_flush_frames = 0;
    s_flush_sum_us = 0;
    s_flush_max_us = 0;
    s_flush_sum_px = 0;
}

void record_loop(uint32_t us) {
    if (s_window_start_us == 0) {
        s_window_start_us = esp_timer_get_time();
    }
    ++s_loop_count;
    s_loop_sum_us += us;
    if (us > s_loop_max_us) s_loop_max_us = us;
}

void record_draw(uint32_t us, int lcd_dirty_code) {
    ++s_draw_count;
    if (lcd_dirty_code == 2) ++s_draw_fast;
    else if (lcd_dirty_code == 1) ++s_draw_full;
    s_draw_sum_us += us;
    if (us > s_draw_max_us) s_draw_max_us = us;
}

void record_lvgl(uint32_t us) {
    ++s_lvgl_count;
    s_lvgl_sum_us += us;
    if (us > s_lvgl_max_us) s_lvgl_max_us = us;
}

void record_flush(uint32_t us, uint32_t pixels, bool is_last) {
    ++s_flush_count;
    if (is_last) ++s_flush_frames;
    s_flush_sum_us += us;
    s_flush_sum_px += pixels;
    if (us > s_flush_max_us) s_flush_max_us = us;
}

Snapshot snapshot() {
    Snapshot out{};
    const int64_t now_us = esp_timer_get_time();
    const int64_t elapsed_us =
        (s_window_start_us > 0 && now_us > s_window_start_us)
            ? (now_us - s_window_start_us)
            : 1;
    const double elapsed_s = static_cast<double>(elapsed_us) / 1000000.0;
    out.window_ms = static_cast<uint32_t>(elapsed_us / 1000);
    out.loop_count = s_loop_count;
    out.loop_avg_us = s_loop_count ? static_cast<uint32_t>(s_loop_sum_us / s_loop_count) : 0U;
    out.loop_max_us = s_loop_max_us;

    out.draw_count = s_draw_count;
    out.draw_fast_count = s_draw_fast;
    out.draw_full_count = s_draw_full;
    out.draw_avg_us = s_draw_count ? static_cast<uint32_t>(s_draw_sum_us / s_draw_count) : 0U;
    out.draw_max_us = s_draw_max_us;

    out.lvgl_count = s_lvgl_count;
    out.lvgl_avg_us = s_lvgl_count ? static_cast<uint32_t>(s_lvgl_sum_us / s_lvgl_count) : 0U;
    out.lvgl_max_us = s_lvgl_max_us;

    out.flush_count = s_flush_count;
    out.flush_frames = s_flush_frames;
    out.flush_avg_us = s_flush_count ? static_cast<uint32_t>(s_flush_sum_us / s_flush_count) : 0U;
    out.flush_max_us = s_flush_max_us;
    out.flush_avg_px = s_flush_count ? static_cast<uint32_t>(s_flush_sum_px / s_flush_count) : 0U;
    out.flush_fps = static_cast<float>(static_cast<double>(s_flush_frames) / elapsed_s);
    out.loop_hz = static_cast<float>(static_cast<double>(s_loop_count) / elapsed_s);
    return out;
}

}  // namespace bench
}  // namespace watch
#endif

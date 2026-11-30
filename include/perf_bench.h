#pragma once

#include <stdint.h>

#ifndef STOPWATCH_BENCH
#define STOPWATCH_BENCH 0
#endif

namespace watch {
namespace bench {

struct Snapshot {
    uint32_t window_ms = 0;
    uint32_t loop_count = 0;
    uint32_t loop_avg_us = 0;
    uint32_t loop_max_us = 0;
    uint32_t draw_count = 0;
    uint32_t draw_fast_count = 0;
    uint32_t draw_full_count = 0;
    uint32_t draw_avg_us = 0;
    uint32_t draw_max_us = 0;
    uint32_t lvgl_count = 0;
    uint32_t lvgl_avg_us = 0;
    uint32_t lvgl_max_us = 0;
    uint32_t flush_count = 0;
    uint32_t flush_frames = 0;
    uint32_t flush_avg_us = 0;
    uint32_t flush_max_us = 0;
    uint32_t flush_avg_px = 0;
    float flush_fps = 0.0f;
    float loop_hz = 0.0f;
};

#if STOPWATCH_BENCH
void reset();
void record_loop(uint32_t us);
void record_draw(uint32_t us, int lcd_dirty_code);
void record_lvgl(uint32_t us);
void record_flush(uint32_t us, uint32_t pixels, bool is_last);
Snapshot snapshot();
#else
inline void reset() {}
inline void record_loop(uint32_t) {}
inline void record_draw(uint32_t, int) {}
inline void record_lvgl(uint32_t) {}
inline void record_flush(uint32_t, uint32_t, bool) {}
inline Snapshot snapshot() { return Snapshot{}; }
#endif

}  // namespace bench
}  // namespace watch

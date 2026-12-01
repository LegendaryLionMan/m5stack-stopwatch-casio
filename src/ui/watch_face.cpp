#include "ui/watch_face.h"
#include "perf_bench.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef ARDUINO
#include <esp_heap_caps.h>
#define WATCH_HOT_FN __attribute__((optimize("O2")))
#if STOPWATCH_BENCH
#include <esp_timer.h>
#endif
#else
#define WATCH_HOT_FN
#endif

namespace watch {
namespace ui {
namespace {

constexpr int32_t kFaceSize = 468;
constexpr int32_t kCenter = kFaceSize / 2;

constexpr int32_t kLcdOuterX = 72;
constexpr int32_t kLcdOuterY = 113;
constexpr int32_t kLcdOuterW = 324;
constexpr int32_t kLcdOuterH = 242;

constexpr int32_t kLcdCanvasX = 78;
constexpr int32_t kLcdCanvasY = 119;
constexpr int32_t kLcdCanvasW = 312;
constexpr int32_t kLcdCanvasH = 230;

constexpr int32_t kWingW = 42;
constexpr int32_t kWingH = 84;
constexpr int32_t kLeftWingX = 27;
constexpr int32_t kRightWingX = 399;
constexpr int32_t kWingY = 192;

constexpr int32_t kWeatherBayX = 140;
constexpr int32_t kWeatherBayY = 398;
constexpr int32_t kWeatherBayW = 188;
constexpr int32_t kWeatherBayH = 29;

constexpr float kPi = 3.14159265f;

struct PointF {
    float x;
    float y;
};

struct Rgb {
    uint8_t r;
    uint8_t g;
    uint8_t b;
};

constexpr Rgb kBlack = {0, 0, 0};
constexpr Rgb kBlueOuter = {42, 120, 244};
constexpr Rgb kBlueInner = {36, 108, 228};
constexpr Rgb kBlueDark = {22, 70, 152};
constexpr Rgb kRedPtr = {230, 56, 48};
constexpr Rgb kGoldBrand = {232, 182, 66};
constexpr Rgb kWhiteFrame = {216, 222, 228};
constexpr Rgb kPillBg = {7, 13, 23};

constexpr Rgb kLcdBgNormal = {205, 211, 203};
constexpr Rgb kLcdInkNormal = {24, 30, 36};
constexpr Rgb kLcdGhostNormal = {152, 160, 151};
constexpr Rgb kLcdBevelDark = {112, 118, 110};
constexpr Rgb kLcdBevelLight = {226, 232, 224};

constexpr Rgb kLcdBgEl = {76, 224, 236};
constexpr Rgb kLcdInkEl = {6, 26, 34};
constexpr Rgb kLcdGhostEl = {50, 174, 186};
constexpr Rgb kLcdBevelElDark = {36, 148, 162};
constexpr Rgb kLcdBevelElLight = {144, 245, 252};

uint16_t * s_chrome_buf = nullptr;
uint16_t * s_lcd_buf = nullptr;
uint16_t * s_lcd_static_pool[3][2] = {};
uint16_t * s_lcd_static_buf = nullptr;
uint16_t * s_left_wing_buf = nullptr;
uint16_t * s_right_wing_buf = nullptr;
uint16_t * s_weather_buf = nullptr;
void (*s_row3_tap_cb)(bool right_side) = nullptr;

uint8_t lcd_static_kind(FaceMode mode) {
    if (mode == FaceMode::System) return 0U;
    if (mode == FaceMode::Clock) return 1U;
    return 2U;
}

struct PartialRectList {
    lv_area_t rects[8];
    int count = 0;

    void add_local(int32_t px0, int32_t py0, int32_t pw, int32_t ph) {
        if (count >= 8 || pw <= 0 || ph <= 0) return;
        rects[count].x1 = kLcdCanvasX + px0;
        rects[count].y1 = kLcdCanvasY + py0;
        rects[count].x2 = kLcdCanvasX + px0 + pw - 1;
        rects[count].y2 = kLcdCanvasY + py0 + ph - 1;
        ++count;
    }
};

struct LcdFastKey {
    bool valid = false;
    FaceMode mode = FaceMode::Clock;
    bool el_on = false;
    bool aod = false;
    bool seg_test = false;
    bool time_valid = false;
    bool stw_run = false;
    bool tmr_run = false;
    uint8_t hour = 0;
    uint8_t minute = 0;
    uint8_t weekday = 0;
    uint8_t day = 0;
    uint8_t bat_pct = 0;
    bool bat_valid = false;
    bool bat_chg = false;
    uint8_t forecast_page = 0;
    bool bell = false;
    bool alarm_en = false;
    uint8_t alarm_h = 0;
    uint8_t alarm_m = 0;
    bool alarm_ring = false;
    bool quiet_h = false;
    bool timer_fin = false;
    uint8_t timer_preset = 0;
    uint8_t lap_count = 0;
    uint8_t lap_view = 0;
    uint32_t lap_ms = 0;
    uint16_t timer_end_min = 0;
    uint8_t bar_blocks = 0;
    bool bar_lit = false;
    char big[4] = {};
    bool colon = false;
    char sec[2] = {};
    uint32_t wx_key = 0;
};
LcdFastKey s_prev_lcd;
bool s_outer_sig_valid = false;
uint32_t s_prev_outer_sig = 0;

struct UiStyleCache {
    bool valid = false;
    bool el = false;
    bool left_wifi = false;
    bool right_imu = false;
    bool temp_fc = false;
    bool badge_small = false;
};
UiStyleCache s_style_cache;

void reset_static_flags() {
    s_outer_sig_valid = false;
    s_style_cache = UiStyleCache{};
}

struct DigitSpriteCache {
    static constexpr int kGlyphCount = 12;  // '0'..'9', '-', ' '
    static constexpr int32_t kBigOx = -2;
    static constexpr int32_t kBigOy = -2;
    static constexpr int32_t kBigW = 52;
    static constexpr int32_t kBigH = 88;
    static constexpr int32_t kSecOx = -1;
    static constexpr int32_t kSecOy = -1;
    static constexpr int32_t kSecW = 30;
    static constexpr int32_t kSecH = 48;

    bool built[2] = {false, false};
    uint16_t * big[2] = {nullptr, nullptr};
    uint16_t * sec[2] = {nullptr, nullptr};
};
DigitSpriteCache s_digit_sprites;

lv_obj_t * s_root = nullptr;
lv_obj_t * s_chrome_canvas = nullptr;
lv_obj_t * s_lcd_canvas = nullptr;
lv_obj_t * s_left_wing_canvas = nullptr;
lv_obj_t * s_right_wing_canvas = nullptr;
lv_obj_t * s_weather_canvas = nullptr;
lv_obj_t * s_el_ring = nullptr;

lv_obj_t * s_casio_top_label = nullptr;
lv_obj_t * s_mode_top_label = nullptr;
lv_obj_t * s_brand_right_label = nullptr;
lv_obj_t * s_left_wing_label = nullptr;
lv_obj_t * s_right_wing_label = nullptr;
lv_obj_t * s_bottom_left_label = nullptr;
lv_obj_t * s_bottom_right_label = nullptr;
lv_obj_t * s_temp_pill_label = nullptr;
lv_obj_t * s_lcd_badge_label = nullptr;
lv_obj_t * s_lcd_el_label = nullptr;
lv_obj_t * s_lcd_humidity_pct_label = nullptr;
lv_obj_t * s_lcd_col1_tag = nullptr;
lv_obj_t * s_lcd_col2_tag = nullptr;
lv_obj_t * s_lcd_col3_tag = nullptr;

lv_obj_t * s_sys_group = nullptr;
lv_obj_t * s_sys_lines[5] = {};

FaceMode s_mode = FaceMode::Clock;
uint8_t s_forecast_page = 0;  // 0=NOW, 1=+3H, 2=+6H, 3=+12H.
bool s_el_on = false;
bool s_has_state = false;
State s_last_state;

bool s_wings_cached = false;
bool s_cached_wing_wifi = false;
bool s_cached_wing_bt = false;

bool s_wx_bay_cached = false;
WeatherBayKey s_cached_wx_key;
uint32_t s_wx_bay_render_count = 0;

uint16_t * alloc_rgb565_buffer(int32_t width, int32_t height) {
    const size_t bytes =
        static_cast<size_t>(width) * static_cast<size_t>(height) * sizeof(uint16_t);
#ifdef ARDUINO
    void * ptr = heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (ptr == nullptr) {
        ptr = heap_caps_malloc(bytes, MALLOC_CAP_8BIT);
    }
    return static_cast<uint16_t *>(ptr);
#else
    return static_cast<uint16_t *>(malloc(bytes));
#endif
}

inline uint16_t pack_rgb(uint8_t r, uint8_t g, uint8_t b) {
    return static_cast<uint16_t>(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3));
}

inline uint16_t pack_rgb(Rgb c) {
    return pack_rgb(c.r, c.g, c.b);
}

inline Rgb unpack_rgb(uint16_t px) {
    const uint8_t r5 = static_cast<uint8_t>((px >> 11) & 0x1F);
    const uint8_t g6 = static_cast<uint8_t>((px >> 5) & 0x3F);
    const uint8_t b5 = static_cast<uint8_t>(px & 0x1F);
    return {
        static_cast<uint8_t>((r5 << 3) | (r5 >> 2)),
        static_cast<uint8_t>((g6 << 2) | (g6 >> 4)),
        static_cast<uint8_t>((b5 << 3) | (b5 >> 2)),
    };
}

inline Rgb lerp_rgb(Rgb a, Rgb b, float t) {
    if (t <= 0.0f) return a;
    if (t >= 1.0f) return b;
    return {
        static_cast<uint8_t>(a.r + (b.r - a.r) * t + 0.5f),
        static_cast<uint8_t>(a.g + (b.g - a.g) * t + 0.5f),
        static_cast<uint8_t>(a.b + (b.b - a.b) * t + 0.5f),
    };
}

inline void blend_px(uint16_t * buf, int32_t w, int32_t h, int32_t x, int32_t y,
                     Rgb color, float alpha) {
    if (buf == nullptr || x < 0 || y < 0 || x >= w || y >= h || alpha <= 0.0f) {
        return;
    }
    if (alpha >= 0.995f) {
        buf[y * w + x] = pack_rgb(color);
        return;
    }
    const Rgb bg = unpack_rgb(buf[y * w + x]);
    buf[y * w + x] = pack_rgb(lerp_rgb(bg, color, alpha));
}

WATCH_HOT_FN void fill_buf(uint16_t * buf, int32_t w, int32_t h, Rgb color) {
    if (buf == nullptr) return;
    const uint16_t px = pack_rgb(color);
    const size_t count = static_cast<size_t>(w) * static_cast<size_t>(h);
    const uint32_t px2 = (static_cast<uint32_t>(px) << 16) | px;
    uint32_t * dst32 = reinterpret_cast<uint32_t *>(buf);
    const size_t pairs = count >> 1;
    for (size_t i = 0; i < pairs; ++i) {
        dst32[i] = px2;
    }
    if ((count & 1U) != 0U) {
        buf[count - 1] = px;
    }
}

WATCH_HOT_FN void fill_rect_aa(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                  float rw, float rh, Rgb color, float alpha = 1.0f) {
    const int32_t x0 = static_cast<int32_t>(floorf(x));
    const int32_t y0 = static_cast<int32_t>(floorf(y));
    const int32_t x1 = static_cast<int32_t>(ceilf(x + rw));
    const int32_t y1 = static_cast<int32_t>(ceilf(y + rh));
    for (int32_t py = y0; py <= y1; ++py) {
        if (py < 0 || py >= h) continue;
        const float cy = py + 0.5f;
        const float dy = fmaxf(y - cy, cy - (y + rh));
        for (int32_t px = x0; px <= x1; ++px) {
            if (px < 0 || px >= w) continue;
            const float cx = px + 0.5f;
            const float dx = fmaxf(x - cx, cx - (x + rw));
            const float d = fmaxf(dx, dy);
            if (d <= -0.5f) {
                blend_px(buf, w, h, px, py, color, alpha);
            } else if (d < 0.5f) {
                blend_px(buf, w, h, px, py, color, (0.5f - d) * alpha);
            }
        }
    }
}

void fill_round_rect(uint16_t * buf, int32_t w, int32_t h, int32_t rx, int32_t ry,
                     int32_t rw, int32_t rh, float radius, Rgb color) {
    const float x_min = static_cast<float>(rx);
    const float y_min = static_cast<float>(ry);
    const float x_max = static_cast<float>(rx + rw);
    const float y_max = static_cast<float>(ry + rh);
    const float r = fminf(radius, fminf(rw * 0.5f, rh * 0.5f));
    for (int32_t py = ry - 1; py <= ry + rh + 1; ++py) {
        if (py < 0 || py >= h) continue;
        const float cy = py + 0.5f;
        for (int32_t px = rx - 1; px <= rx + rw + 1; ++px) {
            if (px < 0 || px >= w) continue;
            const float cx = px + 0.5f;
            const float qx = fmaxf((x_min + r) - cx, cx - (x_max - r));
            const float qy = fmaxf((y_min + r) - cy, cy - (y_max - r));
            const float ux = fmaxf(qx, 0.0f);
            const float uy = fmaxf(qy, 0.0f);
            const float dist = sqrtf(ux * ux + uy * uy) + fminf(fmaxf(qx, qy), 0.0f) - r;
            if (dist <= -0.5f) {
                blend_px(buf, w, h, px, py, color, 1.0f);
            } else if (dist < 0.5f) {
                blend_px(buf, w, h, px, py, color, 0.5f - dist);
            }
        }
    }
}

WATCH_HOT_FN void stroke_round_rect(uint16_t * buf, int32_t w, int32_t h, float rx, float ry,
                       float rw, float rh, float radius, float thickness, Rgb color) {
    const float half_t = thickness * 0.5f;
    const float r = fminf(radius, fminf(rw * 0.5f, rh * 0.5f));
    const int32_t x0 = static_cast<int32_t>(floorf(rx - half_t - 1.0f));
    const int32_t y0 = static_cast<int32_t>(floorf(ry - half_t - 1.0f));
    const int32_t x1 = static_cast<int32_t>(ceilf(rx + rw + half_t + 1.0f));
    const int32_t y1 = static_cast<int32_t>(ceilf(ry + rh + half_t + 1.0f));
    for (int32_t py = y0; py <= y1; ++py) {
        if (py < 0 || py >= h) continue;
        const float cy = py + 0.5f;
        for (int32_t px = x0; px <= x1; ++px) {
            if (px < 0 || px >= w) continue;
            const float cx = px + 0.5f;
            const float qx = fmaxf((rx + r) - cx, cx - (rx + rw - r));
            const float qy = fmaxf((ry + r) - cy, cy - (ry + rh - r));
            const float ux = fmaxf(qx, 0.0f);
            const float uy = fmaxf(qy, 0.0f);
            const float sdf = sqrtf(ux * ux + uy * uy) + fminf(fmaxf(qx, qy), 0.0f) - r;
            const float edge = fabsf(sdf) - half_t;
            if (edge < 0.5f) {
                const float cov = edge <= -0.5f ? 1.0f : (0.5f - edge);
                blend_px(buf, w, h, px, py, color, cov);
            }
        }
    }
}

void fill_circle(uint16_t * buf, int32_t w, int32_t h, float cx, float cy,
                 float radius, Rgb color, float alpha = 1.0f) {
    const int32_t x0 = static_cast<int32_t>(floorf(cx - radius - 1.0f));
    const int32_t y0 = static_cast<int32_t>(floorf(cy - radius - 1.0f));
    const int32_t x1 = static_cast<int32_t>(ceilf(cx + radius + 1.0f));
    const int32_t y1 = static_cast<int32_t>(ceilf(cy + radius + 1.0f));
    for (int32_t py = y0; py <= y1; ++py) {
        if (py < 0 || py >= h) continue;
        const float dy = (py + 0.5f) - cy;
        for (int32_t px = x0; px <= x1; ++px) {
            if (px < 0 || px >= w) continue;
            const float dx = (px + 0.5f) - cx;
            const float dist = sqrtf(dx * dx + dy * dy) - radius;
            if (dist <= -0.5f) {
                blend_px(buf, w, h, px, py, color, alpha);
            } else if (dist < 0.5f) {
                blend_px(buf, w, h, px, py, color, (0.5f - dist) * alpha);
            }
        }
    }
}

float point_segment_dist(float px, float py, float x0, float y0, float x1, float y1) {
    const float dx = x1 - x0;
    const float dy = y1 - y0;
    const float len2 = dx * dx + dy * dy;
    if (len2 <= 1e-6f) {
        return sqrtf((px - x0) * (px - x0) + (py - y0) * (py - y0));
    }
    float t = ((px - x0) * dx + (py - y0) * dy) / len2;
    if (t < 0.0f) t = 0.0f;
    if (t > 1.0f) t = 1.0f;
    const float proj_x = x0 + t * dx;
    const float proj_y = y0 + t * dy;
    return sqrtf((px - proj_x) * (px - proj_x) + (py - proj_y) * (py - proj_y));
}

WATCH_HOT_FN void draw_capsule_line(uint16_t * buf, int32_t w, int32_t h, float x0, float y0,
                       float x1, float y1, float width, Rgb color,
                       float alpha = 1.0f) {
    const float half_w = width * 0.5f;
    const int32_t min_x = static_cast<int32_t>(floorf(fminf(x0, x1) - half_w - 1.0f));
    const int32_t max_x = static_cast<int32_t>(ceilf(fmaxf(x0, x1) + half_w + 1.0f));
    const int32_t min_y = static_cast<int32_t>(floorf(fminf(y0, y1) - half_w - 1.0f));
    const int32_t max_y = static_cast<int32_t>(ceilf(fmaxf(y0, y1) + half_w + 1.0f));
    for (int32_t py = min_y; py <= max_y; ++py) {
        if (py < 0 || py >= h) continue;
        const float cy = py + 0.5f;
        for (int32_t px = min_x; px <= max_x; ++px) {
            if (px < 0 || px >= w) continue;
            const float d = point_segment_dist(px + 0.5f, cy, x0, y0, x1, y1) - half_w;
            if (d <= -0.5f) {
                blend_px(buf, w, h, px, py, color, alpha);
            } else if (d < 0.5f) {
                blend_px(buf, w, h, px, py, color, (0.5f - d) * alpha);
            }
        }
    }
}

void draw_poly_outline(uint16_t * buf, int32_t w, int32_t h, const PointF * pts,
                       size_t count, float stroke_w, Rgb color,
                       float alpha = 1.0f) {
    for (size_t i = 0; i < count; ++i) {
        const PointF & a = pts[i];
        const PointF & b = pts[(i + 1) % count];
        draw_capsule_line(buf, w, h, a.x, a.y, b.x, b.y, stroke_w, color, alpha);
    }
}

WATCH_HOT_FN void fill_convex_poly(uint16_t * buf, int32_t w, int32_t h, const PointF * pts,
                      size_t count, Rgb color, float alpha = 1.0f) {
    if (buf == nullptr || count < 3 || count > 16 || alpha <= 0.0f) return;
    float min_x = pts[0].x;
    float max_x = pts[0].x;
    float min_y = pts[0].y;
    float max_y = pts[0].y;
    float cent_x = 0.0f;
    float cent_y = 0.0f;
    for (size_t i = 0; i < count; ++i) {
        if (pts[i].x < min_x) min_x = pts[i].x;
        if (pts[i].x > max_x) max_x = pts[i].x;
        if (pts[i].y < min_y) min_y = pts[i].y;
        if (pts[i].y > max_y) max_y = pts[i].y;
        cent_x += pts[i].x;
        cent_y += pts[i].y;
    }
    const float inv_n = 1.0f / static_cast<float>(count);
    cent_x *= inv_n;
    cent_y *= inv_n;

    // Precompute outward unit normals once per polygon (zero sqrtf in pixel loop).
    float nx[16];
    float ny[16];
    for (size_t i = 0; i < count; ++i) {
        const PointF & a = pts[i];
        const PointF & b = pts[(i + 1) % count];
        const float ex = b.x - a.x;
        const float ey = b.y - a.y;
        const float len = sqrtf(ex * ex + ey * ey);
        if (len <= 1e-6f) {
            nx[i] = 0.0f;
            ny[i] = 0.0f;
            continue;
        }
        float ux = -ey / len;
        float uy = ex / len;
        if (ux * (cent_x - a.x) + uy * (cent_y - a.y) > 0.0f) {
            ux = -ux;
            uy = -uy;
        }
        nx[i] = ux;
        ny[i] = uy;
    }

    int32_t ix0 = static_cast<int32_t>(floorf(min_x - 1.0f));
    int32_t ix1 = static_cast<int32_t>(ceilf(max_x + 1.0f));
    int32_t iy0 = static_cast<int32_t>(floorf(min_y - 1.0f));
    int32_t iy1 = static_cast<int32_t>(ceilf(max_y + 1.0f));
    if (ix0 < 0) ix0 = 0;
    if (iy0 < 0) iy0 = 0;
    if (ix1 >= w) ix1 = w - 1;
    if (iy1 >= h) iy1 = h - 1;

    const uint16_t solid_px = pack_rgb(color);
    const bool opaque = (alpha >= 0.995f);

    for (int32_t py = iy0; py <= iy1; ++py) {
        const float cy = py + 0.5f;
        uint16_t * row = buf + py * w;
        for (int32_t px = ix0; px <= ix1; ++px) {
            const float cx = px + 0.5f;
            float max_d = -1e9f;
            for (size_t i = 0; i < count; ++i) {
                const float d = nx[i] * (cx - pts[i].x) + ny[i] * (cy - pts[i].y);
                if (d > max_d) max_d = d;
            }
            if (max_d <= -0.5f) {
                if (opaque) {
                    row[px] = solid_px;
                } else {
                    blend_px(buf, w, h, px, py, color, alpha);
                }
            } else if (max_d < 0.5f) {
                blend_px(buf, w, h, px, py, color, (0.5f - max_d) * alpha);
            }
        }
    }
}

void draw_chamfer_pill_outline(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                               float pw, float ph, float cut, float stroke_w,
                               Rgb color) {
    const PointF pts[8] = {
        {x + cut, y},
        {x + pw - cut, y},
        {x + pw, y + cut},
        {x + pw, y + ph - cut},
        {x + pw - cut, y + ph},
        {x + cut, y + ph},
        {x, y + ph - cut},
        {x, y + cut},
    };
    draw_poly_outline(buf, w, h, pts, 8, stroke_w, color);
}

void fill_chamfer_pill(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                       float pw, float ph, float cut, Rgb color) {
    const PointF pts[8] = {
        {x + cut, y},
        {x + pw - cut, y},
        {x + pw, y + cut},
        {x + pw, y + ph - cut},
        {x + pw - cut, y + ph},
        {x + cut, y + ph},
        {x, y + ph - cut},
        {x, y + cut},
    };
    fill_convex_poly(buf, w, h, pts, 8, color);
}

// Draw authentic F-91W slanted gold model wordmark with smooth vector strokes.
void draw_casio_f91w_badge(uint16_t * buf, int32_t w, int32_t h) {
    const float top = 46.5f;
    const float mid = 53.5f;
    const float bot = 60.5f;
    const float lean = 2.8f;  // Top-right italic slant across height 14 px.
    const float sw = 2.4f;

    auto sl_line = [&](float x0, float y0, float x1, float y1) {
        auto skew = [&](float y) {
            return lean * ((bot - y) / (bot - top));
        };
        draw_capsule_line(buf, w, h, x0 + skew(y0), y0, x1 + skew(y1), y1, sw, kGoldBrand);
    };

    // 'F' (x = 247..257)
    sl_line(247.0f, top, 247.0f, bot);
    sl_line(247.0f, top, 257.0f, top);
    sl_line(247.0f, mid, 255.0f, mid);

    // '-' (x = 261..268)
    sl_line(261.0f, mid, 268.0f, mid);

    // '9' (x = 272..282)
    sl_line(272.0f, top, 282.0f, top);
    sl_line(272.0f, top, 272.0f, mid);
    sl_line(272.0f, mid, 282.0f, mid);
    sl_line(282.0f, top, 282.0f, bot);
    sl_line(272.5f, bot, 282.0f, bot);

    // '1' (x = 289..296)
    sl_line(289.0f, top + 2.2f, 293.0f, top);
    sl_line(293.0f, top, 293.0f, bot);
    sl_line(289.0f, bot, 296.5f, bot);

    // 'W' (x = 301..317)
    sl_line(301.0f, top, 304.5f, bot);
    sl_line(304.5f, bot, 309.0f, mid - 1.5f);
    sl_line(309.0f, mid - 1.5f, 313.5f, bot);
    sl_line(313.5f, bot, 317.0f, top);
}

void draw_chrome_canvas() {
    if (s_chrome_buf == nullptr) return;
    fill_buf(s_chrome_buf, kFaceSize, kFaceSize, kBlack);

    // Pure black OLED dial edge-to-edge (no simulated hardware bezel ring);
    // expand electric cobalt-blue chamfered octagonal canopy & wings to fill the 468x468 glass.
    auto draw_side_arcs = [&](float radius, float side_dy, float stroke_w, Rgb col) {
        const float start_deg = -asinf(side_dy / radius) * 180.0f / kPi;
        const float end_deg = asinf(side_dy / radius) * 180.0f / kPi;
        const int steps = 110;
        for (int s = 0; s < steps; ++s) {
            const float a0 = (start_deg + (end_deg - start_deg) * s / steps) * kPi / 180.0f;
            const float a1 = (start_deg + (end_deg - start_deg) * (s + 1) / steps) * kPi / 180.0f;
            draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize,
                              kCenter + cosf(a0) * radius, kCenter + sinf(a0) * radius,
                              kCenter + cosf(a1) * radius, kCenter + sinf(a1) * radius,
                              stroke_w, col);
            draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize,
                              kCenter - cosf(a0) * radius, kCenter + sinf(a0) * radius,
                              kCenter - cosf(a1) * radius, kCenter + sinf(a1) * radius,
                              stroke_w, col);
        }
    };

    // Outer continuous blue frame (r = 224 side arcs, y_top = 28, y_bot = 440).
    const float out_r = 224.0f;
    const float out_side_dy = 162.0f;  // y = 72 / 396
    const float out_side_x = sqrtf(out_r * out_r - out_side_dy * out_side_dy);
    const float out_flat_half = 96.0f;
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter - out_flat_half, 28.0f,
                      kCenter + out_flat_half, 28.0f, 4.2f, kBlueOuter);
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter - out_flat_half, 28.0f,
                      kCenter - out_side_x, 72.0f, 4.2f, kBlueOuter);
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter + out_flat_half, 28.0f,
                      kCenter + out_side_x, 72.0f, 4.2f, kBlueOuter);
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter - out_flat_half, 440.0f,
                      kCenter + out_flat_half, 440.0f, 4.2f, kBlueOuter);
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter - out_flat_half, 440.0f,
                      kCenter - out_side_x, 396.0f, 4.2f, kBlueOuter);
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter + out_flat_half, 440.0f,
                      kCenter + out_side_x, 396.0f, 4.2f, kBlueOuter);
    draw_side_arcs(out_r, out_side_dy, 4.2f, kBlueOuter);

    // Inner blue frame: top canopy chamber (y = 36..72), bottom weather chamber (y = 396..432), side r = 213.
    const float in_r = 213.0f;
    const float in_side_dy = 162.0f;  // Joins y = 72 and y = 396 crossbars seamlessly on circle r = 213.
    const float in_bar_half = sqrtf(in_r * in_r - in_side_dy * in_side_dy);
    const float in_flat_half = 91.0f;

    // Top inner canopy closed chamber.
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter - in_flat_half, 36.0f,
                      kCenter + in_flat_half, 36.0f, 3.0f, kBlueInner);
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter - in_flat_half, 36.0f,
                      kCenter - in_bar_half, 72.0f, 3.0f, kBlueInner);
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter + in_flat_half, 36.0f,
                      kCenter + in_bar_half, 72.0f, 3.0f, kBlueInner);
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter - in_bar_half, 72.0f,
                      kCenter + in_bar_half, 72.0f, 3.0f, kBlueInner);

    // Bottom inner weather chamber.
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter - in_bar_half, 396.0f,
                      kCenter + in_bar_half, 396.0f, 3.0f, kBlueInner);
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter - in_bar_half, 396.0f,
                      kCenter - in_flat_half, 432.0f, 3.0f, kBlueInner);
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter + in_bar_half, 396.0f,
                      kCenter + in_flat_half, 432.0f, 3.0f, kBlueInner);
    draw_capsule_line(s_chrome_buf, kFaceSize, kFaceSize, kCenter - in_flat_half, 432.0f,
                      kCenter + in_flat_half, 432.0f, 3.0f, kBlueInner);

    draw_side_arcs(in_r, in_side_dy, 3.0f, kBlueInner);

    // Custom slanted gold F-91W wordmark inside top canopy.
    draw_casio_f91w_badge(s_chrome_buf, kFaceSize, kFaceSize);

    // Red directional triangles aligned cleanly inside inner dial ring.
    const PointF tri_tl[3] = {{90.0f, 92.0f}, {104.0f, 85.5f}, {104.0f, 98.5f}};
    fill_convex_poly(s_chrome_buf, kFaceSize, kFaceSize, tri_tl, 3, kRedPtr);
    const PointF tri_bl[3] = {{90.0f, 376.0f}, {104.0f, 369.5f}, {104.0f, 382.5f}};
    fill_convex_poly(s_chrome_buf, kFaceSize, kFaceSize, tri_bl, 3, kRedPtr);
    const PointF tri_br[3] = {{378.0f, 376.0f}, {364.0f, 369.5f}, {364.0f, 382.5f}};
    fill_convex_poly(s_chrome_buf, kFaceSize, kFaceSize, tri_br, 3, kRedPtr);

    // Double-bordered rectangular LCD outer bezel at (72, 113, 324x242).
    stroke_round_rect(s_chrome_buf, kFaceSize, kFaceSize,
                      static_cast<float>(kLcdOuterX), static_cast<float>(kLcdOuterY),
                      static_cast<float>(kLcdOuterW), static_cast<float>(kLcdOuterH),
                      14.0f, 2.4f, kWhiteFrame);
    stroke_round_rect(s_chrome_buf, kFaceSize, kFaceSize,
                      static_cast<float>(kLcdOuterX + 4),
                      static_cast<float>(kLcdOuterY + 4),
                      static_cast<float>(kLcdOuterW - 8),
                      static_cast<float>(kLcdOuterH - 8),
                      10.5f, 1.5f, {138, 146, 154});
}

// Tapered 6-point hexagonal 7-segment renderer (solid or hollow ghost outline).
void draw_7seg_digit(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                     float dw, float dh, float seg_w, uint8_t mask,
                     bool draw_ghost, Rgb on_col, Rgb ghost_col,
                     float outline_w = 1.0f) {
    const float ht = seg_w * 0.5f;
    const float gap = fmaxf(0.8f, seg_w * 0.22f);
    const float mid_y = y + dh * 0.5f;
    const float top_cy = y + ht;
    const float bot_cy = y + dh - ht;
    const float left_cx = x + ht;
    const float right_cx = x + dw - ht;

    auto emit_horiz = [&](float cy, bool lit) {
        const float hx0 = left_cx + gap;
        const float hx1 = right_cx - gap;
        if (hx1 <= hx0 + ht * 2.0f) return;
        const PointF poly[6] = {
            {hx0, cy},
            {hx0 + ht, cy - ht},
            {hx1 - ht, cy - ht},
            {hx1, cy},
            {hx1 - ht, cy + ht},
            {hx0 + ht, cy + ht},
        };
        if (lit) {
            fill_convex_poly(buf, w, h, poly, 6, on_col);
        } else if (draw_ghost) {
            draw_poly_outline(buf, w, h, poly, 6, outline_w, ghost_col, 0.44f);
        }
    };

    auto emit_vert = [&](float cx, float vy0, float vy1, bool lit) {
        const float y0 = vy0 + gap;
        const float y1 = vy1 - gap;
        if (y1 <= y0 + ht * 2.0f) return;
        const PointF poly[6] = {
            {cx, y0},
            {cx + ht, y0 + ht},
            {cx + ht, y1 - ht},
            {cx, y1},
            {cx - ht, y1 - ht},
            {cx - ht, y0 + ht},
        };
        if (lit) {
            fill_convex_poly(buf, w, h, poly, 6, on_col);
        } else if (draw_ghost) {
            draw_poly_outline(buf, w, h, poly, 6, outline_w, ghost_col, 0.44f);
        }
    };

    // Bit order: A(0), B(1), C(2), D(3), E(4), F(5), G(6).
    emit_horiz(top_cy, (mask & 0x01) != 0);
    emit_vert(right_cx, top_cy, mid_y, (mask & 0x02) != 0);
    emit_vert(right_cx, mid_y, bot_cy, (mask & 0x04) != 0);
    emit_horiz(bot_cy, (mask & 0x08) != 0);
    emit_vert(left_cx, mid_y, bot_cy, (mask & 0x10) != 0);
    emit_vert(left_cx, top_cy, mid_y, (mask & 0x20) != 0);
    emit_horiz(mid_y, (mask & 0x40) != 0);
}

uint8_t seven_seg_mask_for_char(char ch) {
    switch (ch) {
        case '0': return 0x3F;
        case '1': return 0x06;
        case '2': return 0x5B;
        case '3': return 0x4F;
        case '4': return 0x66;
        case '5': return 0x6D;
        case '6': return 0x7D;
        case '7': return 0x07;
        case '8': return 0x7F;
        case '9': return 0x6F;
        case 'A': return 0x77;
        case 'C': return 0x39;
        case 'F': return 0x71;
        case 'I': return 0x06;
        case 'L': return 0x38;
        case 'O': return 0x3F;
        case 'S': return 0x6D;
        case 'n': return 0x54;
        case 'o': return 0x5C;
        case '-': return 0x40;
        case ' ': return 0x00;
        default: return 0x00;
    }
}

// 14-segment alphanumeric mask for sharp Casio weekday names (SUN..SAT) and tags.
// Bits: 0:A, 1:B, 2:C, 3:D, 4:E, 5:F, 6:G1(L), 7:G2(R), 8:H(TL diag),
//       9:I(T vert), 10:J(TR diag), 11:K(BL diag), 12:L(B vert), 13:M(BR diag).
uint16_t fourteen_seg_mask(char ch) {
    switch (ch) {
        case 'A': return (1 << 0) | (1 << 1) | (1 << 2) | (1 << 4) | (1 << 5) | (1 << 6) | (1 << 7);
        case 'D': return (1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 9) | (1 << 12);
        case 'E': return (1 << 0) | (1 << 3) | (1 << 4) | (1 << 5) | (1 << 6);
        case 'F': return (1 << 0) | (1 << 4) | (1 << 5) | (1 << 6);
        case 'H': return (1 << 1) | (1 << 2) | (1 << 4) | (1 << 5) | (1 << 6) | (1 << 7);
        case 'I': return (1 << 0) | (1 << 3) | (1 << 9) | (1 << 12);
        case 'M': return (1 << 1) | (1 << 2) | (1 << 4) | (1 << 5) | (1 << 8) | (1 << 10);
        case 'N': return (1 << 1) | (1 << 2) | (1 << 4) | (1 << 5) | (1 << 8) | (1 << 13);
        case 'O': return (1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5);
        case 'R': return (1 << 0) | (1 << 1) | (1 << 4) | (1 << 5) | (1 << 6) | (1 << 7) | (1 << 13);
        case 'S': return (1 << 0) | (1 << 2) | (1 << 3) | (1 << 5) | (1 << 6) | (1 << 7);
        case 'T': return (1 << 0) | (1 << 9) | (1 << 12);
        case 'U': return (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5);
        case 'W': return (1 << 1) | (1 << 2) | (1 << 4) | (1 << 5) | (1 << 11) | (1 << 13);
        case '-': return (1 << 6) | (1 << 7);
        default: return 0;
    }
}

void draw_14seg_char(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                     float cw, float ch, float stroke_w, char ch_in,
                     Rgb on_col, Rgb ghost_col) {
    const uint16_t mask = fourteen_seg_mask(ch_in);
    const float inset = stroke_w * 0.55f;
    const float lx = x + inset;
    const float rx = x + cw - inset;
    const float mx = x + cw * 0.5f;
    const float ty = y + inset;
    const float my = y + ch * 0.5f;
    const float by = y + ch - inset;
    const float gap = stroke_w * 0.5f;

    struct SegDef {
        float x0, y0, x1, y1;
    };
    const SegDef segs[14] = {
        {lx + gap, ty, rx - gap, ty},                   // 0: A
        {rx, ty + gap, rx, my - gap},                   // 1: B
        {rx, my + gap, rx, by - gap},                   // 2: C
        {lx + gap, by, rx - gap, by},                   // 3: D
        {lx, my + gap, lx, by - gap},                   // 4: E
        {lx, ty + gap, lx, my - gap},                   // 5: F
        {lx + gap, my, mx - gap, my},                   // 6: G1
        {mx + gap, my, rx - gap, my},                   // 7: G2
        {lx + gap * 1.4f, ty + gap * 1.5f, mx - gap, my - gap * 1.3f},  // 8: H
        {mx, ty + gap, mx, my - gap},                   // 9: I
        {rx - gap * 1.4f, ty + gap * 1.5f, mx + gap, my - gap * 1.3f},  // 10: J
        {lx + gap * 1.4f, by - gap * 1.5f, mx - gap, my + gap * 1.3f},  // 11: K
        {mx, my + gap, mx, by - gap},                   // 12: L
        {rx - gap * 1.4f, by - gap * 1.5f, mx + gap, my + gap * 1.3f},  // 13: M
    };

    // Draw crisp active segments cleanly without wireframe clutter on small weekday glyphs.
    for (int i = 0; i < 14; ++i) {
        if ((mask & (1U << i)) == 0) continue;
        draw_capsule_line(buf, w, h, segs[i].x0, segs[i].y0, segs[i].x1,
                          segs[i].y1, stroke_w, on_col, 1.0f);
    }
    (void)ghost_col;
}

void draw_lcd_battery_icon(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                           uint8_t percent, bool valid, bool charging, Rgb ink, Rgb ghost) {
    // Casio 3-cell battery icon (30x15) + optional lightning bolt when charging.
    draw_capsule_line(buf, w, h, x, y, x + 26.5f, y, 1.8f, ink);
    draw_capsule_line(buf, w, h, x + 26.5f, y, x + 26.5f, y + 14.0f, 1.8f, ink);
    draw_capsule_line(buf, w, h, x + 26.5f, y + 14.0f, x, y + 14.0f, 1.8f, ink);
    draw_capsule_line(buf, w, h, x, y + 14.0f, x, y, 1.8f, ink);
    fill_rect_aa(buf, w, h, x + 28.0f, y + 4.0f, 3.0f, 6.0f, ink);

    const int bars = !valid ? 0 : (percent >= 70 ? 3 : (percent >= 35 ? 2 : (percent >= 10 ? 1 : 0)));
    for (int b = 0; b < 3; ++b) {
        const float bx = x + 3.5f + b * 7.0f;
        fill_rect_aa(buf, w, h, bx, y + 3.0f, 5.2f, 8.0f,
                     b < bars ? ink : ghost, b < bars ? 1.0f : 0.45f);
    }
    if (charging) {
        const float bx = x + 34.0f;
        draw_capsule_line(buf, w, h, bx + 4.0f, y + 0.5f, bx + 0.5f, y + 7.2f, 1.8f, ink);
        draw_capsule_line(buf, w, h, bx + 0.5f, y + 7.2f, bx + 5.0f, y + 7.2f, 1.7f, ink);
        draw_capsule_line(buf, w, h, bx + 5.0f, y + 7.2f, bx + 1.5f, y + 13.8f, 1.8f, ink);
    }
}

void draw_lcd_bell_icon(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                        Rgb ink) {
    fill_circle(buf, w, h, x + 4.5f, y + 4.0f, 3.2f, ink);
    fill_rect_aa(buf, w, h, x + 1.2f, y + 4.2f, 6.6f, 4.2f, ink);
    fill_rect_aa(buf, w, h, x + 0.2f, y + 7.8f, 8.6f, 1.6f, ink);
    fill_circle(buf, w, h, x + 4.5f, y + 10.6f, 1.3f, ink);
}

void draw_lcd_alarm_icon(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                         Rgb ink) {
    // Classic Casio (((•))) alarm wavebars glyph.
    for (int bar = 0; bar < 4; ++bar) {
        const float bx = x + static_cast<float>(bar) * 3.0f;
        const float top = y + 3.8f - static_cast<float>(bar) * 1.1f;
        const float bot = y + 6.8f + static_cast<float>(bar) * 1.1f;
        draw_capsule_line(buf, w, h, bx, top, bx, bot, 1.4f, ink);
    }
}

void draw_mini_2digit(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                      bool valid, uint8_t value, Rgb ink, Rgb ghost) {
    char chars[3] = {'-', '-', '\0'};
    if (valid) {
        snprintf(chars, sizeof(chars), "%02u", static_cast<unsigned>(value % 100U));
    }
    const float dw = 11.5f;
    const float dh = 22.0f;
    const float sw = 2.4f;
    draw_7seg_digit(buf, w, h, x, y + 2.0f, dw, dh, sw,
                    seven_seg_mask_for_char(chars[0]), false, ink, ghost, 0.7f);
    draw_7seg_digit(buf, w, h, x + 14.0f, y + 2.0f, dw, dh, sw,
                    seven_seg_mask_for_char(chars[1]), false, ink, ghost, 0.7f);
}

void draw_lcd_droplet_icon(uint16_t * buf, int32_t w, int32_t h, float cx, float cy,
                           Rgb ink) {
    // Bold Casio LCD droplet + crest icon.
    fill_circle(buf, w, h, cx, cy + 4.0f, 7.0f, ink);
    const PointF tip[3] = {
        {cx, cy - 9.5f},
        {cx - 6.4f, cy + 2.5f},
        {cx + 6.4f, cy + 2.5f},
    };
    fill_convex_poly(buf, w, h, tip, 3, ink);
    draw_capsule_line(buf, w, h, cx - 3.0f, cy + 1.8f, cx - 2.2f, cy + 5.8f, 1.8f,
                      s_el_on ? kLcdBgEl : kLcdBgNormal);
}

void draw_lcd_sunrise_icon(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                           Rgb ink) {
    draw_capsule_line(buf, w, h, x, y + 13.5f, x + 17.5f, y + 13.5f, 1.8f, ink);
    fill_circle(buf, w, h, x + 8.8f, y + 11.8f, 4.8f, ink);
    fill_rect_aa(buf, w, h, x + 2.5f, y + 14.2f, 13.0f, 5.0f,
                 s_el_on ? kLcdBgEl : kLcdBgNormal);
    draw_capsule_line(buf, w, h, x + 8.8f, y + 1.2f, x + 8.8f, y + 5.0f, 1.7f, ink);
    draw_capsule_line(buf, w, h, x + 2.4f, y + 4.0f, x + 5.0f, y + 6.8f, 1.6f, ink);
    draw_capsule_line(buf, w, h, x + 15.2f, y + 4.0f, x + 12.6f, y + 6.8f, 1.6f, ink);
}

void draw_lcd_sunset_icon(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                          Rgb ink) {
    draw_capsule_line(buf, w, h, x, y + 11.5f, x + 17.5f, y + 11.5f, 1.8f, ink);
    fill_circle(buf, w, h, x + 8.8f, y + 10.2f, 4.6f, ink);
    fill_rect_aa(buf, w, h, x + 2.5f, y + 12.2f, 13.0f, 5.0f,
                 s_el_on ? kLcdBgEl : kLcdBgNormal);
    draw_capsule_line(buf, w, h, x + 8.8f, y + 1.0f, x + 8.8f, y + 5.0f, 1.7f, ink);
    draw_capsule_line(buf, w, h, x + 6.4f, y + 3.2f, x + 8.8f, y + 5.6f, 1.6f, ink);
    draw_capsule_line(buf, w, h, x + 11.2f, y + 3.2f, x + 8.8f, y + 5.6f, 1.6f, ink);
}

void draw_lcd_wind_or_rain_icon(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                                bool rain_mode, Rgb ink) {
    if (rain_mode) {
        fill_circle(buf, w, h, x + 6.2f, y + 8.0f, 4.6f, ink);
        fill_circle(buf, w, h, x + 11.5f, y + 5.8f, 5.5f, ink);
        fill_circle(buf, w, h, x + 16.8f, y + 8.2f, 4.2f, ink);
        fill_rect_aa(buf, w, h, x + 5.2f, y + 8.0f, 12.5f, 4.6f, ink);
        draw_capsule_line(buf, w, h, x + 5.8f, y + 15.0f, x + 4.0f, y + 19.0f, 1.7f, ink);
        draw_capsule_line(buf, w, h, x + 11.5f, y + 15.0f, x + 9.7f, y + 19.0f, 1.7f, ink);
        draw_capsule_line(buf, w, h, x + 17.2f, y + 15.0f, x + 15.4f, y + 19.0f, 1.7f, ink);
    } else {
        draw_capsule_line(buf, w, h, x, y + 4.5f, x + 16.5f, y + 4.5f, 1.9f, ink);
        draw_capsule_line(buf, w, h, x + 14.0f, y + 1.8f, x + 17.0f, y + 4.5f, 1.8f, ink);
        draw_capsule_line(buf, w, h, x + 2.5f, y + 10.0f, x + 20.5f, y + 10.0f, 1.9f, ink);
        draw_capsule_line(buf, w, h, x, y + 15.2f, x + 14.0f, y + 15.2f, 1.9f, ink);
        draw_capsule_line(buf, w, h, x + 12.2f, y + 18.0f, x + 14.6f, y + 15.2f, 1.8f, ink);
    }
}

void draw_mini_pair(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                    bool valid, uint8_t left_val, uint8_t right_val,
                    Rgb ink, Rgb ghost) {
    char text[6] = "--:--";
    if (valid) {
        snprintf(text, sizeof(text), "%02u:%02u",
                 static_cast<unsigned>(left_val % 100U),
                 static_cast<unsigned>(right_val % 100U));
    }
    const float dw = 12.5f;
    const float dh = 24.0f;
    const float sw = 2.6f;
    draw_7seg_digit(buf, w, h, x + 0.0f, y, dw, dh, sw, seven_seg_mask_for_char(text[0]), false, ink, ghost, 0.7f);
    draw_7seg_digit(buf, w, h, x + 15.0f, y, dw, dh, sw, seven_seg_mask_for_char(text[1]), false, ink, ghost, 0.7f);
    fill_rect_aa(buf, w, h, x + 29.5f, y + 6.8f, 2.5f, 2.5f, valid ? ink : ghost);
    fill_rect_aa(buf, w, h, x + 29.5f, y + 15.0f, 2.5f, 2.5f, valid ? ink : ghost);
    draw_7seg_digit(buf, w, h, x + 34.5f, y, dw, dh, sw, seven_seg_mask_for_char(text[3]), false, ink, ghost, 0.7f);
    draw_7seg_digit(buf, w, h, x + 49.5f, y, dw, dh, sw, seven_seg_mask_for_char(text[4]), false, ink, ghost, 0.7f);
}

void draw_mini_hhmm(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                    bool valid, uint16_t minute_of_day, Rgb ink, Rgb ghost) {
    draw_mini_pair(buf, w, h, x, y, valid,
                   static_cast<uint8_t>((minute_of_day / 60U) % 24U),
                   static_cast<uint8_t>(minute_of_day % 60U), ink, ghost);
}

void draw_mini_3digit(uint16_t * buf, int32_t w, int32_t h, float x, float y,
                      bool valid, uint16_t value, Rgb ink, Rgb ghost) {
    char chars[4] = {'-', '-', '-', '\0'};
    if (valid) {
        const uint16_t clamped = value > 999U ? 999U : value;
        if (clamped >= 100U) {
            snprintf(chars, sizeof(chars), "%3u", static_cast<unsigned>(clamped));
        } else {
            snprintf(chars, sizeof(chars), " %2u", static_cast<unsigned>(clamped));
        }
    }
    const float dw = 12.5f;
    const float dh = 24.0f;
    const float sw = 2.6f;
    for (int i = 0; i < 3; ++i) {
        draw_7seg_digit(buf, w, h, x + i * 15.0f, y, dw, dh, sw,
                        seven_seg_mask_for_char(chars[i]), false, ink, ghost, 0.7f);
    }
}

constexpr float kBigDigitX[4] = {10.0f, 64.0f, 131.0f, 185.0f};
constexpr float kBigDigitW = 47.0f;
constexpr float kBigDigitH = 84.0f;
constexpr float kBigDigitT = 9.0f;
constexpr float kBigDigitY = 58.0f;

constexpr float kSecDigitX[2] = {241.0f, 273.0f};
constexpr float kSecDigitW = 27.0f;
constexpr float kSecDigitH = 44.0f;
constexpr float kSecDigitT = 5.0f;
constexpr float kSecDigitY = kBigDigitY + kBigDigitH - kSecDigitH;

void draw_row4_bar_range(uint16_t * buf, int from_block, int to_block, Rgb ink) {
    for (int b = from_block; b <= to_block; ++b) {
        const float bx = 10.0f + static_cast<float>(b) * 12.2f;
        stroke_round_rect(buf, kLcdCanvasW, kLcdCanvasH, bx, 203.0f, 9.5f, 14.0f,
                          0.6f, 1.1f, ink);
        fill_rect_aa(buf, kLcdCanvasW, kLcdCanvasH, bx + 2.2f, 205.2f,
                     5.1f, 9.6f, ink);
    }
}

void draw_big_colon(uint16_t * buf, bool colon_lit, Rgb ink, Rgb ghost) {
    fill_rect_aa(buf, kLcdCanvasW, kLcdCanvasH, 117.0f, kBigDigitY + 20.0f, 8.0f, 8.0f,
                 colon_lit ? ink : ghost, colon_lit ? 1.0f : 0.45f);
    fill_rect_aa(buf, kLcdCanvasW, kLcdCanvasH, 117.0f, kBigDigitY + 54.0f, 8.0f, 8.0f,
                 colon_lit ? ink : ghost, colon_lit ? 1.0f : 0.45f);
}

void restore_lcd_rect(int32_t px0, int32_t py0, int32_t pw, int32_t ph) {
    if (s_lcd_buf == nullptr || s_lcd_static_buf == nullptr) return;
    for (int32_t r = 0; r < ph; ++r) {
        const int32_t off = (py0 + r) * kLcdCanvasW + px0;
        memcpy(s_lcd_buf + off, s_lcd_static_buf + off,
               static_cast<size_t>(pw) * sizeof(uint16_t));
    }
}

int digit_cache_index(char ch) {
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch == '-') return 10;
    if (ch == ' ') return 11;
    return -1;
}

void build_digit_bank(uint16_t * bank, int32_t w, int32_t h, int32_t ox, int32_t oy,
                      float dw, float dh, float seg_w, float outline_w,
                      Rgb bg, Rgb ink, Rgb ghost) {
    static constexpr char kChars[DigitSpriteCache::kGlyphCount] = {
        '0', '1', '2', '3', '4', '5', '6', '7', '8', '9', '-', ' '
    };
    const size_t glyph_pixels = static_cast<size_t>(w) * static_cast<size_t>(h);
    fill_buf(bank, w, h * DigitSpriteCache::kGlyphCount, bg);
    const float fx = static_cast<float>(-ox);
    const float fy = static_cast<float>(-oy);
    for (int g = 0; g < DigitSpriteCache::kGlyphCount; ++g) {
        uint16_t * slot = bank + static_cast<size_t>(g) * glyph_pixels;
        draw_7seg_digit(slot, w, h, fx, fy, dw, dh, seg_w,
                        0x00, true, ink, ghost, outline_w);
        draw_7seg_digit(slot, w, h, fx, fy, dw, dh, seg_w,
                        seven_seg_mask_for_char(kChars[g]), false, ink, ghost, outline_w);
    }
}

void ensure_digit_sprites(bool el_on) {
    const int idx = el_on ? 1 : 0;
    if (s_digit_sprites.built[idx]) return;
    const Rgb bg = el_on ? kLcdBgEl : kLcdBgNormal;
    const Rgb ink = el_on ? kLcdInkEl : kLcdInkNormal;
    const Rgb ghost = el_on ? kLcdGhostEl : kLcdGhostNormal;

    if (s_digit_sprites.big[idx] == nullptr) {
        s_digit_sprites.big[idx] = alloc_rgb565_buffer(
            DigitSpriteCache::kBigW,
            DigitSpriteCache::kBigH * DigitSpriteCache::kGlyphCount);
    }
    if (s_digit_sprites.big[idx] != nullptr) {
        build_digit_bank(s_digit_sprites.big[idx],
                         DigitSpriteCache::kBigW, DigitSpriteCache::kBigH,
                         DigitSpriteCache::kBigOx, DigitSpriteCache::kBigOy,
                         kBigDigitW, kBigDigitH, kBigDigitT, 1.05f, bg, ink, ghost);
    }

    if (s_digit_sprites.sec[idx] == nullptr) {
        s_digit_sprites.sec[idx] = alloc_rgb565_buffer(
            DigitSpriteCache::kSecW,
            DigitSpriteCache::kSecH * DigitSpriteCache::kGlyphCount);
    }
    if (s_digit_sprites.sec[idx] != nullptr) {
        build_digit_bank(s_digit_sprites.sec[idx],
                         DigitSpriteCache::kSecW, DigitSpriteCache::kSecH,
                         DigitSpriteCache::kSecOx, DigitSpriteCache::kSecOy,
                         kSecDigitW, kSecDigitH, kSecDigitT, 0.9f, bg, ink, ghost);
    }
    s_digit_sprites.built[idx] = true;
}

WATCH_HOT_FN void blit_lcd_sprite(int32_t dst_x, int32_t dst_y, const uint16_t * bank,
                     int glyph_idx, int32_t w, int32_t h) {
    const uint16_t * src = bank + static_cast<size_t>(glyph_idx) * w * h;
    const size_t row_bytes = static_cast<size_t>(w) * sizeof(uint16_t);
    for (int32_t r = 0; r < h; ++r) {
        memcpy(s_lcd_buf + (dst_y + r) * kLcdCanvasW + dst_x,
               src + r * w, row_bytes);
    }
}

void draw_cached_big_digit(int slot, char ch, bool el_on, Rgb ink, Rgb ghost,
                           bool restore_if_uncached, int32_t r_px0, int32_t r_pw) {
    const int cache_idx = digit_cache_index(ch);
    const uint16_t * bank = s_digit_sprites.big[el_on ? 1 : 0];
    if (cache_idx >= 0 && bank != nullptr) {
        blit_lcd_sprite(static_cast<int32_t>(kBigDigitX[slot]) + DigitSpriteCache::kBigOx,
                        static_cast<int32_t>(kBigDigitY) + DigitSpriteCache::kBigOy,
                        bank, cache_idx,
                        DigitSpriteCache::kBigW, DigitSpriteCache::kBigH);
        return;
    }
    if (restore_if_uncached) {
        restore_lcd_rect(r_px0, 55, r_pw, 90);
    }
    draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, kBigDigitX[slot],
                    kBigDigitY, kBigDigitW, kBigDigitH, kBigDigitT,
                    seven_seg_mask_for_char(ch), false, ink, ghost, 1.05f);
}

void draw_cached_sec_digit(int slot, char ch, bool el_on, Rgb ink, Rgb ghost,
                           bool restore_if_uncached, int32_t r_px0, int32_t r_pw) {
    const int cache_idx = digit_cache_index(ch);
    const uint16_t * bank = s_digit_sprites.sec[el_on ? 1 : 0];
    if (cache_idx >= 0 && bank != nullptr) {
        blit_lcd_sprite(static_cast<int32_t>(kSecDigitX[slot]) + DigitSpriteCache::kSecOx,
                        static_cast<int32_t>(kSecDigitY) + DigitSpriteCache::kSecOy,
                        bank, cache_idx,
                        DigitSpriteCache::kSecW, DigitSpriteCache::kSecH);
        return;
    }
    if (restore_if_uncached) {
        restore_lcd_rect(r_px0, 95, r_pw, 50);
    }
    draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, kSecDigitX[slot],
                    kSecDigitY, kSecDigitW, kSecDigitH, kSecDigitT,
                    seven_seg_mask_for_char(ch), false, ink, ghost, 0.9f);
}

void render_lcd_static_backdrop(uint16_t * dst, uint8_t kind, bool el_on) {
    const Rgb bg = el_on ? kLcdBgEl : kLcdBgNormal;
    const Rgb ink = el_on ? kLcdInkEl : kLcdInkNormal;
    const Rgb ghost = el_on ? kLcdGhostEl : kLcdGhostNormal;
    const Rgb bev_dark = el_on ? kLcdBevelElDark : kLcdBevelDark;
    const Rgb bev_light = el_on ? kLcdBevelElLight : kLcdBevelLight;

    fill_buf(dst, kLcdCanvasW, kLcdCanvasH, bg);
    fill_rect_aa(dst, kLcdCanvasW, kLcdCanvasH, 0.0f, 0.0f,
                 static_cast<float>(kLcdCanvasW), 3.0f, bev_dark, 0.45f);
    fill_rect_aa(dst, kLcdCanvasW, kLcdCanvasH, 0.0f,
                 static_cast<float>(kLcdCanvasH - 3), static_cast<float>(kLcdCanvasW),
                 3.0f, bev_light, 0.55f);

    if (kind == 0U) {
        draw_capsule_line(dst, kLcdCanvasW, kLcdCanvasH, 12.0f, 56.0f, 300.0f, 56.0f,
                          1.6f, ink, 0.55f);
    } else {
        if (kind == 1U) {
            draw_7seg_digit(dst, kLcdCanvasW, kLcdCanvasH, 58.0f, 10.0f, 12.0f, 40.0f, 3.2f,
                            0x00, true, ink, ghost, 0.65f);
        }
        for (int i = 0; i < 4; ++i) {
            draw_7seg_digit(dst, kLcdCanvasW, kLcdCanvasH, kBigDigitX[i],
                            kBigDigitY, kBigDigitW, kBigDigitH, kBigDigitT,
                            0x00, true, ink, ghost, 1.05f);
        }
        for (int i = 0; i < 2; ++i) {
            draw_7seg_digit(dst, kLcdCanvasW, kLcdCanvasH, kSecDigitX[i],
                            kSecDigitY, kSecDigitW, kSecDigitH, kSecDigitT,
                            0x00, true, ink, ghost, 0.9f);
        }
    }

    for (int b = 0; b < 24; ++b) {
        const float bx = 10.0f + static_cast<float>(b) * 12.2f;
        stroke_round_rect(dst, kLcdCanvasW, kLcdCanvasH, bx, 203.0f, 9.5f, 14.0f,
                          0.6f, 1.1f, ghost);
    }
}

void ensure_lcd_static_backdrop(FaceMode mode, bool el_on) {
    const uint8_t kind = lcd_static_kind(mode);
    const int el_idx = el_on ? 1 : 0;
    if (s_lcd_static_pool[kind][el_idx] == nullptr) {
        uint16_t * target = alloc_rgb565_buffer(kLcdCanvasW, kLcdCanvasH);
        if (target == nullptr) {
            s_lcd_static_buf = nullptr;
            return;
        }
        render_lcd_static_backdrop(target, kind, el_on);
        s_lcd_static_pool[kind][el_idx] = target;
    }
    s_lcd_static_buf = s_lcd_static_pool[kind][el_idx];
}

// Returns: 0=nothing changed, 1=full LCD dirty, 2=only partial dirty rects changed.
int draw_lcd_canvas(const State & state, PartialRectList * partials) {
    if (s_lcd_buf == nullptr) return 0;
    if (state.aod_active) {
        s_prev_lcd.valid = false;
        // Ultra-low-OPR AMOLED Always-On Display (<6% lit pixels on #000000).
        fill_buf(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, kBlack);
        const Rgb aod_ink = {120, 162, 188};
        const Rgb aod_dim = {12, 18, 24};
        const float shift_x = static_cast<float>((state.minute % 3U) * 3U) - 3.0f;
        const float shift_y = static_cast<float>((state.minute % 2U) * 4U);
        char big_chars[4] = {'-', '-', '-', '-'};
        if (state.time_valid) {
            big_chars[0] = static_cast<char>('0' + ((state.hour / 10U) % 10U));
            big_chars[1] = static_cast<char>('0' + (state.hour % 10U));
            big_chars[2] = static_cast<char>('0' + ((state.minute / 10U) % 10U));
            big_chars[3] = static_cast<char>('0' + (state.minute % 10U));
        }
        const float big_y = 66.0f + shift_y;
        draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 38.0f + shift_x, big_y, 48.0f, 86.0f, 9.0f,
                        seven_seg_mask_for_char(big_chars[0]), false, aod_ink, aod_dim, 0.25f);
        draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 94.0f + shift_x, big_y, 48.0f, 86.0f, 9.0f,
                        seven_seg_mask_for_char(big_chars[1]), false, aod_ink, aod_dim, 0.25f);
        fill_rect_aa(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 150.0f + shift_x, big_y + 22.0f, 8.0f, 8.0f, aod_ink);
        fill_rect_aa(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 150.0f + shift_x, big_y + 56.0f, 8.0f, 8.0f, aod_ink);
        draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 166.0f + shift_x, big_y, 48.0f, 86.0f, 9.0f,
                        seven_seg_mask_for_char(big_chars[2]), false, aod_ink, aod_dim, 0.25f);
        draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 222.0f + shift_x, big_y, 48.0f, 86.0f, 9.0f,
                        seven_seg_mask_for_char(big_chars[3]), false, aod_ink, aod_dim, 0.25f);
        if (state.battery_valid) {
            const int filled =
                aod_battery_bars(state.battery_valid, state.battery_percent);
            for (int b = 0; b < 20; ++b) {
                fill_rect_aa(s_lcd_buf, kLcdCanvasW, kLcdCanvasH,
                             56.0f + b * 10.0f + shift_x, 174.0f + shift_y, 6.0f, 4.0f,
                             b < filled ? Rgb{66, 98, 120} : Rgb{18, 26, 34});
            }
        }
        return 1;
    }

    ensure_lcd_static_backdrop(s_mode, s_el_on);
    ensure_digit_sprites(s_el_on);

    const Rgb bg = s_el_on ? kLcdBgEl : kLcdBgNormal;
    const Rgb ink = s_el_on ? kLcdInkEl : kLcdInkNormal;
    const Rgb ghost = s_el_on ? kLcdGhostEl : kLcdGhostNormal;

    char big_chars[4] = {'-', '-', '-', '-'};
    char sec_chars[2] = {'-', '-'};
    bool colon_lit = true;
    if (state.segment_test_active) {
        big_chars[0] = 'C';
        big_chars[1] = 'A';
        big_chars[2] = 'S';
        big_chars[3] = 'I';
        sec_chars[0] = 'o';
        sec_chars[1] = ' ';
        colon_lit = true;
    } else if (s_mode == FaceMode::Alarm) {
        big_chars[0] = static_cast<char>('0' + ((state.alarm_hour / 10U) % 10U));
        big_chars[1] = static_cast<char>('0' + (state.alarm_hour % 10U));
        big_chars[2] = static_cast<char>('0' + ((state.alarm_minute / 10U) % 10U));
        big_chars[3] = static_cast<char>('0' + (state.alarm_minute % 10U));
        sec_chars[0] = 'O';
        sec_chars[1] = state.alarm_enabled ? 'n' : 'F';
        colon_lit = !state.alarm_ringing || ((state.second % 2U) == 0U);
    } else if (s_mode == FaceMode::Stopwatch) {
        const MmSsCs stw = split_mm_ss_cs(state.stopwatch_ms);
        big_chars[0] = static_cast<char>('0' + (stw.minutes / 10U));
        big_chars[1] = static_cast<char>('0' + (stw.minutes % 10U));
        big_chars[2] = static_cast<char>('0' + (stw.seconds / 10U));
        big_chars[3] = static_cast<char>('0' + (stw.seconds % 10U));
        sec_chars[0] = static_cast<char>('0' + (stw.centiseconds / 10U));
        sec_chars[1] = static_cast<char>('0' + (stw.centiseconds % 10U));
        colon_lit = true;
    } else if (s_mode == FaceMode::Timer) {
        const MmSsCs tmr = split_mm_ss_cs(state.timer_remaining_ms);
        big_chars[0] = static_cast<char>('0' + (tmr.minutes / 10U));
        big_chars[1] = static_cast<char>('0' + (tmr.minutes % 10U));
        big_chars[2] = static_cast<char>('0' + (tmr.seconds / 10U));
        big_chars[3] = static_cast<char>('0' + (tmr.seconds % 10U));
        sec_chars[0] = static_cast<char>('0' + (tmr.centiseconds / 10U));
        sec_chars[1] = static_cast<char>('0' + (tmr.centiseconds % 10U));
        colon_lit = !state.timer_finished || ((state.second % 2U) == 0U);
    } else if (state.time_valid) {
        big_chars[0] = static_cast<char>('0' + ((state.hour / 10U) % 10U));
        big_chars[1] = static_cast<char>('0' + (state.hour % 10U));
        big_chars[2] = static_cast<char>('0' + ((state.minute / 10U) % 10U));
        big_chars[3] = static_cast<char>('0' + (state.minute % 10U));
        sec_chars[0] = static_cast<char>('0' + ((state.second / 10U) % 10U));
        sec_chars[1] = static_cast<char>('0' + (state.second % 10U));
        colon_lit = true;
    }

    uint8_t active_blocks = 0;
    bool bar_active = false;
    if (s_mode == FaceMode::System) {
        bar_active = state.time_valid;
        active_blocks = state.time_valid ? static_cast<uint8_t>(state.hour % 24U) : 0U;
    } else if (state.segment_test_active) {
        bar_active = true;
        active_blocks = 23U;
    } else if (s_mode == FaceMode::Alarm) {
        bar_active = state.alarm_enabled;
        active_blocks = static_cast<uint8_t>(state.alarm_hour % 24U);
    } else if (s_mode == FaceMode::Stopwatch) {
        bar_active = (state.stopwatch_ms > 0U);
        active_blocks = static_cast<uint8_t>(((state.stopwatch_ms / 2500U) % 24U));
    } else if (s_mode == FaceMode::Timer) {
        const uint32_t total_ms =
            static_cast<uint32_t>(kTimerPresetSeconds[state.timer_preset_idx < kTimerPresetCount ? state.timer_preset_idx : 3U]) * 1000U;
        if (state.timer_remaining_ms > 0U && total_ms > 0U) {
            bar_active = true;
            uint32_t filled = (state.timer_remaining_ms * 24U) / total_ms;
            if (filled > 0U) --filled;
            active_blocks = static_cast<uint8_t>(filled > 23U ? 23U : filled);
        }
    } else if (state.time_valid) {
        bar_active = true;
        active_blocks = static_cast<uint8_t>(state.hour % 24U);
    }

    uint32_t wx_key = 2166136261u;
    const auto mix_u32 = [&wx_key](uint32_t v) {
        wx_key ^= v;
        wx_key *= 16777619u;
    };
    mix_u32(static_cast<uint32_t>(state.weather.humidity_valid));
    mix_u32(static_cast<uint32_t>(state.weather.humidity_percent));
    mix_u32(static_cast<uint32_t>(state.weather.sun_times_valid));
    mix_u32(static_cast<uint32_t>(state.weather.sunrise_minute));
    mix_u32(static_cast<uint32_t>(state.weather.sunset_minute));
    mix_u32(static_cast<uint32_t>(state.weather.wind_valid));
    mix_u32(static_cast<uint32_t>(state.weather.wind_kmh));
    mix_u32(static_cast<uint32_t>(state.weather.precip_valid));
    mix_u32(static_cast<uint32_t>(state.weather.precip_prob));
    for (int i = 0; i < 3; ++i) {
        mix_u32(static_cast<uint32_t>(state.weather.hourly[i].valid));
        mix_u32(static_cast<uint32_t>(state.weather.hourly[i].precip_prob));
    }

    uint16_t timer_end_min = 0U;
    if (s_mode == FaceMode::Timer && state.time_valid) {
        const uint32_t rem_min = (state.timer_remaining_ms + 59999U) / 60000U;
        timer_end_min = static_cast<uint16_t>(
            (static_cast<uint32_t>(state.hour) * 60U + state.minute + rem_min) % 1440U);
    }

    LcdFastKey next{};
    next.valid = true;
    next.mode = s_mode;
    next.el_on = s_el_on;
    next.aod = state.aod_active;
    next.seg_test = state.segment_test_active;
    next.time_valid = state.time_valid;
    next.stw_run = state.stopwatch_running;
    next.tmr_run = state.timer_running;
    next.hour = state.hour;
    next.minute = state.minute;
    next.weekday = state.weekday;
    next.day = state.day;
    next.bat_valid = state.battery_valid;
    next.bat_pct = state.battery_percent;
    next.bat_chg = state.battery_charging;
    next.forecast_page = s_forecast_page;
    next.bell = state.hourly_chime && state.sound_enabled;
    next.alarm_en = state.alarm_enabled;
    next.alarm_h = state.alarm_hour;
    next.alarm_m = state.alarm_minute;
    next.alarm_ring = state.alarm_ringing;
    next.quiet_h = state.quiet_hours;
    next.timer_fin = state.timer_finished;
    next.timer_preset = state.timer_preset_idx;
    next.lap_count = state.lap_count;
    next.lap_view = state.lap_view;
    next.lap_ms = (state.lap_count > 0U && state.lap_view < state.lap_count)
                      ? state.laps_ms[state.lap_view]
                      : 0U;
    next.timer_end_min = timer_end_min;
    next.bar_lit = bar_active;
    next.bar_blocks = active_blocks;
    memcpy(next.big, big_chars, 4);
    next.colon = colon_lit;
    memcpy(next.sec, sec_chars, 2);
    next.wx_key = wx_key;

    const bool static_ok =
        (s_lcd_static_buf != nullptr) && s_prev_lcd.valid &&
        !next.seg_test && !next.aod && next.mode != FaceMode::System &&
        next.mode == s_prev_lcd.mode && next.el_on == s_prev_lcd.el_on &&
        next.aod == s_prev_lcd.aod &&
        next.time_valid == s_prev_lcd.time_valid &&
        next.stw_run == s_prev_lcd.stw_run && next.tmr_run == s_prev_lcd.tmr_run &&
        next.hour == s_prev_lcd.hour && next.minute == s_prev_lcd.minute &&
        next.weekday == s_prev_lcd.weekday && next.day == s_prev_lcd.day &&
        next.bat_valid == s_prev_lcd.bat_valid && next.bat_pct == s_prev_lcd.bat_pct &&
        next.bat_chg == s_prev_lcd.bat_chg &&
        next.forecast_page == s_prev_lcd.forecast_page &&
        next.bell == s_prev_lcd.bell && next.alarm_en == s_prev_lcd.alarm_en &&
        next.alarm_h == s_prev_lcd.alarm_h && next.alarm_m == s_prev_lcd.alarm_m &&
        next.alarm_ring == s_prev_lcd.alarm_ring && next.quiet_h == s_prev_lcd.quiet_h &&
        next.timer_fin == s_prev_lcd.timer_fin && next.timer_preset == s_prev_lcd.timer_preset &&
        next.lap_count == s_prev_lcd.lap_count && next.lap_view == s_prev_lcd.lap_view &&
        next.lap_ms == s_prev_lcd.lap_ms &&
        next.timer_end_min == s_prev_lcd.timer_end_min &&
        next.wx_key == s_prev_lcd.wx_key;

    if (static_ok) {
        const bool big_changed[4] = {
            next.big[0] != s_prev_lcd.big[0],
            next.big[1] != s_prev_lcd.big[1],
            next.big[2] != s_prev_lcd.big[2],
            next.big[3] != s_prev_lcd.big[3],
        };
        const bool any_big = big_changed[0] || big_changed[1] || big_changed[2] || big_changed[3];
        const bool colon_changed = (next.colon != s_prev_lcd.colon);
        const bool sec0_changed = (next.sec[0] != s_prev_lcd.sec[0]);
        const bool sec1_changed = (next.sec[1] != s_prev_lcd.sec[1]);
        const bool bar_changed =
            (next.bar_lit != s_prev_lcd.bar_lit) || (next.bar_blocks != s_prev_lcd.bar_blocks);

        if (!any_big && !colon_changed && !sec0_changed && !sec1_changed && !bar_changed) {
            return 0;
        }

        if (partials != nullptr) partials->count = 0;

        static constexpr int32_t kBigPx0[4] = {8, 62, 128, 182};
        static constexpr int32_t kBigPw[4] = {52, 52, 54, 52};
        for (int i = 0; i < 4; ++i) {
            if (!big_changed[i]) continue;
            draw_cached_big_digit(i, big_chars[i], s_el_on, ink, ghost,
                                  true, kBigPx0[i], kBigPw[i]);
            if (partials != nullptr) {
                partials->add_local(kBigPx0[i], 55, kBigPw[i], 90);
            }
        }

        if (colon_changed) {
            restore_lcd_rect(116, 77, 12, 46);
            draw_big_colon(s_lcd_buf, colon_lit, ink, ghost);
            if (partials != nullptr) {
                partials->add_local(116, 77, 12, 46);
            }
        }

        if (sec0_changed || sec1_changed) {
            if (sec0_changed && sec1_changed) {
                draw_cached_sec_digit(0, sec_chars[0], s_el_on, ink, ghost, true, 238, 32);
                draw_cached_sec_digit(1, sec_chars[1], s_el_on, ink, ghost, true, 270, 34);
                if (partials != nullptr) {
                    partials->add_local(238, 95, 66, 50);
                }
            } else {
                const int d = sec0_changed ? 0 : 1;
                const int32_t px0 = (d == 0) ? 238 : 270;
                const int32_t pw = (d == 0) ? 32 : 34;
                draw_cached_sec_digit(d, sec_chars[d], s_el_on, ink, ghost, true, px0, pw);
                if (partials != nullptr) {
                    partials->add_local(px0, 95, pw, 50);
                }
            }
        }

        if (bar_changed) {
            if (next.bar_lit &&
                (!s_prev_lcd.bar_lit || next.bar_blocks > s_prev_lcd.bar_blocks)) {
                const int first_b =
                    s_prev_lcd.bar_lit ? (static_cast<int>(s_prev_lcd.bar_blocks) + 1) : 0;
                const float bx0 = 10.0f + static_cast<float>(first_b) * 12.2f;
                const float bx1 = 10.0f + static_cast<float>(next.bar_blocks) * 12.2f + 9.5f;
                int32_t px0 = static_cast<int32_t>(floorf(bx0 - 2.0f)) & ~1;
                if (px0 < 8) px0 = 8;
                int32_t px1 = static_cast<int32_t>(ceilf(bx1 + 2.0f)) | 1;
                if (px1 > 303) px1 = 303;
                draw_row4_bar_range(s_lcd_buf, first_b, static_cast<int>(next.bar_blocks), ink);
                if (partials != nullptr) {
                    partials->add_local(px0, 201, px1 - px0 + 1, 20);
                }
            } else {
                restore_lcd_rect(8, 201, 296, 20);
                if (next.bar_lit) {
                    draw_row4_bar_range(s_lcd_buf, 0, static_cast<int>(next.bar_blocks), ink);
                }
                if (partials != nullptr) {
                    partials->add_local(8, 201, 296, 20);
                }
            }
        }

        s_prev_lcd = next;
        return 2;
    }

    if (s_lcd_static_buf != nullptr) {
        memcpy(s_lcd_buf, s_lcd_static_buf,
               static_cast<size_t>(kLcdCanvasW) * kLcdCanvasH * sizeof(uint16_t));
    } else {
        fill_buf(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, bg);
    }

    // 1. Top Status Bar (y = 8..52): Battery | Humidity (or Wall Clock in STW/TMR/ALM) | Weekday Day.
    draw_lcd_battery_icon(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 12.0f, 8.0f,
                          state.battery_percent, state.battery_valid,
                          state.battery_charging, ink, ghost);
    char bat_chars[4] = " --";
    if (state.battery_valid) {
        const unsigned pct =
            state.battery_percent > 100 ? 100U : static_cast<unsigned>(state.battery_percent);
        if (pct == 100U) {
            snprintf(bat_chars, sizeof(bat_chars), "100");
        } else {
            snprintf(bat_chars, sizeof(bat_chars), " %2u", pct);
        }
    }
    draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 7.0f, 27.0f, 8.5f, 22.0f, 2.3f,
                    seven_seg_mask_for_char(bat_chars[0]), false, ink, ghost, 0.65f);
    draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 17.0f, 27.0f, 13.0f, 22.0f, 2.5f,
                    seven_seg_mask_for_char(bat_chars[1]), false, ink, ghost, 0.65f);
    draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 33.0f, 27.0f, 13.0f, 22.0f, 2.5f,
                    seven_seg_mask_for_char(bat_chars[2]), false, ink, ghost, 0.65f);

    if (s_mode == FaceMode::Stopwatch || s_mode == FaceMode::Timer ||
        s_mode == FaceMode::Alarm) {
        draw_mini_hhmm(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 66.0f, 17.0f,
                       state.time_valid,
                       static_cast<uint16_t>(state.hour) * 60U + state.minute,
                       ink, ghost);
    } else {
        bool top_val_ok = state.weather.humidity_valid;
        uint8_t top_pct = state.weather.humidity_percent;
        if (s_forecast_page >= 1 && s_forecast_page <= 3 &&
            state.weather.hourly[s_forecast_page - 1].valid) {
            top_val_ok = true;
            top_pct = state.weather.hourly[s_forecast_page - 1].precip_prob;
        }
        char hum_chars[4] = " --";
        if (top_val_ok) {
            const unsigned clamped = top_pct > 100 ? 100U : static_cast<unsigned>(top_pct);
            if (clamped == 100U) {
                snprintf(hum_chars, sizeof(hum_chars), "100");
            } else {
                snprintf(hum_chars, sizeof(hum_chars), " %2u", clamped);
            }
        }
        draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 58.0f, 10.0f, 12.0f, 40.0f, 3.2f,
                        seven_seg_mask_for_char(hum_chars[0]), false, ink, ghost, 0.65f);
        draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 73.0f, 10.0f, 21.0f, 40.0f, 3.8f,
                        seven_seg_mask_for_char(hum_chars[1]), false, ink, ghost, 0.75f);
        draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 98.0f, 10.0f, 21.0f, 40.0f, 3.8f,
                        seven_seg_mask_for_char(hum_chars[2]), false, ink, ghost, 0.75f);
        draw_lcd_droplet_icon(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 141.0f, 36.0f, ink);
    }

    // Top-right: 14-segment 3-char Weekday + 2-digit 7-seg Day ("SUN 29").
    const char * wd = state.time_valid ? weekday_name(state.weekday) : "---";
    for (int i = 0; i < 3; ++i) {
        draw_14seg_char(s_lcd_buf, kLcdCanvasW, kLcdCanvasH,
                        166.0f + static_cast<float>(i) * 24.5f, 11.0f,
                        21.5f, 36.0f, 3.2f, wd[i], ink, ghost);
    }
    char day_chars[3] = "--";
    if (state.time_valid) {
        snprintf(day_chars, sizeof(day_chars), "%02u", static_cast<unsigned>(state.day % 100U));
    }
    draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 247.0f, 11.0f, 23.0f, 36.0f, 3.8f,
                    seven_seg_mask_for_char(day_chars[0]), false, ink, ghost, 0.75f);
    draw_7seg_digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 274.0f, 11.0f, 23.0f, 36.0f, 3.8f,
                    seven_seg_mask_for_char(day_chars[1]), false, ink, ghost, 0.75f);

    if (s_mode == FaceMode::System) {
        if (bar_active) {
            for (int b = 0; b <= active_blocks; ++b) {
                const float bx = 10.0f + static_cast<float>(b) * 12.2f;
                stroke_round_rect(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, bx, 203.0f, 9.5f, 14.0f,
                                  0.6f, 1.1f, ink);
                fill_rect_aa(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, bx + 2.2f, 205.2f, 5.1f, 9.6f, ink);
            }
        }
        s_prev_lcd = next;
        return 1;
    }

    // Bell & Alarm status glyphs inside top-right pocket under weekday/badge.
    if (state.hourly_chime && state.sound_enabled) {
        draw_lcd_bell_icon(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 235.0f, 77.0f, ink);
    }
    if (state.alarm_enabled) {
        draw_lcd_alarm_icon(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 249.0f, 78.0f, ink);
    }

    // 2. Main Hero Beveled Display (active lit segments via pre-baked PSRAM digit sprites).
    for (int i = 0; i < 4; ++i) {
        draw_cached_big_digit(i, big_chars[i], s_el_on, ink, ghost, false, 0, 0);
    }
    draw_big_colon(s_lcd_buf, colon_lit, ink, ghost);
    for (int i = 0; i < 2; ++i) {
        draw_cached_sec_digit(i, sec_chars[i], s_el_on, ink, ghost, false, 0, 0);
    }

    // 3. Row 3 — Lower 3-column authentic telemetry.
    const float row3_y = 156.0f;
    if (s_mode == FaceMode::Stopwatch && state.lap_count > 0U) {
        const uint8_t view =
            state.lap_view < state.lap_count ? state.lap_view : 0U;
        const MmSsCs lap = split_mm_ss_cs(state.laps_ms[view]);
        draw_mini_pair(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 34.0f, row3_y,
                       true, lap.minutes, lap.seconds, ink, ghost);
        draw_mini_2digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 130.0f, row3_y,
                         true, lap.centiseconds, ink, ghost);
    } else if (s_mode == FaceMode::Timer) {
        const uint16_t preset_min =
            static_cast<uint16_t>(kTimerPresetSeconds[state.timer_preset_idx < kTimerPresetCount ? state.timer_preset_idx : 3U] / 60U);
        uint16_t end_min = 0U;
        bool end_valid = false;
        if (state.time_valid) {
            const uint32_t rem_min = (state.timer_remaining_ms + 59999U) / 60000U;
            end_min = static_cast<uint16_t>(
                (static_cast<uint32_t>(state.hour) * 60U + state.minute + rem_min) % 1440U);
            end_valid = true;
        }
        draw_mini_hhmm(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 34.0f, row3_y,
                       end_valid, end_min, ink, ghost);
        draw_mini_2digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 130.0f, row3_y,
                         true, static_cast<uint8_t>(preset_min), ink, ghost);
    } else if (s_mode == FaceMode::Alarm) {
        const uint16_t mins_left =
            state.time_valid
                ? alarm_minutes_until(state.hour, state.minute,
                                      state.alarm_hour, state.alarm_minute)
                : 0U;
        draw_mini_hhmm(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 34.0f, row3_y,
                       state.time_valid && state.alarm_enabled, mins_left, ink, ghost);
        draw_mini_2digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 130.0f, row3_y,
                         true, state.quiet_hours ? 23U : 0U, ink, ghost);
    } else {
        draw_lcd_sunrise_icon(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 10.0f, row3_y + 2.0f, ink);
        draw_mini_hhmm(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 34.0f, row3_y,
                       state.weather.sun_times_valid, state.weather.sunrise_minute, ink, ghost);

        draw_mini_hhmm(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 114.0f, row3_y,
                       state.weather.sun_times_valid, state.weather.sunset_minute, ink, ghost);
        draw_lcd_sunset_icon(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 181.0f, row3_y + 3.0f, ink);
    }

    bool col3_rain = false;
    bool col3_valid = state.weather.wind_valid;
    uint16_t col3_val = state.weather.wind_kmh;
    if (s_forecast_page >= 1 && s_forecast_page <= 3 &&
        state.weather.hourly[s_forecast_page - 1].valid) {
        col3_rain = true;
        col3_valid = true;
        col3_val = state.weather.hourly[s_forecast_page - 1].precip_prob;
    } else if (!state.weather.wind_valid && state.weather.precip_valid) {
        col3_rain = true;
        col3_valid = true;
        col3_val = state.weather.precip_prob;
    }
    draw_mini_3digit(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 214.0f, row3_y,
                     col3_valid, col3_val, ink, ghost);
    draw_lcd_wind_or_rain_icon(s_lcd_buf, kLcdCanvasW, kLcdCanvasH, 275.0f, row3_y + 2.0f,
                               col3_rain, ink);

    // 4. Row 4 — Draw ONLY active lit blocks (empty outlines pre-baked).
    if (bar_active) {
        draw_row4_bar_range(s_lcd_buf, 0, static_cast<int>(active_blocks), ink);
    }
    s_prev_lcd = next;
    return 1;
}

void draw_wings(const State & state) {
    if (s_left_wing_buf != nullptr) {
        fill_buf(s_left_wing_buf, kWingW, kWingH, kBlack);
        const float cx = 21.0f;
        const float cy = 36.0f;
        const Rgb icon_col = state.wifi_connected ? Rgb{206, 218, 234} : Rgb{86, 98, 114};
        fill_circle(s_left_wing_buf, kWingW, kWingH, cx, cy, 2.5f, icon_col);
        for (int arc = 0; arc < 2; ++arc) {
            const float rad = arc == 0 ? 7.0f : 11.8f;
            const int segs = 12;
            for (int s = 0; s < segs; ++s) {
                const float a0 = (-135.0f + 90.0f * s / segs) * kPi / 180.0f;
                const float a1 = (-135.0f + 90.0f * (s + 1) / segs) * kPi / 180.0f;
                draw_capsule_line(s_left_wing_buf, kWingW, kWingH,
                                  cx + cosf(a0) * rad, cy + sinf(a0) * rad,
                                  cx + cosf(a1) * rad, cy + sinf(a1) * rad,
                                  2.0f, icon_col);
            }
        }
    }

    if (s_right_wing_buf != nullptr) {
        fill_buf(s_right_wing_buf, kWingW, kWingH, kBlack);
        const Rgb bt_col = state.bluetooth_enabled ? Rgb{94, 138, 245} : Rgb{72, 82, 98};
        const float cx = 21.0f;
        const float cy = 28.0f;
        draw_capsule_line(s_right_wing_buf, kWingW, kWingH, cx, cy - 12.0f, cx, cy + 12.0f, 2.2f, bt_col);
        draw_capsule_line(s_right_wing_buf, kWingW, kWingH, cx, cy - 12.0f, cx + 6.5f, cy - 6.0f, 2.0f, bt_col);
        draw_capsule_line(s_right_wing_buf, kWingW, kWingH, cx + 6.5f, cy - 6.0f, cx - 6.0f, cy + 6.0f, 2.0f, bt_col);
        draw_capsule_line(s_right_wing_buf, kWingW, kWingH, cx, cy + 12.0f, cx + 6.5f, cy + 6.0f, 2.0f, bt_col);
        draw_capsule_line(s_right_wing_buf, kWingW, kWingH, cx + 6.5f, cy + 6.0f, cx - 6.0f, cy - 6.0f, 2.0f, bt_col);
    }
}

bool is_nighttime(const State & state, uint8_t target_hour) {
    if (!state.weather.sun_times_valid) {
        return target_hour < 6U || target_hour >= 20U;
    }
    const uint16_t min_of_day = static_cast<uint16_t>(target_hour) * 60U;
    return min_of_day < state.weather.sunrise_minute ||
           min_of_day >= state.weather.sunset_minute;
}

void draw_weather_bay(const State & state) {
    if (s_weather_buf == nullptr) return;
    fill_buf(s_weather_buf, kWeatherBayW, kWeatherBayH, kBlack);

    // 1. Left lunar phase sphere at (17, 14.5), r = 10.5 px.
    const float moon_cx = 17.0f;
    const float moon_cy = 14.5f;
    const float moon_r = 10.5f;
    const uint8_t phase8 = state.time_valid
                               ? moon_phase_eighths(state.year, state.month, state.day)
                               : 3U;
    const float phase_rad = (static_cast<float>(phase8) / 8.0f) * 2.0f * kPi;
    const float sun_lx = sinf(phase_rad);
    const float sun_lz = -cosf(phase_rad);

    for (int32_t y = 2; y <= 27; ++y) {
        const float ny = (y + 0.5f - moon_cy) / moon_r;
        for (int32_t x = 5; x <= 29; ++x) {
            const float nx = (x + 0.5f - moon_cx) / moon_r;
            const float r2 = nx * nx + ny * ny;
            if (r2 > 1.08f) continue;
            const float r = sqrtf(r2);
            const float cov = fminf(1.0f, fmaxf(0.0f, (1.0f - r) * moon_r + 0.5f));
            const float nz = sqrtf(fmaxf(0.0f, 1.0f - r2));
            const float lambert = nx * sun_lx + nz * sun_lz;
            const float lit = fminf(1.0f, fmaxf(0.0f, lambert * 2.4f + 0.35f));
            const Rgb dark_side = {52, 58, 66};
            const Rgb lit_side = {206, 212, 220};
            blend_px(s_weather_buf, kWeatherBayW, kWeatherBayH, x, y,
                     lerp_rgb(dark_side, lit_side, lit), cov);
        }
    }

    // 2. Center blue-chamfered dark temperature capsule (38..150, y 1..27).
    fill_chamfer_pill(s_weather_buf, kWeatherBayW, kWeatherBayH, 38.0f, 1.5f, 112.0f, 26.0f, 6.0f, kPillBg);
    draw_chamfer_pill_outline(s_weather_buf, kWeatherBayW, kWeatherBayH, 38.0f, 1.5f, 112.0f, 26.0f, 6.0f,
                              2.2f, kBlueInner);

    // 3. Right multi-color weather icon at (170, 15.5).
    bool wx_valid = state.weather.current_valid;
    uint8_t wx_code = state.weather.weather_code;
    uint8_t target_hour = state.time_valid ? state.hour : 14U;
    if (s_forecast_page >= 1 && s_forecast_page <= 3 &&
        state.weather.hourly[s_forecast_page - 1].valid) {
        wx_valid = true;
        wx_code = state.weather.hourly[s_forecast_page - 1].weather_code;
        target_hour = state.weather.hourly[s_forecast_page - 1].hour;
    }

    const float ix = 170.0f;
    const float iy = 15.5f;
    if (!wx_valid) {
        // Muted dashed cloud silhouette when offline.
        fill_circle(s_weather_buf, kWeatherBayW, kWeatherBayH, ix - 4.0f, iy + 1.0f, 4.2f, {74, 84, 98});
        fill_circle(s_weather_buf, kWeatherBayW, kWeatherBayH, ix + 1.0f, iy - 1.5f, 5.2f, {74, 84, 98});
        fill_circle(s_weather_buf, kWeatherBayW, kWeatherBayH, ix + 6.0f, iy + 1.0f, 4.0f, {74, 84, 98});
        fill_rect_aa(s_weather_buf, kWeatherBayW, kWeatherBayH, ix - 5.0f, iy + 1.0f, 12.0f, 4.2f, {74, 84, 98});
        return;
    }

    const bool night = is_nighttime(state, target_hour);
    const bool storm = (wx_code >= 95);
    const bool snow = (wx_code >= 71 && wx_code <= 77) || (wx_code >= 85 && wx_code <= 86);
    const bool rain = (wx_code >= 51 && wx_code <= 67) || (wx_code >= 80 && wx_code <= 82);
    const bool fog = (wx_code == 45 || wx_code == 48);
    const bool cloudy = (wx_code == 2 || wx_code == 3);

    auto draw_crescent = [&](float cx, float cy, float cr) {
        fill_circle(s_weather_buf, kWeatherBayW, kWeatherBayH, cx, cy, cr, {242, 206, 86});
        fill_circle(s_weather_buf, kWeatherBayW, kWeatherBayH, cx + cr * 0.45f,
                    cy - cr * 0.25f, cr * 0.85f, kBlack);
    };

    auto draw_sun = [&](float cx, float cy, float cr) {
        fill_circle(s_weather_buf, kWeatherBayW, kWeatherBayH, cx, cy, cr, {248, 198, 62});
        for (int r = 0; r < 8; ++r) {
            const float a = static_cast<float>(r) * kPi * 0.25f;
            draw_capsule_line(s_weather_buf, kWeatherBayW, kWeatherBayH,
                              cx + cosf(a) * (cr + 2.0f), cy + sinf(a) * (cr + 2.0f),
                              cx + cosf(a) * (cr + 4.3f), cy + sinf(a) * (cr + 4.3f),
                              1.4f, {252, 212, 86});
        }
    };

    auto draw_cloud = [&](float cx, float cy, Rgb col) {
        fill_circle(s_weather_buf, kWeatherBayW, kWeatherBayH, cx - 5.2f, cy + 1.0f, 4.2f, col);
        fill_circle(s_weather_buf, kWeatherBayW, kWeatherBayH, cx + 0.2f, cy - 2.0f, 5.4f, col);
        fill_circle(s_weather_buf, kWeatherBayW, kWeatherBayH, cx + 5.8f, cy + 0.8f, 4.1f, col);
        fill_rect_aa(s_weather_buf, kWeatherBayW, kWeatherBayH, cx - 5.5f, cy + 1.0f, 11.5f, 4.2f, col);
    };

    if (wx_code <= 1) {
        if (night) {
            draw_crescent(ix, iy - 1.0f, 7.2f);
            fill_circle(s_weather_buf, kWeatherBayW, kWeatherBayH, ix + 8.0f, iy - 5.0f, 1.2f, {235, 240, 250});
        } else {
            draw_sun(ix, iy, 5.2f);
        }
    } else if (cloudy) {
        if (night) {
            draw_crescent(ix + 5.0f, iy - 5.5f, 5.0f);
        } else {
            draw_sun(ix + 5.5f, iy - 4.5f, 3.8f);
        }
        draw_cloud(ix - 1.0f, iy + 1.5f, {168, 178, 192});
    } else if (fog) {
        draw_cloud(ix, iy - 2.0f, {146, 158, 172});
        draw_capsule_line(s_weather_buf, kWeatherBayW, kWeatherBayH, ix - 8.0f, iy + 4.5f,
                          ix + 8.0f, iy + 4.5f, 1.6f, {126, 146, 172});
        draw_capsule_line(s_weather_buf, kWeatherBayW, kWeatherBayH, ix - 6.0f, iy + 8.0f,
                          ix + 6.0f, iy + 8.0f, 1.6f, {126, 146, 172});
    } else if (snow) {
        draw_cloud(ix, iy - 2.5f, {180, 194, 210});
        for (int f = -1; f <= 1; ++f) {
            fill_circle(s_weather_buf, kWeatherBayW, kWeatherBayH,
                        ix + f * 5.0f, iy + 6.5f + (f == 0 ? 1.5f : 0.0f), 1.5f, {172, 228, 255});
        }
    } else if (rain) {
        draw_cloud(ix, iy - 2.5f, {148, 160, 174});
        for (int d = -1; d <= 1; ++d) {
            const float dx = ix + d * 4.6f;
            draw_capsule_line(s_weather_buf, kWeatherBayW, kWeatherBayH, dx, iy + 4.0f,
                              dx - 2.2f, iy + 8.5f, 1.5f, {74, 154, 255});
        }
    } else if (storm) {
        if (night) {
            draw_crescent(ix + 6.0f, iy - 6.5f, 4.4f);
        }
        draw_cloud(ix - 1.0f, iy - 2.2f, {144, 156, 170});
        // Gold lightning bolt.
        draw_capsule_line(s_weather_buf, kWeatherBayW, kWeatherBayH, ix + 1.0f, iy + 1.0f,
                          ix - 2.0f, iy + 4.8f, 1.9f, {252, 222, 68});
        draw_capsule_line(s_weather_buf, kWeatherBayW, kWeatherBayH, ix - 2.0f, iy + 4.8f,
                          ix + 1.8f, iy + 5.2f, 1.8f, {252, 222, 68});
        draw_capsule_line(s_weather_buf, kWeatherBayW, kWeatherBayH, ix + 1.8f, iy + 5.2f,
                          ix - 1.4f, iy + 9.2f, 1.7f, {252, 222, 68});
        // Accent rain streaks.
        draw_capsule_line(s_weather_buf, kWeatherBayW, kWeatherBayH, ix - 6.5f, iy + 4.5f,
                          ix - 8.2f, iy + 8.2f, 1.3f, {74, 154, 255});
        draw_capsule_line(s_weather_buf, kWeatherBayW, kWeatherBayH, ix + 5.8f, iy + 4.5f,
                          ix + 4.0f, iy + 8.2f, 1.3f, {74, 154, 255});
    } else {
        draw_cloud(ix, iy, {160, 172, 186});
    }
}

lv_obj_t * make_label(lv_obj_t * parent, const char * text, int32_t x, int32_t y,
                      int32_t w, int32_t h, const lv_font_t * font,
                      lv_color_t color, lv_text_align_t align = LV_TEXT_ALIGN_LEFT) {
    lv_obj_t * label = lv_label_create(parent);
    lv_label_set_text(label, text);
    lv_obj_set_pos(label, x, y);
    lv_obj_set_size(label, w, h);
    lv_obj_set_style_text_font(label, font, LV_PART_MAIN);
    lv_obj_set_style_text_color(label, color, LV_PART_MAIN);
    lv_obj_set_style_text_align(label, align, LV_PART_MAIN);
    lv_obj_set_style_pad_all(label, 0, LV_PART_MAIN);
    lv_obj_set_style_bg_opa(label, LV_OPA_TRANSP, LV_PART_MAIN);
    lv_label_set_long_mode(label, LV_LABEL_LONG_CLIP);
    lv_obj_set_clickable(label, false);
    return label;
}

lv_obj_t * make_canvas(lv_obj_t * parent, uint16_t * buf, int32_t x, int32_t y,
                       int32_t w, int32_t h) {
    lv_obj_t * canvas = lv_canvas_create(parent);
    lv_obj_set_pos(canvas, x, y);
    lv_obj_set_size(canvas, w, h);
    if (buf != nullptr) {
        lv_canvas_set_buffer(canvas, buf, w, h, LV_COLOR_FORMAT_RGB565);
    }
    lv_obj_set_clickable(canvas, false);
    return canvas;
}

void on_face_clicked(lv_event_t *) {
    if (s_row3_tap_cb != nullptr && !s_last_state.aod_active &&
        (s_mode == FaceMode::Stopwatch || s_mode == FaceMode::Timer ||
         s_mode == FaceMode::Alarm)) {
        lv_point_t pt{};
        lv_indev_t * indev = lv_indev_active();
        if (indev != nullptr) {
            lv_indev_get_point(indev, &pt);
            if (pt.x >= kLcdCanvasX && pt.x <= kLcdCanvasX + kLcdCanvasW &&
                pt.y >= kLcdCanvasY + 148 && pt.y <= kLcdCanvasY + 202) {
                s_row3_tap_cb(pt.x >= (kLcdCanvasX + 120));
                return;
            }
        }
    }
    toggle_el_backlight();
}

bool s_prev_aod_ui = false;

void set_label_text_if_changed(lv_obj_t * label, const char * text) {
    if (label == nullptr || text == nullptr) return;
    const char * cur = lv_label_get_text(label);
    if (cur != nullptr && strcmp(cur, text) == 0) return;
    lv_label_set_text(label, text);
}

uint32_t compute_outer_ui_sig(const State & st) {
    uint32_t h = 2166136261u;
    const auto mix = [&h](uint32_t v) {
        h ^= v;
        h *= 16777619u;
    };
    mix(static_cast<uint32_t>(s_mode));
    mix(static_cast<uint32_t>(s_el_on));
    mix(static_cast<uint32_t>(s_forecast_page));
    mix(static_cast<uint32_t>(st.safe_mode));
    mix(static_cast<uint32_t>(st.time_valid));
    mix(static_cast<uint32_t>(st.wifi_connected));
    mix(static_cast<uint32_t>(st.wifi_rssi));
    mix(static_cast<uint32_t>(st.bluetooth_enabled));
    mix(static_cast<uint32_t>(st.imu_available));
    mix(static_cast<uint32_t>(st.step_count));
    mix(static_cast<uint32_t>(st.year));
    mix(static_cast<uint32_t>(st.day));
    mix(static_cast<uint32_t>(st.month));
    mix(static_cast<uint32_t>(st.hour));
    mix(static_cast<uint32_t>(st.alarm_enabled));
    mix(static_cast<uint32_t>(st.alarm_ringing));
    mix(static_cast<uint32_t>(st.quiet_hours));
    mix(static_cast<uint32_t>(st.stopwatch_running));
    mix(static_cast<uint32_t>(st.lap_count));
    mix(static_cast<uint32_t>(st.lap_view));
    mix(static_cast<uint32_t>(st.timer_running));
    mix(static_cast<uint32_t>(st.timer_finished));
    mix(static_cast<uint32_t>(st.timer_preset_idx));
    mix(static_cast<uint32_t>(st.segment_test_active));
    mix(static_cast<uint32_t>(st.sys_subpage));
    mix(static_cast<uint32_t>(st.portal_active));
    mix(static_cast<uint32_t>(st.coredump_present));
    mix(static_cast<uint32_t>(st.sound_enabled));
    mix(static_cast<uint32_t>(st.haptic_enabled));
    mix(static_cast<uint32_t>(st.hourly_chime));
    mix(static_cast<uint32_t>(st.tilt_wake_enabled));
    mix(static_cast<uint32_t>(st.weather.sun_times_valid));
    mix(static_cast<uint32_t>(st.weather.sunrise_minute));
    mix(static_cast<uint32_t>(st.weather.sunset_minute));
    mix(static_cast<uint32_t>(st.weather.wind_valid));
    mix(static_cast<uint32_t>(st.weather.precip_valid));
    mix(static_cast<uint32_t>(st.weather.current_valid));
    mix(static_cast<uint32_t>(st.weather.weather_code));
    mix(static_cast<uint32_t>(lroundf(st.weather.temperature_c)));
    for (int i = 0; i < 3; ++i) {
        mix(static_cast<uint32_t>(st.weather.hourly[i].valid));
        mix(static_cast<uint32_t>(st.weather.hourly[i].weather_code));
        mix(static_cast<uint32_t>(st.weather.hourly[i].hour));
        mix(static_cast<uint32_t>(lroundf(st.weather.hourly[i].temperature_c)));
    }
    for (size_t i = 0; i < sizeof(st.city) && st.city[i] != '\0'; ++i) {
        mix(static_cast<uint8_t>(st.city[i]));
    }
    for (size_t i = 0; i < sizeof(st.portal_key) && st.portal_key[i] != '\0'; ++i) {
        mix(static_cast<uint8_t>(st.portal_key[i]));
    }
    return h;
}

void set_outer_chrome_hidden(bool hidden) {
    lv_obj_set_hidden(s_chrome_canvas, hidden);
    lv_obj_set_hidden(s_left_wing_canvas, hidden);
    lv_obj_set_hidden(s_right_wing_canvas, hidden);
    lv_obj_set_hidden(s_weather_canvas, hidden);
    lv_obj_set_hidden(s_casio_top_label, hidden);
    lv_obj_set_hidden(s_mode_top_label, hidden);
    lv_obj_set_hidden(s_brand_right_label, hidden);
    lv_obj_set_hidden(s_left_wing_label, hidden);
    lv_obj_set_hidden(s_right_wing_label, hidden);
    lv_obj_set_hidden(s_bottom_left_label, hidden);
    lv_obj_set_hidden(s_bottom_right_label, hidden);
    lv_obj_set_hidden(s_temp_pill_label, hidden);
}

void refresh_ui() {
    if (s_root == nullptr) return;
    const State & st = s_last_state;

    // 0. Handle AMOLED Always-On Display (AOD) dim screen gating first.
    const bool aod = st.aod_active;
    if (aod) {
        if (!s_prev_aod_ui || !s_outer_sig_valid) {
            set_outer_chrome_hidden(true);
            lv_obj_set_hidden(s_el_ring, true);
            lv_obj_set_hidden(s_sys_group, true);
            lv_obj_set_hidden(s_lcd_badge_label, true);
            lv_obj_set_hidden(s_lcd_el_label, true);
            lv_obj_set_hidden(s_lcd_humidity_pct_label, true);
            lv_obj_set_hidden(s_lcd_col1_tag, true);
            lv_obj_set_hidden(s_lcd_col2_tag, true);
            lv_obj_set_hidden(s_lcd_col3_tag, true);
            s_prev_aod_ui = true;
            s_outer_sig_valid = false;
        }
        PartialRectList dummy{};
        draw_lcd_canvas(st, &dummy);
        lv_obj_invalidate(s_lcd_canvas);
        return;
    }
    if (s_prev_aod_ui || !s_outer_sig_valid) {
        set_outer_chrome_hidden(false);
        s_prev_aod_ui = false;
    }

    // 1. Redraw LCD (fast partial sub-area patch when only digits or bar change).
    PartialRectList partials{};
#if STOPWATCH_BENCH
    const int64_t draw_t0 = esp_timer_get_time();
#endif
    const int lcd_dirty = draw_lcd_canvas(st, &partials);
#if STOPWATCH_BENCH
    watch::bench::record_draw(
        static_cast<uint32_t>(esp_timer_get_time() - draw_t0), lcd_dirty);
#endif
    if (lcd_dirty == 2) {
        for (int i = 0; i < partials.count; ++i) {
            lv_obj_invalidate_area(s_lcd_canvas, &partials.rects[i]);
        }
    } else if (lcd_dirty == 1) {
        lv_obj_invalidate(s_lcd_canvas);
    }

    const WeatherBayKey next_wx_key = compute_weather_bay_key(st, s_forecast_page);
    const bool wx_bay_dirty = (!s_wx_bay_cached || next_wx_key != s_cached_wx_key);

    const uint32_t outer_sig = compute_outer_ui_sig(st);
    const bool outer_same = (s_outer_sig_valid && outer_sig == s_prev_outer_sig);
    if (outer_same && lcd_dirty != 1 && !wx_bay_dirty) {
        return;
    }
    s_prev_outer_sig = outer_sig;
    s_outer_sig_valid = true;

    // 2. Update EL aura outline around the LCD bezel.
    lv_obj_set_hidden(s_el_ring, !s_el_on);
    lv_obj_set_hidden(s_lcd_el_label, false);

    if (!s_wings_cached || s_cached_wing_wifi != st.wifi_connected ||
        s_cached_wing_bt != st.bluetooth_enabled) {
        s_wings_cached = true;
        s_cached_wing_wifi = st.wifi_connected;
        s_cached_wing_bt = st.bluetooth_enabled;
        draw_wings(st);
        lv_obj_invalidate(s_left_wing_canvas);
        lv_obj_invalidate(s_right_wing_canvas);
    }

    if (wx_bay_dirty) {
        s_wx_bay_cached = true;
        s_cached_wx_key = next_wx_key;
        ++s_wx_bay_render_count;
        draw_weather_bay(st);
        lv_obj_invalidate(s_weather_canvas);
    }

    // 3. Dynamic city label, wing readouts & surrounding mode cues.
    set_label_text_if_changed(s_brand_right_label, st.city[0] != '\0' ? st.city : "ZURICH");

    if (st.wifi_connected) {
        char rssi_buf[12];
        snprintf(rssi_buf, sizeof(rssi_buf), "%d", static_cast<int>(st.wifi_rssi));
        set_label_text_if_changed(s_left_wing_label, rssi_buf);
    } else {
        set_label_text_if_changed(s_left_wing_label, "--");
    }
    if (!s_style_cache.valid || s_style_cache.left_wifi != st.wifi_connected) {
        s_style_cache.left_wifi = st.wifi_connected;
        lv_obj_set_style_text_color(
            s_left_wing_label,
            lv_color_hex(st.wifi_connected ? 0x6D9DF2 : 0x647082),
            LV_PART_MAIN);
    }

    if (st.imu_available) {
        char step_buf[12];
        if (st.step_count >= 1000U) {
            snprintf(step_buf, sizeof(step_buf), "%.1fK",
                     static_cast<double>(st.step_count) / 1000.0);
        } else {
            snprintf(step_buf, sizeof(step_buf), "%lu",
                     static_cast<unsigned long>(st.step_count));
        }
        set_label_text_if_changed(s_right_wing_label, step_buf);
    } else {
        set_label_text_if_changed(s_right_wing_label, st.bluetooth_enabled ? "BLE" : "OFF");
    }
    if (!s_style_cache.valid || s_style_cache.right_imu != st.imu_available) {
        s_style_cache.right_imu = st.imu_available;
        lv_obj_set_style_text_color(
            s_right_wing_label,
            lv_color_hex(st.imu_available ? 0x88AEE8 : 0x647082),
            LV_PART_MAIN);
    }

    if (s_mode == FaceMode::Clock) {
        set_label_text_if_changed(s_mode_top_label, st.safe_mode ? "SAFE" : "MODE");
        set_label_text_if_changed(s_bottom_left_label, "LIGHT");
        set_label_text_if_changed(s_bottom_right_label, "FORECAST");
    } else if (s_mode == FaceMode::Alarm) {
        set_label_text_if_changed(s_mode_top_label, "ALARM");
        set_label_text_if_changed(s_bottom_left_label, "LIGHT");
        set_label_text_if_changed(s_bottom_right_label,
                                  st.alarm_ringing ? "STOP" : (st.alarm_enabled ? "ARMED" : "OFF"));
    } else if (s_mode == FaceMode::Stopwatch) {
        set_label_text_if_changed(s_mode_top_label, "CHRONO");
        set_label_text_if_changed(s_bottom_left_label, "LIGHT");
        set_label_text_if_changed(s_bottom_right_label,
                                  st.stopwatch_running ? "PAUSE" : (st.lap_count > 0 ? "RUN/LAP" : "START"));
    } else if (s_mode == FaceMode::Timer) {
        set_label_text_if_changed(s_mode_top_label, "TIMER");
        set_label_text_if_changed(s_bottom_left_label, "LIGHT");
        set_label_text_if_changed(s_bottom_right_label,
                                  st.timer_finished ? "CLEAR" : (st.timer_running ? "PAUSE" : "START"));
    } else {
        set_label_text_if_changed(s_mode_top_label, "SYSTEM");
        set_label_text_if_changed(s_bottom_left_label, "LIGHT");
        static const char * kSysBtn[3] = {"PAGE 1/3", "LOGS 2/3", "PORT 3/3"};
        set_label_text_if_changed(s_bottom_right_label, kSysBtn[st.sys_subpage % 3U]);
    }

    // 4. LCD micro-annotations (switched cleanly for all modes + EL color).
    const lv_color_t lcd_ink = lv_color_hex(s_el_on ? 0x061A22 : 0x181E24);
    if (!s_style_cache.valid || s_style_cache.el != s_el_on) {
        lv_obj_set_style_text_color(s_lcd_badge_label, lcd_ink, LV_PART_MAIN);
        lv_obj_set_style_text_color(s_lcd_el_label, lcd_ink, LV_PART_MAIN);
        lv_obj_set_style_text_color(s_lcd_humidity_pct_label, lcd_ink, LV_PART_MAIN);
        lv_obj_set_style_text_color(s_lcd_col1_tag, lcd_ink, LV_PART_MAIN);
        lv_obj_set_style_text_color(s_lcd_col2_tag, lcd_ink, LV_PART_MAIN);
        lv_obj_set_style_text_color(s_lcd_col3_tag, lcd_ink, LV_PART_MAIN);
        for (int i = 0; i < 5; ++i) {
            lv_obj_set_style_text_color(s_sys_lines[i], lcd_ink, LV_PART_MAIN);
        }
    }

    if (st.segment_test_active) {
        set_label_text_if_changed(s_lcd_el_label, "TEST");
    } else if ((s_mode == FaceMode::Timer && st.timer_finished) ||
               (s_mode == FaceMode::Alarm && st.alarm_ringing)) {
        set_label_text_if_changed(s_lcd_el_label, "RING!");
    } else if (s_mode == FaceMode::Stopwatch && !s_el_on && st.lap_count > 0U) {
        char lap_badge[12];
        snprintf(lap_badge, sizeof(lap_badge), "L%u/%u",
                 static_cast<unsigned>(st.lap_view + 1U),
                 static_cast<unsigned>(st.lap_count));
        set_label_text_if_changed(s_lcd_el_label, lap_badge);
    } else if (s_el_on) {
        set_label_text_if_changed(s_lcd_el_label, "EL");
    } else {
        set_label_text_if_changed(s_lcd_el_label, "");
    }

    if (s_mode == FaceMode::System) {
        lv_obj_set_hidden(s_lcd_badge_label, true);
        lv_obj_set_hidden(s_lcd_humidity_pct_label, true);
        lv_obj_set_hidden(s_lcd_col1_tag, true);
        lv_obj_set_hidden(s_lcd_col2_tag, true);
        lv_obj_set_hidden(s_lcd_col3_tag, true);
        lv_obj_set_hidden(s_sys_group, false);

        char lines[5][44] = {};
        const uint8_t sub = st.sys_subpage % 3U;
        if (sub == 0U) {
            snprintf(lines[0], sizeof(lines[0]), "%s %s  DIAG 1/3",
                     st.city[0] != '\0' ? st.city : "ZURICH",
                     st.safe_mode ? "[SAFE MODE]" : "24H C");
            snprintf(lines[1], sizeof(lines[1]), "BAT %u%% %umV%s USB %umV",
                     static_cast<unsigned>(st.battery_percent),
                     static_cast<unsigned>(st.battery_mv),
                     st.battery_charging ? "+" : "",
                     static_cast<unsigned>(st.vbus_mv));
            snprintf(lines[2], sizeof(lines[2]), "WIFI %s %ddBm IMU %s %lu",
                     st.wifi_connected ? "ON" : "OFF",
                     static_cast<int>(st.wifi_rssi),
                     st.imu_available ? "OK" : "--",
                     static_cast<unsigned long>(st.step_count));
            snprintf(lines[3], sizeof(lines[3]), "RAM %uK PSRAM %uK %uMHz",
                     static_cast<unsigned>(st.free_dram_kb),
                     static_cast<unsigned>(st.free_psram_kb),
                     static_cast<unsigned>(st.cpu_mhz));
            snprintf(lines[4], sizeof(lines[4]), "%s",
                     st.coredump_present ? "COREDUMP PRESENT! SEE HUB"
                                         : (st.sound_enabled ? "SND:ON  HOLD B: MUTE/TEST"
                                                             : "SND:MUTE HOLD B: UNMUTE"));
        } else if (sub == 1U) {
            if (st.log_line_count == 0U) {
                snprintf(lines[0], sizeof(lines[0]), "EVENT RING LOG (2/3)");
                snprintf(lines[1], sizeof(lines[1]), "(no entries recorded yet)");
            } else {
                for (int i = 0; i < 5; ++i) {
                    if (i < st.log_line_count) {
                        snprintf(lines[i], sizeof(lines[i]), "%s", st.log_lines[i]);
                    }
                }
            }
        } else {
            if (st.portal_active) {
                snprintf(lines[0], sizeof(lines[0]), "AP: %s",
                         st.portal_ssid[0] != '\0' ? st.portal_ssid : "CASIO-SW");
                snprintf(lines[1], sizeof(lines[1]), "AP PW: %s",
                         st.portal_pass[0] != '\0' ? st.portal_pass : "--------");
                snprintf(lines[2], sizeof(lines[2]), "URL: http://%s",
                         st.portal_ip[0] != '\0' ? st.portal_ip : "192.168.4.1");
                snprintf(lines[3], sizeof(lines[3]), "SETUP KEY: %s",
                         st.portal_key[0] != '\0' ? st.portal_key : "--------");
                snprintf(lines[4], sizeof(lines[4]), "HOLD B: CLOSE PORTAL");
            } else {
                snprintf(lines[0], sizeof(lines[0]), "WEB & USB SETUP HUB (3/3)");
                snprintf(lines[1], sizeof(lines[1]), "PORTAL: OFF (HOLD B: AP)");
                snprintf(lines[2], sizeof(lines[2]), "SND:%s HAP:%s CHM:%s TLT:%s",
                         st.sound_enabled ? "Y" : "N",
                         st.haptic_enabled ? "Y" : "N",
                         st.hourly_chime ? "Y" : "N",
                         st.tilt_wake_enabled ? "Y" : "N");
                snprintf(lines[3], sizeof(lines[3]), "STK HWM:%u  STRIKES:%u",
                         static_cast<unsigned>(st.stack_hwm_words),
                         static_cast<unsigned>(st.boot_strikes));
                snprintf(lines[4], sizeof(lines[4]), "HTML HUB: USB COM OR WI-FI");
            }
        }
        for (int i = 0; i < 5; ++i) {
            set_label_text_if_changed(s_sys_lines[i], lines[i]);
        }
    } else {
        lv_obj_set_hidden(s_sys_group, true);
        lv_obj_set_hidden(s_lcd_badge_label, false);
        lv_obj_set_hidden(s_lcd_col1_tag, false);
        lv_obj_set_hidden(s_lcd_col2_tag, false);
        lv_obj_set_hidden(s_lcd_col3_tag, false);

        const bool want_small_badge = (s_mode != FaceMode::Clock);
        if (!s_style_cache.valid || s_style_cache.badge_small != want_small_badge) {
            s_style_cache.badge_small = want_small_badge;
            lv_obj_set_style_text_font(
                s_lcd_badge_label,
                want_small_badge ? &lv_font_montserrat_12 : &lv_font_montserrat_14,
                LV_PART_MAIN);
        }

        if (s_mode == FaceMode::Stopwatch) {
            lv_obj_set_hidden(s_lcd_humidity_pct_label, true);
            set_label_text_if_changed(s_lcd_badge_label,
                                      st.stopwatch_running ? "STW RUN" : "STW PAU");
        } else if (s_mode == FaceMode::Timer) {
            lv_obj_set_hidden(s_lcd_humidity_pct_label, true);
            const unsigned pm = static_cast<unsigned>(
                kTimerPresetSeconds[st.timer_preset_idx < kTimerPresetCount ? st.timer_preset_idx : 3U] / 60U);
            char tbadge[12];
            if (st.timer_finished) {
                snprintf(tbadge, sizeof(tbadge), "TMR END");
            } else {
                snprintf(tbadge, sizeof(tbadge), "TMR %uM", pm);
            }
            set_label_text_if_changed(s_lcd_badge_label, tbadge);
        } else if (s_mode == FaceMode::Alarm) {
            lv_obj_set_hidden(s_lcd_humidity_pct_label, true);
            set_label_text_if_changed(s_lcd_badge_label,
                                      st.alarm_ringing ? "WAKE!" : (st.alarm_enabled ? "ALM ON" : "ALM OFF"));
        } else {
            lv_obj_set_hidden(s_lcd_humidity_pct_label, false);
            set_label_text_if_changed(s_lcd_humidity_pct_label,
                                      (s_forecast_page >= 1) ? "%RN" : "%RH");
            set_label_text_if_changed(s_lcd_badge_label, st.segment_test_active ? "888" : "24H");
        }

        if (s_mode == FaceMode::Stopwatch && st.lap_count > 0U) {
            char ltag[12];
            snprintf(ltag, sizeof(ltag), "LAP %u/%u",
                     static_cast<unsigned>(st.lap_view + 1U),
                     static_cast<unsigned>(st.lap_count));
            set_label_text_if_changed(s_lcd_col1_tag, ltag);
            set_label_text_if_changed(s_lcd_col2_tag, ".CS");
        } else if (s_mode == FaceMode::Timer) {
            set_label_text_if_changed(s_lcd_col1_tag, "END");
            set_label_text_if_changed(s_lcd_col2_tag, "PRESET");
        } else if (s_mode == FaceMode::Alarm) {
            set_label_text_if_changed(s_lcd_col1_tag, "IN");
            set_label_text_if_changed(s_lcd_col2_tag, st.quiet_hours ? "QT ON" : "QT OFF");
        } else {
            set_label_text_if_changed(s_lcd_col1_tag, "RISE");
            set_label_text_if_changed(s_lcd_col2_tag, "SET");
        }

        if (s_forecast_page >= 1 && s_forecast_page <= 3 &&
            st.weather.hourly[s_forecast_page - 1].valid) {
            static const char * kRainTags[3] = {"+3H %", "+6H %", "+12H%"};
            set_label_text_if_changed(s_lcd_col3_tag, kRainTags[s_forecast_page - 1]);
        } else {
            set_label_text_if_changed(s_lcd_col3_tag,
                                      (!st.weather.wind_valid && st.weather.precip_valid) ? "RAIN%" : "KM/H");
        }
    }

    // 5. Bottom temperature pill readout (always Celsius, shows +3H/+6H/+12H when cycled).
    char pill_text[20] = "--\xC2\xB0""C";
    if (s_forecast_page >= 1 && s_forecast_page <= 3) {
        static const char * kPrefix[3] = {"+3H", "+6H", "+12H"};
        const HourlyForecast & fc = st.weather.hourly[s_forecast_page - 1];
        if (fc.valid) {
            snprintf(pill_text, sizeof(pill_text), "%s %d\xC2\xB0""C",
                     kPrefix[s_forecast_page - 1],
                     static_cast<int>(lroundf(fc.temperature_c)));
        } else {
            snprintf(pill_text, sizeof(pill_text), "%s --\xC2\xB0""C",
                     kPrefix[s_forecast_page - 1]);
        }
    } else if (st.weather.current_valid) {
        snprintf(pill_text, sizeof(pill_text), "%d\xC2\xB0""C",
                 static_cast<int>(lroundf(st.weather.temperature_c)));
    }
    set_label_text_if_changed(s_temp_pill_label, pill_text);
    const bool want_temp_fc = (s_forecast_page >= 1);
    if (!s_style_cache.valid || s_style_cache.temp_fc != want_temp_fc) {
        s_style_cache.temp_fc = want_temp_fc;
        lv_obj_set_style_text_color(
            s_temp_pill_label,
            want_temp_fc ? lv_color_hex(0x64B5F6) : lv_color_hex(0x4C8CF5),
            LV_PART_MAIN);
    }
    s_style_cache.el = s_el_on;
    s_style_cache.valid = true;
}

}  // namespace

void create(lv_obj_t * parent) {
    s_root = lv_obj_create(parent);
    lv_obj_remove_style_all(s_root);
    lv_obj_set_pos(s_root, 0, 0);
    lv_obj_set_size(s_root, kFaceSize, kFaceSize);
    lv_obj_set_style_bg_color(s_root, lv_color_hex(0x000000), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(s_root, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_set_scrollable(s_root, false);
    lv_obj_set_clickable(s_root, true);
    lv_obj_add_event_cb(s_root, on_face_clicked, LV_EVENT_CLICKED, nullptr);

    if (s_chrome_buf == nullptr) {
        s_chrome_buf = alloc_rgb565_buffer(kFaceSize, kFaceSize);
    }
    if (s_lcd_buf == nullptr) {
        s_lcd_buf = alloc_rgb565_buffer(kLcdCanvasW, kLcdCanvasH);
    }
    if (s_left_wing_buf == nullptr) {
        s_left_wing_buf = alloc_rgb565_buffer(kWingW, kWingH);
    }
    if (s_right_wing_buf == nullptr) {
        s_right_wing_buf = alloc_rgb565_buffer(kWingW, kWingH);
    }
    if (s_weather_buf == nullptr) {
        s_weather_buf = alloc_rgb565_buffer(kWeatherBayW, kWeatherBayH);
    }

    // Pre-bake Normal + EL digit sprites and static LCD backdrop pool once at boot
    // so mode cycling and first EL presses incur zero ghost/polygon rebuild lag.
    ensure_digit_sprites(false);
    ensure_digit_sprites(true);
    ensure_lcd_static_backdrop(FaceMode::Clock, false);
    ensure_lcd_static_backdrop(FaceMode::Clock, true);
    ensure_lcd_static_backdrop(FaceMode::Stopwatch, false);
    ensure_lcd_static_backdrop(FaceMode::Stopwatch, true);
    ensure_lcd_static_backdrop(FaceMode::System, false);
    ensure_lcd_static_backdrop(FaceMode::System, true);
    ensure_lcd_static_backdrop(FaceMode::Clock, false);

    draw_chrome_canvas();
    s_chrome_canvas = make_canvas(s_root, s_chrome_buf, 0, 0, kFaceSize, kFaceSize);

    // Electroluminescent outer cyan glow ring around LCD when EL is on.
    s_el_ring = lv_obj_create(s_root);
    lv_obj_remove_style_all(s_el_ring);
    lv_obj_set_pos(s_el_ring, kLcdOuterX - 2, kLcdOuterY - 2);
    lv_obj_set_size(s_el_ring, kLcdOuterW + 4, kLcdOuterH + 4);
    lv_obj_set_style_radius(s_el_ring, 14, LV_PART_MAIN);
    lv_obj_set_style_border_width(s_el_ring, 3, LV_PART_MAIN);
    lv_obj_set_style_border_color(s_el_ring, lv_color_hex(0x52EBF6), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(s_el_ring, LV_OPA_TRANSP, LV_PART_MAIN);
    lv_obj_set_clickable(s_el_ring, false);
    lv_obj_set_hidden(s_el_ring, true);

    s_lcd_canvas =
        make_canvas(s_root, s_lcd_buf, kLcdCanvasX, kLcdCanvasY, kLcdCanvasW, kLcdCanvasH);
    s_left_wing_canvas =
        make_canvas(s_root, s_left_wing_buf, kLeftWingX, kWingY, kWingW, kWingH);
    s_right_wing_canvas =
        make_canvas(s_root, s_right_wing_buf, kRightWingX, kWingY, kWingW, kWingH);
    s_weather_canvas = make_canvas(s_root, s_weather_buf, kWeatherBayX, kWeatherBayY,
                                   kWeatherBayW, kWeatherBayH);

    // Top canopy CASIO label (F-91W gold italicized wordmark is painted on s_chrome_canvas).
    s_casio_top_label = make_label(s_root, "CASIO", 146, 42, 96, 26,
                                   &lv_font_montserrat_20,
                                   lv_color_hex(0xF6F8FA), LV_TEXT_ALIGN_LEFT);
    lv_obj_set_style_text_letter_space(s_casio_top_label, 2, LV_PART_MAIN);

    // Sub-canopy & lower action cues.
    s_mode_top_label = make_label(s_root, "MODE", 110, 84, 98, 18,
                                  &lv_font_montserrat_14,
                                  lv_color_hex(0xE0E5EC), LV_TEXT_ALIGN_LEFT);
    s_brand_right_label = make_label(s_root, "ZURICH", 270, 83, 104, 18,
                                     &lv_font_montserrat_14,
                                     lv_color_hex(0x8E99A8), LV_TEXT_ALIGN_RIGHT);
    lv_obj_set_style_text_letter_space(s_brand_right_label, 1, LV_PART_MAIN);

    s_left_wing_label = make_label(s_root, "--", kLeftWingX, kWingY + 48, kWingW, 16,
                                   &lv_font_montserrat_12,
                                   lv_color_hex(0x6D9DF2), LV_TEXT_ALIGN_CENTER);
    s_right_wing_label = make_label(s_root, "BLE", kRightWingX, kWingY + 48, kWingW, 16,
                                    &lv_font_montserrat_12,
                                    lv_color_hex(0x647082), LV_TEXT_ALIGN_CENTER);

    s_bottom_left_label = make_label(s_root, "LIGHT", 110, 368, 86, 18,
                                     &lv_font_montserrat_14,
                                     lv_color_hex(0xD8E0EA), LV_TEXT_ALIGN_LEFT);
    s_bottom_right_label = make_label(s_root, "FORECAST", 268, 368, 90, 18,
                                      &lv_font_montserrat_14,
                                      lv_color_hex(0xD8E0EA), LV_TEXT_ALIGN_RIGHT);

    // Inside LCD overlays (recolored live for EL glow & hidden cleanly in System mode).
    s_lcd_humidity_pct_label =
        make_label(s_root, "%RH", kLcdCanvasX + 123, kLcdCanvasY + 9, 36, 14,
                   &lv_font_montserrat_12, lv_color_hex(0x181E24), LV_TEXT_ALIGN_LEFT);
    s_lcd_badge_label =
        make_label(s_root, "24H", kLcdCanvasX + 224, kLcdCanvasY + 59, 78, 16,
                   &lv_font_montserrat_14, lv_color_hex(0x181E24), LV_TEXT_ALIGN_RIGHT);
    s_lcd_el_label =
        make_label(s_root, "", kLcdCanvasX + 246, kLcdCanvasY + 78, 56, 14,
                   &lv_font_montserrat_12, lv_color_hex(0x181E24), LV_TEXT_ALIGN_RIGHT);

    s_lcd_col1_tag =
        make_label(s_root, "RISE", kLcdCanvasX + 34, kLcdCanvasY + 183, 62, 14,
                   &lv_font_montserrat_12, lv_color_hex(0x181E24), LV_TEXT_ALIGN_CENTER);
    s_lcd_col2_tag =
        make_label(s_root, "SET", kLcdCanvasX + 114, kLcdCanvasY + 183, 62, 14,
                   &lv_font_montserrat_12, lv_color_hex(0x181E24), LV_TEXT_ALIGN_CENTER);
    s_lcd_col3_tag =
        make_label(s_root, "KM/H", kLcdCanvasX + 214, kLcdCanvasY + 183, 54, 14,
                   &lv_font_montserrat_12, lv_color_hex(0x181E24), LV_TEXT_ALIGN_CENTER);

    // System diagnostics container inside LCD middle band.
    s_sys_group = lv_obj_create(s_root);
    lv_obj_remove_style_all(s_sys_group);
    lv_obj_set_pos(s_sys_group, kLcdCanvasX + 12, kLcdCanvasY + 62);
    lv_obj_set_size(s_sys_group, kLcdCanvasW - 24, 134);
    lv_obj_set_style_bg_opa(s_sys_group, LV_OPA_TRANSP, LV_PART_MAIN);
    lv_obj_set_clickable(s_sys_group, false);
    lv_obj_set_hidden(s_sys_group, true);
    for (int i = 0; i < 5; ++i) {
        s_sys_lines[i] = make_label(s_sys_group, "", 0, i * 26, kLcdCanvasW - 24, 20,
                                    &lv_font_montserrat_14, lv_color_hex(0x181E24),
                                    LV_TEXT_ALIGN_LEFT);
    }

    // Temperature pill text over the dark chamfered bottom capsule.
    s_temp_pill_label = make_label(s_root, "--\xC2\xB0""C", kWeatherBayX + 40,
                                   kWeatherBayY + 5, 108, 18,
                                   &lv_font_montserrat_16,
                                   lv_color_hex(0x4C8CF5), LV_TEXT_ALIGN_CENTER);

    s_mode = FaceMode::Clock;
    s_forecast_page = 0;
    s_el_on = false;
    s_has_state = false;
    s_prev_lcd = LcdFastKey{};
    s_prev_aod_ui = false;
    s_wx_bay_cached = false;
    s_cached_wx_key = WeatherBayKey{};
    s_wx_bay_render_count = 0;
    reset_static_flags();
    set_state(State{});
}

WeatherBayKey compute_weather_bay_key(const State & state, uint8_t forecast_page) {
    WeatherBayKey key{};
    key.valid = true;
    key.forecast_page = forecast_page;
    key.time_valid = state.time_valid;
    key.moon_phase =
        state.time_valid ? moon_phase_eighths(state.year, state.month, state.day) : 3U;
    key.sun_times_valid = state.weather.sun_times_valid;
    key.sunrise_minute = state.weather.sunrise_minute;
    key.sunset_minute = state.weather.sunset_minute;
    key.wx_valid = state.weather.current_valid;
    key.wx_code = state.weather.weather_code;
    key.target_hour = state.time_valid ? state.hour : 14U;
    if (forecast_page >= 1U && forecast_page <= 3U &&
        state.weather.hourly[forecast_page - 1U].valid) {
        key.wx_valid = true;
        key.wx_code = state.weather.hourly[forecast_page - 1U].weather_code;
        key.target_hour = state.weather.hourly[forecast_page - 1U].hour;
    }
    return key;
}

uint32_t weather_bay_render_count() {
    return s_wx_bay_render_count;
}

void set_state(const State & state) {
    s_last_state = state;
    s_has_state = true;
    refresh_ui();
}

void cycle_mode() {
    switch (s_mode) {
        case FaceMode::Clock: s_mode = FaceMode::Alarm; break;
        case FaceMode::Alarm: s_mode = FaceMode::Stopwatch; break;
        case FaceMode::Stopwatch: s_mode = FaceMode::Timer; break;
        case FaceMode::Timer: s_mode = FaceMode::System; break;
        case FaceMode::System: s_mode = FaceMode::Clock; break;
    }
    if (s_has_state) refresh_ui();
}

void set_mode(FaceMode mode) {
    if (s_mode == mode) return;
    s_mode = mode;
    if (s_has_state) refresh_ui();
}

FaceMode current_mode() {
    return s_mode;
}

void cycle_forecast_page() {
    s_forecast_page = static_cast<uint8_t>((s_forecast_page + 1U) % 4U);
    if (s_has_state) refresh_ui();
}

uint8_t current_forecast_page() {
    return s_forecast_page;
}

void set_el_backlight(bool on) {
    if (s_el_on == on) return;
    s_el_on = on;
    if (s_has_state) refresh_ui();
}

void toggle_el_backlight() {
    s_el_on = !s_el_on;
    if (s_has_state) refresh_ui();
}

bool el_backlight_active() {
    return s_el_on;
}

void set_row3_tap_cb(void (*cb)(bool right_side)) {
    s_row3_tap_cb = cb;
}

}  // namespace ui
}  // namespace watch

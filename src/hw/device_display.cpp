#include "hw/device_display.h"
#include "perf_bench.h"

#include <Arduino.h>
#include <M5Unified.h>
#include <esp_heap_caps.h>
#if STOPWATCH_BENCH
#include <esp_timer.h>
#endif
#include <lvgl.h>
#include <utility/M5IOE1_Class.hpp>

namespace watch {
namespace hw {
namespace {

constexpr int kBufferLines = 48;
constexpr uint8_t kExpanderProbeAttempts = 20;
constexpr uint32_t kExpanderProbeDelayMs = 50;

uint8_t * s_buffer_a = nullptr;
uint8_t * s_buffer_b = nullptr;
bool s_flush_logged = false;

void flush(lv_display_t * display, const lv_area_t * area, uint8_t * pixels) {
#if STOPWATCH_BENCH
    const int64_t t0 = esp_timer_get_time();
#endif
    const int32_t width = area->x2 - area->x1 + 1;
    const int32_t height = area->y2 - area->y1 + 1;
    M5.Display.pushImage(
        area->x1, area->y1, width, height,
        reinterpret_cast<const lgfx::rgb565_t *>(pixels));
#if STOPWATCH_BENCH
    watch::bench::record_flush(
        static_cast<uint32_t>(esp_timer_get_time() - t0),
        static_cast<uint32_t>(width) * static_cast<uint32_t>(height),
        lv_display_flush_is_last(display));
#endif
    if (!s_flush_logged) {
        Serial.println("First LVGL flush reached the StopWatch display.");
        s_flush_logged = true;
    }
    lv_display_flush_ready(display);
}

void read_touch(lv_indev_t * indev, lv_indev_data_t * data) {
    LV_UNUSED(indev);
    const auto & touch = M5.Touch.getDetail();
    if (touch.isPressed()) {
        data->point.x = touch.x;
        data->point.y = touch.y;
        data->state = LV_INDEV_STATE_PRESSED;
    } else {
        data->state = LV_INDEV_STATE_RELEASED;
    }
}

uint8_t * allocate_buffer(size_t bytes) {
    void * buffer = heap_caps_malloc(
        bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (buffer == nullptr) {
        buffer = heap_caps_malloc(bytes, MALLOC_CAP_8BIT);
    }
    return static_cast<uint8_t *>(buffer);
}

bool enable_panel_power(m5::M5IOE1_Class & expander) {
    const uint8_t panel_pins[] = {
        m5::M5IOE1_Class::gpio4,
        m5::M5IOE1_Class::gpio5,
        m5::M5IOE1_Class::gpio8
    };
    for (uint8_t pin : panel_pins) {
        if (!expander.setHighImpedance(pin, false) ||
            !expander.setDirection(pin, true) ||
            !expander.digitalWrite(pin, true)) {
            Serial.printf("Could not enable StopWatch display GPIO %u.\n",
                          static_cast<unsigned>(pin));
            return false;
        }
    }
    return true;
}

bool prepare_panel_power() {
    delay(100);
    if (!m5::In_I2C.begin(I2C_NUM_0, 47, 48)) {
        Serial.println("Could not start the StopWatch internal I2C bus.");
        return false;
    }

    m5::M5IOE1_Class primary;
    m5::M5IOE1_Class secondary(0x6F);
    for (uint8_t attempt = 1; attempt <= kExpanderProbeAttempts; ++attempt) {
        if (primary.begin()) {
            Serial.printf("Found the primary StopWatch IO expander on probe %u.\n",
                          static_cast<unsigned>(attempt));
            return enable_panel_power(primary);
        }
        if (secondary.begin()) {
            Serial.printf("Found the secondary StopWatch IO expander on probe %u.\n",
                          static_cast<unsigned>(attempt));
            return enable_panel_power(secondary);
        }
        Serial.printf("StopWatch IO expander probe %u/%u failed.\n",
                      static_cast<unsigned>(attempt),
                      static_cast<unsigned>(kExpanderProbeAttempts));
        if (attempt < kExpanderProbeAttempts) delay(kExpanderProbeDelayMs);
    }
    Serial.println("Could not find the StopWatch IO expander after retries.");
    return false;
}

}  // namespace

bool begin_display() {
    if (!prepare_panel_power()) return false;
    delay(50);

    auto config = M5.config();
    M5.begin(config);
    const int panel_width = M5.Display.width();
    const int panel_height = M5.Display.height();
    Serial.printf("StopWatch display: board=%u, panel=%d x %d\n",
                  static_cast<unsigned>(M5.getBoard()),
                  panel_width, panel_height);
    if (panel_width <= 0 || panel_height <= 0) {
        Serial.println("M5Unified did not initialize a display panel.");
        return false;
    }

    lv_init();
    lv_display_t * display = lv_display_create(panel_width, panel_height);
    if (display == nullptr) {
        Serial.println("Could not create the LVGL display.");
        return false;
    }
    lv_display_set_color_format(display, LV_COLOR_FORMAT_RGB565);
    const lv_color_format_t cf = lv_display_get_color_format(display);
    const uint32_t stride =
        lv_draw_buf_width_to_stride(static_cast<uint32_t>(panel_width), cf);
    if (stride == 0U) {
        Serial.println("Could not compute LVGL draw buffer stride.");
        return false;
    }
    const size_t bytes =
        static_cast<size_t>(stride) * static_cast<size_t>(kBufferLines);
    s_buffer_a = allocate_buffer(bytes);
    s_buffer_b = allocate_buffer(bytes);
    if (s_buffer_a == nullptr || s_buffer_b == nullptr) {
        Serial.println("Could not allocate both LVGL draw buffers.");
        return false;
    }

    lv_display_set_buffers_with_stride(display, s_buffer_a, s_buffer_b,
                                       static_cast<uint32_t>(bytes), stride,
                                       LV_DISPLAY_RENDER_MODE_PARTIAL);
    lv_display_set_flush_cb(display, flush);

    lv_indev_t * touch = lv_indev_create();
    if (touch == nullptr) {
        Serial.println("Could not create the LVGL touch input.");
        return false;
    }
    lv_indev_set_type(touch, LV_INDEV_TYPE_POINTER);
    lv_indev_set_display(touch, display);
    lv_indev_set_read_cb(touch, read_touch);

    M5.Display.setBrightness(160);
    return true;
}

void poll_display() {
    M5.update();
}

}  // namespace hw
}  // namespace watch

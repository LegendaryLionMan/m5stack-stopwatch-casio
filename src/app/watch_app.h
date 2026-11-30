#pragma once

#include <cstdint>

namespace watch {

enum class ButtonId : uint8_t {
  LeftA = 0,
  RightB = 1,
};

enum class ButtonEvent : uint8_t {
  ShortPress = 0,
  DoublePress = 1,
  LongPress = 2,
};

struct AppContext {
  uint32_t now_ms = 0;
  bool usb_powered = false;
  uint16_t battery_mv = 0;
  uint16_t vbus_mv = 0;
  bool imu_available = false;
};

/// Minimal reusable lifecycle interface for StopWatch watch apps & carousels.
/// Future multi-app launchers or swipe carousels host WatchApp implementations
/// inside LVGL screen containers with zero hardware coupling in app logic.
class WatchApp {
 public:
  virtual ~WatchApp() = default;

  virtual const char* id() const = 0;
  virtual const char* title() const = 0;

  virtual void on_start(const AppContext& ctx) = 0;
  virtual void on_tick(const AppContext& ctx) = 0;
  virtual bool on_button(ButtonId btn, ButtonEvent ev, const AppContext& ctx) = 0;
  virtual bool on_touch(int16_t x, int16_t y, const AppContext& ctx) {
    (void)x;
    (void)y;
    (void)ctx;
    return false;
  }
  virtual bool on_shake(const AppContext& ctx) {
    (void)ctx;
    return false;
  }
  virtual void on_sleep() {}
  virtual void on_wake() {}
  virtual void on_exit() {}
};

}  // namespace watch

#pragma once

#include <cstdint>
#include "watch/watch_state.h"

namespace watch {
namespace hw {

enum class WakeCause : uint8_t {
  None = 0,
  Button = 1,
  AlarmTimer = 2,
  Other = 3,
  Rejected = 4,
};

void sample_power_and_memory(State* state);
void set_cpu_mhz(uint32_t mhz);

// Safely puts CO5300 panel + ESP32-S3 into light sleep ONLY when running on battery
// (VBUS < 4000 mV and not charging). Arms BtnA/BtnB digital GPIO interrupts plus
// an optional wake timer (e.g. seconds until a scheduled daily alarm).
WakeCause enter_battery_light_sleep(uint8_t restore_brightness,
                                    uint32_t wake_timer_seconds = 0);

}  // namespace hw
}  // namespace watch

#pragma once

#include <cstddef>
#include <cstdint>
#include <esp_system.h>

#include "watch/watch_state.h"

namespace watch {
namespace hw {

struct BootHealth {
  bool safe_mode = false;
  bool coredump_present = false;
  uint8_t boot_strikes = 0;
  char coredump_summary[64] = {};
};

BootHealth begin_storage(esp_reset_reason_t reason);
void mark_boot_healthy();
void reset_boot_strikes();
bool erase_coredump();

bool load_watch_config(WatchConfig* out);
bool save_watch_config(const WatchConfig& cfg);
bool reset_watch_config_defaults(WatchConfig* out);

bool rtc_time_is_utc();
bool set_rtc_time_is_utc(bool is_utc);

}  // namespace hw
}  // namespace watch

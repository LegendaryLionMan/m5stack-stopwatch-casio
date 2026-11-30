#pragma once

#include <cstdint>

#include "perf_bench.h"
#include "watch/watch_state.h"

namespace watch {
namespace hw {

struct PortalEvents {
  bool config_changed = false;
  bool network_changed = false;
  bool feedback_changed = false;
  bool reset_config_requested = false;
  bool erase_coredump_requested = false;
  bool portal_toggle_requested = false;
  bool portal_enable_value = false;
  bool test_beep = false;
  bool test_haptic = false;
  bool toggle_el = false;
  bool cycle_mode = false;
  bool cycle_forecast = false;
  bool chrono_lap = false;
  bool timer_toggle = false;
  bool timer_reset = false;
  bool reset_steps = false;
  bool seg_test = false;
  bool alarm_toggle = false;
  bool alarm_hour = false;
  bool alarm_min = false;
#if STOPWATCH_BENCH
  bool reset_perf = false;
  bool bench_chrono_start = false;
  bool bench_chrono_stop = false;
  bool bench_mode_clock = false;
#endif
};

struct PortalRuntimeContext {
  const State* state = nullptr;
  WatchConfig* config = nullptr;
  const char* coredump_summary = "";
  const char* reset_reason = "";
};

bool start_portal(bool start_softap);
void stop_portal();
bool portal_is_active();
bool portal_softap_active();
const char* portal_ssid();
void portal_address(char* out, size_t out_size);

PortalEvents poll_portal_and_serial(const PortalRuntimeContext& ctx);

}  // namespace hw
}  // namespace watch

#pragma once

#include <cstddef>
#include <cstdint>

#include "perf_bench.h"
#include "watch/watch_state.h"

namespace watch {
namespace hw {

enum class PortalAction : uint8_t {
  ApplyConfig = 0,
  ResetConfig = 1,
  EraseCoredump = 2,
  PortalOn = 3,
  PortalOff = 4,
  TestBeep = 5,
  TestHaptic = 6,
  ToggleEl = 7,
  CycleMode = 8,
  CycleForecast = 9,
  ChronoLap = 10,
  TimerToggle = 11,
  TimerReset = 12,
  ResetSteps = 13,
  SegTest = 14,
  AlarmToggle = 15,
  AlarmHour = 16,
  AlarmMin = 17,
#if STOPWATCH_BENCH
  ResetPerf = 18,
  BenchChronoStart = 19,
  BenchChronoStop = 20,
  BenchModeClock = 21,
#endif
};

struct PortalEvents {
  static constexpr size_t kMaxQueuedActions = 32;
  PortalAction actions[kMaxQueuedActions] = {};
  uint8_t action_count = 0;
  bool network_changed = false;
  bool ssid_cleared = false;
  bool feedback_changed = false;

  bool enqueue_action(PortalAction action) {
    if (action_count >= kMaxQueuedActions) return false;
    actions[action_count++] = action;
    return true;
  }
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
const char* portal_password();
const char* portal_setup_key();
void portal_address(char* out, size_t out_size);

PortalEvents poll_portal_and_serial(const PortalRuntimeContext& ctx);

}  // namespace hw
}  // namespace watch

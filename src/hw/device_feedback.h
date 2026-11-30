#pragma once

#include <cstdint>

namespace watch {
namespace hw {

struct FeedbackSettings {
  bool haptic_enabled = true;
  bool speaker_enabled = true;
  bool hourly_chime = true;
  bool tilt_wake_enabled = true;
};

struct ImuSnapshot {
  bool available = false;
  uint32_t step_count = 0;
  bool tilt_wake_triggered = false;
  bool shake_triggered = false;
};

bool begin_feedback(const FeedbackSettings& settings);
void apply_feedback_settings(const FeedbackSettings& settings);

// Must be called frequently (~20-100 Hz) from loop() to end timed pulses,
// sequence multi-note chimes, and sample the BMI270 IMU.
ImuSnapshot poll_feedback(uint32_t now_ms, bool allow_tilt_wake);

void trigger_haptic_pulse(uint16_t duration_ms, uint8_t strength = 210);
void trigger_tone(uint16_t freq_hz, uint16_t duration_ms);

void play_key_chirp();
void play_lap_feedback();
void play_hourly_chime();
void play_alarm_burst(bool retro_melody = true);
void play_retro_fanfare();
void stop_all_feedback();

bool imu_available();
uint32_t current_step_count();
void reset_step_count();

}  // namespace hw
}  // namespace watch

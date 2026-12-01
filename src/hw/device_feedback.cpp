#include "hw/device_feedback.h"

#include <Arduino.h>
#include <M5Unified.h>
#include <math.h>

namespace watch {
namespace hw {
namespace {

constexpr uint32_t kImuPollIntervalMs = 45;
constexpr uint32_t kTiltCooldownMs = 2200;
constexpr uint32_t kShakeCooldownMs = 1800;
constexpr uint32_t kMinTiltAwayMs = 350;
constexpr uint32_t kMinStepIntervalMs = 260;
constexpr uint32_t kMaxStepIntervalMs = 1400;

struct ToneStep {
  uint16_t freq_hz;
  uint16_t duration_ms;
  uint16_t gap_ms;
};

FeedbackSettings s_settings;
bool s_speaker_ready = false;
bool s_imu_ready = false;

bool s_vib_active = false;
uint32_t s_vib_end_ms = 0;

constexpr size_t kMaxToneQueue = 12;
ToneStep s_tone_queue[kMaxToneQueue] = {};
size_t s_tone_head = 0;
size_t s_tone_tail = 0;
bool s_tone_playing = false;
uint32_t s_tone_next_ms = 0;

uint32_t s_last_imu_poll_ms = 0;
float s_lp_mag = 1.0f;
bool s_was_tilted_away = false;
uint32_t s_tilted_away_since_ms = 0;
uint32_t s_last_tilt_wake_ms = 0;

uint8_t s_shake_peaks = 0;
uint32_t s_first_shake_ms = 0;
uint32_t s_last_shake_ms = 0;

bool s_step_armed = false;
bool s_has_last_step = false;
uint32_t s_last_step_ms = 0;
uint8_t s_stride_confirm = 0;
uint32_t s_step_count = 0;

void enqueue_tone(uint16_t freq_hz, uint16_t duration_ms, uint16_t gap_ms) {
  if (!s_speaker_ready || !s_settings.speaker_enabled) return;
  const size_t next = (s_tone_tail + 1) % kMaxToneQueue;
  if (next == s_tone_head) return;
  s_tone_queue[s_tone_tail] = {freq_hz, duration_ms, gap_ms};
  s_tone_tail = next;
}

void service_vibration(uint32_t now_ms) {
  if (s_vib_active && static_cast<int32_t>(now_ms - s_vib_end_ms) >= 0) {
    M5.Power.setVibration(0);
    s_vib_active = false;
  }
}

void service_speaker(uint32_t now_ms) {
  if (!s_speaker_ready) return;
  if (s_tone_playing) {
    if (static_cast<int32_t>(now_ms - s_tone_next_ms) < 0) return;
    s_tone_playing = false;
  }
  if (s_tone_head == s_tone_tail) return;

  const ToneStep step = s_tone_queue[s_tone_head];
  s_tone_head = (s_tone_head + 1) % kMaxToneQueue;
  if (step.freq_hz > 0 && step.duration_ms > 0 && s_settings.speaker_enabled) {
    M5.Speaker.tone(static_cast<float>(step.freq_hz), step.duration_ms, 0, true);
  }
  s_tone_playing = true;
  s_tone_next_ms = now_ms + step.duration_ms + step.gap_ms;
}

void service_imu(uint32_t now_ms, bool allow_tilt_wake, ImuSnapshot* out) {
  if (!s_imu_ready || out == nullptr) return;
  if (now_ms - s_last_imu_poll_ms < kImuPollIntervalMs) return;
  s_last_imu_poll_ms = now_ms;

  if (M5.Imu.update() == m5::IMU_Class::sensor_mask_none) return;
  const auto data = M5.Imu.getImuData();
  const float ax = data.accel.x;
  const float ay = data.accel.y;
  const float az = data.accel.z;
  const float mag = sqrtf(ax * ax + ay * ay + az * az);
  if (!isfinite(mag)) return;

  s_lp_mag = 0.84f * s_lp_mag + 0.16f * mag;
  const float hp = mag - s_lp_mag;

  // Step counter with cadence hysteresis to avoid desk-pickup false counts.
  if (!s_step_armed && hp > 0.30f) {
    s_step_armed = true;
  } else if (s_step_armed && hp < 0.08f) {
    s_step_armed = false;
    const uint32_t dt = s_has_last_step ? (now_ms - s_last_step_ms) : 0U;
    if (!s_has_last_step || dt >= kMinStepIntervalMs) {
      if (s_has_last_step && dt <= kMaxStepIntervalMs) {
        if (s_stride_confirm < 2) {
          ++s_stride_confirm;
          if (s_stride_confirm == 2) {
            s_step_count += 2;
          }
        } else {
          ++s_step_count;
        }
      } else {
        s_stride_confirm = 1;
      }
      s_last_step_ms = now_ms;
      s_has_last_step = true;
    }
  }

  // Deliberate wrist shake / flick for Chrono lap split.
  if (fabsf(hp) > 1.30f && now_ms - s_last_shake_ms >= kShakeCooldownMs) {
    if (s_shake_peaks == 0 || (now_ms - s_first_shake_ms > 480)) {
      s_shake_peaks = 1;
      s_first_shake_ms = now_ms;
    } else if (now_ms - s_first_shake_ms >= 90) {
      ++s_shake_peaks;
      if (s_shake_peaks >= 2) {
        s_shake_peaks = 0;
        s_last_shake_ms = now_ms;
        out->shake_triggered = true;
      }
    }
  }

  // Wrist tilt-to-wake: detect lowering wrist -> raising flat toward viewer.
  const float tilt_xy = sqrtf(ax * ax + ay * ay);
  if (az < 0.45f) {
    if (!s_was_tilted_away) {
      s_was_tilted_away = true;
      s_tilted_away_since_ms = now_ms;
    }
  } else if (s_was_tilted_away && az > 0.72f && tilt_xy < 0.70f) {
    const uint32_t away_dur = now_ms - s_tilted_away_since_ms;
    s_was_tilted_away = false;
    if (allow_tilt_wake && s_settings.tilt_wake_enabled &&
        away_dur >= kMinTiltAwayMs &&
        now_ms - s_last_tilt_wake_ms >= kTiltCooldownMs) {
      s_last_tilt_wake_ms = now_ms;
      out->tilt_wake_triggered = true;
    }
  }
}

}  // namespace

bool begin_feedback(const FeedbackSettings& settings) {
  s_settings = settings;
  s_speaker_ready = M5.Speaker.isEnabled();
  if (s_speaker_ready) {
    if (!M5.Speaker.isRunning()) {
      s_speaker_ready = M5.Speaker.begin();
    }
    if (s_speaker_ready) {
      M5.Speaker.setVolume(108);
    }
  }
  s_imu_ready = M5.Imu.isEnabled();
  M5.Power.setVibration(0);
  Serial.printf("[hw] feedback init: spk=%s imu=%s\n",
                s_speaker_ready ? "on" : "off",
                s_imu_ready ? "on" : "off");
  return true;
}

void apply_feedback_settings(const FeedbackSettings& settings) {
  s_settings = settings;
  if (!s_settings.haptic_enabled && s_vib_active) {
    M5.Power.setVibration(0);
    s_vib_active = false;
  }
  if (!s_settings.speaker_enabled && s_speaker_ready) {
    s_tone_head = 0;
    s_tone_tail = 0;
    s_tone_playing = false;
    M5.Speaker.stop();
  }
}

ImuSnapshot poll_feedback(uint32_t now_ms, bool allow_tilt_wake) {
  service_vibration(now_ms);
  service_speaker(now_ms);
  ImuSnapshot snap;
  snap.available = s_imu_ready;
  snap.step_count = s_step_count;
  service_imu(now_ms, allow_tilt_wake, &snap);
  snap.step_count = s_step_count;
  return snap;
}

void trigger_haptic_pulse(uint16_t duration_ms, uint8_t strength) {
  if (!s_settings.haptic_enabled || duration_ms == 0) return;
  const uint8_t clamped_strength = strength < 80 ? 80 : strength;
  M5.Power.setVibration(clamped_strength);
  s_vib_active = true;
  s_vib_end_ms = millis() + duration_ms;
}

void trigger_tone(uint16_t freq_hz, uint16_t duration_ms) {
  enqueue_tone(freq_hz, duration_ms, 25);
}

void play_key_chirp() {
  enqueue_tone(3650, 26, 15);
  trigger_haptic_pulse(22, 165);
}

void play_lap_feedback() {
  enqueue_tone(3950, 38, 25);
  enqueue_tone(4400, 48, 20);
  trigger_haptic_pulse(45, 210);
}

void play_hourly_chime() {
  if (!s_settings.hourly_chime) return;
  enqueue_tone(3750, 55, 75);
  enqueue_tone(3750, 70, 20);
  trigger_haptic_pulse(35, 180);
}

void play_alarm_burst(bool retro_melody) {
  if (retro_melody) {
    // Crisp 8-bit chiptune wake motif (C6-E6-G6-C7).
    enqueue_tone(1047, 70, 30);
    enqueue_tone(1319, 70, 30);
    enqueue_tone(1568, 70, 30);
    enqueue_tone(2093, 125, 40);
  } else {
    enqueue_tone(3850, 65, 55);
    enqueue_tone(4200, 65, 55);
    enqueue_tone(3850, 65, 55);
    enqueue_tone(4400, 110, 40);
  }
  trigger_haptic_pulse(120, 240);
}

void play_retro_fanfare() {
  enqueue_tone(1568, 50, 25);
  enqueue_tone(1976, 50, 25);
  enqueue_tone(2637, 95, 30);
  trigger_haptic_pulse(65, 210);
}

void stop_all_feedback() {
  M5.Power.setVibration(0);
  s_vib_active = false;
  s_tone_head = 0;
  s_tone_tail = 0;
  s_tone_playing = false;
  if (s_speaker_ready) {
    M5.Speaker.stop();
  }
}

bool imu_available() {
  return s_imu_ready;
}

uint32_t current_step_count() {
  return s_step_count;
}

void reset_step_count() {
  s_step_count = 0;
  s_stride_confirm = 0;
  s_step_armed = false;
  s_last_step_ms = 0;
  s_has_last_step = false;
}

}  // namespace hw
}  // namespace watch

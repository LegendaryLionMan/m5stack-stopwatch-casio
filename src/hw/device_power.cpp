#include "hw/device_power.h"

#include <Arduino.h>
#include <M5Unified.h>
#include <driver/gpio.h>
#include <esp_heap_caps.h>
#include <esp_sleep.h>

#include "hw/device_feedback.h"

namespace watch {
namespace hw {
namespace {

uint8_t s_current_cpu_mhz = 240;

}  // namespace

void sample_power_and_memory(State* state) {
  if (state == nullptr) return;
  const int32_t level = M5.Power.getBatteryLevel();
  state->battery_valid = level >= 0;
  if (state->battery_valid) {
    state->battery_percent =
        static_cast<uint8_t>(level > 100 ? 100 : level);
  }
  const int16_t bat_mv = M5.Power.getBatteryVoltage();
  const int16_t vbus_mv = M5.Power.getVBUSVoltage();
  state->battery_mv = bat_mv > 0 ? bat_mv : 0;
  state->vbus_mv = vbus_mv > 0 ? vbus_mv : 0;
  state->battery_charging = M5.Power.isCharging();

  state->free_dram_kb =
      static_cast<uint16_t>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024U);
  state->free_psram_kb =
      static_cast<uint16_t>(heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024U);
  state->stack_hwm_words =
      static_cast<uint16_t>(uxTaskGetStackHighWaterMark(nullptr));
  state->cpu_mhz = static_cast<uint16_t>(getCpuFrequencyMhz());
  s_current_cpu_mhz = static_cast<uint8_t>(state->cpu_mhz);
}

void set_cpu_mhz(uint32_t mhz) {
  if (mhz == s_current_cpu_mhz) return;
  setCpuFrequencyMhz(mhz);
  s_current_cpu_mhz = static_cast<uint8_t>(getCpuFrequencyMhz());
}

WakeCause enter_battery_light_sleep(uint8_t restore_brightness,
                                    uint32_t wake_timer_seconds) {
  // Never suspend USB-Serial/JTAG while USB VBUS is attached.
  if (M5.Power.getVBUSVoltage() >= 4000 || M5.Power.isCharging()) {
    return WakeCause::None;
  }

  Serial.println("[power] entering battery light sleep (wake: BtnA/BtnB)");
  Serial.flush();
  stop_all_feedback();

  bool gpio1_armed = false;
  bool gpio2_armed = false;
  bool gpio_src_armed = false;
  bool timer_src_armed = false;

  auto cleanup_wake_sources = [&]() {
    if (timer_src_armed) {
      esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_TIMER);
    }
    if (gpio_src_armed) {
      esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_GPIO);
    }
    if (gpio1_armed) {
      gpio_wakeup_disable(GPIO_NUM_1);
    }
    if (gpio2_armed) {
      gpio_wakeup_disable(GPIO_NUM_2);
    }
  };

  esp_err_t err = gpio_wakeup_enable(GPIO_NUM_1, GPIO_INTR_LOW_LEVEL);
  if (err == ESP_OK) {
    gpio1_armed = true;
    err = gpio_wakeup_enable(GPIO_NUM_2, GPIO_INTR_LOW_LEVEL);
  }
  if (err == ESP_OK) {
    gpio2_armed = true;
    err = esp_sleep_enable_gpio_wakeup();
  }
  if (err == ESP_OK) {
    gpio_src_armed = true;
    if (wake_timer_seconds > 0U) {
      err = esp_sleep_enable_timer_wakeup(
          static_cast<uint64_t>(wake_timer_seconds) * 1000000ULL);
      if (err == ESP_OK) {
        timer_src_armed = true;
      }
    }
  }
  if (err != ESP_OK) {
    Serial.printf("[power] wake source setup failed (%d); staying awake.\n",
                  static_cast<int>(err));
    cleanup_wake_sources();
    return WakeCause::Rejected;
  }

  M5.Display.sleep();
  const esp_err_t sleep_err = esp_light_sleep_start();
  const esp_sleep_wakeup_cause_t cause = esp_sleep_get_wakeup_cause();

  cleanup_wake_sources();
  M5.Display.wakeup();
  M5.Display.setBrightness(restore_brightness);

  if (sleep_err != ESP_OK) {
    Serial.printf("[power] light sleep rejected (%d); restored display.\n",
                  static_cast<int>(sleep_err));
    return WakeCause::Rejected;
  }

  if (cause == ESP_SLEEP_WAKEUP_TIMER) {
    return WakeCause::AlarmTimer;
  }
  if (cause == ESP_SLEEP_WAKEUP_GPIO) {
    return WakeCause::Button;
  }
  return WakeCause::Other;
}

}  // namespace hw
}  // namespace watch

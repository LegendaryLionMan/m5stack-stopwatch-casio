#include "hw/device_storage.h"

#include <Arduino.h>
#include <Preferences.h>
#include <esp_core_dump.h>
#include <stdio.h>
#include <string.h>

#include "watch_config.h"

#ifndef WATCH_DEFAULT_CITY
#define WATCH_DEFAULT_CITY "ZURICH"
#endif

namespace watch {
namespace hw {
namespace {

constexpr const char* kBootNs = "casio_boot";
constexpr const char* kCfgNs = "casio_cfg";
constexpr uint8_t kSafeModeStrikeThreshold = 3;

bool s_boot_marked_healthy = false;
uint8_t s_strikes = 0;

bool is_crash_reset(esp_reset_reason_t reason) {
  return reason == ESP_RST_PANIC || reason == ESP_RST_INT_WDT ||
         reason == ESP_RST_TASK_WDT || reason == ESP_RST_WDT;
}

void populate_compile_defaults(WatchConfig* out) {
  if (out == nullptr) return;
  *out = WatchConfig{};
  snprintf(out->city, sizeof(out->city), "%s", WATCH_DEFAULT_CITY);
  out->latitude = WATCH_LATITUDE;
  out->longitude = WATCH_LONGITUDE;
  snprintf(out->timezone, sizeof(out->timezone), "%s", WATCH_TIMEZONE);
  snprintf(out->wifi_ssid, sizeof(out->wifi_ssid), "%s", WATCH_WIFI_SSID);
  snprintf(out->wifi_password, sizeof(out->wifi_password), "%s",
           WATCH_WIFI_PASSWORD);
}

void copy_trimmed(char* dst, size_t cap, const String& src) {
  if (dst == nullptr || cap == 0) return;
  snprintf(dst, cap, "%s", src.c_str());
}

}  // namespace

BootHealth begin_storage(esp_reset_reason_t reason) {
  BootHealth health{};
  s_boot_marked_healthy = false;

  Preferences prefs;
  if (prefs.begin(kBootNs, false)) {
    s_strikes = prefs.getUChar("strikes", 0);
    if (is_crash_reset(reason)) {
      if (s_strikes < 250) ++s_strikes;
      prefs.putUChar("strikes", s_strikes);
    } else if (reason == ESP_RST_POWERON || reason == ESP_RST_EXT) {
      // Cold power-on resets clear transient strikes unless an ELF core dump remains.
      s_strikes = 0;
      prefs.putUChar("strikes", 0);
    }
    prefs.end();
  }

  health.boot_strikes = s_strikes;
  health.safe_mode = (s_strikes >= kSafeModeStrikeThreshold);

  if (esp_core_dump_image_check() == ESP_OK) {
    health.coredump_present = true;
    esp_core_dump_summary_t summary{};
    if (esp_core_dump_get_summary(&summary) == ESP_OK) {
      snprintf(health.coredump_summary, sizeof(health.coredump_summary),
               "task=%s pc=0x%08lx",
               summary.exc_task,
               static_cast<unsigned long>(summary.exc_pc));
    } else {
      snprintf(health.coredump_summary, sizeof(health.coredump_summary),
               "%s", "coredump stored in flash");
    }
  }
  return health;
}

void mark_boot_healthy() {
  if (s_boot_marked_healthy) return;
  s_boot_marked_healthy = true;
  if (s_strikes == 0) return;
  s_strikes = 0;
  Preferences prefs;
  if (prefs.begin(kBootNs, false)) {
    prefs.putUChar("strikes", 0);
    prefs.end();
  }
}

void reset_boot_strikes() {
  s_strikes = 0;
  Preferences prefs;
  if (prefs.begin(kBootNs, false)) {
    prefs.putUChar("strikes", 0);
    prefs.end();
  }
}

bool erase_coredump() {
  return esp_core_dump_image_erase() == ESP_OK;
}

bool load_watch_config(WatchConfig* out) {
  if (out == nullptr) return false;
  populate_compile_defaults(out);

  Preferences prefs;
  // Open read-write once so initial boots create the namespace cleanly without
  // an ESP-IDF NOT_FOUND log line while still checking the "init" sentinel.
  if (!prefs.begin(kCfgNs, false)) {
    return false;
  }
  const bool initialized = prefs.getBool("init", false);
  if (!initialized) {
    prefs.end();
    return false;
  }

  if (prefs.isKey("city")) copy_trimmed(out->city, sizeof(out->city), prefs.getString("city"));
  if (prefs.isKey("lat")) out->latitude = prefs.getDouble("lat", out->latitude);
  if (prefs.isKey("lon")) out->longitude = prefs.getDouble("lon", out->longitude);
  if (prefs.isKey("tz")) copy_trimmed(out->timezone, sizeof(out->timezone), prefs.getString("tz"));
  if (prefs.isKey("ssid")) {
    copy_trimmed(out->wifi_ssid, sizeof(out->wifi_ssid), prefs.getString("ssid"));
    if (out->wifi_ssid[0] == '\0') {
      out->wifi_password[0] = '\0';
    }
  }
  if (prefs.isKey("pass") && out->wifi_ssid[0] != '\0') {
    const String nvs_pass = prefs.getString("pass");
    if (nvs_pass.length() > 0) {
      copy_trimmed(out->wifi_password, sizeof(out->wifi_password), nvs_pass);
    }
  }
  out->haptic_enabled = prefs.getBool("haptic", out->haptic_enabled);
  out->speaker_enabled = prefs.getBool("spk", out->speaker_enabled);
  out->hourly_chime = prefs.getBool("chime", out->hourly_chime);
  out->tilt_wake_enabled = prefs.getBool("tilt", out->tilt_wake_enabled);
  out->aod_timeout_s = prefs.getUShort("aod_s", out->aod_timeout_s);
  out->sleep_timeout_s = prefs.getUShort("sleep_s", out->sleep_timeout_s);
  out->timer_preset_idx = prefs.getUChar("preset", out->timer_preset_idx);
  if (out->timer_preset_idx >= kTimerPresetCount) {
    out->timer_preset_idx = 3;
  }
  out->el_backlight_s = prefs.getUChar("el_s", out->el_backlight_s);
  if (out->el_backlight_s < 1 || out->el_backlight_s > 30) {
    out->el_backlight_s = 5;
  }
  out->alarm_enabled = prefs.getBool("alarm_en", out->alarm_enabled);
  out->alarm_hour = prefs.getUChar("alarm_h", out->alarm_hour);
  if (out->alarm_hour >= 24U) out->alarm_hour = 7U;
  out->alarm_minute = prefs.getUChar("alarm_m", out->alarm_minute);
  if (out->alarm_minute >= 60U) out->alarm_minute = 30U;
  out->quiet_hours = prefs.getBool("quiet_h", out->quiet_hours);
  out->retro_melody = prefs.getBool("retro", out->retro_melody);
  prefs.end();
  return true;
}

bool save_watch_config(const WatchConfig& cfg) {
  Preferences prefs;
  if (!prefs.begin(kCfgNs, false)) return false;
  prefs.putBool("init", true);
  prefs.putString("city", cfg.city);
  prefs.putDouble("lat", cfg.latitude);
  prefs.putDouble("lon", cfg.longitude);
  prefs.putString("tz", cfg.timezone);
  prefs.putString("ssid", cfg.wifi_ssid);
  prefs.putString("pass", cfg.wifi_password);
  prefs.putBool("haptic", cfg.haptic_enabled);
  prefs.putBool("spk", cfg.speaker_enabled);
  prefs.putBool("chime", cfg.hourly_chime);
  prefs.putBool("tilt", cfg.tilt_wake_enabled);
  prefs.putUShort("aod_s", cfg.aod_timeout_s);
  prefs.putUShort("sleep_s", cfg.sleep_timeout_s);
  prefs.putUChar("preset", cfg.timer_preset_idx < kTimerPresetCount
                               ? cfg.timer_preset_idx
                               : 3);
  prefs.putUChar("el_s", cfg.el_backlight_s);
  prefs.putBool("alarm_en", cfg.alarm_enabled);
  prefs.putUChar("alarm_h", cfg.alarm_hour < 24U ? cfg.alarm_hour : 7U);
  prefs.putUChar("alarm_m", cfg.alarm_minute < 60U ? cfg.alarm_minute : 30U);
  prefs.putBool("quiet_h", cfg.quiet_hours);
  prefs.putBool("retro", cfg.retro_melody);
  prefs.end();
  return true;
}

bool reset_watch_config_defaults(WatchConfig* out) {
  Preferences prefs;
  if (prefs.begin(kCfgNs, false)) {
    prefs.clear();
    prefs.end();
  }
  populate_compile_defaults(out);
  return true;
}

}  // namespace hw
}  // namespace watch

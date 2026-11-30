#include <Arduino.h>
#include <HTTPClient.h>
#include <M5Unified.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_bt.h>
#include <esp_bt_main.h>
#include <esp_system.h>
#include <math.h>
#include <string.h>
#include <time.h>

#include "hw/device_display.h"
#include "hw/device_feedback.h"
#include "hw/device_portal.h"
#include "hw/device_power.h"
#include "hw/device_storage.h"
#include "open_meteo_root_ca.h"
#include "ui/watch_face.h"
#include "watch/watch_state.h"

namespace {

constexpr uint32_t kUiRefreshMs = 250;
constexpr uint32_t kFastUiRefreshMs = 50;
constexpr uint32_t kAodUiRefreshMs = 1000;
constexpr uint32_t kWeatherRefreshMs = 15u * 60u * 1000u;
constexpr uint32_t kWeatherRetryMs = 60u * 1000u;
constexpr uint32_t kWifiRetryMs = 30000;
constexpr uint32_t kDiagnosticIntervalMs = 5000;
constexpr uint32_t kBootHealthyConfirmMs = 10000;
constexpr uint32_t kPowerPollMs = 1000;
constexpr uint32_t kSegmentTestMs = 2500;
constexpr int kMaxWeatherResponseBytes = 16384;

watch::State s_state;
watch::WatchConfig s_config;
watch::hw::BootHealth s_boot_health;
watch::ChronoSession s_chrono;
watch::CountdownTimer s_timer;

uint32_t s_boot_ms = 0;
uint32_t s_last_ui_ms = 0;
uint32_t s_last_weather_attempt_ms = 0;
uint32_t s_last_wifi_attempt_ms = 0;
uint32_t s_last_diagnostic_ms = 0;
uint32_t s_last_power_poll_ms = 0;
uint32_t s_last_lv_tick_ms = 0;
uint32_t s_last_loop_ms = 0;
uint32_t s_last_activity_ms = 0;
uint32_t s_el_started_ms = 0;
uint32_t s_last_alarm_burst_ms = 0;
uint32_t s_seg_test_until_ms = 0;

uint8_t s_base_brightness = 180;
int16_t s_last_chime_hour = -1;
int32_t s_last_alarm_day_min = -1;
bool s_el_prev_on = false;
bool s_wifi_has_ip = false;
bool s_ntp_requested = false;
bool s_rtc_synced = false;
bool s_weather_attempted = false;
bool s_weather_last_ok = false;
bool s_wifi_listener_registered = false;

const char * reset_reason_name(esp_reset_reason_t reason) {
    switch (reason) {
    case ESP_RST_UNKNOWN: return "unknown";
    case ESP_RST_POWERON: return "power-on";
    case ESP_RST_EXT: return "external";
    case ESP_RST_SW: return "software";
    case ESP_RST_PANIC: return "panic";
    case ESP_RST_INT_WDT: return "int-wdt";
    case ESP_RST_TASK_WDT: return "task-wdt";
    case ESP_RST_WDT: return "watchdog";
    case ESP_RST_DEEPSLEEP: return "deep-sleep";
    case ESP_RST_BROWNOUT: return "brownout";
    default: return "other";
    }
}

bool configured_location() {
    return isfinite(s_config.latitude) && isfinite(s_config.longitude) &&
           s_config.latitude >= -90.0 && s_config.latitude <= 90.0 &&
           s_config.longitude >= -180.0 && s_config.longitude <= 180.0;
}

void sync_config_into_state() {
    snprintf(s_state.city, sizeof(s_state.city), "%s",
             s_config.city[0] != '\0' ? s_config.city : "ZURICH");
    s_state.sound_enabled = s_config.speaker_enabled;
    s_state.haptic_enabled = s_config.haptic_enabled;
    s_state.hourly_chime = s_config.hourly_chime;
    s_state.tilt_wake_enabled = s_config.tilt_wake_enabled;
    s_state.alarm_enabled = s_config.alarm_enabled;
    s_state.alarm_hour = s_config.alarm_hour;
    s_state.alarm_minute = s_config.alarm_minute;
    s_state.quiet_hours = s_config.quiet_hours;
    s_state.retro_melody = s_config.retro_melody;
}

void sync_runtime_models_into_state() {
    s_state.stopwatch_running = s_chrono.running;
    s_state.stopwatch_ms = s_chrono.elapsed_ms;
    s_state.lap_count = s_chrono.lap_count;
    s_state.lap_view = s_chrono.view_lap;
    for (size_t i = 0; i < watch::kMaxChronoLaps; ++i) {
        s_state.laps_ms[i] = s_chrono.laps_ms[i];
    }

    s_state.timer_running = s_timer.running;
    s_state.timer_finished = s_timer.finished;
    s_state.timer_remaining_ms = s_timer.remaining_ms;
    s_state.timer_preset_idx = s_timer.preset_idx;

    s_state.portal_active = watch::hw::portal_is_active();
    watch::hw::portal_address(s_state.portal_ip, sizeof(s_state.portal_ip));
    watch::copy_recent_logs_to_state(&s_state);
}

void sync_feedback_config() {
    watch::hw::FeedbackSettings fb{};
    fb.haptic_enabled = s_config.haptic_enabled;
    fb.speaker_enabled = s_config.speaker_enabled;
    fb.hourly_chime = s_config.hourly_chime;
    fb.tilt_wake_enabled = s_config.tilt_wake_enabled;
    watch::hw::apply_feedback_settings(fb);
    sync_config_into_state();
}

void mark_user_activity(uint32_t now_ms) {
    s_last_activity_ms = now_ms;
    if (s_state.aod_active) {
        s_state.aod_active = false;
        M5.Display.setBrightness(
            watch::ui::el_backlight_active() ? 255 : s_base_brightness);
        watch::hw::set_cpu_mhz(240);
        watch::ui::set_state(s_state);
    }
}

void dismiss_ringing(uint32_t now_ms) {
    if (s_timer.finished) {
        watch::timer_reset(&s_timer);
    }
    if (s_state.alarm_ringing) {
        s_state.alarm_ringing = false;
        watch::hw::stop_all_feedback();
        watch::log_push("Alarm stopped");
    }
    mark_user_activity(now_ms);
}

void trigger_segment_test(uint32_t now_ms) {
    watch::ui::set_mode(watch::ui::FaceMode::Clock);
    s_state.segment_test_active = true;
    s_seg_test_until_ms = now_ms + kSegmentTestMs;
    watch::hw::play_retro_fanfare();
    watch::log_push("CASIo segment test");
    sync_runtime_models_into_state();
    watch::ui::set_state(s_state);
}

bool enable_bluetooth() {
    esp_bt_controller_status_t status = esp_bt_controller_get_status();
    if (status == ESP_BT_CONTROLLER_STATUS_ENABLED) return true;

    esp_bt_controller_config_t config = BT_CONTROLLER_INIT_CONFIG_DEFAULT();
    esp_err_t error = esp_bt_controller_init(&config);
    if (error != ESP_OK && error != ESP_ERR_INVALID_STATE) {
        Serial.printf("BLE controller init failed: %s\n",
                      esp_err_to_name(error));
        return false;
    }
    status = esp_bt_controller_get_status();
    if (status == ESP_BT_CONTROLLER_STATUS_INITED) {
        error = esp_bt_controller_enable(ESP_BT_MODE_BLE);
        if (error != ESP_OK && error != ESP_ERR_INVALID_STATE) {
            Serial.printf("BLE controller enable failed: %s\n",
                          esp_err_to_name(error));
            return false;
        }
    }
    return esp_bt_controller_get_status() == ESP_BT_CONTROLLER_STATUS_ENABLED;
}

void log_wifi_event(arduino_event_id_t event, arduino_event_info_t info) {
    switch (event) {
    case ARDUINO_EVENT_WIFI_STA_CONNECTED:
        Serial.println("[wifi] associated with access point.");
        watch::log_push("WiFi associated");
        break;
    case ARDUINO_EVENT_WIFI_STA_GOT_IP:
        s_wifi_has_ip = true;
        Serial.printf("[wifi] IP=%s\n", WiFi.localIP().toString().c_str());
        watch::log_push_fmt("IP %s", WiFi.localIP().toString().c_str());
        break;
    case ARDUINO_EVENT_WIFI_STA_DISCONNECTED:
        s_wifi_has_ip = false;
        Serial.printf("[wifi] disconnected; reason=%u\n",
                      static_cast<unsigned>(
                          info.wifi_sta_disconnected.reason));
        watch::log_push_fmt("WiFi disc r=%u",
                            static_cast<unsigned>(
                                info.wifi_sta_disconnected.reason));
        break;
    default:
        break;
    }
}

void start_wifi() {
    if (!s_wifi_listener_registered) {
        WiFi.onEvent(log_wifi_event);
        s_wifi_listener_registered = true;
    }
    if (s_boot_health.safe_mode) {
        WiFi.mode(WIFI_OFF);
        return;
    }
    if (strlen(s_config.wifi_ssid) == 0) {
        WiFi.disconnect(true);
        if (!watch::hw::portal_softap_active()) {
            WiFi.mode(WIFI_OFF);
        }
        Serial.println("Wi-Fi is offline: set SSID in watch_config.h or Web/USB Hub.");
        return;
    }
    WiFi.mode(watch::hw::portal_softap_active() ? WIFI_AP_STA : WIFI_STA);
    WiFi.begin(s_config.wifi_ssid, s_config.wifi_password);
    s_last_wifi_attempt_ms = millis();
    Serial.printf("Connecting to Wi-Fi SSID '%s'.\n", s_config.wifi_ssid);
    watch::log_push_fmt("WiFi: %.16s", s_config.wifi_ssid);
}

void update_network() {
    if (s_boot_health.safe_mode || strlen(s_config.wifi_ssid) == 0) {
        s_state.wifi_connected = false;
        s_state.wifi_rssi = 0;
        s_wifi_has_ip = false;
        return;
    }

    const uint32_t now = millis();
    if (WiFi.status() == WL_CONNECTED) {
        s_state.wifi_connected = true;
        s_state.wifi_rssi = static_cast<int8_t>(WiFi.RSSI());
        if (!s_ntp_requested) {
            configTzTime(s_config.timezone, "pool.ntp.org", "time.cloudflare.com");
            s_ntp_requested = true;
            s_rtc_synced = false;
            Serial.println("Requested network time synchronization.");
            watch::log_push("NTP sync started");
        }
    } else {
        s_state.wifi_connected = false;
        s_state.wifi_rssi = 0;
        s_wifi_has_ip = false;
        s_ntp_requested = false;
        if (now - s_last_wifi_attempt_ms >= kWifiRetryMs) {
            WiFi.disconnect(false);
            WiFi.begin(s_config.wifi_ssid, s_config.wifi_password);
            s_last_wifi_attempt_ms = now;
            Serial.println("Retrying Wi-Fi connection.");
        }
    }
}

bool read_clock(watch::State * state) {
    if (state == nullptr) return false;
    struct tm local {};
    if (getLocalTime(&local, 0) && local.tm_year + 1900 >= 2020) {
        if (s_ntp_requested && !s_rtc_synced && M5.Rtc.isEnabled()) {
            s_rtc_synced = M5.Rtc.setDateTime(&local);
        }
        state->time_valid = true;
        state->hour = static_cast<uint8_t>(local.tm_hour);
        state->minute = static_cast<uint8_t>(local.tm_min);
        state->second = static_cast<uint8_t>(local.tm_sec);
        state->weekday = static_cast<uint8_t>(local.tm_wday);
        state->year = static_cast<uint16_t>(local.tm_year + 1900);
        state->month = static_cast<uint8_t>(local.tm_mon + 1);
        state->day = static_cast<uint8_t>(local.tm_mday);
        return true;
    }

    if (!M5.Rtc.isEnabled()) {
        state->time_valid = false;
        return false;
    }
    m5::rtc_datetime_t rtc;
    if (!M5.Rtc.getDateTime(&rtc) || !rtc.isValid() ||
        rtc.date.year < 2020 ||
        !watch::valid_date(rtc.date.year, rtc.date.month, rtc.date.date) ||
        !watch::valid_time(rtc.time.hours, rtc.time.minutes,
                           rtc.time.seconds)) {
        state->time_valid = false;
        return false;
    }
    state->time_valid = true;
    state->hour = static_cast<uint8_t>(rtc.time.hours);
    state->minute = static_cast<uint8_t>(rtc.time.minutes);
    state->second = static_cast<uint8_t>(rtc.time.seconds);
    state->year = static_cast<uint16_t>(rtc.date.year);
    state->month = static_cast<uint8_t>(rtc.date.month);
    state->day = static_cast<uint8_t>(rtc.date.date);
    state->weekday = watch::weekday_for_date(
        rtc.date.year, rtc.date.month, rtc.date.date);
    return true;
}

bool fetch_weather() {
    if (!s_state.wifi_connected || !configured_location()) return false;

    char url[340];
    const int length = snprintf(
        url, sizeof(url),
        "https://api.open-meteo.com/v1/forecast?latitude=%.5f&longitude=%.5f"
        "&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
        "&hourly=temperature_2m,weather_code,precipitation_probability"
        "&daily=sunrise,sunset&forecast_hours=16&forecast_days=1&timezone=auto",
        s_config.latitude, s_config.longitude);
    if (length <= 0 || static_cast<size_t>(length) >= sizeof(url)) {
        Serial.println("Weather URL exceeded its buffer.");
        return false;
    }

    watch::hw::set_cpu_mhz(240);
    WiFiClientSecure client;
    client.setCACert(watch::hw::kOpenMeteoRootCa);
    HTTPClient http;
    http.setConnectTimeout(5000);
    http.setTimeout(5000);
    if (!http.begin(client, url)) {
        Serial.println("Could not start the Open-Meteo request.");
        return false;
    }

    const int status = http.GET();
    if (status != HTTP_CODE_OK) {
        Serial.printf("Open-Meteo request failed: %s (%d)\n",
                      HTTPClient::errorToString(status).c_str(), status);
        watch::log_push_fmt("Wx HTTP %d", status);
        http.end();
        return false;
    }
    const int content_length = http.getSize();
    if (content_length > kMaxWeatherResponseBytes) {
        Serial.printf("Open-Meteo response exceeded cap: %d bytes.\n",
                      content_length);
        http.end();
        return false;
    }
    const String response = http.getString();
    http.end();

    watch::Weather weather;
    if (!watch::parse_open_meteo_json(
            response.c_str(), response.length(), &weather)) {
        Serial.println("Open-Meteo returned invalid or incomplete data.");
        return false;
    }
    s_state.weather = weather;
    Serial.printf("Weather updated: current=%s sun=%s hum=%s wind=%s\n",
                  weather.current_valid ? "yes" : "no",
                  weather.sun_times_valid ? "yes" : "no",
                  weather.humidity_valid ? "yes" : "no",
                  weather.wind_valid ? "yes" : "no");
    watch::log_push_fmt("Wx OK %.0fC %u%%",
                        static_cast<double>(weather.temperature_c),
                        static_cast<unsigned>(weather.humidity_percent));
    return true;
}

void record_lap_action() {
    if (watch::chrono_record_lap(&s_chrono)) {
        watch::hw::play_lap_feedback();
        watch::log_push_fmt("Lap %u: %lu.%02lus",
                            static_cast<unsigned>(s_chrono.lap_count),
                            static_cast<unsigned long>(s_chrono.elapsed_ms / 1000U),
                            static_cast<unsigned long>((s_chrono.elapsed_ms / 10U) % 100U));
    }
}

void handle_buttons(uint32_t now) {
    bool activity = false;
    const bool was_ringing = s_state.alarm_ringing || s_timer.finished;

    if (M5.BtnA.wasPressed()) {
        activity = true;
        if (s_state.aod_active || was_ringing) {
            dismiss_ringing(now);
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
            return;
        }
        watch::ui::cycle_mode();
        watch::hw::play_key_chirp();
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    }

    const auto mode = watch::ui::current_mode();
    if (mode == watch::ui::FaceMode::Stopwatch) {
        if (M5.BtnB.wasHold()) {
            activity = true;
            watch::chrono_reset(&s_chrono);
            watch::hw::play_key_chirp();
            watch::log_push("Chrono reset");
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (M5.BtnB.wasDoubleClicked()) {
            activity = true;
            if (s_chrono.running) {
                record_lap_action();
            } else if (s_chrono.lap_count > 0U) {
                watch::chrono_cycle_lap(&s_chrono);
                watch::hw::play_key_chirp();
            }
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (M5.BtnB.wasClicked()) {
            activity = true;
            s_chrono.running = !s_chrono.running;
            if (!s_chrono.running && watch::chrono_is_bullseye(s_chrono.elapsed_ms)) {
                watch::hw::play_retro_fanfare();
                watch::log_push("Chrono BULLSEYE .00!");
            } else {
                watch::hw::play_key_chirp();
            }
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        }
    } else if (mode == watch::ui::FaceMode::Timer) {
        if (M5.BtnB.wasHold()) {
            activity = true;
            watch::timer_cycle_preset(&s_timer);
            s_config.timer_preset_idx = s_timer.preset_idx;
            watch::hw::save_watch_config(s_config);
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (M5.BtnB.wasDoubleClicked()) {
            activity = true;
            watch::timer_reset(&s_timer);
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (M5.BtnB.wasClicked()) {
            activity = true;
            watch::timer_toggle(&s_timer);
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        }
    } else if (mode == watch::ui::FaceMode::Alarm) {
        if (M5.BtnB.wasHold()) {
            activity = true;
            watch::alarm_cycle_minute_step(&s_config, 5);
            watch::hw::save_watch_config(s_config);
            sync_config_into_state();
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (M5.BtnB.wasDoubleClicked()) {
            activity = true;
            watch::alarm_cycle_hour(&s_config);
            watch::hw::save_watch_config(s_config);
            sync_config_into_state();
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (M5.BtnB.wasClicked()) {
            activity = true;
            if (s_state.alarm_ringing) {
                dismiss_ringing(now);
            } else {
                s_config.alarm_enabled = !s_config.alarm_enabled;
                watch::hw::save_watch_config(s_config);
                sync_config_into_state();
                watch::log_push_fmt("Alarm %02u:%02u %s",
                                    static_cast<unsigned>(s_config.alarm_hour),
                                    static_cast<unsigned>(s_config.alarm_minute),
                                    s_config.alarm_enabled ? "ON" : "OFF");
            }
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        }
    } else if (mode == watch::ui::FaceMode::System) {
        if (M5.BtnB.wasHold()) {
            activity = true;
            if (s_state.sys_subpage == 0U) {
                const bool mute = !s_config.speaker_enabled;
                s_config.speaker_enabled = mute;
                s_config.hourly_chime = mute;
                watch::hw::save_watch_config(s_config);
                sync_feedback_config();
                watch::log_push(mute ? "Sound ON" : "Sound MUTED");
                watch::hw::trigger_haptic_pulse(35);
                if (mute) watch::hw::play_key_chirp();
            } else if (s_state.sys_subpage == 1U) {
                watch::log_clear();
                watch::log_push("Logs cleared");
                watch::hw::play_key_chirp();
            } else {
                if (watch::hw::portal_is_active()) {
                    watch::hw::stop_portal();
                } else {
                    watch::hw::start_portal(true);
                }
                watch::hw::play_key_chirp();
            }
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (M5.BtnB.wasClicked()) {
            activity = true;
            s_state.sys_subpage = static_cast<uint8_t>((s_state.sys_subpage + 1U) % 3U);
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        }
    } else {
        if (M5.BtnB.wasHold()) {
            activity = true;
            trigger_segment_test(now);
        } else if (M5.BtnB.wasClicked()) {
            activity = true;
            if (s_state.aod_active) {
                mark_user_activity(now);
            } else {
                watch::ui::cycle_forecast_page();
            }
            watch::hw::play_key_chirp();
        }
    }

    if (M5.Touch.getDetail().wasPressed()) {
        activity = true;
        if (was_ringing) {
            dismiss_ringing(now);
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        }
    }

    if (activity) {
        mark_user_activity(now);
    }
}

void apply_portal_events(const watch::hw::PortalEvents& ev, uint32_t now) {
    bool refresh = false;
    if (ev.reset_config_requested) {
        watch::hw::reset_watch_config_defaults(&s_config);
        sync_config_into_state();
        sync_feedback_config();
        s_weather_attempted = false;
        s_ntp_requested = false;
        start_wifi();
        watch::log_push("Config reset NVS");
        refresh = true;
    }
    if (ev.config_changed) {
        sync_config_into_state();
        watch::timer_init(&s_timer, s_config.timer_preset_idx);
        s_weather_attempted = false;
        refresh = true;
    }
    if (ev.feedback_changed) {
        sync_feedback_config();
        refresh = true;
    }
    if (ev.network_changed) {
        s_ntp_requested = false;
        start_wifi();
        refresh = true;
    }
    if (ev.erase_coredump_requested) {
        if (watch::hw::erase_coredump()) {
            s_state.coredump_present = false;
            s_boot_health.coredump_present = false;
            s_boot_health.coredump_summary[0] = '\0';
            watch::log_push("Coredump erased");
            refresh = true;
        }
    }
    if (ev.portal_toggle_requested) {
        if (ev.portal_enable_value) {
            watch::hw::start_portal(true);
        } else {
            watch::hw::stop_portal();
        }
        refresh = true;
    }
    if (ev.test_beep) {
        watch::hw::trigger_tone(3800, 90);
        mark_user_activity(now);
    }
    if (ev.test_haptic) {
        watch::hw::trigger_haptic_pulse(70, 220);
        mark_user_activity(now);
    }
    if (ev.toggle_el) {
        watch::ui::toggle_el_backlight();
        mark_user_activity(now);
        refresh = true;
    }
    if (ev.cycle_mode) {
        watch::ui::cycle_mode();
        mark_user_activity(now);
        refresh = true;
    }
    if (ev.cycle_forecast) {
        watch::ui::cycle_forecast_page();
        mark_user_activity(now);
        refresh = true;
    }
    if (ev.chrono_lap) {
        record_lap_action();
        mark_user_activity(now);
        refresh = true;
    }
    if (ev.timer_toggle) {
        watch::timer_toggle(&s_timer);
        mark_user_activity(now);
        refresh = true;
    }
    if (ev.timer_reset) {
        watch::timer_reset(&s_timer);
        mark_user_activity(now);
        refresh = true;
    }
    if (ev.reset_steps) {
        watch::hw::reset_step_count();
        s_state.step_count = 0;
        refresh = true;
    }
    if (ev.seg_test) {
        mark_user_activity(now);
        trigger_segment_test(now);
    }
    if (ev.alarm_toggle) {
        s_config.alarm_enabled = !s_config.alarm_enabled;
        watch::hw::save_watch_config(s_config);
        sync_config_into_state();
        mark_user_activity(now);
        refresh = true;
    }
    if (ev.alarm_hour) {
        watch::alarm_cycle_hour(&s_config);
        watch::hw::save_watch_config(s_config);
        sync_config_into_state();
        mark_user_activity(now);
        refresh = true;
    }
    if (ev.alarm_min) {
        watch::alarm_cycle_minute_step(&s_config, 5);
        watch::hw::save_watch_config(s_config);
        sync_config_into_state();
        mark_user_activity(now);
        refresh = true;
    }
    if (refresh) {
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    }
}

void maybe_sleep_on_battery(uint32_t now) {
    if (s_config.sleep_timeout_s == 0U) return;
    if (s_chrono.running || s_timer.running || s_timer.finished ||
        s_state.alarm_ringing) {
        return;
    }
    if (watch::hw::portal_is_active() || watch::ui::el_backlight_active()) return;
    if (now - s_last_activity_ms <
        static_cast<uint32_t>(s_config.sleep_timeout_s) * 1000UL) {
        return;
    }

    uint32_t wake_s = 0;
    if (s_config.alarm_enabled && s_state.time_valid) {
        const uint16_t mins_left = watch::alarm_minutes_until(
            s_state.hour, s_state.minute, s_config.alarm_hour, s_config.alarm_minute);
        const uint32_t secs_left =
            static_cast<uint32_t>(mins_left) * 60U -
            (s_state.second < 60U ? s_state.second : 0U);
        wake_s = secs_left > 5U ? secs_left : 5U;
    }

    const auto wake = watch::hw::enter_battery_light_sleep(s_base_brightness, wake_s);
    if (wake == watch::hw::WakeCause::None) return;

    const uint32_t wake_ms = millis();
    s_last_loop_ms = wake_ms;
    s_last_lv_tick_ms = wake_ms;
    s_state.aod_active = false;
    mark_user_activity(wake_ms);
    M5.update();
    read_clock(&s_state);
    watch::hw::sample_power_and_memory(&s_state);

    if (wake == watch::hw::WakeCause::AlarmTimer && s_config.alarm_enabled) {
        s_state.alarm_ringing = true;
        watch::ui::set_mode(watch::ui::FaceMode::Alarm);
        watch::hw::play_alarm_burst(s_config.retro_melody);
        s_last_alarm_burst_ms = wake_ms;
        watch::log_push("Alarm wake!");
    } else {
        watch::log_push("Woke from sleep");
    }
    sync_runtime_models_into_state();
    watch::ui::set_state(s_state);
}

}  // namespace

void setup() {
    Serial.begin(115200);
    s_boot_ms = millis();
    const esp_reset_reason_t reset_reason = esp_reset_reason();
    s_boot_health = watch::hw::begin_storage(reset_reason);
    watch::hw::load_watch_config(&s_config);
    watch::timer_init(&s_timer, s_config.timer_preset_idx);

    s_state.safe_mode = s_boot_health.safe_mode;
    s_state.coredump_present = s_boot_health.coredump_present;
    s_state.boot_strikes = s_boot_health.boot_strikes;
    sync_config_into_state();
    watch::log_push_fmt("Boot %s s=%u", reset_reason_name(reset_reason),
                        static_cast<unsigned>(s_boot_health.boot_strikes));

    Serial.printf("[boot] reset_reason=%s (%d), strikes=%u, safe_mode=%s, coredump=%s\n",
                  reset_reason_name(reset_reason),
                  static_cast<int>(reset_reason),
                  static_cast<unsigned>(s_boot_health.boot_strikes),
                  s_boot_health.safe_mode ? "YES" : "no",
                  s_boot_health.coredump_present ? s_boot_health.coredump_summary : "none");
    if (s_boot_health.coredump_present) {
        watch::log_push(s_boot_health.coredump_summary);
    }

    if (!watch::hw::begin_display()) {
        Serial.println("Display setup failed; stopping before UI startup.");
        while (true) delay(1000);
    }

    watch::ui::create(lv_screen_active());
    s_base_brightness = M5.Display.getBrightness();
    if (s_base_brightness == 0) s_base_brightness = 180;

    watch::hw::FeedbackSettings fb{};
    fb.haptic_enabled = s_config.haptic_enabled;
    fb.speaker_enabled = s_config.speaker_enabled;
    fb.hourly_chime = s_config.hourly_chime;
    fb.tilt_wake_enabled = s_config.tilt_wake_enabled;
    watch::hw::begin_feedback(fb);
    s_state.imu_available = watch::hw::imu_available();

    if (!s_boot_health.safe_mode) {
        s_state.bluetooth_enabled = enable_bluetooth();
        if (!s_state.bluetooth_enabled) {
            Serial.println("BLE radio could not be enabled.");
        }
        start_wifi();
        update_network();
    } else {
        Serial.println("[safe-mode] Radios skipped after >=3 crash strikes.");
        watch::log_push("SAFE MODE active");
    }

    read_clock(&s_state);
    watch::hw::sample_power_and_memory(&s_state);
    sync_runtime_models_into_state();
    watch::ui::set_state(s_state);
    lv_timer_handler();

    const uint32_t now = millis();
    s_last_lv_tick_ms = now;
    s_last_loop_ms = now;
    s_last_activity_ms = now;
    Serial.println("CASIO-style watch face ready.");
}

void loop() {
    watch::hw::poll_display();
    const uint32_t now = millis();
    const uint32_t dt_ms = now - s_last_loop_ms;
    s_last_loop_ms = now;
    lv_tick_inc(now - s_last_lv_tick_ms);
    s_last_lv_tick_ms = now;

    if (now - s_boot_ms >= kBootHealthyConfirmMs) {
        watch::hw::mark_boot_healthy();
        if (s_state.boot_strikes != 0 && !s_state.safe_mode) {
            s_state.boot_strikes = 0;
        }
    }

    if (s_state.segment_test_active &&
        static_cast<int32_t>(now - s_seg_test_until_ms) >= 0) {
        s_state.segment_test_active = false;
        watch::ui::set_state(s_state);
    }

    if (s_chrono.running) {
        s_chrono.elapsed_ms += dt_ms;
    }
    if (watch::timer_tick(&s_timer, dt_ms)) {
        mark_user_activity(now);
        watch::ui::set_mode(watch::ui::FaceMode::Timer);
        watch::hw::play_alarm_burst(s_config.retro_melody);
        s_last_alarm_burst_ms = now;
        watch::log_push("Timer finished!");
    }

    if ((s_timer.finished || s_state.alarm_ringing) &&
        (now - s_last_alarm_burst_ms >= 2200U)) {
        watch::hw::play_alarm_burst(s_config.retro_melody);
        s_last_alarm_burst_ms = now;
    }

    handle_buttons(now);

    const auto imu = watch::hw::poll_feedback(
        now, s_state.aod_active || (now - s_last_activity_ms >= 3000U));
    s_state.imu_available = imu.available;
    s_state.step_count = imu.step_count;
    if (imu.tilt_wake_triggered) {
        mark_user_activity(now);
        if (!watch::ui::el_backlight_active()) {
            watch::ui::set_el_backlight(true);
        }
    }
    if (imu.shake_triggered &&
        watch::ui::current_mode() == watch::ui::FaceMode::Stopwatch &&
        s_chrono.running) {
        mark_user_activity(now);
        record_lap_action();
    }

    watch::hw::PortalRuntimeContext pctx{};
    pctx.state = &s_state;
    pctx.config = &s_config;
    pctx.coredump_summary = s_boot_health.coredump_summary;
    pctx.reset_reason = reset_reason_name(esp_reset_reason());
    apply_portal_events(watch::hw::poll_portal_and_serial(pctx), now);

    update_network();
    read_clock(&s_state);
    if (now - s_last_power_poll_ms >= kPowerPollMs) {
        s_last_power_poll_ms = now;
        watch::hw::sample_power_and_memory(&s_state);
    }

    // Daily alarm trigger (latched once per minute on matching day+hour+min).
    if (watch::alarm_matches(s_state, s_config)) {
        const int32_t day_min_key =
            static_cast<int32_t>(s_state.day) * 1440 +
            static_cast<int32_t>(s_state.hour) * 60 + s_state.minute;
        if (s_last_alarm_day_min != day_min_key) {
            s_last_alarm_day_min = day_min_key;
            s_state.alarm_ringing = true;
            mark_user_activity(now);
            watch::ui::set_mode(watch::ui::FaceMode::Alarm);
            watch::hw::play_alarm_burst(s_config.retro_melody);
            s_last_alarm_burst_ms = now;
            watch::log_push_fmt("Alarm! %02u:%02u",
                                static_cast<unsigned>(s_config.alarm_hour),
                                static_cast<unsigned>(s_config.alarm_minute));
        }
    }

    // Top-of-hour Casio chime respecting Night Quiet Hours (23:00-06:59).
    if (s_state.time_valid && s_state.minute == 0U && s_state.second <= 1U &&
        s_last_chime_hour != static_cast<int16_t>(s_state.hour)) {
        s_last_chime_hour = static_cast<int16_t>(s_state.hour);
        if (watch::should_chime_at_hour(s_state.hour, s_config)) {
            watch::hw::play_hourly_chime();
            watch::log_push_fmt("Chime %02u:00", static_cast<unsigned>(s_state.hour));
        }
    } else if (s_state.time_valid && s_state.minute != 0U) {
        s_last_chime_hour = -1;
    }

    // EL backlight timeout controlled dynamically by NVS setting.
    const uint32_t el_timeout_ms =
        static_cast<uint32_t>(s_config.el_backlight_s) * 1000UL;
    const bool el_now = watch::ui::el_backlight_active();
    if (el_now && !s_el_prev_on) {
        s_el_started_ms = now;
        M5.Display.setBrightness(255);
    } else if (el_now && (now - s_el_started_ms >= el_timeout_ms)) {
        watch::ui::set_el_backlight(false);
        M5.Display.setBrightness(s_state.aod_active ? 28 : s_base_brightness);
    } else if (!el_now && s_el_prev_on) {
        M5.Display.setBrightness(s_state.aod_active ? 28 : s_base_brightness);
    }
    s_el_prev_on = watch::ui::el_backlight_active();

    // Adaptive CPU clock & AOD transition.
    const bool busy =
        s_chrono.running || s_timer.running || s_timer.finished ||
        s_state.alarm_ringing || s_state.segment_test_active ||
        watch::hw::portal_is_active() || s_el_prev_on ||
        (now - s_last_activity_ms < 4000U);
    watch::hw::set_cpu_mhz(busy ? 240 : 80);

    const bool prevent_aod =
        s_chrono.running || s_timer.running || s_timer.finished ||
        s_state.alarm_ringing || s_state.segment_test_active ||
        watch::hw::portal_is_active() || s_el_prev_on ||
        (watch::ui::current_mode() == watch::ui::FaceMode::System);
    if (!s_state.aod_active && !prevent_aod && s_config.aod_timeout_s > 0U &&
        (now - s_last_activity_ms >=
         static_cast<uint32_t>(s_config.aod_timeout_s) * 1000UL)) {
        s_state.aod_active = true;
        M5.Display.setBrightness(28);
        watch::hw::set_cpu_mhz(80);
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    }

    const uint32_t refresh_ms =
        s_state.aod_active
            ? kAodUiRefreshMs
            : ((s_chrono.running && watch::ui::current_mode() == watch::ui::FaceMode::Stopwatch) ||
                       (s_timer.running && watch::ui::current_mode() == watch::ui::FaceMode::Timer)
                   ? kFastUiRefreshMs
                   : kUiRefreshMs);
    if (now - s_last_ui_ms >= refresh_ms) {
        s_last_ui_ms = now;
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    }
    lv_timer_handler();

    maybe_sleep_on_battery(millis());

    const uint32_t weather_interval =
        s_weather_last_ok ? kWeatherRefreshMs : kWeatherRetryMs;
    if (!s_boot_health.safe_mode && s_state.wifi_connected && s_wifi_has_ip &&
        configured_location() &&
        (!s_weather_attempted ||
         now - s_last_weather_attempt_ms >= weather_interval)) {
        s_weather_last_ok = fetch_weather();
        s_weather_attempted = true;
        s_last_weather_attempt_ms = millis();
        if (s_weather_last_ok) {
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        }
    }

    if (now - s_last_diagnostic_ms >= kDiagnosticIntervalMs) {
        s_last_diagnostic_ms = now;
        Serial.printf(
            "[casio] up=%lu dram=%uK psram=%uK hwm=%u cpu=%u bat=%u%%(%umV%s) vbus=%umV steps=%lu wifi=%s aod=%s\n",
            static_cast<unsigned long>(now),
            static_cast<unsigned>(s_state.free_dram_kb),
            static_cast<unsigned>(s_state.free_psram_kb),
            static_cast<unsigned>(s_state.stack_hwm_words),
            static_cast<unsigned>(s_state.cpu_mhz),
            static_cast<unsigned>(s_state.battery_percent),
            static_cast<unsigned>(s_state.battery_mv),
            s_state.battery_charging ? "+" : "",
            static_cast<unsigned>(s_state.vbus_mv),
            static_cast<unsigned long>(s_state.step_count),
            s_state.wifi_connected ? "on" : "off",
            s_state.aod_active ? "on" : "off");
    }
    delay(busy ? 5 : 15);
}

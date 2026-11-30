#include <Arduino.h>
#include <HTTPClient.h>
#include <M5Unified.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_sntp.h>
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
#include "perf_bench.h"
#include "ui/watch_face.h"
#include "watch/watch_state.h"
#if STOPWATCH_BENCH
#include <esp_timer.h>
#endif

namespace {

constexpr uint32_t kUiRefreshMs = 200;
constexpr uint32_t kFastUiRefreshMs = 20;  // ~50 Hz smooth Chrono centiseconds.
constexpr uint32_t kAodUiRefreshMs = 1000;
constexpr uint32_t kWifiSyncIntervalMs = 5u * 60u * 1000u;  // 5-min Wi-Fi sync duty cycle.
constexpr uint32_t kWifiConnectTimeoutMs = 14000;
constexpr uint32_t kNtpSettleWaitMs = 5000;
constexpr uint32_t kDiagnosticIntervalMs = 5000;
constexpr uint32_t kBootHealthyConfirmMs = 10000;
constexpr uint32_t kPowerPollMs = 1000;
constexpr uint32_t kSegmentTestMs = 2500;
constexpr int kMaxWeatherResponseBytes = 16384;

enum class WifiSyncState : uint8_t {
    Off = 0,
    Connecting = 1,
    Syncing = 2,
};

watch::State s_state;
watch::WatchConfig s_config;
watch::hw::BootHealth s_boot_health;
watch::ChronoSession s_chrono;
watch::CountdownTimer s_timer;

uint32_t s_boot_ms = 0;
uint32_t s_last_ui_ms = 0;
uint32_t s_last_wifi_sync_ms = 0;
uint32_t s_wifi_state_since_ms = 0;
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
bool s_ntp_requested = false;
volatile bool s_sntp_packet_received = false;
bool s_rtc_synced = false;
bool s_wifi_listener_registered = false;
WifiSyncState s_wifi_sync = WifiSyncState::Off;
bool s_force_wifi_sync_now = true;

// Background weather task state (runs on Core 0 so Core 1 UI/buttons stay instant).
volatile bool s_weather_task_running = false;
volatile bool s_weather_task_done = false;
volatile bool s_weather_task_ok = false;
double s_task_lat = 999.0;
double s_task_lon = 999.0;
watch::Weather s_task_weather;
bool s_weather_fetched_this_burst = false;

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
    s_state.bluetooth_enabled = false;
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
    watch::hw::set_cpu_mhz(240);
    if (s_state.aod_active) {
        s_state.aod_active = false;
        M5.Display.setBrightness(
            watch::ui::el_backlight_active() ? 255 : s_base_brightness);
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
    mark_user_activity(now_ms);
    watch::ui::set_mode(watch::ui::FaceMode::Clock);
    s_state.segment_test_active = true;
    s_seg_test_until_ms = now_ms + kSegmentTestMs;
    watch::hw::play_retro_fanfare();
    watch::log_push("CASIo segment test");
    sync_runtime_models_into_state();
    watch::ui::set_state(s_state);
}

void on_sntp_time_synced(struct timeval *) {
    s_sntp_packet_received = true;
}

void log_wifi_event(arduino_event_id_t event, arduino_event_info_t info) {
    switch (event) {
    case ARDUINO_EVENT_WIFI_STA_CONNECTED:
        Serial.println("[wifi] associated with access point.");
        break;
    case ARDUINO_EVENT_WIFI_STA_GOT_IP:
        Serial.printf("[wifi] IP=%s\n", WiFi.localIP().toString().c_str());
        watch::log_push_fmt("IP %s", WiFi.localIP().toString().c_str());
        break;
    case ARDUINO_EVENT_WIFI_STA_DISCONNECTED:
        if (s_wifi_sync != WifiSyncState::Off) {
            Serial.printf("[wifi] disconnected; reason=%u\n",
                          static_cast<unsigned>(
                              info.wifi_sta_disconnected.reason));
        }
        break;
    default:
        break;
    }
}

void weather_fetch_task(void *) {
    char url[340];
    bool ok = false;
    watch::Weather parsed;
    const int length = snprintf(
        url, sizeof(url),
        "https://api.open-meteo.com/v1/forecast?latitude=%.5f&longitude=%.5f"
        "&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
        "&hourly=temperature_2m,weather_code,precipitation_probability"
        "&daily=sunrise,sunset&forecast_hours=16&forecast_days=1&timezone=auto",
        s_task_lat, s_task_lon);
    if (length > 0 && static_cast<size_t>(length) < sizeof(url)) {
        WiFiClientSecure client;
        client.setCACert(watch::hw::kOpenMeteoRootCa);
        HTTPClient http;
        http.setConnectTimeout(4500);
        http.setTimeout(4500);
        if (http.begin(client, url)) {
            const int status = http.GET();
            if (status == HTTP_CODE_OK) {
                const int content_length = http.getSize();
                if (content_length <= kMaxWeatherResponseBytes) {
                    const String response = http.getString();
                    ok = watch::parse_open_meteo_json(
                        response.c_str(), response.length(), &parsed);
                }
            } else {
                Serial.printf("Open-Meteo request failed: %s (%d)\n",
                              HTTPClient::errorToString(status).c_str(), status);
            }
            http.end();
        }
    }
    if (ok) {
        s_task_weather = parsed;
    }
    s_weather_task_ok = ok;
    s_weather_task_done = true;
    s_weather_task_running = false;
    vTaskDelete(nullptr);
}

void stop_wifi_radio() {
    if (watch::hw::portal_softap_active()) return;
    WiFi.disconnect(true);
    WiFi.mode(WIFI_OFF);
    s_wifi_sync = WifiSyncState::Off;
    s_state.wifi_connected = false;
    s_state.wifi_rssi = 0;
}

void start_wifi_sync(uint32_t now) {
    if (!s_wifi_listener_registered) {
        WiFi.onEvent(log_wifi_event);
        s_wifi_listener_registered = true;
    }
    s_force_wifi_sync_now = false;
    if (s_boot_health.safe_mode || strlen(s_config.wifi_ssid) == 0) {
        stop_wifi_radio();
        return;
    }
    s_last_wifi_sync_ms = now;
    s_wifi_state_since_ms = now;
    s_wifi_sync = WifiSyncState::Connecting;
    s_ntp_requested = false;
    s_sntp_packet_received = false;
    s_rtc_synced = false;
    s_weather_fetched_this_burst = false;
    WiFi.mode(watch::hw::portal_softap_active() ? WIFI_AP_STA : WIFI_STA);
    WiFi.begin(s_config.wifi_ssid, s_config.wifi_password);
    Serial.printf("[wifi] 5m sync burst connecting to '%s'...\n", s_config.wifi_ssid);
    watch::log_push("WiFi sync burst");
}

bool read_clock(watch::State * state);

void update_network(uint32_t now) {
    // Harvest completed background Open-Meteo fetch without blocking loop().
    if (s_weather_task_done && !s_weather_task_running) {
        s_weather_task_done = false;
        s_weather_fetched_this_burst = true;
        if (s_weather_task_ok) {
            s_state.weather = s_task_weather;
            Serial.printf("Weather updated: current=%s sun=%s hum=%s wind=%s\n",
                          s_state.weather.current_valid ? "yes" : "no",
                          s_state.weather.sun_times_valid ? "yes" : "no",
                          s_state.weather.humidity_valid ? "yes" : "no",
                          s_state.weather.wind_valid ? "yes" : "no");
            watch::log_push_fmt("Wx OK %.0fC %u%%",
                                static_cast<double>(s_state.weather.temperature_c),
                                static_cast<unsigned>(s_state.weather.humidity_percent));
            watch::ui::set_state(s_state);
        } else {
            watch::log_push("Wx fetch failed");
        }
    }

    if (s_boot_health.safe_mode || strlen(s_config.wifi_ssid) == 0) {
        s_state.wifi_connected = false;
        s_state.wifi_rssi = 0;
        return;
    }

    // Trigger next 5-minute sync burst (or immediately after config change).
    if (s_wifi_sync == WifiSyncState::Off) {
        if (s_force_wifi_sync_now ||
            (now - s_last_wifi_sync_ms >= kWifiSyncIntervalMs)) {
            start_wifi_sync(now);
        }
        return;
    }

    if (WiFi.status() == WL_CONNECTED) {
        s_state.wifi_connected = true;
        s_state.wifi_rssi = static_cast<int8_t>(WiFi.RSSI());
        if (s_wifi_sync == WifiSyncState::Connecting) {
            s_wifi_sync = WifiSyncState::Syncing;
            s_wifi_state_since_ms = now;
        }
        if (!s_ntp_requested) {
            sntp_set_time_sync_notification_cb(on_sntp_time_synced);
            configTzTime(s_config.timezone, "pool.ntp.org", "time.cloudflare.com");
            s_ntp_requested = true;
        }
        if (configured_location() && !s_weather_fetched_this_burst &&
            !s_weather_task_running) {
            s_task_lat = s_config.latitude;
            s_task_lon = s_config.longitude;
            s_weather_task_done = false;
            s_weather_task_running = true;
            if (xTaskCreatePinnedToCore(
                    weather_fetch_task, "wx_fetch", 8192, nullptr, 1, nullptr, 0) !=
                pdPASS) {
                s_weather_task_running = false;
                s_weather_fetched_this_burst = true;
            }
        }
        if (sntp_get_sync_status() == SNTP_SYNC_STATUS_COMPLETED) {
            s_sntp_packet_received = true;
        }
        const bool weather_done =
            !configured_location() ||
            (s_weather_fetched_this_burst && !s_weather_task_running);
        const bool ntp_done =
            s_sntp_packet_received || (now - s_wifi_state_since_ms >= kNtpSettleWaitMs);
        if (weather_done && ntp_done && !watch::hw::portal_is_active()) {
            read_clock(&s_state);
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
            Serial.printf("[wifi] sync done (ntp=%s); radio sleeping for 5 min.\n",
                          s_sntp_packet_received ? "ok" : "timeout");
            watch::log_push("WiFi sleep (5m)");
            stop_wifi_radio();
        }
    } else {
        s_state.wifi_connected = false;
        s_state.wifi_rssi = 0;
        if (!watch::hw::portal_is_active() &&
            (now - s_wifi_state_since_ms >= kWifiConnectTimeoutMs)) {
            Serial.println("[wifi] connect timeout; radio sleeping for 5 min.");
            watch::log_push("WiFi timeout (5m)");
            stop_wifi_radio();
        }
    }
}

bool read_clock(watch::State * state) {
    if (state == nullptr) return false;
    struct tm local {};
    if (getLocalTime(&local, 0) && local.tm_year + 1900 >= 2020) {
        if (s_sntp_packet_received && !s_rtc_synced && M5.Rtc.isEnabled()) {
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

void record_lap_action() {
    if (watch::chrono_record_lap(&s_chrono)) {
        watch::hw::play_lap_feedback();
        watch::log_push_fmt("Lap %u: %lu.%02lus",
                            static_cast<unsigned>(s_chrono.lap_count),
                            static_cast<unsigned long>(s_chrono.elapsed_ms / 1000U),
                            static_cast<unsigned long>((s_chrono.elapsed_ms / 10U) % 100U));
    }
}

void on_row3_tapped(bool right_side) {
    const uint32_t now = millis();
    mark_user_activity(now);
    const auto mode = watch::ui::current_mode();
    if (mode == watch::ui::FaceMode::Stopwatch) {
        if (s_chrono.running) {
            record_lap_action();
        } else if (s_chrono.lap_count > 0U) {
            watch::chrono_cycle_lap(&s_chrono);
            watch::hw::play_key_chirp();
        }
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    } else if (mode == watch::ui::FaceMode::Timer) {
        watch::timer_reset(&s_timer);
        watch::hw::play_key_chirp();
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    } else if (mode == watch::ui::FaceMode::Alarm) {
        if (right_side) {
            watch::alarm_cycle_minute_step(&s_config, 5);
        } else {
            watch::alarm_cycle_hour(&s_config);
        }
        watch::hw::save_watch_config(s_config);
        sync_config_into_state();
        watch::hw::play_key_chirp();
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    }
}

void handle_buttons(uint32_t now) {
    static bool s_btnb_consumed_on_press = false;
    const bool any_edge =
        M5.BtnA.wasPressed() || M5.BtnB.wasPressed() || M5.BtnB.wasHold() ||
        M5.BtnB.wasReleased() || M5.Touch.getDetail().wasPressed();
    if (!any_edge) return;

    // Boost CPU before UI render so mode/button updates never render at 80 MHz.
    const bool was_aod = s_state.aod_active;
    const bool was_ringing = s_state.alarm_ringing || s_timer.finished;
    mark_user_activity(now);

    if (M5.BtnA.wasPressed()) {
        if (was_aod || was_ringing) {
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

    if (M5.BtnB.wasPressed()) {
        s_btnb_consumed_on_press = false;
        if (was_aod || was_ringing) {
            dismiss_ringing(now);
            watch::hw::play_key_chirp();
            s_btnb_consumed_on_press = true;
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
            return;
        }
    }

    const bool b_short_release =
        M5.BtnB.wasReleased() && !M5.BtnB.wasReleasedAfterHold();
    const auto mode = watch::ui::current_mode();
    if (mode == watch::ui::FaceMode::Stopwatch) {
        if (M5.BtnB.wasHold()) {
            watch::chrono_reset(&s_chrono);
            watch::hw::play_key_chirp();
            watch::log_push("Chrono reset");
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (M5.BtnB.wasPressed()) {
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
            watch::timer_cycle_preset(&s_timer);
            s_config.timer_preset_idx = s_timer.preset_idx;
            watch::hw::save_watch_config(s_config);
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (M5.BtnB.wasPressed()) {
            watch::timer_toggle(&s_timer);
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        }
    } else if (mode == watch::ui::FaceMode::Alarm) {
        if (M5.BtnB.wasHold()) {
            s_btnb_consumed_on_press = true;
            watch::alarm_cycle_minute_step(&s_config, 15);
            watch::hw::save_watch_config(s_config);
            sync_config_into_state();
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (b_short_release && !s_btnb_consumed_on_press) {
            s_config.alarm_enabled = !s_config.alarm_enabled;
            watch::hw::save_watch_config(s_config);
            sync_config_into_state();
            watch::log_push_fmt("Alarm %02u:%02u %s",
                                static_cast<unsigned>(s_config.alarm_hour),
                                static_cast<unsigned>(s_config.alarm_minute),
                                s_config.alarm_enabled ? "ON" : "OFF");
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        }
    } else if (mode == watch::ui::FaceMode::System) {
        if (M5.BtnB.wasHold()) {
            s_btnb_consumed_on_press = true;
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
        } else if (b_short_release && !s_btnb_consumed_on_press) {
            s_state.sys_subpage = static_cast<uint8_t>((s_state.sys_subpage + 1U) % 3U);
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        }
    } else {
        if (M5.BtnB.wasHold()) {
            s_btnb_consumed_on_press = true;
            trigger_segment_test(now);
        } else if (b_short_release && !s_btnb_consumed_on_press) {
            watch::ui::cycle_forecast_page();
            watch::hw::play_key_chirp();
        }
    }

    if (M5.Touch.getDetail().wasPressed() && was_ringing) {
        dismiss_ringing(now);
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    }
}

void apply_portal_events(const watch::hw::PortalEvents& ev, uint32_t now) {
    bool refresh = false;
    if (ev.reset_config_requested) {
        watch::hw::reset_watch_config_defaults(&s_config);
        sync_config_into_state();
        sync_feedback_config();
        s_force_wifi_sync_now = true;
        watch::log_push("Config reset NVS");
        refresh = true;
    }
    if (ev.config_changed) {
        sync_config_into_state();
        watch::timer_init(&s_timer, s_config.timer_preset_idx);
        s_force_wifi_sync_now = true;
        refresh = true;
    }
    if (ev.feedback_changed) {
        sync_feedback_config();
        refresh = true;
    }
    if (ev.network_changed) {
        s_force_wifi_sync_now = true;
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
            stop_wifi_radio();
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
#if STOPWATCH_BENCH
    if (ev.reset_perf) {
        watch::bench::reset();
        mark_user_activity(now);
    }
    if (ev.bench_chrono_start) {
        watch::chrono_reset(&s_chrono);
        s_chrono.running = true;
        watch::ui::set_mode(watch::ui::FaceMode::Stopwatch);
        mark_user_activity(now);
        refresh = true;
    }
    if (ev.bench_chrono_stop) {
        s_chrono.running = false;
        mark_user_activity(now);
        refresh = true;
    }
    if (ev.bench_mode_clock) {
        watch::ui::set_mode(watch::ui::FaceMode::Clock);
        watch::ui::set_el_backlight(false);
        mark_user_activity(now);
        refresh = true;
    }
#endif
    if (refresh) {
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    }
}

void maybe_sleep_on_battery(uint32_t now) {
    if (s_config.sleep_timeout_s == 0U) return;
    if (s_chrono.running || s_timer.running || s_timer.finished ||
        s_state.alarm_ringing || s_wifi_sync != WifiSyncState::Off) {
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
    Serial.setRxBufferSize(1024);
    Serial.setTxBufferSize(1024);
    Serial.begin(115200);
    s_boot_ms = millis();
    const esp_reset_reason_t reset_reason = esp_reset_reason();
    s_boot_health = watch::hw::begin_storage(reset_reason);
    watch::hw::load_watch_config(&s_config);
    setenv("TZ", s_config.timezone, 1);
    tzset();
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

    M5.BtnA.setDebounceThresh(8);
    M5.BtnB.setDebounceThresh(8);
    M5.BtnA.setHoldThresh(380);
    M5.BtnB.setHoldThresh(380);
    watch::ui::set_row3_tap_cb(on_row3_tapped);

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
        start_wifi_sync(millis());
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
    Serial.println("CASIO-style watch face ready (BLE=off, WiFi=5m duty cycle).");
}

void loop() {
#if STOPWATCH_BENCH
    const int64_t loop_t0 = esp_timer_get_time();
#endif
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

    update_network(now);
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
        (s_wifi_sync != WifiSyncState::Off) || watch::hw::portal_is_active() ||
        s_el_prev_on || (now - s_last_activity_ms < 4000U);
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
#if STOPWATCH_BENCH
    const int64_t lvgl_t0 = esp_timer_get_time();
#endif
    const uint32_t lv_next_ms = lv_timer_handler();
#if STOPWATCH_BENCH
    watch::bench::record_lvgl(static_cast<uint32_t>(esp_timer_get_time() - lvgl_t0));
    watch::bench::record_loop(static_cast<uint32_t>(esp_timer_get_time() - loop_t0));
#endif

    maybe_sleep_on_battery(millis());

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
            s_state.wifi_connected ? "on" : "sleep",
            s_state.aod_active ? "on" : "off");
    }
    uint32_t loop_delay_ms = 1U;
    if (!busy && !s_chrono.running && !s_timer.running) {
        const uint32_t max_idle_ms = s_state.aod_active ? 20U : 10U;
        loop_delay_ms = (lv_next_ms < max_idle_ms) ? lv_next_ms : max_idle_ms;
        if (loop_delay_ms < 2U) loop_delay_ms = 2U;
    }
    delay(loop_delay_ms);
}

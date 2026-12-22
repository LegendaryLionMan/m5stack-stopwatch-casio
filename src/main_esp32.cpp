#include <Arduino.h>
#include <HTTPClient.h>
#include <M5Unified.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_sntp.h>
#include <esp_system.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <math.h>
#include <memory>
#include <new>
#include <string.h>
#include <sys/time.h>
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
constexpr uint32_t kWifiScanTimeoutMs = 6000;
constexpr uint32_t kWifiConnectTimeoutMs = 14000;
constexpr uint32_t kWifiMultiConnectTimeoutMs = 10000;
constexpr uint32_t kNtpSettleWaitMs = 5000;
constexpr uint32_t kDiagnosticIntervalMs = 5000;
constexpr uint32_t kBootHealthyConfirmMs = 10000;
constexpr uint32_t kPowerPollMs = 1000;
constexpr uint32_t kSegmentTestMs = 2500;
constexpr int kMaxWeatherResponseBytes = 16384;

enum class WifiSyncState : uint8_t {
    Off = 0,
    Scanning = 1,
    Connecting = 2,
    Syncing = 3,
};

struct WeatherSharedState {
    bool running = false;
    bool done = false;
    bool ok = false;
    uint32_t generation = 0;
    uint32_t done_generation = 0;
    watch::Weather weather;
};

struct WeatherTaskArgs {
    double lat = 999.0;
    double lon = 999.0;
    uint32_t generation = 0;
};

class BoundedBodyStream : public Stream {
   public:
    BoundedBodyStream(char * buf, size_t cap) : buf_(buf), cap_(cap) {}

    size_t write(uint8_t b) override {
        return write(&b, 1U);
    }

    size_t write(const uint8_t * data, size_t len) override {
        if (overflow_ || buf_ == nullptr || data == nullptr) {
            setWriteError(1);
            return 0U;
        }
        if (len > cap_ - used_) {
            overflow_ = true;
            setWriteError(1);
            return 0U;
        }
        memcpy(buf_ + used_, data, len);
        used_ += len;
        return len;
    }

    int available() override { return 0; }
    int read() override { return -1; }
    int peek() override { return -1; }
    void flush() override {}

    size_t size() const { return used_; }
    bool overflowed() const { return overflow_; }

   private:
    char * buf_ = nullptr;
    size_t cap_ = 0U;
    size_t used_ = 0U;
    bool overflow_ = false;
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
uint32_t s_sleep_retry_after_ms = 0;

uint8_t s_base_brightness = 180;
int16_t s_last_chime_hour = -1;
int64_t s_last_utc_epoch = 0;
watch::AlarmKey s_alarm_latch;
watch::AlarmOccurrence s_pending_sleep_alarm;
bool s_consume_btnb_on_wake = false;
bool s_woke_or_rejected_this_loop = false;
bool s_el_prev_on = false;
bool s_ntp_requested = false;
volatile bool s_sntp_packet_received = false;
bool s_rtc_synced = false;
bool s_wifi_listener_registered = false;
WifiSyncState s_wifi_sync = WifiSyncState::Off;
bool s_force_wifi_sync_now = true;
uint8_t s_wifi_candidates[watch::kMaxWifiNetworks] = {};
uint8_t s_wifi_candidate_count = 0;
uint8_t s_wifi_candidate_pos = 0;
int8_t s_last_connected_wifi_idx = -1;

// Background weather task state (runs on Core 0 so Core 1 UI/buttons stay instant).
portMUX_TYPE s_wx_mux = portMUX_INITIALIZER_UNLOCKED;
WeatherSharedState s_wx_shared;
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
    if (s_state.portal_active) {
        snprintf(s_state.portal_ssid, sizeof(s_state.portal_ssid), "%s",
                 watch::hw::portal_ssid());
        snprintf(s_state.portal_pass, sizeof(s_state.portal_pass), "%s",
                 watch::hw::portal_password());
        snprintf(s_state.portal_key, sizeof(s_state.portal_key), "%s",
                 watch::hw::portal_setup_key());
    } else {
        s_state.portal_ssid[0] = '\0';
        s_state.portal_pass[0] = '\0';
        s_state.portal_key[0] = '\0';
    }
    watch::copy_recent_logs_to_state(&s_state);
}

void apply_timezone(const char * tz) {
    if (tz == nullptr || tz[0] == '\0') return;
    setenv("TZ", tz, 1);
    tzset();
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
        watch::timer_init(&s_timer, s_config.timer_preset_idx);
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
        if (__atomic_load_n(reinterpret_cast<const uint8_t *>(&s_wifi_sync),
                            __ATOMIC_RELAXED) !=
            static_cast<uint8_t>(WifiSyncState::Off)) {
            Serial.printf("[wifi] disconnected; reason=%u\n",
                          static_cast<unsigned>(
                              info.wifi_sta_disconnected.reason));
        }
        break;
    default:
        break;
    }
}

void weather_fetch_task(void * raw_arg) {
    uint32_t gen = 0U;
    bool ok = false;
    watch::Weather parsed;
    {
        std::unique_ptr<WeatherTaskArgs> args(
            static_cast<WeatherTaskArgs *>(raw_arg));
        double lat = 0.0;
        double lon = 0.0;
        const bool have_args = (args != nullptr);
        if (have_args) {
            lat = args->lat;
            lon = args->lon;
            gen = args->generation;
        }
        // Release heap arguments before TLS/HTTP work, result publication,
        // and vTaskDelete(nullptr) (which does not unwind local stack frames).
        args.reset();
        if (have_args) {
            char url[340];
            const int length = snprintf(
                url, sizeof(url),
                "https://api.open-meteo.com/v1/forecast?latitude=%.5f&longitude=%.5f"
                "&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
                "&hourly=temperature_2m,weather_code,precipitation_probability"
                "&daily=sunrise,sunset&forecast_hours=16&forecast_days=1&timezone=auto",
                lat, lon);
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
                            std::unique_ptr<char[]> body_buf(
                                new (std::nothrow) char[kMaxWeatherResponseBytes + 1]);
                            if (body_buf) {
                                BoundedBodyStream sink(
                                    body_buf.get(),
                                    static_cast<size_t>(kMaxWeatherResponseBytes));
                                const int written = http.writeToStream(&sink);
                                if (written > 0 &&
                                    written <= kMaxWeatherResponseBytes &&
                                    !sink.overflowed() &&
                                    sink.size() == static_cast<size_t>(written)) {
                                    body_buf[written] = '\0';
                                    ok = watch::parse_open_meteo_json(
                                        body_buf.get(), static_cast<size_t>(written),
                                        &parsed);
                                }
                            }
                        }
                    } else {
                        Serial.printf("Open-Meteo request failed: %s (%d)\n",
                                      HTTPClient::errorToString(status).c_str(), status);
                    }
                    http.end();
                }
            }
        }
    }
    portENTER_CRITICAL(&s_wx_mux);
    if (ok) {
        s_wx_shared.weather = parsed;
    }
    s_wx_shared.ok = ok;
    s_wx_shared.done_generation = gen;
    s_wx_shared.done = true;
    s_wx_shared.running = false;
    portEXIT_CRITICAL(&s_wx_mux);
    vTaskDelete(nullptr);
}

void set_wifi_sync_state(WifiSyncState next) {
    __atomic_store_n(reinterpret_cast<uint8_t *>(&s_wifi_sync),
                     static_cast<uint8_t>(next), __ATOMIC_RELAXED);
}

void cancel_wifi_scan_if_running() {
    if (s_wifi_sync == WifiSyncState::Scanning) {
        WiFi.scanDelete();
        set_wifi_sync_state(WifiSyncState::Off);
    }
}

void build_fallback_wifi_candidates() {
    watch::normalize_wifi_networks(&s_config);
    s_wifi_candidate_count = 0U;
    s_wifi_candidate_pos = 0U;
    if (s_config.wifi_network_count == 0U) return;
    if (s_last_connected_wifi_idx >= 0 &&
        static_cast<uint8_t>(s_last_connected_wifi_idx) < s_config.wifi_network_count) {
        s_wifi_candidates[s_wifi_candidate_count++] =
            static_cast<uint8_t>(s_last_connected_wifi_idx);
    }
    for (uint8_t i = 0U; i < s_config.wifi_network_count; ++i) {
        if (s_last_connected_wifi_idx >= 0 &&
            i == static_cast<uint8_t>(s_last_connected_wifi_idx)) {
            continue;
        }
        s_wifi_candidates[s_wifi_candidate_count++] = i;
    }
}

void begin_wifi_candidate_connect(uint32_t now, uint8_t pos) {
    if (pos >= s_wifi_candidate_count) return;
    const uint8_t idx = s_wifi_candidates[pos];
    if (idx >= s_config.wifi_network_count) return;
    const watch::WifiCredential & net = s_config.wifi_networks[idx];
    s_wifi_candidate_pos = pos;
    s_wifi_state_since_ms = now;
    set_wifi_sync_state(WifiSyncState::Connecting);
    s_ntp_requested = false;
    s_sntp_packet_received = false;
    s_rtc_synced = false;
    s_weather_fetched_this_burst = false;
    s_state.wifi_connected = false;
    s_state.wifi_rssi = 0;
    s_state.wifi_ssid[0] = '\0';
    WiFi.mode(watch::hw::portal_softap_active() ? WIFI_AP_STA : WIFI_STA);
    WiFi.begin(net.ssid, net.password[0] != '\0' ? net.password : nullptr);
    Serial.printf("[wifi] connecting candidate %u/%u (slot %u/%u)...\n",
                  static_cast<unsigned>(pos + 1U),
                  static_cast<unsigned>(s_wifi_candidate_count),
                  static_cast<unsigned>(idx + 1U),
                  static_cast<unsigned>(s_config.wifi_network_count));
    watch::log_push_fmt("WiFi try %u/%u",
                        static_cast<unsigned>(pos + 1U),
                        static_cast<unsigned>(s_wifi_candidate_count));
}

void stop_station_radio() {
    if (sntp_enabled()) {
        sntp_stop();
    }
    if (s_wifi_sync == WifiSyncState::Scanning) {
        WiFi.scanDelete();
    }
    WiFi.disconnect(true, true);
    if (!watch::hw::portal_softap_active()) {
        WiFi.mode(WIFI_OFF);
    }
    set_wifi_sync_state(WifiSyncState::Off);
    s_ntp_requested = false;
    s_sntp_packet_received = false;
    s_force_wifi_sync_now = false;
    s_wifi_candidate_count = 0U;
    s_wifi_candidate_pos = 0U;
    s_state.wifi_connected = false;
    s_state.wifi_rssi = 0;
    s_state.wifi_ssid[0] = '\0';
    portENTER_CRITICAL(&s_wx_mux);
    ++s_wx_shared.generation;
    s_wx_shared.done = false;
    portEXIT_CRITICAL(&s_wx_mux);
}

void reconcile_wifi_after_portal_close(uint32_t now) {
    if (s_boot_health.safe_mode || !watch::has_saved_wifi(s_config)) {
        stop_station_radio();
        return;
    }
    if (s_wifi_sync == WifiSyncState::Off && !s_force_wifi_sync_now &&
        (now - s_last_wifi_sync_ms < kWifiSyncIntervalMs)) {
        stop_station_radio();
    }
}

void start_wifi_sync(uint32_t now) {
    if (!s_wifi_listener_registered) {
        WiFi.onEvent(log_wifi_event);
        s_wifi_listener_registered = true;
    }
    s_force_wifi_sync_now = false;
    watch::normalize_wifi_networks(&s_config);
    if (s_boot_health.safe_mode || !watch::has_saved_wifi(s_config)) {
        stop_station_radio();
        return;
    }
    s_last_wifi_sync_ms = now;
    s_wifi_state_since_ms = now;
    s_ntp_requested = false;
    s_sntp_packet_received = false;
    s_rtc_synced = false;
    s_weather_fetched_this_burst = false;
    if (s_config.wifi_network_count > 1U && !watch::hw::portal_softap_active()) {
        s_wifi_candidate_count = 0U;
        s_wifi_candidate_pos = 0U;
        WiFi.mode(WIFI_STA);
        WiFi.disconnect(false, false);
        set_wifi_sync_state(WifiSyncState::Scanning);
        const int scan_ret = WiFi.scanNetworks(/*async=*/true, /*show_hidden=*/false,
                                               /*passive=*/false, /*max_ms_per_chan=*/120);
        if (scan_ret == WIFI_SCAN_FAILED) {
            Serial.println("[wifi] async scan failed; falling back to saved order.");
            watch::log_push("WiFi scan fail");
            build_fallback_wifi_candidates();
            begin_wifi_candidate_connect(now, 0U);
            return;
        }
        Serial.printf("[wifi] 5m sync burst scanning %u saved networks...\n",
                      static_cast<unsigned>(s_config.wifi_network_count));
        watch::log_push("WiFi scan...");
        return;
    }
    build_fallback_wifi_candidates();
    begin_wifi_candidate_connect(now, 0U);
}

bool read_clock(watch::State * state);

void update_network(uint32_t now) {
    // Harvest completed background Open-Meteo fetch safely across cores.
    bool wx_harvest = false;
    bool wx_ok = false;
    uint32_t wx_done_gen = 0;
    uint32_t wx_cur_gen = 0;
    watch::Weather wx_result;
    portENTER_CRITICAL(&s_wx_mux);
    if (s_wx_shared.done && !s_wx_shared.running) {
        wx_harvest = true;
        wx_ok = s_wx_shared.ok;
        wx_done_gen = s_wx_shared.done_generation;
        wx_cur_gen = s_wx_shared.generation;
        if (wx_ok) {
            wx_result = s_wx_shared.weather;
        }
        s_wx_shared.done = false;
    }
    portEXIT_CRITICAL(&s_wx_mux);

    if (wx_harvest) {
        s_weather_fetched_this_burst = true;
        if (wx_done_gen == wx_cur_gen &&
            !s_boot_health.safe_mode && watch::has_saved_wifi(s_config)) {
            if (wx_ok) {
                s_state.weather = wx_result;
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
    }

    if (s_boot_health.safe_mode || !watch::has_saved_wifi(s_config)) {
        if (s_wifi_sync != WifiSyncState::Off ||
            (WiFi.getMode() & WIFI_MODE_STA) != 0) {
            stop_station_radio();
        } else {
            s_state.wifi_connected = false;
            s_state.wifi_rssi = 0;
            s_state.wifi_ssid[0] = '\0';
        }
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

    if (s_wifi_sync == WifiSyncState::Scanning) {
        if (watch::hw::portal_softap_active()) {
            cancel_wifi_scan_if_running();
            build_fallback_wifi_candidates();
            begin_wifi_candidate_connect(now, 0U);
            return;
        }
        const int n = WiFi.scanComplete();
        if (n == WIFI_SCAN_RUNNING) {
            if (now - s_wifi_state_since_ms >= kWifiScanTimeoutMs) {
                Serial.println("[wifi] scan timeout; falling back to saved order.");
                WiFi.scanDelete();
                build_fallback_wifi_candidates();
                begin_wifi_candidate_connect(now, 0U);
            }
            return;
        }
        if (n < 0) {
            Serial.printf("[wifi] scan error=%d; falling back to saved order.\n", n);
            WiFi.scanDelete();
            build_fallback_wifi_candidates();
            begin_wifi_candidate_connect(now, 0U);
            return;
        }
        static constexpr size_t kMaxScanResults = 32;
        watch::ScannedNetwork scanned[kMaxScanResults] = {};
        size_t scanned_count = 0U;
        for (int i = 0; i < n; ++i) {
            const String ss = WiFi.SSID(i);
            if (ss.length() == 0U || ss.length() > 32U) continue;
            const int32_t rssi = WiFi.RSSI(i);
            bool found_dup = false;
            for (size_t j = 0U; j < scanned_count; ++j) {
                if (strcmp(scanned[j].ssid, ss.c_str()) == 0) {
                    if (rssi > scanned[j].rssi) scanned[j].rssi = rssi;
                    found_dup = true;
                    break;
                }
            }
            if (!found_dup && scanned_count < kMaxScanResults) {
                snprintf(scanned[scanned_count].ssid,
                         sizeof(scanned[scanned_count].ssid), "%s", ss.c_str());
                scanned[scanned_count].rssi = rssi;
                ++scanned_count;
            }
        }
        WiFi.scanDelete();
        s_wifi_candidate_count = static_cast<uint8_t>(
            watch::rank_matching_wifi_networks(
                s_config, scanned, scanned_count,
                s_wifi_candidates, nullptr, watch::kMaxWifiNetworks));
        s_wifi_candidate_pos = 0U;
        if (s_wifi_candidate_count == 0U) {
            Serial.printf("[wifi] %u APs seen; 0 saved in range; sleeping 5 min.\n",
                          static_cast<unsigned>(scanned_count));
            watch::log_push("WiFi: none in range");
            stop_station_radio();
            return;
        }
        Serial.printf("[wifi] %u/%u saved networks in range; trying strongest.\n",
                      static_cast<unsigned>(s_wifi_candidate_count),
                      static_cast<unsigned>(s_config.wifi_network_count));
        begin_wifi_candidate_connect(now, 0U);
        return;
    }

    if (WiFi.status() == WL_CONNECTED) {
        s_state.wifi_connected = true;
        s_state.wifi_rssi = static_cast<int8_t>(WiFi.RSSI());
        if (s_wifi_sync == WifiSyncState::Connecting) {
            set_wifi_sync_state(WifiSyncState::Syncing);
            s_wifi_state_since_ms = now;
            if (s_wifi_candidate_pos < s_wifi_candidate_count) {
                const uint8_t idx = s_wifi_candidates[s_wifi_candidate_pos];
                if (idx < s_config.wifi_network_count) {
                    s_last_connected_wifi_idx = static_cast<int8_t>(idx);
                    snprintf(s_state.wifi_ssid, sizeof(s_state.wifi_ssid), "%s",
                             s_config.wifi_networks[idx].ssid);
                }
            }
            watch::log_push("WiFi connected");
        }
        if (!s_ntp_requested) {
            sntp_set_time_sync_notification_cb(on_sntp_time_synced);
            configTzTime(s_config.timezone, "pool.ntp.org", "time.cloudflare.com");
            s_ntp_requested = true;
        }
        bool wx_running = false;
        uint32_t cur_gen = 0;
        portENTER_CRITICAL(&s_wx_mux);
        wx_running = s_wx_shared.running;
        cur_gen = s_wx_shared.generation;
        portEXIT_CRITICAL(&s_wx_mux);

        if (configured_location() && !s_weather_fetched_this_burst &&
            !wx_running) {
            auto * task_args = new (std::nothrow) WeatherTaskArgs{
                s_config.latitude, s_config.longitude, cur_gen};
            if (task_args != nullptr) {
                portENTER_CRITICAL(&s_wx_mux);
                s_wx_shared.done = false;
                s_wx_shared.running = true;
                portEXIT_CRITICAL(&s_wx_mux);
                if (xTaskCreatePinnedToCore(
                        weather_fetch_task, "wx_fetch", 8192, task_args, 1,
                        nullptr, 0) != pdPASS) {
                    delete task_args;
                    portENTER_CRITICAL(&s_wx_mux);
                    s_wx_shared.running = false;
                    portEXIT_CRITICAL(&s_wx_mux);
                    s_weather_fetched_this_burst = true;
                }
            }
        }
        if (sntp_get_sync_status() == SNTP_SYNC_STATUS_COMPLETED) {
            s_sntp_packet_received = true;
        }
        portENTER_CRITICAL(&s_wx_mux);
        wx_running = s_wx_shared.running;
        portEXIT_CRITICAL(&s_wx_mux);
        const bool weather_done =
            !configured_location() ||
            (s_weather_fetched_this_burst && !wx_running);
        const bool ntp_done =
            s_sntp_packet_received || (now - s_wifi_state_since_ms >= kNtpSettleWaitMs);
        if (weather_done && ntp_done && !watch::hw::portal_is_active()) {
            read_clock(&s_state);
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
            Serial.printf("[wifi] sync done (ntp=%s); radio sleeping for 5 min.\n",
                          s_sntp_packet_received ? "ok" : "timeout");
            watch::log_push("WiFi sleep (5m)");
            stop_station_radio();
        }
    } else {
        s_state.wifi_connected = false;
        s_state.wifi_rssi = 0;
        s_state.wifi_ssid[0] = '\0';
        const uint32_t connect_timeout_ms =
            (s_wifi_candidate_count > 1U) ? kWifiMultiConnectTimeoutMs
                                          : kWifiConnectTimeoutMs;
        if (!watch::hw::portal_is_active() &&
            (now - s_wifi_state_since_ms >= connect_timeout_ms)) {
            if (static_cast<uint8_t>(s_wifi_candidate_pos + 1U) <
                s_wifi_candidate_count) {
                Serial.println("[wifi] candidate timeout; trying next saved network.");
                WiFi.disconnect(false, false);
                begin_wifi_candidate_connect(
                    now, static_cast<uint8_t>(s_wifi_candidate_pos + 1U));
            } else {
                Serial.println("[wifi] connect timeout; radio sleeping for 5 min.");
                watch::log_push("WiFi timeout (5m)");
                stop_station_radio();
            }
        }
    }
}

void reconcile_rtc_on_boot(const char * tz_str) {
    if (!M5.Rtc.isEnabled() || watch::hw::rtc_time_is_utc()) {
        return;
    }
    m5::rtc_datetime_t rtc;
    if (!M5.Rtc.getDateTime(&rtc) || !rtc.isValid() ||
        rtc.date.year < 2020 ||
        !watch::valid_date(rtc.date.year, rtc.date.month, rtc.date.date) ||
        !watch::valid_time(rtc.time.hours, rtc.time.minutes,
                           rtc.time.seconds)) {
        return;
    }
    // Legacy firmware stored local wall time in M5.Rtc while M5.begin()
    // loaded those raw fields as UTC. Interpret them using the saved TZ once
    // and migrate M5.Rtc to UTC for timezone-independent operation.
    const int64_t utc_epoch = watch::rtc_fields_to_utc_epoch(
        rtc.date.year, rtc.date.month, rtc.date.date,
        rtc.time.hours, rtc.time.minutes, rtc.time.seconds,
        /*rtc_is_utc=*/false, tz_str);
    timeval tv{};
    tv.tv_sec = static_cast<time_t>(utc_epoch);
    tv.tv_usec = 0;
    settimeofday(&tv, nullptr);

    struct tm utc_tm {};
    const time_t utc_sec = static_cast<time_t>(utc_epoch);
    gmtime_r(&utc_sec, &utc_tm);
    if (M5.Rtc.setDateTime(&utc_tm)) {
        watch::hw::set_rtc_time_is_utc(true);
        watch::log_push("RTC migrated->UTC");
    }
}

bool read_clock(watch::State * state) {
    if (state == nullptr) return false;
    time_t now_epoch = time(nullptr);
    struct tm local {};
    localtime_r(&now_epoch, &local);

    if (local.tm_year + 1900 < 2020 && M5.Rtc.isEnabled()) {
        m5::rtc_datetime_t rtc;
        if (M5.Rtc.getDateTime(&rtc) && rtc.isValid() &&
            rtc.date.year >= 2020 &&
            watch::valid_date(rtc.date.year, rtc.date.month, rtc.date.date) &&
            watch::valid_time(rtc.time.hours, rtc.time.minutes,
                              rtc.time.seconds)) {
            const bool rtc_is_utc = watch::hw::rtc_time_is_utc();
            const int64_t rtc_epoch = watch::rtc_fields_to_utc_epoch(
                rtc.date.year, rtc.date.month, rtc.date.date,
                rtc.time.hours, rtc.time.minutes, rtc.time.seconds,
                rtc_is_utc, s_config.timezone);
            timeval tv{};
            tv.tv_sec = static_cast<time_t>(rtc_epoch);
            tv.tv_usec = 0;
            settimeofday(&tv, nullptr);
            if (!rtc_is_utc) {
                struct tm utc_tm {};
                const time_t utc_sec = static_cast<time_t>(rtc_epoch);
                gmtime_r(&utc_sec, &utc_tm);
                if (M5.Rtc.setDateTime(&utc_tm)) {
                    watch::hw::set_rtc_time_is_utc(true);
                }
            }
            now_epoch = time(nullptr);
            localtime_r(&now_epoch, &local);
        }
    }

    if (local.tm_year + 1900 >= 2020) {
        if (s_sntp_packet_received && !s_rtc_synced && M5.Rtc.isEnabled()) {
            struct tm utc {};
            gmtime_r(&now_epoch, &utc);
            if (M5.Rtc.setDateTime(&utc)) {
                s_rtc_synced = true;
                watch::hw::set_rtc_time_is_utc(true);
            }
        }
        s_last_utc_epoch = static_cast<int64_t>(now_epoch);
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

    state->time_valid = false;
    return false;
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

bool commit_watch_config(const watch::WatchConfig & candidate) {
    if (!watch::hw::save_watch_config(candidate)) {
        watch::log_push("NVS save failed");
        return false;
    }
    s_config = candidate;
    return true;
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
        watch::timer_init(&s_timer, s_config.timer_preset_idx);
        watch::hw::play_key_chirp();
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    } else if (mode == watch::ui::FaceMode::Alarm) {
        watch::WatchConfig next = s_config;
        if (right_side) {
            watch::alarm_cycle_minute_step(&next, 5);
        } else {
            watch::alarm_cycle_hour(&next);
        }
        commit_watch_config(next);
        sync_config_into_state();
        watch::hw::play_key_chirp();
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    }
}

void handle_buttons(uint32_t now) {
    static bool s_btnb_consumed_on_press = false;
    if (s_consume_btnb_on_wake) {
        s_btnb_consumed_on_press = true;
        s_consume_btnb_on_wake = false;
    }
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

    const bool b_hold = M5.BtnB.wasHold() && !s_btnb_consumed_on_press;
    const bool b_short_release =
        M5.BtnB.wasReleased() && !M5.BtnB.wasReleasedAfterHold() &&
        !s_btnb_consumed_on_press;
    const auto mode = watch::ui::current_mode();
    if (mode == watch::ui::FaceMode::Stopwatch) {
        if (b_hold) {
            s_btnb_consumed_on_press = true;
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
        if (b_hold) {
            s_btnb_consumed_on_press = true;
            const watch::CountdownTimer prev_timer = s_timer;
            watch::timer_cycle_preset(&s_timer);
            watch::WatchConfig next = s_config;
            next.timer_preset_idx = s_timer.preset_idx;
            if (!commit_watch_config(next)) {
                s_timer = prev_timer;
            }
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (M5.BtnB.wasPressed()) {
            if (s_timer.finished || s_timer.remaining_ms == 0U) {
                watch::timer_init(&s_timer, s_config.timer_preset_idx);
            } else {
                watch::timer_toggle(&s_timer);
            }
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        }
    } else if (mode == watch::ui::FaceMode::Alarm) {
        if (b_hold) {
            s_btnb_consumed_on_press = true;
            watch::WatchConfig next = s_config;
            watch::alarm_cycle_minute_step(&next, 15);
            commit_watch_config(next);
            sync_config_into_state();
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (b_short_release) {
            watch::WatchConfig next = s_config;
            next.alarm_enabled = !next.alarm_enabled;
            if (commit_watch_config(next)) {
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
        if (b_hold) {
            s_btnb_consumed_on_press = true;
            if (s_state.sys_subpage == 0U) {
                watch::WatchConfig next = s_config;
                next.speaker_enabled = !next.speaker_enabled;
                if (commit_watch_config(next)) {
                    sync_feedback_config();
                    watch::log_push(s_config.speaker_enabled ? "Sound ON" : "Sound MUTED");
                }
                watch::hw::trigger_haptic_pulse(35);
                if (s_config.speaker_enabled) watch::hw::play_key_chirp();
            } else if (s_state.sys_subpage == 1U) {
                watch::log_clear();
                watch::log_push("Logs cleared");
                watch::hw::play_key_chirp();
            } else {
                if (watch::hw::portal_is_active()) {
                    watch::hw::stop_portal();
                    reconcile_wifi_after_portal_close(now);
                } else {
                    cancel_wifi_scan_if_running();
                    watch::hw::start_portal(true);
                }
                watch::hw::play_key_chirp();
            }
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        } else if (b_short_release) {
            s_state.sys_subpage = static_cast<uint8_t>((s_state.sys_subpage + 1U) % 3U);
            watch::hw::play_key_chirp();
            sync_runtime_models_into_state();
            watch::ui::set_state(s_state);
        }
    } else {
        if (b_hold) {
            s_btnb_consumed_on_press = true;
            trigger_segment_test(now);
        } else if (b_short_release) {
            watch::ui::cycle_forecast_page();
            watch::hw::play_key_chirp();
        }
    }

    if (M5.BtnB.wasReleased()) {
        s_btnb_consumed_on_press = false;
    }

    if (M5.Touch.getDetail().wasPressed() && was_ringing) {
        dismiss_ringing(now);
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    }
}

void apply_portal_events(const watch::hw::PortalEvents& ev, uint32_t now) {
    bool refresh = false;
    for (uint8_t i = 0; i < ev.action_count; ++i) {
        const auto act = ev.actions[i];
        switch (act) {
        case watch::hw::PortalAction::ResetConfig:
            apply_timezone(s_config.timezone);
            read_clock(&s_state);
            sync_config_into_state();
            sync_feedback_config();
            if (!watch::timer_session_active(s_timer)) {
                watch::timer_init(&s_timer, s_config.timer_preset_idx);
            }
            if (!watch::has_saved_wifi(s_config)) {
                stop_station_radio();
            } else {
                if (s_wifi_sync != WifiSyncState::Off) stop_station_radio();
                s_last_connected_wifi_idx = -1;
                s_force_wifi_sync_now = true;
            }
            watch::log_push("Config reset NVS");
            refresh = true;
            break;
        case watch::hw::PortalAction::ApplyConfig:
            apply_timezone(s_config.timezone);
            read_clock(&s_state);
            sync_config_into_state();
            if (!watch::timer_session_active(s_timer)) {
                watch::timer_init(&s_timer, s_config.timer_preset_idx);
            }
            if (ev.feedback_changed) {
                sync_feedback_config();
            }
            if (ev.ssid_cleared || !watch::has_saved_wifi(s_config)) {
                s_last_connected_wifi_idx = -1;
                stop_station_radio();
            } else if (ev.network_changed) {
                if (s_wifi_sync != WifiSyncState::Off) stop_station_radio();
                s_last_connected_wifi_idx = -1;
                s_force_wifi_sync_now = true;
            }
            refresh = true;
            break;
        case watch::hw::PortalAction::EraseCoredump:
            s_state.coredump_present = false;
            s_boot_health.coredump_present = false;
            s_boot_health.coredump_summary[0] = '\0';
            watch::log_push("Coredump erased");
            refresh = true;
            break;
        case watch::hw::PortalAction::PortalOn:
            cancel_wifi_scan_if_running();
            watch::hw::start_portal(true);
            refresh = true;
            break;
        case watch::hw::PortalAction::PortalOff:
            watch::hw::stop_portal();
            reconcile_wifi_after_portal_close(now);
            refresh = true;
            break;
        case watch::hw::PortalAction::TestBeep:
            watch::hw::trigger_tone(3800, 90);
            mark_user_activity(now);
            break;
        case watch::hw::PortalAction::TestHaptic:
            watch::hw::trigger_haptic_pulse(70, 220);
            mark_user_activity(now);
            break;
        case watch::hw::PortalAction::ToggleEl:
            watch::ui::toggle_el_backlight();
            mark_user_activity(now);
            refresh = true;
            break;
        case watch::hw::PortalAction::CycleMode:
            watch::ui::cycle_mode();
            mark_user_activity(now);
            refresh = true;
            break;
        case watch::hw::PortalAction::CycleForecast:
            watch::ui::cycle_forecast_page();
            mark_user_activity(now);
            refresh = true;
            break;
        case watch::hw::PortalAction::ChronoLap:
            record_lap_action();
            mark_user_activity(now);
            refresh = true;
            break;
        case watch::hw::PortalAction::TimerToggle:
            if (s_timer.finished || s_timer.remaining_ms == 0U) {
                watch::timer_init(&s_timer, s_config.timer_preset_idx);
            } else {
                watch::timer_toggle(&s_timer);
            }
            mark_user_activity(now);
            refresh = true;
            break;
        case watch::hw::PortalAction::TimerReset:
            watch::timer_init(&s_timer, s_config.timer_preset_idx);
            mark_user_activity(now);
            refresh = true;
            break;
        case watch::hw::PortalAction::ResetSteps:
            watch::hw::reset_step_count();
            s_state.step_count = 0;
            refresh = true;
            break;
        case watch::hw::PortalAction::SegTest:
            trigger_segment_test(now);
            break;
        case watch::hw::PortalAction::AlarmToggle:
        case watch::hw::PortalAction::AlarmHour:
        case watch::hw::PortalAction::AlarmMin:
            sync_config_into_state();
            mark_user_activity(now);
            refresh = true;
            break;
#if STOPWATCH_BENCH
        case watch::hw::PortalAction::ResetPerf:
            watch::bench::reset();
            mark_user_activity(now);
            break;
        case watch::hw::PortalAction::BenchChronoStart:
            watch::chrono_reset(&s_chrono);
            s_chrono.running = true;
            watch::ui::set_mode(watch::ui::FaceMode::Stopwatch);
            mark_user_activity(now);
            refresh = true;
            break;
        case watch::hw::PortalAction::BenchChronoStop:
            s_chrono.running = false;
            mark_user_activity(now);
            refresh = true;
            break;
        case watch::hw::PortalAction::BenchModeClock:
            watch::ui::set_mode(watch::ui::FaceMode::Clock);
            watch::ui::set_el_backlight(false);
            mark_user_activity(now);
            refresh = true;
            break;
#endif
        }
    }
    if (refresh) {
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
    }
}

void maybe_sleep_on_battery(uint32_t now) {
    if (s_config.sleep_timeout_s == 0U) return;
    if (static_cast<int32_t>(now - s_sleep_retry_after_ms) < 0) return;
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
    s_pending_sleep_alarm = watch::AlarmOccurrence{};
    if (s_config.alarm_enabled && s_state.time_valid) {
        wake_s = watch::alarm_sleep_seconds(
            s_last_utc_epoch, s_config.timezone, s_config, s_alarm_latch,
            &s_pending_sleep_alarm);
        if (s_pending_sleep_alarm.valid && wake_s == 0U) {
            // Scheduled alarm minute is already due now; stay awake to fire.
            return;
        }
    }

    const uint8_t restore_brightness =
        s_state.aod_active ? 28U : s_base_brightness;
    const auto wake =
        watch::hw::enter_battery_light_sleep(restore_brightness, wake_s);
    if (wake == watch::hw::WakeCause::None) return;

    const uint32_t wake_ms = millis();
    s_last_loop_ms = wake_ms;
    s_last_lv_tick_ms = wake_ms;
    s_last_ui_ms = wake_ms;
    s_last_power_poll_ms = wake_ms;
    s_woke_or_rejected_this_loop = true;

    M5.update();
    read_clock(&s_state);
    watch::hw::sample_power_and_memory(&s_state);

    if (wake == watch::hw::WakeCause::Rejected) {
        s_sleep_retry_after_ms = wake_ms + 5000U;
        watch::log_push("Sleep rejected; awake");
        sync_runtime_models_into_state();
        watch::ui::set_state(s_state);
        return;
    }

    if (wake == watch::hw::WakeCause::AlarmTimer) {
        if (watch::complete_timer_wake_alarm(
                s_config, s_pending_sleep_alarm, &s_alarm_latch)) {
            s_state.aod_active = false;
            s_state.alarm_ringing = true;
            mark_user_activity(wake_ms);
            watch::ui::set_mode(watch::ui::FaceMode::Alarm);
            watch::hw::play_alarm_burst(s_config.retro_melody);
            s_last_alarm_burst_ms = wake_ms;
            watch::log_push("Alarm wake!");
        }
    } else if (wake == watch::hw::WakeCause::Button) {
        s_state.aod_active = false;
        mark_user_activity(wake_ms);
        s_consume_btnb_on_wake = M5.BtnB.isPressed();
        watch::log_push("Woke from sleep");
    } else {
        s_sleep_retry_after_ms = wake_ms + 2000U;
        watch::log_push("Woke from sleep");
    }
    sync_runtime_models_into_state();
    watch::ui::set_state(s_state);
}

}  // namespace

void setup() {
    Serial.setRxBufferSize(2048);
    Serial.setTxBufferSize(2048);
    Serial.begin(115200);
    s_boot_ms = millis();
    const esp_reset_reason_t reset_reason = esp_reset_reason();
    s_boot_health = watch::hw::begin_storage(reset_reason);
    watch::hw::load_watch_config(&s_config);
    apply_timezone(s_config.timezone);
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
    // Re-apply TZ after M5.begin() because setSystemTimeFromRtc() temporarily alters TZ.
    apply_timezone(s_config.timezone);
    reconcile_rtc_on_boot(s_config.timezone);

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
    s_woke_or_rejected_this_loop = false;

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

    // Unified daily alarm check (full date+time latch, DST-aware, catches entire scheduled minute).
    watch::AlarmOccurrence fired_occ;
    if (s_state.time_valid &&
        watch::evaluate_awake_alarm(s_last_utc_epoch, s_config.timezone, s_config,
                                    &s_alarm_latch, &fired_occ)) {
        s_state.alarm_ringing = true;
        mark_user_activity(now);
        watch::ui::set_mode(watch::ui::FaceMode::Alarm);
        watch::hw::play_alarm_burst(s_config.retro_melody);
        s_last_alarm_burst_ms = now;
        watch::log_push_fmt("Alarm! %02u:%02u",
                            static_cast<unsigned>(s_config.alarm_hour),
                            static_cast<unsigned>(s_config.alarm_minute));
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

    const uint32_t post_now = millis();
    if (post_now - s_last_diagnostic_ms >= kDiagnosticIntervalMs) {
        s_last_diagnostic_ms = post_now;
        Serial.printf(
            "[casio] up=%lu dram=%uK psram=%uK hwm=%u cpu=%u bat=%u%%(%umV%s) vbus=%umV steps=%lu wifi=%s aod=%s\n",
            static_cast<unsigned long>(post_now),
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
    const bool busy_after =
        busy || s_woke_or_rejected_this_loop || s_state.alarm_ringing ||
        (post_now - s_last_activity_ms < 4000U);
    uint32_t loop_delay_ms = 1U;
    if (!busy_after && !s_chrono.running && !s_timer.running) {
        const uint32_t max_idle_ms = s_state.aod_active ? 20U : 10U;
        loop_delay_ms = (lv_next_ms < max_idle_ms) ? lv_next_ms : max_idle_ms;
        if (loop_delay_ms < 2U) loop_delay_ms = 2U;
    }
    delay(loop_delay_ms);
}

#include <Arduino.h>
#include <HTTPClient.h>
#include <M5Unified.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_bt.h>
#include <esp_bt_main.h>
#include <esp_system.h>
#include <string.h>
#include <time.h>

#include "hw/device_display.h"
#include "open_meteo_root_ca.h"
#include "ui/watch_face.h"
#include "watch_config.h"
#include "watch/watch_state.h"

namespace {

constexpr uint32_t kUiRefreshMs = 250;
constexpr uint32_t kStopwatchUiRefreshMs = 50;
constexpr uint32_t kElBacklightMs = 5000;
constexpr uint32_t kWeatherRefreshMs = 15u * 60u * 1000u;
constexpr uint32_t kWeatherRetryMs = 60u * 1000u;
constexpr uint32_t kWifiRetryMs = 30000;
constexpr uint32_t kDiagnosticIntervalMs = 5000;
constexpr int kMaxWeatherResponseBytes = 16384;

watch::State s_state;
uint32_t s_last_ui_ms = 0;
uint32_t s_last_weather_attempt_ms = 0;
uint32_t s_last_wifi_attempt_ms = 0;
uint32_t s_last_diagnostic_ms = 0;
uint32_t s_last_lv_tick_ms = 0;
uint32_t s_stopwatch_start_ms = 0;
uint32_t s_stopwatch_base_ms = 0;
uint32_t s_el_started_ms = 0;
uint8_t s_base_brightness = 180;
bool s_stopwatch_running = false;
bool s_el_prev_on = false;
bool s_wifi_has_ip = false;
bool s_ntp_requested = false;
bool s_rtc_synced = false;
bool s_weather_attempted = false;
bool s_weather_last_ok = false;

const char * reset_reason_name(esp_reset_reason_t reason) {
    switch (reason) {
    case ESP_RST_UNKNOWN: return "unknown";
    case ESP_RST_POWERON: return "power-on";
    case ESP_RST_EXT: return "external";
    case ESP_RST_SW: return "software";
    case ESP_RST_PANIC: return "panic/exception";
    case ESP_RST_INT_WDT: return "interrupt-watchdog";
    case ESP_RST_TASK_WDT: return "task-watchdog";
    case ESP_RST_WDT: return "watchdog";
    case ESP_RST_DEEPSLEEP: return "deep-sleep";
    case ESP_RST_BROWNOUT: return "brownout";
    default: return "other";
    }
}

bool configured_location() {
    return WATCH_LATITUDE >= -90.0 && WATCH_LATITUDE <= 90.0 &&
           WATCH_LONGITUDE >= -180.0 && WATCH_LONGITUDE <= 180.0;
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
        break;
    case ARDUINO_EVENT_WIFI_STA_GOT_IP:
        s_wifi_has_ip = true;
        Serial.println("[wifi] received an IP address.");
        break;
    case ARDUINO_EVENT_WIFI_STA_DISCONNECTED:
        s_wifi_has_ip = false;
        Serial.printf("[wifi] disconnected; reason=%u\n",
                      static_cast<unsigned>(
                          info.wifi_sta_disconnected.reason));
        break;
    default:
        break;
    }
}

void start_wifi() {
    WiFi.onEvent(log_wifi_event);
    WiFi.mode(WIFI_STA);
    if (strlen(WATCH_WIFI_SSID) == 0) {
        Serial.println("Wi-Fi is offline: set WATCH_WIFI_SSID and password in watch_config.h.");
        return;
    }
    WiFi.begin(WATCH_WIFI_SSID, WATCH_WIFI_PASSWORD);
    s_last_wifi_attempt_ms = millis();
    Serial.println("Connecting to configured Wi-Fi.");
}

void update_network() {
    const uint32_t now = millis();
    if (WiFi.status() == WL_CONNECTED) {
        s_state.wifi_connected = true;
        s_state.wifi_rssi = static_cast<int8_t>(WiFi.RSSI());
        if (!s_ntp_requested) {
            configTzTime(WATCH_TIMEZONE, "pool.ntp.org", "time.cloudflare.com");
            s_ntp_requested = true;
            s_rtc_synced = false;
            Serial.println("Requested network time synchronization.");
        }
    } else {
        s_state.wifi_connected = false;
        s_state.wifi_rssi = 0;
        s_wifi_has_ip = false;
        s_ntp_requested = false;
        if (strlen(WATCH_WIFI_SSID) != 0 &&
            now - s_last_wifi_attempt_ms >= kWifiRetryMs) {
            WiFi.disconnect(false);
            WiFi.begin(WATCH_WIFI_SSID, WATCH_WIFI_PASSWORD);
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
        WATCH_LATITUDE, WATCH_LONGITUDE);
    if (length <= 0 || static_cast<size_t>(length) >= sizeof(url)) {
        Serial.println("Weather URL exceeded its buffer.");
        return false;
    }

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
    return true;
}

void update_battery() {
    const int32_t level = M5.Power.getBatteryLevel();
    s_state.battery_valid = level >= 0;
    if (s_state.battery_valid) {
        s_state.battery_percent = static_cast<uint8_t>(
            level > 100 ? 100 : level);
    }
}

void handle_buttons(uint32_t now) {
    if (M5.BtnA.wasPressed()) {
        watch::ui::cycle_mode();
    }
    if (watch::ui::current_mode() == watch::ui::FaceMode::Stopwatch) {
        if (M5.BtnB.wasHold()) {
            s_stopwatch_running = false;
            s_stopwatch_base_ms = 0;
            s_state.stopwatch_running = false;
            s_state.stopwatch_ms = 0;
            watch::ui::set_state(s_state);
        } else if (M5.BtnB.wasClicked()) {
            if (s_stopwatch_running) {
                s_stopwatch_base_ms += (now - s_stopwatch_start_ms);
                s_stopwatch_running = false;
            } else {
                s_stopwatch_start_ms = now;
                s_stopwatch_running = true;
            }
            s_state.stopwatch_running = s_stopwatch_running;
            s_state.stopwatch_ms = s_stopwatch_base_ms;
            watch::ui::set_state(s_state);
        }
    } else if (M5.BtnB.wasPressed()) {
        watch::ui::cycle_forecast_page();
    }
}

}  // namespace

void setup() {
    Serial.begin(115200);
    const esp_reset_reason_t reset_reason = esp_reset_reason();
    Serial.printf("[boot] reset_reason=%s (%d), previous_exception=%s\n",
                  reset_reason_name(reset_reason),
                  static_cast<int>(reset_reason),
                  reset_reason == ESP_RST_PANIC ? "yes" : "no");
    if (!watch::hw::begin_display()) {
        Serial.println("Display setup failed; stopping before UI startup.");
        while (true) delay(1000);
    }

    watch::ui::create(lv_screen_active());
    s_base_brightness = M5.Display.getBrightness();
    if (s_base_brightness == 0) s_base_brightness = 180;
    s_state.bluetooth_enabled = enable_bluetooth();
    if (!s_state.bluetooth_enabled) {
        Serial.println("BLE radio could not be enabled.");
    }
    start_wifi();
    update_network();
    read_clock(&s_state);
    update_battery();
    watch::ui::set_state(s_state);
    lv_timer_handler();
    s_last_lv_tick_ms = millis();
    Serial.println("CASIO-style watch face ready.");
}

void loop() {
    watch::hw::poll_display();
    const uint32_t now = millis();
    lv_tick_inc(now - s_last_lv_tick_ms);
    s_last_lv_tick_ms = now;
    handle_buttons(now);
    update_network();
    read_clock(&s_state);
    update_battery();

    s_state.stopwatch_running = s_stopwatch_running;
    s_state.stopwatch_ms = s_stopwatch_running
                               ? (s_stopwatch_base_ms + (now - s_stopwatch_start_ms))
                               : s_stopwatch_base_ms;

    const bool el_now = watch::ui::el_backlight_active();
    if (el_now && !s_el_prev_on) {
        s_el_started_ms = now;
        M5.Display.setBrightness(255);
    } else if (el_now && (now - s_el_started_ms >= kElBacklightMs)) {
        watch::ui::set_el_backlight(false);
        M5.Display.setBrightness(s_base_brightness);
    } else if (!el_now && s_el_prev_on) {
        M5.Display.setBrightness(s_base_brightness);
    }
    s_el_prev_on = watch::ui::el_backlight_active();

    const uint32_t refresh_ms =
        (watch::ui::current_mode() == watch::ui::FaceMode::Stopwatch &&
         s_stopwatch_running)
            ? kStopwatchUiRefreshMs
            : kUiRefreshMs;
    if (now - s_last_ui_ms >= refresh_ms) {
        s_last_ui_ms = now;
        watch::ui::set_state(s_state);
    }
    lv_timer_handler();

    const uint32_t weather_interval =
        s_weather_last_ok ? kWeatherRefreshMs : kWeatherRetryMs;
    if (s_state.wifi_connected && s_wifi_has_ip && configured_location() &&
        (!s_weather_attempted ||
         now - s_last_weather_attempt_ms >= weather_interval)) {
        s_weather_last_ok = fetch_weather();
        s_weather_attempted = true;
        s_last_weather_attempt_ms = millis();
        if (s_weather_last_ok) watch::ui::set_state(s_state);
    }
    if (now - s_last_diagnostic_ms >= kDiagnosticIntervalMs) {
        s_last_diagnostic_ms = now;
        Serial.printf(
            "[casio] uptime=%lu panel=%dx%d brightness=%u time=%s wifi=%s ble=%s\n",
            static_cast<unsigned long>(now),
            M5.Display.width(), M5.Display.height(),
            static_cast<unsigned>(M5.Display.getBrightness()),
            s_state.time_valid ? "valid" : "unavailable",
            s_state.wifi_connected ? "on" : "off",
            s_state.bluetooth_enabled ? "on" : "off");
    }
    delay(5);
}

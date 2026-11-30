#include "watch/watch_state.h"

#include <ctype.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include <ArduinoJson.h>

namespace watch {
namespace {

constexpr uint8_t kDaysPerMonth[] = {
    31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31
};

char s_log_ring[kLogRingCapacity][kLogLineBytes] = {};
size_t s_log_head = 0;   // Next slot to write.
size_t s_log_total = 0;  // Count up to kLogRingCapacity.

bool leap_year(int year) {
    return (year % 4 == 0 && year % 100 != 0) || year % 400 == 0;
}

bool is_digit(char ch) {
    return ch >= '0' && ch <= '9';
}

bool parse_iso_hm(JsonVariantConst value, uint8_t * hour_out,
                  uint16_t * minute_out) {
    if (!value.is<const char *>()) return false;
    const char * text = value.as<const char *>();
    if (text == nullptr) return false;
    const size_t length = strlen(text);
    // Require YYYY-MM-DDTHH:MM prefix; optional seconds or timezone suffixes stay valid.
    if (length < 16 ||
        !is_digit(text[0]) || !is_digit(text[1]) ||
        !is_digit(text[2]) || !is_digit(text[3]) ||
        text[4] != '-' ||
        !is_digit(text[5]) || !is_digit(text[6]) ||
        text[7] != '-' ||
        !is_digit(text[8]) || !is_digit(text[9]) ||
        text[10] != 'T' ||
        !is_digit(text[11]) || !is_digit(text[12]) ||
        text[13] != ':' ||
        !is_digit(text[14]) || !is_digit(text[15])) {
        return false;
    }

    const uint16_t hour = static_cast<uint16_t>(
        (text[11] - '0') * 10 + (text[12] - '0'));
    const uint16_t minutes = static_cast<uint16_t>(
        (text[14] - '0') * 10 + (text[15] - '0'));
    if (hour > 23 || minutes > 59) return false;
    if (hour_out != nullptr) *hour_out = static_cast<uint8_t>(hour);
    if (minute_out != nullptr) {
        *minute_out = static_cast<uint16_t>(hour * 60 + minutes);
    }
    return true;
}

void copy_sanitized_upper(const char * src, char * dst, size_t dst_size) {
    if (src == nullptr || dst == nullptr || dst_size == 0) return;
    size_t j = 0;
    for (size_t i = 0; src[i] != '\0' && j + 1 < dst_size; ++i) {
        const unsigned char c = static_cast<unsigned char>(src[i]);
        if (c >= 32 && c < 127) {
            dst[j++] = static_cast<char>(toupper(c));
        }
    }
    dst[j] = '\0';
}

void copy_ascii(const char * src, char * dst, size_t dst_size) {
    if (src == nullptr || dst == nullptr || dst_size == 0) return;
    size_t j = 0;
    for (size_t i = 0; src[i] != '\0' && j + 1 < dst_size; ++i) {
        const unsigned char c = static_cast<unsigned char>(src[i]);
        if (c >= 32 && c < 127) {
            dst[j++] = static_cast<char>(c);
        }
    }
    dst[j] = '\0';
}

}  // namespace

bool valid_date(int year, int month, int day) {
    if (year < 1 || month < 1 || month > 12 || day < 1) return false;
    const int days = kDaysPerMonth[month - 1] +
        ((month == 2 && leap_year(year)) ? 1 : 0);
    return day <= days;
}

bool valid_time(int hour, int minute, int second) {
    return hour >= 0 && hour <= 23 &&
           minute >= 0 && minute <= 59 &&
           second >= 0 && second <= 59;
}

uint8_t weekday_for_date(int year, int month, int day) {
    if (!valid_date(year, month, day)) return 255;
    // Sakamoto's algorithm: 0 is Sunday.
    static const int offsets[] = {0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4};
    year -= month < 3;
    return static_cast<uint8_t>(
        (year + year / 4 - year / 100 + year / 400 +
         offsets[month - 1] + day) % 7);
}

uint8_t moon_phase_eighths(int year, int month, int day) {
    if (!valid_date(year, month, day)) return 0;
    const int a = (14 - month) / 12;
    const int y = year + 4800 - a;
    const int m = month + 12 * a - 3;
    const int jdn = day + (153 * m + 2) / 5 + 365 * y + y / 4 - y / 100 +
                    y / 400 - 32045;
    constexpr double kNewMoonEpochJdn = 2451550.26;
    constexpr double kSynodicMonth = 29.53058867;
    const double age = fmod((static_cast<double>(jdn) + 0.5) - kNewMoonEpochJdn,
                            kSynodicMonth);
    const double normalized = (age < 0.0 ? age + kSynodicMonth : age) /
                              kSynodicMonth;
    const int phase = static_cast<int>(lround(normalized * 8.0)) & 7;
    return static_cast<uint8_t>(phase);
}

uint8_t display_hour(uint8_t hour, bool use_24_hour) {
    if (use_24_hour) return hour;
    const uint8_t h = static_cast<uint8_t>(hour % 12u);
    return h == 0 ? 12u : h;
}

bool format_clock(const State & state, bool use_24_hour, char * output,
                  size_t output_size) {
    if (output == nullptr || output_size < 6 ||
        !state.time_valid ||
        !valid_time(state.hour, state.minute, state.second)) {
        return false;
    }
    const unsigned hour = display_hour(state.hour, use_24_hour);
    const int written = snprintf(output, output_size, "%02u:%02u",
                                 hour, state.minute);
    return written == 5;
}

bool format_hhmm(uint16_t minute_of_day, char * output, size_t output_size) {
    if (output == nullptr || output_size < 6 || minute_of_day >= 1440) {
        return false;
    }
    const int written = snprintf(output, output_size, "%02u:%02u",
                                 minute_of_day / 60, minute_of_day % 60);
    return written == 5;
}

const char * weekday_name(uint8_t weekday) {
    static const char * const names[] = {
        "SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"
    };
    return weekday < 7 ? names[weekday] : "---";
}

const char * weather_name(uint8_t code) {
    if (code == 0) return "CLEAR";
    if (code == 1) return "MOSTLY CLEAR";
    if (code == 2) return "P/CLOUDY";
    if (code == 3) return "CLOUDY";
    if (code == 45 || code == 48) return "FOG";
    if (code >= 51 && code <= 57) return "DRIZZLE";
    if (code >= 61 && code <= 67) return "RAIN";
    if (code >= 71 && code <= 77) return "SNOW";
    if (code >= 80 && code <= 82) return "SHOWERS";
    if (code == 85 || code == 86) return "SNOW SHOWERS";
    if (code == 95 || code == 96 || code == 99) return "THUNDER";
    return "UNKNOWN";
}

bool parse_open_meteo_json(const char * json, size_t length, Weather * output) {
    if (json == nullptr || length == 0 || output == nullptr) return false;

    JsonDocument document;
    if (deserializeJson(document, json, length)) return false;

    Weather parsed;
    JsonObjectConst current = document["current"].as<JsonObjectConst>();
    if (!current.isNull()) {
        const JsonVariantConst temp = current["temperature_2m"];
        const JsonVariantConst code = current["weather_code"];
        if (temp.is<float>() && code.is<unsigned int>()) {
            const float temperature = temp.as<float>();
            const unsigned int weather_code = code.as<unsigned int>();
            if (isfinite(temperature) && temperature >= -90.0f &&
                temperature <= 70.0f && weather_code <= 99u) {
                parsed.current_valid = true;
                parsed.temperature_c = temperature;
                parsed.weather_code = static_cast<uint8_t>(weather_code);
            }
        }
        const JsonVariantConst hum = current["relative_humidity_2m"];
        if (hum.is<float>()) {
            const float humidity = hum.as<float>();
            if (isfinite(humidity) && humidity >= 0.0f && humidity <= 100.0f) {
                parsed.humidity_valid = true;
                parsed.humidity_percent = static_cast<uint8_t>(lroundf(humidity));
            }
        }
        const JsonVariantConst wind = current["wind_speed_10m"];
        if (wind.is<float>()) {
            const float speed = wind.as<float>();
            if (isfinite(speed) && speed >= 0.0f && speed <= 400.0f) {
                parsed.wind_valid = true;
                parsed.wind_kmh = static_cast<uint16_t>(lroundf(speed));
            }
        }
    }

    JsonObjectConst daily = document["daily"].as<JsonObjectConst>();
    if (!daily.isNull()) {
        JsonArrayConst sunrise = daily["sunrise"].as<JsonArrayConst>();
        JsonArrayConst sunset = daily["sunset"].as<JsonArrayConst>();
        uint16_t sunrise_minute = 0;
        uint16_t sunset_minute = 0;
        if (sunrise.size() > 0 && sunset.size() > 0 &&
            parse_iso_hm(sunrise[0], nullptr, &sunrise_minute) &&
            parse_iso_hm(sunset[0], nullptr, &sunset_minute)) {
            parsed.sun_times_valid = true;
            parsed.sunrise_minute = sunrise_minute;
            parsed.sunset_minute = sunset_minute;
        }
    }

    JsonObjectConst hourly = document["hourly"].as<JsonObjectConst>();
    if (!hourly.isNull()) {
        JsonArrayConst h_time = hourly["time"].as<JsonArrayConst>();
        JsonArrayConst h_temp = hourly["temperature_2m"].as<JsonArrayConst>();
        JsonArrayConst h_code = hourly["weather_code"].as<JsonArrayConst>();
        JsonArrayConst h_prob =
            hourly["precipitation_probability"].as<JsonArrayConst>();
        if (h_prob.size() > 0 && h_prob[0].is<float>()) {
            const float p0 = h_prob[0].as<float>();
            if (isfinite(p0) && p0 >= 0.0f && p0 <= 100.0f) {
                parsed.precip_valid = true;
                parsed.precip_prob = static_cast<uint8_t>(lroundf(p0));
            }
        }
        static const size_t kOffsets[3] = {3, 6, 12};
        for (size_t slot = 0; slot < 3; ++slot) {
            const size_t idx = kOffsets[slot];
            if (idx >= h_time.size() || idx >= h_temp.size() ||
                idx >= h_code.size()) {
                continue;
            }
            uint8_t target_hour = 0;
            if (!parse_iso_hm(h_time[idx], &target_hour, nullptr)) continue;
            if (!h_temp[idx].is<float>() || !h_code[idx].is<unsigned int>()) {
                continue;
            }
            const float t = h_temp[idx].as<float>();
            const unsigned int c = h_code[idx].as<unsigned int>();
            if (!isfinite(t) || t < -90.0f || t > 70.0f || c > 99u) {
                continue;
            }
            HourlyForecast & hf = parsed.hourly[slot];
            hf.valid = true;
            hf.temperature_c = t;
            hf.weather_code = static_cast<uint8_t>(c);
            hf.hour = target_hour;
            if (idx < h_prob.size() && h_prob[idx].is<float>()) {
                const float prob = h_prob[idx].as<float>();
                if (isfinite(prob) && prob >= 0.0f && prob <= 100.0f) {
                    hf.precip_prob = static_cast<uint8_t>(lroundf(prob));
                }
            }
        }
    }

    if (!parsed.current_valid && !parsed.sun_times_valid) return false;
    *output = parsed;
    return true;
}

bool chrono_record_lap(ChronoSession * session) {
    if (session == nullptr || !session->running) return false;
    if (session->lap_count < kMaxChronoLaps) {
        session->laps_ms[session->lap_count] = session->elapsed_ms;
        session->view_lap = session->lap_count;
        session->lap_count++;
    } else {
        for (size_t i = 1; i < kMaxChronoLaps; ++i) {
            session->laps_ms[i - 1] = session->laps_ms[i];
        }
        session->laps_ms[kMaxChronoLaps - 1] = session->elapsed_ms;
        session->view_lap = kMaxChronoLaps - 1;
    }
    return true;
}

void chrono_cycle_lap(ChronoSession * session) {
    if (session == nullptr || session->lap_count == 0) return;
    session->view_lap = static_cast<uint8_t>((session->view_lap + 1U) % session->lap_count);
}

void chrono_reset(ChronoSession * session) {
    if (session == nullptr) return;
    session->running = false;
    session->elapsed_ms = 0;
    for (size_t i = 0; i < kMaxChronoLaps; ++i) {
        session->laps_ms[i] = 0;
    }
    session->lap_count = 0;
    session->view_lap = 0;
}

void timer_init(CountdownTimer * timer, uint8_t preset_idx) {
    if (timer == nullptr) return;
    timer->preset_idx = preset_idx < kTimerPresetCount ? preset_idx : 3U;
    timer->running = false;
    timer->finished = false;
    timer->remaining_ms =
        static_cast<uint32_t>(kTimerPresetSeconds[timer->preset_idx]) * 1000U;
}

void timer_cycle_preset(CountdownTimer * timer) {
    if (timer == nullptr) return;
    const uint8_t next = static_cast<uint8_t>((timer->preset_idx + 1U) % kTimerPresetCount);
    timer_init(timer, next);
}

void timer_reset(CountdownTimer * timer) {
    if (timer == nullptr) return;
    timer_init(timer, timer->preset_idx);
}

void timer_toggle(CountdownTimer * timer) {
    if (timer == nullptr) return;
    if (timer->finished || timer->remaining_ms == 0U) {
        timer_reset(timer);
        return;
    }
    timer->running = !timer->running;
}

bool timer_tick(CountdownTimer * timer, uint32_t dt_ms) {
    if (timer == nullptr || !timer->running || timer->finished) return false;
    if (dt_ms >= timer->remaining_ms) {
        timer->remaining_ms = 0;
        timer->running = false;
        timer->finished = true;
        return true;
    }
    timer->remaining_ms -= dt_ms;
    return false;
}

void log_push(const char * line) {
    if (line == nullptr) return;
    char clean[kLogLineBytes];
    size_t j = 0;
    for (size_t i = 0; line[i] != '\0' && j + 1 < sizeof(clean); ++i) {
        const unsigned char c = static_cast<unsigned char>(line[i]);
        clean[j++] = (c >= 32 && c < 127) ? static_cast<char>(c) : ' ';
    }
    clean[j] = '\0';
    memcpy(s_log_ring[s_log_head], clean, sizeof(clean));
    s_log_head = (s_log_head + 1U) % kLogRingCapacity;
    if (s_log_total < kLogRingCapacity) {
        ++s_log_total;
    }
}

void log_push_fmt(const char * fmt, ...) {
    if (fmt == nullptr) return;
    char buf[kLogLineBytes];
    va_list args;
    va_start(args, fmt);
    vsnprintf(buf, sizeof(buf), fmt, args);
    va_end(args);
    log_push(buf);
}

size_t log_count() {
    return s_log_total;
}

const char * log_newest(size_t offset_from_latest) {
    if (offset_from_latest >= s_log_total) return "";
    const size_t idx =
        (s_log_head + kLogRingCapacity - 1U - offset_from_latest) % kLogRingCapacity;
    return s_log_ring[idx];
}

void log_clear() {
    s_log_head = 0;
    s_log_total = 0;
}

void copy_recent_logs_to_state(State * state) {
    if (state == nullptr) return;
    const size_t count = s_log_total < 5U ? s_log_total : 5U;
    state->log_line_count = static_cast<uint8_t>(count);
    for (size_t i = 0; i < 5U; ++i) {
        if (i < count) {
            // Newest-last or newest-first: show most recent 5 oldest->newest so bottom is latest.
            const char * line = log_newest(count - 1U - i);
            snprintf(state->log_lines[i], sizeof(state->log_lines[i]), "%s", line);
        } else {
            state->log_lines[i][0] = '\0';
        }
    }
}

bool parse_watch_config_json(const char * json, size_t length, WatchConfig * config,
                             bool allow_credentials) {
    if (json == nullptr || length == 0 || config == nullptr) return false;
    JsonDocument doc;
    if (deserializeJson(doc, json, length) || !doc.is<JsonObject>()) {
        return false;
    }

    if (doc["city"].is<const char *>()) {
        copy_sanitized_upper(doc["city"].as<const char *>(), config->city, sizeof(config->city));
        if (config->city[0] == '\0') snprintf(config->city, sizeof(config->city), "ZURICH");
    }
    if (doc["lat"].is<double>() || doc["latitude"].is<double>()) {
        const double lat = doc["lat"].is<double>() ? doc["lat"].as<double>()
                                                   : doc["latitude"].as<double>();
        if (isfinite(lat) && ((lat >= -90.0 && lat <= 90.0) || lat == 999.0)) {
            config->latitude = lat;
        }
    }
    if (doc["lon"].is<double>() || doc["longitude"].is<double>()) {
        const double lon = doc["lon"].is<double>() ? doc["lon"].as<double>()
                                                   : doc["longitude"].as<double>();
        if (isfinite(lon) && ((lon >= -180.0 && lon <= 180.0) || lon == 999.0)) {
            config->longitude = lon;
        }
    }
    if (doc["tz"].is<const char *>() || doc["timezone"].is<const char *>()) {
        const char * tz = doc["tz"].is<const char *>() ? doc["tz"].as<const char *>()
                                                       : doc["timezone"].as<const char *>();
        if (tz != nullptr && tz[0] != '\0') {
            copy_ascii(tz, config->timezone, sizeof(config->timezone));
        }
    }
    if (allow_credentials) {
        if (doc["ssid"].is<const char *>() || doc["wifi_ssid"].is<const char *>()) {
            const char * ssid = doc["ssid"].is<const char *>()
                                    ? doc["ssid"].as<const char *>()
                                    : doc["wifi_ssid"].as<const char *>();
            copy_ascii(ssid, config->wifi_ssid, sizeof(config->wifi_ssid));
        }
        const char * pass_key = doc["pass"].is<const char *>() ? "pass"
                              : (doc["password"].is<const char *>() ? "password"
                              : (doc["wifi_password"].is<const char *>() ? "wifi_password" : nullptr));
        if (pass_key != nullptr) {
            const char * pass = doc[pass_key].as<const char *>();
            if (pass != nullptr && pass[0] != '\0') {
                copy_ascii(pass, config->wifi_password, sizeof(config->wifi_password));
            }
        }
    }
    if (doc["haptic"].is<bool>()) config->haptic_enabled = doc["haptic"].as<bool>();
    if (doc["speaker"].is<bool>()) config->speaker_enabled = doc["speaker"].as<bool>();
    if (doc["chime"].is<bool>()) config->hourly_chime = doc["chime"].as<bool>();
    if (doc["tilt_wake"].is<bool>()) config->tilt_wake_enabled = doc["tilt_wake"].as<bool>();
    if (doc["aod_s"].is<unsigned int>()) {
        const unsigned int v = doc["aod_s"].as<unsigned int>();
        config->aod_timeout_s = static_cast<uint16_t>(v > 600U ? 600U : v);
    }
    if (doc["sleep_s"].is<unsigned int>()) {
        const unsigned int v = doc["sleep_s"].as<unsigned int>();
        config->sleep_timeout_s = static_cast<uint16_t>(v > 3600U ? 3600U : v);
    }
    if (doc["timer_preset"].is<unsigned int>()) {
        const unsigned int idx = doc["timer_preset"].as<unsigned int>();
        if (idx < kTimerPresetCount) config->timer_preset_idx = static_cast<uint8_t>(idx);
    }
    if (doc["el_s"].is<unsigned int>()) {
        const unsigned int v = doc["el_s"].as<unsigned int>();
        config->el_backlight_s = static_cast<uint8_t>(v < 2U ? 2U : (v > 30U ? 30U : v));
    }
    if (doc["alarm_en"].is<bool>()) config->alarm_enabled = doc["alarm_en"].as<bool>();
    if (doc["alarm_h"].is<unsigned int>()) {
        const unsigned int h = doc["alarm_h"].as<unsigned int>();
        if (h < 24U) config->alarm_hour = static_cast<uint8_t>(h);
    }
    if (doc["alarm_m"].is<unsigned int>()) {
        const unsigned int m = doc["alarm_m"].as<unsigned int>();
        if (m < 60U) config->alarm_minute = static_cast<uint8_t>(m);
    }
    if (doc["quiet_h"].is<bool>()) config->quiet_hours = doc["quiet_h"].as<bool>();
    if (doc["retro"].is<bool>()) config->retro_melody = doc["retro"].as<bool>();
    return true;
}

bool format_watch_config_json(const WatchConfig & config, bool mask_password,
                              char * out, size_t out_size) {
    if (out == nullptr || out_size < 64) return false;
    JsonDocument doc;
    doc["city"] = config.city;
    doc["lat"] = config.latitude;
    doc["lon"] = config.longitude;
    doc["tz"] = config.timezone;
    doc["ssid"] = config.wifi_ssid;
    if (mask_password) {
        doc["wifi_set"] = (config.wifi_password[0] != '\0');
    } else {
        doc["pass"] = config.wifi_password;
    }
    doc["haptic"] = config.haptic_enabled;
    doc["speaker"] = config.speaker_enabled;
    doc["chime"] = config.hourly_chime;
    doc["tilt_wake"] = config.tilt_wake_enabled;
    doc["aod_s"] = config.aod_timeout_s;
    doc["sleep_s"] = config.sleep_timeout_s;
    doc["timer_preset"] = config.timer_preset_idx;
    doc["el_s"] = config.el_backlight_s;
    doc["alarm_en"] = config.alarm_enabled;
    doc["alarm_h"] = config.alarm_hour;
    doc["alarm_m"] = config.alarm_minute;
    doc["quiet_h"] = config.quiet_hours;
    doc["retro"] = config.retro_melody;

    const size_t needed = measureJson(doc) + 1U;
    if (needed > out_size) return false;
    serializeJson(doc, out, out_size);
    return true;
}

bool chrono_is_bullseye(uint32_t elapsed_ms) {
    return elapsed_ms >= 1000U && ((elapsed_ms / 10U) % 100U) == 0U;
}

uint16_t alarm_minutes_until(uint8_t now_hour, uint8_t now_minute,
                               uint8_t alarm_hour, uint8_t alarm_minute) {
    const uint16_t now_total = static_cast<uint16_t>((now_hour % 24U) * 60U + (now_minute % 60U));
    const uint16_t alm_total = static_cast<uint16_t>((alarm_hour % 24U) * 60U + (alarm_minute % 60U));
    if (alm_total > now_total) {
        return static_cast<uint16_t>(alm_total - now_total);
    }
    return static_cast<uint16_t>(1440U - now_total + alm_total);
}

bool alarm_matches(const State & state, const WatchConfig & cfg) {
    return state.time_valid && cfg.alarm_enabled &&
           state.hour == cfg.alarm_hour && state.minute == cfg.alarm_minute &&
           state.second <= 1U;
}

bool should_chime_at_hour(uint8_t hour, const WatchConfig & cfg) {
    if (!cfg.hourly_chime || !cfg.speaker_enabled) return false;
    if (cfg.quiet_hours && (hour >= 23U || hour < 7U)) return false;
    return true;
}

void alarm_cycle_hour(WatchConfig * cfg) {
    if (cfg == nullptr) return;
    cfg->alarm_hour = static_cast<uint8_t>((cfg->alarm_hour + 1U) % 24U);
    cfg->alarm_enabled = true;
}

void alarm_cycle_minute_step(WatchConfig * cfg, uint8_t step) {
    if (cfg == nullptr || step == 0U) return;
    const uint8_t rounded = static_cast<uint8_t>((cfg->alarm_minute / step) * step);
    cfg->alarm_minute = static_cast<uint8_t>((rounded + step) % 60U);
    cfg->alarm_enabled = true;
}

}  // namespace watch

#include "watch/watch_state.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include <ArduinoJson.h>

namespace watch {
namespace {

constexpr uint8_t kDaysPerMonth[] = {
    31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31
};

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
    // Julian Day Number (Gregorian) referenced to 2000-01-06 18:14 UT new moon.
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

}  // namespace watch

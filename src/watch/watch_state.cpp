#include "watch/watch_state.h"

#include <ctype.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#ifdef ARDUINO
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#endif

#include <ArduinoJson.h>

#include "watch/setup_json.h"

namespace watch {
namespace {

constexpr uint8_t kDaysPerMonth[] = {
    31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31
};

char s_log_ring[kLogRingCapacity][kLogLineBytes] = {};
size_t s_log_head = 0;   // Next slot to write.
size_t s_log_total = 0;  // Count up to kLogRingCapacity.
#ifdef ARDUINO
portMUX_TYPE s_log_mux = portMUX_INITIALIZER_UNLOCKED;

struct LogLock {
    LogLock() { portENTER_CRITICAL(&s_log_mux); }
    ~LogLock() { portEXIT_CRITICAL(&s_log_mux); }
};
#else
struct LogLock {
    LogLock() = default;
    ~LogLock() = default;
};
#endif

bool leap_year(int year) {
    return (year % 4 == 0 && year % 100 != 0) || year % 400 == 0;
}

int days_in_month(int year, int month) {
    if (month < 1 || month > 12) return 0;
    return kDaysPerMonth[month - 1] + ((month == 2 && leap_year(year)) ? 1 : 0);
}

int64_t days_from_civil(int64_t y, unsigned m, unsigned d) {
    y -= m <= 2;
    const int64_t era = (y >= 0 ? y : y - 399) / 400;
    const unsigned yoe = static_cast<unsigned>(y - era * 400);
    const unsigned doy = (153U * (m + (m > 2 ? static_cast<unsigned>(-3) : 9U)) + 2U) / 5U + d - 1U;
    const unsigned doe = yoe * 365U + yoe / 4U - yoe / 100U + doy;
    return era * 146097 + static_cast<int64_t>(doe) - 719468;
}

void civil_from_days(int64_t z, int * year_out, uint8_t * month_out,
                     uint8_t * day_out, uint8_t * wday_out) {
    const int wd = static_cast<int>(((z + 4) % 7 + 7) % 7);
    z += 719468;
    const int64_t era = (z >= 0 ? z : z - 146096) / 146097;
    const unsigned doe = static_cast<unsigned>(z - era * 146097);
    const unsigned yoe = (doe - doe / 1460U + doe / 36524U - doe / 146096U) / 365U;
    int64_t y = static_cast<int64_t>(yoe) + era * 400;
    const unsigned doy = doe - (365U * yoe + yoe / 4U - yoe / 100U);
    const unsigned mp = (5U * doy + 2U) / 153U;
    const unsigned d = doy - (153U * mp + 2U) / 5U + 1U;
    const unsigned m = mp + (mp < 10U ? 3U : static_cast<unsigned>(-9));
    y += (m <= 2U);
    if (year_out != nullptr) *year_out = static_cast<int>(y);
    if (month_out != nullptr) *month_out = static_cast<uint8_t>(m);
    if (day_out != nullptr) *day_out = static_cast<uint8_t>(d);
    if (wday_out != nullptr) *wday_out = static_cast<uint8_t>(wd);
}

enum class TzRuleKind : uint8_t {
    Mwd = 0,
    Julian1 = 1,
    Julian0 = 2,
};

struct PosixTzRule {
    TzRuleKind kind = TzRuleKind::Mwd;
    uint8_t month = 1;
    uint8_t week = 1;
    uint8_t dow = 0;
    uint16_t julian_day = 0;
    int32_t time_s = 2 * 3600;
};

struct PosixTz {
    int32_t std_west_s = 0;
    bool has_dst = false;
    int32_t dst_west_s = 0;
    PosixTzRule start{};
    PosixTzRule end{};
};

bool parse_tz_name(const char ** p) {
    const char * s = *p;
    if (*s == '<') {
        ++s;
        size_t len = 0;
        while (*s != '\0' && *s != '>') {
            const unsigned char c = static_cast<unsigned char>(*s);
            if (!(isalnum(c) || c == '+' || c == '-')) return false;
            ++s;
            ++len;
        }
        if (*s != '>' || len < 3) return false;
        *p = s + 1;
        return true;
    }
    size_t len = 0;
    while (isalpha(static_cast<unsigned char>(*s))) {
        ++s;
        ++len;
    }
    if (len < 3) return false;
    *p = s;
    return true;
}

bool parse_tz_hms(const char ** p, int max_hours, int32_t * out_s) {
    const char * s = *p;
    int sign = 1;
    if (*s == '+') {
        ++s;
    } else if (*s == '-') {
        sign = -1;
        ++s;
    }
    if (!isdigit(static_cast<unsigned char>(*s))) return false;
    int hh = 0;
    int digits = 0;
    while (isdigit(static_cast<unsigned char>(*s)) && digits < 3) {
        hh = hh * 10 + (*s - '0');
        ++s;
        ++digits;
    }
    if (hh > max_hours) return false;
    int mm = 0;
    int ss = 0;
    if (*s == ':') {
        ++s;
        if (!isdigit(static_cast<unsigned char>(*s))) return false;
        while (isdigit(static_cast<unsigned char>(*s))) {
            mm = mm * 10 + (*s - '0');
            ++s;
        }
        if (mm > 59) return false;
        if (*s == ':') {
            ++s;
            if (!isdigit(static_cast<unsigned char>(*s))) return false;
            while (isdigit(static_cast<unsigned char>(*s))) {
                ss = ss * 10 + (*s - '0');
                ++s;
            }
            if (ss > 59) return false;
        }
    }
    *out_s = sign * (hh * 3600 + mm * 60 + ss);
    *p = s;
    return true;
}

bool parse_tz_rule(const char ** p, PosixTzRule * out) {
    const char * s = *p;
    PosixTzRule rule{};
    if (*s == 'M' || *s == 'm') {
        ++s;
        int m = 0, n = 0, d = 0;
        if (!isdigit(static_cast<unsigned char>(*s))) return false;
        while (isdigit(static_cast<unsigned char>(*s))) m = m * 10 + (*s++ - '0');
        if (*s++ != '.' || !isdigit(static_cast<unsigned char>(*s))) return false;
        while (isdigit(static_cast<unsigned char>(*s))) n = n * 10 + (*s++ - '0');
        if (*s++ != '.' || !isdigit(static_cast<unsigned char>(*s))) return false;
        while (isdigit(static_cast<unsigned char>(*s))) d = d * 10 + (*s++ - '0');
        if (m < 1 || m > 12 || n < 1 || n > 5 || d < 0 || d > 6) return false;
        rule.kind = TzRuleKind::Mwd;
        rule.month = static_cast<uint8_t>(m);
        rule.week = static_cast<uint8_t>(n);
        rule.dow = static_cast<uint8_t>(d);
    } else if (*s == 'J') {
        ++s;
        int j = 0;
        if (!isdigit(static_cast<unsigned char>(*s))) return false;
        while (isdigit(static_cast<unsigned char>(*s))) j = j * 10 + (*s++ - '0');
        if (j < 1 || j > 365) return false;
        rule.kind = TzRuleKind::Julian1;
        rule.julian_day = static_cast<uint16_t>(j);
    } else if (isdigit(static_cast<unsigned char>(*s))) {
        int j = 0;
        while (isdigit(static_cast<unsigned char>(*s))) j = j * 10 + (*s++ - '0');
        if (j < 0 || j > 365) return false;
        rule.kind = TzRuleKind::Julian0;
        rule.julian_day = static_cast<uint16_t>(j);
    } else {
        return false;
    }

    rule.time_s = 2 * 3600;
    if (*s == '/') {
        ++s;
        if (!parse_tz_hms(&s, 167, &rule.time_s)) return false;
    }
    *out = rule;
    *p = s;
    return true;
}

bool parse_posix_tz_internal(const char * tz_str, PosixTz * out) {
    if (tz_str == nullptr || tz_str[0] == '\0' || out == nullptr) return false;
    const char * p = tz_str;
    PosixTz tz{};
    if (!parse_tz_name(&p)) return false;
    if (!parse_tz_hms(&p, 24, &tz.std_west_s)) return false;
    if (*p == '\0') {
        *out = tz;
        return true;
    }
    if (!parse_tz_name(&p)) return false;
    tz.has_dst = true;
    if (*p != ',' && *p != '\0') {
        if (!parse_tz_hms(&p, 24, &tz.dst_west_s)) return false;
    } else {
        tz.dst_west_s = tz.std_west_s - 3600;
    }
    if (*p == '\0') {
        // Default US-like fallback if DST name without explicit rules; disallow or use M3.2.0/M11.1.0.
        tz.start = {TzRuleKind::Mwd, 3, 2, 0, 0, 2 * 3600};
        tz.end = {TzRuleKind::Mwd, 11, 1, 0, 0, 2 * 3600};
        *out = tz;
        return true;
    }
    if (*p++ != ',') return false;
    if (!parse_tz_rule(&p, &tz.start)) return false;
    if (*p++ != ',') return false;
    if (!parse_tz_rule(&p, &tz.end)) return false;
    if (*p != '\0') return false;
    *out = tz;
    return true;
}

int64_t rule_utc_epoch(int year, const PosixTzRule & rule, int32_t active_offset_s) {
    int64_t day_idx = 0;
    if (rule.kind == TzRuleKind::Mwd) {
        const int64_t first = days_from_civil(year, rule.month, 1U);
        const int first_wd = static_cast<int>(((first + 4) % 7 + 7) % 7);
        const int delta = (static_cast<int>(rule.dow) - first_wd + 7) % 7;
        int day = 1 + delta + (static_cast<int>(rule.week) - 1) * 7;
        const int dim = days_in_month(year, rule.month);
        if (day > dim) day -= 7;
        day_idx = first + (day - 1);
    } else if (rule.kind == TzRuleKind::Julian1) {
        int doy0 = static_cast<int>(rule.julian_day) - 1;
        if (rule.julian_day > 59 && leap_year(year)) ++doy0;
        day_idx = days_from_civil(year, 1U, 1U) + doy0;
    } else {
        day_idx = days_from_civil(year, 1U, 1U) + static_cast<int>(rule.julian_day);
    }
    return day_idx * 86400LL + static_cast<int64_t>(rule.time_s) -
           static_cast<int64_t>(active_offset_s);
}

bool is_dst_at_utc(int64_t utc_epoch, const PosixTz & tz, int year_hint) {
    if (!tz.has_dst) return false;
    const int32_t std_off = -tz.std_west_s;
    const int32_t dst_off = -tz.dst_west_s;
    const int64_t start_utc = rule_utc_epoch(year_hint, tz.start, std_off);
    const int64_t end_utc = rule_utc_epoch(year_hint, tz.end, dst_off);
    if (start_utc < end_utc) {
        return utc_epoch >= start_utc && utc_epoch < end_utc;
    }
    return utc_epoch < end_utc || utc_epoch >= start_utc;
}

bool is_dst_at_utc(int64_t utc_epoch, const PosixTz & tz) {
    if (!tz.has_dst) return false;
    int y = 1970;
    const int64_t approx_local = utc_epoch - static_cast<int64_t>(tz.std_west_s);
    int64_t days = approx_local / 86400LL;
    if (approx_local < 0 && (approx_local % 86400LL) != 0) --days;
    civil_from_days(days, &y, nullptr, nullptr, nullptr);
    return is_dst_at_utc(utc_epoch, tz, y);
}

bool is_valid_utf8_ssid(const char * s, size_t max_bytes) {
    if (s == nullptr) return false;
    size_t i = 0;
    while (s[i] != '\0') {
        if (i >= max_bytes) return false;
        const uint8_t b0 = static_cast<uint8_t>(s[i]);
        if (b0 < 0x20U || b0 == 0x7FU) return false;
        if (b0 < 0x80U) {
            ++i;
            continue;
        }
        size_t need = 0;
        if (b0 >= 0xC2U && b0 <= 0xDFU) need = 2;
        else if (b0 >= 0xE0U && b0 <= 0xEFU) need = 3;
        else if (b0 >= 0xF0U && b0 <= 0xF4U) need = 4;
        else return false;
        if (i + need > max_bytes) return false;
        for (size_t k = 1; k < need; ++k) {
            const uint8_t bk = static_cast<uint8_t>(s[i + k]);
            if (bk < 0x80U || bk > 0xBFU) return false;
        }
        const uint8_t b1 = static_cast<uint8_t>(s[i + 1]);
        if (b0 == 0xE0U && b1 < 0xA0U) return false;
        if (b0 == 0xEDU && b1 > 0x9FU) return false;
        if (b0 == 0xF0U && b1 < 0x90U) return false;
        if (b0 == 0xF4U && b1 > 0x8FU) return false;
        i += need;
    }
    return true;
}

bool is_valid_wifi_password(const char * s, size_t max_bytes) {
    if (s == nullptr) return false;
    size_t i = 0;
    while (s[i] != '\0') {
        if (i >= max_bytes) return false;
        const uint8_t b = static_cast<uint8_t>(s[i]);
        if (b < 0x20U || b > 0x7EU) return false;
        ++i;
    }
    return true;
}

bool is_valid_ascii_text(const char * s, size_t max_bytes) {
    return is_valid_wifi_password(s, max_bytes);
}

void set_error(char * out, size_t out_size, const char * msg) {
    if (out != nullptr && out_size > 0 && msg != nullptr) {
        snprintf(out, out_size, "%s", msg);
    }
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

MmSsCs split_mm_ss_cs(uint32_t ms) {
    const uint32_t total_cs = ms / 10U;
    const uint32_t total_sec = total_cs / 100U;
    MmSsCs out{};
    out.minutes = static_cast<uint8_t>((total_sec / 60U) % 100U);
    out.seconds = static_cast<uint8_t>(total_sec % 60U);
    out.centiseconds = static_cast<uint8_t>(total_cs % 100U);
    return out;
}

uint8_t aod_battery_bars(bool battery_valid, uint8_t battery_percent) {
    if (!battery_valid) return 0U;
    const uint8_t clamped = battery_percent > 100U ? 100U : battery_percent;
    return static_cast<uint8_t>((static_cast<uint16_t>(clamped) * 20U) / 100U);
}

uint8_t clamp_el_backlight_s(uint32_t seconds) {
    if (seconds < kMinElBacklightS) return kMinElBacklightS;
    if (seconds > kMaxElBacklightS) return kMaxElBacklightS;
    return static_cast<uint8_t>(seconds);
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

bool timer_session_active(const CountdownTimer & timer) {
    const uint8_t idx = timer.preset_idx < kTimerPresetCount ? timer.preset_idx : 3U;
    const uint32_t full_ms = static_cast<uint32_t>(kTimerPresetSeconds[idx]) * 1000U;
    return timer.running || timer.finished || (timer.remaining_ms != full_ms);
}

int64_t utc_ymdhms_to_epoch(int year, int month, int day, int hour, int minute,
                            int second) {
    const int64_t days = days_from_civil(
        year, static_cast<unsigned>(month), static_cast<unsigned>(day));
    return days * 86400LL + static_cast<int64_t>(hour) * 3600LL +
           static_cast<int64_t>(minute) * 60LL + static_cast<int64_t>(second);
}

void epoch_to_utc_ymdhms(int64_t epoch_s, LocalDateTime * out) {
    if (out == nullptr) return;
    int64_t days = epoch_s / 86400LL;
    int64_t rem = epoch_s % 86400LL;
    if (rem < 0) {
        rem += 86400LL;
        --days;
    }
    int y = 1970;
    uint8_t m = 1, d = 1, wd = 4;
    civil_from_days(days, &y, &m, &d, &wd);
    out->year = static_cast<uint16_t>(y);
    out->month = m;
    out->day = d;
    out->weekday = wd;
    out->hour = static_cast<uint8_t>(rem / 3600LL);
    out->minute = static_cast<uint8_t>((rem % 3600LL) / 60LL);
    out->second = static_cast<uint8_t>(rem % 60LL);
    out->is_dst = false;
    out->utc_offset_s = 0;
}

bool validate_posix_tz(const char * tz_str) {
    PosixTz tz{};
    return parse_posix_tz_internal(tz_str, &tz);
}

bool epoch_to_local(int64_t utc_epoch, const char * tz_str, LocalDateTime * out) {
    if (out == nullptr) return false;
    PosixTz tz{};
    if (!parse_posix_tz_internal(tz_str, &tz)) {
        epoch_to_utc_ymdhms(utc_epoch, out);
        return false;
    }
    const bool dst = is_dst_at_utc(utc_epoch, tz);
    const int32_t offset_s = dst ? -tz.dst_west_s : -tz.std_west_s;
    epoch_to_utc_ymdhms(utc_epoch + static_cast<int64_t>(offset_s), out);
    out->is_dst = dst;
    out->utc_offset_s = offset_s;
    return true;
}

int64_t resolve_local_datetime_epoch(int year, int month, int day, uint8_t hour,
                                     uint8_t minute, uint8_t second,
                                     const char * tz_str) {
    const int64_t wall_as_utc = utc_ymdhms_to_epoch(
        year, month, day, static_cast<int>(hour), static_cast<int>(minute),
        static_cast<int>(second));
    PosixTz tz{};
    if (!parse_posix_tz_internal(tz_str, &tz)) {
        return wall_as_utc;
    }
    const int32_t std_off = -tz.std_west_s;
    const int64_t t_std = wall_as_utc - static_cast<int64_t>(std_off);
    if (!tz.has_dst) {
        return t_std;
    }
    const int32_t dst_off = -tz.dst_west_s;
    const int64_t t_dst = wall_as_utc - static_cast<int64_t>(dst_off);
    const bool std_valid = !is_dst_at_utc(t_std, tz);
    const bool dst_valid = is_dst_at_utc(t_dst, tz);
    if (std_valid && dst_valid) {
        // Fall-back repeated local time: pick the first occurrence.
        return (t_dst < t_std) ? t_dst : t_std;
    }
    if (dst_valid) return t_dst;
    if (std_valid) return t_std;

    // Spring-forward gap: use the first valid local instant after the gap.
    return rule_utc_epoch(year, tz.start, std_off);
}

int64_t resolve_local_alarm_epoch(int year, int month, int day, uint8_t hour,
                                  uint8_t minute, const char * tz_str) {
    return resolve_local_datetime_epoch(year, month, day, hour, minute, 0U,
                                        tz_str);
}

int64_t rtc_fields_to_utc_epoch(int year, int month, int day, uint8_t hour,
                                uint8_t minute, uint8_t second, bool rtc_is_utc,
                                const char * tz_str) {
    if (rtc_is_utc) {
        return utc_ymdhms_to_epoch(year, month, day, static_cast<int>(hour),
                                   static_cast<int>(minute),
                                   static_cast<int>(second));
    }
    return resolve_local_datetime_epoch(year, month, day, hour, minute, second,
                                        tz_str);
}

AlarmOccurrence next_alarm_occurrence(int64_t now_utc_epoch, const char * tz_str,
                                      const WatchConfig & cfg,
                                      const AlarmKey & latch) {
    AlarmOccurrence none{};
    if (!cfg.alarm_enabled || cfg.alarm_hour >= 24U || cfg.alarm_minute >= 60U) {
        return none;
    }
    LocalDateTime now_local{};
    epoch_to_local(now_utc_epoch, tz_str, &now_local);
    const int64_t base_day = days_from_civil(
        static_cast<int64_t>(now_local.year), now_local.month, now_local.day);

    for (int offset = 0; offset <= 2; ++offset) {
        int cy = 1970;
        uint8_t cm = 1, cd = 1;
        civil_from_days(base_day + offset, &cy, &cm, &cd, nullptr);
        AlarmKey key{};
        key.valid = true;
        key.year = static_cast<uint16_t>(cy);
        key.month = cm;
        key.day = cd;
        key.hour = cfg.alarm_hour;
        key.minute = cfg.alarm_minute;
        if (latch.valid && latch == key) {
            continue;
        }
        const int64_t target = resolve_local_alarm_epoch(
            cy, cm, cd, cfg.alarm_hour, cfg.alarm_minute, tz_str);
        if (now_utc_epoch < target + 60) {
            AlarmOccurrence occ{};
            occ.valid = true;
            occ.epoch_s = target;
            occ.key = key;
            return occ;
        }
    }
    return none;
}

uint32_t alarm_sleep_seconds(int64_t now_utc_epoch, const char * tz_str,
                             const WatchConfig & cfg, const AlarmKey & latch,
                             AlarmOccurrence * out_occ) {
    const AlarmOccurrence occ =
        next_alarm_occurrence(now_utc_epoch, tz_str, cfg, latch);
    if (out_occ != nullptr) {
        *out_occ = occ;
    }
    if (!occ.valid || occ.epoch_s <= now_utc_epoch) {
        return 0U;
    }
    const int64_t delta = occ.epoch_s - now_utc_epoch;
    if (delta <= 0) return 0U;
    if (delta > 0xFFFFFFFFLL) return 0xFFFFFFFFU;
    return static_cast<uint32_t>(delta);
}

bool evaluate_awake_alarm(int64_t now_utc_epoch, const char * tz_str,
                          const WatchConfig & cfg, AlarmKey * latch,
                          AlarmOccurrence * fired_occ) {
    if (!cfg.alarm_enabled || latch == nullptr) return false;
    const AlarmOccurrence occ =
        next_alarm_occurrence(now_utc_epoch, tz_str, cfg, *latch);
    if (!occ.valid) return false;
    if (now_utc_epoch >= occ.epoch_s && now_utc_epoch < occ.epoch_s + 60) {
        *latch = occ.key;
        if (fired_occ != nullptr) *fired_occ = occ;
        return true;
    }
    return false;
}

bool complete_timer_wake_alarm(const WatchConfig & cfg,
                               const AlarmOccurrence & pending_occ,
                               AlarmKey * latch) {
    if (!cfg.alarm_enabled || !pending_occ.valid || latch == nullptr) {
        return false;
    }
    if (latch->valid && *latch == pending_occ.key) {
        return false;
    }
    *latch = pending_occ.key;
    return true;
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
    LogLock lock;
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
    LogLock lock;
    return s_log_total;
}

const char * log_newest(size_t offset_from_latest) {
    LogLock lock;
    if (offset_from_latest >= s_log_total) return "";
    const size_t idx =
        (s_log_head + kLogRingCapacity - 1U - offset_from_latest) % kLogRingCapacity;
    return s_log_ring[idx];
}

bool log_copy_newest(size_t offset_from_latest, char * out, size_t out_size) {
    if (out == nullptr || out_size == 0) return false;
    LogLock lock;
    if (offset_from_latest >= s_log_total) {
        out[0] = '\0';
        return false;
    }
    const size_t idx =
        (s_log_head + kLogRingCapacity - 1U - offset_from_latest) % kLogRingCapacity;
    snprintf(out, out_size, "%s", s_log_ring[idx]);
    return true;
}

size_t log_snapshot_oldest_first(char out[][kLogLineBytes], size_t max_lines) {
    if (out == nullptr || max_lines == 0) return 0;
    LogLock lock;
    const size_t n = s_log_total < max_lines ? s_log_total : max_lines;
    const size_t start_offset = s_log_total - n;
    for (size_t i = 0; i < n; ++i) {
        const size_t off = s_log_total - 1U - (start_offset + i);
        const size_t idx =
            (s_log_head + kLogRingCapacity - 1U - off) % kLogRingCapacity;
        memcpy(out[i], s_log_ring[idx], kLogLineBytes);
    }
    return n;
}

void log_clear() {
    LogLock lock;
    s_log_head = 0;
    s_log_total = 0;
}

void copy_recent_logs_to_state(State * state) {
    if (state == nullptr) return;
    LogLock lock;
    const size_t count = s_log_total < 5U ? s_log_total : 5U;
    state->log_line_count = static_cast<uint8_t>(count);
    for (size_t i = 0; i < 5U; ++i) {
        if (i < count) {
            const size_t off = count - 1U - i;
            const size_t idx =
                (s_log_head + kLogRingCapacity - 1U - off) % kLogRingCapacity;
            snprintf(state->log_lines[i], sizeof(state->log_lines[i]), "%s",
                     s_log_ring[idx]);
        } else {
            state->log_lines[i][0] = '\0';
        }
    }
}

void normalize_wifi_networks(WatchConfig * cfg) {
    if (cfg == nullptr) return;
    if (cfg->wifi_network_count == 0U && cfg->wifi_ssid[0] != '\0') {
        snprintf(cfg->wifi_networks[0].ssid,
                 sizeof(cfg->wifi_networks[0].ssid), "%s", cfg->wifi_ssid);
        snprintf(cfg->wifi_networks[0].password,
                 sizeof(cfg->wifi_networks[0].password), "%s", cfg->wifi_password);
        cfg->wifi_network_count = 1U;
    }

    WifiCredential compacted[kMaxWifiNetworks] = {};
    uint8_t out_count = 0U;
    const uint8_t in_count = cfg->wifi_network_count <= kMaxWifiNetworks
                                 ? cfg->wifi_network_count
                                 : static_cast<uint8_t>(kMaxWifiNetworks);
    for (uint8_t i = 0U; i < in_count; ++i) {
        if (cfg->wifi_networks[i].ssid[0] == '\0') continue;
        bool dup = false;
        for (uint8_t j = 0U; j < out_count; ++j) {
            if (strcmp(compacted[j].ssid, cfg->wifi_networks[i].ssid) == 0) {
                dup = true;
                break;
            }
        }
        if (dup) continue;
        snprintf(compacted[out_count].ssid, sizeof(compacted[out_count].ssid),
                 "%s", cfg->wifi_networks[i].ssid);
        snprintf(compacted[out_count].password,
                 sizeof(compacted[out_count].password), "%s",
                 cfg->wifi_networks[i].password);
        ++out_count;
    }

    for (size_t i = 0; i < kMaxWifiNetworks; ++i) {
        if (i < out_count) {
            cfg->wifi_networks[i] = compacted[i];
        } else {
            memset(&cfg->wifi_networks[i], 0, sizeof(cfg->wifi_networks[i]));
        }
    }
    cfg->wifi_network_count = out_count;
    if (out_count > 0U) {
        snprintf(cfg->wifi_ssid, sizeof(cfg->wifi_ssid), "%s",
                 cfg->wifi_networks[0].ssid);
        snprintf(cfg->wifi_password, sizeof(cfg->wifi_password), "%s",
                 cfg->wifi_networks[0].password);
    } else {
        cfg->wifi_ssid[0] = '\0';
        cfg->wifi_password[0] = '\0';
    }
}

bool has_saved_wifi(const WatchConfig & cfg) {
    return (cfg.wifi_network_count > 0U && cfg.wifi_networks[0].ssid[0] != '\0') ||
           cfg.wifi_ssid[0] != '\0';
}

bool wifi_networks_equal(const WatchConfig & a, const WatchConfig & b) {
    WatchConfig ca = a;
    WatchConfig cb = b;
    normalize_wifi_networks(&ca);
    normalize_wifi_networks(&cb);
    if (ca.wifi_network_count != cb.wifi_network_count) return false;
    for (uint8_t i = 0U; i < ca.wifi_network_count; ++i) {
        if (strcmp(ca.wifi_networks[i].ssid, cb.wifi_networks[i].ssid) != 0 ||
            strcmp(ca.wifi_networks[i].password, cb.wifi_networks[i].password) != 0) {
            return false;
        }
    }
    return true;
}

size_t rank_matching_wifi_networks(const WatchConfig & cfg,
                                   const ScannedNetwork * scanned,
                                   size_t scanned_count,
                                   uint8_t * out_indices,
                                   int8_t * out_rssi,
                                   size_t max_out) {
    if (scanned == nullptr || scanned_count == 0U || max_out == 0U) {
        return 0U;
    }
    WatchConfig clean = cfg;
    normalize_wifi_networks(&clean);
    if (clean.wifi_network_count == 0U) return 0U;

    struct RankedCandidate {
        uint8_t slot = 0U;
        int32_t rssi = -127;
    };
    RankedCandidate matches[kMaxWifiNetworks] = {};
    size_t match_count = 0U;

    for (uint8_t i = 0U; i < clean.wifi_network_count; ++i) {
        bool found = false;
        int32_t best_rssi = -127;
        for (size_t j = 0U; j < scanned_count; ++j) {
            if (scanned[j].ssid[0] == '\0') continue;
            if (strcmp(clean.wifi_networks[i].ssid, scanned[j].ssid) == 0) {
                if (!found || scanned[j].rssi > best_rssi) {
                    best_rssi = scanned[j].rssi;
                    found = true;
                }
            }
        }
        if (found) {
            matches[match_count].slot = i;
            matches[match_count].rssi = best_rssi;
            ++match_count;
        }
    }

    // Insertion sort: strongest RSSI first, tie-break by lower saved slot index.
    for (size_t i = 1U; i < match_count; ++i) {
        const RankedCandidate key = matches[i];
        size_t j = i;
        while (j > 0U &&
               (matches[j - 1U].rssi < key.rssi ||
                (matches[j - 1U].rssi == key.rssi &&
                 matches[j - 1U].slot > key.slot))) {
            matches[j] = matches[j - 1U];
            --j;
        }
        matches[j] = key;
    }

    const size_t n = match_count < max_out ? match_count : max_out;
    for (size_t i = 0U; i < n; ++i) {
        if (out_indices != nullptr) {
            out_indices[i] = matches[i].slot;
        }
        if (out_rssi != nullptr) {
            int32_t r = matches[i].rssi;
            if (r < -127) r = -127;
            if (r > 0) r = 0;
            out_rssi[i] = static_cast<int8_t>(r);
        }
    }
    return n;
}

bool parse_watch_config_json(const char * json, size_t length, WatchConfig * config,
                             bool allow_credentials, char * error_out,
                             size_t error_out_size) {
    if (json == nullptr || length == 0 || config == nullptr) {
        set_error(error_out, error_out_size, "empty_payload");
        return false;
    }
    JsonDocument doc;
    if (!parse_setup_json(json, length, doc)) {
        set_error(error_out, error_out_size, "invalid_json");
        return false;
    }

    JsonObjectConst obj = doc.as<JsonObjectConst>();
    WatchConfig candidate = *config;
    normalize_wifi_networks(&candidate);
    const WatchConfig prev_norm = candidate;

    if (obj.containsKey("city")) {
        if (!obj["city"].is<const char *>()) {
            set_error(error_out, error_out_size, "invalid_city");
            return false;
        }
        copy_sanitized_upper(obj["city"].as<const char *>(),
                             candidate.city, sizeof(candidate.city));
        if (candidate.city[0] == '\0') {
            snprintf(candidate.city, sizeof(candidate.city), "ZURICH");
        }
    }

    if (obj.containsKey("lat") || obj.containsKey("latitude")) {
        const JsonVariantConst v =
            obj.containsKey("lat") ? obj["lat"] : obj["latitude"];
        if (!v.is<double>()) {
            set_error(error_out, error_out_size, "invalid_lat");
            return false;
        }
        const double lat = v.as<double>();
        if (!isfinite(lat) || !((lat >= -90.0 && lat <= 90.0) || lat == 999.0)) {
            set_error(error_out, error_out_size, "invalid_lat");
            return false;
        }
        candidate.latitude = lat;
    }

    if (obj.containsKey("lon") || obj.containsKey("longitude")) {
        const JsonVariantConst v =
            obj.containsKey("lon") ? obj["lon"] : obj["longitude"];
        if (!v.is<double>()) {
            set_error(error_out, error_out_size, "invalid_lon");
            return false;
        }
        const double lon = v.as<double>();
        if (!isfinite(lon) || !((lon >= -180.0 && lon <= 180.0) || lon == 999.0)) {
            set_error(error_out, error_out_size, "invalid_lon");
            return false;
        }
        candidate.longitude = lon;
    }

    if (obj.containsKey("tz") || obj.containsKey("timezone")) {
        const JsonVariantConst v =
            obj.containsKey("tz") ? obj["tz"] : obj["timezone"];
        if (!v.is<const char *>()) {
            set_error(error_out, error_out_size, "invalid_tz");
            return false;
        }
        const char * tz = v.as<const char *>();
        if (tz == nullptr || tz[0] == '\0' ||
            !is_valid_ascii_text(tz, sizeof(candidate.timezone) - 1U) ||
            !validate_posix_tz(tz)) {
            set_error(error_out, error_out_size, "invalid_tz");
            return false;
        }
        snprintf(candidate.timezone, sizeof(candidate.timezone), "%s", tz);
    }

    if (allow_credentials) {
        if (obj.containsKey("wifi_networks")) {
            if (!obj["wifi_networks"].is<JsonArrayConst>()) {
                set_error(error_out, error_out_size, "invalid_wifi_networks");
                return false;
            }
            const JsonArrayConst arr = obj["wifi_networks"].as<JsonArrayConst>();
            if (arr.size() > kMaxWifiNetworks) {
                set_error(error_out, error_out_size, "invalid_wifi_networks");
                return false;
            }
            WifiCredential parsed_nets[kMaxWifiNetworks] = {};
            uint8_t parsed_count = 0U;
            for (JsonVariantConst item : arr) {
                if (!item.is<JsonObjectConst>()) {
                    set_error(error_out, error_out_size, "invalid_wifi_networks");
                    return false;
                }
                const JsonObjectConst entry = item.as<JsonObjectConst>();
                if (!entry.containsKey("ssid") || !entry["ssid"].is<const char *>()) {
                    set_error(error_out, error_out_size, "invalid_ssid");
                    return false;
                }
                const char * ssid = entry["ssid"].as<const char *>();
                if (ssid == nullptr || ssid[0] == '\0' ||
                    !is_valid_utf8_ssid(ssid, sizeof(parsed_nets[0].ssid) - 1U)) {
                    set_error(error_out, error_out_size, "invalid_ssid");
                    return false;
                }
                for (uint8_t dup_i = 0U; dup_i < parsed_count; ++dup_i) {
                    if (strcmp(parsed_nets[dup_i].ssid, ssid) == 0) {
                        set_error(error_out, error_out_size, "duplicate_ssid");
                        return false;
                    }
                }
                bool clear_pass = false;
                if (entry.containsKey("clear_pass") || entry.containsKey("wifi_open")) {
                    const JsonVariantConst cv = entry.containsKey("clear_pass")
                                                    ? entry["clear_pass"]
                                                    : entry["wifi_open"];
                    if (!cv.is<bool>()) {
                        set_error(error_out, error_out_size, "invalid_clear_pass");
                        return false;
                    }
                    clear_pass = cv.as<bool>();
                }
                const char * pass_key = entry.containsKey("pass")
                                            ? "pass"
                                            : (entry.containsKey("password") ? "password"
                                                                             : nullptr);
                const char * supplied_pass = "";
                if (pass_key != nullptr) {
                    const JsonVariantConst pv = entry[pass_key];
                    if (!pv.is<const char *>()) {
                        set_error(error_out, error_out_size, "invalid_password");
                        return false;
                    }
                    supplied_pass = pv.as<const char *>();
                    if (!is_valid_wifi_password(
                            supplied_pass, sizeof(parsed_nets[0].password) - 1U)) {
                        set_error(error_out, error_out_size, "invalid_password");
                        return false;
                    }
                }
                if (clear_pass && supplied_pass[0] != '\0') {
                    set_error(error_out, error_out_size, "invalid_password");
                    return false;
                }
                snprintf(parsed_nets[parsed_count].ssid,
                         sizeof(parsed_nets[parsed_count].ssid), "%s", ssid);
                if (clear_pass) {
                    parsed_nets[parsed_count].password[0] = '\0';
                } else if (supplied_pass[0] != '\0') {
                    snprintf(parsed_nets[parsed_count].password,
                             sizeof(parsed_nets[parsed_count].password), "%s",
                             supplied_pass);
                } else {
                    for (uint8_t prev_i = 0U; prev_i < prev_norm.wifi_network_count; ++prev_i) {
                        if (strcmp(prev_norm.wifi_networks[prev_i].ssid, ssid) == 0) {
                            snprintf(parsed_nets[parsed_count].password,
                                     sizeof(parsed_nets[parsed_count].password), "%s",
                                     prev_norm.wifi_networks[prev_i].password);
                            break;
                        }
                    }
                }
                ++parsed_count;
            }
            for (size_t i = 0; i < kMaxWifiNetworks; ++i) {
                candidate.wifi_networks[i] = parsed_nets[i];
            }
            candidate.wifi_network_count = parsed_count;
            candidate.wifi_ssid[0] = '\0';
            candidate.wifi_password[0] = '\0';
            normalize_wifi_networks(&candidate);
        } else {
            const bool has_ssid_key =
                obj.containsKey("ssid") || obj.containsKey("wifi_ssid");
            const bool has_clear_key =
                obj.containsKey("clear_pass") || obj.containsKey("wifi_open");
            const char * pass_key = obj.containsKey("pass") ? "pass"
                                  : (obj.containsKey("password") ? "password"
                                  : (obj.containsKey("wifi_password") ? "wifi_password" : nullptr));
            const bool any_cred_key =
                has_ssid_key || has_clear_key || (pass_key != nullptr);
            bool ssid_changed = false;
            if (has_ssid_key) {
                const JsonVariantConst v =
                    obj.containsKey("ssid") ? obj["ssid"] : obj["wifi_ssid"];
                if (!v.is<const char *>()) {
                    set_error(error_out, error_out_size, "invalid_ssid");
                    return false;
                }
                const char * ssid = v.as<const char *>();
                if (!is_valid_utf8_ssid(ssid, sizeof(candidate.wifi_ssid) - 1U)) {
                    set_error(error_out, error_out_size, "invalid_ssid");
                    return false;
                }
                ssid_changed = (strcmp(candidate.wifi_ssid, ssid) != 0);
                snprintf(candidate.wifi_ssid, sizeof(candidate.wifi_ssid), "%s", ssid);
                if (ssid_changed || candidate.wifi_ssid[0] == '\0') {
                    candidate.wifi_password[0] = '\0';
                }
            }

            bool clear_pass = false;
            if (has_clear_key) {
                const JsonVariantConst v = obj.containsKey("clear_pass")
                                               ? obj["clear_pass"]
                                               : obj["wifi_open"];
                if (!v.is<bool>()) {
                    set_error(error_out, error_out_size, "invalid_clear_pass");
                    return false;
                }
                clear_pass = v.as<bool>();
                if (clear_pass) {
                    candidate.wifi_password[0] = '\0';
                }
            }

            if (pass_key != nullptr) {
                const JsonVariantConst v = obj[pass_key];
                if (!v.is<const char *>()) {
                    set_error(error_out, error_out_size, "invalid_password");
                    return false;
                }
                const char * pass = v.as<const char *>();
                if (!is_valid_wifi_password(pass, sizeof(candidate.wifi_password) - 1U)) {
                    set_error(error_out, error_out_size, "invalid_password");
                    return false;
                }
                if (pass[0] != '\0') {
                    if (candidate.wifi_ssid[0] == '\0') {
                        set_error(error_out, error_out_size, "password_without_ssid");
                        return false;
                    }
                    snprintf(candidate.wifi_password, sizeof(candidate.wifi_password),
                             "%s", pass);
                }
            }

            if (any_cred_key) {
                if (candidate.wifi_ssid[0] == '\0') {
                    memset(candidate.wifi_networks, 0, sizeof(candidate.wifi_networks));
                    candidate.wifi_network_count = 0U;
                    candidate.wifi_password[0] = '\0';
                } else {
                    WifiCredential merged[kMaxWifiNetworks] = {};
                    uint8_t merged_count = 1U;
                    snprintf(merged[0].ssid, sizeof(merged[0].ssid), "%s",
                             candidate.wifi_ssid);
                    snprintf(merged[0].password, sizeof(merged[0].password), "%s",
                             candidate.wifi_password);
                    for (uint8_t prev_i = 1U;
                         prev_i < prev_norm.wifi_network_count && merged_count < kMaxWifiNetworks;
                         ++prev_i) {
                        if (strcmp(prev_norm.wifi_networks[prev_i].ssid,
                                   merged[0].ssid) == 0) {
                            continue;
                        }
                        merged[merged_count++] = prev_norm.wifi_networks[prev_i];
                    }
                    for (size_t i = 0; i < kMaxWifiNetworks; ++i) {
                        candidate.wifi_networks[i] = merged[i];
                    }
                    candidate.wifi_network_count = merged_count;
                    normalize_wifi_networks(&candidate);
                }
            }
        }
    }

    const auto parse_bool = [&](const char * key, bool * dst) -> bool {
        if (!obj.containsKey(key)) return true;
        if (!obj[key].is<bool>()) {
            set_error(error_out, error_out_size, "invalid_bool");
            return false;
        }
        *dst = obj[key].as<bool>();
        return true;
    };
    if (!parse_bool("haptic", &candidate.haptic_enabled) ||
        !parse_bool("speaker", &candidate.speaker_enabled) ||
        !parse_bool("chime", &candidate.hourly_chime) ||
        !parse_bool("tilt_wake", &candidate.tilt_wake_enabled) ||
        !parse_bool("alarm_en", &candidate.alarm_enabled) ||
        !parse_bool("quiet_h", &candidate.quiet_hours) ||
        !parse_bool("retro", &candidate.retro_melody)) {
        return false;
    }

    const auto parse_uint = [&](const char * key, long min_v, long max_v,
                                bool clamp_range, long * out_v) -> bool {
        if (!obj.containsKey(key)) return false;
        const JsonVariantConst v = obj[key];
        if (!v.is<long>()) {
            set_error(error_out, error_out_size, "invalid_number");
            return false;
        }
        long val = v.as<long>();
        if (val < 0) {
            set_error(error_out, error_out_size, "invalid_number");
            return false;
        }
        if (clamp_range) {
            if (val < min_v) val = min_v;
            if (val > max_v) val = max_v;
        } else if (val < min_v || val > max_v) {
            set_error(error_out, error_out_size, "out_of_range");
            return false;
        }
        *out_v = val;
        return true;
    };

    long num = 0;
    if (obj.containsKey("aod_s")) {
        if (!parse_uint("aod_s", 0, 600, true, &num)) return false;
        candidate.aod_timeout_s = static_cast<uint16_t>(num);
    }
    if (obj.containsKey("sleep_s")) {
        if (!parse_uint("sleep_s", 0, 3600, true, &num)) return false;
        candidate.sleep_timeout_s = static_cast<uint16_t>(num);
    }
    if (obj.containsKey("timer_preset")) {
        if (!parse_uint("timer_preset", 0, kTimerPresetCount - 1, false, &num)) {
            return false;
        }
        candidate.timer_preset_idx = static_cast<uint8_t>(num);
    }
    if (obj.containsKey("el_s")) {
        if (!parse_uint("el_s", kMinElBacklightS, kMaxElBacklightS, true, &num)) {
            return false;
        }
        candidate.el_backlight_s = static_cast<uint8_t>(num);
    }
    if (obj.containsKey("alarm_h")) {
        if (!parse_uint("alarm_h", 0, 23, false, &num)) return false;
        candidate.alarm_hour = static_cast<uint8_t>(num);
    }
    if (obj.containsKey("alarm_m")) {
        if (!parse_uint("alarm_m", 0, 59, false, &num)) return false;
        candidate.alarm_minute = static_cast<uint8_t>(num);
    }

    *config = candidate;
    return true;
}

bool format_watch_config_json(const WatchConfig & config, bool mask_password,
                              char * out, size_t out_size) {
    if (out == nullptr || out_size < 64) return false;
    WatchConfig clean = config;
    normalize_wifi_networks(&clean);
    JsonDocument doc;
    doc["city"] = clean.city;
    doc["lat"] = clean.latitude;
    doc["lon"] = clean.longitude;
    doc["tz"] = clean.timezone;
    doc["ssid"] = clean.wifi_ssid;
    if (mask_password) {
        doc["wifi_set"] = (clean.wifi_password[0] != '\0');
    } else {
        doc["pass"] = clean.wifi_password;
    }
    JsonArray nets = doc["wifi_networks"].to<JsonArray>();
    for (uint8_t i = 0U; i < clean.wifi_network_count; ++i) {
        JsonObject item = nets.add<JsonObject>();
        item["ssid"] = clean.wifi_networks[i].ssid;
        if (mask_password) {
            item["has_pass"] = (clean.wifi_networks[i].password[0] != '\0');
        } else {
            item["pass"] = clean.wifi_networks[i].password;
        }
    }
    doc["haptic"] = clean.haptic_enabled;
    doc["speaker"] = clean.speaker_enabled;
    doc["chime"] = clean.hourly_chime;
    doc["tilt_wake"] = clean.tilt_wake_enabled;
    doc["aod_s"] = clean.aod_timeout_s;
    doc["sleep_s"] = clean.sleep_timeout_s;
    doc["timer_preset"] = clean.timer_preset_idx;
    doc["el_s"] = clean.el_backlight_s;
    doc["alarm_en"] = clean.alarm_enabled;
    doc["alarm_h"] = clean.alarm_hour;
    doc["alarm_m"] = clean.alarm_minute;
    doc["quiet_h"] = clean.quiet_hours;
    doc["retro"] = clean.retro_melody;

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
           state.hour == cfg.alarm_hour && state.minute == cfg.alarm_minute;
}

bool should_chime_at_hour(uint8_t hour, const WatchConfig & cfg) {
    if (!cfg.hourly_chime || !cfg.speaker_enabled) return false;
    if (cfg.quiet_hours && (hour >= 23U || hour < 7U)) return false;
    return true;
}

void alarm_cycle_hour(WatchConfig * cfg) {
    if (cfg == nullptr) return;
    cfg->alarm_hour = static_cast<uint8_t>(((cfg->alarm_hour % 24U) + 1U) % 24U);
}

void alarm_cycle_minute_step(WatchConfig * cfg, uint8_t step) {
    if (cfg == nullptr || step == 0U) return;
    const uint32_t cur_total =
        static_cast<uint32_t>(cfg->alarm_hour % 24U) * 60U +
        static_cast<uint32_t>(cfg->alarm_minute % 60U);
    const uint32_t next_total = (cur_total + step) % 1440U;
    cfg->alarm_hour = static_cast<uint8_t>(next_total / 60U);
    cfg->alarm_minute = static_cast<uint8_t>(next_total % 60U);
}

}  // namespace watch

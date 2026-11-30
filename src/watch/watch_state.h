#pragma once

#include <stddef.h>
#include <stdint.h>

namespace watch {

struct HourlyForecast {
    bool valid = false;
    float temperature_c = 0.0f;
    uint8_t weather_code = 255;
    uint8_t precip_prob = 0;
    uint8_t hour = 0;
};

struct Weather {
    bool current_valid = false;
    bool sun_times_valid = false;
    bool humidity_valid = false;
    bool wind_valid = false;
    bool precip_valid = false;
    float temperature_c = 0.0f;
    uint8_t weather_code = 255;
    uint8_t humidity_percent = 0;
    uint16_t wind_kmh = 0;
    uint8_t precip_prob = 0;
    uint16_t sunrise_minute = 0;
    uint16_t sunset_minute = 0;
    HourlyForecast hourly[3];  // +3H, +6H, +12H outlook slots.
};

struct State {
    bool time_valid = false;
    uint8_t hour = 0;
    uint8_t minute = 0;
    uint8_t second = 0;
    uint8_t weekday = 0;  // Sunday is zero.
    uint16_t year = 2026;
    uint8_t month = 1;
    uint8_t day = 1;
    bool wifi_connected = false;
    int8_t wifi_rssi = 0;
    bool bluetooth_enabled = false;
    bool battery_valid = false;
    uint8_t battery_percent = 0;
    bool stopwatch_running = false;
    uint32_t stopwatch_ms = 0;
    Weather weather;
};

bool valid_date(int year, int month, int day);
bool valid_time(int hour, int minute, int second);
uint8_t weekday_for_date(int year, int month, int day);
uint8_t moon_phase_eighths(int year, int month, int day);
uint8_t display_hour(uint8_t hour, bool use_24_hour);
bool format_clock(const State & state, bool use_24_hour, char * output,
                  size_t output_size);
bool format_hhmm(uint16_t minute_of_day, char * output, size_t output_size);
const char * weekday_name(uint8_t weekday);
const char * weather_name(uint8_t weather_code);
bool parse_open_meteo_json(const char * json, size_t length, Weather * output);

}  // namespace watch

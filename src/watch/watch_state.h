#pragma once

#include <stddef.h>
#include <stdint.h>

namespace watch {

static constexpr size_t kMaxChronoLaps = 5;
static constexpr size_t kMaxWifiNetworks = 5;
static constexpr uint8_t kTimerPresetCount = 4;
static constexpr uint16_t kTimerPresetSeconds[kTimerPresetCount] = {60, 180, 300, 1500};
static constexpr uint8_t kMinElBacklightS = 2;
static constexpr uint8_t kMaxElBacklightS = 30;
static constexpr size_t kLogRingCapacity = 24;
static constexpr size_t kLogLineBytes = 64;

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

struct WifiCredential {
    char ssid[33] = "";
    char password[65] = "";
};

struct ScannedNetwork {
    char ssid[33] = "";
    int32_t rssi = -127;
};

struct WatchConfig {
    char city[12] = "ZURICH";
    double latitude = 999.0;
    double longitude = 999.0;
    char timezone[48] = "CET-1CEST,M3.5.0,M10.5.0/3";
    char wifi_ssid[33] = "";
    char wifi_password[65] = "";
    WifiCredential wifi_networks[kMaxWifiNetworks] = {};
    uint8_t wifi_network_count = 0;
    bool haptic_enabled = true;
    bool speaker_enabled = true;
    bool hourly_chime = true;
    bool tilt_wake_enabled = true;
    uint16_t aod_timeout_s = 25;
    uint16_t sleep_timeout_s = 90;
    uint8_t timer_preset_idx = 3;
    uint8_t el_backlight_s = 5;
    bool alarm_enabled = false;
    uint8_t alarm_hour = 7;
    uint8_t alarm_minute = 30;
    bool quiet_hours = true;   // Silence hourly chime 23:00-06:59.
    bool retro_melody = true;  // 8-bit chiptune alarm/timer melody.
};

struct ChronoSession {
    bool running = false;
    uint32_t elapsed_ms = 0;
    uint32_t laps_ms[kMaxChronoLaps] = {};
    uint8_t lap_count = 0;
    uint8_t view_lap = 0;
};

struct CountdownTimer {
    uint8_t preset_idx = 3;
    bool running = false;
    bool finished = false;
    uint32_t remaining_ms = 25u * 60u * 1000u;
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
    char city[12] = "ZURICH";

    bool wifi_connected = false;
    int8_t wifi_rssi = 0;
    char wifi_ssid[33] = "";
    bool bluetooth_enabled = false;
    bool portal_active = false;
    char portal_ip[20] = "";
    char portal_ssid[28] = "";
    char portal_pass[16] = "";
    char portal_key[16] = "";

    bool battery_valid = false;
    uint8_t battery_percent = 0;
    bool battery_charging = false;
    int16_t battery_mv = 0;
    int16_t vbus_mv = 0;

    bool imu_available = false;
    uint32_t step_count = 0;

    bool stopwatch_running = false;
    uint32_t stopwatch_ms = 0;
    uint32_t laps_ms[kMaxChronoLaps] = {};
    uint8_t lap_count = 0;
    uint8_t lap_view = 0;

    bool timer_running = false;
    bool timer_finished = false;
    uint32_t timer_remaining_ms = 25u * 60u * 1000u;
    uint8_t timer_preset_idx = 3;

    bool sound_enabled = true;
    bool haptic_enabled = true;
    bool hourly_chime = true;
    bool tilt_wake_enabled = true;
    bool quiet_hours = true;
    bool retro_melody = true;
    bool aod_active = false;
    bool segment_test_active = false;

    bool alarm_enabled = false;
    uint8_t alarm_hour = 7;
    uint8_t alarm_minute = 30;
    bool alarm_ringing = false;

    bool safe_mode = false;
    bool coredump_present = false;
    uint8_t boot_strikes = 0;
    uint8_t sys_subpage = 0;  // 0=DIAG, 1=LOGS, 2=PORTAL.
    uint16_t free_dram_kb = 0;
    uint16_t free_psram_kb = 0;
    uint16_t stack_hwm_words = 0;
    uint16_t cpu_mhz = 240;

    char log_lines[5][44] = {};
    uint8_t log_line_count = 0;

    Weather weather;
};

struct MmSsCs {
    uint8_t minutes = 0;
    uint8_t seconds = 0;
    uint8_t centiseconds = 0;
};

struct LocalDateTime {
    uint16_t year = 1970;
    uint8_t month = 1;
    uint8_t day = 1;
    uint8_t hour = 0;
    uint8_t minute = 0;
    uint8_t second = 0;
    uint8_t weekday = 4;  // Sunday is zero.
    bool is_dst = false;
    int32_t utc_offset_s = 0;
};

struct AlarmKey {
    bool valid = false;
    uint16_t year = 0;
    uint8_t month = 0;
    uint8_t day = 0;
    uint8_t hour = 0;
    uint8_t minute = 0;

    bool operator==(const AlarmKey & o) const {
        return valid == o.valid && year == o.year && month == o.month &&
               day == o.day && hour == o.hour && minute == o.minute;
    }
    bool operator!=(const AlarmKey & o) const { return !(*this == o); }
};

struct AlarmOccurrence {
    bool valid = false;
    int64_t epoch_s = 0;
    AlarmKey key;
};

bool valid_date(int year, int month, int day);
bool valid_time(int hour, int minute, int second);
uint8_t weekday_for_date(int year, int month, int day);
uint8_t moon_phase_eighths(int year, int month, int day);
uint8_t display_hour(uint8_t hour, bool use_24_hour);
bool format_clock(const State & state, bool use_24_hour, char * output,
                  size_t output_size);
bool format_hhmm(uint16_t minute_of_day, char * output, size_t output_size);
MmSsCs split_mm_ss_cs(uint32_t ms);
uint8_t aod_battery_bars(bool battery_valid, uint8_t battery_percent);
uint8_t clamp_el_backlight_s(uint32_t seconds);
const char * weekday_name(uint8_t weekday);
const char * weather_name(uint8_t weather_code);
bool parse_open_meteo_json(const char * json, size_t length, Weather * output);

bool chrono_record_lap(ChronoSession * session);
void chrono_cycle_lap(ChronoSession * session);
void chrono_reset(ChronoSession * session);
bool chrono_is_bullseye(uint32_t elapsed_ms);

void timer_init(CountdownTimer * timer, uint8_t preset_idx);
void timer_cycle_preset(CountdownTimer * timer);
void timer_reset(CountdownTimer * timer);
void timer_toggle(CountdownTimer * timer);
bool timer_tick(CountdownTimer * timer, uint32_t dt_ms);
bool timer_session_active(const CountdownTimer & timer);

int64_t utc_ymdhms_to_epoch(int year, int month, int day, int hour, int minute,
                            int second);
void epoch_to_utc_ymdhms(int64_t epoch_s, LocalDateTime * out);
bool validate_posix_tz(const char * tz_str);
bool epoch_to_local(int64_t utc_epoch, const char * tz_str, LocalDateTime * out);
int64_t resolve_local_datetime_epoch(int year, int month, int day, uint8_t hour,
                                     uint8_t minute, uint8_t second,
                                     const char * tz_str);
int64_t resolve_local_alarm_epoch(int year, int month, int day, uint8_t hour,
                                  uint8_t minute, const char * tz_str);
int64_t rtc_fields_to_utc_epoch(int year, int month, int day, uint8_t hour,
                                uint8_t minute, uint8_t second, bool rtc_is_utc,
                                const char * tz_str);
AlarmOccurrence next_alarm_occurrence(int64_t now_utc_epoch, const char * tz_str,
                                      const WatchConfig & cfg,
                                      const AlarmKey & latch);
uint32_t alarm_sleep_seconds(int64_t now_utc_epoch, const char * tz_str,
                             const WatchConfig & cfg, const AlarmKey & latch,
                             AlarmOccurrence * out_occ = nullptr);
bool evaluate_awake_alarm(int64_t now_utc_epoch, const char * tz_str,
                          const WatchConfig & cfg, AlarmKey * latch,
                          AlarmOccurrence * fired_occ = nullptr);
bool complete_timer_wake_alarm(const WatchConfig & cfg,
                               const AlarmOccurrence & pending_occ,
                               AlarmKey * latch);

uint16_t alarm_minutes_until(uint8_t now_hour, uint8_t now_minute,
                               uint8_t alarm_hour, uint8_t alarm_minute);
bool alarm_matches(const State & state, const WatchConfig & cfg);
bool should_chime_at_hour(uint8_t hour, const WatchConfig & cfg);
void alarm_cycle_hour(WatchConfig * cfg);
void alarm_cycle_minute_step(WatchConfig * cfg, uint8_t step = 5);

void log_push(const char * line);
void log_push_fmt(const char * fmt, ...);
size_t log_count();
const char * log_newest(size_t offset_from_latest);
bool log_copy_newest(size_t offset_from_latest, char * out, size_t out_size);
size_t log_snapshot_oldest_first(char out[][kLogLineBytes], size_t max_lines);
void log_clear();
void copy_recent_logs_to_state(State * state);

void normalize_wifi_networks(WatchConfig * cfg);
bool has_saved_wifi(const WatchConfig & cfg);
bool wifi_networks_equal(const WatchConfig & a, const WatchConfig & b);
size_t rank_matching_wifi_networks(const WatchConfig & cfg,
                                   const ScannedNetwork * scanned,
                                   size_t scanned_count,
                                   uint8_t * out_indices,
                                   int8_t * out_rssi,
                                   size_t max_out);

bool parse_watch_config_json(const char * json, size_t length, WatchConfig * config,
                             bool allow_credentials = true,
                             char * error_out = nullptr,
                             size_t error_out_size = 0);
bool format_watch_config_json(const WatchConfig & config, bool mask_password,
                              char * out, size_t out_size);

}  // namespace watch

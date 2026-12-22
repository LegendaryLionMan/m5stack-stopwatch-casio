#define SDL_MAIN_HANDLED
#include <SDL.h>

#ifdef _WIN32
#include <direct.h>
#else
#include <sys/stat.h>
#define _mkdir(p) mkdir((p), 0755)
#endif
#include <time.h>

#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <vector>

#include "hw/device_portal.h"
#include "ui/watch_face.h"
#include "watch/setup_json.h"
#include "watch/watch_state.h"

namespace {

volatile bool s_quit = false;
volatile bool s_cycle_mode = false;
volatile bool s_right_btn = false;
volatile bool s_secondary_btn = false;
volatile bool s_reset_btn = false;
volatile bool s_toggle_el = false;
volatile bool s_toggle_aod = false;
volatile bool s_screenshot = false;
lv_display_t * s_display = nullptr;

watch::ChronoSession s_sim_chrono;
watch::CountdownTimer s_sim_timer;
watch::WatchConfig s_sim_cfg;
uint32_t s_last_sim_tick_ms = 0;
uint8_t s_sim_sys_subpage = 0;
bool s_sim_aod = false;

watch::State demo_state() {
    watch::State state;
    const time_t now = time(nullptr);
    const struct tm * local = localtime(&now);
    if (local != nullptr) {
        state.time_valid = true;
        state.hour = static_cast<uint8_t>(local->tm_hour);
        state.minute = static_cast<uint8_t>(local->tm_min);
        state.second = static_cast<uint8_t>(local->tm_sec);
        state.weekday = static_cast<uint8_t>(local->tm_wday);
        state.year = static_cast<uint16_t>(local->tm_year + 1900);
        state.month = static_cast<uint8_t>(local->tm_mon + 1);
        state.day = static_cast<uint8_t>(local->tm_mday);
    }

    // Deterministic Zurich preview state matching hardware telemetry shape.
    snprintf(state.city, sizeof(state.city), "%s", "ZURICH");
    state.wifi_connected = true;
    state.wifi_rssi = -54;
    state.bluetooth_enabled = false;
    state.battery_valid = true;
    state.battery_percent = 92;
    state.battery_mv = 4120;
    state.vbus_mv = 4980;
    state.imu_available = true;
    state.step_count = 1240;
    state.sound_enabled = true;
    state.haptic_enabled = true;
    state.hourly_chime = true;
    state.tilt_wake_enabled = true;
    state.aod_active = s_sim_aod;
    state.sys_subpage = s_sim_sys_subpage;
    state.free_dram_kb = 212;
    state.free_psram_kb = 8048;
    state.stack_hwm_words = 1420;
    state.cpu_mhz = s_sim_aod ? 80 : 240;

    state.weather.current_valid = true;
    state.weather.sun_times_valid = true;
    state.weather.humidity_valid = true;
    state.weather.wind_valid = true;
    state.weather.precip_valid = true;
    state.weather.temperature_c = 4.2f;
    state.weather.weather_code = 2;
    state.weather.humidity_percent = 76;
    state.weather.wind_kmh = 14;
    state.weather.precip_prob = 20;
    state.weather.sunrise_minute = 7 * 60 + 52;
    state.weather.sunset_minute = 16 * 60 + 36;

    state.weather.hourly[0] = {true, 3.1f, 95, 85, 19};  // +3H
    state.weather.hourly[1] = {true, 1.4f, 63, 70, 22};  // +6H
    state.weather.hourly[2] = {true, -0.6f, 73, 55, 4};  // +12H

    state.stopwatch_running = s_sim_chrono.running;
    state.stopwatch_ms = s_sim_chrono.elapsed_ms;
    state.lap_count = s_sim_chrono.lap_count;
    state.lap_view = s_sim_chrono.view_lap;
    for (size_t i = 0; i < watch::kMaxChronoLaps; ++i) {
        state.laps_ms[i] = s_sim_chrono.laps_ms[i];
    }

    state.timer_running = s_sim_timer.running;
    state.timer_finished = s_sim_timer.finished;
    state.timer_remaining_ms = s_sim_timer.remaining_ms;
    state.timer_preset_idx = s_sim_timer.preset_idx;

    state.alarm_enabled = s_sim_cfg.alarm_enabled;
    state.alarm_hour = s_sim_cfg.alarm_hour;
    state.alarm_minute = s_sim_cfg.alarm_minute;
    state.quiet_hours = s_sim_cfg.quiet_hours;
    state.retro_melody = s_sim_cfg.retro_melody;

    watch::copy_recent_logs_to_state(&state);
    return state;
}

watch::State qa_connected_state() {
    watch::State state = demo_state();
    state.time_valid = true;
    state.hour = 15;
    state.minute = 59;
    state.second = 24;
    state.weekday = 0;
    state.year = 2026;
    state.month = 11;
    state.day = 29;
    state.aod_active = false;
    state.stopwatch_running = false;
    state.stopwatch_ms = 0;
    state.lap_count = 0;
    state.lap_view = 0;
    return state;
}

bool save_bmp(const char * path) {
    SDL_Renderer * renderer = static_cast<SDL_Renderer *>(
        lv_sdl_window_get_renderer(s_display));
    if (renderer == nullptr) {
        fprintf(stderr, "No SDL renderer is available for the screenshot.\n");
        return false;
    }
    const int pitch = 468 * 4;
    std::vector<uint8_t> pixels(static_cast<size_t>(468 * 468 * 4));
    if (SDL_RenderReadPixels(renderer, nullptr, SDL_PIXELFORMAT_ARGB8888,
                             pixels.data(), pitch) != 0) {
        fprintf(stderr, "SDL screenshot failed: %s\n", SDL_GetError());
        return false;
    }
    SDL_Surface * surface = SDL_CreateRGBSurfaceWithFormatFrom(
        pixels.data(), 468, 468, 32, pitch, SDL_PIXELFORMAT_ARGB8888);
    if (surface == nullptr) {
        fprintf(stderr, "SDL surface creation failed: %s\n", SDL_GetError());
        return false;
    }
    bool saved = false;
    if (SDL_SaveBMP(surface, path) != 0) {
        fprintf(stderr, "Could not write screenshot %s: %s\n",
                path, SDL_GetError());
    } else {
        printf("Screenshot written to %s\n", path);
        saved = true;
    }
    SDL_FreeSurface(surface);
    return saved;
}

int SDLCALL observe_events(void *, SDL_Event * event) {
    if (event->type == SDL_QUIT) {
        s_quit = true;
    } else if (event->type == SDL_KEYDOWN && event->key.repeat == 0) {
        switch (event->key.keysym.sym) {
            case SDLK_ESCAPE:
                s_quit = true;
                break;
            case SDLK_a:
                s_cycle_mode = true;
                break;
            case SDLK_b:
                s_right_btn = true;
                break;
            case SDLK_s:
                s_secondary_btn = true;
                break;
            case SDLK_r:
                s_reset_btn = true;
                break;
            case SDLK_l:
                s_toggle_el = true;
                break;
            case SDLK_o:
                s_toggle_aod = true;
                break;
            case SDLK_p:
                s_screenshot = true;
                break;
            default:
                break;
        }
    }
    return 1;
}

void render_frame(bool force) {
    static uint8_t s_last_second = 255;
    static uint32_t s_last_fast_cs = 0xFFFFFFFFu;
    const watch::State current = demo_state();
    const bool fast_mode =
        (watch::ui::current_mode() == watch::ui::FaceMode::Stopwatch && s_sim_chrono.running) ||
        (watch::ui::current_mode() == watch::ui::FaceMode::Timer && s_sim_timer.running);
    const uint32_t cur_cs =
        (watch::ui::current_mode() == watch::ui::FaceMode::Timer)
            ? (current.timer_remaining_ms / 25U)
            : (current.stopwatch_ms / 10U);
    if (force || current.second != s_last_second || (fast_mode && cur_cs != s_last_fast_cs)) {
        s_last_second = current.second;
        s_last_fast_cs = cur_cs;
        watch::ui::set_state(current);
    }
    lv_timer_handler();
}

bool check(const char * name, bool condition, unsigned * passed,
           unsigned * failed) {
    printf("[%s] %s\n", condition ? "PASS" : "FAIL", name);
    if (condition) ++*passed;
    else ++*failed;
    return condition;
}

bool run_tests() {
    unsigned passed = 0;
    unsigned failed = 0;
    constexpr char setup_request[] = "{\"cmd\":\"ping\",\"id\":7}\t\r\n";
    JsonDocument request;
    const bool read_object =
        watch::parse_setup_json(setup_request, sizeof(setup_request) - 1, request);
    const auto command = request["cmd"].as<JsonString>();
    const bool matches_request =
        read_object && command == "ping" && request["id"].as<int>() == 7;
    JsonDocument invalid_request;
    const bool rejects_nonobject = !watch::parse_setup_json("[]", 2, invalid_request);
    constexpr char trailing_request[] = "{\"cmd\":\"ping\"}extra";
    JsonDocument trailing_doc;
    const bool rejects_trailing = !watch::parse_setup_json(
        trailing_request, sizeof(trailing_request) - 1, trailing_doc);
    check("reads one setup object with whitespace and rejects arrays or trailing data",
          matches_request && rejects_nonobject && rejects_trailing, &passed, &failed);

    watch::State state;
    state.time_valid = true;
    state.hour = 0;
    state.minute = 7;
    state.second = 9;
    char text[16];

    check("validates leap days and rejects impossible dates",
          watch::valid_date(2024, 2, 29) &&
          !watch::valid_date(2023, 2, 29) &&
          !watch::valid_date(2024, 13, 1),
          &passed, &failed);
    check("maps dates to the correct weekday",
          watch::weekday_for_date(2024, 2, 29) == 4 &&
          strcmp(watch::weekday_name(0), "SUN") == 0 &&
          strcmp(watch::weekday_name(7), "---") == 0,
          &passed, &failed);
    check("validates clock boundaries",
          watch::valid_time(0, 0, 0) && watch::valid_time(23, 59, 59) &&
          !watch::valid_time(24, 0, 0) && !watch::valid_time(12, 60, 0),
          &passed, &failed);

    const bool midnight_24 = watch::format_clock(state, true, text, sizeof(text)) &&
        strcmp(text, "00:07") == 0;
    const bool midnight_12 = watch::format_clock(state, false, text, sizeof(text)) &&
        strcmp(text, "12:07") == 0;
    state.hour = 12;
    const bool noon_12 = watch::format_clock(state, false, text, sizeof(text)) &&
        strcmp(text, "12:07") == 0;
    state.hour = 5;
    const bool morning_12 = watch::format_clock(state, false, text, sizeof(text)) &&
        strcmp(text, "05:07") == 0 &&
        watch::display_hour(0, false) == 12 &&
        watch::display_hour(13, false) == 1 &&
        watch::display_hour(13, true) == 13;
    watch::State invalid_state;
    const bool invalid_clock_rejected =
        !watch::format_clock(invalid_state, true, text, sizeof(text)) &&
        !watch::format_clock(state, true, text, 5);
    check("formats midnight/noon/12h/24h hours and rejects invalid inputs",
          midnight_24 && midnight_12 && noon_12 && morning_12 &&
          invalid_clock_rejected,
          &passed, &failed);
    check("formats sunrise/sunset and rejects invalid minute values",
          watch::format_hhmm(6 * 60 + 12, text, sizeof(text)) &&
          strcmp(text, "06:12") == 0 &&
          !watch::format_hhmm(1440, text, sizeof(text)) &&
          !watch::format_hhmm(0, text, 5),
          &passed, &failed);
    check("maps representative Open-Meteo weather codes",
          strcmp(watch::weather_name(0), "CLEAR") == 0 &&
          strcmp(watch::weather_name(45), "FOG") == 0 &&
          strcmp(watch::weather_name(75), "SNOW") == 0 &&
          strcmp(watch::weather_name(81), "SHOWERS") == 0 &&
          strcmp(watch::weather_name(61), "RAIN") == 0 &&
          strcmp(watch::weather_name(95), "THUNDER") == 0 &&
          strcmp(watch::weather_name(100), "UNKNOWN") == 0,
          &passed, &failed);

    const char valid_json[] =
        "{\"current\":{\"temperature_2m\":18.4,\"weather_code\":2},"
        "\"daily\":{\"sunrise\":[\"2026-11-29T07:12\"],"
        "\"sunset\":[\"2026-11-29T16:48\"]}}";
    watch::Weather weather;
    const bool parsed = watch::parse_open_meteo_json(
        valid_json, sizeof(valid_json) - 1, &weather);
    check("parses current temperature, condition, sunrise and sunset",
          parsed && weather.current_valid && weather.sun_times_valid &&
          weather.temperature_c > 18.3f && weather.temperature_c < 18.5f &&
          weather.weather_code == 2 &&
          weather.sunrise_minute == 7 * 60 + 12 &&
          weather.sunset_minute == 16 * 60 + 48,
          &passed, &failed);

    const char extended_iso_json[] =
        "{\"current\":{\"temperature_2m\":18,\"weather_code\":0},"
        "\"daily\":{\"sunrise\":[\"2026-11-29T06:05:30+01:00\"],"
        "\"sunset\":[\"2026-11-29T18:45:00Z\"]}}";
    const bool extended_parsed = watch::parse_open_meteo_json(
        extended_iso_json, sizeof(extended_iso_json) - 1, &weather);
    check("accepts integer temperatures and extended ISO-8601 sun times",
          extended_parsed && weather.current_valid && weather.sun_times_valid &&
          weather.temperature_c == 18.0f &&
          weather.sunrise_minute == 6 * 60 + 5 &&
          weather.sunset_minute == 18 * 60 + 45,
          &passed, &failed);

    const char partial_json[] =
        "{\"current\":{\"temperature_2m\":-4.0,\"weather_code\":71}}";
    const bool partial = watch::parse_open_meteo_json(
        partial_json, sizeof(partial_json) - 1, &weather);
    check("keeps a valid forecast when the daily sun data is absent",
          partial && weather.current_valid && !weather.sun_times_valid &&
          weather.temperature_c == -4.0f,
          &passed, &failed);

    const char sun_only_json[] =
        "{\"daily\":{\"sunrise\":[\"2026-11-29T07:00\"],"
        "\"sunset\":[\"2026-11-29T17:00\"]}}";
    const bool sun_only = watch::parse_open_meteo_json(
        sun_only_json, sizeof(sun_only_json) - 1, &weather);
    check("keeps valid sun times when current weather is absent",
          sun_only && !weather.current_valid && weather.sun_times_valid &&
          weather.sunrise_minute == 7 * 60 &&
          weather.sunset_minute == 17 * 60,
          &passed, &failed);

    const char invalid_json[] =
        "{\"current\":{\"temperature_2m\":120,\"weather_code\":2}}";
    const char invalid_sun_json[] =
        "{\"daily\":{\"sunrise\":[\"2026-11-29T25:00\"],"
        "\"sunset\":[\"2026-11-29T17:00\"]}}";
    check("rejects malformed or out-of-range weather instead of showing it",
          !watch::parse_open_meteo_json(
              invalid_json, sizeof(invalid_json) - 1, &weather) &&
          !watch::parse_open_meteo_json(
              invalid_sun_json, sizeof(invalid_sun_json) - 1, &weather) &&
          !watch::parse_open_meteo_json("{", 1, &weather),
          &passed, &failed);

    watch::State indicators;
    indicators.wifi_connected = true;
    indicators.wifi_rssi = -54;
    indicators.bluetooth_enabled = true;
    indicators.battery_valid = true;
    indicators.battery_percent = 92;
    check("holds independent Wi-Fi, RSSI, Bluetooth, and battery states",
          indicators.wifi_connected && indicators.wifi_rssi == -54 &&
          indicators.bluetooth_enabled && indicators.battery_valid &&
          indicators.battery_percent == 92,
          &passed, &failed);

    const char hourly_json[] =
        "{\"current\":{\"temperature_2m\":4.2,\"relative_humidity_2m\":76,"
        "\"wind_speed_10m\":14.4,\"weather_code\":2},"
        "\"daily\":{\"sunrise\":[\"2026-11-29T07:52\"],"
        "\"sunset\":[\"2026-11-29T16:36\"]},"
        "\"hourly\":{"
        "\"time\":[\"2026-11-29T16:00\",\"2026-11-29T17:00\",\"2026-11-29T18:00\","
        "\"2026-11-29T19:00\",\"2026-11-29T20:00\",\"2026-11-29T21:00\","
        "\"2026-11-29T22:00\",\"2026-11-29T23:00\",\"2026-11-30T00:00\","
        "\"2026-11-30T01:00\",\"2026-11-30T02:00\",\"2026-11-30T03:00\","
        "\"2026-11-30T04:00\"],"
        "\"temperature_2m\":[4,4,3.5,3.1,2.8,2.0,1.4,1.0,0.5,0.2,0.0,-0.2,-0.6],"
        "\"weather_code\":[2,3,61,95,63,63,63,71,71,71,73,73,73],"
        "\"precipitation_probability\":[20,30,60,85,80,75,70,65,60,55,50,55,55]"
        "}}";
    watch::Weather rich;
    const bool rich_ok = watch::parse_open_meteo_json(
        hourly_json, sizeof(hourly_json) - 1, &rich);
    check("parses humidity, wind speed, and +3H/+6H/+12H hourly forecasts",
          rich_ok && rich.humidity_valid && rich.humidity_percent == 76 &&
          rich.wind_valid && rich.wind_kmh == 14 &&
          rich.precip_valid && rich.precip_prob == 20 &&
          rich.hourly[0].valid && rich.hourly[0].hour == 19 &&
          rich.hourly[0].weather_code == 95 && rich.hourly[0].precip_prob == 85 &&
          rich.hourly[1].valid && rich.hourly[1].hour == 22 &&
          rich.hourly[2].valid && rich.hourly[2].hour == 4,
          &passed, &failed);

    const uint8_t moon0 = watch::moon_phase_eighths(2026, 11, 29);
    const uint8_t moon_next = watch::moon_phase_eighths(2026, 12, 13);
    check("computes bounded lunar phase index in 0..7",
          moon0 < 8 && moon_next < 8 && moon0 != moon_next,
          &passed, &failed);

    watch::ChronoSession cs;
    const bool reject_while_paused = !watch::chrono_record_lap(&cs);
    cs.running = true;
    cs.elapsed_ms = 12340;
    const bool lap1 = watch::chrono_record_lap(&cs);
    cs.elapsed_ms = 24560;
    const bool lap2 = watch::chrono_record_lap(&cs);
    for (int k = 0; k < 6; ++k) {
        cs.elapsed_ms += 1000;
        watch::chrono_record_lap(&cs);
    }
    const bool rolling_ok = (cs.lap_count == watch::kMaxChronoLaps) &&
                            (cs.laps_ms[watch::kMaxChronoLaps - 1] == cs.elapsed_ms) &&
                            (cs.view_lap == watch::kMaxChronoLaps - 1);
    watch::chrono_cycle_lap(&cs);
    const uint8_t wrap_to_zero = cs.view_lap;
    watch::chrono_cycle_lap(&cs);
    const uint8_t step_to_one = cs.view_lap;
    watch::chrono_reset(&cs);
    check("records chrono laps with 5-lap rolling buffer, cycles view, and resets",
          reject_while_paused && lap1 && lap2 && rolling_ok &&
          wrap_to_zero == 0 && step_to_one == 1 &&
          cs.lap_count == 0 && cs.elapsed_ms == 0 && !cs.running,
          &passed, &failed);

    watch::CountdownTimer tm;
    watch::timer_init(&tm, 0);  // 60s
    const uint32_t init_60s = tm.remaining_ms;
    watch::timer_cycle_preset(&tm);  // 180s
    const uint32_t cycled_180s = tm.remaining_ms;
    watch::timer_toggle(&tm);
    const bool mid_done = watch::timer_tick(&tm, 60000);
    const bool end_done = watch::timer_tick(&tm, 120000);
    check("manages timer presets, ticks down cleanly, and fires finished",
          init_60s == 60000 && cycled_180s == 180000 && !mid_done &&
          end_done && tm.finished && !tm.running && tm.remaining_ms == 0,
          &passed, &failed);

    watch::log_clear();
    for (int i = 1; i <= 28; ++i) {
        watch::log_push_fmt("evt-%02d", i);
    }
    watch::State log_state;
    watch::copy_recent_logs_to_state(&log_state);
    check("maintains bounded 24-entry RAM log ring and recent slice",
          watch::log_count() == watch::kLogRingCapacity &&
          strcmp(watch::log_newest(0), "evt-28") == 0 &&
          log_state.log_line_count == 5 &&
          strcmp(log_state.log_lines[4], "evt-28") == 0,
          &passed, &failed);

    watch::WatchConfig cfg;
    snprintf(cfg.wifi_ssid, sizeof(cfg.wifi_ssid), "%s", "KeepNet");
    snprintf(cfg.wifi_password, sizeof(cfg.wifi_password), "%s", "Secret99");
    const char cfg_patch[] =
        "{\"city\":\"geneva\",\"lat\":46.2044,\"lon\":6.1432,"
        "\"haptic\":false,\"chime\":false,\"aod_s\":15,\"el_s\":1,\"timer_preset\":2,"
        "\"ssid\":\"NewNet\",\"pass\":\"\"}";
    char err_msg[96] = {};
    const bool non_cred_ok = watch::parse_watch_config_json(
        cfg_patch, sizeof(cfg_patch) - 1, &cfg, false, err_msg, sizeof(err_msg));
    const bool cred_kept_on_non_cred =
        strcmp(cfg.wifi_ssid, "KeepNet") == 0 &&
        strcmp(cfg.wifi_password, "Secret99") == 0;
    const bool patch_allowed = watch::parse_watch_config_json(
        cfg_patch, sizeof(cfg_patch) - 1, &cfg, true, err_msg, sizeof(err_msg));
    const bool ssid_change_dropped_pass =
        strcmp(cfg.wifi_ssid, "NewNet") == 0 && cfg.wifi_password[0] == '\0' &&
        cfg.el_backlight_s == watch::kMinElBacklightS;
    const char same_ssid_pw[] = "{\"ssid\":\"NewNet\",\"pass\":\"FreshKey1\"}";
    const bool set_new_pw = watch::parse_watch_config_json(
        same_ssid_pw, sizeof(same_ssid_pw) - 1, &cfg, true);
    const char same_ssid_blank[] = "{\"ssid\":\"NewNet\",\"pass\":\"\"}";
    const bool kept_same_pw = watch::parse_watch_config_json(
        same_ssid_blank, sizeof(same_ssid_blank) - 1, &cfg, true) &&
        strcmp(cfg.wifi_password, "FreshKey1") == 0;
    char masked[512];
    const bool masked_ok = watch::format_watch_config_json(cfg, true, masked, sizeof(masked));
    const char clear_pw_json[] = "{\"ssid\":\"NewNet\",\"clear_pass\":true,\"el_s\":99}";
    const bool open_net_ok = watch::parse_watch_config_json(
        clear_pw_json, sizeof(clear_pw_json) - 1, &cfg, true) &&
        cfg.wifi_password[0] == '\0' && cfg.el_backlight_s == watch::kMaxElBacklightS;
    const char utf8_ssid_json[] =
        "{\"ssid\":\"Caf\xC3\xA9 \xE2\x98\x95\",\"pass\":\"\"}";
    const bool utf8_ssid_ok = watch::parse_watch_config_json(
        utf8_ssid_json, sizeof(utf8_ssid_json) - 1, &cfg, true) &&
        strcmp(cfg.wifi_ssid, "Caf\xC3\xA9 \xE2\x98\x95") == 0 &&
        cfg.wifi_password[0] == '\0';
    watch::WatchConfig before_bad = cfg;
    const char bad_utf8_json[] = "{\"ssid\":\"Bad\xFFNet\"}";
    err_msg[0] = '\0';
    const bool bad_utf8_rejected =
        !watch::parse_watch_config_json(bad_utf8_json, sizeof(bad_utf8_json) - 1,
                                        &cfg, true, err_msg, sizeof(err_msg)) &&
        err_msg[0] != '\0' && strcmp(cfg.wifi_ssid, before_bad.wifi_ssid) == 0;
    const char bad_pass_json[] = "{\"ssid\":\"NewNet\",\"pass\":\"bad\\nkey\"}";
    err_msg[0] = '\0';
    const bool bad_pass_rejected =
        !watch::parse_watch_config_json(bad_pass_json, sizeof(bad_pass_json) - 1,
                                        &cfg, true, err_msg, sizeof(err_msg)) &&
        err_msg[0] != '\0' && strcmp(cfg.wifi_ssid, before_bad.wifi_ssid) == 0;
    check("parses WatchConfig JSON safely, supports UTF-8/open SSID, and masks secrets",
          non_cred_ok && cred_kept_on_non_cred && patch_allowed &&
          ssid_change_dropped_pass && set_new_pw && kept_same_pw &&
          strcmp(cfg.city, "GENEVA") == 0 && !cfg.haptic_enabled &&
          !cfg.hourly_chime && cfg.aod_timeout_s == 15 &&
          cfg.timer_preset_idx == 2 &&
          masked_ok && strstr(masked, "FreshKey1") == nullptr &&
          strstr(masked, "\"wifi_set\":true") != nullptr &&
          open_net_ok && utf8_ssid_ok && bad_utf8_rejected && bad_pass_rejected &&
          watch::clamp_el_backlight_s(0) == 2 &&
          watch::clamp_el_backlight_s(30) == 30 &&
          watch::clamp_el_backlight_s(60) == 30,
          &passed, &failed);

    watch::WatchConfig alm_cfg;
    alm_cfg.alarm_enabled = true;
    alm_cfg.alarm_hour = 7;
    alm_cfg.alarm_minute = 30;
    alm_cfg.quiet_hours = true;
    alm_cfg.speaker_enabled = true;
    alm_cfg.hourly_chime = true;
    watch::State alm_state;
    alm_state.time_valid = true;
    alm_state.hour = 23;
    alm_state.minute = 45;
    alm_state.second = 0;
    const uint16_t mins_overnight =
        watch::alarm_minutes_until(23, 45, 7, 30);  // 7h 45m = 465
    const bool chime_quiet_blocked = !watch::should_chime_at_hour(2, alm_cfg);
    const bool chime_day_allowed = watch::should_chime_at_hour(14, alm_cfg);
    alm_state.hour = 7;
    alm_state.minute = 30;
    const bool alm_fires = watch::alarm_matches(alm_state, alm_cfg);
    watch::alarm_cycle_hour(&alm_cfg);
    watch::alarm_cycle_minute_step(&alm_cfg, 5);
    const bool bullseye_ok = watch::chrono_is_bullseye(10000U) &&
                             !watch::chrono_is_bullseye(10050U) &&
                             !watch::chrono_is_bullseye(0U);
    check("computes daily alarm offset, quiet hours, adjustments, and chrono bullseye",
          mins_overnight == 465 && chime_quiet_blocked && chime_day_allowed &&
          alm_fires && alm_cfg.alarm_hour == 8 && alm_cfg.alarm_minute == 35 &&
          bullseye_ok,
          &passed, &failed);

    watch::WatchConfig step_cfg;
    step_cfg.alarm_enabled = false;
    step_cfg.alarm_hour = 7;
    step_cfg.alarm_minute = 55;
    watch::alarm_cycle_minute_step(&step_cfg, 5);
    const bool carry_hour_ok = step_cfg.alarm_hour == 8 && step_cfg.alarm_minute == 0 &&
                               !step_cfg.alarm_enabled;
    step_cfg.alarm_hour = 23;
    step_cfg.alarm_minute = 50;
    step_cfg.alarm_enabled = true;
    watch::alarm_cycle_minute_step(&step_cfg, 15);
    const bool carry_mid_ok = step_cfg.alarm_hour == 0 && step_cfg.alarm_minute == 5 &&
                              step_cfg.alarm_enabled;
    step_cfg.alarm_hour = 7;
    step_cfg.alarm_minute = 32;
    watch::alarm_cycle_minute_step(&step_cfg, 5);
    const bool add_unaligned_ok = step_cfg.alarm_hour == 7 && step_cfg.alarm_minute == 37 &&
                                  step_cfg.alarm_enabled;
    step_cfg.alarm_hour = 23;
    step_cfg.alarm_enabled = false;
    watch::alarm_cycle_hour(&step_cfg);
    const bool hour_preserve_ok = step_cfg.alarm_hour == 0 && !step_cfg.alarm_enabled;
    check("carries alarm minutes across hour/midnight and preserves armed state",
          carry_hour_ok && carry_mid_ok && add_unaligned_ok && hour_preserve_ok,
          &passed, &failed);

    static constexpr const char * kZurichTz = "CET-1CEST,M3.5.0,M10.5.0/3";
    watch::WatchConfig sched_cfg;
    sched_cfg.alarm_enabled = true;
    sched_cfg.alarm_hour = 7;
    sched_cfg.alarm_minute = 30;
    watch::AlarmKey latch;
    watch::AlarmOccurrence occ;
    const int64_t late_min_utc = watch::utc_ymdhms_to_epoch(2026, 1, 15, 6, 30, 45);
    const bool awake_late_fires =
        watch::evaluate_awake_alarm(late_min_utc, kZurichTz, sched_cfg, &latch, &occ);
    const bool awake_same_min_dedup =
        !watch::evaluate_awake_alarm(late_min_utc + 10, kZurichTz, sched_cfg, &latch, nullptr);
    watch::AlarmKey wake_latch;
    watch::AlarmOccurrence pending_occ;
    const int64_t pre_wake_utc = watch::utc_ymdhms_to_epoch(2026, 1, 15, 6, 29, 0);
    const uint32_t wake_s =
        watch::alarm_sleep_seconds(pre_wake_utc, kZurichTz, sched_cfg, wake_latch, &pending_occ);
    const bool timer_wake_latched =
        watch::complete_timer_wake_alarm(sched_cfg, pending_occ, &wake_latch) &&
        !watch::evaluate_awake_alarm(watch::utc_ymdhms_to_epoch(2026, 1, 15, 6, 30, 1),
                                     kZurichTz, sched_cfg, &wake_latch, nullptr);
    // Disable alarm, cross month boundary where Jan 15 (1+15=16) collides with
    // Feb 14 (2+14=16) under naive sum, then re-enable and verify firing.
    sched_cfg.alarm_enabled = false;
    const bool disabled_mid_month_silent = !watch::evaluate_awake_alarm(
        watch::utc_ymdhms_to_epoch(2026, 2, 1, 6, 30, 0),
        kZurichTz, sched_cfg, &latch, nullptr);
    sched_cfg.alarm_enabled = true;
    const bool month_boundary_ok =
        disabled_mid_month_silent &&
        watch::evaluate_awake_alarm(watch::utc_ymdhms_to_epoch(2026, 2, 14, 6, 30, 0),
                                    kZurichTz, sched_cfg, &latch, nullptr) &&
        watch::evaluate_awake_alarm(watch::utc_ymdhms_to_epoch(2026, 2, 15, 6, 30, 0),
                                    kZurichTz, sched_cfg, &latch, nullptr);
    check("unifies awake and sleep alarm latch and avoids month-day collisions",
          awake_late_fires && occ.key.month == 1 && occ.key.day == 15 &&
          awake_same_min_dedup && wake_s == 60 && timer_wake_latched &&
          month_boundary_ok,
          &passed, &failed);

    // Zurich spring-forward: 2026-03-29 02:00 CET -> 03:00 CEST.
    watch::WatchConfig dst_cfg;
    dst_cfg.alarm_enabled = true;
    dst_cfg.alarm_hour = 3;
    dst_cfg.alarm_minute = 30;
    watch::AlarmKey empty_latch;
    watch::AlarmOccurrence dst_occ;
    const int64_t spring_before_utc = watch::utc_ymdhms_to_epoch(2026, 3, 29, 0, 59, 0);  // 01:59 CET
    const uint32_t spring_330_s =
        watch::alarm_sleep_seconds(spring_before_utc, kZurichTz, dst_cfg, empty_latch, &dst_occ);
    dst_cfg.alarm_hour = 2;
    dst_cfg.alarm_minute = 30;
    const uint32_t spring_gap_s =
        watch::alarm_sleep_seconds(spring_before_utc, kZurichTz, dst_cfg, empty_latch, &dst_occ);
    watch::LocalDateTime gap_local;
    watch::epoch_to_local(dst_occ.epoch_s, kZurichTz, &gap_local);

    // Zurich fall-back: 2026-10-25 03:00 CEST -> 02:00 CET.
    dst_cfg.alarm_hour = 3;
    dst_cfg.alarm_minute = 30;
    const int64_t fall_before_utc = watch::utc_ymdhms_to_epoch(2026, 10, 24, 23, 59, 0);  // 01:59 CEST
    const uint32_t fall_330_s =
        watch::alarm_sleep_seconds(fall_before_utc, kZurichTz, dst_cfg, empty_latch, &dst_occ);
    dst_cfg.alarm_hour = 2;
    dst_cfg.alarm_minute = 30;
    watch::AlarmKey fall_latch;
    const uint32_t fall_230_first_s =
        watch::alarm_sleep_seconds(fall_before_utc, kZurichTz, dst_cfg, fall_latch, &dst_occ);
    const bool fall_first_fires = watch::evaluate_awake_alarm(
        watch::utc_ymdhms_to_epoch(2026, 10, 25, 0, 30, 5),  // 02:30:05 CEST
        kZurichTz, dst_cfg, &fall_latch, nullptr);
    const bool fall_second_suppressed = !watch::evaluate_awake_alarm(
        watch::utc_ymdhms_to_epoch(2026, 10, 25, 1, 30, 5),  // 02:30:05 CET
        kZurichTz, dst_cfg, &fall_latch, nullptr);
    check("computes DST-aware Zurich alarm sleep across spring gap and fall-back",
          spring_330_s == 1860 && spring_gap_s == 60 &&
          gap_local.hour == 3 && gap_local.minute == 0 && gap_local.is_dst &&
          fall_330_s == 9060 && fall_230_first_s == 1860 &&
          fall_first_fires && fall_second_suppressed,
          &passed, &failed);

    const int64_t abs_utc = watch::utc_ymdhms_to_epoch(2026, 7, 15, 12, 0, 0);
    watch::LocalDateTime tz_zurich, tz_ny;
    const bool tz_switch_ok =
        watch::epoch_to_local(abs_utc, kZurichTz, &tz_zurich) &&
        watch::epoch_to_local(abs_utc, "EST5EDT,M3.2.0,M11.1.0", &tz_ny) &&
        tz_zurich.hour == 14 && tz_ny.hour == 8 &&
        watch::validate_posix_tz("JST-9") && !watch::validate_posix_tz("BADTZ");
    check("applies timezone immediately offline without mutating UTC instant",
          tz_switch_ok, &passed, &failed);

    // Offline upgrade: legacy RTC stored 07:30:12 local Zurich time (CET +01:00 in Jan).
    const int64_t legacy_winter_utc =
        watch::rtc_fields_to_utc_epoch(2026, 1, 15, 7, 30, 12, false, kZurichTz);
    const int64_t migrated_winter_utc =
        watch::rtc_fields_to_utc_epoch(2026, 1, 15, 6, 30, 12, true, kZurichTz);
    const int64_t legacy_summer_utc =
        watch::rtc_fields_to_utc_epoch(2026, 7, 15, 7, 30, 12, false, kZurichTz);
    watch::LocalDateTime rtc_winter_local, rtc_summer_local;
    watch::epoch_to_local(legacy_winter_utc, kZurichTz, &rtc_winter_local);
    watch::epoch_to_local(legacy_summer_utc, kZurichTz, &rtc_summer_local);
    // Daily 07:30 alarm must match the converted 06:30 UTC instant, not shifted 08:30.
    watch::AlarmKey rtc_latch;
    const bool rtc_alarm_at_0730 = watch::evaluate_awake_alarm(
        watch::utc_ymdhms_to_epoch(2026, 1, 15, 6, 30, 12),
        kZurichTz, sched_cfg, &rtc_latch, nullptr);
    check("preserves clock and alarm across legacy local-RTC upgrade and UTC boot",
          legacy_winter_utc == watch::utc_ymdhms_to_epoch(2026, 1, 15, 6, 30, 12) &&
          migrated_winter_utc == legacy_winter_utc &&
          rtc_winter_local.hour == 7 && rtc_winter_local.minute == 30 &&
          rtc_winter_local.second == 12 &&
          legacy_summer_utc == watch::utc_ymdhms_to_epoch(2026, 7, 15, 5, 30, 12) &&
          rtc_summer_local.hour == 7 && rtc_summer_local.minute == 30 &&
          rtc_alarm_at_0730,
          &passed, &failed);

    watch::CountdownTimer active_timer;
    watch::timer_init(&active_timer, 3);
    const bool fresh_inactive = !watch::timer_session_active(active_timer);
    watch::timer_toggle(&active_timer);
    const bool running_active = watch::timer_session_active(active_timer);
    watch::timer_tick(&active_timer, 1250);
    watch::timer_toggle(&active_timer);  // pause mid-run
    const bool paused_active = watch::timer_session_active(active_timer);
    watch::timer_init(&active_timer, 1);  // changed preset applies cleanly on next session
    const bool preset_applied = active_timer.preset_idx == 1 &&
                                active_timer.remaining_ms == 180000U;
    const watch::MmSsCs t_1458500 = watch::split_mm_ss_cs(1458500U);
    const watch::MmSsCs c_2512340 = watch::split_mm_ss_cs(1512340U);
    watch::hw::PortalEvents q;
    q.enqueue_action(watch::hw::PortalAction::TimerToggle);
    q.enqueue_action(watch::hw::PortalAction::TimerToggle);
    q.enqueue_action(watch::hw::PortalAction::ApplyConfig);
    q.enqueue_action(watch::hw::PortalAction::AlarmMin);
    const bool fifo_ok =
        q.action_count == 4 &&
        q.actions[0] == watch::hw::PortalAction::TimerToggle &&
        q.actions[1] == watch::hw::PortalAction::TimerToggle &&
        q.actions[2] == watch::hw::PortalAction::ApplyConfig &&
        q.actions[3] == watch::hw::PortalAction::AlarmMin;
    const bool aod_bars_ok =
        watch::aod_battery_bars(false, 80) == 0 &&
        watch::aod_battery_bars(true, 0) == 0 &&
        watch::aod_battery_bars(true, 5) == 1 &&
        watch::aod_battery_bars(true, 92) == 18 &&
        watch::aod_battery_bars(true, 100) == 20;
    check("preserves timer state, formats mm:ss.cs & >24m splits, AOD bars, FIFO actions",
          fresh_inactive && running_active && paused_active && preset_applied &&
          t_1458500.minutes == 24 && t_1458500.seconds == 18 && t_1458500.centiseconds == 50 &&
          c_2512340.minutes == 25 && c_2512340.seconds == 12 && c_2512340.centiseconds == 34 &&
          fifo_ok && aod_bars_ok,
          &passed, &failed);

    lv_init();
    lv_display_t * test_disp = lv_display_create(468, 468);
    static uint32_t test_fb[468 * 8];
    lv_display_set_flush_cb(test_disp, [](lv_display_t * d, const lv_area_t *, uint8_t *) {
        lv_display_flush_ready(d);
    });
    lv_display_set_buffers(test_disp, test_fb, nullptr, sizeof(test_fb),
                           LV_DISPLAY_RENDER_MODE_PARTIAL);
    watch::ui::create(lv_screen_active());
    watch::ui::set_mode(watch::ui::FaceMode::Clock);
    watch::State bay_st = demo_state();
    bay_st.year = 2026;
    bay_st.month = 6;
    bay_st.day = 15;
    bay_st.time_valid = true;
    bay_st.weather.sun_times_valid = true;
    bay_st.weather.sunrise_minute = 5u * 60u + 30u;
    bay_st.weather.sunset_minute = 21u * 60u + 15u;
    watch::ui::set_state(bay_st);
    const uint32_t c0 = watch::ui::weather_bay_render_count();
    // Changing outer-unrelated telemetry like humidity/wind/precip must not redraw weather bay.
    bay_st.weather.humidity_percent = 91;
    bay_st.weather.wind_kmh = 44;
    bay_st.weather.precip_prob = 85;
    watch::ui::set_state(bay_st);
    const uint32_t c_after_hwp = watch::ui::weather_bay_render_count();
    // Sunrise/sunset minute change (even with identical hour) must bypass outer cache & redraw.
    bay_st.weather.sunrise_minute = 5u * 60u + 31u;
    watch::ui::set_state(bay_st);
    const uint32_t c_after_sunrise = watch::ui::weather_bay_render_count();
    bay_st.weather.sunset_minute = 21u * 60u + 16u;
    watch::ui::set_state(bay_st);
    const uint32_t c_after_sunset = watch::ui::weather_bay_render_count();
    // time_valid and lunar phase changes must also redraw weather bay.
    bay_st.time_valid = false;
    watch::ui::set_state(bay_st);
    const uint32_t c_after_tv = watch::ui::weather_bay_render_count();
    bay_st.time_valid = true;
    watch::ui::set_state(bay_st);
    const uint32_t c_after_tv2 = watch::ui::weather_bay_render_count();
    bay_st.day = 22;  // distinct lunar phase eighth
    watch::ui::set_state(bay_st);
    const uint32_t c_after_moon = watch::ui::weather_bay_render_count();
    check("invalidates WeatherBay on sunrise/sunset/time_valid/moon and skips humidity/wind/precip",
          c_after_hwp == c0 && c_after_sunrise == c0 + 1 &&
          c_after_sunset == c_after_sunrise + 1 &&
          c_after_tv == c_after_sunset + 1 &&
          c_after_tv2 == c_after_tv + 1 &&
          c_after_moon == c_after_tv2 + 1,
          &passed, &failed);

    // Multi-Wi-Fi storage, per-SSID password retention, masking, legacy compat & RSSI roaming ranker.
    watch::WatchConfig mw;
    const char mw_save[] =
        "{\"wifi_networks\":["
        "{\"ssid\":\"HomeNet\",\"pass\":\"PassHome1\"},"
        "{\"ssid\":\"Caf\xC3\xA9 WiFi\",\"pass\":\"PassCafe2\"},"
        "{\"ssid\":\"OpenGuest\",\"clear_pass\":true}"
        "]}";
    err_msg[0] = '\0';
    const bool mw_parsed = watch::parse_watch_config_json(
        mw_save, sizeof(mw_save) - 1, &mw, true, err_msg, sizeof(err_msg));
    const bool mw_slots_ok =
        mw_parsed && mw.wifi_network_count == 3U &&
        strcmp(mw.wifi_ssid, "HomeNet") == 0 &&
        strcmp(mw.wifi_password, "PassHome1") == 0 &&
        strcmp(mw.wifi_networks[1].ssid, "Caf\xC3\xA9 WiFi") == 0 &&
        strcmp(mw.wifi_networks[1].password, "PassCafe2") == 0 &&
        strcmp(mw.wifi_networks[2].ssid, "OpenGuest") == 0 &&
        mw.wifi_networks[2].password[0] == '\0';
    // Reorder + add new network without pass: existing SSIDs keep own password; new SSID gets none.
    const char mw_reorder[] =
        "{\"wifi_networks\":["
        "{\"ssid\":\"Caf\xC3\xA9 WiFi\"},"
        "{\"ssid\":\"OtherHouse\"},"
        "{\"ssid\":\"HomeNet\"}"
        "]}";
    const bool mw_reorder_ok =
        watch::parse_watch_config_json(mw_reorder, sizeof(mw_reorder) - 1, &mw, true) &&
        mw.wifi_network_count == 3U &&
        strcmp(mw.wifi_networks[0].ssid, "Caf\xC3\xA9 WiFi") == 0 &&
        strcmp(mw.wifi_networks[0].password, "PassCafe2") == 0 &&
        strcmp(mw.wifi_networks[1].ssid, "OtherHouse") == 0 &&
        mw.wifi_networks[1].password[0] == '\0' &&
        strcmp(mw.wifi_networks[2].ssid, "HomeNet") == 0 &&
        strcmp(mw.wifi_networks[2].password, "PassHome1") == 0;
    char mw_masked[1024] = {};
    const bool mw_masked_ok =
        watch::format_watch_config_json(mw, true, mw_masked, sizeof(mw_masked)) &&
        strstr(mw_masked, "PassHome1") == nullptr &&
        strstr(mw_masked, "PassCafe2") == nullptr &&
        strstr(mw_masked, "\"wifi_networks\"") != nullptr &&
        strstr(mw_masked, "\"has_pass\":true") != nullptr &&
        strstr(mw_masked, "\"has_pass\":false") != nullptr;
    // Reject >5 networks, duplicate SSID, empty SSID, clear_pass+pass.
    const char mw_too_many[] =
        "{\"wifi_networks\":[{\"ssid\":\"A\"},{\"ssid\":\"B\"},{\"ssid\":\"C\"},"
        "{\"ssid\":\"D\"},{\"ssid\":\"E\"},{\"ssid\":\"F\"}]}";
    const char mw_dup[] =
        "{\"wifi_networks\":[{\"ssid\":\"A\"},{\"ssid\":\"A\"}]}";
    const char mw_empty_ssid[] =
        "{\"wifi_networks\":[{\"ssid\":\"\"}]}";
    const char mw_conflict_pw[] =
        "{\"wifi_networks\":[{\"ssid\":\"A\",\"clear_pass\":true,\"pass\":\"secret\"}]}";
    const bool mw_reject_ok =
        !watch::parse_watch_config_json(mw_too_many, sizeof(mw_too_many) - 1, &mw, true) &&
        !watch::parse_watch_config_json(mw_dup, sizeof(mw_dup) - 1, &mw, true) &&
        !watch::parse_watch_config_json(mw_empty_ssid, sizeof(mw_empty_ssid) - 1, &mw, true) &&
        !watch::parse_watch_config_json(mw_conflict_pw, sizeof(mw_conflict_pw) - 1, &mw, true) &&
        mw.wifi_network_count == 3U;
    // Ranker: picks strongest RSSI across multi-BSSID mesh APs and tie-breaks by slot order.
    const watch::ScannedNetwork scan_list[] = {
        {"UnknownAP", -30},
        {"HomeNet", -78},
        {"HomeNet", -52},
        {"OtherHouse", -52},
        {"Caf\xC3\xA9 WiFi", -64},
    };
    uint8_t ranked[watch::kMaxWifiNetworks] = {};
    int8_t ranked_rssi[watch::kMaxWifiNetworks] = {};
    const size_t ranked_n = watch::rank_matching_wifi_networks(
        mw, scan_list, sizeof(scan_list) / sizeof(scan_list[0]),
        ranked, ranked_rssi, watch::kMaxWifiNetworks);
    const bool rank_ok =
        ranked_n == 3U &&
        ranked[0] == 1U && ranked_rssi[0] == -52 &&  // OtherHouse (slot 1 beats slot 2 tie)
        ranked[1] == 2U && ranked_rssi[1] == -52 &&  // HomeNet best mesh BSSID -52
        ranked[2] == 0U && ranked_rssi[2] == -64;    // Cafe WiFi
    const watch::ScannedNetwork scan_none[] = {{"Stranger", -40}};
    const bool rank_none_ok =
        watch::rank_matching_wifi_networks(mw, scan_none, 1U, ranked, nullptr, 5U) == 0U;
    // Legacy single-SSID update preserves secondary networks; clearing clears all.
    const char mw_legacy_upd[] = "{\"ssid\":\"NewPrimary\",\"pass\":\"PriKey1\"}";
    const bool mw_legacy_ok =
        watch::parse_watch_config_json(mw_legacy_upd, sizeof(mw_legacy_upd) - 1, &mw, true) &&
        mw.wifi_network_count == 3U &&
        strcmp(mw.wifi_networks[0].ssid, "NewPrimary") == 0 &&
        strcmp(mw.wifi_networks[0].password, "PriKey1") == 0 &&
        strcmp(mw.wifi_networks[1].ssid, "OtherHouse") == 0 &&
        strcmp(mw.wifi_networks[2].ssid, "HomeNet") == 0;
    const char mw_legacy_clear[] = "{\"ssid\":\"\"}";
    const bool mw_clear_ok =
        watch::parse_watch_config_json(mw_legacy_clear, sizeof(mw_legacy_clear) - 1, &mw, true) &&
        mw.wifi_network_count == 0U && !watch::has_saved_wifi(mw);
    // Explicit empty array clears all.
    mw.wifi_network_count = 0U;
    snprintf(mw.wifi_ssid, sizeof(mw.wifi_ssid), "%s", "SeedNet");
    snprintf(mw.wifi_password, sizeof(mw.wifi_password), "%s", "SeedPass");
    const char mw_empty_arr[] = "{\"wifi_networks\":[]}";
    const bool mw_empty_arr_ok =
        watch::parse_watch_config_json(mw_empty_arr, sizeof(mw_empty_arr) - 1, &mw, true) &&
        mw.wifi_network_count == 0U && !watch::has_saved_wifi(mw);
    const bool mw_all_ok =
        mw_slots_ok && mw_reorder_ok && mw_masked_ok && mw_reject_ok &&
        rank_ok && rank_none_ok && mw_legacy_ok && mw_clear_ok && mw_empty_arr_ok;
    if (!mw_all_ok) {
        fprintf(stderr,
                "mw fail: slots=%d reorder=%d masked=%d reject=%d rank=%d rank_none=%d legacy=%d clear=%d empty=%d err=%s\n",
                mw_slots_ok, mw_reorder_ok, mw_masked_ok, mw_reject_ok,
                rank_ok, rank_none_ok, mw_legacy_ok, mw_clear_ok, mw_empty_arr_ok,
                err_msg);
    }
    check("manages up to 5 Wi-Fi credentials, masks exports, ranks RSSI, keeps legacy compat",
          mw_all_ok,
          &passed, &failed);

    printf("Feature tests: %u passed, %u failed.\n", passed, failed);
    return failed == 0;
}

bool setup_display() {
    lv_init();
    s_display = lv_sdl_window_create(468, 468);
    if (s_display == nullptr) return false;
    lv_sdl_window_set_title(s_display, "CASIO F-91W ZURICH - 468x468");
    lv_sdl_mouse_create();
    SDL_AddEventWatch(observe_events, nullptr);
    watch::ui::create(lv_screen_active());
    return true;
}

}  // namespace

int main(int argc, char ** argv) {
    watch::timer_init(&s_sim_timer, 3);
    s_last_sim_tick_ms = SDL_GetTicks();

    const char * screenshot_directory = nullptr;
    for (int i = 1; i < argc; ++i) {
        if (strcmp(argv[i], "--qa-tests") == 0) {
            return run_tests() ? 0 : 1;
        }
        if (strcmp(argv[i], "--qa-shots") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--qa-shots requires an output directory.\n");
                return 2;
            }
            screenshot_directory = argv[++i];
        }
    }

    if (!setup_display()) {
        fprintf(stderr, "Could not create the SDL/LVGL preview window.\n");
        return 1;
    }

    if (screenshot_directory != nullptr) {
        if (_mkdir(screenshot_directory) != 0 && errno != EEXIST) {
            fprintf(stderr, "Could not create screenshot directory %s.\n",
                    screenshot_directory);
            return 1;
        }
        bool ok = true;
        char path[512];
        const auto screenshot = [&path, screenshot_directory](
                                    const char * name) {
            lv_obj_invalidate(lv_screen_active());
            lv_refr_now(s_display);
            SDL_Delay(20);
            lv_timer_handler();
            const int written = snprintf(path, sizeof(path), "%s/%s",
                                         screenshot_directory, name);
            return written > 0 &&
                   static_cast<size_t>(written) < sizeof(path);
        };

        // 01: Connected main Casio Clock face.
        watch::ui::set_mode(watch::ui::FaceMode::Clock);
        watch::ui::set_el_backlight(false);
        watch::ui::set_state(qa_connected_state());
        ok = screenshot("01_connected.bmp") && save_bmp(path) && ok;

        // 02: +3H Forecast storm preview.
        watch::ui::cycle_forecast_page();
        ok = screenshot("02_forecast_3h.bmp") && save_bmp(path) && ok;

        watch::ui::cycle_forecast_page();  // +6H
        watch::ui::cycle_forecast_page();  // +12H
        watch::ui::cycle_forecast_page();  // back to NOW

        // 03: Stopwatch with EL Glow + Laps + 100% Battery.
        watch::ui::set_mode(watch::ui::FaceMode::Stopwatch);
        watch::ui::set_el_backlight(true);
        watch::State stw_state = qa_connected_state();
        stw_state.battery_percent = 100;
        stw_state.stopwatch_running = true;
        stw_state.stopwatch_ms = (1U * 60U + 23U) * 1000U + 450U;
        stw_state.lap_count = 2;
        stw_state.lap_view = 0;
        stw_state.laps_ms[0] = 41120U;
        stw_state.laps_ms[1] = 83450U;
        watch::ui::set_state(stw_state);
        ok = screenshot("03_stopwatch_el.bmp") && save_bmp(path) && ok;

        // 04: Pomodoro Timer running + USB Charging bolt.
        watch::ui::set_el_backlight(false);
        watch::ui::set_mode(watch::ui::FaceMode::Timer);
        watch::State tmr_state = qa_connected_state();
        tmr_state.battery_charging = true;
        tmr_state.battery_percent = 78;
        tmr_state.timer_preset_idx = 3;  // 25M
        tmr_state.timer_running = true;
        tmr_state.timer_remaining_ms = 24U * 60U * 1000U + 18U * 1000U + 500U;
        watch::ui::set_state(tmr_state);
        ok = screenshot("04_timer.bmp") && save_bmp(path) && ok;

        // 05: System Diagnostics page 1/3.
        watch::ui::set_mode(watch::ui::FaceMode::System);
        watch::State sys_state = qa_connected_state();
        sys_state.battery_charging = true;
        sys_state.sys_subpage = 0;
        watch::ui::set_state(sys_state);
        ok = screenshot("05_system_diag.bmp") && save_bmp(path) && ok;

        // 06: AMOLED Always-On Display (AOD) dim burn-in-safe clock.
        watch::ui::set_mode(watch::ui::FaceMode::Clock);
        watch::State aod_state = qa_connected_state();
        aod_state.aod_active = true;
        watch::ui::set_state(aod_state);
        ok = screenshot("06_aod_dim.bmp") && save_bmp(path) && ok;

        // 07: Clean offline baseline.
        watch::ui::set_mode(watch::ui::FaceMode::Clock);
        watch::State offline;
        watch::ui::set_state(offline);
        ok = screenshot("07_offline.bmp") && save_bmp(path) && ok;

        // 08: Daily Alarm mode + armed morning alarm.
        watch::ui::set_mode(watch::ui::FaceMode::Alarm);
        watch::State alm_shot = qa_connected_state();
        alm_shot.alarm_enabled = true;
        alm_shot.alarm_hour = 7;
        alm_shot.alarm_minute = 30;
        alm_shot.quiet_hours = true;
        watch::ui::set_state(alm_shot);
        ok = screenshot("08_alarm.bmp") && save_bmp(path) && ok;
        return ok ? 0 : 1;
    }

    printf("CASIO F-91W Zurich watch running. A=Mode, B=Action/Start, S=Lap/Preset/Min, R=Reset/Hr, L/Click=EL, O=AOD, P=Shot, Esc=Quit.\n");
    render_frame(true);
    while (!s_quit) {
        const uint32_t now_ms = SDL_GetTicks();
        const uint32_t dt_ms = now_ms - s_last_sim_tick_ms;
        s_last_sim_tick_ms = now_ms;
        if (s_sim_chrono.running) {
            s_sim_chrono.elapsed_ms += dt_ms;
        }
        watch::timer_tick(&s_sim_timer, dt_ms);

        bool refresh = false;
        if (s_cycle_mode) {
            s_cycle_mode = false;
            watch::ui::cycle_mode();
            refresh = true;
        }
        if (s_right_btn) {
            s_right_btn = false;
            const auto m = watch::ui::current_mode();
            if (m == watch::ui::FaceMode::Alarm) {
                s_sim_cfg.alarm_enabled = !s_sim_cfg.alarm_enabled;
            } else if (m == watch::ui::FaceMode::Stopwatch) {
                s_sim_chrono.running = !s_sim_chrono.running;
            } else if (m == watch::ui::FaceMode::Timer) {
                watch::timer_toggle(&s_sim_timer);
            } else if (m == watch::ui::FaceMode::System) {
                s_sim_sys_subpage = static_cast<uint8_t>((s_sim_sys_subpage + 1U) % 3U);
            } else {
                watch::ui::cycle_forecast_page();
            }
            refresh = true;
        }
        if (s_secondary_btn) {
            s_secondary_btn = false;
            const auto m = watch::ui::current_mode();
            if (m == watch::ui::FaceMode::Alarm) {
                watch::alarm_cycle_minute_step(&s_sim_cfg, 5);
            } else if (m == watch::ui::FaceMode::Stopwatch) {
                if (s_sim_chrono.running) {
                    watch::chrono_record_lap(&s_sim_chrono);
                } else {
                    watch::chrono_cycle_lap(&s_sim_chrono);
                }
            } else if (m == watch::ui::FaceMode::Timer) {
                watch::timer_cycle_preset(&s_sim_timer);
            }
            refresh = true;
        }
        if (s_reset_btn) {
            s_reset_btn = false;
            const auto m = watch::ui::current_mode();
            if (m == watch::ui::FaceMode::Alarm) {
                watch::alarm_cycle_hour(&s_sim_cfg);
            } else if (m == watch::ui::FaceMode::Timer) {
                watch::timer_reset(&s_sim_timer);
            } else {
                watch::chrono_reset(&s_sim_chrono);
            }
            refresh = true;
        }
        if (s_toggle_el) {
            s_toggle_el = false;
            watch::ui::toggle_el_backlight();
            refresh = true;
        }
        if (s_toggle_aod) {
            s_toggle_aod = false;
            s_sim_aod = !s_sim_aod;
            refresh = true;
        }
        render_frame(refresh);
        if (s_screenshot) {
            lv_obj_invalidate(lv_screen_active());
            lv_refr_now(s_display);
            save_bmp("watch_face.bmp");
            s_screenshot = false;
        }
        SDL_Delay(20);
    }
    return 0;
}

#define SDL_MAIN_HANDLED
#include <SDL.h>

#include <direct.h>
#include <time.h>

#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <vector>

#include "ui/watch_face.h"
#include "watch/watch_state.h"

namespace {

volatile bool s_quit = false;
volatile bool s_cycle_mode = false;
volatile bool s_right_btn = false;
volatile bool s_reset_stw = false;
volatile bool s_toggle_el = false;
volatile bool s_screenshot = false;
lv_display_t * s_display = nullptr;
bool s_sim_stw_running = false;
uint32_t s_sim_stw_base_ms = 0;
uint32_t s_sim_stw_start_ms = 0;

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
    state.wifi_connected = true;
    state.wifi_rssi = -54;
    state.bluetooth_enabled = true;
    state.battery_valid = true;
    state.battery_percent = 92;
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

    const uint32_t now_ms = SDL_GetTicks();
    state.stopwatch_running = s_sim_stw_running;
    state.stopwatch_ms = s_sim_stw_running
                             ? (s_sim_stw_base_ms + (now_ms - s_sim_stw_start_ms))
                             : s_sim_stw_base_ms;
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
    state.stopwatch_running = false;
    state.stopwatch_ms = 0;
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
            case SDLK_r:
                s_reset_stw = true;
                break;
            case SDLK_l:
                s_toggle_el = true;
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
    static uint32_t s_last_stw_cs = 0xFFFFFFFFu;
    const watch::State current = demo_state();
    const uint32_t cur_cs = current.stopwatch_ms / 10U;
    if (force || current.second != s_last_second ||
        (watch::ui::current_mode() == watch::ui::FaceMode::Stopwatch &&
         cur_cs != s_last_stw_cs)) {
        s_last_second = current.second;
        s_last_stw_cs = cur_cs;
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

        watch::ui::set_state(qa_connected_state());
        ok = screenshot("01_connected.bmp") && save_bmp(path) && ok;

        watch::ui::cycle_forecast_page();  // +3H storm forecast view.
        ok = screenshot("02_forecast_3h.bmp") && save_bmp(path) && ok;

        watch::ui::cycle_forecast_page();  // +6H
        watch::ui::cycle_forecast_page();  // +12H
        watch::ui::cycle_forecast_page();  // back to NOW
        watch::ui::cycle_mode();           // Stopwatch mode
        watch::ui::set_el_backlight(true);
        watch::State stw_state = qa_connected_state();
        stw_state.battery_percent = 100;
        stw_state.stopwatch_running = true;
        stw_state.stopwatch_ms = (1U * 60U + 23U) * 1000U + 450U;
        watch::ui::set_state(stw_state);
        ok = screenshot("03_stopwatch_el.bmp") && save_bmp(path) && ok;

        watch::ui::set_el_backlight(false);
        watch::ui::cycle_mode();  // System
        watch::ui::cycle_mode();  // Clock
        watch::State offline;
        watch::ui::set_state(offline);
        ok = screenshot("04_offline.bmp") && save_bmp(path) && ok;
        return ok ? 0 : 1;
    }

    printf("CASIO F-91W Zurich watch running. A=Mode, B=Forecast/Start-Pause, R=Reset STW, L/Click=EL Light, P=Shot, Esc=Quit.\n");
    render_frame(true);
    while (!s_quit) {
        bool refresh = false;
        if (s_cycle_mode) {
            s_cycle_mode = false;
            watch::ui::cycle_mode();
            refresh = true;
        }
        if (s_right_btn) {
            s_right_btn = false;
            if (watch::ui::current_mode() == watch::ui::FaceMode::Stopwatch) {
                const uint32_t now_ms = SDL_GetTicks();
                if (s_sim_stw_running) {
                    s_sim_stw_base_ms += (now_ms - s_sim_stw_start_ms);
                    s_sim_stw_running = false;
                } else {
                    s_sim_stw_start_ms = now_ms;
                    s_sim_stw_running = true;
                }
            } else {
                watch::ui::cycle_forecast_page();
            }
            refresh = true;
        }
        if (s_reset_stw) {
            s_reset_stw = false;
            s_sim_stw_running = false;
            s_sim_stw_base_ms = 0;
            refresh = true;
        }
        if (s_toggle_el) {
            s_toggle_el = false;
            watch::ui::toggle_el_backlight();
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

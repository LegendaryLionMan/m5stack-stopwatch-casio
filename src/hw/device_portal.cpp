#include "hw/device_portal.h"
#include "perf_bench.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <DNSServer.h>
#include <WebServer.h>
#include <WiFi.h>
#include <stdio.h>
#include <string.h>

#include "hw/device_storage.h"
#include "watch_config.h"

#ifndef WATCH_AP_PREFIX
#define WATCH_AP_PREFIX "CASIO-SW"
#endif

namespace watch {
namespace hw {
namespace {

constexpr uint16_t kDnsPort = 53;
constexpr uint16_t kHttpPort = 80;
constexpr size_t kSerialLineCap = 512;
constexpr size_t kMaxScannedAps = 8;

struct ScannedAp {
  char ssid[33];
  int32_t rssi;
};

WebServer s_server(kHttpPort);
DNSServer s_dns;
bool s_http_running = false;
bool s_ap_running = false;
char s_ap_ssid[28] = WATCH_AP_PREFIX;

ScannedAp s_scan_cache[kMaxScannedAps] = {};
size_t s_scan_count = 0;

char s_serial_buf[kSerialLineCap] = {};
size_t s_serial_len = 0;
bool s_serial_overflow = false;

PortalEvents s_pending_events{};
const PortalRuntimeContext* s_active_ctx = nullptr;

const char kPortalHtml[] PROGMEM = R"HTML(<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CASIO S3 Watch Hub</title>
<style>
*{box-sizing:border-box;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
body{margin:0;background:#0f172a;color:#e2e8f0;padding:16px}
.wrap{max-width:680px;margin:0 auto}
.card{background:#1e293b;border:1px solid #334155;border-radius:12px;padding:16px;margin-bottom:14px}
h1{font-size:1.25rem;margin:0 0 8px;color:#f8fafc}
h2{font-size:.95rem;margin:0 0 10px;color:#38bdf8;text-transform:uppercase;letter-spacing:.04em}
label{display:block;font-size:.82rem;color:#94a3b8;margin:8px 0 4px}
input,select{width:100%;padding:8px 10px;border-radius:8px;border:1px solid #475569;background:#0f172a;color:#f8fafc}
.row{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.checks{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:10px}
.chk{display:flex;align-items:center;gap:8px;font-size:.88rem}
.chk input{width:auto}
button{cursor:pointer;border:0;border-radius:8px;padding:9px 14px;font-weight:600;background:#0284c7;color:#fff}
button.sec{background:#334155}
button.warn{background:#b91c1c}
.btns{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
pre{background:#020617;border:1px solid #1e293b;border-radius:8px;padding:10px;overflow:auto;font-size:.78rem;max-height:220px}
.kv{display:flex;flex-wrap:wrap;gap:10px;font-size:.86rem}
.pill{background:#0f172a;border:1px solid #334155;border-radius:999px;padding:4px 10px}
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    <h1>CASIO F-91W &bull; M5Stack StopWatch Hub</h1>
    <div id="status" class="kv">Loading status...</div>
    <div class="btns">
      <button class="sec" onclick="act('beep')">Beep</button>
      <button class="sec" onclick="act('haptic')">Haptic</button>
      <button class="sec" onclick="act('el')">EL Light</button>
      <button class="sec" onclick="act('mode')">Cycle Mode</button>
      <button class="sec" onclick="loadAll()">Refresh</button>
    </div>
  </div>
  <div class="card">
    <h2>Watch Configuration (NVS)</h2>
    <div class="row">
      <div><label>City Label (max 11)</label><input id="city" maxlength="11"></div>
      <div><label>POSIX Timezone</label><input id="tz"></div>
    </div>
    <div class="row">
      <div><label>Latitude</label><input id="lat" type="number" step="0.0001"></div>
      <div><label>Longitude</label><input id="lon" type="number" step="0.0001"></div>
    </div>
    <div class="row">
      <div><label>Wi-Fi SSID</label><input id="ssid" list="aplist"><datalist id="aplist"></datalist></div>
      <div><label>Wi-Fi Password (blank keeps current)</label><input id="pass" type="password" placeholder="••••••••"></div>
    </div>
    <div class="row">
      <div><label>AOD Timeout (s, 0=off)</label><input id="aod_s" type="number" min="0" max="600"></div>
      <div><label>Light Sleep Timeout (s, 0=off)</label><input id="sleep_s" type="number" min="0" max="3600"></div>
    </div>
    <div class="row">
      <div><label>EL Backlight (s)</label><input id="el_s" type="number" min="2" max="30"></div>
      <div><label>Default Timer Preset</label><select id="preset"><option value="0">1 min</option><option value="1">3 min</option><option value="2">5 min</option><option value="3">25 min</option></select></div>
    </div>
    <div class="checks">
      <label class="chk"><input id="haptic" type="checkbox"> Haptic Vibration</label>
      <label class="chk"><input id="speaker" type="checkbox"> Speaker Chirp &amp; Alarm</label>
      <label class="chk"><input id="chime" type="checkbox"> Hourly Chime</label>
      <label class="chk"><input id="tilt" type="checkbox"> Wrist Tilt-Wake</label>
    </div>
    <div class="btns">
      <button onclick="saveCfg()">Save to Watch NVS</button>
      <button class="warn" onclick="act('reset_config')">Reset Defaults</button>
    </div>
    <div id="msg" style="margin-top:8px;font-size:.85rem;color:#38bdf8"></div>
  </div>
  <div class="card">
    <h2>Recent Log Ring</h2>
    <pre id="logs">Loading logs...</pre>
  </div>
</div>
<script>
const $ = id => document.getElementById(id);
async function loadAll(){
  const [st,cf,lg,sc] = await Promise.all([
    fetch('/api/status').then(r=>r.json()),
    fetch('/api/config').then(r=>r.json()),
    fetch('/api/logs').then(r=>r.json()),
    fetch('/api/scan').then(r=>r.json()).catch(()=>({aps:[]}))
  ]);
  $('status').innerHTML = [
    `City: <b>${st.city}</b>`,
    `Bat: <b>${st.bat_pct}% (${st.bat_mv}mV${st.charging?' CHG':''})</b>`,
    `Steps: <b>${st.steps}</b>`,
    `Heap: <b>${st.dram_kb}KB / PSRAM ${st.psram_kb}KB</b>`,
    `CPU: <b>${st.cpu_mhz}MHz</b>`,
    `Wi-Fi: <b>${st.wifi ? st.ip : 'off'}</b>`,
    st.safe_mode ? `<b style="color:#f87171">SAFE MODE</b>` : `Strikes: ${st.boot_strikes}`
  ].map(x=>`<span class="pill">${x}</span>`).join('');
  $('city').value = cf.city || '';
  $('tz').value = cf.tz || '';
  $('lat').value = cf.lat ?? 999;
  $('lon').value = cf.lon ?? 999;
  $('ssid').value = cf.ssid || '';
  $('aod_s').value = cf.aod_s ?? 25;
  $('sleep_s').value = cf.sleep_s ?? 90;
  $('el_s').value = cf.el_s ?? 5;
  $('preset').value = String(cf.timer_preset ?? 3);
  $('haptic').checked = !!cf.haptic;
  $('speaker').checked = !!cf.speaker;
  $('chime').checked = !!cf.chime;
  $('tilt').checked = !!cf.tilt_wake;
  $('aplist').innerHTML = (sc.aps||[]).map(a=>`<option value="${a.ssid}">${a.ssid} (${a.rssi} dBm)</option>`).join('');
  $('logs').textContent = (lg.logs||[]).join('\n') || '(no logs yet)';
}
async function saveCfg(){
  const body = {
    city: $('city').value, tz: $('tz').value,
    lat: parseFloat($('lat').value), lon: parseFloat($('lon').value),
    ssid: $('ssid').value,
    aod_s: parseInt($('aod_s').value||'25',10),
    sleep_s: parseInt($('sleep_s').value||'90',10),
    el_s: parseInt($('el_s').value||'5',10),
    timer_preset: parseInt($('preset').value||'3',10),
    haptic: $('haptic').checked, speaker: $('speaker').checked,
    chime: $('chime').checked, tilt_wake: $('tilt').checked
  };
  if ($('pass').value) body.pass = $('pass').value;
  const r = await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(r=>r.json());
  $('msg').textContent = r.ok ? 'Saved to NVS flash!' : ('Error: ' + (r.error||'failed'));
  $('pass').value = '';
  setTimeout(loadAll, 300);
}
async function act(name){
  await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});
  setTimeout(loadAll, 250);
}
loadAll();
</script>
</body>
</html>)HTML";

void send_cors_headers() {
  s_server.sendHeader("Access-Control-Allow-Origin", "*");
  s_server.sendHeader("Access-Control-Allow-Methods", "GET,POST,OPTIONS");
  s_server.sendHeader("Access-Control-Allow-Headers", "Content-Type");
}

void build_status_json(const PortalRuntimeContext& ctx, JsonDocument* doc) {
  const State& st = *ctx.state;
  (*doc)["ok"] = true;
  (*doc)["city"] = st.city;
  (*doc)["time_valid"] = st.time_valid;
  (*doc)["hour"] = st.hour;
  (*doc)["minute"] = st.minute;
  (*doc)["second"] = st.second;
  (*doc)["bat_valid"] = st.battery_valid;
  (*doc)["bat_pct"] = st.battery_percent;
  (*doc)["bat_mv"] = st.battery_mv;
  (*doc)["vbus_mv"] = st.vbus_mv;
  (*doc)["charging"] = st.battery_charging;
  (*doc)["wifi"] = st.wifi_connected;
  (*doc)["rssi"] = st.wifi_rssi;
  (*doc)["ip"] = st.wifi_connected ? WiFi.localIP().toString() : String("");
  (*doc)["ap"] = s_ap_running;
  (*doc)["ap_ssid"] = s_ap_ssid;
  (*doc)["portal"] = s_http_running;
  (*doc)["imu"] = st.imu_available;
  (*doc)["steps"] = st.step_count;
  (*doc)["aod"] = st.aod_active;
  (*doc)["safe_mode"] = st.safe_mode;
  (*doc)["boot_strikes"] = st.boot_strikes;
  (*doc)["coredump"] = st.coredump_present;
  (*doc)["coredump_msg"] = ctx.coredump_summary != nullptr ? ctx.coredump_summary : "";
  (*doc)["reset_reason"] = ctx.reset_reason != nullptr ? ctx.reset_reason : "";
  (*doc)["dram_kb"] = st.free_dram_kb;
  (*doc)["psram_kb"] = st.free_psram_kb;
  (*doc)["hwm"] = st.stack_hwm_words;
  (*doc)["cpu_mhz"] = st.cpu_mhz;
  (*doc)["temp_c"] = st.weather.current_valid ? st.weather.temperature_c : 0.0f;
  (*doc)["weather_valid"] = st.weather.current_valid;
  (*doc)["alarm_en"] = st.alarm_enabled;
  (*doc)["alarm_h"] = st.alarm_hour;
  (*doc)["alarm_m"] = st.alarm_minute;
  (*doc)["alarm_ring"] = st.alarm_ringing;
}

void build_logs_json(JsonDocument* doc) {
  (*doc)["ok"] = true;
  JsonArray arr = (*doc)["logs"].to<JsonArray>();
  const size_t total = log_count();
  for (size_t i = total; i > 0; --i) {
    arr.add(log_newest(i - 1));
  }
}

bool apply_action_name(const char* name, PortalEvents* ev) {
  if (name == nullptr || ev == nullptr) return false;
  if (strcmp(name, "beep") == 0) {
    ev->test_beep = true;
    return true;
  }
  if (strcmp(name, "haptic") == 0) {
    ev->test_haptic = true;
    return true;
  }
  if (strcmp(name, "el") == 0) {
    ev->toggle_el = true;
    return true;
  }
  if (strcmp(name, "mode") == 0) {
    ev->cycle_mode = true;
    return true;
  }
  if (strcmp(name, "forecast") == 0) {
    ev->cycle_forecast = true;
    return true;
  }
  if (strcmp(name, "lap") == 0) {
    ev->chrono_lap = true;
    return true;
  }
  if (strcmp(name, "timer_toggle") == 0) {
    ev->timer_toggle = true;
    return true;
  }
  if (strcmp(name, "timer_reset") == 0) {
    ev->timer_reset = true;
    return true;
  }
  if (strcmp(name, "reset_steps") == 0) {
    ev->reset_steps = true;
    return true;
  }
  if (strcmp(name, "portal_on") == 0) {
    ev->portal_toggle_requested = true;
    ev->portal_enable_value = true;
    return true;
  }
  if (strcmp(name, "portal_off") == 0) {
    ev->portal_toggle_requested = true;
    ev->portal_enable_value = false;
    return true;
  }
  if (strcmp(name, "reset_config") == 0) {
    ev->reset_config_requested = true;
    return true;
  }
  if (strcmp(name, "erase_coredump") == 0) {
    ev->erase_coredump_requested = true;
    return true;
  }
  if (strcmp(name, "seg_test") == 0) {
    ev->seg_test = true;
    return true;
  }
  if (strcmp(name, "alarm_toggle") == 0) {
    ev->alarm_toggle = true;
    return true;
  }
  if (strcmp(name, "alarm_hour") == 0) {
    ev->alarm_hour = true;
    return true;
  }
  if (strcmp(name, "alarm_min") == 0) {
    ev->alarm_min = true;
    return true;
  }
#if STOPWATCH_BENCH
  if (strcmp(name, "reset_perf") == 0) {
    ev->reset_perf = true;
    return true;
  }
  if (strcmp(name, "chrono_start") == 0) {
    ev->bench_chrono_start = true;
    return true;
  }
  if (strcmp(name, "chrono_stop") == 0) {
    ev->bench_chrono_stop = true;
    return true;
  }
  if (strcmp(name, "bench_clock") == 0) {
    ev->bench_mode_clock = true;
    return true;
  }
#endif
  return false;
}

bool apply_config_update(const char* json, size_t len, WatchConfig* cfg,
                         PortalEvents* ev) {
  if (json == nullptr || len == 0 || cfg == nullptr || ev == nullptr) {
    return false;
  }
  const WatchConfig prev = *cfg;
  if (!parse_watch_config_json(json, len, cfg, true)) {
    return false;
  }
  save_watch_config(*cfg);
  ev->config_changed = true;
  if (strcmp(prev.wifi_ssid, cfg->wifi_ssid) != 0 ||
      strcmp(prev.wifi_password, cfg->wifi_password) != 0 ||
      strcmp(prev.timezone, cfg->timezone) != 0) {
    ev->network_changed = true;
  }
  if (prev.haptic_enabled != cfg->haptic_enabled ||
      prev.speaker_enabled != cfg->speaker_enabled ||
      prev.hourly_chime != cfg->hourly_chime ||
      prev.tilt_wake_enabled != cfg->tilt_wake_enabled) {
    ev->feedback_changed = true;
  }
  return true;
}

void run_pre_ap_scan() {
  s_scan_count = 0;
  const wifi_mode_t old_mode = WiFi.getMode();
  if (old_mode == WIFI_OFF) {
    WiFi.mode(WIFI_STA);
  }
  const int found = WiFi.scanNetworks(false, false, false, 180);
  if (found > 0) {
    for (int i = 0; i < found && s_scan_count < kMaxScannedAps; ++i) {
      const String ss = WiFi.SSID(i);
      if (ss.length() == 0) continue;
      bool dup = false;
      for (size_t j = 0; j < s_scan_count; ++j) {
        if (strcmp(s_scan_cache[j].ssid, ss.c_str()) == 0) {
          dup = true;
          break;
        }
      }
      if (!dup) {
        snprintf(s_scan_cache[s_scan_count].ssid,
                 sizeof(s_scan_cache[s_scan_count].ssid), "%s", ss.c_str());
        s_scan_cache[s_scan_count].rssi = WiFi.RSSI(i);
        ++s_scan_count;
      }
    }
  }
  WiFi.scanDelete();
}

void handle_http_routes() {
  s_server.on("/", HTTP_GET, []() {
    send_cors_headers();
    s_server.send_P(200, "text/html", kPortalHtml);
  });

  s_server.on("/api/status", HTTP_OPTIONS, []() {
    send_cors_headers();
    s_server.send(204);
  });
  s_server.on("/api/status", HTTP_GET, []() {
    send_cors_headers();
    if (s_active_ctx == nullptr || s_active_ctx->state == nullptr) {
      s_server.send(503, "application/json", "{\"ok\":false}");
      return;
    }
    JsonDocument doc;
    build_status_json(*s_active_ctx, &doc);
    String out;
    serializeJson(doc, out);
    s_server.send(200, "application/json", out);
  });

  s_server.on("/api/config", HTTP_OPTIONS, []() {
    send_cors_headers();
    s_server.send(204);
  });
  s_server.on("/api/config", HTTP_GET, []() {
    send_cors_headers();
    if (s_active_ctx == nullptr || s_active_ctx->config == nullptr) {
      s_server.send(503, "application/json", "{\"ok\":false}");
      return;
    }
    char buf[512];
    if (!format_watch_config_json(*s_active_ctx->config, true, buf, sizeof(buf))) {
      s_server.send(500, "application/json", "{\"ok\":false}");
      return;
    }
    s_server.send(200, "application/json", buf);
  });
  s_server.on("/api/config", HTTP_POST, []() {
    send_cors_headers();
    if (s_active_ctx == nullptr || s_active_ctx->config == nullptr) {
      s_server.send(503, "application/json", "{\"ok\":false}");
      return;
    }
    const String body = s_server.arg("plain");
    if (!apply_config_update(body.c_str(), body.length(), s_active_ctx->config,
                             &s_pending_events)) {
      s_server.send(400, "application/json", "{\"ok\":false,\"error\":\"bad_json\"}");
      return;
    }
    log_push("Cfg updated via HTTP");
    s_server.send(200, "application/json", "{\"ok\":true}");
  });

  s_server.on("/api/logs", HTTP_OPTIONS, []() {
    send_cors_headers();
    s_server.send(204);
  });
  s_server.on("/api/logs", HTTP_GET, []() {
    send_cors_headers();
    JsonDocument doc;
    build_logs_json(&doc);
    String out;
    serializeJson(doc, out);
    s_server.send(200, "application/json", out);
  });

  s_server.on("/api/scan", HTTP_OPTIONS, []() {
    send_cors_headers();
    s_server.send(204);
  });
  s_server.on("/api/scan", HTTP_GET, []() {
    send_cors_headers();
    JsonDocument doc;
    doc["ok"] = true;
    JsonArray arr = doc["aps"].to<JsonArray>();
    for (size_t i = 0; i < s_scan_count; ++i) {
      JsonObject o = arr.add<JsonObject>();
      o["ssid"] = s_scan_cache[i].ssid;
      o["rssi"] = s_scan_cache[i].rssi;
    }
    String out;
    serializeJson(doc, out);
    s_server.send(200, "application/json", out);
  });

  s_server.on("/api/action", HTTP_OPTIONS, []() {
    send_cors_headers();
    s_server.send(204);
  });
  s_server.on("/api/action", HTTP_POST, []() {
    send_cors_headers();
    JsonDocument doc;
    const String body = s_server.arg("plain");
    if (deserializeJson(doc, body) || !doc["name"].is<const char*>()) {
      s_server.send(400, "application/json", "{\"ok\":false}");
      return;
    }
    const bool ok = apply_action_name(doc["name"].as<const char*>(), &s_pending_events);
    s_server.send(ok ? 200 : 400, "application/json",
                  ok ? "{\"ok\":true}" : "{\"ok\":false}");
  });

  s_server.onNotFound([]() {
    send_cors_headers();
    if (s_ap_running) {
      s_server.sendHeader("Location", "http://192.168.4.1/", true);
      s_server.send(302, "text/plain", "");
    } else {
      s_server.send(404, "application/json", "{\"ok\":false,\"error\":\"not_found\"}");
    }
  });
}

void process_serial_line(const char* line, size_t len,
                         const PortalRuntimeContext& ctx, PortalEvents* ev) {
  if (line == nullptr || len < 2 || line[0] != '{') return;
  JsonDocument doc;
  if (deserializeJson(doc, line, len) || !doc.is<JsonObject>()) {
    Serial.println("@JSON:{\"ok\":false,\"error\":\"invalid_json\"}");
    return;
  }
  const char* cmd = doc["cmd"] | "";
  if (strcmp(cmd, "ping") == 0) {
    Serial.println("@JSON:{\"ok\":true,\"cmd\":\"ping\",\"board\":\"M5StopWatch\"}");
    return;
  }
#if STOPWATCH_BENCH
  if (strcmp(cmd, "get_perf") == 0) {
    const auto pf = watch::bench::snapshot();
    JsonDocument resp;
    resp["ok"] = true;
    resp["cmd"] = "get_perf";
    resp["window_ms"] = pf.window_ms;
    resp["loop_count"] = pf.loop_count;
    resp["loop_hz"] = pf.loop_hz;
    resp["loop_avg_us"] = pf.loop_avg_us;
    resp["loop_max_us"] = pf.loop_max_us;
    resp["draw_count"] = pf.draw_count;
    resp["draw_fast"] = pf.draw_fast_count;
    resp["draw_full"] = pf.draw_full_count;
    resp["draw_avg_us"] = pf.draw_avg_us;
    resp["draw_max_us"] = pf.draw_max_us;
    resp["lvgl_count"] = pf.lvgl_count;
    resp["lvgl_avg_us"] = pf.lvgl_avg_us;
    resp["lvgl_max_us"] = pf.lvgl_max_us;
    resp["flushes"] = pf.flush_count;
    resp["flush_frames"] = pf.flush_frames;
    resp["flush_fps"] = pf.flush_fps;
    resp["flush_avg_us"] = pf.flush_avg_us;
    resp["flush_max_us"] = pf.flush_max_us;
    resp["flush_avg_px"] = pf.flush_avg_px;
    if (ctx.state != nullptr) {
      resp["dram_kb"] = ctx.state->free_dram_kb;
      resp["psram_kb"] = ctx.state->free_psram_kb;
      resp["hwm"] = ctx.state->stack_hwm_words;
      resp["cpu_mhz"] = ctx.state->cpu_mhz;
    }
    Serial.print("@JSON:");
    serializeJson(resp, Serial);
    Serial.println();
    return;
  }
#endif
  if (strcmp(cmd, "get_status") == 0 && ctx.state != nullptr) {
    JsonDocument resp;
    resp["cmd"] = "get_status";
    build_status_json(ctx, &resp);
    Serial.print("@JSON:");
    serializeJson(resp, Serial);
    Serial.println();
    return;
  }
  if (strcmp(cmd, "get_config") == 0 && ctx.config != nullptr) {
    char cfg_buf[512];
    if (format_watch_config_json(*ctx.config, true, cfg_buf, sizeof(cfg_buf))) {
      Serial.printf("@JSON:{\"ok\":true,\"cmd\":\"get_config\",\"config\":%s}\n",
                    cfg_buf);
    } else {
      Serial.println("@JSON:{\"ok\":false,\"cmd\":\"get_config\"}");
    }
    return;
  }
  if (strcmp(cmd, "set_config") == 0 && ctx.config != nullptr) {
    String cfg_json;
    if (doc["config"].is<JsonObject>()) {
      serializeJson(doc["config"], cfg_json);
    } else {
      cfg_json = String(line, len);
    }
    const bool ok = apply_config_update(cfg_json.c_str(), cfg_json.length(),
                                        ctx.config, ev);
    if (ok) log_push("Cfg saved via USB");
    Serial.printf("@JSON:{\"ok\":%s,\"cmd\":\"set_config\"}\n",
                  ok ? "true" : "false");
    return;
  }
  if (strcmp(cmd, "get_logs") == 0) {
    JsonDocument resp;
    resp["cmd"] = "get_logs";
    build_logs_json(&resp);
    Serial.print("@JSON:");
    serializeJson(resp, Serial);
    Serial.println();
    return;
  }
  if (strcmp(cmd, "action") == 0) {
    const char* name = doc["name"] | "";
    const bool ok = apply_action_name(name, ev);
    Serial.printf("@JSON:{\"ok\":%s,\"cmd\":\"action\",\"name\":\"%s\"}\n",
                  ok ? "true" : "false", name);
    return;
  }
  Serial.printf("@JSON:{\"ok\":false,\"error\":\"unknown_cmd\",\"cmd\":\"%s\"}\n",
                cmd);
}

}  // namespace

bool start_portal(bool start_softap) {
  uint8_t mac[6] = {};
  WiFi.macAddress(mac);
  snprintf(s_ap_ssid, sizeof(s_ap_ssid), "%s-%02X%02X", WATCH_AP_PREFIX, mac[4], mac[5]);

  if (start_softap && !s_ap_running) {
    run_pre_ap_scan();
    const bool has_sta = WiFi.SSID().length() > 0;
    WiFi.mode(has_sta ? WIFI_AP_STA : WIFI_AP);
    if (WiFi.softAP(s_ap_ssid)) {
      s_dns.start(kDnsPort, "*", WiFi.softAPIP());
      s_ap_running = true;
      log_push_fmt("AP up: %s", s_ap_ssid);
    }
  }

  if (!s_http_running) {
    handle_http_routes();
    s_server.begin();
    s_http_running = true;
    log_push(s_ap_running ? "Portal: 192.168.4.1" : "HTTP API port 80 up");
  }
  return s_http_running;
}

void stop_portal() {
  if (s_http_running) {
    s_server.stop();
    s_http_running = false;
  }
  if (s_ap_running) {
    s_dns.stop();
    WiFi.softAPdisconnect(true);
    s_ap_running = false;
    WiFi.mode(WIFI_STA);
  }
  log_push("Portal stopped");
}

bool portal_is_active() {
  return s_http_running;
}

bool portal_softap_active() {
  return s_ap_running;
}

const char* portal_ssid() {
  return s_ap_ssid;
}

void portal_address(char* out, size_t out_size) {
  if (out == nullptr || out_size == 0) return;
  if (s_ap_running) {
    snprintf(out, out_size, "%s", WiFi.softAPIP().toString().c_str());
  } else if (WiFi.status() == WL_CONNECTED) {
    snprintf(out, out_size, "%s", WiFi.localIP().toString().c_str());
  } else {
    snprintf(out, out_size, "%s", "offline");
  }
}

PortalEvents poll_portal_and_serial(const PortalRuntimeContext& ctx) {
  s_active_ctx = &ctx;
  PortalEvents ev = s_pending_events;
  s_pending_events = PortalEvents{};

  if (s_ap_running) {
    s_dns.processNextRequest();
  }
  if (s_http_running) {
    s_server.handleClient();
  }

  while (Serial.available() > 0) {
    const int ch = Serial.read();
    if (ch < 0) break;
    if (ch == '\r') continue;
    if (ch == '\n') {
      if (!s_serial_overflow && s_serial_len > 0) {
        s_serial_buf[s_serial_len] = '\0';
        process_serial_line(s_serial_buf, s_serial_len, ctx, &ev);
      }
      s_serial_len = 0;
      s_serial_overflow = false;
      continue;
    }
    if (s_serial_overflow) continue;
    if (s_serial_len + 1 >= kSerialLineCap) {
      s_serial_overflow = true;
      continue;
    }
    s_serial_buf[s_serial_len++] = static_cast<char>(ch);
  }
  return ev;
}

}  // namespace hw
}  // namespace watch

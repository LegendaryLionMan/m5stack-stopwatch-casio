#include "hw/device_portal.h"
#include "perf_bench.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <DNSServer.h>
#include <WebServer.h>
#include <WiFi.h>
#include <esp_random.h>
#include <stdio.h>
#include <string.h>

#include "hw/device_storage.h"
#include "watch_config.h"
#include "watch/setup_json.h"

#ifndef WATCH_AP_PREFIX
#define WATCH_AP_PREFIX "CASIO-SW"
#endif

#ifndef WATCH_FW_VERSION
#define WATCH_FW_VERSION "dev"
#endif

namespace watch {
namespace hw {
namespace {

constexpr uint16_t kDnsPort = 53;
constexpr uint16_t kHttpPort = 80;
constexpr size_t kSerialRequestMax = 1535;
constexpr size_t kMaxScannedAps = 8;

struct ScannedAp {
  char ssid[33];
  int32_t rssi;
};

WebServer s_server(kHttpPort);
DNSServer s_dns;
bool s_routes_registered = false;
bool s_http_running = false;
bool s_ap_running = false;
char s_ap_ssid[28] = WATCH_AP_PREFIX;
char s_ap_pass[16] = "";
char s_setup_token[16] = "";

ScannedAp s_scan_cache[kMaxScannedAps] = {};
size_t s_scan_count = 0;

char s_serial_buf[kSerialRequestMax + 1] = {};
size_t s_serial_len = 0;
bool s_serial_overflow = false;

PortalEvents s_pending_events{};
const PortalRuntimeContext* s_active_ctx = nullptr;
PortalEvents* s_active_events = nullptr;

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
.auth-row{display:flex;gap:8px;align-items:center}
.auth-row input{flex:1}
.net-list{display:flex;flex-direction:column;gap:6px;margin-top:8px}
.net-item{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:7px 10px;border:1px solid #334155;border-radius:8px;background:#0f172a;font-size:.84rem}
.net-item.editing{border-color:#38bdf8;background:#172b4d}
.net-meta{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.net-acts{display:flex;gap:6px;flex-shrink:0}
.net-acts button{padding:6px 10px;font-size:.78rem}
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    <h1>CASIO F-91W &bull; M5Stack StopWatch Hub</h1>
    <label for="setup-key">On-Watch Setup Key (shown on System Page 3)</label>
    <div class="auth-row">
      <input id="setup-key" type="password" autocomplete="off" placeholder="Enter 8-character Setup Key">
      <button onclick="unlockSession()">Unlock</button>
    </div>
    <div id="auth-msg" style="margin-top:8px;font-size:.85rem;color:#38bdf8">Enter the Setup Key displayed on your watch to access configuration and logs.</div>
  </div>
  <div class="card">
    <h2>Live Status &amp; Quick Tests</h2>
    <div id="status" class="kv">Locked — unlock with Setup Key above.</div>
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
    <label for="city_preset">City Preset (fills city, coordinates &amp; timezone)</label>
    <select id="city_preset" onchange="applyCityPreset()">
      <option value="">-- Choose a city preset --</option>
    </select>
    <div class="row">
      <div><label>City Label (max 11)</label><input id="city" maxlength="11"></div>
      <div><label>POSIX Timezone</label><input id="tz"></div>
    </div>
    <div class="row">
      <div><label>Latitude</label><input id="lat" type="number" step="0.0001"></div>
      <div><label>Longitude</label><input id="lon" type="number" step="0.0001"></div>
    </div>
    <div class="row">
      <div><label>Wi-Fi SSID</label><input id="ssid" list="aplist" placeholder="Add house / office Wi-Fi"><datalist id="aplist"></datalist></div>
      <div><label>Wi-Fi Password (blank keeps current on same SSID)</label><input id="pass" type="password" placeholder="Leave blank to retain"></div>
    </div>
    <div class="btns" style="margin-top:6px;align-items:center">
      <label class="chk" style="margin-right:auto"><input id="wifi_open" type="checkbox" onchange="toggleOpenWifi()"> Open Wi-Fi (no password)</label>
      <button type="button" class="sec" id="btn_wifi_add" onclick="addOrUpdateWifi()">Add / Update Network</button>
      <button type="button" class="sec" id="btn_wifi_cancel" style="display:none" onclick="cancelWifiEdit()">Cancel</button>
    </div>
    <div id="wifi-list" class="net-list"></div>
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
    <pre id="logs">Locked — unlock with Setup Key above.</pre>
  </div>
</div>
<script>
const $ = id => document.getElementById(id);
let sessionToken = '';
let wifiNetworks = [];
let editingWifiIdx = -1;

const CITIES = [
  ['Zurich','ZURICH',47.3769,8.5417,'CET-1CEST,M3.5.0,M10.5.0/3'],
  ['Geneva','GENEVA',46.2044,6.1432,'CET-1CEST,M3.5.0,M10.5.0/3'],
  ['London','LONDON',51.5072,-0.1276,'GMT0BST,M3.5.0/1,M10.5.0'],
  ['Lisbon','LISBON',38.7223,-9.1393,'WET0WEST,M3.5.0/1,M10.5.0'],
  ['Madrid','MADRID',40.4168,-3.7038,'CET-1CEST,M3.5.0,M10.5.0/3'],
  ['Paris','PARIS',48.8566,2.3522,'CET-1CEST,M3.5.0,M10.5.0/3'],
  ['Berlin','BERLIN',52.5200,13.4050,'CET-1CEST,M3.5.0,M10.5.0/3'],
  ['New York','NEW YORK',40.7128,-74.0060,'EST5EDT,M3.2.0,M11.1.0'],
  ['Chicago','CHICAGO',41.8781,-87.6298,'CST6CDT,M3.2.0,M11.1.0'],
  ['Los Angeles','LOS ANGELES',34.0522,-118.2437,'PST8PDT,M3.2.0,M11.1.0'],
  ['Sao Paulo','SAO PAULO',-23.5505,-46.6333,'BRT3'],
  ['Tokyo','TOKYO',35.6762,139.6503,'JST-9'],
  ['Singapore','SINGAPORE',1.3521,103.8198,'SGT-8'],
  ['Sydney','SYDNEY',-33.8688,151.2093,'AEST-10AEDT,M10.1.0,M4.1.0/3']
];
(function(){
  const sel = $('city_preset');
  CITIES.forEach((c, i) => {
    const o = document.createElement('option');
    o.value = String(i);
    o.textContent = c[0];
    sel.appendChild(o);
  });
})();

function applyCityPreset(){
  const v = $('city_preset').value;
  if (v === '') return;
  const c = CITIES[parseInt(v, 10)];
  if (!c) return;
  $('city').value = c[1];
  $('lat').value = c[2];
  $('lon').value = c[3];
  $('tz').value = c[4];
}

function resetWifiEdit(){
  editingWifiIdx = -1;
  $('btn_wifi_add').textContent = 'Add / Update Network';
  $('btn_wifi_cancel').style.display = 'none';
  $('pass').placeholder = 'Leave blank to retain';
}

function cancelWifiEdit(){
  resetWifiEdit();
  $('ssid').value = '';
  $('pass').value = '';
  $('wifi_open').checked = false;
  toggleOpenWifi();
  renderWifiList();
}

function editWifi(idx){
  if (idx < 0 || idx >= wifiNetworks.length) return;
  const n = wifiNetworks[idx];
  editingWifiIdx = idx;
  $('ssid').value = n.ssid;
  $('pass').value = n.pass || '';
  $('wifi_open').checked = !!n.clearPass;
  $('pass').placeholder = (n.hasPass && !n.clearPass) ? 'Blank keeps saved key' : 'Enter password';
  toggleOpenWifi();
  $('btn_wifi_add').textContent = 'Update #' + (idx + 1);
  $('btn_wifi_cancel').style.display = 'inline-block';
  renderWifiList();
  $('ssid').focus();
}

function authHeaders(extra){
  const h = Object.assign({}, extra || {});
  if (sessionToken) h['X-Setup-Token'] = sessionToken;
  return h;
}

function toggleOpenWifi(){
  const open = $('wifi_open').checked;
  $('pass').disabled = open;
  if (open) $('pass').value = '';
}

function renderWifiList(){
  const box = $('wifi-list');
  box.textContent = '';
  if (!wifiNetworks.length) {
    const empty = document.createElement('div');
    empty.style.cssText = 'font-size:.82rem;color:#94a3b8';
    empty.textContent = 'No saved Wi-Fi networks (offline mode). Add up to 5.';
    box.appendChild(empty);
    return;
  }
  wifiNetworks.forEach((n, idx) => {
    const row = document.createElement('div');
    row.className = 'net-item' + (idx === editingWifiIdx ? ' editing' : '');
    const meta = document.createElement('div');
    meta.className = 'net-meta';
    const badge = n.clearPass ? 'Open' : (n.pass ? 'New key' : (n.hasPass ? 'Saved' : 'Open'));
    meta.textContent = '#' + (idx + 1) + ' ' + n.ssid + ' (' + badge + ')';
    const acts = document.createElement('div');
    acts.className = 'net-acts';
    const ed = document.createElement('button');
    ed.type = 'button';
    ed.className = 'sec';
    ed.textContent = 'Edit';
    ed.onclick = () => editWifi(idx);
    acts.appendChild(ed);
    if (idx > 0) {
      const up = document.createElement('button');
      up.type = 'button';
      up.className = 'sec';
      up.textContent = 'Up';
      up.onclick = () => {
        resetWifiEdit();
        const tmp = wifiNetworks[idx - 1];
        wifiNetworks[idx - 1] = wifiNetworks[idx];
        wifiNetworks[idx] = tmp;
        renderWifiList();
      };
      acts.appendChild(up);
    }
    const rm = document.createElement('button');
    rm.type = 'button';
    rm.className = 'warn';
    rm.textContent = 'Remove';
    rm.onclick = () => {
      resetWifiEdit();
      wifiNetworks.splice(idx, 1);
      renderWifiList();
    };
    acts.appendChild(rm);
    row.appendChild(meta);
    row.appendChild(acts);
    box.appendChild(row);
  });
}

function foldCurrentWifiInput(){
  const ssid = $('ssid').value.trim();
  if (!ssid) return true;
  const open = $('wifi_open').checked;
  const pass = open ? '' : $('pass').value;
  if (editingWifiIdx >= 0 && editingWifiIdx < wifiNetworks.length) {
    const dup = wifiNetworks.findIndex((n, i) => i !== editingWifiIdx && n.ssid === ssid);
    if (dup >= 0) {
      $('msg').textContent = 'That SSID is already in your saved list.';
      return false;
    }
    const renamed = wifiNetworks[editingWifiIdx].ssid !== ssid;
    wifiNetworks[editingWifiIdx].ssid = ssid;
    if (open) {
      wifiNetworks[editingWifiIdx].clearPass = true;
      wifiNetworks[editingWifiIdx].pass = '';
      wifiNetworks[editingWifiIdx].hasPass = false;
    } else if (pass) {
      wifiNetworks[editingWifiIdx].clearPass = false;
      wifiNetworks[editingWifiIdx].pass = pass;
      wifiNetworks[editingWifiIdx].hasPass = true;
    } else if (renamed) {
      wifiNetworks[editingWifiIdx].clearPass = true;
      wifiNetworks[editingWifiIdx].pass = '';
      wifiNetworks[editingWifiIdx].hasPass = false;
    }
  } else {
    const idx = wifiNetworks.findIndex(n => n.ssid === ssid);
    if (idx >= 0) {
      if (open) {
        wifiNetworks[idx].clearPass = true;
        wifiNetworks[idx].pass = '';
        wifiNetworks[idx].hasPass = false;
      } else if (pass) {
        wifiNetworks[idx].clearPass = false;
        wifiNetworks[idx].pass = pass;
        wifiNetworks[idx].hasPass = true;
      }
    } else {
      if (wifiNetworks.length >= 5) {
        $('msg').textContent = 'Maximum 5 Wi-Fi networks saved. Remove one first.';
        return false;
      }
      wifiNetworks.push({ ssid, hasPass: !open && !!pass, pass, clearPass: open });
    }
  }
  resetWifiEdit();
  $('ssid').value = '';
  $('pass').value = '';
  $('wifi_open').checked = false;
  toggleOpenWifi();
  renderWifiList();
  return true;
}

function addOrUpdateWifi(){
  if (!$('ssid').value.trim()) {
    $('msg').textContent = 'Enter a Wi-Fi SSID first.';
    return;
  }
  if (foldCurrentWifiInput()) {
    $('msg').textContent = 'Updated list (' + wifiNetworks.length + '/5). Click Save to Watch NVS.';
  }
}

function renderStatus(st){
  const root = $('status');
  root.textContent = '';
  const items = [
    ['City: ', st.city || ''],
    ['Bat: ', (st.bat_valid ? st.bat_pct + '%' : '--') + ' (' + (st.bat_mv || 0) + 'mV' + (st.charging ? ' CHG' : '') + ')'],
    ['Steps: ', String(st.steps ?? 0)],
    ['Heap: ', (st.dram_kb || 0) + 'KB / PSRAM ' + (st.psram_kb || 0) + 'KB'],
    ['CPU: ', (st.cpu_mhz || 240) + 'MHz'],
    ['Wi-Fi: ', st.wifi ? ((st.wifi_ssid ? st.wifi_ssid + ' ' : '') + (st.ip || 'ON')) : ('off (' + (st.wifi_count || 0) + ' saved)')],
    [st.safe_mode ? 'SAFE MODE' : 'Strikes: ', st.safe_mode ? '' : String(st.boot_strikes ?? 0), !!st.safe_mode]
  ];
  for (const [k, v, warn] of items) {
    const span = document.createElement('span');
    span.className = 'pill';
    if (warn) {
      const b = document.createElement('b');
      b.style.color = '#f87171';
      b.textContent = k;
      span.appendChild(b);
    } else {
      span.appendChild(document.createTextNode(k));
      const b = document.createElement('b');
      b.textContent = v;
      span.appendChild(b);
    }
    root.appendChild(span);
  }
}

function renderScanList(aps){
  const list = $('aplist');
  list.textContent = '';
  for (const a of (aps || [])) {
    const opt = document.createElement('option');
    opt.value = a.ssid || '';
    opt.textContent = (a.ssid || '') + ' (' + a.rssi + ' dBm)';
    list.appendChild(opt);
  }
}

async function apiJson(path, opts){
  const o = Object.assign({ headers: authHeaders(opts && opts.headers) }, opts || {});
  const res = await fetch(path, o);
  let data = null;
  try { data = await res.json(); } catch (_) { data = { ok: false, error: 'http_' + res.status }; }
  if (res.status === 401 || res.status === 403) {
    $('auth-msg').textContent = 'Authorization required — check Setup Key on watch System Page 3.';
    throw new Error(data.error || 'unauthorized');
  }
  return { res, data };
}

async function unlockSession(){
  sessionToken = $('setup-key').value.trim();
  if (!sessionToken) {
    $('auth-msg').textContent = 'Enter the Setup Key displayed on watch System Page 3.';
    return;
  }
  try {
    await loadAll();
    $('auth-msg').textContent = 'Session unlocked.';
  } catch (e) {
    $('auth-msg').textContent = 'Unlock failed: ' + e.message;
  }
}

async function loadAll(){
  if (!sessionToken) return;
  const [stR, cfR, lgR, scR] = await Promise.all([
    apiJson('/api/status'),
    apiJson('/api/config'),
    apiJson('/api/logs'),
    apiJson('/api/scan').catch(()=>({ data: { aps: [] } }))
  ]);
  const st = stR.data, cf = cfR.data, lg = lgR.data, sc = scR.data;
  renderStatus(st);
  $('city').value = cf.city || '';
  $('tz').value = cf.tz || '';
  $('lat').value = cf.lat ?? 999;
  $('lon').value = cf.lon ?? 999;
  if (Array.isArray(cf.wifi_networks)) {
    wifiNetworks = cf.wifi_networks.slice(0, 5).map(n => ({
      ssid: n.ssid || '',
      hasPass: !!n.has_pass,
      pass: '',
      clearPass: !n.has_pass
    }));
  } else if (cf.ssid) {
    wifiNetworks = [{ ssid: cf.ssid, hasPass: !!cf.wifi_set, pass: '', clearPass: !cf.wifi_set }];
  } else {
    wifiNetworks = [];
  }
  const matchCity = CITIES.findIndex(c => c[1] === String(cf.city || '').toUpperCase().trim() && (!cf.tz || c[4] === cf.tz));
  $('city_preset').value = matchCity >= 0 ? String(matchCity) : '';
  resetWifiEdit();
  $('ssid').value = '';
  $('pass').value = '';
  $('wifi_open').checked = false;
  toggleOpenWifi();
  renderWifiList();
  $('aod_s').value = cf.aod_s ?? 25;
  $('sleep_s').value = cf.sleep_s ?? 90;
  $('el_s').value = cf.el_s ?? 5;
  $('preset').value = String(cf.timer_preset ?? 3);
  $('haptic').checked = !!cf.haptic;
  $('speaker').checked = !!cf.speaker;
  $('chime').checked = !!cf.chime;
  $('tilt').checked = !!cf.tilt_wake;
  renderScanList(sc.aps || []);
  $('logs').textContent = (lg.logs||[]).join('\n') || '(no logs yet)';
}

async function saveCfg(){
  if (!sessionToken) {
    $('msg').textContent = 'Unlock session with the Setup Key first.';
    return;
  }
  if (!foldCurrentWifiInput()) return;
  const body = {
    city: $('city').value, tz: $('tz').value,
    lat: parseFloat($('lat').value), lon: parseFloat($('lon').value),
    wifi_networks: wifiNetworks.map(n => {
      const item = { ssid: n.ssid, clear_pass: !!n.clearPass };
      if (!n.clearPass && n.pass) item.pass = n.pass;
      return item;
    }),
    aod_s: parseInt($('aod_s').value||'25',10),
    sleep_s: parseInt($('sleep_s').value||'90',10),
    el_s: parseInt($('el_s').value||'5',10),
    timer_preset: parseInt($('preset').value||'3',10),
    haptic: $('haptic').checked, speaker: $('speaker').checked,
    chime: $('chime').checked, tilt_wake: $('tilt').checked
  };
  try {
    const { data: r } = await apiJson('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    $('msg').textContent = r.ok ? 'Saved to NVS flash!' : ('Error: ' + (r.error || 'failed'));
    if (r.ok) {
      wifiNetworks.forEach(n => { if (!n.clearPass && n.pass) n.hasPass = true; n.pass = ''; });
      renderWifiList();
      setTimeout(() => { loadAll().catch(()=>{}); }, 300);
    }
  } catch (e) {
    $('msg').textContent = 'Error: ' + e.message;
  }
}

async function act(name){
  if (!sessionToken) {
    $('msg').textContent = 'Unlock session with the Setup Key first.';
    return;
  }
  try {
    const { data: r } = await apiJson('/api/action', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name })
    });
    $('msg').textContent = r.ok ? ('Executed: ' + name) : ('Error: ' + (r.error || 'failed'));
    if (r.ok) setTimeout(() => { loadAll().catch(()=>{}); }, 250);
  } catch (e) {
    $('msg').textContent = 'Error: ' + e.message;
  }
}
</script>
</body>
</html>)HTML";

void generate_random_code(char* dst, size_t len) {
  static constexpr char kAlphabet[] = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  constexpr size_t kAlphaLen = sizeof(kAlphabet) - 1U;
  for (size_t i = 0; i < len; ++i) {
    dst[i] = kAlphabet[esp_random() % kAlphaLen];
  }
  dst[len] = '\0';
}

bool constant_time_eq(const char* a, const char* b) {
  if (a == nullptr || b == nullptr) return false;
  const size_t la = strlen(a);
  const size_t lb = strlen(b);
  if (la == 0 || la != lb) return false;
  uint8_t diff = 0;
  for (size_t i = 0; i < la; ++i) {
    diff |= static_cast<uint8_t>(a[i]) ^ static_cast<uint8_t>(b[i]);
  }
  return diff == 0;
}

void send_cors_headers() {
  s_server.sendHeader("Access-Control-Allow-Origin", "*");
  s_server.sendHeader("Access-Control-Allow-Methods", "GET,POST,OPTIONS");
  s_server.sendHeader("Access-Control-Allow-Headers",
                      "Content-Type, X-Setup-Token, Authorization");
}

bool require_softap_client() {
  const IPAddress ap_ip = WiFi.softAPIP();
  if (!s_ap_running || ap_ip == IPAddress(0, 0, 0, 0) ||
      s_server.client().localIP() != ap_ip) {
    s_server.send(403, "application/json", "{\"ok\":false,\"error\":\"ap_only\"}");
    s_server.client().stop();
    return false;
  }
  return true;
}

bool require_session_auth() {
  if (!require_softap_client()) return false;
  if (s_setup_token[0] == '\0') {
    s_server.send(401, "application/json",
                  "{\"ok\":false,\"error\":\"unauthorized\"}");
    return false;
  }
  String presented;
  if (s_server.hasHeader("X-Setup-Token")) {
    presented = s_server.header("X-Setup-Token");
    presented.trim();
  } else if (s_server.hasHeader("Authorization")) {
    String auth = s_server.header("Authorization");
    auth.trim();
    if (auth.startsWith("Bearer ") || auth.startsWith("bearer ")) {
      presented = auth.substring(7);
      presented.trim();
    }
  }
  if (!constant_time_eq(presented.c_str(), s_setup_token)) {
    s_server.send(401, "application/json",
                  "{\"ok\":false,\"error\":\"unauthorized\"}");
    return false;
  }
  return true;
}

void build_status_json(const PortalRuntimeContext& ctx, JsonDocument* doc) {
  const State& st = *ctx.state;
  (*doc)["ok"] = true;
  (*doc)["city"] = st.city;
  (*doc)["time_valid"] = st.time_valid;
  (*doc)["year"] = st.year;
  (*doc)["month"] = st.month;
  (*doc)["day"] = st.day;
  (*doc)["hour"] = st.hour;
  (*doc)["minute"] = st.minute;
  (*doc)["second"] = st.second;
  (*doc)["rtc_utc"] = rtc_time_is_utc();
  (*doc)["bat_valid"] = st.battery_valid;
  (*doc)["bat_pct"] = st.battery_percent;
  (*doc)["bat_mv"] = st.battery_mv;
  (*doc)["vbus_mv"] = st.vbus_mv;
  (*doc)["charging"] = st.battery_charging;
  (*doc)["wifi"] = st.wifi_connected;
  (*doc)["rssi"] = st.wifi_rssi;
  (*doc)["wifi_ssid"] = st.wifi_connected ? st.wifi_ssid : "";
  (*doc)["wifi_count"] = ctx.config != nullptr ? ctx.config->wifi_network_count : 0;
  (*doc)["ip"] = st.wifi_connected ? WiFi.localIP().toString() : String("");
  (*doc)["ap"] = s_ap_running;
  (*doc)["ap_ssid"] = s_ap_ssid;
  (*doc)["portal"] = s_http_running;
  (*doc)["fw_version"] = WATCH_FW_VERSION;
  (*doc)["imu"] = st.imu_available;
  (*doc)["steps"] = st.step_count;
  (*doc)["aod"] = st.aod_active;
  (*doc)["safe_mode"] = st.safe_mode;
  (*doc)["boot_strikes"] = st.boot_strikes;
  (*doc)["coredump"] = st.coredump_present;
  (*doc)["coredump_msg"] = ctx.coredump_summary != nullptr ? ctx.coredump_summary : "";
  (*doc)["reset_reason"] = ctx.reset_reason != nullptr ? ctx.reset_reason : "";
  (*doc)["dram_kb"] = st.free_dram_kb;
  (*doc)["heap_bytes"] = ESP.getFreeHeap();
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
  char snapshot[kLogRingCapacity][kLogLineBytes] = {};
  const size_t n = log_snapshot_oldest_first(snapshot, kLogRingCapacity);
  for (size_t i = 0; i < n; ++i) {
    arr.add(snapshot[i]);
  }
}

bool execute_and_queue_action(JsonString name, const PortalRuntimeContext& ctx,
                              PortalEvents* ev, const char** err_out,
                              int* http_status_out) {
  auto fail = [&](int status, const char* err) {
    if (http_status_out != nullptr) *http_status_out = status;
    if (err_out != nullptr) *err_out = err;
    return false;
  };
  if (name.isNull() || ev == nullptr) return fail(400, "invalid_action");

  struct SimpleMap {
    const char* name;
    PortalAction action;
  };
  static constexpr SimpleMap kSimpleActions[] = {
      {"beep", PortalAction::TestBeep},
      {"haptic", PortalAction::TestHaptic},
      {"el", PortalAction::ToggleEl},
      {"mode", PortalAction::CycleMode},
      {"forecast", PortalAction::CycleForecast},
      {"lap", PortalAction::ChronoLap},
      {"timer_toggle", PortalAction::TimerToggle},
      {"timer_reset", PortalAction::TimerReset},
      {"reset_steps", PortalAction::ResetSteps},
      {"portal_on", PortalAction::PortalOn},
      {"portal_off", PortalAction::PortalOff},
      {"seg_test", PortalAction::SegTest},
#if STOPWATCH_BENCH
      {"reset_perf", PortalAction::ResetPerf},
      {"chrono_start", PortalAction::BenchChronoStart},
      {"chrono_stop", PortalAction::BenchChronoStop},
      {"bench_clock", PortalAction::BenchModeClock},
#endif
  };
  for (const auto& m : kSimpleActions) {
    if (name == m.name) {
      if (!ev->enqueue_action(m.action)) return fail(503, "queue_full");
      return true;
    }
  }

  if (name == "reset_config") {
    if (ctx.config == nullptr) return fail(503, "unavailable");
    WatchConfig next = *ctx.config;
    if (!reset_watch_config_defaults(&next)) {
      return fail(500, "storage_failed");
    }
    if (!ev->enqueue_action(PortalAction::ResetConfig)) {
      return fail(503, "queue_full");
    }
    *ctx.config = next;
    return true;
  }

  if (name == "erase_coredump") {
    if (!erase_coredump()) {
      return fail(500, "storage_failed");
    }
    if (!ev->enqueue_action(PortalAction::EraseCoredump)) {
      return fail(503, "queue_full");
    }
    return true;
  }

  if (name == "alarm_toggle" || name == "alarm_hour" || name == "alarm_min") {
    if (ctx.config == nullptr) return fail(503, "unavailable");
    WatchConfig next = *ctx.config;
    PortalAction act = PortalAction::AlarmToggle;
    if (name == "alarm_toggle") {
      next.alarm_enabled = !next.alarm_enabled;
      act = PortalAction::AlarmToggle;
    } else if (name == "alarm_hour") {
      alarm_cycle_hour(&next);
      act = PortalAction::AlarmHour;
    } else {
      alarm_cycle_minute_step(&next, 5);
      act = PortalAction::AlarmMin;
    }
    if (!save_watch_config(next)) {
      return fail(500, "storage_failed");
    }
    if (!ev->enqueue_action(act)) {
      // Revert NVS on queue overflow to keep saved state consistent with runtime.
      save_watch_config(*ctx.config);
      return fail(503, "queue_full");
    }
    *ctx.config = next;
    return true;
  }

  return fail(400, "unknown_action");
}

bool apply_config_update(const char* json, size_t len, WatchConfig* cfg,
                         PortalEvents* ev, char* err_out, size_t err_size,
                         int* http_status_out) {
  if (json == nullptr || len == 0 || cfg == nullptr || ev == nullptr) {
    if (err_out != nullptr && err_size > 0) snprintf(err_out, err_size, "empty_payload");
    if (http_status_out != nullptr) *http_status_out = 400;
    return false;
  }
  const WatchConfig prev = *cfg;
  WatchConfig next = *cfg;
  if (!parse_watch_config_json(json, len, &next, true, err_out, err_size)) {
    if (http_status_out != nullptr) *http_status_out = 400;
    return false;
  }
  if (!save_watch_config(next)) {
    if (err_out != nullptr && err_size > 0) snprintf(err_out, err_size, "storage_failed");
    if (http_status_out != nullptr) *http_status_out = 500;
    return false;
  }
  if (!ev->enqueue_action(PortalAction::ApplyConfig)) {
    save_watch_config(prev);
    if (err_out != nullptr && err_size > 0) snprintf(err_out, err_size, "queue_full");
    if (http_status_out != nullptr) *http_status_out = 503;
    return false;
  }

  *cfg = next;
  if (!wifi_networks_equal(prev, next) ||
      strcmp(prev.timezone, next.timezone) != 0) {
    ev->network_changed = true;
  }
  if (!has_saved_wifi(next)) {
    ev->ssid_cleared = true;
  }
  if (prev.haptic_enabled != next.haptic_enabled ||
      prev.speaker_enabled != next.speaker_enabled ||
      prev.hourly_chime != next.hourly_chime ||
      prev.tilt_wake_enabled != next.tilt_wake_enabled) {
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
    if (!require_softap_client()) return;
    s_server.send_P(200, "text/html", kPortalHtml);
  });

  s_server.on("/api/status", HTTP_OPTIONS, []() {
    send_cors_headers();
    if (!require_softap_client()) return;
    s_server.send(204);
  });
  s_server.on("/api/status", HTTP_GET, []() {
    send_cors_headers();
    if (!require_session_auth()) return;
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
    if (!require_softap_client()) return;
    s_server.send(204);
  });
  s_server.on("/api/config", HTTP_GET, []() {
    send_cors_headers();
    if (!require_session_auth()) return;
    if (s_active_ctx == nullptr || s_active_ctx->config == nullptr) {
      s_server.send(503, "application/json", "{\"ok\":false}");
      return;
    }
    char buf[1024];
    if (!format_watch_config_json(*s_active_ctx->config, true, buf, sizeof(buf))) {
      s_server.send(500, "application/json", "{\"ok\":false}");
      return;
    }
    s_server.send(200, "application/json", buf);
  });
  s_server.on("/api/config", HTTP_POST, []() {
    send_cors_headers();
    if (!require_session_auth()) return;
    if (s_active_ctx == nullptr || s_active_ctx->config == nullptr ||
        s_active_events == nullptr) {
      s_server.send(503, "application/json", "{\"ok\":false}");
      return;
    }
    const String body = s_server.arg("plain");
    char err_msg[40] = "bad_json";
    int status = 400;
    if (!apply_config_update(body.c_str(), body.length(), s_active_ctx->config,
                             s_active_events, err_msg, sizeof(err_msg), &status)) {
      JsonDocument resp;
      resp["ok"] = false;
      resp["error"] = err_msg;
      String out;
      serializeJson(resp, out);
      s_server.send(status, "application/json", out);
      return;
    }
    log_push("Cfg updated via HTTP");
    s_server.send(200, "application/json", "{\"ok\":true}");
  });

  s_server.on("/api/logs", HTTP_OPTIONS, []() {
    send_cors_headers();
    if (!require_softap_client()) return;
    s_server.send(204);
  });
  s_server.on("/api/logs", HTTP_GET, []() {
    send_cors_headers();
    if (!require_session_auth()) return;
    JsonDocument doc;
    build_logs_json(&doc);
    String out;
    serializeJson(doc, out);
    s_server.send(200, "application/json", out);
  });

  s_server.on("/api/scan", HTTP_OPTIONS, []() {
    send_cors_headers();
    if (!require_softap_client()) return;
    s_server.send(204);
  });
  s_server.on("/api/scan", HTTP_GET, []() {
    send_cors_headers();
    if (!require_session_auth()) return;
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
    if (!require_softap_client()) return;
    s_server.send(204);
  });
  s_server.on("/api/action", HTTP_POST, []() {
    send_cors_headers();
    if (!require_session_auth()) return;
    if (s_active_ctx == nullptr || s_active_events == nullptr) {
      s_server.send(503, "application/json", "{\"ok\":false}");
      return;
    }
    JsonDocument doc;
    const String body = s_server.arg("plain");
    if (!parse_setup_json(body.c_str(), body.length(), doc) ||
        !doc["name"].is<JsonString>()) {
      s_server.send(400, "application/json", "{\"ok\":false,\"error\":\"invalid_action\"}");
      return;
    }
    const char* err_msg = "invalid_action";
    int status = 400;
    const bool ok = execute_and_queue_action(
        doc["name"].as<JsonString>(), *s_active_ctx, s_active_events,
        &err_msg, &status);
    if (ok) {
      s_server.send(200, "application/json", "{\"ok\":true}");
    } else {
      JsonDocument resp;
      resp["ok"] = false;
      resp["error"] = err_msg;
      String out;
      serializeJson(resp, out);
      s_server.send(status, "application/json", out);
    }
  });

  s_server.onNotFound([]() {
    send_cors_headers();
    if (!require_softap_client()) return;
    if (s_server.uri().startsWith("/api/")) {
      s_server.send(404, "application/json", "{\"ok\":false,\"error\":\"not_found\"}");
    } else {
      s_server.sendHeader("Location", "http://192.168.4.1/", true);
      s_server.send(302, "text/plain", "");
    }
  });
}

void send_serial_json(JsonDocument& resp) {
  Serial.print("@JSON:");
  serializeJson(resp, Serial);
  Serial.println();
}

void process_serial_line(const char* line, size_t len,
                         const PortalRuntimeContext& ctx, PortalEvents* ev) {
  if (line == nullptr || len < 2 || line[0] != '{') return;
  JsonDocument doc;
  if (!parse_setup_json(line, len, doc)) {
    Serial.println("@JSON:{\"ok\":false,\"error\":\"invalid_json\"}");
    return;
  }

  const JsonVariantConst req_id = doc["id"];
  const auto attach_id = [&](JsonDocument& resp) {
    if (!req_id.isNull()) {
      resp["id"] = req_id;
    }
  };

  const auto cmd = doc["cmd"].as<JsonString>();
  if (cmd == "ping") {
    JsonDocument resp;
    attach_id(resp);
    resp["ok"] = true;
    resp["cmd"] = "ping";
    resp["board"] = "M5StopWatch";
    send_serial_json(resp);
    return;
  }
#if STOPWATCH_BENCH
  if (cmd == "get_perf") {
    const auto pf = watch::bench::snapshot();
    JsonDocument resp;
    attach_id(resp);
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
    send_serial_json(resp);
    return;
  }
#endif
  if (cmd == "get_status" && ctx.state != nullptr) {
    JsonDocument resp;
    attach_id(resp);
    resp["cmd"] = "get_status";
    build_status_json(ctx, &resp);
    // Expose SoftAP passphrase and setup key strictly over direct USB Serial.
    if (s_ap_running && s_ap_pass[0] != '\0') {
      resp["ap_pass"] = s_ap_pass;
      resp["setup_key"] = s_setup_token;
    }
    send_serial_json(resp);
    return;
  }
  if (cmd == "get_config" && ctx.config != nullptr) {
    JsonDocument resp;
    attach_id(resp);
    resp["cmd"] = "get_config";
    char cfg_buf[1024];
    if (format_watch_config_json(*ctx.config, true, cfg_buf, sizeof(cfg_buf))) {
      resp["ok"] = true;
      resp["config"] = serialized(cfg_buf);
    } else {
      resp["ok"] = false;
      resp["error"] = "format_failed";
    }
    send_serial_json(resp);
    return;
  }
  if (cmd == "set_config" && ctx.config != nullptr) {
    String cfg_json;
    if (doc["config"].is<JsonObject>()) {
      serializeJson(doc["config"], cfg_json);
    } else {
      cfg_json = String(line, len);
    }
    char err_msg[40] = "invalid_config";
    const bool ok = apply_config_update(cfg_json.c_str(), cfg_json.length(),
                                        ctx.config, ev, err_msg, sizeof(err_msg),
                                        nullptr);
    if (ok) log_push("Cfg saved via USB");
    JsonDocument resp;
    attach_id(resp);
    resp["ok"] = ok;
    resp["cmd"] = "set_config";
    if (!ok) resp["error"] = err_msg;
    send_serial_json(resp);
    return;
  }
  if (cmd == "get_logs") {
    JsonDocument resp;
    attach_id(resp);
    resp["cmd"] = "get_logs";
    build_logs_json(&resp);
    send_serial_json(resp);
    return;
  }
  if (cmd == "action") {
    const auto supplied_name = doc["name"].as<JsonString>();
    const auto name = supplied_name.isNull() ? JsonString("") : supplied_name;
    const char* err_msg = "invalid_action";
    const bool ok =
        execute_and_queue_action(name, ctx, ev, &err_msg, nullptr);
    JsonDocument resp;
    attach_id(resp);
    resp["ok"] = ok;
    resp["cmd"] = "action";
    resp["name"] = name;
    if (!ok) resp["error"] = err_msg;
    send_serial_json(resp);
    return;
  }
  JsonDocument resp;
  attach_id(resp);
  resp["ok"] = false;
  resp["error"] = "unknown_cmd";
  resp["cmd"] = cmd.isNull() ? JsonString("") : cmd;
  send_serial_json(resp);
}

}  // namespace

bool start_portal(bool start_softap) {
  // Never expose setup HTTP server solely on the station interface.
  if (!start_softap) {
    return false;
  }

  uint8_t mac[6] = {};
  WiFi.macAddress(mac);
  snprintf(s_ap_ssid, sizeof(s_ap_ssid), "%s-%02X%02X",
           WATCH_AP_PREFIX, mac[4], mac[5]);

  if (!s_ap_running) {
    const wifi_mode_t prev_mode = WiFi.getMode();
    const bool keep_sta = (prev_mode & WIFI_MODE_STA) != 0;
    run_pre_ap_scan();
    generate_random_code(s_ap_pass, 8);
    generate_random_code(s_setup_token, 8);

    WiFi.mode(keep_sta ? WIFI_AP_STA : WIFI_AP);
    WiFi.softAPConfig(IPAddress(192, 168, 4, 1), IPAddress(192, 168, 4, 1),
                      IPAddress(255, 255, 255, 0));
    if (!WiFi.softAP(s_ap_ssid, s_ap_pass)) {
      memset(s_ap_pass, 0, sizeof(s_ap_pass));
      memset(s_setup_token, 0, sizeof(s_setup_token));
      WiFi.enableAP(false);
      if (!keep_sta) WiFi.mode(WIFI_OFF);
      log_push("AP start failed");
      return false;
    }
    s_dns.start(kDnsPort, "*", WiFi.softAPIP());
    s_ap_running = true;
    log_push_fmt("AP up: %s", s_ap_ssid);
  }

  if (!s_routes_registered) {
    handle_http_routes();
    static const char* kCollectHeaders[] = {"X-Setup-Token"};
    s_server.collectHeaders(kCollectHeaders, 1);
    s_routes_registered = true;
  }
  if (!s_http_running) {
    s_server.begin();
    s_http_running = true;
    log_push("Portal: 192.168.4.1");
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
    WiFi.enableAP(false);
    s_ap_running = false;
  }
  memset(s_ap_pass, 0, sizeof(s_ap_pass));
  memset(s_setup_token, 0, sizeof(s_setup_token));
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

const char* portal_password() {
  return s_ap_pass;
}

const char* portal_setup_key() {
  return s_setup_token;
}

void portal_address(char* out, size_t out_size) {
  if (out == nullptr || out_size == 0) return;
  if (s_ap_running) {
    snprintf(out, out_size, "%s", WiFi.softAPIP().toString().c_str());
  } else {
    snprintf(out, out_size, "%s", "offline");
  }
}

PortalEvents poll_portal_and_serial(const PortalRuntimeContext& ctx) {
  PortalEvents ev = s_pending_events;
  s_pending_events = PortalEvents{};

  s_active_ctx = &ctx;
  s_active_events = &ev;
  if (s_ap_running) {
    s_dns.processNextRequest();
  }
  if (s_http_running) {
    s_server.handleClient();
  }
  s_active_ctx = nullptr;
  s_active_events = nullptr;

  while (Serial.available() > 0) {
    const int ch = Serial.read();
    if (ch < 0) break;
    if (ch == '\n') {
      if (s_serial_len > 0 && s_serial_buf[s_serial_len - 1] == '\r') {
        --s_serial_len;
      }
      if (!s_serial_overflow && s_serial_len > 0 && s_serial_len <= kSerialRequestMax) {
        s_serial_buf[s_serial_len] = '\0';
        process_serial_line(s_serial_buf, s_serial_len, ctx, &ev);
      }
      s_serial_len = 0;
      s_serial_overflow = false;
      continue;
    }
    if (s_serial_overflow) continue;
    if (s_serial_len == sizeof(s_serial_buf)) {
      s_serial_overflow = true;
      continue;
    }
    s_serial_buf[s_serial_len++] = static_cast<char>(ch);
  }
  return ev;
}

}  // namespace hw
}  // namespace watch

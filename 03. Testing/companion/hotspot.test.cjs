const assert = require('node:assert/strict');
const { existsSync } = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright-core');

const watchUrl = 'http://192.168.4.1';
const ownerHub = pathToFileURL(path.resolve(__dirname, '../../quick-reference.html')).href;

test('the owner hub can reconnect after a rejected hotspot key', async () => {
  const executablePath = process.env.STOPWATCH_CHROME || [
    process.env.ProgramFiles && path.join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'),
    process.env['ProgramFiles(x86)'] && path.join(process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe')
  ].find(candidate => candidate && existsSync(candidate));
  assert.ok(executablePath, 'Install Chrome or Edge, or set STOPWATCH_CHROME.');
  const browser = await chromium.launch({ executablePath });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const requests = [];
    let currentKey = 'FIRST-KEY';
    let rejectionStatus = 401;
    let rejectionError = null;
    let battery = 67;
    let pendingOldRequests;
    await page.route(watchUrl + '/api/**', async route => {
      const request = route.request();
      const endpoint = new URL(request.url()).pathname;
      const token = request.headers()['x-setup-token'];
      const method = request.method();
      const headers = {
        'access-control-allow-origin': '*',
        'access-control-allow-headers': 'x-setup-token,content-type',
        'access-control-allow-methods': 'GET,POST,OPTIONS'
      };
      if (method === 'OPTIONS') return route.fulfill({ status: 204, headers });
      requests.push({ method, endpoint, token });
      if (pendingOldRequests && token === 'NEW-KEY') await pendingOldRequests;
      if (token !== currentKey) {
        const body = rejectionError ? { ok: false, error: rejectionError } : { ok: false };
        return route.fulfill({ status: rejectionStatus, headers, json: body });
      }
      const data = {
        '/api/status': { ok: true, bat_valid: true, bat_pct: battery, bat_mv: 4000, coredump: true },
        '/api/config': { ok: true, config: { city: 'TEST' } },
        '/api/scan': { ok: true, aps: [] },
        '/api/logs': { ok: true, logs: [`session ${battery}`] },
        '/api/action': { ok: true }
      }[endpoint];
      return route.fulfill({ headers, json: data });
    });
    await page.goto(ownerHub);

    const setup = page.getByRole('tab', { name: 'Configure Watch' });
    const live = page.getByRole('tab', { name: 'Live Status & Logs' });
    const button = name => page.getByRole('button', { name, exact: true });
    const connect = async key => {
      await setup.click();
      await page.locator('#http-token').fill(key);
      await page.locator('button[onclick="connectHttp()"]').click();
    };
    const waitForText = (id, text) => page.waitForFunction(
      ([elementId, expected]) => document.getElementById(elementId).textContent.includes(expected),
      [id, text]
    );

    await connect(currentKey);
    await live.click();
    await waitForText('live-logs', 'session 67');
    assert.match(await page.locator('#t-bat').textContent(), /^67%/);

    currentKey = 'NEW-KEY';
    battery = 82;
    await button('Refresh Telemetry & Logs').click();
    await waitForText('conn-badge', 'Not connected');
    assert.equal(await page.locator('#http-token').inputValue(), '');
    assert.equal(await page.locator('#t-bat').textContent(), '--');
    assert.match(await page.locator('#live-logs').textContent(), /Enter the Setup Key/);
    assert.equal(await page.locator('#btn-erase-core').isVisible(), false);

    const requestCount = requests.length;
    await button('Test Beep').click();
    await setup.click();
    await button('Save Directly to Watch').click();
    assert.equal(requests.length, requestCount);
    assert.equal(await page.locator('#header-preview').isVisible(), true);

    rejectionStatus = 403;
    rejectionError = 'ap_only';
    await connect('KEEP-THIS-KEY');
    await waitForText('setup-msg', 'SoftAP');
    assert.equal(await page.locator('#http-token').inputValue(), 'KEEP-THIS-KEY');

    rejectionError = null;
    await connect('WRONG-KEY');
    await page.waitForFunction(() => document.getElementById('http-token').value === '');
    await connect(currentKey);
    await live.click();
    await waitForText('live-logs', 'session 82');
    await button('Test Beep').click();
    await waitForText('setup-msg', 'Sent watch command: beep');
    assert.ok(requests.some(request =>
      request.endpoint === '/api/action' && request.method === 'POST' && request.token === currentKey
    ));

    let releaseOldRequests;
    pendingOldRequests = new Promise(resolve => { releaseOldRequests = resolve; });
    const oldRequest = page.waitForRequest(request =>
      request.url() === watchUrl + '/api/status' && request.headers()['x-setup-token'] === currentKey
    );
    await button('Refresh Telemetry & Logs').click();
    await oldRequest;
    currentKey = 'NEXT-KEY';
    battery = 91;
    await connect(currentKey);
    await live.click();
    await waitForText('live-logs', 'session 91');
    const lateRejection = page.waitForResponse(response => response.status() === 403);
    releaseOldRequests();
    await lateRejection;
    assert.match(await page.locator('#conn-badge').textContent(), /^HTTP/);
    assert.match(await page.locator('#t-bat').textContent(), /^91%/);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test('the owner hub manages multiple saved Wi-Fi networks safely', async () => {
  const executablePath = process.env.STOPWATCH_CHROME || [
    process.env.ProgramFiles && path.join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'),
    process.env['ProgramFiles(x86)'] && path.join(process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe')
  ].find(candidate => candidate && existsSync(candidate));
  assert.ok(executablePath, 'Install Chrome or Edge, or set STOPWATCH_CHROME.');
  const browser = await chromium.launch({ executablePath });
  try {
    const page = await browser.newPage();
    const errors = [];
    let savedBody = null;
    page.on('pageerror', error => errors.push(error.message));
    await page.route(watchUrl + '/api/**', async route => {
      const request = route.request();
      const endpoint = new URL(request.url()).pathname;
      const headers = {
        'access-control-allow-origin': '*',
        'access-control-allow-headers': 'x-setup-token,content-type',
        'access-control-allow-methods': 'GET,POST,OPTIONS'
      };
      if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers });
      if (endpoint === '/api/config' && request.method() === 'POST') {
        savedBody = JSON.parse(request.postData());
        return route.fulfill({ headers, json: { ok: true } });
      }
      const data = {
        '/api/status': { ok: true, bat_valid: true, bat_pct: 80, bat_mv: 4050, wifi: true, wifi_ssid: 'Home<1>', ip: '192.168.1.5', rssi: -55, wifi_count: 2 },
        '/api/config': {
          ok: true,
          city: 'ZURICH',
          ssid: 'Home<1>',
          wifi_set: true,
          wifi_networks: [
            { ssid: 'Home<1>', has_pass: true },
            { ssid: 'OldHouse', has_pass: true }
          ]
        },
        '/api/scan': { ok: true, aps: [] },
        '/api/logs': { ok: true, logs: ['ok'] }
      }[endpoint];
      return route.fulfill({ headers, json: data });
    });
    await page.goto(ownerHub);
    await page.getByRole('tab', { name: 'Configure Watch' }).click();
    await page.locator('#http-token').fill('TEST-KEY');
    await page.locator('button[onclick="connectHttp()"]').click();
    await page.waitForFunction(() => document.getElementById('wifi-list').textContent.includes('Home<1>'));
    assert.equal(await page.locator('#wifi-list').innerHTML().then(h => h.includes('<1>')), false);
    assert.match(await page.locator('#t-wifi').textContent(), /Home<1>/);

    await page.getByRole('button', { name: 'Remove OldHouse', exact: true }).click();
    await page.locator('#cfg-ssid').fill('SecondHouse');
    await page.locator('#cfg-pass').fill('NewHouseKey!');
    await page.getByRole('button', { name: 'Add / Update Network', exact: true }).click();
    await page.locator('#btn-save-watch').click();
    await page.waitForFunction(() => document.getElementById('setup-msg').textContent.includes('Saved persistently'));

    assert.deepEqual(savedBody.wifi_networks, [
      { ssid: 'Home<1>', clear_pass: false },
      { ssid: 'SecondHouse', clear_pass: false, pass: 'NewHouseKey!' }
    ]);

    // Edit existing network password on the same SSID, then rename it without carrying old password.
    await page.getByRole('button', { name: 'Edit SecondHouse', exact: true }).click();
    await page.locator('#cfg-pass').fill('UpdatedKey!');
    await page.getByRole('button', { name: 'Update #2', exact: true }).click();
    await page.getByRole('button', { name: 'Edit SecondHouse', exact: true }).click();
    await page.locator('#cfg-ssid').fill('RenamedHouse');
    await page.locator('#cfg-pass').fill('');
    await page.getByRole('button', { name: 'Update #2', exact: true }).click();

    // Pick a city from the world presets dropdown and verify label, coordinates & timezone.
    await page.locator('#cfg-city-preset').selectOption({ label: 'Lisbon (PT)' });
    assert.equal(await page.locator('#cfg-city').inputValue(), 'LISBON');
    assert.equal(await page.locator('#hero-city').textContent(), 'LISBON');
    assert.equal(await page.locator('#cfg-tz').inputValue(), 'WET0WEST,M3.5.0/1,M10.5.0');
    assert.equal(await page.locator('#cfg-lat').inputValue(), '38.7223');
    assert.equal(await page.locator('#cfg-lon').inputValue(), '-9.1393');

    await page.locator('#btn-save-watch').click();
    await page.waitForFunction(() => document.getElementById('setup-msg').textContent.includes('Saved persistently'));
    assert.deepEqual(savedBody.wifi_networks, [
      { ssid: 'Home<1>', clear_pass: false },
      { ssid: 'RenamedHouse', clear_pass: true }
    ]);

    // Toggle Dark / Light theme cleanly and verify state + aria-pressed.
    const themeBtn = page.locator('#btn-theme');
    const firstPressed = await themeBtn.getAttribute('aria-pressed');
    await themeBtn.click();
    const afterFirst = await page.evaluate(() => document.documentElement.dataset.theme);
    assert.equal(afterFirst, firstPressed === 'true' ? 'light' : 'dark');
    assert.equal(await themeBtn.getAttribute('aria-pressed'), afterFirst === 'dark' ? 'true' : 'false');
    await themeBtn.click();
    const afterSecond = await page.evaluate(() => document.documentElement.dataset.theme);
    assert.equal(afterSecond, afterFirst === 'dark' ? 'light' : 'dark');
    assert.equal(await themeBtn.getAttribute('aria-pressed'), afterSecond === 'dark' ? 'true' : 'false');

    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test('the owner hub supports geolocation, passwordless backup/restore, dirty state, auto-refresh, and log download', async () => {
  const executablePath = process.env.STOPWATCH_CHROME || [
    process.env.ProgramFiles && path.join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'),
    process.env['ProgramFiles(x86)'] && path.join(process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe')
  ].find(candidate => candidate && existsSync(candidate));
  assert.ok(executablePath, 'Install Chrome or Edge, or set STOPWATCH_CHROME.');
  const browser = await chromium.launch({ executablePath });
  try {
    const page = await browser.newPage({ acceptDownloads: true });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => {
      Object.defineProperty(navigator, 'geolocation', {
        configurable: true,
        value: {
          getCurrentPosition: success => success({ coords: { latitude: 38.722345, longitude: -9.139312 } })
        }
      });
    });
    await page.route(watchUrl + '/api/**', async route => {
      const request = route.request();
      const endpoint = new URL(request.url()).pathname;
      const headers = {
        'access-control-allow-origin': '*',
        'access-control-allow-headers': 'x-setup-token,content-type',
        'access-control-allow-methods': 'GET,POST,OPTIONS'
      };
      if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers });
      if (endpoint === '/api/config' && request.method() === 'POST') {
        return route.fulfill({ headers, json: { ok: true } });
      }
      const data = {
        '/api/status': { ok: true, bat_valid: true, bat_pct: 77, bat_mv: 4000, wifi: false, wifi_count: 1 },
        '/api/config': {
          ok: true,
          city: 'ZURICH',
          tz: 'CET-1CEST,M3.5.0,M10.5.0/3',
          lat: 47.3769,
          lon: 8.5417,
          ssid: 'HomeNet',
          wifi_set: true,
          wifi_networks: [{ ssid: 'HomeNet', has_pass: true }]
        },
        '/api/scan': { ok: true, aps: [] },
        '/api/logs': { ok: true, logs: ['boot ok', 'wifi ready'] }
      }[endpoint];
      return route.fulfill({ headers, json: data });
    });

    await page.goto(ownerHub);
    await page.getByRole('tab', { name: 'Configure Watch' }).click();
    await page.locator('#http-token').fill('TEST-KEY');
    await page.locator('button[onclick="connectHttp()"]').click();
    await page.waitForFunction(() => document.getElementById('wifi-list').textContent.includes('HomeNet'));

    // Clean immediately after reading from watch.
    assert.equal(await page.locator('#dirty-badge').isVisible(), false);

    // Geolocation fills lat/lon and marks dirty.
    await page.locator('#btn-geo').click();
    assert.equal(await page.locator('#cfg-lat').inputValue(), '38.7223');
    assert.equal(await page.locator('#cfg-lon').inputValue(), '-9.1393');
    assert.equal(await page.locator('#dirty-badge').isVisible(), true);
    assert.match(await page.locator('#btn-save-watch').textContent(), /\*$/);

    // Backup strictly strips typed Wi-Fi passwords.
    await page.locator('#cfg-ssid').fill('SecretNet');
    await page.locator('#cfg-pass').fill('NeverExportMe!');
    const backup = await page.evaluate(() => buildSanitizedBackup());
    assert.equal(JSON.stringify(backup).includes('NeverExportMe!'), false);
    assert.equal(backup.wifi_networks.every(n => !('pass' in n) && !('password' in n)), true);

    // Import updates settings, marks dirty, and retains saved password flag for matching SSID.
    await page.locator('#cfg-import-file').setInputFiles({
      name: 'backup.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify({
        city: 'GENEVA',
        lat: 46.2044,
        lon: 6.1432,
        tz: 'CET-1CEST,M3.5.0,M10.5.0/3',
        wifi_networks: [{ ssid: 'HomeNet', clear_pass: false }]
      }))
    });
    await page.waitForFunction(() => document.getElementById('cfg-city').value === 'GENEVA');
    assert.match(await page.locator('#wifi-list').textContent(), /Password saved/);
    assert.equal(await page.locator('#dirty-badge').isVisible(), true);

    // Save clears dirty badge.
    await page.locator('#btn-save-watch').click();
    await page.waitForFunction(() => document.getElementById('setup-msg').textContent.includes('Saved persistently'));
    assert.equal(await page.locator('#dirty-badge').isVisible(), false);

    // Tab 3 Auto-Refresh toggle + Download Logs.
    await page.getByRole('tab', { name: 'Live Status & Logs' }).click();
    const autoBtn = page.locator('#btn-auto-refresh');
    await autoBtn.click();
    assert.equal(await autoBtn.getAttribute('aria-pressed'), 'true');
    assert.equal(await autoBtn.textContent(), 'Auto-Refresh: ON (2s)');
    await autoBtn.click();
    assert.equal(await autoBtn.getAttribute('aria-pressed'), 'false');
    const [dl] = await Promise.all([
      page.waitForEvent('download'),
      page.locator('#btn-download-logs').click()
    ]);
    assert.match(dl.suggestedFilename(), /^casio-watch-logs-.*\.txt$/);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

"""tools/qa_capture.py — Multi-viewport visual QA capture & layout hygiene checks.

Produces 6 screenshots in ``qa_screenshots/``:
  01_watch_idle.png        — 468x468 round RGBA (transparent corners) idle dial
  02_watch_running.png     — 468x468 round RGBA (transparent corners) running dial
  03_watch_paused.png      — 468x468 round RGBA (transparent corners) paused dial
  04_quick_reference.png   — 1120x850 printable offline owner card
  05_companion_mobile.png  — 390x844 @ 2x setup companion (mocked connected watch)
  06_companion_desktop.png — 1280x800 @ 1x setup companion (mocked connected watch)

When ``--lvgl-dir <path>`` is supplied (e.g. downloaded from CI artifact
``lvgl-captures``), ``01..03`` are imported from the authentic LVGL 9.6
``idle.png``, ``running.png``, and ``paused.png`` captures.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import shutil
import socketserver
import struct
import sys
import threading
import zlib
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import lvgl_replay  # noqa: E402
import png_inspect  # noqa: E402

ROOT = TOOLS_DIR.parent
QA_DIR = ROOT / "qa_screenshots"

DIAL_STATES = (
    ("01_watch_idle.png", "idle", "00:00.0", "PAUSED", "A  Start", False),
    ("02_watch_running.png", "running", "00:01.2", "RUNNING", "A  Pause", True),
    ("03_watch_paused.png", "paused", "00:01.7", "PAUSED", "A  Start", False),
)

SERIAL_MOCK_JS = """(() => {
  const hello = {
    protocol: 1,
    minBrightness: 16,
    maxBrightness: 255,
    brightness: 196,
    settingsWritable: true,
  };
  const diagnostics = {
    batteryPercent: 86,
    batteryMv: 4060,
    vbusMv: 5080,
    charging: true,
    freeDramBytes: 41000,
    freePsramBytes: 8386215,
    psramBytes: 8388608,
    panelWidth: 468,
    panelHeight: 468,
    displayFallback: false,
    touchCapable: true,
    profile: "setup-ap",
    boardRev: "C152",
  };
  const encoder = new TextEncoder();
  const decoder = new TextDecoder();
  let readController = null;
  const port = new EventTarget();
  port.open = async () => {
    port.readable = new ReadableStream({ start(c) { readController = c; } });
    port.writable = new WritableStream({
      write(data) {
        const line = decoder.decode(data);
        const cmd = JSON.parse(line.slice(4));
        const payload = cmd.cmd === "hello" ? hello : diagnostics;
        const reply = "SW1 " + JSON.stringify({ id: cmd.id, ok: true, data: payload }) + "\\n";
        readController.enqueue(encoder.encode(reply));
      },
    });
  };
  port.close = async () => {};
  Object.defineProperty(navigator, "serial", {
    configurable: true,
    value: { requestPort: async () => port },
  });
})();"""

DIAL_CANVAS_HTML = """<!doctype html>
<html><body style="margin:0;background:transparent;">
<canvas id="c" width="468" height="468"></canvas>
<script>
window.drawWatch = (timeText, statusText, primaryLabel, isRunning) => {
  const canvas = document.getElementById("c");
  const ctx = canvas.getContext("2d");
  const size = 468;
  const cx = size / 2;
  const cy = size / 2;
  ctx.clearRect(0, 0, size, size);

  ctx.fillStyle = "#000000";
  ctx.fillRect(0, 0, size, size);

  ctx.beginPath();
  ctx.arc(cx, cy, (size - 4) / 2, 0, Math.PI * 2);
  ctx.fillStyle = "#101418";
  ctx.fill();
  ctx.lineWidth = 2;
  ctx.strokeStyle = "#2c343a";
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.textBaseline = "middle";

  ctx.fillStyle = "#a4a9ad";
  ctx.font = "600 16px 'Segoe UI', system-ui, sans-serif";
  const heading = "S T O P W A T C H";
  ctx.fillText(heading, cx, cy - Math.round(size * 28 / 100));

  ctx.fillStyle = "#f4f4ed";
  ctx.font = "700 48px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText(timeText, cx, cy - Math.round(size * 7 / 100));

  ctx.fillStyle = isRunning ? "#c8f690" : "#a4a9ad";
  ctx.font = "700 16px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText(statusText.split("").join(" "), cx, cy + Math.round(size * 4 / 100));

  const btnW = Math.round(size * 29 / 100);
  const btnH = Math.round(size * 12 / 100);
  const btnY = cy + Math.round(size * 22 / 100) - btnH / 2;
  const off = Math.round(size * 16 / 100);

  const pill = (xCenter, bg, fg, label) => {
    const x = xCenter - btnW / 2;
    const r = btnH / 2;
    ctx.beginPath();
    ctx.roundRect(x, btnY, btnW, btnH, r);
    ctx.fillStyle = bg;
    ctx.fill();
    ctx.fillStyle = fg;
    ctx.font = "700 20px 'Segoe UI', system-ui, sans-serif";
    ctx.fillText(label, xCenter, btnY + btnH / 2 + 1);
  };

  pill(cx - off, "#c8f690", "#172013", primaryLabel);
  pill(cx + off, "#2b333a", "#f4f4ed", "B  Reset");

  return Array.from(ctx.getImageData(0, 0, size, size).data);
};
</script>
</body></html>
"""


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


def _start_server(directory: Path) -> tuple[socketserver.TCPServer, int]:
    handler = functools.partial(_QuietHandler, directory=str(directory))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, port


def _write_round_rgba_png(path: Path, rgba_bytes: bytes, size: int = 468) -> None:
    expected = size * size * 4
    if len(rgba_bytes) != expected:
        raise ValueError(f"Expected {expected} RGBA bytes, got {len(rgba_bytes)}")
    mask = lvgl_replay.circular_alpha_mask(size)
    masked = bytearray(rgba_bytes)
    for idx, alpha in enumerate(mask):
        out = idx * 4
        if alpha == 0:
            masked[out:out + 4] = b"\x00\x00\x00\x00"
        elif alpha < 255:
            masked[out + 3] = min(masked[out + 3], alpha)
    stride = size * 4
    scanlines = b"".join(b"\x00" + bytes(masked[s:s + stride]) for s in range(0, len(masked), stride))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + lvgl_replay.png_chunk(b"IHDR", header)
        + lvgl_replay.png_chunk(b"IDAT", zlib.compress(scanlines))
        + lvgl_replay.png_chunk(b"IEND", b"")
    )


def _verify_round_rgba_png(path: Path) -> None:
    png_inspect.verify_round_rgba_png(path, size=468)


def _assert_layout_hygiene(page: Page, label: str) -> None:
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 0, f"{label}: horizontal overflow of {overflow}px"

    undersized = page.evaluate(
        """() => {
            const bad = [];
            document.querySelectorAll('button, a[href], input, select, summary').forEach((el) => {
                const style = getComputedStyle(el);
                if (style.display === 'none' || style.visibility === 'hidden') return;
                if (el.closest('[hidden]')) return;
                const r = el.getBoundingClientRect();
                if (r.width === 0 || r.height === 0) return;
                if (r.width < 43.5 || r.height < 43.5) {
                    const desc = el.id || el.getAttribute('aria-label') || el.textContent.trim() || el.tagName.toLowerCase();
                    bad.push(`${el.tagName.toLowerCase()}:${desc}:${Math.round(r.width)}x${Math.round(r.height)}`);
                }
            });
            return bad;
        }"""
    )
    assert not undersized, f"{label}: undersized interactive tap targets (<44px): {undersized}"


def capture_all(*, lvgl_dir: Path | None = None, out_dir: Path = QA_DIR, skip_dials: bool = False) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    httpd, port = _start_server(ROOT)
    base_url = f"http://127.0.0.1:{port}"
    errors: list[str] = []

    def _wire_errors(page: Page, tag: str) -> None:
        page.on("pageerror", lambda e: errors.append(f"{tag} pageerror: {e}"))
        page.on(
            "console",
            lambda m: errors.append(f"{tag} console.{m.type}: {m.text}") if m.type == "error" else None,
        )

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()

            # 1-3. Round 468x468 StopWatch dials (authentic LVGL artifact if provided, else canvas mirror)
            if skip_dials:
                for out_name, *_ in DIAL_STATES:
                    _verify_round_rgba_png(out_dir / out_name)
            elif lvgl_dir is not None:
                for out_name, src_stem, *_ in DIAL_STATES:
                    src = lvgl_dir / f"{src_stem}.png"
                    if not src.is_file():
                        raise ValueError(f"Missing LVGL capture: {src}")
                    dst = out_dir / out_name
                    shutil.copyfile(src, dst)
                    _verify_round_rgba_png(dst)
            else:
                ctx = browser.new_context(viewport={"width": 468, "height": 468}, device_scale_factor=1)
                page = ctx.new_page()
                _wire_errors(page, "watch-dials")
                page.set_content(DIAL_CANVAS_HTML, wait_until="load")
                for out_name, _stem, time_text, status_text, primary_label, is_running in DIAL_STATES:
                    rgba = page.evaluate(
                        "([t, s, p, r]) => window.drawWatch(t, s, p, r)",
                        [time_text, status_text, primary_label, is_running],
                    )
                    dst = out_dir / out_name
                    _write_round_rgba_png(dst, bytes(rgba))
                    _verify_round_rgba_png(dst)
                ctx.close()

            # 4. Printable Quick Reference Card (1120x850 @ 1x + multi-viewport sweep)
            for vw, vh in ((360, 800), (390, 844), (768, 1024), (1024, 768), (1120, 850), (1440, 900)):
                ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=1)
                page = ctx.new_page()
                _wire_errors(page, f"quick-reference-{vw}")
                page.goto(f"{base_url}/quick-reference.html", wait_until="load")
                page.wait_for_timeout(100)
                _assert_layout_hygiene(page, f"quick-reference-{vw}")
                if (vw, vh) == (1120, 850):
                    page.screenshot(path=str(out_dir / "04_quick_reference.png"))
                ctx.close()

            # 4b. Companion multi-viewport sweep (disconnected + connected: 360/390/768/1024/1440)
            for vw, vh in ((360, 800), (768, 1024), (1024, 768), (1440, 900)):
                ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=1)
                page = ctx.new_page()
                _wire_errors(page, f"companion-sweep-{vw}")
                page.add_init_script(SERIAL_MOCK_JS)
                page.goto(f"{base_url}/companion/index.html", wait_until="load")
                _assert_layout_hygiene(page, f"companion-disconnected-{vw}")
                page.click("#connect")
                expect(page.locator("#status")).to_have_text("Watch connected.")
                _assert_layout_hygiene(page, f"companion-connected-{vw}")
                ctx.close()

            # 4c. Offline Firmware Selector sweep (360/390/768/1024/1440, light+dark, focus, reduced motion, 0 external requests)
            selector_file = ROOT / "04. Documentation" / "firmware-selector.html"
            if selector_file.is_file():
                for idx, (vw, vh) in enumerate(((360, 800), (390, 844), (768, 1024), (1024, 768), (1440, 900))):
                    scheme = "dark" if idx % 2 == 1 else "light"
                    reduced = "reduce" if idx == 0 else "no-preference"
                    ctx = browser.new_context(
                        viewport={"width": vw, "height": vh},
                        device_scale_factor=1,
                        color_scheme=scheme,
                        reduced_motion=reduced,
                    )
                    page = ctx.new_page()
                    _wire_errors(page, f"firmware-selector-{vw}")
                    external_reqs: list[str] = []
                    page.on(
                        "request",
                        lambda req, ext=external_reqs: ext.append(req.url)
                        if not req.url.startswith((base_url, "data:", "blob:"))
                        else None,
                    )
                    page.goto(f"{base_url}/04.%20Documentation/firmware-selector.html", wait_until="load")
                    _assert_layout_hygiene(page, f"firmware-selector-{vw}")
                    assert not external_reqs, f"firmware-selector-{vw}: external HTTP requests: {external_reqs}"
                    if vw == 390:
                        page.keyboard.press("Tab")
                        focused_tag = page.evaluate("document.activeElement?.tagName")
                        assert focused_tag in {"A", "INPUT", "BUTTON"}, f"Unexpected Tab focus target: {focused_tag}"
                        for box_id, expected_env in (
                            ("#need-touch", "m5stack-stopwatch-lvgl"),
                            ("#need-power", "m5stack-stopwatch-power"),
                            ("#need-usb", "m5stack-stopwatch-setup"),
                            ("#need-ap", "m5stack-stopwatch-setup-ap"),
                        ):
                            page.click("#reset-needs")
                            page.click(box_id)
                            expect(page.locator("#rec-env")).to_have_text(expected_env)
                        page.click("#need-touch")
                        expect(page.locator("#rec-warning")).to_be_visible()
                        page.click("#reset-needs")
                        expect(page.locator("#rec-env")).to_have_text("m5stack-stopwatch")
                    ctx.close()

            # 5. Setup Companion Mobile (390x844 @ 2x, mocked connected watch)
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            page = ctx.new_page()
            _wire_errors(page, "companion-mobile")
            page.add_init_script(SERIAL_MOCK_JS)
            page.goto(f"{base_url}/companion/index.html", wait_until="load")
            page.click("#connect")
            expect(page.locator("#status")).to_have_text("Watch connected.")
            page.wait_for_timeout(150)
            _assert_layout_hygiene(page, "companion-mobile")
            page.screenshot(path=str(out_dir / "05_companion_mobile.png"))
            ctx.close()

            # 6. Setup Companion Desktop (1280x800 @ 1x, mocked connected watch)
            ctx = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=1)
            page = ctx.new_page()
            _wire_errors(page, "companion-desktop")
            page.add_init_script(SERIAL_MOCK_JS)
            page.goto(f"{base_url}/companion/index.html", wait_until="load")
            page.click("#connect")
            expect(page.locator("#status")).to_have_text("Watch connected.")
            page.wait_for_timeout(150)
            _assert_layout_hygiene(page, "companion-desktop")
            page.screenshot(path=str(out_dir / "06_companion_desktop.png"))
            ctx.close()

            browser.close()
    finally:
        httpd.shutdown()

    if errors:
        print("QA CAPTURE ERRORS:", json.dumps(errors, indent=2), file=sys.stderr)
        return 1
    print(f"QA CAPTURE PASSED: 6 screenshots saved to {out_dir}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--lvgl-dir",
        type=Path,
        default=None,
        help="Optional directory with authentic LVGL replay PNGs (idle.png, running.png, paused.png).",
    )
    parser.add_argument(
        "--skip-dials",
        action="store_true",
        help="Keep existing 01..03 dial PNGs (e.g. authentic CI LVGL renders) and refresh 04..06 only.",
    )
    parser.add_argument("--out-dir", type=Path, default=QA_DIR)
    args = parser.parse_args(argv)
    lvgl = args.lvgl_dir.resolve() if args.lvgl_dir is not None else None
    return capture_all(lvgl_dir=lvgl, out_dir=args.out_dir.resolve(), skip_dials=args.skip_dials)


if __name__ == "__main__":
    raise SystemExit(main())

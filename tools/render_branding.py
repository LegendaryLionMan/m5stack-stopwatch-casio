"""tools/render_branding.py — Generate 1120x360 @ 2x 04. Documentation/header-banner.png.

Renders a crisp, deterministic dark-midnight & glowing-gold hero banner with an
authentic round 468x468 M5Stack StopWatch C152 dial on the right matching
``02. Implementation/firmware/src/modules/display_view.cpp``.

Uses Python Playwright when available and falls back to headless Chrome/Edge
via ``check_owner_card.browser_path()``.
"""
from __future__ import annotations

import argparse
import base64
import html
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

ROOT = TOOLS_DIR.parent
DEFAULT_CONFIG_PATH = ROOT / "tools" / "branding.json"
DEFAULT_OUT_PATH = ROOT / "04. Documentation" / "header-banner.png"


def default_branding_config() -> dict[str, Any]:
    return {
        "eyebrow": "M5STACK STOPWATCH C152 · ESP32-S3R8 · HARNESS-AGNOSTIC",
        "title_white": "STOPWATCH",
        "title_gold": "BOILERPLATE",
        "subtitle": "Starter Firmware, LVGL 9.6 Preview & Offline Setup Companion",
        "description": (
            "Portable GNU++17 timer core, M5GFX + LVGL 9.6 468×468 AMOLED dial, "
            "power telemetry, Web Serial & hotspot companion, and tidy multi-agent CI."
        ),
        "pills": [
            {"label": "468×468 Round AMOLED", "tone": "sky"},
            {"label": "LVGL 9.6 + M5GFX", "tone": "teal"},
            {"label": "USB & Hotspot Setup", "tone": "mint"},
            {"label": "v1.2.0 · MIT", "tone": "gold"},
        ],
        "version": "1.2.0",
        "dial": {
            "heading": "STOPWATCH",
            "time": "00:12.4",
            "status": "RUNNING",
            "primary_btn": "A  Pause",
            "secondary_btn": "B  Reset",
        },
    }


def load_branding_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    base = default_branding_config()
    if config_path.is_file():
        loaded = json.loads(config_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            base.update(loaded)
    return base


def _dial_data_uri(cfg: dict[str, Any], *, base_dir: Path = ROOT) -> str:
    rel = str(cfg.get("dial_image") or "").strip()
    img_path = Path(rel)
    if not img_path.is_absolute():
        img_path = (Path(base_dir) / img_path).resolve()
    if not img_path.is_file():
        raise FileNotFoundError(f"Dial image not found: {img_path}")
    suffix = img_path.suffix.lower()
    mime = "image/jpeg" if suffix in {".jpg", ".jpeg"} else ("image/webp" if suffix == ".webp" else "image/png")
    encoded = base64.b64encode(img_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _base_dir_for_config(config_path: Path) -> Path:
    resolved = config_path.resolve()
    if resolved.parent.name == "tools":
        return resolved.parent.parent
    return resolved.parent


def build_banner_html(cfg: dict[str, Any], *, base_dir: Path = ROOT) -> str:
    eyebrow = html.escape(str(cfg.get("eyebrow", "")))
    title_white = html.escape(str(cfg.get("title_white", "STOPWATCH")))
    title_gold = html.escape(str(cfg.get("title_gold", "")))
    subtitle = html.escape(str(cfg.get("subtitle", "")))
    desc = html.escape(str(cfg.get("description", "")))

    dial = cfg.get("dial") or {}
    dial_heading = html.escape(str(dial.get("heading", "STOPWATCH")))
    dial_time = html.escape(str(dial.get("time", "00:12.4")))
    dial_status = html.escape(str(dial.get("status", "RUNNING")))
    dial_primary = html.escape(str(dial.get("primary_btn", "A  Start")))
    dial_secondary = html.escape(str(dial.get("secondary_btn", "B  Reset")))
    is_paused = dial_status.strip().upper() == "PAUSED"
    status_color = "#a4a9ad" if is_paused else "#c8f690"

    dial_image_rel = str(cfg.get("dial_image") or "").strip()
    if dial_image_rel:
        dial_src = _dial_data_uri(cfg, base_dir=base_dir)
        dial_alt = html.escape(f"{cfg.get('title_white', '')} {cfg.get('title_gold', '')}".strip() or "Watch Dial")
        dial_inner_html = (
            '<div class="dial-wrap">\n'
            f'          <img class="dial-img" src="{dial_src}" alt="{dial_alt}">\n'
            "        </div>"
        )
    else:
        dial_inner_html = f"""<div class="watch-scale">
          <div class="watch-face">
            <div class="watch-heading">{dial_heading}</div>
            <div class="watch-time">{dial_time}</div>
            <div class="watch-status">{dial_status}</div>
            <div class="watch-btn primary">{dial_primary}</div>
            <div class="watch-btn secondary">{dial_secondary}</div>
          </div>
        </div>"""

    pills = cfg.get("pills") or []
    pill_html = "\n".join(
        f'<span class="pill {html.escape(str(p.get("tone", "sky")))}">{html.escape(str(p.get("label", "")))}</span>'
        for p in pills[:4]
    )

    title_html = f'<span class="white">{title_white}</span>'
    if title_gold:
        title_html += f' <span class="gold">{title_gold}</span>'

    title_len = len(str(cfg.get("title_white", ""))) + len(str(cfg.get("title_gold", "")))
    title_size = 50 if title_len <= 20 else (44 if title_len <= 26 else 36)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1120px;
    height: 360px;
    overflow: hidden;
    background: #070b16;
    font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
    color: #f8fafc;
  }}
  .banner {{
    position: relative;
    width: 1120px;
    height: 360px;
    border-radius: 18px;
    overflow: hidden;
    background:
      radial-gradient(circle at 82% 50%, rgba(240, 197, 60, 0.16) 0%, rgba(56, 189, 248, 0.13) 34%, transparent 62%),
      radial-gradient(circle at 12% 88%, rgba(200, 246, 144, 0.11) 0%, transparent 50%),
      linear-gradient(135deg, #080d1a 0%, #0e1730 56%, #131634 100%);
    border: 1.5px solid rgba(148, 163, 184, 0.24);
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 46px 0 48px;
  }}
  .grid-overlay {{
    position: absolute;
    inset: 0;
    pointer-events: none;
    background-image:
      linear-gradient(rgba(148, 163, 184, 0.05) 1px, transparent 1px),
      linear-gradient(90deg, rgba(148, 163, 184, 0.05) 1px, transparent 1px);
    background-size: 32px 32px;
  }}
  .left {{
    position: relative;
    z-index: 2;
    max-width: 650px;
  }}
  .eyebrow {{
    font-size: 12px;
    font-weight: 800;
    letter-spacing: 2.1px;
    text-transform: uppercase;
    color: #7dd3fc;
    margin-bottom: 10px;
  }}
  .title {{
    font-size: {title_size}px;
    font-weight: 900;
    line-height: 1.03;
    letter-spacing: -1px;
    margin-bottom: 12px;
    white-space: nowrap;
  }}
  .title .white {{ color: #ffffff; }}
  .title .gold {{
    color: #f0c53c;
    font-style: italic;
    text-shadow: 0 0 28px rgba(240, 197, 60, 0.34);
  }}
  .subtitle {{
    font-size: 19px;
    font-weight: 700;
    color: #f1f5f9;
    margin-bottom: 10px;
  }}
  .desc {{
    font-size: 14px;
    line-height: 1.52;
    color: #94a3b8;
    margin-bottom: 22px;
    max-width: 590px;
  }}
  .pills {{
    display: flex;
    flex-wrap: nowrap;
    gap: 8px;
  }}
  .pill {{
    padding: 6px 11px;
    border-radius: 999px;
    font-size: 11.5px;
    font-weight: 700;
    letter-spacing: 0.15px;
    border: 1.4px solid;
    white-space: nowrap;
  }}
  .pill.sky  {{ color: #7dd3fc; border-color: rgba(56, 189, 248, 0.55); background: rgba(14, 116, 144, 0.22); }}
  .pill.teal {{ color: #5eead4; border-color: rgba(45, 212, 191, 0.55); background: rgba(17, 94, 89, 0.24); }}
  .pill.mint {{ color: #86efac; border-color: rgba(74, 222, 128, 0.55); background: rgba(20, 83, 45, 0.24); }}
  .pill.gold {{ color: #fde047; border-color: rgba(250, 204, 21, 0.62); background: rgba(113, 63, 18, 0.28); }}

  /* Right visual: Authentic 468x468 StopWatch C152 dial scaled crisply into a dark bezel */
  .right {{
    position: relative;
    z-index: 2;
    width: 316px;
    height: 316px;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }}
  .bezel {{
    position: relative;
    width: 312px;
    height: 312px;
    border-radius: 50%;
    background: linear-gradient(155deg, #1b2538 0%, #090d16 65%, #161d2e 100%);
    border: 2.5px solid rgba(56, 189, 248, 0.45);
    box-shadow:
      0 22px 46px rgba(0, 0, 0, 0.72),
      0 0 38px rgba(240, 197, 60, 0.18),
      inset 0 0 0 4px rgba(240, 197, 60, 0.22);
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .bezel-lug {{
    position: absolute;
    width: 12px;
    height: 40px;
    border-radius: 4px;
    background: linear-gradient(180deg, #334155, #1e293b);
    border: 1px solid rgba(148, 163, 184, 0.38);
  }}
  .bezel-lug.left {{ left: -8px; top: 50%; transform: translateY(-50%); }}
  .bezel-lug.right {{ right: -8px; top: 50%; transform: translateY(-50%); }}
  .watch-scale {{
    width: 468px;
    height: 468px;
    transform: scale(0.615);
    transform-origin: center center;
    flex-shrink: 0;
  }}
  .watch-face {{
    position: relative;
    width: 464px;
    height: 464px;
    margin: 2px;
    border-radius: 50%;
    background: #101418;
    border: 2px solid #2c343a;
    overflow: hidden;
  }}
  .watch-heading {{
    position: absolute;
    left: 0;
    right: 0;
    top: calc(50% - 131px);
    transform: translateY(-50%);
    text-align: center;
    font-size: 16px;
    font-weight: 600;
    letter-spacing: 3px;
    color: #a4a9ad;
  }}
  .watch-time {{
    position: absolute;
    left: 0;
    right: 0;
    top: calc(50% - 33px);
    transform: translateY(-50%);
    text-align: center;
    font-family: 'Segoe UI', 'Liberation Sans', system-ui, sans-serif;
    font-size: 56px;
    font-weight: 700;
    letter-spacing: 0.5px;
    font-variant-numeric: tabular-nums;
    color: #f4f4ed;
  }}
  .watch-status {{
    position: absolute;
    left: 0;
    right: 0;
    top: calc(50% + 19px);
    transform: translateY(-50%);
    text-align: center;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: 2px;
    color: {status_color};
  }}
  .watch-btn {{
    position: absolute;
    top: calc(50% + 103px);
    transform: translate(-50%, -50%);
    width: 136px;
    height: 56px;
    border-radius: 999px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 20px;
    font-weight: 700;
    white-space: pre;
  }}
  .watch-btn.primary {{
    left: calc(50% - 75px);
    background: #c8f690;
    color: #172013;
  }}
  .watch-btn.secondary {{
    left: calc(50% + 75px);
    background: #2b333a;
    color: #f4f4ed;
  }}
  .dial-wrap {{
    width: 288px;
    height: 288px;
    border-radius: 50%;
    overflow: hidden;
    background: #000000;
    border: 2px solid #2b3446;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .dial-img {{
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }}
</style>
</head>
<body>
  <div class="banner">
    <div class="grid-overlay"></div>
    <div class="left">
      <div class="eyebrow">{eyebrow}</div>
      <div class="title">{title_html}</div>
      <div class="subtitle">{subtitle}</div>
      <div class="desc">{desc}</div>
      <div class="pills">
        {pill_html}
      </div>
    </div>
    <div class="right">
      <div class="bezel">
        <div class="bezel-lug left"></div>
        <div class="bezel-lug right"></div>
        {dial_inner_html}
      </div>
    </div>
  </div>
</body>
</html>
"""


def _render_with_playwright(
    html_content: str, out_path: Path, *, width: int = 1120, height: int = 360, scale: int = 2
) -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=scale)
            page.set_content(html_content, wait_until="load")
            page.wait_for_timeout(150)
            page.screenshot(path=str(out_path))
            browser.close()
        return True
    except Exception:
        return False


def _render_with_chromium_cli(
    html_content: str, out_path: Path, *, width: int = 1120, height: int = 360, scale: int = 2
) -> None:
    check_owner_card = __import__("check_owner_card")
    chrome = check_owner_card.browser_path()
    with tempfile.TemporaryDirectory(prefix="stopwatch-banner-", ignore_cleanup_errors=True) as temp:
        directory = Path(temp)
        page_file = directory / "banner.html"
        page_file.write_text(html_content, encoding="utf-8")
        cmd = [
            chrome,
            "--headless",
            "--disable-gpu",
            "--disable-background-networking",
            f"--user-data-dir={directory / 'profile'}",
            f"--window-size={width},{height}",
            f"--force-device-scale-factor={scale}",
            "--hide-scrollbars",
            f"--screenshot={out_path}",
            page_file.as_uri(),
        ]
        if sys.platform.startswith("linux"):
            cmd[1:1] = ["--no-sandbox", "--disable-dev-shm-usage"]
        subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            timeout=45,
        )
    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise ValueError(f"Headless browser did not produce banner image at {out_path}")


def build_social_preview_html(cfg: dict[str, Any], *, base_dir: Path = ROOT) -> str:
    """Wrap the 1120x360 hero banner inside a 1280x640 OpenGraph frame."""
    banner_html = build_banner_html(cfg, base_dir=base_dir)
    style_patch = """
  html, body { width: 1280px !important; height: 640px !important; background: #050811 !important;
               display: flex; align-items: center; justify-content: center; padding: 0; }
  .banner { flex-shrink: 0 !important; box-shadow: 0 32px 80px rgba(0, 0, 0, 0.78), 0 0 60px rgba(240, 197, 60, 0.14); }
"""
    return banner_html.replace("</style>", style_patch + "</style>")


def render_social_preview(
    *,
    config_path: Path = DEFAULT_CONFIG_PATH,
    out_path: Path,
    overrides: dict[str, Any] | None = None,
) -> Path:
    cfg = load_branding_config(config_path)
    if overrides:
        for key, value in overrides.items():
            if value is not None:
                cfg[key] = value
    out_path.parent.mkdir(parents=True, exist_ok=True)
    html_content = build_social_preview_html(cfg, base_dir=_base_dir_for_config(config_path))
    if not _render_with_playwright(html_content, out_path, width=1280, height=640, scale=1):
        _render_with_chromium_cli(html_content, out_path, width=1280, height=640, scale=1)
    return out_path


def render_banner(
    *,
    config_path: Path = DEFAULT_CONFIG_PATH,
    out_path: Path = DEFAULT_OUT_PATH,
    overrides: dict[str, Any] | None = None,
) -> Path:
    cfg = load_branding_config(config_path)
    if overrides:
        for key, value in overrides.items():
            if value is not None:
                cfg[key] = value
    out_path.parent.mkdir(parents=True, exist_ok=True)
    html_content = build_banner_html(cfg, base_dir=_base_dir_for_config(config_path))
    if not _render_with_playwright(html_content, out_path):
        _render_with_chromium_cli(html_content, out_path)
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render 1120x360 @ 2x 04. Documentation/header-banner.png")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_PATH)
    parser.add_argument(
        "--social-preview",
        type=Path,
        default=None,
        help="Optional output path for a 1280x640 GitHub OpenGraph social-preview PNG (e.g. .tmp/social-preview.png).",
    )
    parser.add_argument("--eyebrow", default=None)
    parser.add_argument("--title-white", default=None)
    parser.add_argument("--title-gold", default=None)
    parser.add_argument("--subtitle", default=None)
    parser.add_argument("--desc", default=None)
    parser.add_argument("--version", default=None)
    # The default invocation uses the same artwork and lock as the release.
    # The standard renderer below is invoked with an explicit --out.
    if not (sys.argv[1:] if argv is None else argv) and (TOOLS_DIR / "screen-map.json").is_file():
        return subprocess.call(
            [sys.executable, str(TOOLS_DIR / "check_visuals.py"), "--render-banner"], cwd=ROOT
        )
    args = parser.parse_args(argv)

    overrides = {
        "eyebrow": args.eyebrow,
        "title_white": args.title_white,
        "title_gold": args.title_gold,
        "subtitle": args.subtitle,
        "description": args.desc,
        "version": args.version,
    }
    if args.social_preview is not None:
        out = render_social_preview(config_path=args.config, out_path=args.social_preview, overrides=overrides)
        print(f"Rendered 1280x640 social preview {out} ({out.stat().st_size:,} bytes)")
        return 0
    out = render_banner(config_path=args.config, out_path=args.out, overrides=overrides)
    print(f"Rendered {out} ({out.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

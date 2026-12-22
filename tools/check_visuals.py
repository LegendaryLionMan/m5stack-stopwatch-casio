"""Generate a shared screen guide and check committed visuals without a browser."""

from pathlib import Path
from html import escape as e
import argparse
import base64
import hashlib
import json
import re
import struct
import subprocess
import sys
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
STAMP = TOOLS / "visual-lock.json"
DEFAULT_MAP = "04. Documentation/screen-elements-map.png"
CSS = TOOLS / "screen-map.css"
CONFIG = TOOLS / "screen-map.json"


def read(file):
    return file.read_text(encoding="utf-8")


def asset(path):
    p = (ROOT / path).resolve()
    if not p.is_relative_to(ROOT.resolve()):
        raise ValueError("Asset outside repository")
    return p


def require(ok, message):
    if not ok:
        raise ValueError(message)


def size(file):
    with file.open("rb") as f:
        head = f.read(24)
    require(
        head.startswith(b"\x89PNG\r\n\x1a\n") and head[12:16] == b"IHDR", "Invalid PNG: " + file.name
    )
    return struct.unpack(">II", head[16:24])


def fingerprint(*files):
    digest = hashlib.sha256()
    for file in files:
        data = file.read_bytes()
        if file.suffix not in (".png", ".webp"):
            data = data.replace(b"\r\n", b"\n")
        digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest()


def section(text, key, value):
    start = f"<!-- {key}:start -->"
    end = f"<!-- {key}:end -->"
    require(
        text.count(start) == text.count(end) == 1 and text.index(start) < text.index(end),
        f"Expected one {key} region",
    )
    return text.split(start)[0] + start + "\n" + value.strip() + "\n" + end + text.split(end)[1]


def validate(points):
    require(len(points) in {6, 8, 12}, "Use 6, 8, or 12 total callouts (3, 4, or 6 per side)")
    for point in points:
        x, y, title, body = point[:4]
        require(all(type(i) is int and 0 <= i < 468 for i in (x, y)), "Pin outside 468 × 468 source")
        require(title.strip() and body.strip(), "Missing callout text")
        require(len(point) == 4 or point[4:] == [1], "Only use 1 for an action")
    for i, p in enumerate(points):
        for other in points[:i]:
            require((p[0] - other[0]) ** 2 + (p[1] - other[1]) ** 2 >= 27**2, "Overlapping pins")


def component(data, src):
    name, state, idx, pts, foot = data
    half = len(pts) // 2
    sides = ["", ""]
    pins = lines = ""
    height = {3: 540, 4: 600, 6: 748}[half]

    for i, (x, y, heading, body, *act) in enumerate(pts):
        k = i + 1
        side = i // half
        color = "#b83427" if act else "#1654b1"
        sides[side] += (
            f'<li class="sm-row"><span class="sm-num{" sm-act" if act else ""}">{k}</span><b>{e(heading)}</b><span>{e(body)}</span></li>\n'
        )
        px, py = x + 36, y + 36
        sy = (i % half + 0.5) * height / half - (height - 540) / 2
        a, b = (540, 529) if side else (0, 11)
        for stroke, sw in [("#fff", 3.3), (color, 1.8)]:
            lines += f'<path d="M{a},{sy:.1f} H{b} L{px},{py}" fill="none" stroke="{stroke}" stroke-width="{sw}"/>'
        pins += f'<circle cx="{px}" cy="{py}" r="13.2" fill="{color}" stroke="white" stroke-width="2"/><text x="{px}" y="{py + 5.3}" fill="white" font-family="Arial,sans-serif" font-size="15" font-weight="bold" text-anchor="middle">{k}</text>'
    return f"""<div class="llm-map" role="group" aria-label="{e(name)} screen elements map">
<div class="sm-head"><span>{e(name)} · {e(state)}</span><small>Screen elements map</small></div>
<div class="sm-board" style="--ratio:{height / 540:.6f}">
<ol class="sm-list">{sides[0]}</ol>
<div class="sm-center"><svg class="sm-dial" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 540 540" role="img" aria-label="{e(state)}. The numbered features are listed beside the dial.">
<defs><clipPath id="sm-crop"><circle cx="270" cy="270" r="234"/></clipPath></defs>
<circle cx="270" cy="270" r="234" fill="black"/><image href="{src}" x="36" y="36" width="468" height="468" clip-path="url(#sm-crop)"/>
<g class="sm-lines">{lines}</g>{pins}</svg></div>
<ol class="sm-list" start="{half + 1}">{sides[1]}</ol></div>
<div class="sm-foot"><b>Controls &nbsp; </b>{e(foot)}</div></div>"""


def guide(data, path):
    title, state, _, points, note = data
    result = [
        "## Screen Elements Map",
        "",
        '<p align="center">',
        f'  <img src="{e(path.replace(" ", "%20"))}" width="100%" alt="{e(title)} · {e(state)} with numbered features listed below">',
        "</p>",
        "",
        "<details>",
        "<summary>Read the numbered screen guide</summary>",
        "",
    ]
    for i, (_, __, label, text, *_) in enumerate(points, 1):
        result.append(f"{i}. **{e(label)}** — {e(text)}")
    return "\n".join([*result, "", e(note), "", "</details>"])


def screenshot(html):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1240, "height": 900}, device_scale_factor=2)
            page.set_content(
                '<!doctype html><meta charset="utf-8"><style>body{margin:0}'
                + read(CSS)
                + "</style>"
                + html
            )
            page.evaluate("document.fonts.ready")
            return page.locator(".llm-map").screenshot()
        finally:
            browser.close()


def update(card, refresh):
    config = json.loads(read(CONFIG))
    path = config.get("output", DEFAULT_MAP)
    require(Path(path).name == "screen-elements-map.png", "Unexpected map output")
    png = asset(path)
    data = [config[k] for k in ("title", "view", "capture", "pins", "controls")]
    validate(config["pins"])
    dial = asset(config["capture"])
    require(size(dial) == (468, 468), "Expected a 468 × 468 QA dial")
    svg = component(data, "data:image/png;base64," + base64.b64encode(dial.read_bytes()).decode())
    readme = ROOT / "README.md"
    expected = {
        readme: section(read(readme), "screen-map", guide(data, path)),
        card: section(
            section(read(card), "screen-map", svg),
            "screen-style",
            "<style>\n" + read(CSS).strip() + "\n</style>",
        ),
    }
    if refresh:
        shot = screenshot(svg)
        png.parent.mkdir(exist_ok=True)
        png.write_bytes(shot)
        for file, text in expected.items():
            file.write_text(text, encoding="utf-8", newline="\n")
    for file, text in expected.items():
        require(read(file) == text, "Regenerate map in " + file.name)
    require(size(png)[0] == 2480, "Expected a 2x README map")
    return fingerprint(png, CONFIG, CSS, dial)


def audit(render_map=False, render_banner=False):
    status = json.loads(read(ROOT / "project-status.json"))
    branding = json.loads(read(TOOLS / "branding.json"))
    config = json.loads(read(CONFIG))
    card = asset(status.get("quick_reference", "quick-reference.html"))
    banner = asset(status.get("header_banner", "04. Documentation/header-banner.png"))
    lock = json.loads(read(STAMP)) if STAMP.exists() else {}
    renderer = config.get("renderer", "standard")
    inputs = [TOOLS / "branding.json"]
    require(branding.get("dial_image") == config["capture"] or renderer == "habitat", "Use the mapped dial")
    outputs = [banner]
    if renderer == "standard":
        inputs.append(asset(branding["dial_image"]))
        command = ["tools/render_branding.py", "--out", str(banner)]
    elif renderer == "habitat":
        require(config["capture"] == "qa_screenshots/01_watch_idle.png", "Use the habitat capture")
        inputs.extend([asset("04. Documentation/logo.svg"), asset(config["capture"])])
        command = ["tools/make_gallery.py", "--banner-only"]
    elif renderer == "trend":
        inputs.extend([asset("assets/bear-mark-split.png"), asset(config["capture"])])
        legacy = asset("docs/header-banner-trend.png")
        outputs.extend([legacy, legacy.with_suffix(".webp")])
        command = ["tools/render_trend.py"]
    else:
        raise ValueError("Unknown banner renderer")
    require(
        json.loads(read(TOOLS / "release.json"))["after_bump"]
        == ["python tools/check_visuals.py --render-banner"],
        "Release must refresh the configured banner",
    )
    if render_banner:
        subprocess.run([sys.executable, *command], cwd=ROOT, check=True)
    require(banner.name == "header-banner.png", "Use the canonical banner filename")
    if renderer == "trend":
        require(legacy.read_bytes() == banner.read_bytes(), "Refresh the linked Bear Watch artwork")
    require(size(banner) == (2240, 720), "Expected 2240 × 720 banner")
    md = read(ROOT / "README.md")
    first = re.match(r'\s*<(?:p|div) align="center">\s*<img src="([^"]+)"', md)
    require(first and asset(unquote(first[1])) == banner, "Open with the configured centered banner")
    badges = re.findall(r'<img src="(https://img\.shields\.io/[^"]+)"', md)
    require(badges and all("style=for-the-badge" in b for b in badges), "Use for-the-badge shields")
    require("Release v" + branding["version"] + '"' in md, "Stale README release badge")
    gallery = set(re.findall(r'<img src="(qa_screenshots/[^"]+\.png)"', md))
    require(
        len(gallery) >= 6 and all(asset(g).is_file() for g in gallery),
        "Link at least six distinct QA images",
    )
    for target, original in config.get("goldens", {}).items():
        require(asset(target).read_bytes() == asset(original).read_bytes(), "Refresh " + target)
    banner_hash = fingerprint(*inputs, *outputs)
    if render_banner:
        lock["banner"] = banner_hash
    map_hash = update(card, render_map)
    if render_map:
        lock["map"] = map_hash
    if render_map or render_banner:
        STAMP.write_text(
            json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
    require(lock.get("banner") == banner_hash, "Stale banner. Run with --render-banner")
    require(lock.get("map") == map_hash, "Stale map. Run with --render-map")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render-map", action="store_true")
    parser.add_argument("--render-banner", action="store_true")
    try:
        audit(**vars(parser.parse_args()))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Visual check failed: {exc}\n")
    print("Visual checks passed.")

"""tools/build_pages_hub.py — Build the static GitHub Pages Owner Hub + ESP Web Tools flasher."""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _repo_releases_url(branding: dict[str, Any]) -> str:
    gh = branding.get("github") or {}
    if isinstance(gh, dict):
        repo = str(gh.get("repo") or "").strip()
        if repo and "/" in repo:
            return f"https://github.com/{repo}/releases/latest"
    return "https://github.com/LegendaryLionMan/legendarylionman-m5stack-stopwatch-boilerplate/releases/latest"


def _url_quote_path(rel_path: str) -> str:
    return "/".join(quote(part) for part in Path(rel_path).as_posix().split("/"))


def _parse_firmware_entry(bin_path: Path, default_version: str) -> dict[str, str]:
    name = bin_path.name
    stem = name[:-len("-merged.bin")] if name.endswith("-merged.bin") else bin_path.stem
    match = re.match(r"^(?P<profile>.+?)-(?P<ver>v\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)$", stem)
    if match:
        profile = match.group("profile")
        version = match.group("ver")
    else:
        profile = stem
        version = default_version if default_version.startswith("v") else f"v{default_version}"
    slug = re.sub(r"[^a-z0-9._-]+", "-", profile.lower()).strip("-") or "firmware"
    return {
        "filename": name,
        "profile": profile,
        "version": version,
        "slug": slug,
        "manifest": f"manifest-{slug}.json",
    }


def _copy_if_present(src: Path, dst: Path) -> bool:
    if not src.is_file():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def build_pages_hub(
    root: Path,
    out_dir: Path,
    *,
    firmware_dir: Path | None = None,
) -> dict[str, Any]:
    """Stage the static GitHub Pages bundle and optional ESP Web Tools manifests."""
    branding = _read_json(root / "tools" / "branding.json")
    status = _read_json(root / "project-status.json")

    parts = [str(branding.get("title_white") or "").strip(), str(branding.get("title_gold") or "").strip()]
    title = " ".join(p for p in parts if p) or str(status.get("name") or "M5Stack StopWatch")
    subtitle = str(branding.get("subtitle") or "Owner Hub & Setup Companion").strip()
    desc = str(
        branding.get("description")
        or "Connect over USB Web Serial (Chrome or Edge on HTTPS) or open the printable quick-reference card."
    ).strip()
    default_version = str(branding.get("version") or "1.0.0").lstrip("v")

    quick_rel = str(status.get("quick_reference") or "quick-reference.html").strip() or "quick-reference.html"
    companion_raw = status.get("companion_index", "companion/index.html")
    companion_rel = str(companion_raw).strip() if companion_raw else ""
    banner_rel = str(status.get("header_banner") or "04. Documentation/header-banner.png").strip() or "04. Documentation/header-banner.png"

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    has_quick = _copy_if_present(root / quick_rel, out_dir / quick_rel)
    has_companion = bool(companion_rel) and _copy_if_present(root / companion_rel, out_dir / companion_rel)
    has_banner = _copy_if_present(root / banner_rel, out_dir / banner_rel)
    _copy_if_present(root / "04. Documentation" / "DEVELOPMENT.md", out_dir / "04. Documentation" / "DEVELOPMENT.md")

    manifests: list[dict[str, str]] = []
    if firmware_dir is not None and firmware_dir.is_dir():
        fw_out = out_dir / "firmware"
        bins = sorted(p for p in firmware_dir.glob("*-merged.bin") if p.is_file())
        if bins:
            fw_out.mkdir(parents=True, exist_ok=True)
        for bin_path in bins:
            info = _parse_firmware_entry(bin_path, default_version)
            shutil.copy2(bin_path, fw_out / bin_path.name)
            payload = {
                "name": f"{title} ({info['profile']})",
                "version": info["version"],
                "new_install_prompt_erase": False,
                "builds": [
                    {
                        "chipFamily": "ESP32-S3",
                        "parts": [
                            {"path": f"firmware/{bin_path.name}", "offset": 0},
                        ],
                    }
                ],
            }
            (out_dir / info["manifest"]).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            manifests.append(info)

        if manifests:
            preferred = next(
                (m for m in manifests if m["profile"].endswith("-lvgl")),
                next((m for m in manifests if m["profile"] == "m5stack-stopwatch"), manifests[0]),
            )
            shutil.copy2(out_dir / preferred["manifest"], out_dir / "manifest.json")

    banner_html = ""
    if has_banner:
        banner_html = (
            f'<img src="{html.escape(_url_quote_path(banner_rel))}" '
            f'alt="{html.escape(title)}" width="2240" height="720">'
        )

    action_links: list[str] = []
    if has_companion:
        action_links.append(
            f'<a class="btn primary" href="{html.escape(_url_quote_path(companion_rel))}">'
            "Open USB &amp; Hotspot Setup Companion</a>"
        )
    if has_quick:
        cls = "secondary" if has_companion else "primary"
        action_links.append(
            f'<a class="btn {cls}" href="{html.escape(_url_quote_path(quick_rel))}">'
            "Open Printable Quick Reference</a>"
        )

    releases_url = _repo_releases_url(branding)
    if manifests:
        options_html = "\n".join(
            f'<option value="{html.escape(item["manifest"])}">'
            f'{html.escape(item["profile"])} ({html.escape(item["version"])})</option>'
            for item in manifests
        )
        default_manifest = next(
            (m["manifest"] for m in manifests if m["profile"].endswith("-lvgl")),
            next((m["manifest"] for m in manifests if m["profile"] == "m5stack-stopwatch"), manifests[0]["manifest"]),
        )
        picker_html = ""
        if len(manifests) > 1:
            picker_html = f"""
        <label class="field-label" for="firmware-profile">Firmware profile</label>
        <select id="firmware-profile" aria-label="Firmware profile">
          {options_html.replace(f'value="{html.escape(default_manifest)}"', f'value="{html.escape(default_manifest)}" selected')}
        </select>"""
        flasher_section = f"""
      <section class="flasher" aria-labelledby="flasher-heading">
        <h2 id="flasher-heading">One-Click USB Web Flasher (ESP32-S3)</h2>
        <p class="hint">Connect your M5Stack StopWatch C152 via a USB-C data cable in Chrome or Edge. If the port stays busy or sleeps, hold Power ~2 s until the internal green LED turns on, release, then click Install.</p>{picker_html}
        <div class="flash-row">
          <esp-web-install-button id="flash-btn" manifest="manifest.json" baud-rate="921600">
            <button slot="activate" type="button" class="btn accent">Install Firmware via USB</button>
            <span slot="unsupported" class="notice">Use desktop Chrome or Edge over HTTPS to flash via Web Serial, or <a href="{html.escape(releases_url)}">download merged binaries</a>.</span>
            <span slot="not-allowed" class="notice">Web Serial requires an HTTPS origin (such as GitHub Pages) or localhost.</span>
          </esp-web-install-button>
          <a class="btn secondary" href="{html.escape(releases_url)}">Release Binaries &amp; Checksums</a>
        </div>
      </section>
      <script type="module" src="https://unpkg.com/esp-web-tools@10/dist/web/install-button.js?module"></script>
      <script>
        (() => {{
          const sel = document.getElementById("firmware-profile");
          const btn = document.getElementById("flash-btn");
          if (sel && btn) {{
            btn.setAttribute("manifest", sel.value);
            sel.addEventListener("change", () => btn.setAttribute("manifest", sel.value));
          }}
        }})();
      </script>"""
    else:
        flasher_section = f"""
      <section class="flasher" aria-labelledby="flasher-heading">
        <h2 id="flasher-heading">Firmware Releases &amp; Flashing</h2>
        <p class="hint">Publish a GitHub Release with merged <code>*-merged.bin</code> assets to enable one-click ESP Web Tools browser flashing here.</p>
        <div class="flash-row">
          <a class="btn secondary" href="{html.escape(releases_url)}">Open GitHub Releases</a>
        </div>
      </section>"""

    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="color-scheme" content="dark">
  <title>{html.escape(title)} — Owner Hub &amp; Web Flasher</title>
  <style>
    :root {{ color-scheme: dark; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #070b16;
      color: #f8fafc;
      min-height: 100vh;
      display: grid;
      place-items: center;
      padding: max(1rem, env(safe-area-inset-top)) max(1rem, env(safe-area-inset-right)) max(1rem, env(safe-area-inset-bottom)) max(1rem, env(safe-area-inset-left));
    }}
    main {{
      max-width: 820px;
      width: 100%;
      background: #0e1730;
      border: 1px solid #2b3a55;
      border-radius: 16px;
      padding: clamp(1rem, 3vw, 1.75rem);
      overflow-wrap: anywhere;
    }}
    img {{
      width: 100%;
      height: auto;
      border-radius: 10px;
      display: block;
      margin-bottom: 1.25rem;
    }}
    h1 {{ margin: 0 0 .35rem; font-size: clamp(1.35rem, 3vw, 1.75rem); }}
    h2 {{ margin: 0 0 .5rem; font-size: 1.05rem; color: #f8fafc; }}
    .sub {{ color: #7dd3fc; font-weight: 600; margin: 0 0 .75rem; font-size: .95rem; }}
    p {{ color: #cbd5e1; line-height: 1.55; margin: 0 0 1.25rem; }}
    .actions, .flash-row {{ display: flex; flex-wrap: wrap; gap: .75rem; align-items: center; }}
    a.btn, button.btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 44px;
      min-width: 44px;
      padding: .65rem 1.15rem;
      border-radius: 10px;
      font-weight: 700;
      font-size: .95rem;
      text-decoration: none;
      cursor: pointer;
      border: none;
      font-family: inherit;
    }}
    .primary {{ background: #c8f690; color: #172013; }}
    .accent {{ background: #f2be47; color: #16181f; }}
    .secondary {{ background: #1e293b; color: #f8fafc; border: 1px solid #475569; }}
    .flasher {{
      margin-top: 1.35rem;
      padding-top: 1.25rem;
      border-top: 1px solid #23314d;
    }}
    .hint {{ font-size: .9rem; margin-bottom: .9rem; }}
    .field-label {{ display: block; font-size: .85rem; color: #94a3b8; margin-bottom: .35rem; font-weight: 600; }}
    select {{
      width: 100%;
      max-width: 360px;
      min-height: 44px;
      margin-bottom: .85rem;
      padding: .5rem .75rem;
      border-radius: 10px;
      background: #091022;
      color: #f8fafc;
      border: 1px solid #334155;
      font: inherit;
    }}
    .notice {{ font-size: .88rem; color: #fbbf24; }}
    .notice a {{ color: #7dd3fc; }}
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{ transition: none !important; animation: none !important; }}
    }}
  </style>
</head>
<body>
  <main>
    {banner_html}
    <h1>{html.escape(title)}</h1>
    <div class="sub">{html.escape(subtitle)}</div>
    <p>{html.escape(desc)}</p>
    <div class="actions">
      {"".join(action_links)}
    </div>
    {flasher_section}
  </main>
</body>
</html>
"""
    (out_dir / "index.html").write_text(page.lstrip(), encoding="utf-8")
    return {
        "out_dir": str(out_dir),
        "has_quick_reference": has_quick,
        "has_companion": has_companion,
        "has_banner": has_banner,
        "manifests": [m["manifest"] for m in manifests],
        "has_web_flasher": bool(manifests),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path, required=True, help="Output directory for static Pages files.")
    parser.add_argument(
        "--firmware-dir",
        type=Path,
        default=None,
        help="Optional directory holding downloaded *-merged.bin release assets for ESP Web Tools.",
    )
    args = parser.parse_args(argv)
    summary = build_pages_hub(args.root.resolve(), args.out.resolve(), firmware_dir=args.firmware_dir)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

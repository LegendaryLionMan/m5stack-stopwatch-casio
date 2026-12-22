"""tools/build_pages_hub.py — Build the static GitHub Pages Owner Hub + ESP Web Tools flasher."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any
from urllib.parse import quote
import uuid

ROOT = Path(__file__).resolve().parent.parent
SENTINEL_FILE = ".stopwatch-pages-hub.json"
ESP_WEB_TOOLS_VERSION = "10.5.2"
PROFILE_CATALOG: dict[str, dict[str, str]] = {
    "default": {
        "controls": "Btn A: Start / Pause · Btn B: Reset (preserves running state)",
        "capabilities": "Portable GNU++17 timer core with synchronous 468×468 M5GFX display",
        "transport": "USB serial boot diagnostics only (115200 baud)",
    },
    "lvgl": {
        "controls": "Btn A / Touch A: Start / Pause · Btn B / Touch B: Reset",
        "capabilities": "LVGL 9.6 circular touch dial with OPI PSRAM partial render buffer",
        "transport": "USB serial boot diagnostics only (115200 baud)",
    },
    "power": {
        "controls": "Btn A: Start / Pause · Btn B: Reset",
        "capabilities": "Default timer + periodic M5PM1 estimated battery %, VBUS, charge & memory logs",
        "transport": "USB serial [power] telemetry stream (115200 baud)",
    },
    "setup": {
        "controls": "Btn A: Start / Pause · Btn B: Reset",
        "capabilities": "Power telemetry + persisted NVS brightness (16–255) & SW1 JSON commands",
        "transport": "USB Web Serial setup companion (Chrome/Edge HTTPS)",
    },
    "setup-ap": {
        "controls": "Btn A: Start / Pause · Btn B short: Reset · Btn B ~1.6 s hold: Toggle setup hotspot",
        "capabilities": "USB setup + 5-min ephemeral WPA2 SoftAP captive companion (80-request limit)",
        "transport": "USB Web Serial + Local Watch Hotspot (http://192.168.4.1/)",
    },
}
_PROTECTED_ROOT_DIRS = {
    "00. Requirements",
    "01. Planning",
    "02. Implementation",
    "03. Testing",
    "04. Documentation",
    "05. Go-Live",
    "tools",
    "companion",
    "qa_screenshots",
    ".github",
    ".agents",
}


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _repo_releases_url(branding: dict[str, Any]) -> str:
    gh = branding.get("github") or {}
    if isinstance(gh, dict):
        repo = str(gh.get("repo") or "").strip()
        if repo and "/" in repo:
            return f"https://github.com/{repo}/releases/latest"
    return ""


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


def _describe_profile(profile: str, *, checksum: str, license_name: str) -> dict[str, str]:
    lower = profile.lower()
    if lower.endswith("-setup-ap"):
        key = "setup-ap"
    elif lower.endswith("-setup"):
        key = "setup"
    elif lower.endswith("-power"):
        key = "power"
    elif lower.endswith("-lvgl"):
        key = "lvgl"
    else:
        key = "default"
    spec = PROFILE_CATALOG[key]
    return {
        "profile": profile,
        "controls": spec["controls"],
        "capabilities": spec["capabilities"],
        "transport": spec["transport"],
        "data_impact": "Fresh Install (0x0000 merged .bin): overwrites NVS (0x9000–0xDFFF). Use tools/flash_update.py to keep settings.",
        "recovery": "Hold Power ~2 s until green LED lights to enter ESP32-S3 download mode.",
        "checksum": checksum,
        "license": license_name,
    }


def _copy_if_present(src: Path, dst: Path) -> bool:
    if not src.is_file():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def _validate_out_dir(root: Path, raw_out: Path, firmware_dir: Path | None) -> Path:
    if raw_out.is_symlink():
        raise ValueError(f"Refusing to write Pages output to symlink: {raw_out}")
    out_dir = raw_out.resolve()
    root_res = root.resolve()

    if out_dir == out_dir.parent:
        raise ValueError(f"Refusing filesystem root as output directory: {out_dir}")
    if out_dir == root_res or root_res in out_dir.parents:
        # Allow explicitly isolated scratch directories under .tmp/, reject repo root and source trees.
        rel_parts = out_dir.relative_to(root_res).parts if root_res in out_dir.parents else ()
        if not rel_parts or rel_parts[0] != ".tmp":
            raise ValueError(f"Refusing repo root or source directory as output directory: {out_dir}")
    if out_dir in root_res.parents:
        raise ValueError(f"Refusing parent of repository root as output directory: {out_dir}")

    for sub in _PROTECTED_ROOT_DIRS:
        sub_path = (root_res / sub).resolve()
        if out_dir == sub_path or sub_path in out_dir.parents or out_dir in sub_path.parents:
            raise ValueError(f"Output directory overlaps repository directory {sub_path}: {out_dir}")

    if firmware_dir is not None:
        fw_res = firmware_dir.resolve()
        if out_dir == fw_res or fw_res in out_dir.parents or out_dir in fw_res.parents:
            raise ValueError(f"Output directory overlaps firmware input directory {fw_res}: {out_dir}")

    if out_dir.exists():
        if not out_dir.is_dir():
            raise ValueError(f"Output target exists and is not a directory: {out_dir}")
        entries = list(out_dir.iterdir())
        if entries and not (out_dir / SENTINEL_FILE).is_file():
            raise ValueError(
                f"Refusing to overwrite non-empty directory missing {SENTINEL_FILE}: {out_dir}"
            )
    return out_dir


def _load_checksums(firmware_dir: Path, *, require_checksums: bool) -> dict[str, str]:
    sums_path = firmware_dir / "SHA256SUMS.txt"
    if not sums_path.is_file():
        if require_checksums:
            raise ValueError(f"Missing required SHA256SUMS.txt in {firmware_dir}")
        return {}
    mapping: dict[str, str] = {}
    for raw_line in sums_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = re.match(r"^([a-fA-F0-9]{64})\s+\*?(.+)$", line)
        if not match:
            raise ValueError(f"Malformed line in SHA256SUMS.txt: {line!r}")
        mapping[Path(match.group(2).strip()).name] = match.group(1).lower()
    return mapping


def _swap_staged_dir(stage_dir: Path, out_dir: Path) -> None:
    backup_dir: Path | None = None
    if out_dir.exists():
        backup_dir = out_dir.parent / f".tmp-pages-old-{uuid.uuid4().hex[:8]}"
        out_dir.rename(backup_dir)
    try:
        stage_dir.rename(out_dir)
    except Exception:
        if backup_dir is not None and backup_dir.exists() and not out_dir.exists():
            backup_dir.rename(out_dir)
        raise
    if backup_dir is not None and backup_dir.exists():
        shutil.rmtree(backup_dir)


def build_pages_hub(
    root: Path,
    out_dir: Path,
    *,
    firmware_dir: Path | None = None,
    require_checksums: bool = False,
    simulator_file: Path | None = None,
) -> dict[str, Any]:
    """Stage the static GitHub Pages bundle and optional ESP Web Tools manifests."""
    root = Path(root).resolve()
    fw_dir = Path(firmware_dir).resolve() if firmware_dir is not None else None
    validated_out = _validate_out_dir(root, Path(out_dir), fw_dir)
    validated_out.parent.mkdir(parents=True, exist_ok=True)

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
    selector_rel = "04. Documentation/firmware-selector.html"

    stage_dir = validated_out.parent / f".tmp-pages-stage-{uuid.uuid4().hex[:8]}"
    stage_dir.mkdir(parents=True, exist_ok=False)
    try:
        has_quick = _copy_if_present(root / quick_rel, stage_dir / quick_rel)
        has_companion = bool(companion_rel) and _copy_if_present(root / companion_rel, stage_dir / companion_rel)
        has_banner = _copy_if_present(root / banner_rel, stage_dir / banner_rel)
        has_selector = _copy_if_present(root / selector_rel, stage_dir / "firmware-selector.html")
        has_simulator = (
            simulator_file is not None
            and _copy_if_present(Path(simulator_file).resolve(), stage_dir / "simulator.html")
        )
        _copy_if_present(root / "04. Documentation" / "DEVELOPMENT.md", stage_dir / "04. Documentation" / "DEVELOPMENT.md")

        manifests: list[dict[str, str]] = []
        firmware_cards: list[dict[str, str]] = []
        license_name = "MIT License"
        if (root / "LICENSE").is_file():
            lic_first = (root / "LICENSE").read_text(encoding="utf-8", errors="ignore").splitlines()
            if lic_first and lic_first[0].strip():
                license_name = lic_first[0].strip()

        if fw_dir is not None:
            if not fw_dir.is_dir():
                raise ValueError(f"Firmware directory does not exist: {fw_dir}")
            bins = sorted(p for p in fw_dir.glob("*-merged.bin") if p.is_file())
            checksums = _load_checksums(fw_dir, require_checksums=require_checksums and bool(bins))
            meta_json = _read_json(fw_dir / "release-metadata.json")
            meta_profiles = meta_json.get("profiles") if isinstance(meta_json.get("profiles"), dict) else {}
            seen_slugs: set[str] = set()
            seen_versions: set[str] = set()
            if bins:
                fw_out = stage_dir / "firmware"
                fw_out.mkdir(parents=True, exist_ok=True)
            for bin_path in bins:
                actual_sha = _sha256_file(bin_path)
                if checksums:
                    expected = checksums.get(bin_path.name)
                    if not expected:
                        raise ValueError(f"Missing SHA256SUMS.txt entry for {bin_path.name}")
                    if actual_sha != expected:
                        raise ValueError(
                            f"SHA-256 verification failed for {bin_path.name}: expected {expected}, got {actual_sha}"
                        )
                info = _parse_firmware_entry(bin_path, default_version)
                if info["slug"] in seen_slugs:
                    raise ValueError(f"Duplicate firmware manifest slug {info['slug']!r} ({bin_path.name})")
                seen_slugs.add(info["slug"])
                seen_versions.add(info["version"])
                if len(seen_versions) > 1:
                    raise ValueError(f"Mixed release versions in firmware directory: {sorted(seen_versions)}")

                shutil.copy2(bin_path, fw_out / bin_path.name)
                payload = {
                    "name": f"{title} ({info['profile']})",
                    "version": info["version"],
                    "new_install_prompt_erase": True,
                    "builds": [
                        {
                            "chipFamily": "ESP32-S3",
                            "parts": [
                                {"path": f"firmware/{bin_path.name}", "offset": 0},
                            ],
                        }
                    ],
                }
                (stage_dir / info["manifest"]).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
                manifests.append(info)
                prof_meta = meta_profiles.get(info["profile"]) if isinstance(meta_profiles, dict) else None
                card = _describe_profile(info["profile"], checksum=actual_sha, license_name=license_name)
                card["version"] = info["version"]
                if isinstance(prof_meta, dict) and prof_meta.get("app_flash_mode"):
                    card["capabilities"] += f" ({prof_meta['app_flash_mode'].upper()} app)"
                firmware_cards.append(card)

            if manifests:
                preferred = next(
                    (m for m in manifests if m["profile"].endswith("-lvgl")),
                    next((m for m in manifests if m["profile"] == "m5stack-stopwatch"), manifests[0]),
                )
                shutil.copy2(stage_dir / preferred["manifest"], stage_dir / "manifest.json")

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
                "Open USB Setup Companion</a>"
            )
        if has_quick:
            cls = "secondary" if has_companion else "primary"
            action_links.append(
                f'<a class="btn {cls}" href="{html.escape(_url_quote_path(quick_rel))}">'
                "Open Printable Quick Reference</a>"
            )
        if has_selector:
            action_links.append(
                '<a class="btn secondary" href="firmware-selector.html">'
                "Choose Firmware Profile (Read-Only)</a>"
            )
        if has_simulator:
            action_links.append(
                '<a class="btn secondary" href="simulator.html">'
                "C++ LVGL Simulator (Offline-Capable)</a>"
            )

        releases_url = _repo_releases_url(branding)
        releases_link_html = (
            f'<a class="btn secondary" href="{html.escape(releases_url)}">Release Binaries &amp; Checksums</a>'
            if releases_url
            else ""
        )
        unsupported_download = (
            f', or <a href="{html.escape(releases_url)}">download merged binaries</a>.'
            if releases_url
            else "."
        )

        if manifests:
            cards_html = "\n".join(
                f"""          <article class="fw-card" data-profile="{html.escape(c['profile'])}">
            <h3>{html.escape(c['profile'])} <span>({html.escape(c['version'])})</span></h3>
            <dl>
              <div><dt>Controls</dt><dd>{html.escape(c['controls'])}</dd></div>
              <div><dt>Capabilities</dt><dd>{html.escape(c['capabilities'])}</dd></div>
              <div><dt>Setup transport</dt><dd>{html.escape(c['transport'])}</dd></div>
              <div><dt>Data impact</dt><dd>{html.escape(c['data_impact'])}</dd></div>
              <div><dt>Recovery</dt><dd>{html.escape(c['recovery'])}</dd></div>
              <div><dt>SHA-256</dt><dd><code>{html.escape(c['checksum'][:16])}…</code></dd></div>
              <div><dt>License</dt><dd>{html.escape(c['license'])}</dd></div>
            </dl>
          </article>"""
                for c in firmware_cards
            )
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
        <h2 id="flasher-heading">One-Click USB Web Flasher — Fresh Install (ESP32-S3)</h2>
        <div class="warn-box" role="alert">
          <strong>Fresh Install Warning (Erases Saved NVS):</strong> Selecting a profile and flashing here writes a full requested image (<code>*-merged.bin</code>) from <code>0x0000</code> and <strong>overwrites saved NVS settings (<code>0x9000–0xDFFF</code>, including saved brightness)</strong>. To keep saved settings when replacing compatible installed firmware, stop here and run the CLI updater instead.
        </div>
        <p class="hint"><strong>Keep saved settings (4 required checks):</strong> Use <code>python tools/flash_update.py --port &lt;PORT&gt; --package &lt;profile-app.bin&gt; --metadata release-metadata.json --profile &lt;profile&gt;</code> only when: (1) installed firmware answers <code>SW1 hello</code>, (2) the requested image is an app-only <code>*-firmware.bin</code>, (3) <code>release-metadata.json</code> matches, and (4) an active OTA slot (<code>app0</code>/<code>app1</code>) is valid. Even <code>--dry-run</code> contacts the watch over USB serial and <code>esptool read_flash</code>. If any check fails, stop — never auto-fall back to Fresh Install.</p>
        <p class="hint"><strong>Transport rule:</strong> Browser USB Web Serial works on <code>setup</code> and <code>setup-ap</code>; the local Watch Hotspot (<code>192.168.4.1</code>, hold Btn B ~1.6 s) works only on <code>setup-ap</code>. If the USB port stays busy during Fresh Install, hold Power ~2 s until the green LED lights up, release, then retry.</p>{picker_html}
        <label class="ack-row" for="fresh-install-ack">
          <input id="fresh-install-ack" type="checkbox">
          <span>I understand this fresh install will erase saved watch settings in NVS (<code>0x9000–0xDFFF</code>).</span>
        </label>
        <div class="flash-row">
          <esp-web-install-button id="flash-btn" manifest="manifest.json" baud-rate="921600" hidden>
            <button id="flash-activate-btn" slot="activate" type="button" class="btn accent" disabled>Fresh Install Firmware via USB</button>
            <span slot="unsupported" class="notice">Use desktop Chrome or Edge over HTTPS to flash via Web Serial{unsupported_download}</span>
            <span slot="not-allowed" class="notice">Web Serial requires an HTTPS origin (such as GitHub Pages) or localhost.</span>
          </esp-web-install-button>
          <span id="flash-locked-note" class="notice">Check the fresh-install confirmation above to unlock browser flashing.</span>
          {releases_link_html}
        </div>
        <div class="fw-grid" aria-label="Verified firmware profiles">
{cards_html}
        </div>
      </section>
      <script type="module" src="https://unpkg.com/esp-web-tools@{ESP_WEB_TOOLS_VERSION}/dist/web/install-button.js?module"></script>
      <script>
        (() => {{
          const sel = document.getElementById("firmware-profile");
          const btn = document.getElementById("flash-btn");
          const ack = document.getElementById("fresh-install-ack");
          const activate = document.getElementById("flash-activate-btn");
          const lockedNote = document.getElementById("flash-locked-note");
          if (sel && btn) {{
            btn.setAttribute("manifest", sel.value);
            sel.addEventListener("change", () => btn.setAttribute("manifest", sel.value));
          }}
          const syncAck = () => {{
            const ok = Boolean(ack && ack.checked);
            if (btn) btn.hidden = !ok;
            if (activate) activate.disabled = !ok;
            if (lockedNote) lockedNote.hidden = ok;
          }};
          if (ack) {{
            ack.addEventListener("change", syncAck);
            syncAck();
          }}
        }})();
      </script>"""
        else:
            no_bin_action = (
                f'<div class="flash-row"><a class="btn secondary" href="{html.escape(releases_url)}">Open GitHub Releases</a></div>'
                if releases_url
                else '<p class="hint">Publish binaries to your repository Releases to enable browser flashing here.</p>'
            )
            flasher_section = f"""
      <section class="flasher" aria-labelledby="flasher-heading">
        <h2 id="flasher-heading">Firmware Releases &amp; Flashing</h2>
        <p class="hint">Publish a GitHub Release with merged <code>*-merged.bin</code> assets to enable one-click ESP Web Tools browser flashing here. Note: USB hotspot setup runs locally at <code>http://192.168.4.1/</code> when the watch AP is active.</p>
        {no_bin_action}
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
    button.btn:disabled {{ opacity: .5; cursor: not-allowed; }}
    .primary {{ background: #c8f690; color: #172013; }}
    .accent {{ background: #f2be47; color: #16181f; }}
    .secondary {{ background: #1e293b; color: #f8fafc; border: 1px solid #475569; }}
    .flasher {{
      margin-top: 1.35rem;
      padding-top: 1.25rem;
      border-top: 1px solid #23314d;
    }}
    .hint {{ font-size: .9rem; margin-bottom: .9rem; }}
    .warn-box {{
      background: #2b1d12;
      border: 1px solid #f59e0b;
      color: #fde68a;
      border-radius: 10px;
      padding: .75rem .9rem;
      margin-bottom: .9rem;
      font-size: .88rem;
      line-height: 1.45;
    }}
    .ack-row {{
      display: flex;
      align-items: center;
      gap: .65rem;
      min-height: 44px;
      margin-bottom: .85rem;
      color: #e2e8f0;
      font-size: .9rem;
      cursor: pointer;
    }}
    .ack-row input[type="checkbox"] {{
      width: 44px;
      height: 44px;
      min-width: 44px;
      min-height: 44px;
      margin: 0;
      padding: 10px;
      accent-color: #f2be47;
      cursor: pointer;
    }}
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
    .notice a {{ color: #7dd3fc; display: inline-flex; align-items: center; min-height: 44px; }}
    .fw-grid {{ display: grid; grid-template-columns: 1fr; gap: .85rem; margin-top: 1.1rem; }}
    .fw-card {{
      background: #091022;
      border: 1px solid #24324d;
      border-radius: 12px;
      padding: .9rem 1rem;
    }}
    .fw-card h3 {{ margin: 0 0 .5rem; font-size: .98rem; color: #f2be47; }}
    .fw-card h3 span {{ color: #94a3b8; font-weight: 500; }}
    .fw-card dl {{ margin: 0; display: grid; gap: .35rem; font-size: .84rem; }}
    .fw-card dl > div {{ display: grid; grid-template-columns: minmax(115px, auto) 1fr; gap: .6rem; }}
    .fw-card dt {{ color: #94a3b8; font-weight: 600; }}
    .fw-card dd {{ margin: 0; color: #e2e8f0; }}
    [hidden] {{ display: none !important; }}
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
        (stage_dir / "index.html").write_text(page.lstrip(), encoding="utf-8")
        sentinel = {
            "generator": "tools/build_pages_hub.py",
            "title": title,
            "manifests": [m["manifest"] for m in manifests],
        }
        (stage_dir / SENTINEL_FILE).write_text(json.dumps(sentinel, indent=2) + "\n", encoding="utf-8")
        _swap_staged_dir(stage_dir, validated_out)
    except Exception:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)
        raise

    return {
        "out_dir": str(validated_out),
        "has_quick_reference": has_quick,
        "has_companion": has_companion,
        "has_banner": has_banner,
        "has_firmware_selector": has_selector,
        "has_simulator": has_simulator,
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
    parser.add_argument(
        "--require-checksums",
        action="store_true",
        help="Fail when firmware binaries exist without a valid SHA256SUMS.txt.",
    )
    parser.add_argument(
        "--simulator",
        type=Path,
        default=None,
        help="Optional single-file offline WASM simulator HTML to publish as simulator.html.",
    )
    args = parser.parse_args(argv)
    summary = build_pages_hub(
        args.root.resolve(),
        args.out,
        firmware_dir=args.firmware_dir,
        require_checksums=args.require_checksums,
        simulator_file=args.simulator,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

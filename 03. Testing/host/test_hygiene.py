import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest
from urllib.parse import unquote
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import boilerplate_upgrade
import project
import security_audit

ROOT = Path(__file__).resolve().parents[2]

ALLOWED_ROOT_FILES = {
    ".editorconfig",
    ".gitattributes",
    ".gitignore",
    ".security-ignore.json",
    "AGENTS.md",
    "CHANGELOG.md",
    "CLAUDE.md",
    "GEMINI.md",
    "LICENSE",
    "README.md",
    "SECURITY.md",
    "platformio.ini",
    "project-status.json",
    "quick-reference.html",
}

ALLOWED_ROOT_DIRS = {
    ".agents",
    ".git",
    ".githooks",
    ".github",
    ".pio",
    ".pytest_cache",
    ".tmp",
    ".venv",
    "00. Requirements",
    "01. Planning",
    "02. Implementation",
    "03. Testing",
    "04. Documentation",
    "05. Go-Live",
    "__pycache__",
    "companion",
    "qa_screenshots",
    "tools",
    "venv",
}


def _read_png_meta(path: Path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path} is not a valid PNG"
    pos = 8
    ihdr = None
    idat = bytearray()
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", payload)
        elif kind == b"IDAT":
            idat.extend(payload)
        elif kind == b"IEND":
            break
        pos += 12 + length
    assert ihdr is not None, f"Missing IHDR in {path}"
    return ihdr, bytes(idat)


def _status_json():
    status_path = ROOT / "project-status.json"
    if status_path.is_file():
        return json.loads(status_path.read_text(encoding="utf-8"))
    return {}


class HygieneTests(unittest.TestCase):
    def test_repo_root_stays_tidy(self):
        state = _status_json()
        allowed_dirs = set(ALLOWED_ROOT_DIRS) | set(state.get("extra_allowed_root_dirs") or [])
        allowed_files = set(ALLOWED_ROOT_FILES) | set(state.get("extra_allowed_root_files") or [])
        unexpected = []
        for entry in ROOT.iterdir():
            if entry.is_dir():
                if entry.name not in allowed_dirs:
                    unexpected.append(f"dir:{entry.name}")
            elif entry.name not in allowed_files:
                unexpected.append(f"file:{entry.name}")
        self.assertEqual(unexpected, [], f"Unexpected root entries: {unexpected}")

    def test_agents_and_github_skills_are_byte_identical(self):
        project.check_skills_parity(ROOT)

    def test_header_banner_exists_with_exact_dimensions_and_readme_link(self):
        state = _status_json()
        banner_rel = str(state.get("header_banner") or "04. Documentation/header-banner.png").strip()
        banner = ROOT / banner_rel
        self.assertTrue(banner.is_file(), f"Missing {banner_rel}")
        (width, height, bit_depth, color_type, *_), _ = _read_png_meta(banner)
        if banner_rel == "04. Documentation/header-banner.png":
            self.assertEqual((width, height, bit_depth), (2240, 720, 8))
        else:
            self.assertGreaterEqual(width, 800)
            self.assertGreaterEqual(height, 250)
        self.assertIn(color_type, (2, 6))

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        encoded_rel = banner_rel.replace(" ", "%20")
        self.assertTrue(
            encoded_rel in readme or banner_rel in readme,
            f"README.md does not embed {banner_rel}",
        )

    def test_qa_screenshots_gallery_and_round_rgba_corners(self):
        state = _status_json()
        mode = str(state.get("qa_gallery_mode") or "full").strip().lower()
        if mode == "none":
            return
        qa_dir = ROOT / "qa_screenshots"
        self.assertTrue(qa_dir.is_dir(), "Missing qa_screenshots/ directory")
        for prefix in ("01_", "02_", "03_"):
            matches = sorted(qa_dir.glob(f"{prefix}*.png"))
            self.assertEqual(
                len(matches),
                1,
                f"Expected one {prefix}*.png round capture in {qa_dir}, found {[m.name for m in matches]}",
            )
            path = matches[0]
            (width, height, bit_depth, color_type, *_), idat = _read_png_meta(path)
            if mode == "full":
                self.assertEqual((width, height, bit_depth, color_type), (468, 468, 8, 6), path.name)
                raw = zlib.decompress(idat)
                stride = 1 + width * 4
                for x, y in ((0, 0), (467, 0), (0, 467), (467, 467)):
                    alpha = raw[y * stride + 1 + x * 4 + 3]
                    self.assertEqual(alpha, 0, f"{path.name} corner {(x, y)} must be transparent")
            else:
                self.assertEqual((width, height, bit_depth), (468, 468, 8), path.name)
                self.assertIn(color_type, (2, 6), path.name)

        if mode == "full":
            for name in ("04_quick_reference.png", "05_companion_mobile.png", "06_companion_desktop.png"):
                path = qa_dir / name
                self.assertTrue(path.is_file(), f"Missing {path}")
                (width, height, *_), _ = _read_png_meta(path)
                self.assertGreater(width, 0)
                self.assertGreater(height, 0)

    def test_version_parity_across_branding_readme_and_changelog(self):
        branding = json.loads((ROOT / "tools" / "branding.json").read_text(encoding="utf-8"))
        version = boilerplate_upgrade.normalize_version(branding["version"])
        pills = branding.get("pills") or []
        self.assertTrue(any(f"v{version}" in str(p.get("label", "")) for p in pills))

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        if "release-v" in readme:
            self.assertIn(f"release-v{version}-", readme)
        if "/releases/tag/v" in readme:
            self.assertIn(f"/releases/tag/v{version}", readme)

        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        match = re.search(r"^##\s+\[(v?\d+\.\d+\.\d+)\]", changelog, re.MULTILINE)
        self.assertIsNotNone(match, "CHANGELOG.md is missing a version heading")
        self.assertEqual(boilerplate_upgrade.normalize_version(match.group(1)), version)

    def test_markdown_files_valid_utf8_without_nul_bytes(self):
        skip = {".git", ".pio", "node_modules", ".venv", "venv", ".tmp"}
        for md in ROOT.rglob("*.md"):
            if any(part in skip for part in md.parts):
                continue
            raw = md.read_bytes()
            self.assertNotIn(b"\x00", raw, f"NUL byte in {md}")
            raw.decode("utf-8")

    def test_security_audit_passes_on_repo(self):
        self.assertEqual(security_audit.scan_repo(ROOT), [])

    def test_security_audit_catches_paths_and_secret_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            # Construct synthetic strings dynamically so this test file stays audit-clean.
            bad_path = "C:" + "\\Users\\" + "realperson\\secrets.txt"
            fake_key = "ghp_" + ("A1b2C3d4" * 4)
            (tmp_root / "notes.md").write_text(f"Path: {bad_path}\nKey: {fake_key}\n", encoding="utf-8")
            (tmp_root / "watch_config.h").write_text("#define WIFI_PASS \"demo\"\n", encoding="utf-8")
            findings = security_audit.scan_repo(tmp_root)
            rules = {item["rule"] for item in findings}
            self.assertIn("hardcoded_windows_user_path", rules)
            self.assertIn("tracked_local_secret_file", rules)
            self.assertIn("api_key_or_token", rules)
            secret_findings = [item for item in findings if item["rule"] == "api_key_or_token"]
            self.assertTrue(all(item["snippet"] == "[redacted]" for item in secret_findings))

    def test_doctor_report_is_healthy(self):
        report = project.doctor_report(ROOT, offline=True)
        self.assertTrue(report["layout_ok"], report["layout_error"])
        self.assertEqual(report["security_audit_findings"], 0)

    def test_branding_github_topics_are_valid(self):
        branding = json.loads((ROOT / "tools" / "branding.json").read_text(encoding="utf-8"))
        gh_cfg = branding.get("github") or {}
        self.assertTrue(str(gh_cfg.get("description", "")).strip())
        topics = project.validate_github_topics(gh_cfg.get("topics"))
        self.assertIn("m5stack-stopwatch", topics)
        self.assertIn("esp32-s3", topics)

    def test_markdown_internal_links_and_anchors_resolve(self):
        skip = {".git", ".pio", "node_modules", ".venv", "venv", ".tmp"}
        link_re = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
        heading_re = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")

        def github_slugs(md_path: Path) -> set[str]:
            slugs: set[str] = set()
            counts: dict[str, int] = {}
            in_fence = False
            for raw_line in md_path.read_text(encoding="utf-8").splitlines():
                stripped = raw_line.strip()
                if stripped.startswith("```"):
                    in_fence = not in_fence
                    continue
                if in_fence:
                    continue
                m = heading_re.match(raw_line)
                if not m:
                    continue
                text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", m.group(1))
                text = re.sub(r"<[^>]+>", "", text).replace("`", "")
                base = re.sub(r"[^\w\s-]", "", text.lower(), flags=re.UNICODE).strip().replace(" ", "-")
                if not base:
                    continue
                n = counts.get(base, 0)
                counts[base] = n + 1
                slugs.add(base if n == 0 else f"{base}-{n}")
            return slugs

        slug_cache: dict[Path, set[str]] = {}
        broken: list[str] = []
        for md in ROOT.rglob("*.md"):
            if any(part in skip for part in md.parts):
                continue
            in_fence = False
            for lineno, line in enumerate(md.read_text(encoding="utf-8").splitlines(), start=1):
                if line.strip().startswith("```"):
                    in_fence = not in_fence
                    continue
                if in_fence:
                    continue
                line_no_code = re.sub(r"`[^`]+`", "", line)
                for match in link_re.finditer(line_no_code):
                    href = match.group(1).strip("<>")
                    if href.startswith(("http://", "https://", "mailto:", "file://")):
                        continue
                    file_part, _, anchor = href.partition("#")
                    target = md if not file_part else (md.parent / unquote(file_part)).resolve()
                    if not target.exists():
                        broken.append(f"{md.relative_to(ROOT)}:{lineno} -> missing {href}")
                        continue
                    if anchor and target.is_file() and target.suffix.lower() == ".md":
                        if target not in slug_cache:
                            slug_cache[target] = github_slugs(target)
                        if anchor not in slug_cache[target]:
                            broken.append(f"{md.relative_to(ROOT)}:{lineno} -> missing anchor #{anchor} in {target.name}")
        self.assertEqual(broken, [], "Broken internal Markdown links:\n" + "\n".join(broken))

    def test_no_duplicate_legacy_layout_workflow(self):
        legacy = ROOT / ".github" / "workflows" / "project-layout.yml"
        verify = ROOT / ".github" / "workflows" / "verify.yml"
        if verify.is_file():
            self.assertFalse(
                legacy.exists(),
                "Remove redundant .github/workflows/project-layout.yml (verify.yml already runs project.py check).",
            )

    def test_verify_workflow_uses_offline_doctor(self):
        verify = ROOT / ".github" / "workflows" / "verify.yml"
        if not verify.is_file():
            return
        for lineno, line in enumerate(verify.read_text(encoding="utf-8").splitlines(), start=1):
            if "project.py doctor" in line:
                self.assertIn(
                    "--offline",
                    line,
                    f".github/workflows/verify.yml:{lineno} must invoke `project.py doctor --offline` in CI.",
                )

    def test_platformio_pinned_deps_and_portable_sdl(self):
        pio_ini = ROOT / "platformio.ini"
        if not pio_ini.is_file():
            return
        raw = pio_ini.read_text(encoding="utf-8")
        self.assertNotIn("msys64", raw.lower(), "Remove hardcoded MSYS2 paths from platformio.ini; use lvgl_sdl_flags.py.")
        dep_re = re.compile(r"^\s*(m5stack/M5Unified|m5stack/M5GFX|lvgl/lvgl)\b([^;\r\n]*)$", re.M)
        for match in dep_re.finditer(raw):
            pkg, spec = match.group(1), match.group(2).strip()
            self.assertTrue(
                spec.startswith("@") and "^" not in spec and "~" not in spec,
                f"Dependency `{pkg} {spec}` in platformio.ini must use an exact `@ <version>` pin.",
            )

    def test_no_stale_template_slug_in_entry_docs(self):
        for rel in ("AGENTS.md", "README.md"):
            path = ROOT / rel
            if path.is_file():
                self.assertNotIn(
                    "m5stack-stopwatch-template",
                    path.read_text(encoding="utf-8"),
                    f"Replace stale `m5stack-stopwatch-template` reference in {rel}.",
                )

    def test_no_superseded_legacy_duplicate_skills(self):
        superseded = {
            "m5stack-stopwatch-display-bringup",
            "diagnose-stopwatch-black-screen",
            "design-stopwatch-layout",
            "stopwatch-power-aod",
            "stopwatch-sensors-haptics",
            "stopwatch-provisioning-nvs",
            "stopwatch-user-qrc",
            "maintain-stopwatch-docs",
            "create-a-new-app",
        }
        for skill_root in (ROOT / ".agents" / "skills", ROOT / ".github" / "skills"):
            if not skill_root.is_dir():
                continue
            present = {p.name for p in skill_root.iterdir() if p.is_dir()} & superseded
            self.assertEqual(
                present,
                set(),
                f"Superseded pre-boilerplate skills in {skill_root.relative_to(ROOT)}: {sorted(present)}",
            )

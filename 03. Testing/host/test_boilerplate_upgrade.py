import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import boilerplate_upgrade
import project
import render_branding

ROOT = Path(__file__).resolve().parents[2]


def _git(cwd: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


def _commit_all(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", message, "--quiet")
    return _git(repo, "rev-parse", "HEAD")


class BoilerplateUpgradeTests(unittest.TestCase):
    def test_semver_parsing_and_comparison(self):
        self.assertEqual(boilerplate_upgrade.parse_semver("v1.2.3"), (1, 2, 3))
        self.assertEqual(boilerplate_upgrade.normalize_version("v01.02.03"), "1.2.3")
        self.assertEqual(boilerplate_upgrade.compare_semver("1.0.1", "v1.1.0"), -1)
        self.assertEqual(boilerplate_upgrade.compare_semver("v1.1.0", "1.1.0"), 0)
        self.assertEqual(boilerplate_upgrade.compare_semver("2.0.0", "1.9.9"), 1)
        with self.assertRaises(ValueError):
            boilerplate_upgrade.parse_semver("1.2")

    def test_manifest_classification_and_precedence(self):
        manifest = boilerplate_upgrade.load_manifest(ROOT)
        self.assertEqual(boilerplate_upgrade.classify_path("tools/project.py", manifest), "managed")
        self.assertEqual(boilerplate_upgrade.classify_path("03. Testing/host/test_hygiene.py", manifest), "managed")
        self.assertEqual(boilerplate_upgrade.classify_path(".agents/skills/boilerplate-upgrade/SKILL.md", manifest), "managed")
        self.assertEqual(boilerplate_upgrade.classify_path(".github/workflows/pages.yml", manifest), "managed")
        self.assertEqual(boilerplate_upgrade.classify_path(".github/workflows/release.yml", manifest), "merge")
        self.assertEqual(boilerplate_upgrade.classify_path(".github/workflows/verify.yml", manifest), "merge")
        self.assertEqual(boilerplate_upgrade.classify_path("README.md", manifest), "merge")
        self.assertEqual(boilerplate_upgrade.classify_path("companion/index.html", manifest), "merge")
        self.assertEqual(boilerplate_upgrade.classify_path("tools/branding.json", manifest), "project_owned")
        self.assertEqual(boilerplate_upgrade.classify_path("02. Implementation/firmware/src/main.cpp", manifest), "project_owned")
        self.assertEqual(boilerplate_upgrade.classify_path("qa_screenshots/01_watch_idle.png", manifest), "project_owned")
        self.assertEqual(boilerplate_upgrade.classify_path("custom/notes.txt", manifest), "unclassified")

    def test_parse_changelog_between_versions(self):
        changelog = """# Changelog

## [v1.2.0] - 2026-12-20

### Added
- Feature Z

### Upgrade notes for derived projects
- Run `python tools/project.py check`

## [v1.1.0] - 2026-12-09

### Added
- Feature Y

### Upgrade notes for derived projects
- Run `python tools/render_branding.py`

## [v1.0.1] - 2026-12-04

### Added
- Initial release
"""
        entries = boilerplate_upgrade.parse_changelog_between(changelog, "1.0.1", "1.2.0")
        self.assertEqual([e["version"] for e in entries], ["1.2.0", "1.1.0"])
        self.assertIn("python tools/project.py check", entries[0]["upgrade_notes"])
        self.assertIn("python tools/render_branding.py", entries[1]["upgrade_notes"])

    def test_adopt_records_lineage(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "adopted-watch"
            proj.mkdir()
            status = {
                "name": "Casio Adopt Test",
                "kind": "project",
                "stage": "05",
                "focus": "Shipped",
                "template_revision": "a" * 40,
            }
            (proj / "project-status.json").write_text(json.dumps(status), encoding="utf-8")
            rev = "b" * 40
            lineage = boilerplate_upgrade.adopt_boilerplate(proj, "1.1.0", revision=rev)
            self.assertEqual(lineage["version"], "1.1.0")
            self.assertEqual(lineage["revision"], rev)
            saved = project.read_status(proj)
            self.assertEqual(saved["boilerplate"]["version"], "1.1.0")
            self.assertEqual(saved["template_revision"], rev)

    def test_simulated_three_way_upgrade_between_local_tags(self):
        manifest = boilerplate_upgrade.load_manifest(ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            upstream = tmp_path / "upstream"
            bare = tmp_path / "upstream.git"
            derived = tmp_path / "derived"
            upstream.mkdir()
            _git(upstream, "init", "-b", "main")
            _git(upstream, "config", "user.email", "test@example.com")
            _git(upstream, "config", "user.name", "Test")

            (upstream / "tools").mkdir()
            (upstream / "02. Implementation" / "firmware").mkdir(parents=True)
            (upstream / "tools" / "boilerplate-manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            (upstream / "tools" / "project.py").write_text("# v1.0.0\n", encoding="utf-8")
            (upstream / "README.md").write_text("# Boilerplate\n\nIntro\n\n## Custom\n", encoding="utf-8")
            (upstream / "02. Implementation" / "firmware" / "app.cpp").write_text("// template\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text("## [v1.0.0] - 2026-12-01\n- Init\n", encoding="utf-8")
            rev_v100 = _commit_all(upstream, "v1.0.0")
            _git(upstream, "tag", "-a", "v1.0.0", "-m", "v1.0.0")

            # Fork derived project at v1.0.0 with project-owned edits and a merge-zone edit
            shutil.copytree(upstream, derived)
            _git(derived, "config", "user.email", "test@example.com")
            _git(derived, "config", "user.name", "Test")
            (derived / "project-status.json").write_text(
                json.dumps({
                    "name": "Derived Watch",
                    "kind": "project",
                    "stage": "02",
                    "focus": "Build dial",
                    "template_revision": rev_v100,
                    "boilerplate": {
                        "repo": boilerplate_upgrade.DEFAULT_REPO,
                        "version": "1.0.0",
                        "revision": rev_v100,
                        "synced_at": "2026-12-01",
                    },
                }),
                encoding="utf-8",
            )
            (derived / "02. Implementation" / "firmware" / "app.cpp").write_text("// custom watch app\n", encoding="utf-8")
            (derived / "README.md").write_text("# Derived Watch\n\nIntro\n\n## Custom\nMy notes.\n", encoding="utf-8")
            _commit_all(derived, "init derived")

            # Advance upstream to v1.1.0 touching managed, merge, and project_owned files
            (upstream / "tools" / "project.py").write_text("# v1.1.0\n", encoding="utf-8")
            (upstream / "README.md").write_text("# Boilerplate\n\nIntro v1.1.0\n\n## Custom\n", encoding="utf-8")
            (upstream / "02. Implementation" / "firmware" / "app.cpp").write_text("// upstream rewrite\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text(
                "## [v1.1.0] - 2026-12-09\n\n### Added\n- Tooling\n\n### Upgrade notes for derived projects\n- Verify host checks\n\n"
                "## [v1.0.0] - 2026-12-01\n- Init\n",
                encoding="utf-8",
            )
            rev_v110 = _commit_all(upstream, "v1.1.0")
            _git(upstream, "tag", "-a", "v1.1.0", "-m", "v1.1.0")
            _git(tmp_path, "clone", "--bare", str(upstream), str(bare))

            remote_url = bare.as_uri()
            info = boilerplate_upgrade.get_version_info(derived, remote_url=remote_url)
            self.assertEqual(info["status"], "update-available")
            self.assertEqual(info["latest_version"], "1.1.0")

            check_res = boilerplate_upgrade.upgrade_check(derived, remote_url=remote_url)
            self.assertEqual(len(check_res["entries"]), 1)
            self.assertIn("Verify host checks", check_res["entries"][0]["upgrade_notes"])

            plan_res = boilerplate_upgrade.upgrade_plan(derived, remote_url=remote_url)
            managed_paths = {i["path"] for i in plan_res["changes"]["managed"]}
            owned_paths = {i["path"] for i in plan_res["changes"]["project_owned"]}
            self.assertIn("tools/project.py", managed_paths)
            self.assertIn("02. Implementation/firmware/app.cpp", owned_paths)

            apply_res = boilerplate_upgrade.upgrade_apply(derived, remote_url=remote_url)
            self.assertEqual(apply_res["conflicts"], [])
            self.assertEqual(_git(derived, "branch", "--show-current"), "chore/boilerplate-upgrade-v1.1.0")
            self.assertEqual((derived / "tools" / "project.py").read_text(encoding="utf-8"), "# v1.1.0\n")
            self.assertEqual(
                (derived / "02. Implementation" / "firmware" / "app.cpp").read_text(encoding="utf-8"),
                "// custom watch app\n",
            )
            readme_after = (derived / "README.md").read_text(encoding="utf-8")
            self.assertIn("Intro v1.1.0", readme_after)
            self.assertIn("My notes.", readme_after)

            updated_status = project.read_status(derived)
            self.assertEqual(updated_status["boilerplate"]["version"], "1.1.0")
            self.assertEqual(updated_status["boilerplate"]["revision"], rev_v110)

    def test_init_project_in_place_without_banner_render(self):
        if project.read_status(ROOT).get("kind") != "template":
            self.skipTest("Template-only generation test")
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp) / "template-copy"
            _git(ROOT, "clone", "--quiet", str(ROOT), str(checkout))
            # Overlay current working files needed before commit so init operates on the latest tree.
            for rel in (
                "tools/project.py",
                "tools/branding.json",
                "tools/render_branding.py",
                "tools/qa_capture.py",
                "tools/boilerplate_upgrade.py",
                "tools/boilerplate-manifest.json",
                "tools/bench_hw.py",
                "tools/build_pages_hub.py",
                "tools/release_package.py",
                "tools/flash_update.py",
                "tools/png_inspect.py",
                "tools/security_gate.py",
                "tools/deps_check.py",
                "tools/deps-policy.json",
                "tools/auto_release.py",
                "tools/release.json",
                "tools/firmware_budget.py",
                "tools/check_documentation.py",
                "README.md",
                "04. Documentation/header-banner.png",
                "04. Documentation/USER_MANUAL.md",
                "04. Documentation/PROJECTS.md",
                "04. Documentation/BOILERPLATE-UPGRADES.md",
                "04. Documentation/HARDWARE-PLAYBOOK.md",
                "04. Documentation/STACK-REFERENCE.md",
                "04. Documentation/WRITING-GUIDE.md",
                "04. Documentation/VISUAL-GUIDE.md",
                "04. Documentation/GLOSSARY.md",
                "04. Documentation/firmware-selector.html",
                ".gitattributes",
                ".gitignore",
                ".github/release.yml",
                ".github/dependabot.yml",
                ".github/ISSUE_TEMPLATE/boilerplate_learning.md",
                ".github/workflows/auto-release.yml",
                ".github/workflows/dependency-review.yml",
                ".github/workflows/deps-check.yml",
                ".github/workflows/security-scan.yml",
                ".github/workflows/release.yml",
                ".github/workflows/pages.yml",
                "03. Testing/host/test_hygiene.py",
                "03. Testing/host/test_documentation.py",
                "03. Testing/host/test_boilerplate_upgrade.py",
            ):
                src = ROOT / rel
                dst = checkout / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            for skill in (
                "stopwatch-project",
                "maintain-project-docs",
                "boilerplate-upgrade",
                "boilerplate-contribute",
                "stopwatch-quick-reference",
                "stopwatch-device-bringup",
                "stopwatch-power-telemetry",
                "stopwatch-ui-layout",
                "stopwatch-sensors-audio",
                "stopwatch-storage-safemode",
                "security-and-deps",
            ):
                for root_dir in (".agents/skills", ".github/skills"):
                    dst = checkout / root_dir / skill / "SKILL.md"
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(ROOT / root_dir / skill / "SKILL.md", dst)

            project.init_project("Solar Timer", skip_banner=True, force=True, root=checkout)
            state = project.read_status(checkout)
            self.assertEqual(state["kind"], "project")
            self.assertEqual(state["name"], "Solar Timer")
            self.assertEqual(state["stage"], "00")
            self.assertEqual(state["boilerplate"]["repo"], boilerplate_upgrade.DEFAULT_REPO)
            branding = json.loads((checkout / "tools" / "branding.json").read_text(encoding="utf-8"))
            self.assertEqual(branding["version"], "0.1.0")
            self.assertEqual(branding["title_white"], "SOLAR")
            self.assertEqual(branding["title_gold"], "TIMER")
            readme = (checkout / "README.md").read_text(encoding="utf-8")
            self.assertIn("release-v0.1.0-", readme)
            self.assertIn('<h1 align="center">Solar Timer</h1>', readme)
            gh_topics = (branding.get("github") or {}).get("topics") or []
            self.assertIn("m5stack-stopwatch", gh_topics)
            self.assertNotIn("boilerplate", gh_topics)
            self.assertNotIn("template", gh_topics)

    def test_sync_github_metadata_dry_run_validates_topics(self):
        plan = project.sync_github_metadata(ROOT, repo="LegendaryLionMan/demo-watch", dry_run=True)
        self.assertEqual(plan["repo"], "LegendaryLionMan/demo-watch")
        self.assertIn("m5stack-stopwatch", plan["topics"])
        self.assertIn("--delete-branch-on-merge", plan["command"])
        with self.assertRaises(ValueError):
            project.validate_github_topics(["Invalid Space"])

    def test_canonical_repo_normalizes_legacy_slug(self):
        self.assertEqual(
            boilerplate_upgrade.canonical_repo("LegendaryLionMan/m5stack-stopwatch-template"),
            boilerplate_upgrade.DEFAULT_REPO,
        )
        self.assertEqual(
            boilerplate_upgrade.canonical_repo(boilerplate_upgrade.DEFAULT_REPO),
            boilerplate_upgrade.DEFAULT_REPO,
        )

    def test_render_branding_dial_image_and_missing_error(self):
        cfg = render_branding.default_branding_config()
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            (temp_root / "qa_screenshots").mkdir()
            (temp_root / "qa_screenshots" / "dial.png").write_bytes(
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
            )
            cfg["dial_image"] = "qa_screenshots/dial.png"
            html_out = render_branding.build_banner_html(cfg, base_dir=temp_root)
            self.assertIn("data:image/png;base64,", html_out)
            self.assertIn('class="dial-img"', html_out)

            cfg["dial_image"] = "qa_screenshots/does_not_exist.png"
            with self.assertRaises(FileNotFoundError):
                render_branding.build_banner_html(cfg, base_dir=temp_root)

    def test_check_owner_card_allows_offline_data_uris(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            (temp_root / "quick-reference.html").write_text(
                '<!doctype html><html><head>'
                '<link rel="icon" href="data:image/svg+xml,<svg xmlns=\'http://www.w3.org/2000/svg\'/>">'
                '</head><body>'
                '<img src="data:image/png;base64,iVBORw0KGgo=" alt="dial">'
                '<h2 id="controls">Controls</h2><h2 id="usb">USB</h2>'
                '</body></html>',
                encoding="utf-8",
            )
            project.check_owner_card(temp_root)

    def test_derived_project_custom_verification_and_quick_reference(self):
        if project.read_status(ROOT).get("kind") != "template":
            self.skipTest("Template-only derived checkout test")
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp) / "derived"
            _git(ROOT, "clone", "--quiet", str(ROOT), str(checkout))
            shutil.rmtree(checkout / "02. Implementation" / "firmware")
            shutil.rmtree(checkout / "03. Testing" / "companion")
            (checkout / "companion" / "custom-card.html").write_text(
                (ROOT / "quick-reference.html").read_text(encoding="utf-8").replace(
                    "04.%20Documentation/", "../04.%20Documentation/"
                ).replace(
                    "companion/index.html", "index.html"
                ),
                encoding="utf-8",
            )
            (checkout / "quick-reference.html").unlink()
            status = {
                "name": "Custom Watch",
                "kind": "project",
                "stage": "03",
                "focus": "Run custom host and build checks",
                "quick_reference": "companion/custom-card.html",
                "boilerplate": {
                    "repo": boilerplate_upgrade.DEFAULT_REPO,
                    "version": "1.2.0",
                    "revision": "a" * 40,
                    "synced_at": "2026-12-10",
                },
                "verification": [
                    {"name": "Echo host check", "scope": "host", "command": ["python", "-c", "print('ok')"]},
                    {"name": "Build placeholder", "scope": "build", "command": ["python", "-c", "print('build')"]},
                ],
            }
            marker = checkout / "build_ran.txt"
            status["verification"] = [
                {"name": "Echo host check", "scope": "host", "command": ["python", "-c", "print('ok')"]},
                {
                    "name": "Build check",
                    "scope": "build",
                    "command": ["python", "-c", f"from pathlib import Path; Path({str(marker)!r}).write_text('ran')"],
                },
            ]
            project.write_status(checkout, status)
            for rel in (
                "tools/project.py",
                "tools/boilerplate_upgrade.py",
                "tools/build_pages_hub.py",
                "tools/flash_update.py",
                "tools/png_inspect.py",
                "tools/security_gate.py",
                "tools/deps_check.py",
                "tools/deps-policy.json",
                "tools/auto_release.py",
                "tools/release.json",
                "tools/firmware_budget.py",
                "tools/check_documentation.py",
                "03. Testing/host/test_documentation.py",
                "04. Documentation/STACK-REFERENCE.md",
                "04. Documentation/WRITING-GUIDE.md",
                "04. Documentation/VISUAL-GUIDE.md",
                "04. Documentation/GLOSSARY.md",
                "04. Documentation/firmware-selector.html",
                ".github/ISSUE_TEMPLATE/boilerplate_learning.md",
                ".github/workflows/auto-release.yml",
                ".github/workflows/security-scan.yml",
                ".github/workflows/deps-check.yml",
                ".github/workflows/dependency-review.yml",
            ):
                dst = checkout / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, dst)
            for root_dir in (".agents/skills", ".github/skills"):
                for skill in ("boilerplate-contribute", "security-and-deps"):
                    dst = checkout / root_dir / skill / "SKILL.md"
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(ROOT / root_dir / skill / "SKILL.md", dst)
            loaded = project.check(checkout)
            self.assertTrue(project.uses_project_verification(loaded))
            with mock.patch.object(project.subprocess, "run") as run_mock:
                project.verify_project(loaded, native_only=True, root=checkout)
            commands = [call.args[0] for call in run_mock.call_args_list]
            self.assertTrue(any("security_audit.py" in " ".join(c) for c in commands))
            self.assertTrue(any("03. Testing/host" in " ".join(c) for c in commands))
            self.assertTrue(any("print('ok')" in " ".join(c) for c in commands))
            self.assertFalse(any("build_ran.txt" in " ".join(c) for c in commands))

    def test_check_skills_parity_detects_nested_file_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            for base in (".agents/skills/demo", ".github/skills/demo"):
                (temp_root / base / "references").mkdir(parents=True)
                (temp_root / base / "SKILL.md").write_text("# Demo\n", encoding="utf-8")
                (temp_root / base / "references" / "note.md").write_text("same\n", encoding="utf-8")
            project.check_skills_parity(temp_root)
            (temp_root / ".github/skills/demo/references/note.md").write_text("drifted\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                project.check_skills_parity(temp_root)

    def test_format_fleet_markdown_table(self):
        table = boilerplate_upgrade.format_fleet_markdown({
            "latest_boilerplate_version": "1.2.0",
            "repos": [
                {
                    "name": "m5stack-stopwatch-ampwatch",
                    "app_release": "v1.1.0",
                    "boilerplate_version": "1.1.0",
                    "boilerplate_revision": "74df2e8",
                    "stale_repo": True,
                    "status": "update-available",
                    "main_protected": False,
                    "discussions": True,
                    "pages": False,
                },
            ],
        })
        self.assertIn("Boilerplate latest release: `v1.2.0`", table)
        self.assertIn("`m5stack-stopwatch-ampwatch`", table)
        self.assertIn("**update-available**", table)
        self.assertIn("stale `boilerplate.repo`", table)

    def test_sync_github_protect_main_dry_run(self):
        plan = project.sync_github_metadata(
            ROOT, repo="LegendaryLionMan/demo-watch", dry_run=True, protect_main=True
        )
        self.assertTrue(plan["protect_main"])
        bp = plan["branch_protection"]
        self.assertEqual(bp["required_status_checks"]["contexts"], ["merge-ready"])
        self.assertEqual(bp["required_pull_request_reviews"]["required_approving_review_count"], 0)
        self.assertTrue(bp["enforce_admins"])

    def test_bump_version_updates_branding_and_readme(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            (temp_root / "tools").mkdir()
            (temp_root / "tools" / "branding.json").write_text(
                json.dumps({
                    "version": "1.0.0",
                    "pills": [{"label": "v1.0.0 · MIT", "tone": "gold"}],
                }),
                encoding="utf-8",
            )
            (temp_root / "README.md").write_text(
                '<a href="https://example.invalid/releases/tag/v1.0.0">'
                '<img src="https://img.shields.io/badge/release-v1.0.0-f0c53c?style=for-the-badge"></a>\n'
                'Current release: [`v1.0.0`](https://example.invalid/releases/tag/v1.0.0)\n',
                encoding="utf-8",
            )
            res = project.bump_version(temp_root, "v1.3.0", skip_banner=True)
            self.assertEqual(res["version"], "1.3.0")
            branding = json.loads((temp_root / "tools" / "branding.json").read_text(encoding="utf-8"))
            self.assertEqual(branding["version"], "1.3.0")
            self.assertTrue(any("v1.3.0" in p["label"] for p in branding["pills"]))
            readme = (temp_root / "README.md").read_text(encoding="utf-8")
            self.assertIn("release-v1.3.0-", readme)
            self.assertIn("/releases/tag/v1.3.0", readme)

    def test_multi_llm_lock_acquire_conflict_force_and_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            hw_lock = temp_root / "hw.lock.json"
            locked = project.acquire_lock(temp_root, owner="codex", note="editing firmware", ttl_minutes=30)
            self.assertEqual(locked["owner"], "codex")
            with self.assertRaises(ValueError):
                project.acquire_lock(temp_root, owner="claude", note="also editing")
            forced = project.acquire_lock(temp_root, owner="claude", note="takeover", force=True)
            self.assertEqual(forced["owner"], "claude")
            res = project.release_lock(temp_root)
            self.assertTrue(res["released"])

            hw_res = project.acquire_lock(
                temp_root, owner="gemini", note="flashing C152", hardware=True, hw_lock_path=hw_lock
            )
            self.assertEqual(hw_res["scope"], "hardware")
            with self.assertRaises(ValueError):
                project.acquire_lock(temp_root, owner="codex", hardware=True, hw_lock_path=hw_lock)
            self.assertTrue(project.release_lock(temp_root, hardware=True, hw_lock_path=hw_lock)["released"])

            # Expired lock should not block another agent.
            expired_path = project.lock_file_path(temp_root, hardware=False)
            expired_path.parent.mkdir(parents=True, exist_ok=True)
            expired_path.write_text(
                json.dumps({"owner": "old", "expires_at": "2020-01-01T00:00:00Z"}),
                encoding="utf-8",
            )
            reacquired = project.acquire_lock(temp_root, owner="new-agent", note="fresh session")
            self.assertEqual(reacquired["owner"], "new-agent")

    def test_legacy_layout_check_allows_optional_companion_and_header(self):
        if project.read_status(ROOT).get("kind") != "template":
            self.skipTest("Template-only legacy layout check")
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp) / "legacy"
            _git(ROOT, "clone", "--quiet", str(ROOT), str(checkout))
            shutil.rmtree(checkout / "02. Implementation" / "firmware")
            shutil.rmtree(checkout / "03. Testing" / "companion")
            (checkout / "companion" / "index.html").unlink()
            card_path = checkout / "quick-reference.html"
            card_path.write_text(
                card_path.read_text(encoding="utf-8").replace('href="companion/index.html"', 'href="#usb"'),
                encoding="utf-8",
            )
            (checkout / "04. Documentation" / "PROJECTS.md").unlink()
            (checkout / "docs").mkdir()
            shutil.copy2(ROOT / "04. Documentation" / "header-banner.png", checkout / "docs" / "legacy-banner.png")
            (checkout / "04. Documentation" / "header-banner.png").unlink()
            status = {
                "name": "Legacy Watch",
                "kind": "project",
                "stage": "05",
                "focus": "Shipped",
                "companion_index": None,
                "header_banner": "docs/legacy-banner.png",
                "extra_allowed_root_dirs": ["docs"],
                "qa_gallery_mode": "dials-only",
                "boilerplate": {
                    "repo": boilerplate_upgrade.DEFAULT_REPO,
                    "version": "1.3.0",
                    "revision": "a" * 40,
                    "synced_at": "2026-12-10",
                },
                "verification": [
                    {"name": "Host echo", "scope": "host", "command": ["python", "-c", "print('ok')"]},
                ],
            }
            project.write_status(checkout, status)
            for rel in (
                "tools/project.py",
                "tools/boilerplate_upgrade.py",
                "tools/build_pages_hub.py",
                "tools/flash_update.py",
                "tools/png_inspect.py",
                "tools/security_gate.py",
                "tools/deps_check.py",
                "tools/deps-policy.json",
                "tools/auto_release.py",
                "tools/release.json",
                "tools/firmware_budget.py",
                "tools/check_documentation.py",
                "03. Testing/host/test_documentation.py",
                "04. Documentation/STACK-REFERENCE.md",
                "04. Documentation/WRITING-GUIDE.md",
                "04. Documentation/VISUAL-GUIDE.md",
                "04. Documentation/GLOSSARY.md",
                "04. Documentation/firmware-selector.html",
                ".github/ISSUE_TEMPLATE/boilerplate_learning.md",
                ".github/workflows/auto-release.yml",
                ".github/workflows/security-scan.yml",
                ".github/workflows/deps-check.yml",
                ".github/workflows/dependency-review.yml",
            ):
                dst = checkout / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, dst)
            for root_dir in (".agents/skills", ".github/skills"):
                for skill in ("boilerplate-contribute", "security-and-deps"):
                    dst = checkout / root_dir / skill / "SKILL.md"
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(ROOT / root_dir / skill / "SKILL.md", dst)
            loaded = project.check(checkout)
            self.assertIsNone(loaded["companion_index"])

    def test_fleet_markdown_includes_in_work_column(self):
        table = boilerplate_upgrade.format_fleet_markdown({
            "latest_boilerplate_version": "1.4.0",
            "repos": [
                {
                    "name": "m5stack-stopwatch-pixelpocketcolor",
                    "app_release": "v2.2.0",
                    "boilerplate_version": "1.2.0",
                    "boilerplate_revision": "7e743ab",
                    "stale_repo": False,
                    "status": "update-available",
                    "main_protected": True,
                    "discussions": True,
                    "pages": True,
                    "in_work": ["#9: [IN WORK] UI pass (claude)"],
                },
            ],
        })
        self.assertIn("| In Work |", table)
        self.assertIn("#9: [IN WORK] UI pass (claude)", table)

    def test_online_freshness_and_pre_push_hook_block_stale_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            origin = root / "origin.git"
            _git(root, "init", "--bare", "--initial-branch=main", str(origin))

            clone_a = root / "clone_a"
            _git(root, "clone", "--quiet", str(origin), str(clone_a))
            _git(clone_a, "config", "user.name", "Test Bot")
            _git(clone_a, "config", "user.email", "test@example.invalid")
            (clone_a / ".githooks").mkdir()
            hook_dst = clone_a / ".githooks" / "pre-push"
            shutil.copy2(ROOT / ".githooks" / "pre-push", hook_dst)
            hook_dst.chmod(hook_dst.stat().st_mode | 0o111)
            _git(clone_a, "config", "--local", "core.hooksPath", ".githooks")
            (clone_a / "README.md").write_text("# v1\n", encoding="utf-8")
            _commit_all(clone_a, "init main")
            # Initial push creating remote main must succeed even with hook enabled.
            _git(clone_a, "push", "--quiet", "-u", "origin", "main")

            fresh = project.check_remote_main_freshness(clone_a)
            self.assertEqual(fresh["status"], "up-to-date")
            self.assertFalse(fresh["behind"])

            # Direct push to existing remote main is rejected.
            _git(clone_a, "commit", "--allow-empty", "-m", "direct main attempt", "--quiet")
            ahead = project.check_remote_main_freshness(clone_a)
            self.assertEqual(ahead["status"], "ahead")
            self.assertFalse(ahead["behind"])
            direct_proc = subprocess.run(
                ["git", "push", "origin", "main"],
                cwd=clone_a,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(direct_proc.returncode, 0)
            self.assertIn("pull request", direct_proc.stderr.lower())

            # Advance clone_a back to origin/main and start a feature branch.
            _git(clone_a, "reset", "--hard", "origin/main", "--quiet")
            _git(clone_a, "checkout", "-q", "-b", "feat/work")
            (clone_a / "feature.txt").write_text("work\n", encoding="utf-8")
            _commit_all(clone_a, "feature commit")

            # Push another commit to origin/main from clone_b so clone_a is now behind online origin/main.
            clone_b = root / "clone_b"
            _git(root, "clone", "--quiet", str(origin), str(clone_b))
            _git(clone_b, "config", "user.name", "Other Bot")
            _git(clone_b, "config", "user.email", "other@example.invalid")
            (clone_b / "upstream.txt").write_text("new\n", encoding="utf-8")
            _commit_all(clone_b, "upstream main commit")
            _git(clone_b, "push", "--quiet", "origin", "main")

            behind = project.check_remote_main_freshness(clone_a)
            self.assertEqual(behind["status"], "behind")
            self.assertTrue(behind["behind"])

            offline_res = project.check_remote_main_freshness(clone_a, offline=True)
            self.assertEqual(offline_res["status"], "offline")
            self.assertFalse(offline_res["behind"])

            clean_env = os.environ.copy()
            clean_env.pop("STOPWATCH_OFFLINE", None)
            clean_env.pop("STOPWATCH_ALLOW_BEHIND", None)
            stale_push = subprocess.run(
                ["git", "push", "-u", "origin", "feat/work"],
                cwd=clone_a,
                capture_output=True,
                text=True,
                env=clean_env,
            )
            self.assertNotEqual(stale_push.returncode, 0)
            self.assertIn("behind online origin/main", stale_push.stderr)

            clean_env["STOPWATCH_ALLOW_BEHIND"] = "1"
            override_push = subprocess.run(
                ["git", "push", "-u", "origin", "feat/work"],
                cwd=clone_a,
                capture_output=True,
                text=True,
                env=clean_env,
            )
            self.assertEqual(override_push.returncode, 0, override_push.stderr)

    def test_online_sync_report_offline_schema(self):
        report = project.doctor_report(ROOT, offline=True)
        online = report.get("online")
        self.assertIsInstance(online, dict)
        self.assertTrue(online["offline"])
        self.assertEqual(online["remote_main"]["status"], "offline")
        self.assertEqual(online["github_locks"]["status"], "offline")
        self.assertIsInstance(online["boilerplate"], dict)
        self.assertEqual(online["boilerplate"]["status"], "offline")

    def test_sync_github_enable_codeql_dry_run(self):
        plan = project.sync_github_metadata(
            ROOT, repo="LegendaryLionMan/demo-watch", dry_run=True, enable_codeql=True
        )
        self.assertTrue(plan["enable_codeql"])
        self.assertEqual(plan["codeql_default_setup"], {"state": "configured", "query_suite": "default"})

    def test_upgrade_with_clashing_sibling_tags_uses_boilerplate_namespace(self):
        manifest = boilerplate_upgrade.load_manifest(ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            upstream = tmp_path / "upstream"
            bare = tmp_path / "upstream.git"
            derived = tmp_path / "derived"
            upstream.mkdir()
            _git(upstream, "init", "-b", "main")
            _git(upstream, "config", "user.email", "test@example.com")
            _git(upstream, "config", "user.name", "Test")
            (upstream / "tools").mkdir()
            (upstream / "tools" / "boilerplate-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            (upstream / "tools" / "project.py").write_text("# v1.0.0\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text("## [v1.0.0] - 2026-12-01\n- Init\n", encoding="utf-8")
            rev_v100 = _commit_all(upstream, "v1.0.0")
            _git(upstream, "tag", "-a", "v1.0.0", "-m", "upstream v1.0.0")

            shutil.copytree(upstream, derived)
            _git(derived, "config", "user.email", "test@example.com")
            _git(derived, "config", "user.name", "Test")
            (derived / "project-status.json").write_text(
                json.dumps({
                    "name": "Sibling With Own Tags",
                    "kind": "project",
                    "stage": "05",
                    "focus": "Ship",
                    "template_revision": rev_v100,
                    "boilerplate": {
                        "repo": boilerplate_upgrade.DEFAULT_REPO,
                        "version": "1.0.0",
                        "revision": rev_v100,
                        "synced_at": "2026-12-01",
                    },
                }),
                encoding="utf-8",
            )
            _commit_all(derived, "sibling own release v1.0.0")
            sibling_v100_sha = _git(derived, "rev-parse", "HEAD")
            _git(derived, "tag", "-fa", "v1.0.0", "-m", "sibling v1.0.0")

            (upstream / "tools" / "project.py").write_text("# v1.1.0\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text(
                "## [v1.1.0] - 2026-12-09\n\n### Upgrade notes for derived projects\n- Done\n\n"
                "## [v1.0.0] - 2026-12-01\n- Init\n",
                encoding="utf-8",
            )
            _commit_all(upstream, "v1.1.0")
            _git(upstream, "tag", "-a", "v1.1.0", "-m", "upstream v1.1.0")
            _git(tmp_path, "clone", "--bare", str(upstream), str(bare))

            remote_url = bare.as_uri()
            plan_res = boilerplate_upgrade.upgrade_plan(derived, remote_url=remote_url)
            self.assertEqual(plan_res["from_ref"], rev_v100)
            self.assertEqual(plan_res["to_ref"], "refs/boilerplate/tags/v1.1.0")

            apply_res = boilerplate_upgrade.upgrade_apply(derived, remote_url=remote_url)
            self.assertEqual(apply_res["conflicts"], [])
            # Sibling's own v1.0.0 tag and remotes stay untouched.
            self.assertEqual(_git(derived, "rev-parse", "v1.0.0^{commit}"), sibling_v100_sha)
            self.assertEqual(_git(derived, "rev-parse", "refs/boilerplate/tags/v1.0.0^{commit}"), rev_v100)
            self.assertEqual(_git(derived, "remote"), "")

    def test_list_and_portuguese_lineage_read_adopt_and_upgrade(self):
        manifest = boilerplate_upgrade.load_manifest(ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            upstream = tmp_path / "upstream"
            bare = tmp_path / "upstream.git"
            derived = tmp_path / "derived"
            upstream.mkdir()
            _git(upstream, "init", "-b", "main")
            _git(upstream, "config", "user.email", "test@example.com")
            _git(upstream, "config", "user.name", "Test")
            (upstream / "tools").mkdir()
            (upstream / "tools" / "boilerplate-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            (upstream / "tools" / "project.py").write_text("# v1.0.0\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text("## [v1.0.0] - 2026-12-01\n- Init\n", encoding="utf-8")
            rev_v100 = _commit_all(upstream, "v1.0.0")
            _git(upstream, "tag", "-a", "v1.0.0", "-m", "v1.0.0")

            other_entry = {
                "repositorio": "LegendaryLionMan/legendarylionman-webapp-boilerplate",
                "versao": "v1.1.0",
                "revisao": "f" * 40,
            }
            shutil.copytree(upstream, derived)
            _git(derived, "config", "user.email", "test@example.com")
            _git(derived, "config", "user.name", "Test")
            (derived / "project-status.json").write_text(
                json.dumps({
                    "name": "Dual Boilerplate App",
                    "kind": "project",
                    "stage": "02",
                    "focus": "Dual",
                    "template_revision": rev_v100,
                    "boilerplate": [
                        other_entry,
                        {
                            "repositorio": "LegendaryLionMan/m5stack-stopwatch-template",
                            "versao": "v1.0.0",
                            "revisao": rev_v100,
                            "sincronizado_em": "2026-12-01",
                        },
                    ],
                }),
                encoding="utf-8",
            )
            _commit_all(derived, "init dual")

            loaded = project.read_status(derived)
            self.assertEqual(loaded["name"], "Dual Boilerplate App")
            info = boilerplate_upgrade.get_version_info(derived, offline=True)
            self.assertEqual(info["current_version"], "1.0.0")
            self.assertEqual(info["current_revision"], rev_v100)
            self.assertTrue(info["stale_repo"])
            self.assertTrue(info["non_standard_lineage"])
            self.assertIn("Update boilerplate.repo", info["hint"])

            # Upgrading preserves the other boilerplate entry untouched while normalizing StopWatch's entry.
            (upstream / "tools" / "project.py").write_text("# v1.1.0\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text("## [v1.1.0] - 2026-12-09\n- Update\n## [v1.0.0] - 2026-12-01\n- Init\n", encoding="utf-8")
            rev_v110 = _commit_all(upstream, "v1.1.0")
            _git(upstream, "tag", "-a", "v1.1.0", "-m", "v1.1.0")
            _git(tmp_path, "clone", "--bare", str(upstream), str(bare))

            apply_res = boilerplate_upgrade.upgrade_apply(derived, remote_url=bare.as_uri())
            self.assertEqual(apply_res["conflicts"], [])
            saved = project.read_status(derived)
            self.assertIsInstance(saved["boilerplate"], list)
            self.assertEqual(saved["boilerplate"][0], other_entry)
            self.assertEqual(saved["boilerplate"][1]["repo"], boilerplate_upgrade.DEFAULT_REPO)
            self.assertEqual(saved["boilerplate"][1]["version"], "1.1.0")
            self.assertEqual(saved["boilerplate"][1]["revision"], rev_v110)

    def test_dotfiles_template_only_pending_merge_and_repair(self):
        manifest = boilerplate_upgrade.load_manifest(ROOT)
        self.assertEqual(boilerplate_upgrade.classify_path(".gitignore", manifest), "merge")
        self.assertEqual(boilerplate_upgrade.classify_path(".github/workflows/fleet-check.yml", manifest), "template_only")
        self.assertEqual(boilerplate_upgrade.classify_path("tools/release.json", manifest), "project_owned")
        self.assertEqual(boilerplate_upgrade.classify_path("tools/deps-policy.json", manifest), "project_owned")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            upstream = tmp_path / "upstream"
            bare = tmp_path / "upstream.git"
            derived = tmp_path / "derived"
            upstream.mkdir()
            _git(upstream, "init", "-b", "main")
            _git(upstream, "config", "user.email", "test@example.com")
            _git(upstream, "config", "user.name", "Test")
            (upstream / "tools").mkdir()
            (upstream / ".github" / "workflows").mkdir(parents=True)
            v1_manifest = {
                "schema_version": 1,
                "managed": ["tools/project.py"],
                "merge": ["README.md"],
                "project_owned": ["project-status.json", "tools/release.json"],
            }
            (upstream / "tools" / "boilerplate-manifest.json").write_text(json.dumps(v1_manifest), encoding="utf-8")
            (upstream / "tools" / "project.py").write_text("# v1\n", encoding="utf-8")
            (upstream / "tools" / "release.json").write_text('{"custom":"template"}\n', encoding="utf-8")
            (upstream / "README.md").write_text("# Base v1\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text("## [v1.0.0] - 2026-12-01\n- Init\n", encoding="utf-8")
            rev1 = _commit_all(upstream, "v1")
            _git(upstream, "tag", "-a", "v1.0.0", "-m", "v1.0.0")

            shutil.copytree(upstream, derived)
            _git(derived, "config", "user.email", "test@example.com")
            _git(derived, "config", "user.name", "Test")
            (derived / "project-status.json").write_text(json.dumps({
                "name": "Partial Watch",
                "kind": "project",
                "stage": "02",
                "focus": "Upgrade",
                "template_revision": rev1,
                "boilerplate": {"repo": boilerplate_upgrade.DEFAULT_REPO, "version": "1.0.0", "revision": rev1, "synced_at": "2026-12-01"},
            }), encoding="utf-8")
            (derived / "tools" / "release.json").write_text('{"custom":"owned"}\n', encoding="utf-8")
            _commit_all(derived, "derived init")

            # Upstream v1.1.0 adds a new managed tool & workflow while modifying template-only fleet-check.yml
            v2_manifest = {
                "schema_version": 1,
                "managed": ["tools/project.py", "tools/security_gate.py", ".github/workflows/security-scan.yml"],
                "merge": ["README.md"],
                "project_owned": ["project-status.json", "tools/release.json"],
                "template_only": [".github/workflows/fleet-check.yml"],
            }
            (upstream / "tools" / "boilerplate-manifest.json").write_text(json.dumps(v2_manifest), encoding="utf-8")
            (upstream / "tools" / "project.py").write_text("# v2\n", encoding="utf-8")
            (upstream / "tools" / "security_gate.py").write_text("# new managed tool\n", encoding="utf-8")
            (upstream / ".github" / "workflows" / "security-scan.yml").write_text("name: Sec\n", encoding="utf-8")
            (upstream / ".github" / "workflows" / "fleet-check.yml").write_text("name: Fleet\n", encoding="utf-8")
            (upstream / "tools" / "release.json").write_text('{"custom":"changed-upstream"}\n', encoding="utf-8")
            (upstream / "README.md").write_text("# Base v2\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text("## [v1.1.0] - 2026-12-09\n- v2\n## [v1.0.0] - 2026-12-01\n- Init\n", encoding="utf-8")
            rev2 = _commit_all(upstream, "v2")
            _git(upstream, "tag", "-a", "v1.1.0", "-m", "v1.1.0")
            _git(tmp_path, "clone", "--bare", str(upstream), str(bare))

            url = bare.as_uri()
            partial = boilerplate_upgrade.upgrade_apply(derived, remote_url=url, managed_only=True)
            self.assertEqual(partial["conflicts"], [])
            self.assertTrue((derived / "tools" / "security_gate.py").is_file())
            self.assertTrue((derived / ".github" / "workflows" / "security-scan.yml").is_file())
            self.assertFalse((derived / ".github" / "workflows" / "fleet-check.yml").exists())
            self.assertIn("owned", (derived / "tools" / "release.json").read_text(encoding="utf-8"))
            st_partial = project.read_status(derived)
            self.assertEqual(st_partial["boilerplate"]["version"], "1.0.0")
            self.assertEqual(st_partial["boilerplate"]["pending_target_version"], "1.1.0")
            self.assertIn("README.md", st_partial["boilerplate"]["pending_merge_paths"])
            _commit_all(derived, "managed only commit")

            # Completing full upgrade applies deferred merge paths idempotently and clears pending markers!
            full = boilerplate_upgrade.upgrade_apply(derived, remote_url=url, managed_only=False)
            self.assertEqual(full["conflicts"], [])
            self.assertEqual((derived / "README.md").read_text(encoding="utf-8"), "# Base v2\n")
            st_full = project.read_status(derived)
            self.assertEqual(st_full["boilerplate"]["version"], "1.1.0")
            self.assertEqual(st_full["boilerplate"]["revision"], rev2)
            self.assertNotIn("pending_merge_paths", st_full["boilerplate"])

            # Repair restores a deleted managed file cleanly
            (derived / "tools" / "security_gate.py").unlink()
            rep = boilerplate_upgrade.repair_boilerplate(derived, remote_url=url)
            self.assertIn("tools/security_gate.py", rep["restored"])
            self.assertTrue((derived / "tools" / "security_gate.py").is_file())

    def test_atomic_locks_lease_checks_and_scoped_github_unlock(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            l1 = project.acquire_lock(temp_root, owner="worker", note="task 1", ttl_minutes=30)
            self.assertTrue(l1["lease_id"])
            # Identical worker name must NOT clobber active lock!
            with self.assertRaisesRegex(ValueError, "Blocked"):
                project.acquire_lock(temp_root, owner="worker", note="task 2")
            # Renewal works only with matching lease_id & owner
            renewed = project.acquire_lock(temp_root, owner="worker", lease_id=l1["lease_id"], renew=True, ttl_minutes=60)
            self.assertEqual(renewed["lease_id"], l1["lease_id"])
            with self.assertRaisesRegex(ValueError, "held by worker"):
                project.release_lock(temp_root, owner="other-worker")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                project.release_lock(temp_root, lease_id="wrong-lease")
            self.assertTrue(project.release_lock(temp_root, owner="worker", lease_id=l1["lease_id"])["released"])

            # Scoped GitHub unlock closes ONLY stored issue #41, leaving #42 open
            closed_nums = []
            def fake_subproc(cmd, **_kw):
                if cmd[:3] == ["gh", "issue", "close"]:
                    closed_nums.append(int(cmd[3]))
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with (
                mock.patch.object(project.subprocess, "run", side_effect=fake_subproc),
                mock.patch.object(project.subprocess, "check_output", return_value="https://github.com/o/r/issues/41\n"),
                mock.patch.object(project, "_resolve_github_slug", return_value="o/r"),
            ):
                gh_lock = project.acquire_lock(temp_root, owner="worker", github=True)
                self.assertEqual(gh_lock["github_issue_number"], 41)
                res = project.release_lock(temp_root, owner="worker", lease_id=gh_lock["lease_id"], github=True)
                self.assertEqual(res["closed_issues"], [41])
                self.assertEqual(closed_nums, [41])

            # Failed GitHub close keeps lock + retry metadata
            with (
                mock.patch.object(project.subprocess, "run", side_effect=[subprocess.CompletedProcess([], 0, "", ""), subprocess.CalledProcessError(1, "gh")]),
                mock.patch.object(project.subprocess, "check_output", return_value="https://github.com/o/r/issues/55\n"),
                mock.patch.object(project, "_resolve_github_slug", return_value="o/r"),
            ):
                gh_lock2 = project.acquire_lock(temp_root, owner="worker", github=True)
                with self.assertRaisesRegex(ValueError, "retained for retry"):
                    project.release_lock(temp_root, owner="worker", lease_id=gh_lock2["lease_id"], github=True)
                retained = project.read_lock(project.lock_file_path(temp_root))
                self.assertTrue(retained["pending_github_close"])
                self.assertEqual(retained["github_issue_number"], 55)

    def test_pilot_manifest_preserves_custom_paths_glossary_local_and_second_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            upstream = temp_root / "upstream"
            derived = temp_root / "derived"
            bare = temp_root / "upstream.git"

            upstream.mkdir()
            _git(upstream, "init", "-b", "main")
            _git(upstream, "config", "user.email", "test@example.com")
            _git(upstream, "config", "user.name", "Test")
            manifest = {
                "schema_version": 1,
                "boilerplate_repo": boilerplate_upgrade.DEFAULT_REPO,
                "managed": ["04. Documentation/WRITING-GUIDE.md", "tools/check_documentation.py"],
                "merge": ["README.md", "04. Documentation/firmware-selector.html"],
                "project_owned": ["project-status.json", "04. Documentation/GLOSSARY-LOCAL.md"],
            }
            (upstream / "tools").mkdir()
            (upstream / "04. Documentation").mkdir()
            (upstream / "tools" / "boilerplate-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            (upstream / "tools" / "check_documentation.py").write_text("V = 1\n", encoding="utf-8")
            (upstream / "04. Documentation" / "WRITING-GUIDE.md").write_text("# Guide v1\n", encoding="utf-8")
            (upstream / "04. Documentation" / "firmware-selector.html").write_text("<h1>Selector v1</h1>\n", encoding="utf-8")
            (upstream / "04. Documentation" / "GLOSSARY-LOCAL.md").write_text("# upstream template note\n", encoding="utf-8")
            (upstream / "README.md").write_text("# App v1\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text("## [v1.0.0] - 2026-12-01\n- Init\n", encoding="utf-8")
            (upstream / "project-status.json").write_text('{"kind":"template","name":"B","stage":"03","focus":"f"}', encoding="utf-8")
            rev1 = _commit_all(upstream, "v1.0.0")
            _git(upstream, "tag", "-a", "v1.0.0", "-m", "v1.0.0")

            shutil.copytree(upstream, derived)
            _git(derived, "config", "user.email", "test@example.com")
            _git(derived, "config", "user.name", "Test")
            project.write_status(derived, {
                "name": "Custom Watch",
                "kind": "project",
                "stage": "02",
                "focus": "Build",
                "companion_index": None,
                "quick_reference": "custom/qrc.html",
                "boilerplate": {
                    "repo": boilerplate_upgrade.DEFAULT_REPO,
                    "version": "1.0.0",
                    "revision": rev1,
                    "synced_at": "2026-12-10",
                },
            })
            (derived / "04. Documentation" / "GLOSSARY-LOCAL.md").write_text("# Local Watch Terms\n", encoding="utf-8")
            _commit_all(derived, "custom baseline")

            # Upstream v1.1.0 updates guide, checker, and selector
            (upstream / "tools" / "check_documentation.py").write_text("V = 2\n", encoding="utf-8")
            (upstream / "04. Documentation" / "WRITING-GUIDE.md").write_text("# Guide v2\n", encoding="utf-8")
            (upstream / "04. Documentation" / "firmware-selector.html").write_text("<h1>Selector v2</h1>\n", encoding="utf-8")
            (upstream / "04. Documentation" / "GLOSSARY-LOCAL.md").write_text("# OVERWRITTEN?\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text(
                "## [v1.1.0] - 2026-12-17\n### Upgrade notes for derived projects\n- Run `check_documentation.py`.\n\n## [v1.0.0] - 2026-12-01\n- Init\n",
                encoding="utf-8",
            )
            rev2 = _commit_all(upstream, "v1.1.0")
            _git(upstream, "tag", "-a", "v1.1.0", "-m", "v1.1.0")
            _git(temp_root, "clone", "--bare", str(upstream), str(bare))

            res1 = boilerplate_upgrade.upgrade_apply(derived, remote_url=bare.as_uri(), managed_only=False)
            self.assertEqual(res1["conflicts"], [])
            self.assertEqual((derived / "04. Documentation" / "WRITING-GUIDE.md").read_text(encoding="utf-8"), "# Guide v2\n")
            self.assertEqual((derived / "04. Documentation" / "firmware-selector.html").read_text(encoding="utf-8"), "<h1>Selector v2</h1>\n")
            self.assertEqual((derived / "04. Documentation" / "GLOSSARY-LOCAL.md").read_text(encoding="utf-8"), "# Local Watch Terms\n")
            st = project.read_status(derived)
            self.assertEqual(st["companion_index"], None)
            self.assertEqual(st["quick_reference"], "custom/qrc.html")
            self.assertEqual(st["boilerplate"]["revision"], rev2)
            _commit_all(derived, "upgraded to v1.1.0")

            # Second upgrade run when already at latest produces no unexpected edits
            plan2 = boilerplate_upgrade.upgrade_plan(derived, remote_url=bare.as_uri())
            self.assertEqual(plan2["changes"]["managed"], [])
            self.assertEqual(plan2["changes"]["merge"], [])

    def test_upgrade_apply_skips_absent_optional_merge_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            upstream = temp_root / "upstream"
            derived = temp_root / "derived"
            bare = temp_root / "upstream.git"

            upstream.mkdir()
            _git(upstream, "init", "-b", "main")
            _git(upstream, "config", "user.email", "test@example.com")
            _git(upstream, "config", "user.name", "Test")
            manifest = {
                "schema_version": 1,
                "boilerplate_repo": boilerplate_upgrade.DEFAULT_REPO,
                "managed": ["tools/tool.py"],
                "merge": ["companion/index.html"],
                "project_owned": ["project-status.json"],
            }
            (upstream / "tools").mkdir()
            (upstream / "companion").mkdir()
            (upstream / "tools" / "boilerplate-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            (upstream / "tools" / "tool.py").write_text("V = 1\n", encoding="utf-8")
            (upstream / "companion" / "index.html").write_text("<p>v1</p>\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text("## [v1.0.0] - 2026-12-01\n- Init\n", encoding="utf-8")
            (upstream / "project-status.json").write_text('{"kind":"template","name":"B","stage":"03","focus":"f"}', encoding="utf-8")
            rev1 = _commit_all(upstream, "v1.0.0")
            _git(upstream, "tag", "-a", "v1.0.0", "-m", "v1.0.0")

            shutil.copytree(upstream, derived)
            _git(derived, "config", "user.email", "test@example.com")
            _git(derived, "config", "user.name", "Test")
            (derived / "companion" / "index.html").unlink()
            (derived / "companion").rmdir()
            project.write_status(derived, {
                "name": "Casio Style",
                "kind": "project",
                "stage": "05",
                "focus": "Shipped",
                "companion_index": None,
                "boilerplate": {
                    "repo": boilerplate_upgrade.DEFAULT_REPO,
                    "version": "1.0.0",
                    "revision": rev1,
                    "synced_at": "2026-12-10",
                },
            })
            _commit_all(derived, "derived omits companion")

            (upstream / "tools" / "tool.py").write_text("V = 2\n", encoding="utf-8")
            (upstream / "companion" / "index.html").write_text("<p>v2</p>\n", encoding="utf-8")
            (upstream / "CHANGELOG.md").write_text(
                "## [v1.1.0] - 2026-12-17\n### Upgrade notes for derived projects\n- Updated.\n\n## [v1.0.0] - 2026-12-01\n- Init\n",
                encoding="utf-8",
            )
            rev2 = _commit_all(upstream, "v1.1.0")
            _git(upstream, "tag", "-a", "v1.1.0", "-m", "v1.1.0")
            _git(temp_root, "clone", "--bare", str(upstream), str(bare))

            res = boilerplate_upgrade.upgrade_apply(derived, remote_url=bare.as_uri())
            self.assertEqual(res["conflicts"], [])
            self.assertEqual(res["skipped_absent_local"], ["companion/index.html"])
            self.assertFalse((derived / "companion").exists())
            self.assertEqual((derived / "tools" / "tool.py").read_text(encoding="utf-8"), "V = 2\n")
            self.assertEqual(project.read_status(derived)["boilerplate"]["revision"], rev2)

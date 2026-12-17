import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import security_gate as sg  # noqa: E402


def _seed_clean_stopwatch(root: Path) -> None:
    patterns = [
        pat for pat, _ in sg.COMMON_REQUIRED_IGNORES + sg.COMMON_RUNTIME_GITIGNORE
        + sg.STOPWATCH_REQUIRED_IGNORES + sg.STOPWATCH_RUNTIME_GITIGNORE
    ]
    (root / ".gitignore").write_text("\n".join(patterns) + "\n", encoding="utf-8")
    (root / "project-status.json").write_text('{"name":"DemoWatch"}', encoding="utf-8")


class SecurityGateTests(unittest.TestCase):
    def test_security_gate_passes_on_real_stopwatch_repo(self):
        res = sg.run_security_gate(ROOT, profile="stopwatch", offline=True, fail_on="high")
        self.assertTrue(res["passed"], res["findings"])
        self.assertEqual(res["counts"]["critical"], 0)
        self.assertEqual(res["counts"]["high"], 0)

    def test_credentials_and_watch_config_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_clean_stopwatch(root)
            (root / "watch_config.h").write_text('#define WIFI_SSID "demo"\n', encoding="utf-8")
            (root / "secrets.json").write_text('{"id":"demo"}', encoding="utf-8")
            res = sg.run_security_gate(root, profile="stopwatch", offline=True)
            rules = {f["rule"] for f in res["findings"]}
            self.assertIn("credentials.forbidden_file", rules)
            self.assertFalse(res["passed"])

    def test_gitignore_missing_secret_and_tracked_ignored_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
            (root / ".gitignore").write_text("__pycache__/\n*.log\n", encoding="utf-8")
            (root / "build.log").write_text("tracked\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "-f", ".gitignore", "build.log"], check=True)
            res = sg.run_security_gate(root, profile="stopwatch", offline=True)
            rules = {f["rule"] for f in res["findings"]}
            self.assertIn("gitignore.missing_secret_pattern", rules)
            self.assertIn("gitignore.tracked_ignored_file", rules)
            self.assertFalse(res["passed"])

    def test_unsafe_c_and_unauthenticated_softap_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_clean_stopwatch(root)
            fw = root / "02. Implementation" / "firmware" / "src" / "modules"
            fw.mkdir(parents=True)
            (fw / "setup.cpp").write_text(
                'void reg() { server.on("/api/save", [](){ strcpy(buf, in); deserializeJson(doc, body); }); }\n',
                encoding="utf-8",
            )
            res = sg.run_security_gate(root, profile="stopwatch", offline=True)
            rules = {f["rule"] for f in res["findings"]}
            self.assertIn("static.c.unsafe_string_fn", rules)
            self.assertIn("static.stopwatch.unauthenticated_api", rules)
            self.assertIn("static.stopwatch.json_nesting_limit", rules)

    def test_waivers_honor_expiry_and_sbom_lists_pio_and_npm(self):
        sbom = sg.generate_sbom(ROOT, "stopwatch", release_version="v1.7.3", commit_sha="deadbeef" * 5)
        self.assertEqual(sbom["bomFormat"], "CycloneDX")
        self.assertEqual(sg.validate_cyclonedx_sbom(sbom, expected_version="v1.7.3"), [])
        self.assertEqual(sbom["metadata"]["component"]["version"], "1.7.3")
        sbom2 = sg.generate_sbom(ROOT, "stopwatch", release_version="v1.7.4", commit_sha="cafebabe" * 5)
        self.assertNotEqual(sbom["serialNumber"], sbom2["serialNumber"])
        by_name = {c["name"]: c for c in sbom["components"]}
        self.assertIn("lvgl/lvgl", by_name)
        self.assertIn("m5stack/M5Unified", by_name)
        self.assertEqual(by_name["lvgl/lvgl"]["scope"], "required")
        self.assertEqual(by_name["actions/checkout"]["scope"], "excluded")
        self.assertTrue(sg.validate_cyclonedx_sbom({"bomFormat": "CycloneDX", "specVersion": "1.5", "serialNumber": "urn:uuid:1", "metadata": {"component": {"version": "0.0.0"}}, "components": []}))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_clean_stopwatch(root)
            (root / ".github" / "workflows").mkdir(parents=True)
            (root / ".github" / "workflows" / "test.yml").write_text("name: T\non: push\njobs: {}\n", encoding="utf-8")
            (root / ".security-ignore.json").write_text(
                json.dumps([{"rule": "workflows.missing_permissions", "path": ".github/workflows/test.yml", "reason": "ok", "expires_at": "2026-12-31"}]),
                encoding="utf-8",
            )
            active = sg.run_security_gate(root, profile="stopwatch", offline=True, today=dt.date(2026, 12, 1))
            self.assertTrue(active["passed"])
            self.assertEqual(active["waived_count"], 1)
            expired = sg.run_security_gate(root, profile="stopwatch", offline=True, today=dt.date(2027, 1, 5))
            self.assertFalse(expired["passed"])
            self.assertTrue(any(f["rule"] == "expired_security_waiver" for f in expired["findings"]))

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
TOOLS_DIR = ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import bench_hw  # noqa: E402
import build_pages_hub  # noqa: E402


class StackToolsTests(unittest.TestCase):
    def test_build_pages_hub_stages_web_flasher_manifests(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fw_dir = tmp_path / "fw"
            fw_dir.mkdir()
            (fw_dir / "m5stack-stopwatch-v1.7.0-merged.bin").write_bytes(b"core-bin")
            (fw_dir / "m5stack-stopwatch-lvgl-v1.7.0-merged.bin").write_bytes(b"lvgl-bin")
            out_dir = tmp_path / "site"

            status_file = ROOT / "project-status.json"
            status_data = json.loads(status_file.read_text(encoding="utf-8")) if status_file.is_file() else {}
            comp_raw = status_data.get("companion_index", "companion/index.html")
            expected_companion = bool(comp_raw) and (ROOT / str(comp_raw)).is_file()

            summary = build_pages_hub.build_pages_hub(ROOT, out_dir, firmware_dir=fw_dir)
            self.assertTrue(summary["has_web_flasher"])
            self.assertTrue(summary["has_quick_reference"])
            self.assertEqual(summary["has_companion"], expected_companion)
            self.assertTrue(summary["has_banner"])
            self.assertTrue((out_dir / "manifest.json").is_file())
            self.assertTrue((out_dir / "manifest-m5stack-stopwatch-lvgl.json").is_file())
            self.assertTrue((out_dir / "firmware" / "m5stack-stopwatch-lvgl-v1.7.0-merged.bin").is_file())

            default_manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(default_manifest["version"], "v1.7.0")
            self.assertEqual(default_manifest["builds"][0]["chipFamily"], "ESP32-S3")
            self.assertEqual(
                default_manifest["builds"][0]["parts"][0],
                {"path": "firmware/m5stack-stopwatch-lvgl-v1.7.0-merged.bin", "offset": 0},
            )

            index_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn("<esp-web-install-button", index_html)
            self.assertIn("esp-web-tools@10.5.2/dist/web/install-button.js", index_html)
            self.assertIn("m5stack-stopwatch-lvgl (v1.7.0)", index_html)

    def test_build_pages_hub_handles_missing_binaries_and_custom_sibling_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_root = tmp_path / "sibling"
            (fake_root / "tools").mkdir(parents=True)
            (fake_root / "docs").mkdir(parents=True)
            (fake_root / "tools" / "branding.json").write_text(
                json.dumps(
                    {
                        "title_white": "Test",
                        "title_gold": "Watch",
                        "subtitle": "Custom Sibling",
                        "description": "Custom layout test.",
                        "version": "1.2.3",
                        "github": {"repo": "LegendaryLionMan/m5stack-stopwatch-test"},
                    }
                ),
                encoding="utf-8",
            )
            (fake_root / "project-status.json").write_text(
                json.dumps(
                    {
                        "name": "Test Watch",
                        "header_banner": "docs/header-banner.png",
                        "quick_reference": "quick-reference.html",
                    }
                ),
                encoding="utf-8",
            )
            (fake_root / "docs" / "header-banner.png").write_bytes(b"png-bytes")
            (fake_root / "quick-reference.html").write_text("<html><body>Card</body></html>", encoding="utf-8")

            out_dir = tmp_path / "out"
            summary = build_pages_hub.build_pages_hub(fake_root, out_dir, firmware_dir=None)
            self.assertFalse(summary["has_web_flasher"])
            self.assertFalse(summary["has_companion"])
            self.assertTrue(summary["has_banner"])
            self.assertFalse((out_dir / "manifest.json").exists())
            self.assertTrue((out_dir / "docs" / "header-banner.png").is_file())

            index_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("<esp-web-install-button", index_html)
            self.assertIn("docs/header-banner.png", index_html)
            self.assertIn("LegendaryLionMan/m5stack-stopwatch-test/releases/latest", index_html)

    def test_bench_hw_esptool_version_flags_and_watchdog_disconnect(self):
        self.assertEqual(
            bench_hw.esptool_reset_args(5),
            ["--before", "no-reset", "--after", "watchdog-reset", "read-mac"],
        )
        self.assertEqual(
            bench_hw.esptool_reset_args(4),
            ["--before", "no_reset", "--after", "watchdog_reset", "read_mac"],
        )

        with mock.patch.object(bench_hw.subprocess, "run") as mock_run:
            mock_run.return_value = mock.Mock(returncode=0, stdout="esptool v5.7.0\n", stderr="")
            self.assertEqual(bench_hw.esptool_version(["esptool"]), (5, 7))
            mock_run.return_value = mock.Mock(returncode=0, stdout="esptool.py v4.8.1\n", stderr="")
            self.assertEqual(bench_hw.esptool_version(["esptool.py"]), (4, 8))

    def test_stack_reference_and_ui_skill_reference_lvgl_open_docs(self):
        stack_doc = (ROOT / "04. Documentation" / "STACK-REFERENCE.md").read_text(encoding="utf-8")
        self.assertIn("https://lvgl.io/docs/open", stack_doc)
        self.assertIn("https://docs.m5stack.com/en/core/StopWatch", stack_doc)
        self.assertIn("LV_EVENT_INVALIDATE_AREA", stack_doc)

        ui_skill = (ROOT / ".agents" / "skills" / "stopwatch-ui-layout" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("https://lvgl.io/docs/open", ui_skill)
        self.assertIn("LV_EVENT_INVALIDATE_AREA", ui_skill)


if __name__ == "__main__":
    unittest.main()

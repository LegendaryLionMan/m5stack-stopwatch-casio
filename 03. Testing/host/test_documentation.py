from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import check_documentation as doc_check  # noqa: E402


class DocumentationCheckTests(unittest.TestCase):
    def test_repo_passes_deterministic_documentation_checks(self):
        self.assertEqual(doc_check.check_repo(ROOT), [])

    def test_missing_asset_anchor_alt_svg_and_mermaid_equiv_fail_blocking(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text(
                "# Title\n\n"
                "![broken](missing.png)\n\n"
                "[missing](#no-such-anchor)\n\n"
                "## Isolated Diagram\n\n"
                "```mermaid\nflowchart LR\n  A --> B\n```\n",
                encoding="utf-8",
            )
            (root / "quick-reference.html").write_text(
                "<html><body>"
                "<img src='nope.png'>"
                "<svg viewBox='0 0 10 10'><circle cx='5' cy='5' r='4'/></svg>"
                "</body></html>",
                encoding="utf-8",
            )
            (root / "project-status.json").write_text(
                json.dumps({"name": "Demo", "kind": "project", "companion_index": None}),
                encoding="utf-8",
            )
            errors = doc_check.check_repo(root)
            joined = "\n".join(errors)
            self.assertIn("missing.png", joined)
            self.assertIn("#no-such-anchor", joined)
            self.assertIn("Mermaid block lacks", joined)
            self.assertIn("missing non-empty alt", joined)
            self.assertIn("nope.png", joined)
            self.assertIn("<svg> needs", joined)
            self.assertNotEqual(doc_check.main(["--root", str(root)]), 0)

    def test_profile_flag_mismatch_blocks_while_custom_derived_skips(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "04. Documentation").mkdir(parents=True)
            (root / "platformio.ini").write_text(
                "[env:m5stack-stopwatch]\nbuild_flags = -std=gnu++17\n"
                "[env:m5stack-stopwatch-lvgl]\nextends = env:m5stack-stopwatch\nbuild_flags = -D STOPWATCH_MODULE_LVGL\n"
                "[env:m5stack-stopwatch-power]\nextends = env:m5stack-stopwatch\nbuild_flags = -D STOPWATCH_MODULE_POWER\n"
                "[env:m5stack-stopwatch-setup]\nextends = env:m5stack-stopwatch-power\nbuild_flags = -D STOPWATCH_MODULE_SETUP\n"
                "[env:m5stack-stopwatch-setup-ap]\nextends = env:m5stack-stopwatch-setup\nbuild_flags = -D STOPWATCH_MODULE_LVGL\n",
                encoding="utf-8",
            )
            selector_payload = {
                "profiles": [
                    {"key": "default", "env": "m5stack-stopwatch", "required_flags": []},
                    {"key": "lvgl", "env": "m5stack-stopwatch-lvgl", "required_flags": ["STOPWATCH_MODULE_LVGL"]},
                    {"key": "power", "env": "m5stack-stopwatch-power", "required_flags": ["STOPWATCH_MODULE_POWER"]},
                    {"key": "setup", "env": "m5stack-stopwatch-setup", "required_flags": ["STOPWATCH_MODULE_POWER", "STOPWATCH_MODULE_SETUP"]},
                    {"key": "setup-ap", "env": "m5stack-stopwatch-setup-ap", "required_flags": ["STOPWATCH_MODULE_POWER", "STOPWATCH_MODULE_SETUP", "STOPWATCH_MODULE_SETUP_AP"]},
                ]
            }
            (root / "04. Documentation" / "firmware-selector.html").write_text(
                f'<!doctype html><html><body><script id="profile-catalog-data" type="application/json">{json.dumps(selector_payload)}</script></body></html>\n',
                encoding="utf-8",
            )
            errors = doc_check.check_profile_consistency(root)
            self.assertTrue(any("setup-ap" in e for e in errors), errors)

            # Single-profile derived checkout (with standard m5stack-stopwatch or custom env) skips cleanly
            (root / "platformio.ini").write_text(
                "[env:m5stack-stopwatch]\nbuild_flags = -std=gnu++17\n"
                "[env:m5stack-stopwatch-bench]\nextends = env:m5stack-stopwatch\nbuild_flags = -D STOPWATCH_BENCH=1\n",
                encoding="utf-8",
            )
            self.assertEqual(doc_check.check_profile_consistency(root), [])
            (root / "platformio.ini").write_text("[env:solar-watch]\nbuild_flags = -std=gnu++17\n", encoding="utf-8")
            self.assertEqual(doc_check.check_profile_consistency(root), [])

    def test_advisory_detects_long_sentence_without_blocking_and_ignores_code_and_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            long_step = "1. " + " ".join(["word"] * 24) + ".\n\n"
            long_desc = " ".join(["detail"] * 29) + ".\n\n"
            evidence_noise = (
                "<!-- project-evidence-log -->\n"
                "## Project evidence\n\n"
                + "1. " + " ".join(["historical"] * 40) + ".\n"
            )
            code_and_urls = (
                "```bash\n# " + " ".join(["ignored"] * 35) + "\n```\n\n"
                "| Col |\n| --- |\n| " + " ".join(["table"] * 30) + " |\n\n"
                "See [guide](https://example.invalid/" + ("segment-" * 15) + ").\n\n"
            )
            (root / "GUIDE.md").write_text(long_step + long_desc + code_and_urls + evidence_noise, encoding="utf-8")

            hints = doc_check.advisory_suggestions(root)
            rules = {h["rule"] for h in hints}
            self.assertIn("advisory.step_too_long", rules)
            self.assertIn("advisory.sentence_too_long", rules)
            self.assertEqual(len(hints), 2, hints)
            self.assertEqual(doc_check.main(["--root", str(root), "--advisory"]), 0)


if __name__ == "__main__":
    unittest.main()

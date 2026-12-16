import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import deps_check as dc  # noqa: E402


class DepsCheckTests(unittest.TestCase):
    def test_stopwatch_offline_parses_platformio_npm_and_actions(self):
        rep = dc.evaluate_dependencies(ROOT, profile="stopwatch", offline=True)
        self.assertTrue(rep["offline"])
        self.assertFalse(rep["policy"]["auto_pr"])
        self.assertFalse(rep["auto_pr_enabled"])
        ecos = {d["ecosystem"] for d in rep["dependencies"]}
        self.assertIn("platformio", ecos)
        self.assertIn("github-actions", ecos)
        names = {d["name"] for d in rep["dependencies"]}
        self.assertIn("lvgl/lvgl", names)

    def test_should_open_pr_opt_in_precedence(self):
        self.assertFalse(dc.should_open_pr({"auto_pr": False}, env={}))
        self.assertTrue(dc.should_open_pr({"auto_pr": True}, env={}))
        self.assertTrue(dc.should_open_pr({"auto_pr": False}, env={"VARS_DEPS_AUTO_PR": "true"}))
        self.assertTrue(dc.should_open_pr({"auto_pr": False}, input_open_pr=True, env={}))

    def test_apply_safe_updates_respects_cooldown_and_major_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tools").mkdir()
            (root / "tools" / "deps-policy.json").write_text(
                json.dumps({"auto_pr": True, "cooldown_days": 5, "disallowed_licenses": ["GPL-3.0-only"]}),
                encoding="utf-8",
            )
            (root / "platformio.ini").write_text(
                "[env:m5stack-stopwatch]\nlib_deps =\n    lvgl/lvgl @ 9.6.0\n    m5stack/M5Unified @ 0.2.10\n",
                encoding="utf-8",
            )

            def fake_lookup(dep, _today):
                if dep["name"] == "lvgl/lvgl":
                    return {"latest": "9.6.1", "age_days": 8, "license": "MIT"}
                return {"latest": "1.0.0", "age_days": 30, "license": "MIT"}  # major jump skipped

            rep = dc.evaluate_dependencies(root, profile="stopwatch", offline=False, today=dt.date(2026, 12, 16), lookup_fn=fake_lookup)
            self.assertEqual([c["name"] for c in rep["safe_candidates"]], ["lvgl/lvgl"])
            changed = dc.apply_safe_updates(root, rep)
            self.assertEqual(changed, ["platformio.ini"])
            self.assertIn("lvgl/lvgl @ 9.6.1", (root / "platformio.ini").read_text(encoding="utf-8"))

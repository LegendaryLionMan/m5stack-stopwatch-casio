"""Host tests for the single-file offline WASM simulator pipeline & fw_version_flags."""
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import build_pages_hub  # noqa: E402
import build_wasm_sim  # noqa: E402
import fw_version_flags  # noqa: E402


class WasmSimTests(unittest.TestCase):
    def test_template_is_offline_and_has_placeholder(self) -> None:
        html = build_wasm_sim.TEMPLATE.read_text(encoding="utf-8")
        self.assertIn(build_wasm_sim.PLACEHOLDER, html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertIn('role="img"', html)
        self.assertIn("aria-label=", html)
        self.assertIn("min-height: 44px", html)

    def test_fw_version_flags_reads_branding_version(self) -> None:
        ver = fw_version_flags.read_fw_version(ROOT)
        self.assertTrue(re.fullmatch(r"[0-9A-Za-z._-]+", ver), f"Invalid version: {ver!r}")
        self.assertNotEqual(ver, "")

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(fw_version_flags.read_fw_version(Path(tmp)), "dev")

    def test_pages_hub_stages_optional_simulator_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sim_src = tmp_path / "built-sim.html"
            sim_src.write_text("<!doctype html><title>Sim</title>", encoding="utf-8")
            out_dir = tmp_path / "site"
            summary = build_pages_hub.build_pages_hub(ROOT, out_dir, simulator_file=sim_src)
            self.assertTrue(summary["has_simulator"])
            self.assertTrue((out_dir / "simulator.html").is_file())
            index_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="simulator.html"', index_html)

            out_no_sim = tmp_path / "site-no-sim"
            summary2 = build_pages_hub.build_pages_hub(ROOT, out_no_sim)
            self.assertFalse(summary2["has_simulator"])
            self.assertFalse((out_no_sim / "simulator.html").exists())


if __name__ == "__main__":
    unittest.main()

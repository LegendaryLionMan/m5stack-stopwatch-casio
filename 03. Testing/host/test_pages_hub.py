from __future__ import annotations

import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import build_pages_hub as hub  # noqa: E402


class PagesHubTests(unittest.TestCase):
    def test_rejects_unsafe_output_paths_and_preserves_prior_output_on_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            unrelated = tmp_path / "unrelated"
            unrelated.mkdir()
            keep = unrelated / "important.txt"
            keep.write_text("do not delete", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "missing"):
                hub.build_pages_hub(ROOT, unrelated)
            self.assertEqual(keep.read_text(encoding="utf-8"), "do not delete")

            with self.assertRaisesRegex(ValueError, "repo root"):
                hub.build_pages_hub(ROOT, ROOT)

            with self.assertRaisesRegex(ValueError, r"(repo root or source directory|overlaps repository directory)"):
                hub.build_pages_hub(ROOT, ROOT / "tools" / "pages_out")

            fw = tmp_path / "fw"
            fw.mkdir()
            bin_a = fw / "m5stack-stopwatch-v1.0.0-merged.bin"
            bin_a.write_bytes(b"good-bin")
            (fw / "SHA256SUMS.txt").write_text(
                f"{hashlib.sha256(b'good-bin').hexdigest()}  {bin_a.name}\n",
                encoding="utf-8",
            )
            out = tmp_path / "site"
            hub.build_pages_hub(ROOT, out, firmware_dir=fw, require_checksums=True)
            self.assertTrue((out / hub.SENTINEL_FILE).is_file())
            prev_html = (out / "index.html").read_text(encoding="utf-8")

            # Corrupt binary without updating checksum -> staging fails and prior output survives untouched!
            bin_a.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "SHA-256 verification failed"):
                hub.build_pages_hub(ROOT, out, firmware_dir=fw, require_checksums=True)
            self.assertEqual((out / "index.html").read_text(encoding="utf-8"), prev_html)

            with self.assertRaisesRegex(ValueError, "overlaps firmware input"):
                hub.build_pages_hub(ROOT, fw / "nested", firmware_dir=fw)

    def test_rejects_duplicate_slugs_mixed_versions_and_missing_checksums(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fw = tmp_path / "fw"
            fw.mkdir()
            (fw / "m5stack-stopwatch-v1.0.0-merged.bin").write_bytes(b"a")
            with self.assertRaisesRegex(ValueError, "SHA256SUMS.txt"):
                hub.build_pages_hub(ROOT, tmp_path / "site1", firmware_dir=fw, require_checksums=True)

            # Mixed versions
            (fw / "m5stack-stopwatch-lvgl-v1.1.0-merged.bin").write_bytes(b"b")
            with self.assertRaisesRegex(ValueError, "Mixed release versions"):
                hub.build_pages_hub(ROOT, tmp_path / "site2", firmware_dir=fw, require_checksums=False)

            # Duplicate manifest slugs across distinct NTFS/POSIX filenames
            fw2 = tmp_path / "fw2"
            fw2.mkdir()
            (fw2 / "demo+app-v1.0.0-merged.bin").write_bytes(b"1")
            (fw2 / "demo!app-v1.0.0-merged.bin").write_bytes(b"2")
            with self.assertRaisesRegex(ValueError, "Duplicate firmware manifest slug"):
                hub.build_pages_hub(ROOT, tmp_path / "site3", firmware_dir=fw2)

    def test_usb_companion_label_and_no_boilerplate_fallback_when_repo_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_root = tmp_path / "app"
            (fake_root / "tools").mkdir(parents=True)
            (fake_root / "companion").mkdir(parents=True)
            (fake_root / "04. Documentation").mkdir(parents=True)
            (fake_root / "tools" / "branding.json").write_text('{"version":"0.1.0","github":{}}', encoding="utf-8")
            (fake_root / "project-status.json").write_text('{"name":"Local App","kind":"project"}', encoding="utf-8")
            (fake_root / "quick-reference.html").write_text("<html><body><h2>controls</h2><h2>usb</h2></body></html>", encoding="utf-8")
            (fake_root / "companion" / "index.html").write_text("<html><body>Companion</body></html>", encoding="utf-8")
            (fake_root / "04. Documentation" / "firmware-selector.html").write_text("<html><body>Selector</body></html>", encoding="utf-8")

            out = tmp_path / "site"
            res = hub.build_pages_hub(fake_root, out)
            html = (out / "index.html").read_text(encoding="utf-8")
            self.assertTrue(res["has_firmware_selector"])
            self.assertTrue((out / "firmware-selector.html").is_file())
            self.assertIn('href="firmware-selector.html"', html)
            self.assertIn("Open USB Setup Companion", html)
            self.assertNotIn("legendarylionman-m5stack-stopwatch-boilerplate", html)

    def test_generates_rich_firmware_cards_for_all_5_profiles_and_single_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fw5 = tmp_path / "fw5"
            fw5.mkdir()
            for env in (
                "m5stack-stopwatch",
                "m5stack-stopwatch-lvgl",
                "m5stack-stopwatch-power",
                "m5stack-stopwatch-setup",
                "m5stack-stopwatch-setup-ap",
            ):
                (fw5 / f"{env}-v1.7.4-merged.bin").write_bytes(env.encode("utf-8"))
            out5 = tmp_path / "site5"
            has_selector = (ROOT / "04. Documentation" / "firmware-selector.html").is_file()
            res5 = hub.build_pages_hub(ROOT, out5, firmware_dir=fw5)
            self.assertEqual(res5["has_firmware_selector"], has_selector)
            html5 = (out5 / "index.html").read_text(encoding="utf-8")
            if has_selector:
                self.assertTrue((out5 / "firmware-selector.html").is_file())
                self.assertIn('href="firmware-selector.html"', html5)
            self.assertIn("esp-web-tools@10.5.2/dist/web/install-button.js", html5)
            self.assertIn("Fresh Install Warning", html5)
            self.assertIn("SW1 hello", html5)
            for label in ("LVGL 9.6", "M5PM1", "USB Web Serial", "192.168.4.1", "Fresh Install", "MIT License"):
                self.assertIn(label, html5)
            self.assertEqual(html5.count('class="fw-card"'), 5)

            fw1 = tmp_path / "fw1"
            fw1.mkdir()
            (fw1 / "solar-timer-v0.1.0-merged.bin").write_bytes(b"single")
            out1 = tmp_path / "site1"
            hub.build_pages_hub(ROOT, out1, firmware_dir=fw1)
            html1 = (out1 / "index.html").read_text(encoding="utf-8")
            self.assertEqual(html1.count('class="fw-card"'), 1)
            self.assertIn("solar-timer", html1)

            fw_custom = tmp_path / "fw_custom"
            fw_custom.mkdir()
            (fw_custom / "casio-f91w-custom-v2.0.0-merged.bin").write_bytes(b"custom")
            out_c = tmp_path / "site_custom"
            res_c = hub.build_pages_hub(ROOT, out_c, firmware_dir=fw_custom)
            html_c = (out_c / "index.html").read_text(encoding="utf-8")
            self.assertEqual(res_c["manifests"], ["manifest-casio-f91w-custom.json"])
            self.assertIn("casio-f91w-custom", html_c)

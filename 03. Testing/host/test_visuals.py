"""Exercise the offline audit and catch drift without starting a browser."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import check_visuals as visuals
import check_owner_card


class VisualTests(unittest.TestCase):
    def test_shipped_surfaces_match(self):
        visuals.audit()

    def test_unrelated_content_survives_regeneration(self):
        source = "before<!-- pins:start -->old<!-- pins:end -->after"
        new = visuals.section(source, "pins", "diagram")
        self.assertEqual(new, "before<!-- pins:start -->\ndiagram\n<!-- pins:end -->after")
        self.assertEqual(new, visuals.section(new, "pins", "diagram"))
        for invalid in (source + source, "missing", "<!-- pins:end --><!-- pins:start -->"):
            with self.assertRaises(ValueError):
                visuals.section(invalid, "pins", "diagram")

    def test_invalid_pin_is_rejected(self):
        points = json.loads(visuals.read(visuals.CONFIG))["pins"]
        for value in (-1, 468, 6.5):
            with self.assertRaises(ValueError):
                visuals.validate([[value, *points[0][1:]], *points[1:]])
        with self.assertRaises(ValueError):
            visuals.validate([points[1], *points[1:]])

    def test_drift_is_detected_on_each_surface(self):
        with tempfile.TemporaryDirectory() as temp:
            alt = Path(temp)
            with patch.object(visuals, "STAMP", alt / "missing.json"):
                with self.assertRaisesRegex(ValueError, "Stale banner"):
                    visuals.audit()
            cfg = json.loads(visuals.read(visuals.CONFIG))
            cfg["pins"][0][2] = "Changed"
            changed = alt / "changed.json"
            changed.write_text(json.dumps(cfg), encoding="utf8")
            with patch.object(visuals, "CONFIG", changed):
                with self.assertRaisesRegex(ValueError, "Regenerate map"):
                    visuals.audit()
            pdf = alt / "card.pdf"
            pdf.write_bytes(b"/Type /Page\n/Type /Page\n")
            with self.assertRaisesRegex(ValueError, "2 pages"):
                check_owner_card._validate_pdf(pdf, False)

    def test_badge_hostname_must_match_exactly(self):
        original = visuals.read

        def substituted(file):
            text = original(file)
            if file.name == "README.md":
                return text.replace("img.shields.io/", "img-shields-io/")
            return text

        with patch.object(visuals, "read", substituted):
            with self.assertRaisesRegex(ValueError, "for-the-badge"):
                visuals.audit()

    def test_cross_platform_hashes(self):
        with tempfile.TemporaryDirectory() as temp:
            f = Path(temp) / "a.json"
            f.write_bytes(b"{}\r\n")
            first = visuals.fingerprint(f)
            f.write_bytes(b"{}\n")
            self.assertEqual(visuals.fingerprint(f), first)
            f.write_bytes(b"[]\n")
            self.assertNotEqual(visuals.fingerprint(f), first)

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import firmware_budget as fb  # noqa: E402


class FirmwareBudgetTests(unittest.TestCase):
    def test_parse_pio_size_output_and_budget_thresholds(self):
        sample = (
            "RAM:   [===       ]  28.4% (used 93060 bytes from 327680 bytes)\n"
            "Flash: [====      ]  41.2% (used 1296000 bytes from 3145728 bytes)\n"
        )
        parsed = fb.parse_pio_size_output(sample)
        self.assertAlmostEqual(parsed["dram_pct"], 28.4)
        self.assertAlmostEqual(parsed["flash_pct"], 41.2)

    def test_collect_budget_rows_checks_dist_bins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "partitions.csv").write_text("ota_0,app,ota,0x10000,1M,\n", encoding="utf-8")
            dist = root / "dist"
            dist.mkdir()
            (dist / "small.bin").write_bytes(b"\x00" * (500 * 1024))
            ok_rep = fb.collect_budget_rows(root, dist_dir=dist)
            self.assertTrue(ok_rep["passed"])
            self.assertIn("small", fb.format_markdown(ok_rep))

            (dist / "huge.bin").write_bytes(b"\x00" * (1000 * 1024))
            bad_rep = fb.collect_budget_rows(root, dist_dir=dist)
            self.assertFalse(bad_rep["passed"])

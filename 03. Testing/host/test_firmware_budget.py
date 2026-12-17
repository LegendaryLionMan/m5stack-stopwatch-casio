from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import firmware_budget as fb  # noqa: E402


def _make_elf32(sections: list[tuple[bytes, int]]) -> bytes:
    """Build a minimal little-endian ELF32 binary with named section sizes."""
    strtab = bytearray(b"\x00")
    shdrs = bytearray(b"\x00" * 40)  # SHT_NULL
    for name, size in sections:
        name_off = len(strtab)
        strtab.extend(name + b"\x00")
        shdrs.extend(struct.pack("<IIIIIIIIII", name_off, 1, 3, 0x3FC88000, 0, size, 0, 0, 4, 0))
    shstr_name_off = len(strtab)
    strtab.extend(b".shstrtab\x00")
    str_off = 52
    shoff = str_off + len(strtab)
    shdrs.extend(struct.pack("<IIIIIIIIII", shstr_name_off, 3, 0, 0, str_off, len(strtab), 0, 0, 1, 0))
    e_shnum = 1 + len(sections) + 1
    e_shstrndx = e_shnum - 1
    hdr = bytearray(52)
    hdr[0:4] = b"\x7fELF"
    hdr[4] = 1  # ELFCLASS32
    hdr[5] = 1  # ELFDATA2LSB
    hdr[6] = 1
    struct.pack_into("<I", hdr, 32, shoff)
    struct.pack_into("<HHH", hdr, 46, 40, e_shnum, e_shstrndx)
    return bytes(hdr) + bytes(strtab) + bytes(shdrs)


class FirmwareBudgetTests(unittest.TestCase):
    def test_parse_pio_size_output_and_budget_thresholds(self):
        self.assertEqual(fb.DEFAULT_APP_PARTITION_BYTES, 0x640000)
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
            # Empty directory must fail
            empty_rep = fb.collect_budget_rows(root)
            self.assertFalse(empty_rep["passed"])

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

    def test_default_slot_3mib_48pct_elf_dram_dedup_and_require_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_dir = root / ".pio" / "build" / "m5stack-stopwatch"
            env_dir.mkdir(parents=True)
            (env_dir / "firmware.bin").write_bytes(b"\x00" * 0x300000)  # 3 MiB
            (env_dir / "firmware.elf").write_bytes(_make_elf32([(b".dram0.data", 20000), (b".dram0.bss", 30000)]))
            dist = root / "dist"
            dist.mkdir()
            (dist / "m5stack-stopwatch-v1.7.3-firmware.bin").write_bytes(b"\x00" * 0x300000)

            rep = fb.collect_budget_rows(root, dist_dir=dist, require_complete=True)
            self.assertTrue(rep["passed"])
            self.assertEqual(len(rep["rows"]), 1)  # deduplicated
            row = rep["rows"][0]
            self.assertEqual(row["flash_total"], 0x640000)
            self.assertAlmostEqual(row["flash_pct"], 48.0)
            self.assertEqual(row["dram_used"], 50000)

            # DRAM-only failure even with small flash
            (env_dir / "firmware.elf").write_bytes(_make_elf32([(b".dram0.bss", 310000)]))
            dram_fail = fb.collect_budget_rows(root, require_complete=True)
            self.assertFalse(dram_fail["passed"])

            # Missing ELF fails under require_complete=True
            (env_dir / "firmware.elf").unlink()
            incomplete = fb.collect_budget_rows(root, require_complete=True)
            self.assertFalse(incomplete["passed"])

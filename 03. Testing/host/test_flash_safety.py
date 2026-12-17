from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import build_pages_hub  # noqa: E402
import flash_update as fu  # noqa: E402


def _make_part_table_bin() -> bytes:
    entries = [
        ("nvs", 0x01, 0x02, 0x9000, 0x5000),
        ("otadata", 0x01, 0x00, 0xE000, 0x2000),
        ("ota_0", 0x00, 0x10, 0x10000, 0x640000),
        ("ota_1", 0x00, 0x11, 0x650000, 0x640000),
        ("spiffs", 0x01, 0x82, 0xC90000, 0x360000),
        ("coredump", 0x01, 0x03, 0xFF0000, 0x10000),
    ]
    buf = bytearray()
    for name, ptype, subtype, off, size in entries:
        buf.extend(struct.pack("<HBBII16sI", fu.PARTITION_MAGIC, ptype, subtype, off, size, name.encode("ascii"), 0))
    buf.extend(b"\xFF" * 32)
    return bytes(buf)


def _sample_metadata(image: bytes, *, family: str = "demo-watch", schema: int = 1) -> dict:
    return {
        "schema_version": schema,
        "version": "v1.0.0",
        "chip_family": "ESP32-S3",
        "board": "C152",
        "firmware_family": family,
        "flash_size_bytes": 16 * 1024 * 1024,
        "partition_table": "default_16MB.csv",
        "persistent_regions": [
            {"name": "nvs", "offset": 0x9000, "size": 0x5000},
            {"name": "otadata", "offset": 0xE000, "size": 0x2000},
        ],
        "ota_slots": {
            "ota_0": {"offset": 0x10000, "size": 0x640000},
            "ota_1": {"offset": 0x650000, "size": 0x640000},
        },
        "profiles": {
            "m5stack-stopwatch": {
                "profile": "m5stack-stopwatch",
                "firmware_family": family,
                "schema_version": schema,
                "firmware_sha256": hashlib.sha256(image).hexdigest(),
            }
        },
    }


class FlashSafetyTests(unittest.TestCase):
    def test_validates_inactive_slot_and_protects_nvs_and_otadata_ranges(self):
        image = b"app-image" * 600
        parts = fu.parse_partition_table_bin(_make_part_table_bin())
        meta = _sample_metadata(image)
        device = {
            "chip": "ESP32-S3",
            "flash_size_bytes": 16 * 1024 * 1024,
            "board": "C152",
            "protocol": 1,
            "firmware_family": "demo-watch",
            "schema_version": 1,
            "active_slot": "ota_0",
        }
        otadata = fu.encode_otadata_sector(1) + (b"\xFF" * fu.SECTOR_SIZE)
        plan = fu.validate_update_plan(
            device_info=device, partitions=parts, otadata=otadata,
            image_bytes=image, metadata=meta, profile="m5stack-stopwatch",
        )
        self.assertEqual(plan.active_slot, "ota_0")
        self.assertEqual(plan.target_slot, "ota_1")
        self.assertEqual(plan.target_offset, 0x650000)
        self.assertEqual(plan.next_otadata_offset, 0xF000)
        self.assertFalse(fu.ranges_overlap(plan.sector_start, plan.sector_end, 0x9000, 0xE000))
        self.assertFalse(fu.ranges_overlap(plan.sector_start, plan.sector_end, 0xE000, 0x10000))

        # Active slot ota_1 selects inactive slot ota_0 safely
        otadata2 = fu.encode_otadata_sector(1) + fu.encode_otadata_sector(2)
        device["active_slot"] = "ota_1"
        plan2 = fu.validate_update_plan(
            device_info=device, partitions=parts, otadata=otadata2,
            image_bytes=image, metadata=meta, profile="m5stack-stopwatch",
        )
        self.assertEqual(plan2.target_slot, "ota_0")
        self.assertEqual(plan2.target_offset, 0x10000)
        self.assertEqual(plan2.next_otadata_offset, 0xE000)

    def test_refuses_incompatible_targets_wrong_slot_and_range_overlap(self):
        image = b"x" * 8192
        parts = fu.parse_partition_table_bin(_make_part_table_bin())
        meta = _sample_metadata(image)
        base_dev = {
            "chip": "ESP32-S3",
            "flash_size_bytes": 16 * 1024 * 1024,
            "board": "C152",
            "protocol": 1,
            "firmware_family": "demo-watch",
            "schema_version": 1,
            "active_slot": "ota_0",
        }
        otadata = fu.encode_otadata_sector(1) + (b"\xFF" * fu.SECTOR_SIZE)

        with self.assertRaisesRegex(ValueError, "board"):
            fu.validate_update_plan(
                device_info={**base_dev, "board": "unknown"},
                partitions=parts, otadata=otadata, image_bytes=image, metadata=meta, profile="m5stack-stopwatch",
            )
        with self.assertRaisesRegex(ValueError, "Firmware family mismatch"):
            fu.validate_update_plan(
                device_info={**base_dev, "firmware_family": "casio-watch"},
                partitions=parts, otadata=otadata, image_bytes=image, metadata=meta, profile="m5stack-stopwatch",
            )
        with self.assertRaisesRegex(ValueError, "schema mismatch"):
            fu.validate_update_plan(
                device_info={**base_dev, "schema_version": 2},
                partitions=parts, otadata=otadata, image_bytes=image, metadata=meta, profile="m5stack-stopwatch",
            )
        with self.assertRaisesRegex(ValueError, "Active OTA slot conflict"):
            fu.validate_update_plan(
                device_info={**base_dev, "active_slot": "ota_1"},
                partitions=parts, otadata=otadata, image_bytes=image, metadata=meta, profile="m5stack-stopwatch",
            )
        with self.assertRaisesRegex(ValueError, "active OTA slot"):
            fu.validate_update_plan(
                device_info=base_dev, partitions=parts, otadata=b"\xFF" * fu.OTA_DATA_SIZE,
                image_bytes=image, metadata=meta, profile="m5stack-stopwatch",
            )
        # Overlap NVS check via corrupted persistent region overlap
        bad_meta = _sample_metadata(image)
        bad_meta["persistent_regions"].append({"name": "custom_save", "offset": 0x650000, "size": 0x1000})
        with self.assertRaisesRegex(ValueError, "overlaps protected region"):
            fu.validate_update_plan(
                device_info=base_dev, partitions=parts, otadata=otadata,
                image_bytes=image, metadata=bad_meta, profile="m5stack-stopwatch",
            )

    def test_pages_hub_marks_fresh_install_and_requires_ack(self):
        with tempfile.TemporaryDirectory() as tmp:
            fw = Path(tmp) / "fw"
            fw.mkdir()
            (fw / "m5stack-stopwatch-v1.0.0-merged.bin").write_bytes(b"merged")
            out = Path(tmp) / "site"
            build_pages_hub.build_pages_hub(ROOT, out, firmware_dir=fw)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertTrue(manifest["new_install_prompt_erase"])
            html = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn("Fresh Install Warning", html)
            self.assertIn("0x9000", html)
            self.assertIn('id="fresh-install-ack"', html)
            self.assertIn("flash_update.py", html)

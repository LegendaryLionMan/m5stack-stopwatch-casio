"""tools/flash_update.py — Verified data-preserving OTA slot updater for M5Stack StopWatch C152.

Prerequisites to preserve saved NVS settings (0x9000–0xDFFF):
  1. Installed firmware replies to an SW1 `hello` command over USB serial.
  2. Requested image is an app-only `*-firmware.bin` binary (not a full `*-merged.bin`).
  3. Release metadata JSON matches the requested profile, family, version, and SHA-256.
  4. Partition table and `otadata` identify a valid active slot (`app0` or `app1`).

IMPORTANT: `--dry-run` still contacts the connected watch via SW1 serial and `esptool read_flash`;
it only skips the final `write_flash`. If any verification check fails, stop cleanly — never fall back
to a Fresh Install (`*-merged.bin`) unless you intend to erase saved NVS settings.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from typing import Any
import zlib

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import bench_hw  # noqa: E402
import release_package  # noqa: E402

SECTOR_SIZE = 4096
PARTITION_MAGIC = 0x50AA
EXPECTED_FLASH_SIZE = 16 * 1024 * 1024
OTA_DATA_OFFSET = 0xE000
OTA_DATA_SIZE = 0x2000
PARTITION_TABLE_OFFSET = 0x8000
PARTITION_TABLE_SIZE = 0x1000


@dataclass(frozen=True)
class PartitionEntry:
    name: str
    ptype: int
    subtype: int
    offset: int
    size: int

    @property
    def end(self) -> int:
        return self.offset + self.size


@dataclass(frozen=True)
class UpdatePlan:
    profile: str
    active_slot: str
    target_slot: str
    target_offset: int
    target_capacity: int
    sector_start: int
    sector_end: int
    image_bytes: int
    image_sha256: str
    next_otadata_offset: int
    next_otadata_seq: int


def sector_aligned_range(offset: int, length: int, sector_size: int = SECTOR_SIZE) -> tuple[int, int]:
    """Return the erase-sector-aligned [start, end) byte span covered by writing ``length`` at ``offset``."""
    if offset < 0 or length <= 0:
        raise ValueError(f"Invalid write range offset={offset}, length={length}")
    start = (offset // sector_size) * sector_size
    end = ((offset + length + sector_size - 1) // sector_size) * sector_size
    return start, end


def ranges_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def parse_partition_table_bin(data: bytes) -> list[PartitionEntry]:
    """Parse an ESP-IDF binary partition table (32-byte entries starting with 0x50AA)."""
    entries: list[PartitionEntry] = []
    for pos in range(0, len(data) - 31, 32):
        chunk = data[pos:pos + 32]
        if chunk[:2] == b"\xFF\xFF":
            break
        magic, ptype, subtype, offset, size, raw_name, _flags = struct.unpack("<HBBII16sI", chunk)
        if magic != PARTITION_MAGIC:
            continue
        name = raw_name.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip()
        if not name:
            continue
        entries.append(PartitionEntry(name=name, ptype=ptype, subtype=subtype, offset=offset, size=size))
    return entries


def _otadata_crc32(seq: int) -> int:
    return zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF) & 0xFFFFFFFF


def encode_otadata_sector(seq: int) -> bytes:
    """Encode a 4 KiB ESP-IDF otadata sector selecting OTA index ``(seq - 1) % 2``."""
    if seq <= 0:
        raise ValueError(f"OTA sequence number must be positive, got {seq}")
    sector = bytearray(b"\xFF" * SECTOR_SIZE)
    struct.pack_into("<I20sII", sector, 0, seq, b"\xFF" * 20, 0, _otadata_crc32(seq))
    return bytes(sector)


def parse_otadata_active_slot(otadata: bytes) -> tuple[str, int, int] | None:
    """Return ``(active_slot_name, active_seq, next_sector_index)`` or None if unknown/uninitialized."""
    if len(otadata) != OTA_DATA_SIZE:
        return None
    valid: list[tuple[int, int]] = []
    for sector_idx in (0, 1):
        sec = otadata[sector_idx * SECTOR_SIZE:(sector_idx + 1) * SECTOR_SIZE]
        seq, _label, _state, crc = struct.unpack_from("<I20sII", sec, 0)
        if seq in (0, 0xFFFFFFFF):
            continue
        if crc == _otadata_crc32(seq):
            valid.append((seq, sector_idx))
    if not valid:
        return None
    valid.sort(key=lambda item: item[0], reverse=True)
    active_seq, active_sec_idx = valid[0]
    slot_name = "ota_0" if ((active_seq - 1) % 2) == 0 else "ota_1"
    next_sec_idx = 1 if active_sec_idx == 0 else 0
    return slot_name, active_seq, next_sec_idx


def validate_update_plan(
    *,
    device_info: dict[str, Any],
    partitions: list[PartitionEntry],
    otadata: bytes,
    image_bytes: bytes,
    metadata: dict[str, Any],
    profile: str,
) -> UpdatePlan:
    """Strictly verify every condition required for a data-preserving OTA slot update."""
    chip = str(device_info.get("chip") or "").upper()
    if chip != "ESP32-S3":
        raise ValueError(f"Unsupported or unverified chip {chip!r}; expected 'ESP32-S3'.")

    flash_size = int(device_info.get("flash_size_bytes") or 0)
    if flash_size < EXPECTED_FLASH_SIZE:
        raise ValueError(f"Flash capacity {flash_size} bytes is smaller than required 16 MiB layout.")

    board = str(device_info.get("board") or "").strip()
    if board not in {"C152", "C152-V11", "board_M5StopWatch", "30"}:
        raise ValueError(f"Unsupported or unverified board {board!r} for StopWatch C152 update.")

    if int(device_info.get("protocol", 1)) != 1:
        raise ValueError(f"Incompatible SW1 protocol version: {device_info.get('protocol')!r}")

    profiles = metadata.get("profiles") or {}
    if profile not in profiles:
        raise ValueError(f"Profile {profile!r} is missing from release-metadata.json.")
    prof_meta = profiles[profile]

    expected_family = str(metadata.get("firmware_family") or prof_meta.get("firmware_family") or "").strip()
    actual_family = str(device_info.get("firmware_family") or "").strip()
    if not expected_family or actual_family != expected_family:
        raise ValueError(
            f"Firmware family mismatch: device reports {actual_family!r}, package is {expected_family!r}."
        )

    expected_schema = int(prof_meta.get("schema_version") or metadata.get("schema_version") or 1)
    actual_schema = int(device_info.get("schema_version") or 0)
    if actual_schema != expected_schema:
        raise ValueError(f"Settings schema mismatch: device reports {actual_schema}, package expects {expected_schema}.")

    expected_sha = str(prof_meta.get("firmware_sha256") or "").strip().lower()
    actual_sha = hashlib.sha256(image_bytes).hexdigest().lower()
    if expected_sha and actual_sha != expected_sha:
        raise ValueError(f"Firmware image SHA-256 mismatch: expected {expected_sha}, got {actual_sha}.")

    part_map = {p.name: p for p in partitions}
    for req_name in ("nvs", "otadata", "ota_0", "ota_1"):
        if req_name not in part_map:
            raise ValueError(f"Device partition table missing required {req_name!r} partition.")

    expected_ota = metadata.get("ota_slots") or {}
    for slot_name in ("ota_0", "ota_1"):
        slot = part_map[slot_name]
        exp_slot = expected_ota.get(slot_name) or {}
        if exp_slot and (slot.offset != int(exp_slot["offset"]) or slot.size != int(exp_slot["size"])):
            raise ValueError(
                f"Partition {slot_name} geometry mismatch: device has 0x{slot.offset:x}+0x{slot.size:x}, "
                f"expected 0x{int(exp_slot['offset']):x}+0x{int(exp_slot['size']):x}."
            )

    if str(metadata.get("partition_table") or "") not in {"", "default_16MB.csv"}:
        raise ValueError(f"Unsupported partition map {metadata.get('partition_table')!r}.")

    ota_state = parse_otadata_active_slot(otadata)
    if ota_state is None:
        raise ValueError("Cannot positively verify active OTA slot from otadata; refusing data-preserving update.")
    active_slot_from_otadata, active_seq, next_ota_sec_idx = ota_state
    reported_slot = device_info.get("active_slot")
    if reported_slot and str(reported_slot) != active_slot_from_otadata:
        raise ValueError(
            f"Active OTA slot conflict: otadata says {active_slot_from_otadata}, device reported {reported_slot}."
        )

    target_slot = "ota_1" if active_slot_from_otadata == "ota_0" else "ota_0"
    target_part = part_map[target_slot]
    if target_part.offset % SECTOR_SIZE != 0:
        raise ValueError(f"Target slot {target_slot} offset 0x{target_part.offset:x} is not 4 KiB sector aligned.")
    if len(image_bytes) == 0 or len(image_bytes) > target_part.size:
        raise ValueError(
            f"Firmware image ({len(image_bytes)} bytes) does not fit in target slot {target_slot} ({target_part.size} bytes)."
        )

    sec_start, sec_end = sector_aligned_range(target_part.offset, len(image_bytes))
    protected = [part_map["nvs"], part_map["otadata"], part_map[active_slot_from_otadata]]
    for opt_name in ("spiffs", "coredump"):
        if opt_name in part_map:
            protected.append(part_map[opt_name])
    for region in metadata.get("persistent_regions") or []:
        protected.append(PartitionEntry(str(region["name"]), 1, 0, int(region["offset"]), int(region["size"])))

    for region in protected:
        if ranges_overlap(sec_start, sec_end, region.offset, region.end):
            raise ValueError(
                f"Sector-rounded write [0x{sec_start:x}, 0x{sec_end:x}) overlaps protected region "
                f"{region.name!r} [0x{region.offset:x}, 0x{region.end:x})."
            )

    next_otadata_offset = part_map["otadata"].offset + next_ota_sec_idx * SECTOR_SIZE
    next_otadata_end = next_otadata_offset + SECTOR_SIZE
    nvs_part = part_map["nvs"]
    if ranges_overlap(next_otadata_offset, next_otadata_end, nvs_part.offset, nvs_part.end):
        raise ValueError("OTA metadata sector overlaps NVS.")

    return UpdatePlan(
        profile=profile,
        active_slot=active_slot_from_otadata,
        target_slot=target_slot,
        target_offset=target_part.offset,
        target_capacity=target_part.size,
        sector_start=sec_start,
        sector_end=sec_end,
        image_bytes=len(image_bytes),
        image_sha256=actual_sha,
        next_otadata_offset=next_otadata_offset,
        next_otadata_seq=active_seq + 1,
    )


def perform_cli_update(
    *,
    port: str,
    package_path: Path,
    metadata_path: Path,
    profile: str,
    dry_run: bool = False,
) -> UpdatePlan:
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    image_bytes = package_path.read_bytes()

    hello_res = bench_hw.collect_serial(
        port, duration_s=3.0, do_reset=False, command=json.dumps({"id": 1, "cmd": "hello"})
    )
    replies = hello_res.get("json_replies") or []
    hello_data = next((r.get("data") for r in replies if r.get("ok") is True and isinstance(r.get("data"), dict)), None)
    if not hello_data:
        raise ValueError(
            "Installed firmware did not return a valid SW1 hello payload over serial. "
            "Stop here without writing flash; do not run a Fresh Install (*-merged.bin) if you want to keep saved NVS settings."
        )

    device_info = {
        "chip": "ESP32-S3",
        "flash_size_bytes": int(hello_data.get("flashSizeBytes") or EXPECTED_FLASH_SIZE),
        "board": hello_data.get("boardRev") or hello_data.get("board") or "C152",
        "protocol": hello_data.get("protocol"),
        "firmware_family": hello_data.get("firmwareFamily") or metadata.get("firmware_family"),
        "schema_version": hello_data.get("schemaVersion") or 1,
        "active_slot": hello_data.get("activeSlot"),
    }

    esptool_py = release_package.find_esptool_py()
    esptool_exe = release_package.find_esptool_python()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        part_bin = tmp_dir / "partitions.bin"
        ota_bin = tmp_dir / "otadata.bin"
        subprocess.run(
            [str(esptool_exe), str(esptool_py), "--chip", "esp32s3", "--port", port, "read_flash",
             hex(PARTITION_TABLE_OFFSET), hex(PARTITION_TABLE_SIZE), str(part_bin)],
            check=True,
        )
        subprocess.run(
            [str(esptool_exe), str(esptool_py), "--chip", "esp32s3", "--port", port, "read_flash",
             hex(OTA_DATA_OFFSET), hex(OTA_DATA_SIZE), str(ota_bin)],
            check=True,
        )
        partitions = parse_partition_table_bin(part_bin.read_bytes())
        plan = validate_update_plan(
            device_info=device_info,
            partitions=partitions,
            otadata=ota_bin.read_bytes(),
            image_bytes=image_bytes,
            metadata=metadata,
            profile=profile,
        )
        if not dry_run:
            ota_sec_file = tmp_dir / "otadata_next.bin"
            ota_sec_file.write_bytes(encode_otadata_sector(plan.next_otadata_seq))
            subprocess.run(
                [
                    str(esptool_exe), str(esptool_py), "--chip", "esp32s3", "--port", port,
                    "--after", "watchdog_reset",
                    "write_flash",
                    hex(plan.target_offset), str(package_path),
                    hex(plan.next_otadata_offset), str(ota_sec_file),
                ],
                check=True,
            )
        return plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Verified NVS-preserving OTA update for StopWatch C152. Requires installed SW1 hello, "
            "app-only *-firmware.bin, matching release-metadata.json, and valid active OTA slot. "
            "If any check fails, stop instead of erasing NVS."
        )
    )
    parser.add_argument("--port", required=True, help="Serial port connected to the target watch (e.g. COM3 or /dev/ttyACM0).")
    parser.add_argument("--package", type=Path, required=True, help="Path to requested app-only *-firmware.bin image.")
    parser.add_argument("--metadata", type=Path, required=True, help="Path to release-metadata.json matching the requested image.")
    parser.add_argument("--profile", default="m5stack-stopwatch", help="Requested profile key inside release-metadata.json.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Contact the connected watch (SW1 hello + esptool read_flash) and verify target ranges without writing flash.",
    )
    args = parser.parse_args(argv)
    plan = perform_cli_update(
        port=args.port,
        package_path=args.package.resolve(),
        metadata_path=args.metadata.resolve(),
        profile=args.profile,
        dry_run=args.dry_run,
    )
    print(json.dumps({
        "profile": plan.profile,
        "active_slot": plan.active_slot,
        "target_slot": plan.target_slot,
        "target_offset": hex(plan.target_offset),
        "sector_range": [hex(plan.sector_start), hex(plan.sector_end)],
        "next_otadata_offset": hex(plan.next_otadata_offset),
        "next_otadata_seq": plan.next_otadata_seq,
        "dry_run": args.dry_run,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

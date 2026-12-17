#!/usr/bin/env python3
"""tools/firmware_budget.py — ESP32-S3 Flash / DRAM size budget scorecard.

Inspects PlatformIO build outputs (``.pio/build/<env>/firmware.bin``, ``firmware.elf``,
``partitions.bin``) and/or packaged release binaries in ``--dist-dir``, emits a Markdown
budget table, warns above soft thresholds (Flash > 80 %, DRAM > 75 %), and exits non-zero
when no binaries were found, required metrics are missing, or hard caps are breached.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re
import struct
import sys
from typing import Any

RE_PKG_DIST = re.compile(r"^(?P<env>.+?)-v\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?-firmware$")
REPO_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_APP_PARTITION_BYTES = 0x640000  # 6.25 MiB OTA slot on pinned default_16MB.csv
DEFAULT_DRAM_BYTES = 327680  # 320 KiB ESP32-S3 internal static DRAM budget
DEFAULT_SOFT_FLASH_PCT = 80.0
DEFAULT_SOFT_DRAM_PCT = 75.0
DEFAULT_HARD_FLASH_PCT = 95.0
DEFAULT_HARD_DRAM_PCT = 90.0

_ELF_MAGIC = b"\x7fELF"
_PARTITION_MAGIC = 0x50AA
_DRAM_SECTIONS = frozenset({".dram0.data", ".dram0.bss", ".dram0.rodata"})


def parse_partition_table_app_bytes(part_bin: Path) -> int | None:
    """Read the first OTA/factory app slot size from a compiled ``partitions.bin``."""
    if not part_bin.is_file():
        return None
    data = part_bin.read_bytes()
    for pos in range(0, len(data) - 31, 32):
        chunk = data[pos:pos + 32]
        if chunk[:2] == b"\xFF\xFF":
            break
        magic, ptype, _subtype, _offset, size, _name, _flags = struct.unpack("<HBBII16sI", chunk)
        if magic == _PARTITION_MAGIC and ptype == 0x00 and size > 0:
            return int(size)
    return None


def parse_app_partition_bytes(root: Path, *, env_dir: Path | None = None) -> int:
    """Return the first OTA/factory app partition size in bytes from build or repo CSVs."""
    if env_dir is not None:
        from_bin = parse_partition_table_app_bytes(env_dir / "partitions.bin")
        if from_bin:
            return from_bin

    for csv_path in sorted(root.rglob("*.csv")):
        if any(p in {".git", ".pio", "node_modules", ".venv", ".tmp"} for p in csv_path.parts):
            continue
        try:
            text = csv_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for row in csv.reader(line for line in text.splitlines() if line.strip() and not line.strip().startswith("#")):
            if len(row) >= 5 and row[1].strip().lower() == "app":
                raw_size = row[4].strip().lower()
                try:
                    if raw_size.endswith("m"):
                        return int(raw_size[:-1], 0) * 1024 * 1024
                    if raw_size.endswith("k"):
                        return int(raw_size[:-1], 0) * 1024
                    return int(raw_size, 0)
                except ValueError:
                    continue
    return DEFAULT_APP_PARTITION_BYTES


def parse_elf_dram_bytes(elf_path: Path) -> int | None:
    """Inspect an ELF32 binary in pure Python and sum static internal DRAM usage."""
    if not elf_path.is_file():
        return None
    data = elf_path.read_bytes()
    if len(data) < 52 or data[:4] != _ELF_MAGIC or data[4] != 1 or data[5] != 1:
        return None
    e_shoff = struct.unpack_from("<I", data, 32)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 46)
    if e_shoff == 0 or e_shnum == 0 or e_shentsize < 40 or e_shstrndx >= e_shnum:
        return None
    shstr_hdr = e_shoff + e_shstrndx * e_shentsize
    if shstr_hdr + 24 > len(data):
        return None
    str_off, str_size = struct.unpack_from("<II", data, shstr_hdr + 16)
    strtab = data[str_off:str_off + str_size]

    dram_used = 0
    matched = 0
    for idx in range(e_shnum):
        off = e_shoff + idx * e_shentsize
        if off + 40 > len(data):
            break
        sh_name, _sh_type, _sh_flags, _sh_addr, _sh_off, sh_size = struct.unpack_from("<IIIIII", data, off)
        end_str = strtab.find(b"\x00", sh_name)
        name = (strtab[sh_name:end_str] if end_str != -1 else strtab[sh_name:]).decode("ascii", errors="ignore")
        if name in _DRAM_SECTIONS:
            dram_used += int(sh_size)
            matched += 1
    return dram_used if matched > 0 else None


def parse_pio_size_output(text: str) -> dict[str, Any]:
    """Parse ``RAM: [===...] XX.X% (used N bytes from M bytes)`` and Flash lines."""
    ram_m = re.search(r"RAM:\s*\[[^\]]*\]\s*([0-9.]+)%\s*\(used\s*(\d+)\s*bytes\s*from\s*(\d+)\s*bytes\)", text)
    flash_m = re.search(r"Flash:\s*\[[^\]]*\]\s*([0-9.]+)%\s*\(used\s*(\d+)\s*bytes\s*from\s*(\d+)\s*bytes\)", text)
    out: dict[str, Any] = {}
    if ram_m:
        out.update({
            "dram_pct": float(ram_m.group(1)),
            "dram_used": int(ram_m.group(2)),
            "dram_total": int(ram_m.group(3)),
        })
    if flash_m:
        out.update({
            "flash_pct": float(flash_m.group(1)),
            "flash_used": int(flash_m.group(2)),
            "flash_total": int(flash_m.group(3)),
        })
    return out


def _env_name_from_dist_bin(stem: str) -> str:
    match = RE_PKG_DIST.match(stem)
    if match:
        return match.group("env")
    return stem.removesuffix("-firmware")


def _row_status(
    flash_used: int | None,
    flash_total: int,
    dram_used: int | None,
    dram_total: int,
    hard_flash_pct: float,
    hard_dram_pct: float,
    *,
    require_complete: bool = False,
) -> str:
    if flash_used is None or flash_total <= 0:
        return "FAIL"
    if require_complete and (dram_used is None or dram_total <= 0):
        return "FAIL"
    flash_ratio_pct = 100.0 * flash_used / flash_total
    dram_ratio_pct = (100.0 * dram_used / dram_total) if (dram_used is not None and dram_total > 0) else None
    if flash_ratio_pct > hard_flash_pct or (dram_ratio_pct is not None and dram_ratio_pct > hard_dram_pct):
        return "FAIL"
    if flash_ratio_pct > DEFAULT_SOFT_FLASH_PCT or (dram_ratio_pct is not None and dram_ratio_pct > DEFAULT_SOFT_DRAM_PCT):
        return "WARN"
    return "OK"


def collect_budget_rows(
    root: Path = REPO_ROOT,
    *,
    dist_dir: Path | None = None,
    hard_flash_pct: float = DEFAULT_HARD_FLASH_PCT,
    hard_dram_pct: float = DEFAULT_HARD_DRAM_PCT,
    require_complete: bool = False,
) -> dict[str, Any]:
    root = Path(root).resolve()
    repo_app_limit = parse_app_partition_bytes(root)
    by_env: dict[str, dict[str, Any]] = {}

    pio_build = root / ".pio" / "build"
    if pio_build.is_dir():
        for env_dir in sorted(p for p in pio_build.iterdir() if p.is_dir()):
            fw_bin = env_dir / "firmware.bin"
            if not fw_bin.is_file():
                continue
            app_limit = parse_app_partition_bytes(root, env_dir=env_dir)
            size_bytes = fw_bin.stat().st_size
            dram_used = parse_elf_dram_bytes(env_dir / "firmware.elf")
            flash_pct = round(100.0 * size_bytes / app_limit, 1)
            dram_pct = round(100.0 * dram_used / DEFAULT_DRAM_BYTES, 1) if dram_used is not None else None
            by_env[env_dir.name] = {
                "env": env_dir.name,
                "bin_bytes": size_bytes,
                "flash_total": app_limit,
                "flash_pct": flash_pct,
                "dram_used": dram_used,
                "dram_total": DEFAULT_DRAM_BYTES,
                "dram_pct": dram_pct,
                "status": _row_status(
                    size_bytes,
                    app_limit,
                    dram_used,
                    DEFAULT_DRAM_BYTES,
                    hard_flash_pct,
                    hard_dram_pct,
                    require_complete=require_complete,
                ),
            }

    if dist_dir and Path(dist_dir).is_dir():
        for bin_path in sorted(Path(dist_dir).glob("*.bin")):
            if bin_path.name.endswith("-merged.bin"):
                continue
            env_name = _env_name_from_dist_bin(bin_path.stem)
            if env_name in by_env:
                continue  # Deduplicate: prefer rich .pio/build metrics when present.
            size_bytes = bin_path.stat().st_size
            elf_candidate = bin_path.with_suffix(".elf")
            dram_used = parse_elf_dram_bytes(elf_candidate)
            flash_pct = round(100.0 * size_bytes / repo_app_limit, 1)
            dram_pct = round(100.0 * dram_used / DEFAULT_DRAM_BYTES, 1) if dram_used is not None else None
            by_env[env_name] = {
                "env": env_name,
                "bin_bytes": size_bytes,
                "flash_total": repo_app_limit,
                "flash_pct": flash_pct,
                "dram_used": dram_used,
                "dram_total": DEFAULT_DRAM_BYTES,
                "dram_pct": dram_pct,
                "status": _row_status(
                    size_bytes,
                    repo_app_limit,
                    dram_used,
                    DEFAULT_DRAM_BYTES,
                    hard_flash_pct,
                    hard_dram_pct,
                    require_complete=require_complete,
                ),
            }

    rows = [by_env[k] for k in sorted(by_env)]
    failed = [r for r in rows if r["status"] == "FAIL"]
    return {
        "app_partition_bytes": rows[0]["flash_total"] if rows else repo_app_limit,
        "rows": rows,
        "passed": bool(rows) and len(failed) == 0,
    }


def format_markdown(report: dict[str, Any]) -> str:
    rows = report.get("rows") or []
    lines = [
        "## Firmware Flash & DRAM Budget Scorecard",
        "",
    ]
    if not rows:
        lines.append("FAILED: No ESP32-S3 `.pio/build/*/firmware.bin` or release app binaries present.")
        lines.append("")
        return "\n".join(lines)
    lines.extend([
        f"- **App slot budget**: `{report['app_partition_bytes'] // 1024:,} KiB` | **Result**: `{'PASSED' if report['passed'] else 'OVER BUDGET / INCOMPLETE'}`",
        "",
        "| Profile / Binary | App Size | Flash % | DRAM Used | DRAM % | Status |",
        "| :--- | ---: | ---: | ---: | ---: | :---: |",
    ])
    for r in rows:
        kb = f"{r['bin_bytes'] / 1024:.1f} KiB"
        fp = f"{r['flash_pct']:.1f}%" if r["flash_pct"] is not None else "-"
        du = f"{r['dram_used'] / 1024:.1f} KiB" if r["dram_used"] is not None else "-"
        dp = f"{r['dram_pct']:.1f}%" if r["dram_pct"] is not None else "-"
        lines.append(f"| `{r['env']}` | {kb} | {fp} | {du} | {dp} | **{r['status']}** |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="ESP32-S3 firmware Flash/DRAM size budget check")
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--dist-dir", type=Path, default=None)
    parser.add_argument("--hard-flash-pct", type=float, default=DEFAULT_HARD_FLASH_PCT)
    parser.add_argument("--hard-dram-pct", type=float, default=DEFAULT_HARD_DRAM_PCT)
    parser.add_argument("--require-complete", action="store_true", help="Fail if any build lacks Flash or DRAM metrics.")
    parser.add_argument("--summary", action="store_true", help="Print Markdown summary table")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)

    rep = collect_budget_rows(
        args.root,
        dist_dir=args.dist_dir,
        hard_flash_pct=args.hard_flash_pct,
        hard_dram_pct=args.hard_dram_pct,
        require_complete=args.require_complete,
    )
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8", newline="\n")
    if args.summary:
        print(format_markdown(rep))
    else:
        print(f"FIRMWARE BUDGET {'PASSED' if rep['passed'] else 'FAILED'}: {len(rep['rows'])} binary/env(s) checked")
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

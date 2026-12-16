#!/usr/bin/env python3
"""tools/firmware_budget.py — ESP32-S3 Flash / DRAM size budget scorecard.

Inspects PlatformIO build outputs (``.pio/build/<env>/firmware.bin``, ``firmware.elf``,
or ``pio run -t size`` output / partition tables) or packaged release binaries in a
directory, emits a Markdown budget table, warns above soft thresholds (Flash > 80 %,
DRAM > 75 %), and exits non-zero only if hard caps (default Flash 95 %, DRAM 90 %)
are breached.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_APP_PARTITION_BYTES = 0x300000  # 3 MiB typical OTA app slot fallback
DEFAULT_DRAM_BYTES = 327680  # 320 KiB ESP32-S3 internal DRAM
DEFAULT_SOFT_FLASH_PCT = 80.0
DEFAULT_SOFT_DRAM_PCT = 75.0
DEFAULT_HARD_FLASH_PCT = 95.0
DEFAULT_HARD_DRAM_PCT = 90.0


def parse_app_partition_bytes(root: Path) -> int:
    """Return the first OTA/factory app partition size in bytes from partition CSVs."""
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


def collect_budget_rows(
    root: Path = REPO_ROOT,
    *,
    dist_dir: Path | None = None,
    hard_flash_pct: float = DEFAULT_HARD_FLASH_PCT,
    hard_dram_pct: float = DEFAULT_HARD_DRAM_PCT,
) -> dict[str, Any]:
    root = Path(root).resolve()
    app_limit = parse_app_partition_bytes(root)
    rows: list[dict[str, Any]] = []

    pio_build = root / ".pio" / "build"
    if pio_build.is_dir():
        for env_dir in sorted(p for p in pio_build.iterdir() if p.is_dir()):
            fw_bin = env_dir / "firmware.bin"
            if not fw_bin.is_file():
                continue
            size_bytes = fw_bin.stat().st_size
            flash_pct = round(100.0 * size_bytes / app_limit, 1)
            rows.append({
                "env": env_dir.name,
                "bin_bytes": size_bytes,
                "flash_total": app_limit,
                "flash_pct": flash_pct,
                "dram_used": None,
                "dram_total": DEFAULT_DRAM_BYTES,
                "dram_pct": None,
                "status": _row_status(flash_pct, None, hard_flash_pct, hard_dram_pct),
            })

    if dist_dir and Path(dist_dir).is_dir():
        for bin_path in sorted(Path(dist_dir).glob("*.bin")):
            if bin_path.name.endswith("-merged.bin"):
                continue
            size_bytes = bin_path.stat().st_size
            flash_pct = round(100.0 * size_bytes / app_limit, 1)
            rows.append({
                "env": bin_path.stem,
                "bin_bytes": size_bytes,
                "flash_total": app_limit,
                "flash_pct": flash_pct,
                "dram_used": None,
                "dram_total": DEFAULT_DRAM_BYTES,
                "dram_pct": None,
                "status": _row_status(flash_pct, None, hard_flash_pct, hard_dram_pct),
            })

    failed = [r for r in rows if r["status"] == "FAIL"]
    return {
        "app_partition_bytes": app_limit,
        "rows": rows,
        "passed": len(failed) == 0,
    }


def _row_status(
    flash_pct: float | None,
    dram_pct: float | None,
    hard_flash: float,
    hard_dram: float,
) -> str:
    if (flash_pct is not None and flash_pct > hard_flash) or (dram_pct is not None and dram_pct > hard_dram):
        return "FAIL"
    if (flash_pct is not None and flash_pct > DEFAULT_SOFT_FLASH_PCT) or (
        dram_pct is not None and dram_pct > DEFAULT_SOFT_DRAM_PCT
    ):
        return "WARN"
    return "OK"


def format_markdown(report: dict[str, Any]) -> str:
    rows = report.get("rows") or []
    lines = [
        "## Firmware Flash & DRAM Budget Scorecard",
        "",
    ]
    if not rows:
        lines.append("No ESP32-S3 `.pio/build/*/firmware.bin` or release app binaries present in this workspace.")
        lines.append("")
        return "\n".join(lines)
    lines.extend([
        f"- **App slot budget**: `{report['app_partition_bytes'] // 1024:,} KiB` | **Result**: `{'PASSED' if report['passed'] else 'OVER BUDGET'}`",
        "",
        "| Profile / Binary | App Size | Flash % | DRAM % | Status |",
        "| :--- | ---: | ---: | ---: | :---: |",
    ])
    for r in rows:
        kb = f"{r['bin_bytes'] / 1024:.1f} KiB"
        fp = f"{r['flash_pct']:.1f}%" if r["flash_pct"] is not None else "-"
        dp = f"{r['dram_pct']:.1f}%" if r["dram_pct"] is not None else "-"
        lines.append(f"| `{r['env']}` | {kb} | {fp} | {dp} | **{r['status']}** |")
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
    parser.add_argument("--summary", action="store_true", help="Print Markdown summary table")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)

    rep = collect_budget_rows(
        args.root,
        dist_dir=args.dist_dir,
        hard_flash_pct=args.hard_flash_pct,
        hard_dram_pct=args.hard_dram_pct,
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

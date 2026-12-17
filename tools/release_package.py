"""tools/release_package.py — Build & package ESP32-S3 StopWatch release binaries + SHA256SUMS."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENVS = (
    "m5stack-stopwatch",
    "m5stack-stopwatch-lvgl",
    "m5stack-stopwatch-power",
    "m5stack-stopwatch-setup",
    "m5stack-stopwatch-setup-ap",
)


def _pio_packages_dir() -> Path:
    env_core = os.environ.get("PLATFORMIO_CORE_DIR", "").strip()
    if env_core:
        return Path(env_core) / "packages"
    pio = shutil.which("pio") or shutil.which("platformio")
    if pio:
        try:
            proc = subprocess.run(
                [pio, "system", "info", "--json-output"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                core_dir = json.loads(proc.stdout).get("core_dir", {}).get("value", "")
                if core_dir:
                    return Path(core_dir) / "packages"
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return Path.home() / ".platformio" / "packages"


def find_esptool_python() -> Path:
    candidates: list[Path] = []
    if pio := (shutil.which("pio") or shutil.which("platformio")):
        pio_dir = Path(pio).resolve().parent
        candidates.extend([
            pio_dir / "python.exe",
            pio_dir / "python",
            pio_dir / "python3",
            pio_dir.parent / "python.exe",
            pio_dir.parent / "bin" / "python3",
        ])
    for rel in ("Scripts/python.exe", "bin/python", "bin/python3"):
        candidates.append(Path.home() / ".platformio" / "penv" / rel)
    candidates.append(Path(sys.executable))
    for exe_name in ("python3", "python"):
        if found := shutil.which(exe_name):
            candidates.append(Path(found))

    for candidate in candidates:
        if not candidate.is_file():
            continue
        probe = subprocess.run([str(candidate), "-c", "import serial"], capture_output=True)
        if probe.returncode == 0:
            return candidate
    return Path(sys.executable)


def find_esptool_py() -> Path:
    pkg_dir = _pio_packages_dir()
    direct = pkg_dir / "tool-esptoolpy" / "esptool.py"
    if direct.is_file():
        return direct
    for p in pkg_dir.rglob("esptool.py"):
        if p.is_file():
            return p
    raise FileNotFoundError("Could not locate tool-esptoolpy/esptool.py under PlatformIO packages.")


def find_boot_app0() -> Path:
    pkg_dir = _pio_packages_dir()
    direct = pkg_dir / "framework-arduinoespressif32" / "tools" / "partitions" / "boot_app0.bin"
    if direct.is_file():
        return direct
    for p in pkg_dir.rglob("boot_app0.bin"):
        if p.is_file():
            return p
    raise FileNotFoundError("Could not locate boot_app0.bin under PlatformIO packages.")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def package_release(
    version: str,
    out_dir: Path,
    envs: list[str] | tuple[str, ...] = ("m5stack-stopwatch",),
    *,
    build: bool = True,
) -> list[Path]:
    ver = version if version.startswith("v") else f"v{version}"
    pio = shutil.which("pio") or shutil.which("platformio")
    if build and not pio:
        raise RuntimeError("Install PlatformIO Core (pio) before packaging firmware releases.")

    out_dir.mkdir(parents=True, exist_ok=True)
    build_base = Path(os.environ.get("PLATFORMIO_BUILD_DIR", ROOT / ".pio" / "build"))
    if build:
        for env in envs:
            subprocess.run([pio, "run", "-e", env], cwd=ROOT, check=True)

    # Resolve PlatformIO tool packages after `pio run` has populated them.
    esptool_py = find_esptool_py()
    esptool_py_exe = find_esptool_python()
    boot_app0 = find_boot_app0()

    outputs: list[Path] = []
    profiles_meta: dict[str, Any] = {}
    status_file = ROOT / "project-status.json"
    firmware_family = "m5stack-stopwatch-c152"
    if status_file.is_file():
        try:
            st = json.loads(status_file.read_text(encoding="utf-8"))
            if isinstance(st, dict) and st.get("name"):
                slug = re.sub(r"[^a-z0-9]+", "-", str(st["name"]).lower()).strip("-")
                if slug:
                    firmware_family = slug
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    commit_sha = ""
    if (ROOT / ".git").exists():
        try:
            commit_sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
            ).strip()
        except (OSError, subprocess.SubprocessError):
            commit_sha = ""

    for env in envs:
        build_dir = build_base / env
        bootloader = build_dir / "bootloader.bin"
        partitions = build_dir / "partitions.bin"
        firmware = build_dir / "firmware.bin"
        for required in (bootloader, partitions, firmware):
            if not required.is_file():
                raise FileNotFoundError(f"Missing build artifact: {required}")

        fw_out = out_dir / f"{env}-{ver}-firmware.bin"
        shutil.copy2(firmware, fw_out)
        outputs.append(fw_out)

        merged_out = out_dir / f"{env}-{ver}-merged.bin"
        # Bootloader + partition table + boot_app0 + app0; note ESP32-S3 bootloader uses dio
        # while app0 runs qio (see HARDWARE-PLAYBOOK.md section 1). Merge pads 0x9000-0xDFFF with 0xFF,
        # so *-merged.bin is strictly a FRESH INSTALL image (overwrites NVS).
        subprocess.run(
            [
                str(esptool_py_exe),
                str(esptool_py),
                "--chip",
                "esp32s3",
                "merge_bin",
                "-o",
                str(merged_out),
                "--flash_mode",
                "dio",
                "--flash_freq",
                "80m",
                "--flash_size",
                "16MB",
                "0x0000",
                str(bootloader),
                "0x8000",
                str(partitions),
                "0xe000",
                str(boot_app0),
                "0x10000",
                str(firmware),
            ],
            cwd=ROOT,
            check=True,
        )
        outputs.append(merged_out)
        profiles_meta[env] = {
            "profile": env,
            "firmware_family": firmware_family,
            "schema_version": 1,
            "firmware_file": fw_out.name,
            "firmware_sha256": sha256_file(fw_out),
            "firmware_bytes": fw_out.stat().st_size,
            "merged_file": merged_out.name,
            "merged_sha256": sha256_file(merged_out),
            "merged_bytes": merged_out.stat().st_size,
            "install_mode": "fresh-install-erases-nvs",
            "app_flash_mode": "qio",
            "bootloader_flash_mode": "dio",
        }

    meta_path = out_dir / "release-metadata.json"
    meta_payload = {
        "schema_version": 1,
        "version": ver,
        "commit_sha": commit_sha,
        "chip_family": "ESP32-S3",
        "board": "C152",
        "firmware_family": firmware_family,
        "flash_size_bytes": 16 * 1024 * 1024,
        "partition_table": "default_16MB.csv",
        "persistent_regions": [
            {"name": "nvs", "offset": 0x9000, "size": 0x5000},
            {"name": "otadata", "offset": 0xE000, "size": 0x2000},
            {"name": "coredump", "offset": 0xFF0000, "size": 0x10000},
        ],
        "ota_slots": {
            "ota_0": {"offset": 0x10000, "size": 0x640000},
            "ota_1": {"offset": 0x650000, "size": 0x640000},
        },
        "profiles": profiles_meta,
    }
    meta_path.write_text(json.dumps(meta_payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    outputs.append(meta_path)

    sums_path = out_dir / "SHA256SUMS.txt"
    lines = [f"{sha256_file(path)}  {path.name}" for path in outputs]
    sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    outputs.append(sums_path)
    return outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="Release version tag (e.g. v1.1.0).")
    parser.add_argument(
        "--env",
        action="append",
        dest="envs",
        default=[],
        help="PlatformIO environment to package (repeatable; defaults to m5stack-stopwatch).",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Package all 5 ESP32-S3 StopWatch profiles.",
    )
    parser.add_argument("--out", type=Path, default=ROOT / ".tmp" / "release-dist")
    parser.add_argument("--skip-build", action="store_true", help="Reuse existing .pio/build artifacts.")
    args = parser.parse_args(argv)

    envs = list(DEFAULT_ENVS) if args.all else (args.envs or ["m5stack-stopwatch"])
    artifacts = package_release(args.version, args.out.resolve(), envs=envs, build=not args.skip_build)
    for item in artifacts:
        print(f"Packaged {item.name} ({item.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

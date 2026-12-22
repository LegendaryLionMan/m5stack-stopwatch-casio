"""PlatformIO pre-script that injects WATCH_FW_VERSION from tools/branding.json."""

import json
from pathlib import Path
import re


def read_fw_version(root: Path) -> str:
    branding = root / "tools" / "branding.json"
    if not branding.is_file():
        return "dev"
    try:
        data = json.loads(branding.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "dev"
    raw = str(data.get("version") or "").strip()
    if not raw or not re.fullmatch(r"[0-9A-Za-z._-]+", raw):
        return "dev"
    return raw


if "Import" in globals():
    Import("env")  # type: ignore[name-defined]
    _proj = Path(env.subst("$PROJECT_DIR"))  # type: ignore[name-defined]
    _ver = read_fw_version(_proj)
    env.Append(CPPDEFINES=[("WATCH_FW_VERSION", f'\\"{_ver}\\"')])  # type: ignore[name-defined]

"""Embed the self-contained companion page in the hotspot firmware build."""

from gzip import compress
from pathlib import Path

Import("env")  # provided by PlatformIO/SCons

project = Path(env.subst("$PROJECT_DIR"))
output = Path(env.subst("$BUILD_DIR"))
output.mkdir(parents=True, exist_ok=True)
page = (project / "companion" / "index.html").read_text(encoding="utf-8")
compressed = compress(page.encode("utf-8"), mtime=0)
rows = [
    "    " + ", ".join(f"0x{byte:02x}" for byte in compressed[offset:offset + 16]) + ","
    for offset in range(0, len(compressed), 16)
]
source = "\n".join([
    "#pragma once",
    "#include <Arduino.h>",
    "inline const uint8_t kStopwatchCompanionGzip[] PROGMEM = {",
    *rows,
    "};",
    "",
])
header = output / "stopwatch_companion_html.h"
if not header.exists() or header.read_text(encoding="utf-8") != source:
    header.write_text(source, encoding="utf-8")
env.Append(CPPPATH=[str(output)])

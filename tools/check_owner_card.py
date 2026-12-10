"""Verify the offline owner card in Chromium, including its print layout."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from project import ROOT, check_owner_card, read_status


def _owner_card_rel_path():
    try:
        state = read_status(ROOT)
        rel = str(state.get("quick_reference") or "").strip()
        if rel:
            return rel
    except (OSError, ValueError):
        pass
    return "quick-reference.html"


def browser_path():
    candidates = [
        os.environ.get("STOPWATCH_CHROME"),
        *(shutil.which(name) for name in (
            "google-chrome", "chromium", "chromium-browser", "microsoft-edge", "chrome",
        )),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if folder := os.environ.get(name):
            candidates.extend(str(Path(folder) / vendor_path) for vendor_path in (
                "Google/Chrome/Application/chrome.exe",
                "Microsoft/Edge/Application/msedge.exe",
            ))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise ValueError("Install Chrome or Chromium, or set STOPWATCH_CHROME to its executable.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        quick_ref = _owner_card_rel_path()
        check_owner_card(ROOT, quick_ref=quick_ref)
        check_browser(quick_ref=quick_ref)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Owner card check failed: {error}\n")


def check_browser(quick_ref=None):
    card = ROOT / (quick_ref or _owner_card_rel_path())
    chrome = browser_path()
    with tempfile.TemporaryDirectory(prefix="stopwatch-card-") as temp:
        directory = Path(temp)

        def browser(*options):
            return subprocess.run(
                [chrome, "--headless", "--disable-gpu", "--disable-background-networking",
                 f"--user-data-dir={directory / 'profile'}", *options],
                check=True, capture_output=True, encoding="utf-8", errors="replace", timeout=45,
            )

        html = card.read_text(encoding="utf-8")
        probe = """
<script>
const result = document.createElement('output');
result.id = 'owner-card-qa';
const overview = document.querySelector('.overview');
result.textContent = JSON.stringify({
  hasOverview: Boolean(overview),
  columns: overview ? getComputedStyle(overview).gridTemplateColumns.split(' ').length : 0,
  documentWidth: document.documentElement.scrollWidth,
  clientWidth: document.documentElement.clientWidth,
  controlCount: document.querySelectorAll('dt').length,
  printAction: Boolean(document.querySelector('button[onclick="window.print()"]'))
});
document.body.append(result);
</script>
"""
        page = directory / "probe.html"
        page.write_text(html.replace("</body>", probe + "</body>"), encoding="utf-8")
        strict_overview = None
        for viewport, expected_columns in ((390, 1), (1120, 2)):
            result = browser(f"--window-size={viewport},850", "--dump-dom", page.as_uri())
            if not result.stdout.strip():
                detail = result.stderr.strip() or "no browser diagnostics"
                raise ValueError(f"Chromium exited successfully without --dump-dom output ({chrome}): {detail}")
            match = re.search(r'<output id="owner-card-qa">(.*?)</output>', result.stdout)
            if not match:
                raise ValueError("The owner card layout probe is missing from Chromium's DOM output.")
            layout = json.loads(match[1])
            strict_overview = bool(layout.get("hasOverview"))
            if layout["documentWidth"] != layout["clientWidth"] or not layout["printAction"]:
                raise ValueError(f"Unexpected owner card layout: {layout}")
            if strict_overview:
                if layout["columns"] != expected_columns or layout["controlCount"] != 2:
                    raise ValueError(f"Unexpected owner card layout: {layout}")
                print(f"Owner card at {layout['clientWidth']} px: {expected_columns} column(s), no horizontal overflow.")
            else:
                print(f"Custom owner card at {layout['clientWidth']} px: no horizontal overflow.")

        pdf = directory / "card.pdf"
        result = browser("--no-pdf-header-footer", f"--print-to-pdf={pdf}", card.as_uri())
        if not pdf.is_file() or pdf.stat().st_size == 0:
            detail = result.stderr.strip() or "no browser diagnostics"
            raise ValueError(f"Chromium exited successfully without a print PDF ({chrome}): {detail}")
        pages = len(re.findall(rb"/Type\s*/Page\b", pdf.read_bytes()))
        if strict_overview and pages != 1:
            raise ValueError(f"The owner card printed {pages} pages. Expected one.")
        if pages < 1:
            raise ValueError("The owner card printed zero pages.")
        print("Owner card prints on one page." if pages == 1 else f"Custom owner card prints ({pages} pages).")


if __name__ == "__main__":
    main()

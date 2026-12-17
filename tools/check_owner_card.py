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


def check_responsive(card):
    """Exercise actual default views and both print handler styles with Playwright."""
    from playwright.sync_api import sync_playwright

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=browser_path())
        try:
            page = browser.new_page(reduced_motion="reduce")
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("requestfailed", lambda req: errors.append(req.url[:120]))
            page.route(re.compile(r"^https?://"), lambda route: route.abort())
            page.add_init_script("window.printCalls = 0; window.print = () => window.printCalls++")
            page.goto(card.as_uri())
            for width in (360, 390, 768, 1024, 1120, 1440):
                page.set_viewport_size({"width": width, "height": 920})
                page.emulate_media(color_scheme="dark" if width in (390, 1024) else "light")
                issues = page.evaluate("""() => {
                    const controls = [...document.querySelectorAll('button, a[href], input, select, summary')];
                    const tiny = controls.filter(node => {
                      const box = node.getBoundingClientRect();
                      return box.width > 0 && (box.width < 43.95 || box.height < 43.95);
                    });
                    const overflow = [document.documentElement, ...document.querySelectorAll('.llm-map, .sm-row')]
                      .some(el => el.scrollWidth > el.clientWidth);
                    return {overflow, tiny: tiny.map(el => el.textContent.trim().slice(0, 40)),
                      broken: [...document.images].some(im => im.complete && !im.naturalWidth)};
                }""")
                if any(issues.values()):
                    errors.append(f"{width}px: {issues}")
            button = page.locator('button[onclick="window.print()"], button#print')
            button.focus()
            page.keyboard.press("Enter")
            if page.evaluate("window.printCalls") != 1:
                errors.append("Expected one keyboard print request")
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "card.pdf"
                page.pdf(path=str(path), format="A4", print_background=True)
                _validate_pdf(path, True)
        finally:
            browser.close()
    if errors:
        raise ValueError(str(errors))
    print("Responsive owner card passed at six widths.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--responsive", action="store_true", help="Test six widths using Playwright")
    args = parser.parse_args()
    try:
        quick_ref = _owner_card_rel_path()
        check_owner_card(ROOT, quick_ref=quick_ref)
        if args.responsive:
            check_responsive(ROOT / quick_ref)
        else:
            check_browser(quick_ref=quick_ref)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Owner card check failed: {error}\n")


def _validate_layout(layout, viewport_columns):
    strict_overview = bool(layout.get("hasOverview"))
    if layout["documentWidth"] != layout["clientWidth"] or not layout["printAction"]:
        raise ValueError(f"Unexpected owner card layout: {layout}")
    if strict_overview:
        if layout["columns"] != viewport_columns or layout["controlCount"] != 2:
            raise ValueError(f"Unexpected owner card layout: {layout}")
        print(f"Owner card at {layout['clientWidth']} px: {viewport_columns} column(s), no horizontal overflow.")
    else:
        print(f"Custom owner card at {layout['clientWidth']} px: no horizontal overflow.")
    return strict_overview


def _validate_pdf(pdf_path, strict_overview):
    pages = len(re.findall(rb"/Type\s*/Page\b", pdf_path.read_bytes()))
    if pages != 1:
        raise ValueError(f"The owner card printed {pages} pages. Expected one.")
    print("Owner card prints on one page.")


PRINT_PROBE = """function testPrintAction() {
  const button = document.querySelector('button[onclick="window.print()"],button#print');
  if (!button || button.disabled) return false;
  const original = window.print;
  let calls = 0;
  window.print = () => { calls += 1; };
  try { button.click(); } finally { window.print = original; }
  return calls === 1;
}"""


def _check_with_playwright(card, chrome, directory):
    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]
    except ImportError:
        return False

    strict_overview = False
    pdf = directory / "card.pdf"
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome, headless=True)
        try:
            page = browser.new_page(viewport={"width": 390, "height": 850})
            for viewport, expected_columns in ((390, 1), (1120, 2)):
                page.set_viewport_size({"width": viewport, "height": 850})
                page.goto(card.as_uri(), wait_until="load")
                layout = page.evaluate("""() => {""" + PRINT_PROBE + """
                  const overview = document.querySelector('.overview');
                  return {
                    hasOverview: Boolean(overview),
                    columns: overview ? getComputedStyle(overview).gridTemplateColumns.split(' ').length : 0,
                    documentWidth: document.documentElement.scrollWidth,
                    clientWidth: document.documentElement.clientWidth,
                    controlCount: document.querySelectorAll('dt').length,
                    printAction: testPrintAction(),
                  };
                }""")
                strict_overview = _validate_layout(layout, expected_columns)
            page.pdf(path=str(pdf))
        finally:
            browser.close()
    _validate_pdf(pdf, strict_overview)
    return True


def check_browser(quick_ref=None):
    card = ROOT / (quick_ref or _owner_card_rel_path())
    chrome = browser_path()
    with tempfile.TemporaryDirectory(prefix="stopwatch-card-", ignore_cleanup_errors=True) as temp:
        directory = Path(temp)

        def browser(*options):
            return subprocess.run(
                [chrome, "--headless", "--disable-gpu", "--disable-background-networking",
                 f"--user-data-dir={directory / 'profile'}", *options],
                check=True, capture_output=True, encoding="utf-8", errors="replace", timeout=45,
            )

        html = card.read_text(encoding="utf-8")
        probe = """
<script>""" + PRINT_PROBE + """
const result = document.createElement('output');
result.id = 'owner-card-qa';
const overview = document.querySelector('.overview');
result.textContent = JSON.stringify({
  hasOverview: Boolean(overview),
  columns: overview ? getComputedStyle(overview).gridTemplateColumns.split(' ').length : 0,
  documentWidth: document.documentElement.scrollWidth,
  clientWidth: document.documentElement.clientWidth,
  controlCount: document.querySelectorAll('dt').length,
  printAction: testPrintAction()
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
                if Path(chrome).is_file() and _check_with_playwright(card, chrome, directory):
                    return
                detail = result.stderr.strip() or "no browser diagnostics"
                raise ValueError(f"Chromium exited successfully without --dump-dom output ({chrome}): {detail}")
            match = re.search(r'<output id="owner-card-qa">(.*?)</output>', result.stdout)
            if not match:
                raise ValueError("The owner card layout probe is missing from Chromium's DOM output.")
            strict_overview = _validate_layout(json.loads(match[1]), expected_columns)

        pdf = directory / "card.pdf"
        result = browser("--no-pdf-header-footer", f"--print-to-pdf={pdf}", card.as_uri())
        if not pdf.is_file() or pdf.stat().st_size == 0:
            detail = result.stderr.strip() or "no browser diagnostics"
            raise ValueError(f"Chromium exited successfully without a print PDF ({chrome}): {detail}")
        _validate_pdf(pdf, bool(strict_overview))


if __name__ == "__main__":
    main()

---
name: stopwatch-quick-reference
description: Create or update the printable quick-reference.html owner card or a firmware-backed browser setup companion for an M5Stack StopWatch app.
---

# StopWatch quick reference

1. Read the shipped controls and setup behavior in firmware and the [requirements](../../../00.%20Requirements/REQUIREMENTS.md). Update the HTML card (`quick-reference.html` or the configured `quick_reference` path in `project-status.json`) so each button, gesture, display state, and recovery step matches the build.
2. Put the everyday controls first alongside an annotated inline SVG watch dial callout diagram (matching our Casio-grade `quick-reference.html` standard). Keep bench commands in a clearly titled diagnostics section (`#usb`) and link to `04. Documentation/DEVELOPMENT.md`.
3. Keep the owner card and `companion/index.html` 100% offline (zero external CDNs). Note that `.github/workflows/pages.yml` publishes both over HTTPS to GitHub Pages so owners can use Web Serial directly without cloning. Tie browser fields and actions to the implemented device protocol, handle denial, disconnect, and unsupported capabilities, and keep saved credentials out of displayed diagnostics.
4. Run `python tools/check_owner_card.py` (enforces 1-column at 390 px, 2-column at 1120 px, 0 px overflow, and strictly 1 printed PDF page), `node --test "03. Testing/companion/companion.test.cjs"`, and `python tools/qa_capture.py --skip-dials` (visually inspect `qa_screenshots/04..06`). Record browser and watch evidence in the [test matrix](../../../03.%20Testing/TESTING.md).

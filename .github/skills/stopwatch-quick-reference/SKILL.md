---
name: stopwatch-quick-reference
description: Create or update the printable quick-reference.html owner card or a firmware-backed browser setup companion for an M5Stack StopWatch app.
---

# StopWatch quick reference

1. Read the shipped controls and setup behavior in firmware and the [requirements](../../../00.%20Requirements/REQUIREMENTS.md). Follow [`WRITING-GUIDE.md`](../../../04.%20Documentation/WRITING-GUIDE.md), [`VISUAL-GUIDE.md`](../../../04.%20Documentation/VISUAL-GUIDE.md), and [`GLOSSARY.md`](../../../04.%20Documentation/GLOSSARY.md) (`TPL-012–014`).
2. Update the HTML card (`quick-reference.html` or the configured `quick_reference` path in `project-status.json`) so each button, gesture, display state, and recovery step matches the build. Clearly separate **USB setup** (`setup` and `setup-ap`) from the **watch hotspot** (`192.168.4.1`, **`setup-ap` only**).
3. Put the everyday controls first alongside an annotated inline SVG watch dial callout diagram (matching our Casio-grade `quick-reference.html` standard). Keep bench commands in a clearly titled diagnostics section (`#usb`), link to `04. Documentation/DEVELOPMENT.md`, and link to `04. Documentation/firmware-selector.html` when present.
4. Keep `quick-reference.html`, `companion/index.html`, and `04. Documentation/firmware-selector.html` 100% offline (zero external CDNs), and never mix profile selection with Web Serial writes. Note that `.github/workflows/pages.yml` publishes them over HTTPS to GitHub Pages so owners can use Web Serial directly without cloning. Tie browser fields and actions to the implemented device protocol, handle denial, disconnect, and unsupported capabilities, and keep saved credentials out of displayed diagnostics.
5. Run `python tools/check_owner_card.py` (enforces 1-column at 390 px, 2-column at 1120 px, 0 px overflow, and strictly 1 printed PDF page), `python tools/check_documentation.py`, `node --test "03. Testing/companion/companion.test.cjs"`, and `python tools/check_owner_card.py --responsive` (visually inspect `qa_screenshots/04..06`). Record browser and watch evidence in the [test matrix](../../../03.%20Testing/TESTING.md).

If the display, artwork or card changes, use [stopwatch-screen-map](../stopwatch-screen-map/SKILL.md) for callouts and [stopwatch-visual-audit](../stopwatch-visual-audit/SKILL.md) before handoff.

---
name: stopwatch-screen-map
description: Create or refresh a numbered StopWatch dial guide from a 468 × 468 capture for README, offline quick-reference HTML and print.
---

# Maintain the screen elements map

1. Choose the main user-facing state. Compare its QA capture with current firmware controls and mode transitions.
2. Edit tools/screen-map.json. Use 6, 8 or 12 pins, left column first, top to bottom.
3. Define each entry as `[x, y, heading, description]`. Append `1` for an action. Coordinates use the original 468-pixel square.
4. Place pins beside the feature. Leave 27 pixels between centers. Keep numbers off important digits and icons.
5. If the capture changes, align the banner's dial source. Preserve the existing companion, safety text and setup controls.

**Warning.** Generation replaces the marked README and QRC sections, PNG and fingerprints. Review local edits first.

6. Run `python tools/check_visuals.py --render-map` with Playwright and Chromium installed. Add `--render-banner` for a shared capture change.
7. Check both columns, the narrow stacked list, the expandable text equivalent and a printed page. Verify labels against firmware.
8. Refresh browser screenshots only with the app's documented capture path. Use stopwatch-visual-audit before handoff.

If a region is missing, restore the paired screen-map markers in both documents and screen-style in the QRC head. Preserve content outside them.

---
name: stopwatch-visual-audit
description: Audit an M5Stack StopWatch README, gallery, banner or release hook. Use when a release badge, real dial, artwork or QRC appears stale or inconsistent.
---

# StopWatch visual audit

1. If the app uses custom paths, read project-status.json before judging its banner, QRC and gallery.
2. Compare tools/branding.json, tools/release.json and tools/screen-map.json with the current README and release badge.
3. Run `python tools/check_visuals.py` and `python tools/check_owner_card.py --responsive` from the repository root.
4. Inspect the 2240 × 720 banner at 1120 px. Check the dial, mark, title, cropping and visible version.
5. Compare six preview images and their captions with actual display states. Inspect each primary capture at native resolution.
6. If pins or descriptions disagree, use stopwatch-screen-map. Check the full QRC and one printed page separately.
7. If regeneration is needed, warn that it overwrites tracked artwork. Run `python tools/check_visuals.py --render-banner`.
8. If gates fail, fix the source and rerender. Never edit the fingerprints by hand.
9. Record the revision, viewport failures and unverified device behavior. Keep actions on a PR branch.

Use the configured renderer. A generic fallback can replace an app's artwork. See [visual standards](../../../04.%20Documentation/VISUAL-GUIDE.md).

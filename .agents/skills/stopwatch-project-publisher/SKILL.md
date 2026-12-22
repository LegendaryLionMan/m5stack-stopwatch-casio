---
name: stopwatch-project-publisher
description: Prepare a public M5Stack StopWatch release for GitHub, M5Burner, M5Ware, Hackaday and LVGL only on explicit request.
---

# Prepare a publication package

1. Run `python tools/publication.py status`. Stop if there is no public stable release.
2. Identify the requested tag and mode. Use launch, patch or feature. Never treat a merge as consent.
3. If requested, run `python tools/publication.py prepare --tag TAG --kind MODE` with those exact values.
4. Read START-HERE.md and review.json. Compare all five drafts with the tag and published release notes.
5. Return the package and outstanding checks. Do not submit, upload, flash or send messages without specific permission.

See [the publication guide](../../../04.%20Documentation/PUBLICATION.md) for release eligibility, workflow visibility and handoff.

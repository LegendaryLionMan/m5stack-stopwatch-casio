---
name: stopwatch-m5burner-release
description: Check a released C152 merged firmware candidate before optional distribution through M5Burner.
---

# Check the M5Burner candidate

1. Compare the tag, C152 profile, revision, merged image and SHA-256 with the release metadata and review record.
2. Confirm current M5Burner device selection and image format. Never use an OTA image or export private NVS.
3. Warn that fresh installation erases settings. Obtain specific approval before device tests, uploads or public distribution.
4. Record the exact tested hash, boot result, controls and setup. Flag any unverified behavior.
5. Keep share codes private. A passing build or digest alone cannot establish install compatibility.

See [the publication guide](../../../04.%20Documentation/PUBLICATION.md) for release eligibility, workflow visibility and handoff.

# Casio F-91W Testing & Evidence

## PUB-001 · Publication checks

Run `python -B -m unittest discover -s "03. Testing/host" -p test_publication.py`.
Cover eligibility, release identity, asset integrity, wrong profiles, listing ownership, update scope and the manual workflow.
If preparing a real package, follow [the review checklist](../04.%20Documentation/PUBLICATION.md).
Record hardware installation separately. No automatic test publishes firmware.

Run `python tools/project.py doctor`, `python -B -m unittest discover -s "03. Testing/host"`, and `powershell -ExecutionPolicy Bypass -File tools/qa_native.ps1`.

<!-- project-evidence-log -->

## Project evidence

| Date | Scope | Result |
| --- | --- | --- |

## VIS-001 · Visual regression checks

Run `python tools/check_visuals.py` and `python tools/check_owner_card.py --responsive`.
Inspect the README at normal display size. Verify all controls against firmware before claiming hardware acceptance.

2026-12-17 · VIS-001 on a1cd191 with the proposed guide changes. Windows and Chromium passed six viewport checks from 360 to 1440 px, keyboard printing and one A4 page. The visual audit and documentation check passed. Device behavior remains unverified.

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

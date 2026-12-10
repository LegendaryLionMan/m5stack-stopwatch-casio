## Change and requirement IDs

## Verification evidence

| Check | Result and evidence |
|---|---|
| `python tools/project.py doctor` & `security_audit.py` | |
| Native tests, host hygiene & preview | |
| Firmware compile | |
| Device and user acceptance | |

## Documentation, skill parity, and known gaps

- [ ] The head branch is a work branch and the base is `main`.
- [ ] `README.md`, `CHANGELOG.md`, stage docs, and `.agents/skills/` ↔ `.github/skills/` are synced.
- [ ] `python tools/security_audit.py` passed with 0 findings and repo root has zero stray files.
- [ ] `merge-ready` passed before merging.

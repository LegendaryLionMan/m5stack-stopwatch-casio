# Contributing to M5Stack StopWatch Boilerplate

Thanks for contributing! Follow [`AGENTS.md`](../AGENTS.md) and [`04. Documentation/STRUCTURE-POLICY.md`](../04.%20Documentation/STRUCTURE-POLICY.md) so the repository stays consistent across local machines, multiple AI harnesses, and CI.

## Local Setup

```powershell
git config --local core.hooksPath .githooks
python tools/project.py status
python tools/project.py doctor
```

## Mandatory Checks Before Opening a PR

1. Work on a branch from `origin/main` (never commit directly to `main`).
2. Run `python tools/project.py check` and `python tools/security_audit.py`.
3. Run `python tools/project.py verify --native-only` for shared logic changes, or `python tools/project.py verify` (plus any relevant `--module` flags) for firmware/module changes.
4. Run `python tools/project.py check-generation` after committing template changes.
5. Keep `.agents/skills/` and `.github/skills/` byte-for-byte identical, and update `README.md`, `CHANGELOG.md`, and stage docs in the same commit cycle.

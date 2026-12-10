# GitHub Copilot Instructions

This repository uses [`AGENTS.md`](../AGENTS.md) and [`04. Documentation/STRUCTURE-POLICY.md`](../04.%20Documentation/STRUCTURE-POLICY.md) as the **single canonical source of truth** across all AI coding harnesses.

Before editing any file:
1. Run `python tools/project.py status` and `python tools/project.py doctor` (automatically checks online `origin/main`, upstream boilerplate releases, and GitHub `in-work` locks). Pull/rebase first if behind `origin/main`, and report any newer boilerplate release before starting work.
2. Read [`AGENTS.md`](../AGENTS.md) for M5Stack StopWatch C152 architecture, branching/PR workflow, hardware evidence rules, and verification commands.
3. Read [`04. Documentation/STRUCTURE-POLICY.md`](../04.%20Documentation/STRUCTURE-POLICY.md) to keep the repository root spotless (never leave stray reports, logs, or temp scripts at root).
4. Consult the relevant workflow skill in `.github/skills/` (mirrored identically in `.agents/skills/`).
5. Run `python tools/security_audit.py` and the matching `python tools/project.py verify` checks before handing off.

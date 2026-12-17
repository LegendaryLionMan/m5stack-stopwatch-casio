---
name: maintain-project-docs
description: >-
  Enforce the StopWatch documentation sync gate (README.md, AGENTS.md,
  CHANGELOG.md, 04. Documentation/, header-banner.png, qa_screenshots/, and
  byte-identical .agents/skills/ & .github/skills/), multi-agent tidy handoff,
  and PR release-on-merge hygiene before pushing.
---

# Automatic Documentation Sync, Tidy Handoff & Release-on-Merge Gate

Apply this skill automatically on every code, UI, firmware, tool, or release change.

## 1. StopWatch Change-to-Documentation Trigger Matrix

| What Changed | Required Updates (Same Commit Cycle) |
| :--- | :--- |
| **Display UI, LVGL dial, quick reference, or companion** (`display_view.cpp`, `quick-reference.html`, `companion/`) | 1. Use the app-specific gallery workflow in AGENTS.md and inspect `qa_screenshots/*.png`.<br>2. Update `README.md` preview captions, `04. Documentation/USER_MANUAL.md`, and `stopwatch-quick-reference/SKILL.md` / `stopwatch-device-bringup/SKILL.md`. |
| **Firmware, board adapter, or optional modules** (`02. Implementation/`, `platformio.ini`) | Update `README.md`, `02. Implementation/MODULES.md`, `03. Testing/TESTING.md`, and `04. Documentation/DEVELOPMENT.md`. |
| **CLI tools, branding, GitHub metadata, or governance** (`tools/`, `AGENTS.md`, `04. Documentation/`) | 1. Update `README.md`, `AGENTS.md`, `04. Documentation/STRUCTURE-POLICY.md`, `04. Documentation/HARDWARE-PLAYBOOK.md`, `04. Documentation/USER_MANUAL.md`, and keep `WRITING-GUIDE.md` / `VISUAL-GUIDE.md` / `GLOSSARY.md` (`TPL-012–014`) aligned.<br>2. When firmware profiles or `platformio.ini` flags change, update `tools/build_pages_hub.py` and `04. Documentation/firmware-selector.html` together.<br>3. Re-run `python tools/check_visuals.py --render-banner` if `tools/branding.json` (content/dial) changed, and run `python tools/project.py sync-github --dry-run` if `github` metadata changed (pass `--protect-main` on live sync to keep `main` protected). |
| **Any skill edit** | Keep `.agents/skills/<name>/SKILL.md` and `.github/skills/<name>/SKILL.md` **byte-for-byte identical** (`project.py check` and `test_hygiene.py` enforce parity). |
| **Git push / PR** | Follow Section 3 (Release-on-Merge & PR Hygiene Gate). |

## 2. Multi-Agent Tidy Handoff Checklist

Before finishing a session or handing off:
1. Delete any temporary scratch scripts, debug HTML, `.log`, `.bak`, raw `.rgb565` dumps, or ad-hoc PNGs — keep the root allowlist spotless (`04. Documentation/STRUCTURE-POLICY.md`).
2. Keep `CLAUDE.md`, `GEMINI.md`, and `.github/copilot-instructions.md` as thin pointers to `AGENTS.md`, and keep `project-status.json` current.
3. Run `python tools/project.py doctor`, `python tools/project.py check`, `python tools/check_documentation.py`, `python tools/check_documentation.py --advisory`, `python tools/security_audit.py`, `python tools/security_gate.py --profile stopwatch --offline --fail-on high`, and `python -B -m unittest discover -s "03. Testing/host"`.

## 3. Release-on-Merge & PR Hygiene Gate

Before pushing a work branch and opening a pull request:
1. Record your changes under `## [Unreleased]` in `CHANGELOG.md` (with `### Upgrade notes for derived projects` on the boilerplate).
2. **Never** manually bump version numbers in `tools/branding.json`, `README.md`, or `CHANGELOG.md` inside a PR, and **never** push Git tags or call `gh release create` — `verify.yml` runs `tools/auto_release.py guard` and rejects manual version edits in PRs.
3. After the PR merges into `main`, `.github/workflows/auto-release.yml` automatically bumps the version (1–4 PRs → patch, 5+ PRs → minor; major only via manual dispatch `bump: major`), opens & merges the release PR, tags `vX.Y.Z`, and dispatches `.github/workflows/release.yml` (verified tag → pinned `security-gate` → firmware packaging + budget check → SBOM + SLSA attestation + GitHub Release).

If the display, artwork or card changes, use [stopwatch-screen-map](../stopwatch-screen-map/SKILL.md) for callouts and [stopwatch-visual-audit](../stopwatch-visual-audit/SKILL.md) before handoff.

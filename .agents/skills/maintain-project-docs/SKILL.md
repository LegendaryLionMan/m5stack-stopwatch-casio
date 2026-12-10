---
name: maintain-project-docs
description: >-
  Enforce the StopWatch documentation sync gate (README.md, AGENTS.md,
  CHANGELOG.md, 04. Documentation/, header-banner.png, qa_screenshots/, and
  byte-identical .agents/skills/ & .github/skills/), multi-agent tidy handoff,
  and the SemVer Git tag + GitHub Release gate before pushing.
---

# Automatic Documentation Sync, Tidy Handoff & Release Gate

Apply this skill automatically on every code, UI, firmware, tool, or release change.

## 1. StopWatch Change-to-Documentation Trigger Matrix

| What Changed | Required Updates (Same Commit Cycle) |
| :--- | :--- |
| **Display UI, LVGL dial, quick reference, or companion** (`display_view.cpp`, `quick-reference.html`, `companion/`) | 1. Run `python tools/qa_capture.py` (using `--lvgl-dir` when CI/local LVGL captures are available) and visually inspect `qa_screenshots/*.png`.<br>2. Update `README.md` preview captions, `04. Documentation/USER_MANUAL.md`, and `stopwatch-quick-reference/SKILL.md` / `stopwatch-device-bringup/SKILL.md`. |
| **Firmware, board adapter, or optional modules** (`02. Implementation/`, `platformio.ini`) | Update `README.md`, `02. Implementation/MODULES.md`, `03. Testing/TESTING.md`, and `04. Documentation/DEVELOPMENT.md`. |
| **CLI tools, branding, GitHub metadata, or governance** (`tools/`, `AGENTS.md`, `04. Documentation/`) | 1. Update `README.md`, `AGENTS.md`, `04. Documentation/STRUCTURE-POLICY.md`, `04. Documentation/HARDWARE-PLAYBOOK.md`, and `04. Documentation/USER_MANUAL.md`.<br>2. Re-run `python tools/render_branding.py` if `tools/branding.json` (including optional `"dial_image"`) changed, and run `python tools/project.py sync-github --dry-run` if `github` metadata changed (pass `--protect-main` on live sync to keep `main` protected). |
| **Any skill edit** | Keep `.agents/skills/<name>/SKILL.md` and `.github/skills/<name>/SKILL.md` **byte-for-byte identical** (`project.py check` and `test_hygiene.py` enforce parity). |
| **Git push / release** | Follow Section 3 (SemVer Version Bump &amp; GitHub Release Gate). |

## 2. Multi-Agent Tidy Handoff Checklist

Before finishing a session or handing off:
1. Delete any temporary scratch scripts, debug HTML, `.log`, `.bak`, raw `.rgb565` dumps, or ad-hoc PNGs — keep the root allowlist spotless (`04. Documentation/STRUCTURE-POLICY.md`).
2. Keep `CLAUDE.md`, `GEMINI.md`, and `.github/copilot-instructions.md` as thin pointers to `AGENTS.md`, and keep `project-status.json` current.
3. Run `python tools/project.py doctor`, `python tools/project.py check`, `python tools/security_audit.py`, and `python -B -m unittest discover -s "03. Testing/host"`.

## 3. Mandatory SemVer Version Bump & GitHub Release Gate

Before pushing a release to `origin`:
1. Ask the user to confirm the SemVer bump (default `+1` patch, or `+1` minor/major for feature/breaking releases).
2. Sync the exact version atomically with `python tools/project.py bump X.Y.Z` (or manually across `tools/branding.json`, `04. Documentation/header-banner.png` via `python tools/render_branding.py`, and `README.md` badges/links), plus dated `## [vX.Y.Z] - YYYY-MM-DD` in `CHANGELOG.md` (including `### Upgrade notes for derived projects` on the boilerplate).
3. Verify `test_hygiene.py` (including version parity, pinned `platformio.ini` deps, CI `doctor --offline`, zero superseded legacy duplicate skills, and internal Markdown anchor checks) passes, run `python tools/project.py sync-github --protect-main --enable-discussions --enable-codeql` (and refresh `.tmp/social-preview.png` via `--social-preview` if needed), commit, push `main` + annotated tag `vX.Y.Z`, and publish via `gh release create vX.Y.Z` (`.github/workflows/release.yml` automatically attaches firmware `.bin` + `SHA256SUMS.txt` on `v*` tags).

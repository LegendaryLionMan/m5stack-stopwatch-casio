# Repository Structure & Multi-Agent Tidiness Policy

This policy keeps **M5Stack StopWatch** repositories organized when multiple humans, AI coding harnesses (Gemini/Antigravity, Claude Code, Codex, GitHub Copilot, OpenCode, Kilo Code), and CI runners collaborate over time.

---

## 1. Canonical Directory Ownership

```text
<repo-root>/
├── project-status.json                 # Active lifecycle stage (00-05) & current focus manifest
├── AGENTS.md                           # Single canonical agent guide & invariants
├── CLAUDE.md                           # Thin pointer -> AGENTS.md (Claude Code)
├── GEMINI.md                           # Thin pointer -> AGENTS.md (Gemini / Antigravity)
├── README.md                           # Project overview, build/test commands & stage map
├── CHANGELOG.md                        # Keep a Changelog (SemVer release history)
├── SECURITY.md                         # StopWatch threat model & secret-handling rules
├── LICENSE                             # Default MIT License (state & replace if another applies)
├── platformio.ini                      # Root PlatformIO environments (native & ESP32-S3 C152)
├── quick-reference.html                # Printable offline owner card
├── qa_screenshots/                     # 6-shot visual QA gallery (01..03 round 468x468 RGBA, 04..06 browser QA)
├── .editorconfig                       # Cross-OS encoding & indentation rules
├── .gitignore                          # Excludes .pio/, node_modules/, secrets, logs & .tmp/
├── .gitattributes                      # Line-ending rules for scripts & hooks
│
├── 00. Requirements/                   # REQUIREMENTS.md (product brief & stable requirement IDs)
├── 01. Planning/                       # PLAN.md, IDEAS.md & PROJECT-REVIEW.md
├── 02. Implementation/                 # README.md, MODULES.md & firmware/ (portable core + board adapters)
├── 03. Testing/                        # TESTING.md, BUG_REPORT.md, native/, host/ & companion/
├── 04. Documentation/                  # header-banner.png, USER_MANUAL.md, HARDWARE-PLAYBOOK.md, STACK-REFERENCE.md, BOILERPLATE-UPGRADES.md, PROJECTS.md, DEVELOPMENT.md, GIT-WORKFLOW.md, M5STACK-ECOSYSTEM.md, SKILLS.md, WRITING-GUIDE.md, VISUAL-GUIDE.md, GLOSSARY.md, firmware-selector.html, STRUCTURE-POLICY.md (plus optional project-owned GLOSSARY-LOCAL.md)
├── 05. Go-Live/                        # RELEASE.md (firmware packaging, SemVer & GitHub Release checklist)
│
├── companion/                          # Single-source HTML setup companion (Web Serial & hotspot AP)
├── tools/                              # project.py, check_documentation.py, boilerplate_upgrade.py, boilerplate-manifest.json, security_audit.py, security_gate.py, deps_check.py, auto_release.py, release.json, deps-policy.json, firmware_budget.py, render_branding.py, branding.json, qa_capture.py, bench_hw.py, build_pages_hub.py, release_package.py, flash_update.py, png_inspect.py, lvgl_replay.py, lvgl_sdl_flags.py, check_owner_card.py, embed_companion.py
├── .agents/skills/<name>/SKILL.md      # Agent skills (Antigravity / Codex / generic agents)
├── .github/
│   ├── copilot-instructions.md         # Thin pointer -> AGENTS.md (GitHub Copilot)
│   ├── skills/<name>/SKILL.md          # Byte-identical mirror of .agents/skills/
│   ├── workflows/                      # verify.yml, release.yml (v* firmware .bin packaging), pages.yml (Owner Hub)
│   ├── release.yml                     # Auto-categorized GitHub Release notes
│   ├── dependabot.yml                  # Weekly GitHub Actions & companion npm updates
│   ├── CONTRIBUTING.md                 # Contributor setup & PR workflow
│   ├── pull_request_template.md        # PR verification checklist
│   └── ISSUE_TEMPLATE/                 # Structured bug & feature templates
└── .githooks/                          # Local pre-push guard preventing direct pushes to main
```

---

## 2. Mandatory Organization Rules

1. **One Canonical Source of Truth Per Document Class**:
   - Update `README.md`, `AGENTS.md`, `CHANGELOG.md`, `00. Requirements/REQUIREMENTS.md`, `01. Planning/PLAN.md`, `03. Testing/TESTING.md`, and `03. Testing/BUG_REPORT.md` in place.
   - Keep `CLAUDE.md`, `GEMINI.md`, and `.github/copilot-instructions.md` as thin pointers to `AGENTS.md`. Never duplicate rule text there.
2. **Strict Repo-Root Allowlist (Enforced in Host Tests & CI)**:
   - Only approved project files and directories may live at the repository root (`03. Testing/host/test_hygiene.py` fails on unlisted root files).
3. **Ephemeral Scratch Goes Outside Tracked Folders**:
   - Place temporary scripts, raw `.rgb565` captures, ad-hoc PNG screenshots, debug dumps, or logs in the OS temp folder (`tempfile.gettempdir()`) or gitignored `.tmp/`. Delete scratch artifacts before handoff.
4. **Synced Skills Parity**:
   - Keep `.agents/skills/<name>/SKILL.md` and `.github/skills/<name>/SKILL.md` **byte-for-byte identical**. Checked automatically by `python tools/project.py check` and `03. Testing/host/test_hygiene.py`.
5. **Default License Transparency**:
   - This boilerplate ships with `LICENSE` set to MIT by default. When creating a new project from the boilerplate that uses third-party assets or a different license, explicitly state the license choice and replace `LICENSE` before distribution.
6. **Mandatory README Header Banner & QA Gallery**:
   - Every repository opens `README.md` with `04. Documentation/header-banner.png` (`2240×720`, rendered from `tools/branding.json` via `python tools/render_branding.py`) and maintains `qa_screenshots/01..06` via `python tools/qa_capture.py` (with `01..03` as `468×468` RGBA with transparent corners). Enforced by `project.py check` and `test_hygiene.py`.
7. **Clear Instructions, Accessible Visuals & Offline Selector (`TPL-012–014`)**:
   - Keep instructions concise, condition-first, and safety-labeled per [WRITING-GUIDE.md](WRITING-GUIDE.md), [VISUAL-GUIDE.md](VISUAL-GUIDE.md), and [GLOSSARY.md](GLOSSARY.md) (project-specific terms belong in optional `project_owned` `04. Documentation/GLOSSARY-LOCAL.md`).
   - Place the offline firmware chooser at `04. Documentation/firmware-selector.html` (`merge` tier in `tools/boilerplate-manifest.json`), keep all interactive HTML free of external CDNs, and run `python tools/check_documentation.py` (blocking) + `--advisory` (non-blocking).

---

## 3. Forbidden Antipatterns (Never Repeat These)

| ID | Antipattern | Why It Hurts | Required Practice |
| :--- | :--- | :--- | :--- |
| **AP1** | Multiple `PLAN-*.md` or `*-v2.md` files at root | Next session reads a stale plan and contradicts active decisions | Keep the single active plan in `01. Planning/PLAN.md` and ideas in `01. Planning/IDEAS.md` |
| **AP2** | `REPORT-*.md`, `NOTES-*.md`, or `HANDOFF-*.md` at root | Clutters root and diverges from the project log | Log defects and handoffs in `03. Testing/BUG_REPORT.md` and release notes in `CHANGELOG.md` |
| **AP3** | Ad-hoc `temp_*.py`, `debug_*.html`, `*.log`, `*.bak`, or `*.png` at root | Pollutes commits and breaks root hygiene checks | Use `tempfile.gettempdir()` or gitignored `.tmp/` and clean up before handoff |
| **AP4** | Orphan backup directories (`*-backup/`, `*-copy/`) | Bloat and duplicate symbol matches | Rely on Git work branches and tags — never copy folders inside the repo |
| **AP5** | Hardcoded personal or local paths (`C:\Users\<user>\...`, `C:\dev\...`) | Breaks on CI and other developers' machines | Resolve paths dynamically via `Path(__file__)`; checked by `tools/security_audit.py` |
| **AP6** | Divergent `.agents/skills/` vs `.github/skills/` | Different harnesses follow conflicting instructions | Edit both identically; verified by `project.py check` and `test_hygiene.py` |

## Visual sources

Shared tools own `tools/check_visuals.py` and `tools/screen-map.css`. Each app owns `tools/screen-map.json`, `tools/visual-lock.json` and the generated `screen-elements-map.png` in its documentation folder. Keep app-specific gallery and banner paths in project-status.json.

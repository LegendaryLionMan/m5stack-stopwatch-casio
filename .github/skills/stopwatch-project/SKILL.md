---
name: stopwatch-project
description: Kick off or debug an M5Stack StopWatch app, move it between lifecycle stages, record verification evidence, or prepare its firmware for GitHub and release.
---

# StopWatch project workflow

1. Run `python tools/project.py status` and `python tools/project.py doctor` at the repository root — both check online `origin/main`, upstream boilerplate releases, and GitHub `in-work` locks automatically. If behind `origin/main`, fetch and pull/rebase first; if a newer boilerplate release is reported, surface it before editing. Read [requirements](../../../00.%20Requirements/REQUIREMENTS.md) and the stage document shown by the command.
   - If the repository was just created via GitHub **Use this template**, initialize it in place with `python tools/project.py init "<Name>"` (or create a standalone checkout from this repo with `python tools/project.py new "<Name>" <dest>`). Both record `boilerplate` lineage in `project-status.json`, reset logs/changelog, set `.github/workflows/release.yml` to `--env m5stack-stopwatch`, customize `tools/branding.json` + `README.md`, and re-render `04. Documentation/header-banner.png` (opt-out with `--skip-banner`). Then run `python tools/project.py sync-github --protect-main --enable-discussions --enable-codeql` once the GitHub remote exists.
   - For a new product, record its target hardware, smallest testable user flow, peripherals, and what is still undecided. Default `LICENSE` is MIT; if the project uses another license, state it explicitly and replace `LICENSE` at creation.
   - Before changing files, start a work branch from the latest `origin/main`. Follow the [Git workflow](../../../04.%20Documentation/GIT-WORKFLOW.md) and [structure policy](../../../04.%20Documentation/STRUCTURE-POLICY.md) to keep the root spotless.
2. Use requirement IDs to connect planned work, code changes, and test evidence. Update [the plan](../../../01.%20Planning/PLAN.md) when a decision changes. Keep exploratory product ideas and criteria for promotion in `01. Planning/IDEAS.md` when used.
3. For firmware work, use [the board notes](../../../04.%20Documentation/DEVELOPMENT.md). Extend the platform adapter for hardware-specific behavior and keep domain logic runnable with injected time or data.
4. Run the matching native and firmware checks plus `python tools/security_audit.py`, `python tools/check_visuals.py --render-banner` (when banner metadata changes), and the app-specific gallery workflow in AGENTS.md. Use [the verification matrix](../../../03.%20Testing/TESTING.md) to capture host, compile, flashed-device, and user acceptance evidence. Reproduce peripheral, power, or transport behavior on the setup that will ship.
5. Update the stage and current focus in `project-status.json` when the work moves, and apply `maintain-project-docs` to sync `README.md`, `CHANGELOG.md`, banner/QA screenshots, and byte-identical skills (`.agents/skills/` ↔ `.github/skills/`). Use `boilerplate-upgrade` to check or apply upstream boilerplate updates. For GitHub and distribution, use [the release checklist](../../../05.%20Go-Live/RELEASE.md).

For debugging, open [the bug report](../../../03.%20Testing/BUG_REPORT.md) before reproducing a finding. Keep its case and active index in sync, and finish with evidence and the next actionable step.

If the display, artwork or card changes, use [stopwatch-screen-map](../stopwatch-screen-map/SKILL.md) for callouts and [stopwatch-visual-audit](../stopwatch-visual-audit/SKILL.md) before handoff.

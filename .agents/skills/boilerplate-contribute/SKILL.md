---
name: boilerplate-contribute
description: >-
  Contribute reusable hardware findings, LVGL/M5GFX optimizations, QA tools, CI
  fixes, or zero-fork ergonomics from a derived sibling StopWatch repository
  back upstream to LegendaryLionMan/legendarylionman-m5stack-stopwatch-boilerplate.
---

# Upstream Boilerplate Contribution Workflow (Sibling → Boilerplate)

Use this skill whenever a debugging session, feature pass, or CI run in a derived StopWatch app uncovers a reusable improvement that benefits **all** StopWatch projects — or exposes a friction point that tempted you to fork a `managed` boilerplate file.

---

## 1. Upstream Promotion Criteria

### Promote to `legendarylionman-m5stack-stopwatch-boilerplate`
- **C152 / C152-V11 Hardware & Power Invariants**: `M5IOE1`, `CO5300`, `M5PM1`, `CST820`, `BMI270`, `ES8311` + `AW8737A`, `RX8130`, `HWCDC` serial, or battery sleep/wake discoveries backed by hardware evidence.
- **LVGL 9.6 & M5GFX Rendering / QA Techniques**: PSRAM partial buffer sizing, even-coordinate invalidation, fixed-pool effects (`ui_fx`), deterministic `--ux-tour` frame replay, circular safe-area helpers, or menu text-fit cascades.
- **Tooling, CI & Governance Ergonomics**: Missing `project-status.json` hooks (such as `verification`, `quick_reference`, `companion_index`, `header_banner`, `qa_gallery_mode`, `extra_allowed_root_*`), `render_branding.py` / `qa_capture.py` / `bench_hw.py` fixes, Linguist `.gitattributes` rules, or private-repo CI guards.
- **Multi-LLM Coordination**: Improvements to `project.py lock` / `unlock` or `fleet` visibility.

### Keep Local to the Sibling App
- App-specific watch faces, games, audio codecs/streams, market/weather API parsers, and custom UI art/sprites (`02. Implementation/firmware/src/app|game|ui/`).
- App-specific domains in `tools/branding.json`, `qa_screenshots/`, `00. Requirements/`, or local `watch_config.h` secrets.
- Unverified theories without test or device evidence.

---

## 2. Sanitization & Evidence Gate

Before extracting anything upstream:
1. **Strip app-specific identifiers** — generalize examples to C152 / StopWatch patterns unless crediting a public sibling repo (`m5stack-stopwatch-*`).
2. **Verify zero secrets or personal paths** — run `python tools/security_audit.py` on the boilerplate checkout.
3. **Attach concrete evidence** — include one of:
   - Host unit tests (`python -B -m unittest discover -s "03. Testing/host"`),
   - Reproducible CI / `pio` / benchmark metrics (`tools/bench_hw.py`), or
   - Physical C152 hardware verification (date, firmware SHA, setup, observed result).

---

## 3. Safe Delivery to Protected `main`

Because `main` on `LegendaryLionMan/legendarylionman-m5stack-stopwatch-boilerplate` is branch-protected (`merge-ready` required):

1. Check online freshness and active locks before editing:
   ```powershell
   python tools/project.py status
   python tools/project.py lock --status
   ```
   (Pull/rebase first if `status` reports `HEAD` behind online `origin/main`, and run `python tools/project.py fleet --markdown` before cross-repo rollouts. Acquire a lock with `python tools/project.py lock --owner "<harness>" --note "learning: <topic>"` if editing the local boilerplate checkout, and `unlock` before handoff.)
2. **Preferred path (PR)**: In a branch from `origin/main` named `learn/<short-topic>`:
   - Apply the generalized code/playbook/skill change (mirroring `.agents/skills/` and `.github/skills/` identically).
   - Add host tests if changing `tools/` or hygiene rules.
   - Run `python tools/project.py doctor`, `python tools/project.py check`, `python tools/security_audit.py`, `python -B -m unittest discover -s "03. Testing/host"`, and `python tools/project.py check-generation` (after committing).
   - Open a PR via `gh pr create` targeting `main` and wait for green `merge-ready`.
3. **Lightweight path (when working inside a busy sibling repo)**: File an upstream issue using the `Boilerplate Learning Proposal` template (`gh issue create --repo LegendaryLionMan/legendarylionman-m5stack-stopwatch-boilerplate --label "enhancement" ...`) with exact file pointers and evidence so the next boilerplate release harvests it.

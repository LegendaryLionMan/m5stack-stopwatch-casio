---
name: boilerplate-upgrade
description: >-
  Check a project's recorded boilerplate version against the latest upstream
  release, review CHANGELOG upgrade notes, apply manifest-classified 3-way
  upgrades safely on a branch, adopt pre-boilerplate repositories, and update
  the public project registry.
---

# Boilerplate Lineage & Upgrade Workflow

Follow the cross-boilerplate contract in `04. Documentation/BOILERPLATE-UPGRADES.md`.

## 1. Answering "What is your boilerplate version vs latest?"

1. Running `python tools/project.py status` or `python tools/project.py doctor` at session start already checks both online `origin/main` and the latest upstream boilerplate release (plus open GitHub `in-work` issues). For an explicit version report, run `python tools/project.py version` (or `--json`), or `python tools/project.py fleet --markdown` across all public siblings (also run weekly via `.github/workflows/fleet-check.yml` in the boilerplate repository).
2. Report:
   - Recorded boilerplate repo (`m5stack-stopwatch-template` aliases normalize automatically, and multi-boilerplate list / Portuguese `repositorio`/`versao`/`revisao` lineage blocks are supported), version, commit revision, and `synced_at` date from `project-status.json` (`boilerplate` block).
   - Latest upstream boilerplate release tag and comparison status (`up-to-date`, `update-available`, `ahead`, `offline`, or `untracked`).
3. If `status == "untracked"` (a project created before lineage tracking), offer to record its baseline with:
   ```powershell
   python tools/project.py adopt --version <X.Y.Z>
   ```
   (If a list-shaped or Portuguese lineage block reports a non-standard hint, `adopt` normalizes only the StopWatch entry and preserves other boilerplate entries intact.)

## 2. Reviewing & Applying an Upstream Upgrade Safely

1. **Inspect release notes first**:
   ```powershell
   python tools/project.py upgrade --check
   ```
   Read every `### Upgrade notes for derived projects` subsection between the project's version and the target version.
2. **Preview classified changes** (requires a clean Git working tree):
   ```powershell
   python tools/project.py upgrade --plan
   ```
   Verify that `project_owned` files (`project-status.json`, `CHANGELOG.md`, `tools/branding.json`, `00. Requirements/`, `02. Implementation/firmware/`, `03. Testing/TESTING.md`, `03. Testing/BUG_REPORT.md`, `qa_screenshots/`, `04. Documentation/header-banner.png`) are listed as skipped.
3. **Apply on a new branch**:
   ```powershell
   python tools/project.py upgrade --apply
   ```
   (Upstream tags are fetched into `refs/boilerplate/tags/*`, so project tags such as `v1.0.0` never collide. Pass `--managed-only` to skip `merge` files like `README.md`, `AGENTS.md`, or `.github/workflows/verify.yml` and review them manually. Derived projects with custom firmware should declare `"verification"` and optional `"quick_reference"` in `project-status.json` instead of forking `tools/project.py`.)
4. **Resolve any 3-way conflicts**, re-read the upgrade notes for manual follow-ups (e.g., refreshing `header-banner.png` or `qa_screenshots/`), and verify:
   ```powershell
   python tools/project.py doctor
   python tools/project.py check
   python tools/security_audit.py
   python -B -m unittest discover -s "03. Testing/host"
   ```
5. **Commit, push the upgrade branch, and open a PR into `main`** until `merge-ready` is green.
6. **Public registry opt-in**: If the derived project is public and listed in the upstream `04. Documentation/PROJECTS.md`, update its `Last Synced` version in the registry. Never add private repositories without explicit owner opt-in.

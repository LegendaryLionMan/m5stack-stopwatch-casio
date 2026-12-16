---
name: security-and-deps
description: >-
  Run the blocking release Security Gate (credentials check, .gitignore completeness &
  tracked-ignored verification, C/SoftAP/companion checks, workflow hardening, and
  CycloneDX SBOM), inspect ESP32-S3 Flash/DRAM budgets, manage time-boxed
  .security-ignore.json waivers, and toggle opt-in dependency PRs.
---

# StopWatch Security Gate, Credentials/.gitignore Audit & Opt-In Dependencies

## 1. Local & Release Security Gate (`tools/security_gate.py`)

Runs offline during PR verification (`verify.yml`, `tools/project.py verify`) and in full as a **blocking job** in `.github/workflows/release.yml` (via `security-scan.yml`) before any ESP32-S3 firmware release is packaged or published:

```powershell
# Offline PR/pre-commit check (credentials + .gitignore + firmware/SoftAP static + workflows)
python tools/security_gate.py --profile stopwatch --offline --fail-on high

# Full report + CycloneDX 1.5 SBOM export (clean .tmp/ before commit)
python tools/security_gate.py --profile stopwatch --fail-on high --out .tmp/SECURITY-REPORT.md --sbom-out .tmp/sbom.cdx.json
```

What blocks at `high` / `critical` on every release:
1. **Credentials Check**: forbids `watch_config.h`, `secrets.h`, `secrets.*`, `.env`, `.env.*` (except `.env.example`/`.sample`/`.template`), `*.pem`, `*.key`, `*.p12`, `*.pfx`, `credentials*.json`, `*service-account*.json`, `.pypirc`, `.npmrc`, `id_rsa*`, `id_ed25519*`, private-key blocks, credentialed URIs, hardcoded secret/token literals, and `gitleaks` hits.
2. **`.gitignore` Completeness & Tracked-Ignored Verification**: checks `.gitignore` for `watch_config.h`, `secrets.h`, `.env*`, key/cert rules, `.pio/`, `*.bin`, `*.elf`, `*.uf2`, `node_modules/`, and checks `git ls-files -i -c --exclude-standard` for tracked ignored files.
3. **Firmware & Offline UI Checks**: flags unsafe C buffer calls (`strcpy`, `strcat`, `sprintf`, `gets`, `vsprintf`), unauthenticated `/api/` handlers missing `X-Setup-Key`, untrusted `deserializeJson` missing `NestingLimit`, unmasked `wifi_pass`, and external CDNs in `quick-reference.html` / `companion/index.html`.
4. **Companion & Workflow Audits**: `npm audit` on `03. Testing/companion/package-lock.json`, `pip-audit`, `zizmor`, and GitHub Actions hardening.

### Time-Boxed Waivers (`.security-ignore.json`)

Use `.security-ignore.json` only for reviewed non-credential exceptions with `reason` and ISO `expires_at` (`YYYY-MM-DD`); expired waivers fail the release gate (`expired_security_waiver`).

## 2. Opt-In Dependency Checks (`tools/deps_check.py`)

Automated dependency PRs are **OFF by default** (`"auto_pr": false` in `tools/deps-policy.json` and `open-pull-requests-limit: 0` in `.github/dependabot.yml`).

- Inspect offline: `python tools/deps_check.py --profile stopwatch --offline --markdown`
- Inspect live PlatformIO / npm / PyPI / license / cooldown status: `python tools/deps_check.py --profile stopwatch --markdown`
- Enable safe non-major PRs per repo via `tools/deps-policy.json` (`"auto_pr": true`), repo variable `DEPS_AUTO_PR=true`, or **Actions -> Dependency Check -> `open_pr: true`**.

## 3. Firmware Budget & GitHub Security Sync

```powershell
python tools/firmware_budget.py --summary
python tools/project.py sync-github --enable-discussions --enable-security --protect-main
```

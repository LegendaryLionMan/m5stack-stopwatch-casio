# Security Policy

## Reporting a Vulnerability

If you discover a security or privacy issue in **M5Stack StopWatch Boilerplate** or a project generated from it, please contact the maintainer directly rather than filing a public GitHub issue with secrets or exploit payloads.

## Threat Model

This repository builds **M5Stack StopWatch C152** ESP32-S3 firmware, native LVGL/SDL previews, an offline HTML quick-reference card (`quick-reference.html`), and an optional setup companion (`companion/index.html`) for Web Serial USB and watch hotspot (`http://192.168.4.1`) configuration.

| In scope | Out of scope |
| :--- | :--- |
| Wi-Fi SSID/password, API key, token, or private-key leakage in tracked files (`watch_config.h`, `*.local.h`, `*.local.json`, `.env*`, `*.key`, `*.pem`) | Physical extraction from an unlocked device in possession of an attacker |
| Hardcoded personal filesystem or local checkout paths (`C:\Users\<user>`, `/Users/<user>`, `/home/<user>`, `C:\dev\...`) | Third-party browser extensions |
| Ephemeral hotspot setup-key handling (session keys live in memory only; never persisted in `localStorage`/`sessionStorage` or Git) | Public Internet hosting (hotspot runs locally on `192.168.4.1`) |
| Zero external CDN, tracker, or network requests from `quick-reference.html` and `companion/index.html` | Compromised host OS or malicious USB hardware |

## Secret-Handling & Companion Rules

1. **Keep local credentials out of Git.** Place Wi-Fi or product secrets in ignored files (`watch_config.h`, `*.local.h`, `*.local.json`, `.env`) and commit only blank or synthetic `.env.example` templates.
2. **Protect setup companion integrity.** `companion/index.html` enforces a strict `Content-Security-Policy` (`default-src 'none'; connect-src 'self'`), clears stale readings and disables saving immediately when a setup key is rejected or a link drops, and never persists hotspot keys to browser storage.
3. **Verify before every commit.** Run the automated secret & path hygiene scanner:

```powershell
python tools/security_audit.py
```

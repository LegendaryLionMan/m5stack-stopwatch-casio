#!/usr/bin/env python3
"""tools/security_gate.py — Blocking release security, credentials, .gitignore & SBOM gate.

Shared by both ``legendarylionman-webapp-boilerplate`` and
``legendarylionman-m5stack-stopwatch-boilerplate``.

Checks run locally (``--offline``) on every PR/pre-commit and in full (including online
dependency audits, optional ``bandit`` / ``gitleaks`` / ``zizmor`` when installed, and
CycloneDX 1.5 SBOM emission) on every release via ``.github/workflows/security-scan.yml``.
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import uuid
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import security_audit  # noqa: E402

REPO_ROOT = TOOLS_DIR.parent

SEVERITIES = ("critical", "high", "medium", "low")
SEVERITY_RANK = {name: idx for idx, name in enumerate(SEVERITIES)}

SKIP_DIRS = {
    ".git", ".pio", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".venv", "venv", "node_modules", "qa_screenshots", ".meta", ".tmp", "dist", "build",
}
TEXT_SKIP_EXTS = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".bmp", ".svg",
    ".mp3", ".wav", ".flac", ".ogg", ".mp4", ".mov", ".webm",
    ".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3",
    ".pyc", ".pyo", ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".bin", ".elf", ".uf2", ".zip", ".gz", ".tar", ".pdf",
}

FORBIDDEN_SECRET_EXACT = {
    ".env",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "secrets.json",
    "secrets.yaml",
    "secrets.yml",
    "secrets.h",
    "watch_config.h",
    ".pypirc",
    ".npmrc",
    "token.json",
}
FORBIDDEN_SECRET_GLOBS = (
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.kdbx",
    "id_rsa.*",
    "id_ed25519.*",
    "credentials.*.json",
    "*service-account*.json",
)
ALLOWED_ENV_EXAMPLES = {".env.example", ".env.sample", ".env.template"}

COMMON_REQUIRED_IGNORES = (
    (".env", ".env"),
    (".env.*", ".env.local"),
    ("*.pem", "cert.pem"),
    ("*.key", "private.key"),
    ("*.p12", "keystore.p12"),
    ("*.pfx", "cert.pfx"),
    ("credentials*.json", "credentials.json"),
    ("*service-account*.json", "gcp-service-account.json"),
    ("secrets.json", "secrets.json"),
    (".pypirc", ".pypirc"),
    (".npmrc", ".npmrc"),
    ("id_rsa", "id_rsa"),
    ("id_ed25519", "id_ed25519"),
)
COMMON_RUNTIME_GITIGNORE = (
    (".tmp/", ".tmp/scratch.txt"),
    ("__pycache__/", "__pycache__/mod.pyc"),
    ("*.log", "app.log"),
    (".venv/", ".venv/pyvenv.cfg"),
)
WEBAPP_REQUIRED_IGNORES: tuple[tuple[str, str], ...] = ()
WEBAPP_RUNTIME_GITIGNORE = (
    ("dist/", "dist/bundle.html"),
    ("*.db", "local.db"),
    ("*.sqlite", "local.sqlite"),
    ("*.sqlite3", "local.sqlite3"),
    (".meta/", ".meta/cache.json"),
    ("node_modules/", "node_modules/pkg/index.js"),
)
STOPWATCH_REQUIRED_IGNORES = (
    ("watch_config.h", "02. Implementation/firmware/include/watch_config.h"),
    ("secrets.h", "secrets.h"),
)
STOPWATCH_RUNTIME_GITIGNORE = (
    (".pio/", ".pio/build/env/firmware.bin"),
    ("*.bin", "firmware.bin"),
    ("*.elf", "firmware.elf"),
    ("*.uf2", "firmware.uf2"),
    ("node_modules/", "node_modules/pkg/index.js"),
)

SUSPICIOUS_UNIGNORED_GLOBS = (
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx",
    "*.sqlite", "*.sqlite3", "*.bak", "*.orig", "*.swp",
)

CREDENTIAL_ASSIGN_RE = re.compile(
    r"""(?ix)
    \b(RELEASE_TOKEN|GH_TOKEN|GITHUB_TOKEN|API_KEY|SECRET_KEY|AWS_SECRET_ACCESS_KEY|
       MINIMAX_API_KEY|PASSWORD|PASSWD|PRIVATE_KEY)\b
    \s*[:=]\s*
    (["'])([^"'\r\n]{10,})\2
    """
)
HTTP_CRED_URI_RE = re.compile(r"https?://[A-Za-z0-9._-]+:[^@\s\"'<>]{4,}@[A-Za-z0-9._-]+")
UNSAFE_C_RE = re.compile(r"\b(strcpy|strcat|sprintf|gets|vsprintf)\s*\(")
UNSAFE_JS_SINK_RE = re.compile(r"\bdocument\.write\s*\(")
DYNAMIC_INNERHTML_RE = re.compile(r"\.innerHTML\s*[+]?=\s*[^\"'`\n;]*`[^`]*\$\{")
EXTERNAL_URL_ATTR_RE = re.compile(r"""<(?:script|link)\b[^>]*(?:src|href)\s*=\s*["']https?://""", re.IGNORECASE)
LOCALHOST_ALLOW_RE = re.compile(r"https?://(?:127\.0\.0\.1|localhost)")
ZERO_BIND_RE = re.compile(r"""(?:host\s*=\s*|\(\s*|bind\s*\(\s*\(\s*)["']0\.0\.0\.0["']""")
UNTRUSTED_GHA_EXPR_RE = re.compile(
    r"\$\{\{\s*(?:github\.event\.(?:issue|pull_request|comment|discussion|head_commit)\."
    r"(?:title|body|message|name)|github\.head_ref)\s*\}\}"
)
PLACEHOLDER_VALUES = {
    "changeme", "change-me", "placeholder", "example", "your-token",
    "your_token", "your-api-key", "your_api_key", "dummy", "redacted",
}


def _today_utc() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


def _is_git_repo(root: Path) -> bool:
    return (root / ".git").exists()


def _git_lines(root: Path, *args: str) -> tuple[int, list[str]]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        return proc.returncode, [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        return 1, []


def _tracked_files(root: Path) -> list[Path]:
    if _is_git_repo(root):
        rc, lines = _git_lines(root, "ls-files")
        if rc == 0 and lines:
            return [root / rel for rel in lines if (root / rel).is_file()]
    files: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        files.append(path)
    return files


def _is_forbidden_secret_filename(rel_posix: str) -> bool:
    name = Path(rel_posix).name
    lower = name.lower()
    if lower in ALLOWED_ENV_EXAMPLES:
        return False
    if lower in FORBIDDEN_SECRET_EXACT:
        return True
    return any(fnmatch.fnmatchcase(lower, pat) for pat in FORBIDDEN_SECRET_GLOBS)


def _is_test_or_tool_scanner(rel_posix: str) -> bool:
    if rel_posix in {"tools/security_audit.py", "tools/security_gate.py"}:
        return True
    parts = Path(rel_posix).parts
    return any(p in {"tests", "03. Testing"} for p in parts)


def _is_placeholder(val: str) -> bool:
    low = val.strip().lower()
    if low in PLACEHOLDER_VALUES:
        return True
    if low.startswith(("<", "${", "{{", "demo", "test", "example", "fake", "sample")):
        return True
    if re.fullmatch(r"\$[A-Za-z_][A-Za-z0-9_]*", val.strip()):
        return True
    if len(set(low)) <= 2:
        return True
    return False


def _make_finding(
    rule: str,
    severity: str,
    path: str,
    message: str,
    *,
    line: int | None = None,
    remediation: str = "",
) -> dict[str, Any]:
    loc = f"{path}:{line}" if line else path
    return {
        "id": f"{rule}:{loc}",
        "rule": rule,
        "severity": severity,
        "path": path,
        "line": line,
        "message": message,
        "remediation": remediation,
    }


def _check_security_audit(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for item in security_audit.scan_repo(root):
        rule = str(item.get("rule", "security_audit"))
        path = str(item.get("file", ""))
        line = int(item["line"]) if item.get("line") is not None else None
        if rule in {"api_key_or_token", "private_key_block", "credentialed_db_uri", "tracked_local_secret_file"}:
            sev = "critical"
            rem = "Remove secret/key immediately, rotate the exposed credential, and ignore its filename in .gitignore."
        else:
            sev = "high"
            rem = "Replace hardcoded user home path with Path(__file__), Path.home(), or tempfile.gettempdir()."
        findings.append(_make_finding(
            f"audit.{rule}",
            sev,
            path,
            f"security_audit flagged {rule} (matched value redacted).",
            line=line,
            remediation=rem,
        ))
    return findings


def _check_credentials(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for path in _tracked_files(root):
        try:
            rel = path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            continue
        if _is_forbidden_secret_filename(rel):
            findings.append(_make_finding(
                "credentials.forbidden_file",
                "critical",
                rel,
                f"Tracked credential/secret file `{rel}` must never be committed.",
                remediation=f"Remove `{rel}` with `git rm --cached`, rotate any secret inside it, and keep it in `.gitignore`.",
            ))
            continue
        if _is_test_or_tool_scanner(rel) or path.suffix.lower() in TEXT_SKIP_EXTS:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            m_uri = HTTP_CRED_URI_RE.search(line)
            if m_uri:
                findings.append(_make_finding(
                    "credentials.http_basic_auth_uri",
                    "critical",
                    rel,
                    "Inline HTTP URL contains embedded credentials ([redacted]).",
                    line=lineno,
                    remediation="Move credentials to environment variables or secrets store.",
                ))
            m_assign = CREDENTIAL_ASSIGN_RE.search(line)
            if m_assign:
                if not _is_placeholder(m_assign.group(3)):
                    findings.append(_make_finding(
                        "credentials.hardcoded_assignment",
                        "critical",
                        rel,
                        "Potential hardcoded credential assignment detected ([redacted]).",
                        line=lineno,
                        remediation="Load credential at runtime from env/NVS/vault instead of committing a literal value.",
                    ))
    if shutil.which("gitleaks"):
        try:
            proc = subprocess.run(
                ["gitleaks", "detect", "--source", str(root), "--no-git", "--redact", "--report-format", "json", "--report-path", "-"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
            if proc.returncode == 1 and proc.stdout.strip().startswith("["):
                for leak in json.loads(proc.stdout):
                    findings.append(_make_finding(
                        "credentials.gitleaks",
                        "critical",
                        str(leak.get("File", "")),
                        "gitleaks detected a potential credential ([redacted]).",
                        line=int(leak["StartLine"]) if leak.get("StartLine") else None,
                        remediation="Remove and rotate the exposed credential.",
                    ))
        except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
            pass
    return findings


def _pattern_covered_offline(lines: list[str], pattern: str, sample: str) -> bool:
    norm_target = pattern.strip().lstrip("/").rstrip("/")
    sample_name = Path(sample).name
    for raw in lines:
        entry = raw.strip()
        if not entry or entry.startswith("#") or entry.startswith("!"):
            continue
        norm_entry = entry.lstrip("/").rstrip("/")
        if norm_entry == norm_target:
            return True
        if fnmatch.fnmatchcase(sample, norm_entry) or fnmatch.fnmatchcase(sample_name, norm_entry):
            return True
        if norm_target.endswith("/") and (norm_entry == norm_target or fnmatch.fnmatchcase(sample.split("/")[0], norm_entry)):
            return True
    return False


def _is_git_ignored(root: Path, lines: list[str], pattern: str, sample: str) -> bool:
    if _is_git_repo(root):
        try:
            proc = subprocess.run(
                ["git", "-C", str(root), "check-ignore", "--no-index", "-q", sample],
                capture_output=True,
                timeout=10,
            )
            if proc.returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
    return _pattern_covered_offline(lines, pattern, sample)


def _check_gitignore(root: Path, profile: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    gi_path = root / ".gitignore"
    summary: dict[str, Any] = {
        "exists": gi_path.is_file(),
        "missing_secret_patterns": [],
        "missing_runtime_patterns": [],
        "tracked_ignored_files": [],
    }
    if not gi_path.is_file():
        findings.append(_make_finding(
            "gitignore.missing_file",
            "high",
            ".gitignore",
            "Repository root is missing `.gitignore`.",
            remediation="Add a root `.gitignore` covering secrets, build outputs, and runtime logs.",
        ))
        return findings, summary

    lines = gi_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    mandatory_ignore_rules = COMMON_REQUIRED_IGNORES + (WEBAPP_REQUIRED_IGNORES if profile == "webapp" else STOPWATCH_REQUIRED_IGNORES)
    runtime_reqs = COMMON_RUNTIME_GITIGNORE + (WEBAPP_RUNTIME_GITIGNORE if profile == "webapp" else STOPWATCH_RUNTIME_GITIGNORE)

    for pat, sample in mandatory_ignore_rules:
        if not _is_git_ignored(root, lines, pat, sample):
            summary["missing_secret_patterns"].append(pat)
            findings.append(_make_finding(
                "gitignore.missing_secret_pattern",
                "high",
                ".gitignore",
                f"`.gitignore` does not ignore mandatory rule `{pat}` (probe `{sample}`).",
                remediation=f"Add `{pat}` to `.gitignore` before releasing.",
            ))

    for pat, sample in runtime_reqs:
        if not _is_git_ignored(root, lines, pat, sample):
            summary["missing_runtime_patterns"].append(pat)
            findings.append(_make_finding(
                "gitignore.missing_runtime_pattern",
                "medium",
                ".gitignore",
                f"`.gitignore` does not ignore local build/runtime pattern `{pat}` (probe `{sample}`).",
                remediation=f"Add `{pat}` to `.gitignore`.",
            ))

    if _is_git_repo(root):
        rc, tracked_ignored = _git_lines(root, "ls-files", "-i", "-c", "--exclude-standard")
        if rc == 0:
            summary["tracked_ignored_files"] = tracked_ignored
            for rel in tracked_ignored:
                sev = "critical" if _is_forbidden_secret_filename(rel) else "high"
                findings.append(_make_finding(
                    "gitignore.tracked_ignored_file",
                    sev,
                    rel,
                    f"Tracked file `{rel}` matches `.gitignore` (`git ls-files -i -c --exclude-standard`).",
                    remediation=f"Untrack `{rel}` with `git rm --cached \"{rel}\"` (or explicitly unignore in `.gitignore` if intentional).",
                ))

        rc_u, untracked = _git_lines(root, "ls-files", "--others", "--exclude-standard")
        if rc_u == 0:
            for rel in untracked:
                name_low = Path(rel).name.lower()
                if any(fnmatch.fnmatchcase(name_low, g) for g in SUSPICIOUS_UNIGNORED_GLOBS):
                    if name_low in ALLOWED_ENV_EXAMPLES:
                        continue
                    findings.append(_make_finding(
                        "gitignore.unignored_local_artifact",
                        "medium",
                        rel,
                        f"Untracked local/sensitive file `{rel}` is not covered by `.gitignore`.",
                        remediation=f"Delete `{rel}` or add a matching rule to `.gitignore`.",
                    ))
    return findings, summary


def _check_dependency_vulns(root: Path, offline: bool) -> list[dict[str, Any]]:
    if offline:
        return []
    findings: list[dict[str, Any]] = []
    if (root / "pyproject.toml").is_file() and shutil.which("pip-audit"):
        try:
            proc = subprocess.run(
                ["pip-audit", "-f", "json", "--progress-spinner", "off"],
                cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
            )
            if proc.stdout.strip().startswith(("{", "[")):
                data = json.loads(proc.stdout)
                deps = data.get("dependencies", data) if isinstance(data, dict) else data
                for dep in deps or []:
                    for vuln in dep.get("vulns") or []:
                        findings.append(_make_finding(
                            "deps.pip_audit",
                            "high",
                            "pyproject.toml",
                            f"{dep.get('name')}=={dep.get('version')} vulnerable ({vuln.get('id')}): {vuln.get('description', '')[:120]}",
                            remediation=f"Upgrade {dep.get('name')} to fixed version: {', '.join(vuln.get('fix_versions') or ['latest'])}.",
                        ))
        except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
            pass

    for lock in root.rglob("package-lock.json"):
        if any(part in SKIP_DIRS for part in lock.parts):
            continue
        if not shutil.which("npm"):
            break
        try:
            proc = subprocess.run(
                ["npm", "--prefix", str(lock.parent), "audit", "--json"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
            )
            if proc.stdout.strip().startswith("{"):
                data = json.loads(proc.stdout)
                vulns = data.get("vulnerabilities") or {}
                rel_lock = lock.relative_to(root).as_posix()
                for pkg, info in vulns.items():
                    sev_raw = str(info.get("severity", "moderate")).lower()
                    sev = "critical" if sev_raw == "critical" else ("high" if sev_raw == "high" else ("medium" if sev_raw == "moderate" else "low"))
                    findings.append(_make_finding(
                        "deps.npm_audit",
                        sev,
                        rel_lock,
                        f"npm package `{pkg}` has {sev_raw} vulnerability.",
                        remediation=f"Run `npm --prefix \"{lock.parent.relative_to(root).as_posix()}\" audit fix` or upgrade `{pkg}`.",
                    ))
        except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
            pass
    return findings


def _check_python_ast(path: Path, rel: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    try:
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=rel)
    except (OSError, SyntaxError, UnicodeDecodeError):
        return findings
    lines = src.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            line_text = lines[node.lineno - 1] if 0 < node.lineno <= len(lines) else ""
            if "# nosec" in line_text:
                continue
            fn_name = ""
            if isinstance(node.func, ast.Name):
                fn_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                fn_name = node.func.attr
            if fn_name in {"eval", "exec"}:
                findings.append(_make_finding(
                    f"static.python.{fn_name}",
                    "high",
                    rel,
                    f"Avoid `{fn_name}(...)` on code paths.",
                    line=node.lineno,
                    remediation="Use safe explicit parsing or dispatch tables instead.",
                ))
            elif fn_name == "loads" and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "pickle":
                findings.append(_make_finding(
                    "static.python.pickle_loads",
                    "high",
                    rel,
                    "`pickle.loads` can execute arbitrary code on untrusted input.",
                    line=node.lineno,
                    remediation="Use `json.loads` instead.",
                ))
            for kw in node.keywords:
                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    findings.append(_make_finding(
                        "static.python.shell_true",
                        "high",
                        rel,
                        "`subprocess(..., shell=True)` widens command-injection surface.",
                        line=node.lineno,
                        remediation="Pass an argument list without `shell=True`.",
                    ))
    for lineno, line in enumerate(lines, start=1):
        if ZERO_BIND_RE.search(line):
            findings.append(_make_finding(
                "static.python.zero_bind",
                "high",
                rel,
                "Binding local dev server to `0.0.0.0` exposes it on all interfaces.",
                line=lineno,
                remediation="Bind strictly to `127.0.0.1`.",
            ))
    return findings


def _check_static_webapp(root: Path, offline: bool) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for base_name in ("src", "tools"):
        base = root / base_name
        if not base.is_dir():
            continue
        for py_file in sorted(base.rglob("*.py")):
            rel = py_file.relative_to(root).as_posix()
            if rel in {"tools/security_audit.py", "tools/security_gate.py"}:
                continue
            findings.extend(_check_python_ast(py_file, rel))

    site_dir = root / "site"
    if site_dir.is_dir():
        for js_file in sorted(site_dir.rglob("*.js")):
            rel = js_file.relative_to(root).as_posix()
            for lineno, line in enumerate(js_file.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
                if UNSAFE_JS_SINK_RE.search(line):
                    findings.append(_make_finding(
                        "static.js.document_write",
                        "medium",
                        rel,
                        "`document.write(...)` is unsafe DOM injection.",
                        line=lineno,
                        remediation="Use `textContent` or `createElement`.",
                    ))
                if DYNAMIC_INNERHTML_RE.search(line):
                    findings.append(_make_finding(
                        "static.js.template_innerhtml",
                        "medium",
                        rel,
                        "Template-interpolated `.innerHTML` assignment should be reviewed for XSS escaping.",
                        line=lineno,
                        remediation="Prefer DOM nodes + `textContent` or explicit HTML escaping.",
                    ))

    dist_dir = root / "dist"
    if dist_dir.is_dir():
        for bundle in sorted(dist_dir.glob("*.html")):
            rel = bundle.relative_to(root).as_posix()
            for lineno, line in enumerate(bundle.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
                if EXTERNAL_URL_ATTR_RE.search(line) and not LOCALHOST_ALLOW_RE.search(line):
                    findings.append(_make_finding(
                        "static.bundle.external_asset",
                        "high",
                        rel,
                        "Standalone offline HTML bundle contains external `src`/`href` attribute.",
                        line=lineno,
                        remediation="Ensure zero-CDN offline bundling.",
                    ))
                    break

    if not offline and shutil.which("bandit"):
        targets = [d for d in ("src", "tools") if (root / d).is_dir()]
        if targets:
            try:
                proc = subprocess.run(
                    ["bandit", "-r", *targets, "-ll", "-f", "json", "--quiet"],
                    cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                )
                if proc.stdout.strip().startswith("{"):
                    data = json.loads(proc.stdout)
                    for issue in data.get("results") or []:
                        sev_raw = str(issue.get("issue_severity", "MEDIUM")).lower()
                        sev = "high" if sev_raw == "high" else ("medium" if sev_raw == "medium" else "low")
                        findings.append(_make_finding(
                            f"static.bandit.{issue.get('test_id', 'B000')}",
                            sev,
                            str(issue.get("filename", "")).replace("\\", "/"),
                            str(issue.get("issue_text", "")),
                            line=int(issue["line_number"]) if issue.get("line_number") else None,
                            remediation="Fix the flagged Python security pattern or document why it is safe.",
                        ))
            except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
                pass
    return findings


def _check_static_stopwatch(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    fw_src = root / "02. Implementation" / "firmware" / "src"
    if fw_src.is_dir():
        for ext in ("*.c", "*.cpp", "*.h", "*.hpp"):
            for src_file in sorted(fw_src.rglob(ext)):
                rel = src_file.relative_to(root).as_posix()
                text = src_file.read_text(encoding="utf-8", errors="ignore")
                for lineno, line in enumerate(text.splitlines(), start=1):
                    m = UNSAFE_C_RE.search(line)
                    if m:
                        findings.append(_make_finding(
                            "static.c.unsafe_string_fn",
                            "high",
                            rel,
                            f"Unsafe C buffer call `{m.group(1)}()` found.",
                            line=lineno,
                            remediation="Use bounded `snprintf` / `strlcpy` / `strlcat` instead.",
                        ))
                if "/api/" in text and ("httpd_" in text or "server.on(" in text or "WebServer" in text):
                    if "X-Setup-Key" not in text and "Authorization" not in text:
                        findings.append(_make_finding(
                            "static.stopwatch.unauthenticated_api",
                            "high",
                            rel,
                            "On-watch `/api/` handler without `X-Setup-Key` / `Authorization` header verification.",
                            remediation="Enforce `X-Setup-Key` on mutating `/api/` endpoints.",
                        ))
                    if "deserializeJson" in text and "NestingLimit" not in text:
                        findings.append(_make_finding(
                            "static.stopwatch.json_nesting_limit",
                            "high",
                            rel,
                            "`deserializeJson` on untrusted AP input should specify `DeserializationOption::NestingLimit(...)`.",
                            remediation="Pass `DeserializationOption::NestingLimit(2)` (or similar small bound).",
                        ))
                    if re.search(r'"wifi_pass"\s*,', text) and "REDACTED" not in text.upper() and "MASK" not in text.upper():
                        findings.append(_make_finding(
                            "static.stopwatch.plaintext_wifi_pass_response",
                            "high",
                            rel,
                            "HTTP response may serialize `wifi_pass` without masking.",
                            remediation="Return `" + "****" + "` or a boolean configured flag instead of the stored Wi-Fi passphrase.",
                        ))

    for html_rel in ("quick-reference.html", "companion/index.html"):
        html_path = root / html_rel
        if html_path.is_file():
            for lineno, line in enumerate(html_path.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
                if re.search(r"""<(?:script|link)\b[^>]*(?:src|href)\s*=\s*["']https?://""", line, re.IGNORECASE):
                    findings.append(_make_finding(
                        "static.stopwatch.external_cdn_in_offline_ui",
                        "high",
                        html_rel,
                        "Offline card/companion HTML loads an external script or stylesheet.",
                        line=lineno,
                        remediation="Keep `quick-reference.html` and `companion/index.html` 100% self-contained without CDNs.",
                    ))
    return findings


def _check_workflows(root: Path, offline: bool) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    wf_dir = root / ".github" / "workflows"
    if not wf_dir.is_dir():
        return findings
    for wf in sorted(wf_dir.glob("*.y*ml")):
        rel = wf.relative_to(root).as_posix()
        text = wf.read_text(encoding="utf-8", errors="ignore")
        if "permissions:" not in text:
            findings.append(_make_finding(
                "workflows.missing_permissions",
                "medium",
                rel,
                "Workflow is missing explicit top-level `permissions:` block.",
                remediation="Set minimal explicit `permissions:` (e.g. `contents: read`).",
            ))
        if "pull_request_target:" in text and "github.event.pull_request.head.sha" in text:
            findings.append(_make_finding(
                "workflows.pwn_request",
                "critical",
                rel,
                "`pull_request_target` checks out untrusted PR head SHA.",
                remediation="Use `pull_request` instead or never check out PR head code under privileged triggers.",
            ))
        for lineno, line in enumerate(text.splitlines(), start=1):
            if UNTRUSTED_GHA_EXPR_RE.search(line) and "env:" not in line:
                findings.append(_make_finding(
                    "workflows.script_injection",
                    "high",
                    rel,
                    "Untrusted GitHub event expression interpolated directly; bind via `env:` instead.",
                    line=lineno,
                    remediation="Pass event strings through an `env:` variable before reading in `run:`.",
                ))

    if not offline and shutil.which("zizmor"):
        try:
            proc = subprocess.run(
                ["zizmor", "--format", "json", str(wf_dir)],
                cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
            if proc.stdout.strip().startswith("["):
                zizmor_non_blocking = {"unpinned-uses", "artipacked", "excessive-permissions", "cache-poisoning"}
                zizmor_blocking = {"template-injection", "dangerous-triggers", "impostor-commit", "github-env"}
                for item in json.loads(proc.stdout):
                    ident = str(item.get("ident", "finding"))
                    det = item.get("determinations") or {}
                    sev_raw = str(det.get("severity") or "medium").lower()
                    sev = sev_raw if sev_raw in SEVERITIES else "medium"
                    if ident in zizmor_non_blocking:
                        sev = "medium"
                    elif ident in zizmor_blocking and SEVERITY_RANK[sev] > SEVERITY_RANK["high"]:
                        sev = "high"
                    findings.append(_make_finding(
                        f"workflows.zizmor.{ident}",
                        sev,
                        ".github/workflows",
                        str(item.get("desc") or ident or "zizmor finding"),
                        remediation="Review workflow hardening recommendation from zizmor.",
                    ))
        except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
            pass
    return findings


def _load_waivers(root: Path, today: dt.date) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    waiver_file = root / ".security-ignore.json"
    if not waiver_file.is_file():
        return [], []
    errors: list[dict[str, Any]] = []
    active: list[dict[str, Any]] = []
    try:
        raw = json.loads(waiver_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(_make_finding(
            "waiver.invalid_json",
            "high",
            ".security-ignore.json",
            f"Invalid `.security-ignore.json`: {exc}",
            remediation="Provide a valid JSON array of time-boxed waiver objects.",
        ))
        return active, errors
    if not isinstance(raw, list):
        errors.append(_make_finding(
            "waiver.invalid_shape",
            "high",
            ".security-ignore.json",
            "`.security-ignore.json` must be a JSON list of waiver objects.",
            remediation="Wrap waivers in a JSON array.",
        ))
        return active, errors
    for idx, entry in enumerate(raw):
        if not isinstance(entry, dict) or not entry.get("expires_at") or not entry.get("reason"):
            errors.append(_make_finding(
                "waiver.missing_fields",
                "high",
                ".security-ignore.json",
                f"Waiver #{idx + 1} must specify `reason` and `expires_at` (`YYYY-MM-DD`).",
                remediation="Add `reason` and `expires_at` to every waiver entry.",
            ))
            continue
        try:
            exp = dt.date.fromisoformat(str(entry["expires_at"]))
        except ValueError:
            errors.append(_make_finding(
                "waiver.bad_date",
                "high",
                ".security-ignore.json",
                f"Waiver #{idx + 1} has invalid `expires_at` `{entry.get('expires_at')}`.",
                remediation="Use ISO date `YYYY-MM-DD`.",
            ))
            continue
        if exp < today:
            errors.append(_make_finding(
                "expired_security_waiver",
                "high",
                ".security-ignore.json",
                f"Security waiver expired on {exp.isoformat()}: {entry.get('id') or entry.get('rule') or entry.get('path')}",
                remediation="Fix the underlying issue or renew the waiver with an updated `expires_at` and justification.",
            ))
            continue
        active.append(entry)
    return active, errors


def _matches_waiver(finding: dict[str, Any], waiver: dict[str, Any]) -> bool:
    if waiver.get("id") and waiver["id"] != finding["id"]:
        return False
    if waiver.get("rule") and waiver["rule"] != finding["rule"]:
        return False
    if waiver.get("path") and not fnmatch.fnmatchcase(finding["path"], waiver["path"]):
        return False
    return bool(waiver.get("id") or waiver.get("rule") or waiver.get("path"))


def _resolve_sbom_version(root: Path, status: dict[str, Any], release_version: str | None = None) -> str:
    if release_version and release_version.strip():
        return release_version.strip().lstrip("v")
    branding_path = root / "tools" / "branding.json"
    if branding_path.is_file():
        try:
            branding = json.loads(branding_path.read_text(encoding="utf-8"))
            ver = str(branding.get("version") or "").strip().lstrip("v")
            if ver:
                return ver
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    ver = str(status.get("version") or "").strip().lstrip("v")
    return ver or "0.0.0"


def _resolve_git_commit(root: Path, commit: str | None = None) -> str:
    if commit and commit.strip():
        return commit.strip()
    if (root / ".git").exists():
        try:
            return subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=root, text=True, stderr=subprocess.DEVNULL
            ).strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return ""


def validate_cyclonedx_sbom(sbom: dict[str, Any], *, expected_version: str | None = None) -> list[str]:
    errors: list[str] = []
    if sbom.get("bomFormat") != "CycloneDX":
        errors.append("bomFormat must be 'CycloneDX'")
    if sbom.get("specVersion") != "1.5":
        errors.append("specVersion must be '1.5'")
    serial = str(sbom.get("serialNumber") or "")
    if not serial.startswith("urn:uuid:"):
        errors.append("serialNumber must be urn:uuid:...")
    comp = (sbom.get("metadata") or {}).get("component") or {}
    ver = str(comp.get("version") or "")
    if not ver or ver == "0.0.0":
        errors.append(f"metadata.component.version must be real release version, got {ver!r}")
    if expected_version and ver != expected_version.lstrip("v"):
        errors.append(f"SBOM version {ver!r} does not match expected {expected_version.lstrip('v')!r}")
    if not isinstance(sbom.get("components"), list) or not sbom["components"]:
        errors.append("SBOM components list must be non-empty")
    return errors


def generate_sbom(
    root: Path,
    profile: str,
    *,
    release_version: str | None = None,
    commit_sha: str | None = None,
) -> dict[str, Any]:
    """Generate a deterministic CycloneDX 1.5 JSON SBOM for WebApp or StopWatch repositories."""
    root = Path(root).resolve()
    status_path = root / "project-status.json"
    status = json.loads(status_path.read_text(encoding="utf-8")) if status_path.is_file() else {}
    app_name = str(status.get("slug") or status.get("name") or root.name)
    app_version = _resolve_sbom_version(root, status, release_version=release_version)
    resolved_sha = _resolve_git_commit(root, commit=commit_sha)

    components: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def add_comp(
        name: str,
        version: str,
        ecosystem: str,
        purl: str | None = None,
        *,
        scope: str = "required",
        layer: str = "runtime",
    ) -> None:
        key = (ecosystem, name, version)
        if key in seen:
            return
        seen.add(key)
        comp: dict[str, Any] = {
            "type": "library",
            "name": name,
            "version": version or "unpinned",
            "scope": scope,
            "properties": [
                {"name": "stopwatch:ecosystem", "value": ecosystem},
                {"name": "stopwatch:layer", "value": layer},
            ],
        }
        if purl:
            comp["purl"] = purl
        components.append(comp)

    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        proj = data.get("project") or {}
        for spec in list(proj.get("dependencies") or []):
            m = re.match(r"^([A-Za-z0-9_.-]+)\s*(.*)$", str(spec).strip())
            if m:
                pkg, ver = m.group(1), m.group(2).strip() or "unspecified"
                add_comp(pkg, ver, "pypi", f"pkg:pypi/{pkg.lower()}", scope="required", layer="app")
        for group_name, group_deps in (proj.get("optional-dependencies") or {}).items():
            for spec in (group_deps or []):
                m = re.match(r"^([A-Za-z0-9_.-]+)\s*(.*)$", str(spec).strip())
                if m:
                    pkg, ver = m.group(1), m.group(2).strip() or "unspecified"
                    layer = "dev-ci" if group_name in {"dev", "test", "qa"} else "optional"
                    scope = "excluded" if layer == "dev-ci" else "optional"
                    add_comp(pkg, ver, "pypi", f"pkg:pypi/{pkg.lower()}", scope=scope, layer=layer)

    pio_ini = root / "platformio.ini"
    if pio_ini.is_file():
        dep_re = re.compile(r"^\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\s*@\s*([^\s;#]+)", re.MULTILINE)
        for m in dep_re.finditer(pio_ini.read_text(encoding="utf-8", errors="ignore")):
            pkg, ver = m.group(1), m.group(2)
            add_comp(pkg, ver, "platformio", f"pkg:platformio/{pkg.lower()}@{ver}", scope="required", layer="firmware")

    for pkg_json in sorted(root.rglob("package.json")):
        if any(part in SKIP_DIRS for part in pkg_json.parts):
            continue
        rel_pos = pkg_json.relative_to(root).as_posix()
        is_test_pkg = rel_pos.startswith("03. Testing/")
        try:
            pdata = json.loads(pkg_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for section in ("dependencies", "devDependencies"):
            layer = "dev-ci" if (is_test_pkg or section == "devDependencies") else "app"
            scope = "excluded" if layer == "dev-ci" else "required"
            for name, ver in (pdata.get(section) or {}).items():
                add_comp(name, str(ver), "npm", f"pkg:npm/{name.replace('@', '%40')}@{str(ver).lstrip('^~')}", scope=scope, layer=layer)

    wf_dir = root / ".github" / "workflows"
    if wf_dir.is_dir():
        uses_re = re.compile(r"uses:\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?)@([^\s#]+)")
        for wf in sorted(wf_dir.glob("*.y*ml")):
            for m in uses_re.finditer(wf.read_text(encoding="utf-8", errors="ignore")):
                action, ref = m.group(1), m.group(2)
                add_comp(action, ref, "github-actions", f"pkg:github/{action}@{ref}", scope="excluded", layer="dev-ci")

    serial_seed = f"{app_name}:{profile}:{app_version}:{resolved_sha}"
    comp_props = [{"name": "stopwatch:profile", "value": profile}]
    if resolved_sha:
        comp_props.append({"name": "stopwatch:commit_sha", "value": resolved_sha})
    if release_version:
        comp_props.append({"name": "stopwatch:release_tag", "value": release_version})

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, serial_seed)}",
        "version": 1,
        "metadata": {
            "timestamp": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "component": {
                "type": "application",
                "name": app_name,
                "version": app_version,
                "properties": comp_props,
            },
        },
        "components": components,
    }


def run_security_gate(
    root: Path = REPO_ROOT,
    *,
    profile: str = "webapp",
    fail_on: str = "high",
    offline: bool = False,
    today: dt.date | None = None,
) -> dict[str, Any]:
    root = Path(root).resolve()
    now_day = today or _today_utc()
    all_findings: list[dict[str, Any]] = []

    all_findings.extend(_check_security_audit(root))
    all_findings.extend(_check_credentials(root))
    gi_findings, gi_summary = _check_gitignore(root, profile)
    all_findings.extend(gi_findings)
    all_findings.extend(_check_dependency_vulns(root, offline=offline))
    if profile == "webapp":
        all_findings.extend(_check_static_webapp(root, offline=offline))
    else:
        all_findings.extend(_check_static_stopwatch(root))
    all_findings.extend(_check_workflows(root, offline=offline))

    waivers, waiver_errors = _load_waivers(root, now_day)
    all_findings.extend(waiver_errors)

    active_findings: list[dict[str, Any]] = []
    waived_findings: list[dict[str, Any]] = []
    for item in all_findings:
        matched = next((w for w in waivers if _matches_waiver(item, w)), None)
        if matched and not item["rule"].startswith(("expired_", "waiver.")):
            waived_findings.append({**item, "waiver_reason": matched["reason"], "expires_at": matched["expires_at"]})
        else:
            active_findings.append(item)

    counts = {sev: sum(1 for f in active_findings if f["severity"] == sev) for sev in SEVERITIES}
    threshold = SEVERITY_RANK[fail_on]
    blocking = [f for f in active_findings if SEVERITY_RANK[f["severity"]] <= threshold]
    return {
        "profile": profile,
        "fail_on": fail_on,
        "offline": offline,
        "passed": len(blocking) == 0,
        "counts": counts,
        "blocking_count": len(blocking),
        "waived_count": len(waived_findings),
        "gitignore": gi_summary,
        "findings": active_findings,
        "waived": waived_findings,
    }


def format_markdown_report(result: dict[str, Any]) -> str:
    c = result["counts"]
    status = "PASSED" if result["passed"] else "FAILED"
    gi = result["gitignore"]
    lines = [
        f"# Security Gate Report ({status})",
        "",
        f"- **Profile**: `{result['profile']}` | **Fail threshold**: `{result['fail_on']}+` | **Mode**: `{'offline' if result['offline'] else 'online'}`",
        f"- **Unwaived findings**: Critical `{c['critical']}` · High `{c['high']}` · Medium `{c['medium']}` · Low `{c['low']}` (Waived: `{result['waived_count']}`)",
        f"- **Credentials check**: `{'PASSED' if not any(f['rule'].startswith('credentials.') or f['rule'].startswith('audit.api_') or f['rule'].startswith('audit.private_') or f['rule'].startswith('audit.credentialed_') for f in result['findings']) else 'FAILED'}`",
        f"- **`.gitignore` completeness & tracked-ignored verification**: `{'PASSED' if gi['exists'] and not gi['missing_secret_patterns'] and not gi['tracked_ignored_files'] else 'ATTENTION REQUIRED'}`",
    ]
    if gi["missing_secret_patterns"]:
        lines.append(f"  - Missing secret `.gitignore` patterns: {', '.join(f'`{p}`' for p in gi['missing_secret_patterns'])}")
    if gi["missing_runtime_patterns"]:
        lines.append(f"  - Missing runtime `.gitignore` patterns: {', '.join(f'`{p}`' for p in gi['missing_runtime_patterns'])}")
    if gi["tracked_ignored_files"]:
        lines.append(f"  - Tracked files matching `.gitignore`: {', '.join(f'`{p}`' for p in gi['tracked_ignored_files'])}")
    lines.append("")

    if result["findings"]:
        lines.extend([
            "## Findings",
            "",
            "| Severity | Rule | Location | Message | Remediation |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ])
        for f in sorted(result["findings"], key=lambda x: SEVERITY_RANK[x["severity"]]):
            loc = f"`{f['path']}:{f['line']}`" if f.get("line") else f"`{f['path']}`"
            lines.append(
                f"| **{f['severity'].upper()}** | `{f['rule']}` | {loc} | {f['message'].replace('|', '/')} | {f.get('remediation', '').replace('|', '/')} |"
            )
    else:
        lines.append("No active security findings.")

    if result["waived"]:
        lines.extend(["", "## Waived Findings (`.security-ignore.json`)", ""])
        for w in result["waived"]:
            lines.append(f"- `{w['id']}` (expires `{w['expires_at']}`): {w['waiver_reason']}")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Release blocking security, credentials & .gitignore gate")
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--profile", choices=("webapp", "stopwatch"), default="webapp")
    parser.add_argument("--fail-on", choices=SEVERITIES, default="high")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--out", type=Path, default=None, help="Write Markdown report to file")
    parser.add_argument("--json-out", type=Path, default=None, help="Write JSON report to file")
    parser.add_argument("--sbom-out", type=Path, default=None, help="Write CycloneDX 1.5 SBOM JSON")
    parser.add_argument("--release-version", default=None, help="Optional release tag/version for SBOM metadata")
    parser.add_argument("--commit", default=None, help="Optional commit SHA for SBOM metadata")
    args = parser.parse_args(argv)

    result = run_security_gate(args.root, profile=args.profile, fail_on=args.fail_on, offline=args.offline)
    md = format_markdown_report(result)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8", newline="\n")
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    if args.sbom_out:
        sbom = generate_sbom(
            args.root.resolve(),
            args.profile,
            release_version=args.release_version,
            commit_sha=args.commit,
        )
        sbom_errors = validate_cyclonedx_sbom(sbom, expected_version=args.release_version)
        if sbom_errors:
            print("SBOM VALIDATION FAILED: " + "; ".join(sbom_errors), file=sys.stderr)
            return 1
        args.sbom_out.parent.mkdir(parents=True, exist_ok=True)
        args.sbom_out.write_text(json.dumps(sbom, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    print(
        f"SECURITY GATE {'PASSED' if result['passed'] else 'FAILED'} "
        f"[{args.profile}]: critical={result['counts']['critical']} high={result['counts']['high']} "
        f"medium={result['counts']['medium']} low={result['counts']['low']} waived={result['waived_count']}"
    )
    if not result["passed"]:
        for f in result["findings"]:
            if SEVERITY_RANK[f["severity"]] <= SEVERITY_RANK[args.fail_on]:
                loc = f"{f['path']}:{f['line']}" if f.get("line") else f["path"]
                print(f"  [{f['severity'].upper()}] {f['rule']} ({loc})")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

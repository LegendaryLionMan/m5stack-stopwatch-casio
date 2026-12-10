"""tools/security_audit.py — Portable secret, private-key & hardcoded user-path scanner."""
from __future__ import annotations

import argparse
import fnmatch
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SKIP_DIRS = {
    ".git",
    ".pio",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "venv",
    "node_modules",
    ".tmp",
    "artifacts",
}
SKIP_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".ico",
    ".bmp",
    ".rgb565",
    ".bin",
    ".elf",
    ".pdf",
    ".pyc",
    ".woff",
    ".woff2",
}

ALLOWED_PLACEHOLDER_USERS = {
    "<user>",
    "<username>",
    "user",
    "username",
    "yourname",
    "your-user",
    "alice",
    "bob",
    "runner",
    "vscode",
    "codespace",
    "developer",
    "...",
}

AUDIT_CONTENT_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "api_key_or_token",
        re.compile(
            r"\b(?:sk-[A-Za-z0-9_-]{20,}|sk-or-[A-Za-z0-9_-]{20,}|sk-proj-[A-Za-z0-9_-]{20,}|"
            r"ghp_[A-Za-z0-9_]{20,}|gho_[A-Za-z0-9_]{20,}|ghu_[A-Za-z0-9_]{20,}|"
            r"ghs_[A-Za-z0-9_]{20,}|ghr_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
            r"AIzaSy[A-Za-z0-9_-]{20,}|xai-[A-Za-z0-9_-]{20,}|"
            r"AKIA[A-Z0-9]{16}|ASIA[A-Z0-9]{16})\b"
        ),
    ),
    (
        "private_key_block",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"),
    ),
    (
        "credentialed_db_uri",
        re.compile(r"(?:postgres|postgresql|mongodb|redis|mysql)://[^\"'\s]+:[^@\s]+@"),
    ),
]

USER_PATH_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("hardcoded_windows_user_path", re.compile(r"[A-Za-z]:\\Users\\([^\\\s\"'`<>)\]]+)", re.IGNORECASE)),
    ("hardcoded_macos_user_path", re.compile(r"(?<![A-Za-z0-9_])/Users/([^/\s\"'`<>)\]]+)")),
    ("hardcoded_linux_user_path", re.compile(r"(?<![A-Za-z0-9_])/home/([^/\s\"'`<>)\]]+)")),
    ("hardcoded_windows_dev_path", re.compile(r"[A-Za-z]:\\dev\\([^\s\"'`<>)\]]+)", re.IGNORECASE)),
]

FORBIDDEN_CONFIG_GLOBS = (
    "watch_config.h",
    ".env",
    ".env.*",
    "*.local.h",
    "*.local.json",
    "*.pem",
    "*.key",
)


def _is_forbidden_config_file(rel: Path) -> bool:
    name = rel.name
    if name == ".env.example":
        return False
    return any(fnmatch.fnmatch(name, pattern) for pattern in FORBIDDEN_CONFIG_GLOBS)


def _candidate_files(root: Path) -> list[Path]:
    """Use ``git ls-files`` when inside a git repo, plus fallback walk for pre-init repos."""
    git_dir = root / ".git"
    if git_dir.exists():
        try:
            proc = subprocess.run(
                ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
                capture_output=True,
                text=True,
                timeout=15,
                check=True,
            )
            files = [root / line for line in proc.stdout.splitlines() if line.strip()]
            if files:
                return files
        except Exception:
            pass
    return [p for p in root.rglob("*") if p.is_file()]


def scan_repo(root: Path = REPO_ROOT) -> list[dict[str, object]]:
    """Return findings for secrets, private keys, forbidden config files, or hardcoded paths."""
    root = Path(root).resolve()
    findings: list[dict[str, object]] = []
    self_path = Path(__file__).resolve()

    for path in _candidate_files(root):
        if not path.is_file():
            continue
        try:
            rel = path.resolve().relative_to(root)
        except ValueError:
            continue
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if _is_forbidden_config_file(rel):
            findings.append({
                "file": rel.as_posix(),
                "line": 1,
                "rule": "tracked_local_secret_file",
                "snippet": rel.name,
            })
            continue
        if path.suffix.lower() in SKIP_EXTENSIONS:
            continue
        if path.resolve() == self_path or rel.as_posix() == "tools/security_audit.py":
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        for lineno, line in enumerate(text.splitlines(), start=1):
            for rule, pat in AUDIT_CONTENT_RULES:
                match = pat.search(line)
                if match:
                    findings.append({
                        "file": rel.as_posix(),
                        "line": lineno,
                        "rule": rule,
                        "snippet": "[redacted]",
                    })
            for rule, pat in USER_PATH_PATTERNS:
                for match in pat.finditer(line):
                    segment = match.group(1).strip().strip(".,;:")
                    if rule == "hardcoded_windows_dev_path":
                        # Allow pure ellipsis placeholders like `C:\dev\...` in docs; match any real folder name.
                        rest = match.group(1).strip()
                        if rest.startswith("...") or rest.startswith("<"):
                            continue
                    elif segment.lower() in ALLOWED_PLACEHOLDER_USERS or segment.startswith("<"):
                        continue
                    findings.append({
                        "file": rel.as_posix(),
                        "line": lineno,
                        "rule": rule,
                        "snippet": match.group(0)[:48],
                    })
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Secret, private-key & hardcoded-path scanner")
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(argv)

    findings = scan_repo(args.root)
    if findings:
        print(f"SECURITY AUDIT FAILED ({len(findings)} finding(s)):")
        for f in findings:
            print(f"  [{f['rule']}] {f['file']}:{f['line']} -> {f['snippet']}")
        return 1

    print("SECURITY AUDIT PASSED: 0 secrets, private keys, or hardcoded user paths found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""tools/deps_check.py — Opt-in dependency health, license & cooldown checker.

Shared by both ``legendarylionman-webapp-boilerplate`` and
``legendarylionman-m5stack-stopwatch-boilerplate``.

Reads project-owned ``tools/deps-policy.json`` (defaulting ``"auto_pr": false`` so dormant
projects never receive automated version-PR noise unless explicitly opted in).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent

DEFAULT_POLICY: dict[str, Any] = {
    "schema_version": 1,
    "auto_pr": False,
    "cooldown_days": 5,
    "schedule": "weekly",
    "disallowed_licenses": ["GPL-3.0-only", "AGPL-3.0-only", "SSPL-1.0"],
    "ignore_packages": [],
}

_SEMVER_PREFIX_RE = re.compile(r"v?(\d+)\.(\d+)(?:\.(\d+))?")
_PY_SPEC_RE = re.compile(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]+\])?\s*(.*)$")
_PIO_DEP_RE = re.compile(r"^(\s*)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\s*@\s*([^\s;#]+)(.*)$", re.MULTILINE)
_PIO_CLI_RE = re.compile(r"(platformio==)(\d+\.\d+\.\d+)")
_ACTION_RE = re.compile(r"uses:\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?)@([^\s#]+)")


def load_policy(root: Path = REPO_ROOT) -> dict[str, Any]:
    path = Path(root) / "tools" / "deps-policy.json"
    policy = dict(DEFAULT_POLICY)
    if not path.is_file():
        return policy
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("tools/deps-policy.json must be a JSON object.")
    policy.update(loaded)
    if not isinstance(policy.get("auto_pr"), bool):
        raise ValueError("tools/deps-policy.json `auto_pr` must be boolean.")
    if int(policy.get("cooldown_days", 0)) < 0:
        raise ValueError("tools/deps-policy.json `cooldown_days` must be >= 0.")
    return policy


def should_open_pr(policy: dict[str, Any], *, input_open_pr: bool = False, env: dict[str, str] | None = None) -> bool:
    environ = os.environ if env is None else env
    if input_open_pr or str(environ.get("INPUT_OPEN_PR", "")).lower() == "true":
        return True
    if str(environ.get("VARS_DEPS_AUTO_PR", "")).lower() == "true":
        return True
    return bool(policy.get("auto_pr", False))


def _is_prerelease(version: str | None) -> bool:
    if not version:
        return False
    text = str(version).strip()
    if re.search(r"-(?:alpha|beta|rc|dev|pre)", text, re.IGNORECASE):
        return True
    if re.search(r"\d+(?:a|b|rc|dev)\d*$", text, re.IGNORECASE):
        return True
    return False


def _parse_ver_tuple(text: str) -> tuple[int, int, int] | None:
    m = _SEMVER_PREFIX_RE.search(str(text).strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def classify_bump(current: str, latest: str | None) -> str:
    if not latest:
        return "unknown"
    cur_t = _parse_ver_tuple(current)
    lat_t = _parse_ver_tuple(latest)
    if cur_t is None or lat_t is None:
        return "unknown"
    if lat_t <= cur_t:
        return "up-to-date"
    if lat_t[0] > cur_t[0]:
        return "major"
    if lat_t[1] > cur_t[1]:
        return "minor"
    return "patch"


def parse_dependencies(root: Path, profile: str) -> list[dict[str, Any]]:
    deps: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def add(ecosystem: str, name: str, spec: str, source: str) -> None:
        key = (ecosystem, name, source)
        if key in seen:
            return
        seen.add(key)
        deps.append({"ecosystem": ecosystem, "name": name, "spec": spec, "source": source})

    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        proj = data.get("project") or {}
        raw_specs = list(proj.get("dependencies") or [])
        for grp in (proj.get("optional-dependencies") or {}).values():
            raw_specs.extend(grp or [])
        for raw in raw_specs:
            m = _PY_SPEC_RE.match(str(raw).strip())
            if m:
                add("pypi", m.group(1), m.group(2).strip() or "*", "pyproject.toml")

    pio_ini = root / "platformio.ini"
    if profile == "stopwatch" or pio_ini.is_file():
        if pio_ini.is_file():
            for m in _PIO_DEP_RE.finditer(pio_ini.read_text(encoding="utf-8", errors="ignore")):
                add("platformio", m.group(2), m.group(3), "platformio.ini")

    for pkg_json in sorted(root.rglob("package.json")):
        if any(p in {".git", ".pio", "node_modules", ".tmp", ".venv", "venv"} for p in pkg_json.parts):
            continue
        rel = pkg_json.relative_to(root).as_posix()
        try:
            pdata = json.loads(pkg_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for sec in ("dependencies", "devDependencies"):
            for name, ver in (pdata.get(sec) or {}).items():
                add("npm", name, str(ver), rel)

    wf_dir = root / ".github" / "workflows"
    if wf_dir.is_dir():
        for wf in sorted(wf_dir.glob("*.y*ml")):
            rel = wf.relative_to(root).as_posix()
            text = wf.read_text(encoding="utf-8", errors="ignore")
            for m in _PIO_CLI_RE.finditer(text):
                add("pypi", "platformio", f"=={m.group(2)}", rel)
            for m in _ACTION_RE.finditer(text):
                add("github-actions", m.group(1), m.group(2), rel)
    return deps


def _fetch_json(url: str) -> dict[str, Any] | None:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "legendarylionman-deps-check/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:  # nosec B310: fixed HTTPS registry URLs only
            return json.loads(resp.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, ValueError, json.JSONDecodeError):
        return None


def _age_days(iso_ts: str | None, today: dt.date) -> int | None:
    if not iso_ts:
        return None
    try:
        day = dt.date.fromisoformat(str(iso_ts)[:10])
        return (today - day).days
    except ValueError:
        return None


def _lookup_latest(dep: dict[str, Any], today: dt.date) -> dict[str, Any]:
    eco, name = dep["ecosystem"], dep["name"]
    if eco == "pypi":
        data = _fetch_json(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json")
        if data and isinstance(data.get("info"), dict):
            info = data["info"]
            latest = info.get("version")
            files = (data.get("releases") or {}).get(latest or "", [])
            ts = files[0].get("upload_time_iso_8601") if files else None
            lic = info.get("license_expression") or info.get("license") or ""
            lic_lines = str(lic).splitlines()
            lic_summary = lic_lines[0][:60] if lic_lines else ""
            return {"latest": latest, "age_days": _age_days(ts, today), "license": lic_summary}
    elif eco == "npm":
        data = _fetch_json(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='')}")
        if data:
            latest = (data.get("dist-tags") or {}).get("latest")
            ts = (data.get("time") or {}).get(latest or "")
            lic = data.get("license") or ""
            return {"latest": latest, "age_days": _age_days(ts, today), "license": str(lic)[:60]}
    elif eco == "platformio" and "/" in name:
        owner, pkg = name.split("/", 1)
        data = _fetch_json(f"https://api.registry.platformio.org/v3/packages/platformio/library/{urllib.parse.quote(owner)}/{urllib.parse.quote(pkg)}")
        if data:
            ver_obj = data.get("version") or {}
            latest = ver_obj.get("name")
            ts = ver_obj.get("released")
            lic = data.get("license") or ""
            return {"latest": latest, "age_days": _age_days(ts, today), "license": str(lic)[:60]}
    return {"latest": None, "age_days": None, "license": ""}


def evaluate_dependencies(
    root: Path = REPO_ROOT,
    *,
    profile: str = "webapp",
    offline: bool = False,
    today: dt.date | None = None,
    lookup_fn: Any = None,
) -> dict[str, Any]:
    root = Path(root).resolve()
    now_day = today or dt.datetime.now(dt.timezone.utc).date()
    policy = load_policy(root)
    disallowed = {s.lower() for s in (policy.get("disallowed_licenses") or [])}
    ignored = {s.lower() for s in (policy.get("ignore_packages") or [])}
    cooldown = int(policy.get("cooldown_days", 5))
    fetcher = lookup_fn or _lookup_latest

    items: list[dict[str, Any]] = []
    license_violations: list[dict[str, Any]] = []
    safe_candidates: list[dict[str, Any]] = []

    for dep in parse_dependencies(root, profile):
        meta = {"latest": None, "age_days": None, "license": ""} if offline else fetcher(dep, now_day)
        latest = meta.get("latest")
        bump = "offline" if offline else ("prerelease" if _is_prerelease(latest) else classify_bump(dep["spec"], latest))
        lic = str(meta.get("license") or "")
        lic_ok = not (lic and lic.lower() in disallowed)
        age = meta.get("age_days")
        cooldown_ok = (age is not None) and (age >= cooldown)
        is_ignored = dep["name"].lower() in ignored
        supported_edit_ecosystem = (
            (dep["ecosystem"] == "platformio" and dep["source"] == "platformio.ini")
            or (dep["ecosystem"] == "pypi" and dep["name"] == "platformio" and dep["source"].startswith(".github/workflows/"))
        )
        safe_update = (
            not offline
            and not is_ignored
            and lic_ok
            and cooldown_ok
            and bump in {"patch", "minor"}
            and supported_edit_ecosystem
        )
        row = {
            **dep,
            "latest": meta.get("latest"),
            "bump": bump,
            "age_days": age,
            "cooldown_ok": cooldown_ok,
            "license": lic,
            "license_ok": lic_ok,
            "ignored": is_ignored,
            "safe_update": safe_update,
        }
        items.append(row)
        if not lic_ok:
            license_violations.append(row)
        if safe_update:
            safe_candidates.append(row)

    return {
        "profile": profile,
        "offline": offline,
        "policy": policy,
        "auto_pr_enabled": should_open_pr(policy),
        "dependencies": items,
        "updates_available": sum(1 for i in items if i["bump"] in {"major", "minor", "patch"}),
        "safe_candidates": safe_candidates,
        "license_violations": license_violations,
    }


def apply_safe_updates(root: Path, report: dict[str, Any]) -> list[str]:
    """Apply safe minor/patch updates that passed cooldown; returns changed relative paths."""
    root = Path(root).resolve()
    changed: list[str] = []
    candidates = {(c["ecosystem"], c["name"], c["source"]): c["latest"] for c in report.get("safe_candidates", []) if c.get("latest")}
    if not candidates:
        return changed

    pio_ini = root / "platformio.ini"
    if pio_ini.is_file():
        text = pio_ini.read_text(encoding="utf-8")

        def repl_pio(m: re.Match[str]) -> str:
            new_ver = candidates.get(("platformio", m.group(2), "platformio.ini"))
            if not new_ver or m.group(3) == new_ver:
                return m.group(0)
            return f"{m.group(1)}{m.group(2)} @ {new_ver}{m.group(4)}"

        updated = _PIO_DEP_RE.sub(repl_pio, text)
        if updated != text:
            pio_ini.write_text(updated, encoding="utf-8", newline="\n")
            changed.append("platformio.ini")

    wf_dir = root / ".github" / "workflows"
    if wf_dir.is_dir():
        for wf in sorted(wf_dir.glob("*.y*ml")):
            rel = wf.relative_to(root).as_posix()
            new_pio = candidates.get(("pypi", "platformio", rel))
            if not new_pio:
                continue
            text = wf.read_text(encoding="utf-8")
            updated = _PIO_CLI_RE.sub(lambda m: f"{m.group(1)}{new_pio}", text)
            if updated != text:
                wf.write_text(updated, encoding="utf-8", newline="\n")
                changed.append(rel)
    return changed


def format_markdown(report: dict[str, Any]) -> str:
    policy = report["policy"]
    lines = [
        f"# Dependency Health Report (`{report['profile']}`)",
        "",
        f"- **Automated PR mode (`auto_pr`)**: `{'enabled (opt-in)' if report['auto_pr_enabled'] else 'disabled (report-only default)'}`",
        f"- **Cooldown**: `{policy['cooldown_days']}` day(s) | **Tracked items**: `{len(report['dependencies'])}` | **Updates available**: `{report['updates_available']}` | **Safe update candidates**: `{len(report['safe_candidates'])}`",
        "",
        "| Ecosystem | Package | Current Spec | Latest | Bump | Age (d) | License | Source |",
        "| :--- | :--- | :--- | :--- | :--- | :---: | :--- | :--- |",
    ]
    for d in report["dependencies"]:
        latest = d["latest"] or ("-" if report["offline"] else "unknown")
        age = str(d["age_days"]) if d["age_days"] is not None else "-"
        lic = d["license"] or "-"
        if not d["license_ok"]:
            lic = f"**BLOCKED ({lic})**"
        lines.append(
            f"| `{d['ecosystem']}` | `{d['name']}` | `{d['spec']}` | `{latest}` | `{d['bump']}` | {age} | {lic.replace('|', '/')} | `{d['source']}` |"
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Opt-in dependency health & license policy checker")
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--profile", choices=("webapp", "stopwatch"), default="webapp")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--markdown", action="store_true")
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--check-policy", action="store_true")
    parser.add_argument("--should-open-pr", action="store_true")
    parser.add_argument("--apply-safe-updates", action="store_true")
    args = parser.parse_args(argv)

    policy = load_policy(args.root)
    if args.check_policy and not args.markdown and not args.should_open_pr and not args.json_out:
        print(f"Policy OK (auto_pr={policy['auto_pr']}, cooldown_days={policy['cooldown_days']})")
        return 0
    if args.should_open_pr:
        print("true" if should_open_pr(policy) else "false")
        return 0

    report = evaluate_dependencies(args.root, profile=args.profile, offline=args.offline)
    if args.apply_safe_updates:
        changed = apply_safe_updates(args.root, report)
        report["applied_files"] = changed
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    if args.markdown:
        print(format_markdown(report))
    else:
        print(
            f"DEPS CHECK [{args.profile}]: items={len(report['dependencies'])} "
            f"updates={report['updates_available']} safe={len(report['safe_candidates'])} "
            f"license_violations={len(report['license_violations'])} auto_pr={report['auto_pr_enabled']}"
        )
    return 1 if report["license_violations"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

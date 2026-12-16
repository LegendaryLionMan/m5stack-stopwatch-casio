"""tools/boilerplate_upgrade.py — Boilerplate lineage, version check & 3-way upgrade engine."""
from __future__ import annotations

from datetime import date
import fnmatch
import json
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any

DEFAULT_REPO = "LegendaryLionMan/legendarylionman-m5stack-stopwatch-boilerplate"
LEGACY_REPO_ALIASES = {
    "LegendaryLionMan/m5stack-stopwatch-template": DEFAULT_REPO,
}
MANIFEST_PATH = "tools/boilerplate-manifest.json"
STATUS_FILE = "project-status.json"
BRANDING_FILE = "tools/branding.json"
REMOTE_NAME = "boilerplate"

_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_CHANGELOG_HEADING_RE = re.compile(r"^##\s+\[(v?\d+\.\d+\.\d+)\](?:\s*-\s*(\S+))?\s*$", re.MULTILINE)
_UPGRADE_NOTES_RE = re.compile(
    r"^###\s+Upgrade notes for derived projects\s*\n(.*?)(?=^###\s+|\Z)",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)


def canonical_repo(repo: str | None) -> str:
    """Normalize deprecated boilerplate repository slugs to DEFAULT_REPO."""
    cleaned = str(repo or "").strip()
    if not cleaned:
        return DEFAULT_REPO
    return LEGACY_REPO_ALIASES.get(cleaned, cleaned)


def parse_semver(text: str) -> tuple[int, int, int]:
    match = _SEMVER_RE.fullmatch(text.strip())
    if not match:
        raise ValueError(f"Invalid semantic version: {text!r}")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def normalize_version(text: str) -> str:
    major, minor, patch = parse_semver(text)
    return f"{major}.{minor}.{patch}"


def compare_semver(left: str, right: str) -> int:
    a = parse_semver(left)
    b = parse_semver(right)
    return (a > b) - (a < b)


def load_manifest(root: Path) -> dict[str, Any]:
    path = Path(root) / MANIFEST_PATH
    if not path.is_file():
        raise ValueError(f"Missing boilerplate manifest: {MANIFEST_PATH}")
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("managed", "merge", "project_owned"):
        if not isinstance(data.get(key), list):
            raise ValueError(f"Invalid {MANIFEST_PATH}: '{key}' must be a list.")
    return data


def _match_pattern(rel_posix: str, pattern: str) -> bool:
    pat = pattern.replace("\\", "/").lstrip("./")
    if pat.endswith("/**"):
        prefix = pat[:-3].rstrip("/")
        return rel_posix == prefix or rel_posix.startswith(prefix + "/")
    return fnmatch.fnmatchcase(rel_posix, pat)


def classify_path(rel_path: str, manifest: dict[str, Any]) -> str:
    """Classify a repo-relative path into project_owned, managed, merge, or unclassified."""
    rel_posix = rel_path.replace("\\", "/").lstrip("./")
    for category in ("project_owned", "managed", "merge"):
        for pattern in manifest.get(category, ()):
            if _match_pattern(rel_posix, pattern):
                return category
    return "unclassified"


def parse_changelog_between(
    changelog_text: str,
    from_version: str | None,
    to_version: str | None = None,
) -> list[dict[str, Any]]:
    """Return release sections strictly > from_version and <= to_version (newest first)."""
    matches = list(_CHANGELOG_HEADING_RE.finditer(changelog_text))
    entries: list[dict[str, Any]] = []
    for index, match in enumerate(matches):
        ver = normalize_version(match.group(1))
        if from_version and compare_semver(ver, from_version) <= 0:
            continue
        if to_version and compare_semver(ver, to_version) > 0:
            continue
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(changelog_text)
        body = changelog_text[start:end].strip()
        notes_match = _UPGRADE_NOTES_RE.search(body)
        entries.append({
            "version": ver,
            "date": match.group(2) or "",
            "body": body,
            "upgrade_notes": notes_match.group(1).strip() if notes_match else "",
        })
    return entries


def _remote_url_for(repo: str, remote_url: str | None = None) -> str:
    if remote_url:
        return remote_url
    return f"https://github.com/{repo}.git"


def _highest_tag_from_ls_remote(url: str) -> dict[str, str] | None:
    try:
        proc = subprocess.run(
            ["git", "ls-remote", "--tags", "--refs", url],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    best: tuple[tuple[int, int, int], str, str] | None = None
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[1].startswith("refs/tags/"):
            continue
        tag = parts[1].removeprefix("refs/tags/")
        try:
            ver = parse_semver(tag)
        except ValueError:
            continue
        if best is None or ver > best[0]:
            best = (ver, normalize_version(tag), parts[0])
    if best is None:
        return None
    return {"version": best[1], "tag": f"v{best[1]}", "revision": best[2], "source": "git-ls-remote"}


def resolve_latest_release(
    repo: str = DEFAULT_REPO,
    *,
    offline: bool = False,
    remote_url: str | None = None,
) -> dict[str, str] | None:
    """Resolve the latest SemVer release tag via gh CLI or git ls-remote."""
    if offline:
        return None
    if remote_url:
        return _highest_tag_from_ls_remote(remote_url)

    try:
        proc = subprocess.run(
            ["gh", "release", "view", "--repo", repo, "--json", "tagName,url,publishedAt"],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        data = json.loads(proc.stdout)
        tag = str(data.get("tagName", "")).strip()
        if tag:
            return {
                "version": normalize_version(tag),
                "tag": f"v{normalize_version(tag)}",
                "url": str(data.get("url", "")),
                "published_at": str(data.get("publishedAt", "")),
                "source": "gh-release",
            }
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
        pass

    return _highest_tag_from_ls_remote(_remote_url_for(repo))


def _read_status_json(root: Path) -> dict[str, Any]:
    return json.loads((Path(root) / STATUS_FILE).read_text(encoding="utf-8"))


def _write_status_json(root: Path, state: dict[str, Any]) -> None:
    path = Path(root) / STATUS_FILE
    contents = json.dumps(state, indent=2, ensure_ascii=False) + "\n"
    with tempfile.TemporaryDirectory(dir=root) as directory:
        temp = Path(directory) / STATUS_FILE
        temp.write_text(contents, encoding="utf-8", newline="\n")
        temp.replace(path)


def _current_self_version(root: Path) -> str | None:
    branding = Path(root) / BRANDING_FILE
    if branding.is_file():
        data = json.loads(branding.read_text(encoding="utf-8"))
        ver = data.get("version")
        if isinstance(ver, str) and _SEMVER_RE.fullmatch(ver.strip()):
            return normalize_version(ver)
    changelog = Path(root) / "CHANGELOG.md"
    if changelog.is_file():
        entries = parse_changelog_between(changelog.read_text(encoding="utf-8"), None)
        if entries:
            return entries[0]["version"]
    return None


def get_version_info(
    root: Path,
    *,
    offline: bool = False,
    remote_url: str | None = None,
) -> dict[str, Any]:
    root = Path(root).resolve()
    state = _read_status_json(root)
    kind = state.get("kind")
    lineage = state.get("boilerplate") if isinstance(state.get("boilerplate"), dict) else {}

    if kind == "template":
        raw_repo = DEFAULT_REPO
        repo = DEFAULT_REPO
        current_version = _current_self_version(root)
        revision = None
        if (root / ".git").exists():
            try:
                revision = subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=root, text=True, stderr=subprocess.DEVNULL
                ).strip()
            except subprocess.SubprocessError:
                revision = None
        synced_at = None
    else:
        raw_repo = str(lineage.get("repo") or "").strip()
        repo = canonical_repo(raw_repo)
        raw_ver = lineage.get("version")
        current_version = normalize_version(raw_ver) if isinstance(raw_ver, str) and raw_ver.strip() else None
        revision = lineage.get("revision") or state.get("template_revision")
        synced_at = lineage.get("synced_at")

    stale_repo = bool(raw_repo and raw_repo != repo)
    latest = resolve_latest_release(repo, offline=offline, remote_url=remote_url)
    latest_version = latest["version"] if latest else None

    if offline:
        status = "offline"
    elif latest_version is None:
        status = "remote-unavailable"
    elif current_version is None:
        status = "untracked"
    else:
        cmp = compare_semver(current_version, latest_version)
        status = "up-to-date" if cmp == 0 else ("update-available" if cmp < 0 else "ahead")

    hint = None
    if current_version is None and revision:
        hint = (
            "Legacy template_revision without boilerplate block; run "
            "`python tools/project.py adopt --version <X.Y.Z>`."
        )
    elif stale_repo:
        hint = f"Update boilerplate.repo in project-status.json from `{raw_repo}` to `{repo}`."

    return {
        "kind": kind,
        "project_name": state.get("name"),
        "boilerplate_repo": repo,
        "recorded_repo": raw_repo or repo,
        "stale_repo": stale_repo,
        "current_version": current_version,
        "current_revision": revision,
        "synced_at": synced_at,
        "latest_version": latest_version,
        "latest_source": latest.get("source") if latest else None,
        "status": status,
        "hint": hint,
    }


def adopt_boilerplate(
    root: Path,
    version: str,
    *,
    revision: str | None = None,
    repo: str = DEFAULT_REPO,
    remote_url: str | None = None,
) -> dict[str, Any]:
    """Record starting boilerplate lineage in an existing pre-boilerplate repository."""
    root = Path(root).resolve()
    state = _read_status_json(root)
    if state.get("kind") != "project":
        raise ValueError("adopt applies to project checkouts (kind == 'project').")
    norm_ver = normalize_version(version)

    resolved_rev = revision.strip() if revision else None
    if not resolved_rev:
        url = _remote_url_for(repo, remote_url)
        try:
            proc = subprocess.run(
                ["git", "ls-remote", "--tags", url, f"refs/tags/v{norm_ver}^{{}}", f"refs/tags/v{norm_ver}"],
                capture_output=True,
                text=True,
                timeout=20,
                check=True,
            )
            peeled = None
            direct = None
            for line in proc.stdout.splitlines():
                parts = line.split()
                if len(parts) < 2:
                    continue
                if parts[1].endswith("^{}"):
                    peeled = parts[0]
                else:
                    direct = parts[0]
            resolved_rev = peeled or direct
        except (OSError, subprocess.SubprocessError):
            resolved_rev = None

    if not resolved_rev or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", resolved_rev):
        raise ValueError(
            f"Could not resolve commit SHA for v{norm_ver}. Pass --revision <full-sha> explicitly."
        )

    state["template_revision"] = resolved_rev
    state["boilerplate"] = {
        "repo": canonical_repo(repo),
        "version": norm_ver,
        "revision": resolved_rev,
        "synced_at": date.today().isoformat(),
    }
    _write_status_json(root, state)
    return state["boilerplate"]


def ensure_boilerplate_remote(root: Path, repo: str, *, remote_url: str | None = None) -> str:
    url = _remote_url_for(canonical_repo(repo), remote_url)
    existing = subprocess.run(
        ["git", "remote", "get-url", REMOTE_NAME],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if existing.returncode != 0:
        subprocess.run(["git", "remote", "add", REMOTE_NAME, url], cwd=root, check=True)
    elif existing.stdout.strip() != url:
        subprocess.run(["git", "remote", "set-url", REMOTE_NAME, url], cwd=root, check=True)
    subprocess.run(["git", "fetch", REMOTE_NAME, "--tags", "--quiet"], cwd=root, check=True)
    return url


def _resolve_refs(
    root: Path,
    info: dict[str, Any],
    *,
    to_version: str | None = None,
    remote_url: str | None = None,
) -> tuple[str, str, str | None, str]:
    repo = info["boilerplate_repo"]
    ensure_boilerplate_remote(root, repo, remote_url=remote_url)

    target_ver = normalize_version(to_version) if to_version else None
    if not target_ver:
        latest = resolve_latest_release(repo, remote_url=remote_url)
        if not latest:
            tags_out = subprocess.check_output(
                ["git", "tag", "--list", "v*"], cwd=root, text=True
            ).splitlines()
            parsed = []
            for t in tags_out:
                try:
                    parsed.append((parse_semver(t), normalize_version(t)))
                except ValueError:
                    continue
            if not parsed:
                raise ValueError("Could not resolve target boilerplate version tag.")
            parsed.sort()
            target_ver = parsed[-1][1]
        else:
            target_ver = latest["version"]

    to_ref = f"v{target_ver}"
    subprocess.run(["git", "rev-parse", "--verify", f"{to_ref}^{{commit}}"], cwd=root, check=True, capture_output=True)

    from_ver = info.get("current_version")
    from_rev = info.get("current_revision")
    from_ref = None
    if from_ver:
        tag_ref = f"v{from_ver}"
        if subprocess.run(["git", "rev-parse", "--verify", f"{tag_ref}^{{commit}}"], cwd=root, capture_output=True).returncode == 0:
            from_ref = tag_ref
    if not from_ref and from_rev:
        if subprocess.run(["git", "rev-parse", "--verify", f"{from_rev}^{{commit}}"], cwd=root, capture_output=True).returncode == 0:
            from_ref = from_rev
    if not from_ref:
        raise ValueError(
            "Cannot locate baseline boilerplate revision or tag locally. "
            "Run `python tools/project.py adopt --version <X.Y.Z>` first."
        )
    return from_ref, to_ref, from_ver, target_ver


def upgrade_check(
    root: Path,
    *,
    to_version: str | None = None,
    remote_url: str | None = None,
) -> dict[str, Any]:
    root = Path(root).resolve()
    info = get_version_info(root, remote_url=remote_url)
    _from_ref, to_ref, from_ver, target_ver = _resolve_refs(
        root, info, to_version=to_version, remote_url=remote_url
    )
    changelog_text = subprocess.check_output(
        ["git", "show", f"{to_ref}:CHANGELOG.md"], cwd=root, text=True
    )
    entries = parse_changelog_between(changelog_text, from_ver, target_ver)
    return {
        "from_version": from_ver,
        "to_version": target_ver,
        "entries": entries,
    }


def _diff_entries(root: Path, from_ref: str, to_ref: str, manifest: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    raw = subprocess.check_output(
        ["git", "diff", "--name-status", "--no-renames", from_ref, to_ref],
        cwd=root,
        text=True,
    )
    grouped: dict[str, list[dict[str, str]]] = {
        "managed": [],
        "merge": [],
        "project_owned": [],
        "unclassified": [],
    }
    for line in raw.splitlines():
        if not line.strip():
            continue
        status, _, path = line.partition("\t")
        cat = classify_path(path, manifest)
        grouped[cat].append({"status": status.strip(), "path": path})
    return grouped


def upgrade_plan(
    root: Path,
    *,
    to_version: str | None = None,
    remote_url: str | None = None,
) -> dict[str, Any]:
    root = Path(root).resolve()
    info = get_version_info(root, remote_url=remote_url)
    from_ref, to_ref, from_ver, target_ver = _resolve_refs(
        root, info, to_version=to_version, remote_url=remote_url
    )
    manifest = load_manifest(root)
    grouped = _diff_entries(root, from_ref, to_ref, manifest)
    changelog_text = subprocess.check_output(
        ["git", "show", f"{to_ref}:CHANGELOG.md"], cwd=root, text=True
    )
    entries = parse_changelog_between(changelog_text, from_ver, target_ver)
    return {
        "from_ref": from_ref,
        "to_ref": to_ref,
        "from_version": from_ver,
        "to_version": target_ver,
        "changes": grouped,
        "changelog_entries": entries,
    }


def upgrade_apply(
    root: Path,
    *,
    to_version: str | None = None,
    branch: str | None = None,
    remote_url: str | None = None,
    managed_only: bool = False,
) -> dict[str, Any]:
    root = Path(root).resolve()
    dirty = subprocess.check_output(
        ["git", "status", "--porcelain"], cwd=root, text=True
    ).strip()
    if dirty:
        raise ValueError("Commit or stash local changes before running `upgrade --apply`.")

    plan = upgrade_plan(root, to_version=to_version, remote_url=remote_url)
    from_ref = plan["from_ref"]
    to_ref = plan["to_ref"]
    target_ver = plan["to_version"]
    target_rev = subprocess.check_output(
        ["git", "rev-parse", f"{to_ref}^{{commit}}"], cwd=root, text=True
    ).strip()

    categories = ["managed"] if managed_only else ["managed", "merge"]
    selected_paths = [item["path"] for cat in categories for item in plan["changes"][cat]]

    branch_name = branch or f"chore/boilerplate-upgrade-v{target_ver}"
    current_branch = subprocess.check_output(
        ["git", "branch", "--show-current"], cwd=root, text=True
    ).strip()
    if current_branch != branch_name:
        subprocess.run(["git", "checkout", "-b", branch_name], cwd=root, check=True)

    conflicts: list[str] = []
    applied_paths: list[str] = []
    if selected_paths:
        patch = subprocess.check_output(
            ["git", "diff", "--binary", "--no-renames", from_ref, to_ref, "--", *selected_paths],
            cwd=root,
        )
        if patch.strip():
            with tempfile.TemporaryDirectory() as tmp:
                patch_file = Path(tmp) / "boilerplate.patch"
                patch_file.write_bytes(patch)
                proc = subprocess.run(
                    ["git", "apply", "--3way", str(patch_file)],
                    cwd=root,
                    capture_output=True,
                    text=True,
                )
                if proc.returncode != 0:
                    unmerged = subprocess.check_output(
                        ["git", "diff", "--name-only", "--diff-filter=U"], cwd=root, text=True
                    ).splitlines()
                    conflicts = [c for c in unmerged if c.strip()]
                    if not conflicts:
                        raise ValueError(
                            f"git apply --3way failed:\n{proc.stderr.strip() or proc.stdout.strip()}"
                        )
            applied_paths = selected_paths

    if not conflicts:
        state = _read_status_json(root)
        repo = canonical_repo((state.get("boilerplate") or {}).get("repo"))
        state["template_revision"] = target_rev
        state["boilerplate"] = {
            "repo": repo,
            "version": target_ver,
            "revision": target_rev,
            "synced_at": date.today().isoformat(),
        }
        _write_status_json(root, state)

    return {
        "branch": branch_name,
        "from_version": plan["from_version"],
        "to_version": target_ver,
        "target_revision": target_rev,
        "applied_paths": applied_paths,
        "skipped_project_owned": [item["path"] for item in plan["changes"]["project_owned"]],
        "conflicts": conflicts,
        "changelog_entries": plan["changelog_entries"],
    }


def _gh_json(args: list[str]) -> Any:
    proc = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=20, check=True)
    return json.loads(proc.stdout)


def _gh_contents_json(repo_slug: str, rel_path: str) -> dict[str, Any] | None:
    import base64

    try:
        payload = _gh_json(["api", f"repos/{repo_slug}/contents/{rel_path}"])
        content = payload.get("content")
        if not isinstance(content, str):
            return None
        decoded = base64.b64decode(content).decode("utf-8")
        data = json.loads(decoded)
        return data if isinstance(data, dict) else None
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
        return None


def _gh_endpoint_ok(endpoint: str) -> bool:
    try:
        subprocess.run(["gh", "api", endpoint], capture_output=True, text=True, timeout=15, check=True)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _gh_optional_json(endpoint: str) -> Any:
    try:
        return _gh_json(["api", endpoint])
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
        return None


def _gh_security_posture(slug: str) -> dict[str, Any]:
    repo_meta = _gh_optional_json(f"repos/{slug}")
    sec_analysis = (repo_meta or {}).get("security_and_analysis") if isinstance(repo_meta, dict) else None
    push_prot = None
    if isinstance(sec_analysis, dict):
        pp_raw = (sec_analysis.get("secret_scanning_push_protection") or {}).get("status")
        push_prot = (pp_raw == "enabled") if pp_raw is not None else None
    dep_alerts = _gh_optional_json(f"repos/{slug}/dependabot/alerts?state=open&per_page=100")
    cql_alerts = _gh_optional_json(f"repos/{slug}/code-scanning/alerts?state=open&per_page=100")
    sec_alerts = _gh_optional_json(f"repos/{slug}/secret-scanning/alerts?state=open&per_page=100")
    gate_status = "unknown"
    try:
        runs = _gh_json(["run", "list", "--repo", slug, "--workflow", "security-scan.yml", "--limit", "1", "--json", "status,conclusion"])
        if runs:
            gate_status = "passed" if runs[0].get("conclusion") == "success" else (
                "pending" if runs[0].get("status") != "completed" else "failed"
            )
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
        pass
    return {
        "security_gate": gate_status,
        "push_protection": push_prot,
        "dependabot_alerts": len(dep_alerts) if isinstance(dep_alerts, list) else None,
        "codeql_alerts": len(cql_alerts) if isinstance(cql_alerts, list) else None,
        "secret_alerts": len(sec_alerts) if isinstance(sec_alerts, list) else None,
    }


def enable_repo_security(slug: str) -> dict[str, Any]:
    """Enable Dependabot alerts, automated security fixes, secret scanning, push protection, and CodeQL."""
    results: dict[str, Any] = {"repo": slug}
    cmds: list[tuple[str, list[str]]] = [
        ("vulnerability_alerts", ["gh", "api", "-X", "PUT", f"repos/{slug}/vulnerability-alerts"]),
        ("automated_security_fixes", ["gh", "api", "-X", "PUT", f"repos/{slug}/automated-security-fixes"]),
        (
            "secret_scanning_and_push_protection",
            [
                "gh", "api", "-X", "PATCH", f"repos/{slug}",
                "-F", "security_and_analysis[secret_scanning][status]=enabled",
                "-F", "security_and_analysis[secret_scanning_push_protection][status]=enabled",
            ],
        ),
        (
            "codeql_default_setup",
            ["gh", "api", "-X", "PATCH", f"repos/{slug}/code-scanning/default-setup", "-f", "state=configured"],
        ),
    ]
    for label, cmd in cmds:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            results[label] = "enabled" if proc.returncode == 0 else f"warning ({proc.stderr.strip()[:120]})"
        except (OSError, subprocess.SubprocessError) as exc:
            results[label] = f"warning ({exc})"
    return results


def collect_fleet_status(
    *,
    owner: str = "LegendaryLionMan",
    prefix: str = "m5stack-stopwatch-",
    include_boilerplate: bool = True,
) -> dict[str, Any]:
    """Query GitHub for all public StopWatch repos and compare recorded boilerplate lineage."""
    latest = resolve_latest_release(DEFAULT_REPO)
    latest_version = latest["version"] if latest else None

    repos = _gh_json([
        "repo",
        "list",
        owner,
        "--limit",
        "100",
        "--json",
        "name,url,visibility,isTemplate,isArchived,hasDiscussionsEnabled",
    ])
    bp_name = DEFAULT_REPO.split("/", 1)[1]
    selected = [
        r for r in repos
        if not r.get("isArchived")
        and str(r.get("visibility", "")).upper() == "PUBLIC"
        and (str(r.get("name", "")).startswith(prefix) or (include_boilerplate and r.get("name") == bp_name))
    ]
    selected.sort(key=lambda r: (0 if r.get("name") == bp_name else 1, str(r.get("name", ""))))

    rows: list[dict[str, Any]] = []
    for entry in selected:
        name = str(entry["name"])
        slug = f"{owner}/{name}"
        status_json = _gh_contents_json(slug, STATUS_FILE)
        branding_json = _gh_contents_json(slug, BRANDING_FILE)

        app_release = None
        try:
            releases = _gh_json(["release", "list", "--repo", slug, "--limit", "1", "--json", "tagName"])
            if releases:
                app_release = str(releases[0].get("tagName") or "").strip() or None
        except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
            app_release = None
        if not app_release and branding_json and branding_json.get("version"):
            app_release = f"v{str(branding_json['version']).lstrip('v')} (unreleased)"

        bp_block = (status_json or {}).get("boilerplate") if isinstance((status_json or {}).get("boilerplate"), dict) else {}
        raw_bp_repo = str(bp_block.get("repo") or "").strip()
        recorded_ver = bp_block.get("version")
        recorded_rev = bp_block.get("revision") or (status_json or {}).get("template_revision")
        if not recorded_ver and (status_json or {}).get("kind") == "template" and branding_json:
            recorded_ver = branding_json.get("version")

        norm_recorded = None
        if isinstance(recorded_ver, str) and recorded_ver.strip():
            try:
                norm_recorded = normalize_version(recorded_ver)
            except ValueError:
                norm_recorded = recorded_ver.strip()

        if norm_recorded and latest_version:
            try:
                cmp = compare_semver(norm_recorded, latest_version)
                bp_status = "up-to-date" if cmp == 0 else ("update-available" if cmp < 0 else "ahead")
            except ValueError:
                bp_status = "unknown"
        elif recorded_rev:
            bp_status = "untracked (legacy)"
        else:
            bp_status = "untracked"

        rows.append({
            "name": name,
            "repo": slug,
            "url": entry.get("url"),
            "app_release": app_release or "-",
            "boilerplate_version": norm_recorded or "-",
            "boilerplate_revision": (str(recorded_rev)[:7] if recorded_rev else "-"),
            "stale_repo": bool(raw_bp_repo and canonical_repo(raw_bp_repo) != raw_bp_repo),
            "status": bp_status,
            "main_protected": _gh_endpoint_ok(f"repos/{slug}/branches/main/protection"),
            "discussions": bool(entry.get("hasDiscussionsEnabled")),
            "pages": _gh_endpoint_ok(f"repos/{slug}/pages"),
            "in_work": _gh_in_work_issues(slug),
            **_gh_security_posture(slug),
        })

    return {
        "latest_boilerplate_version": latest_version,
        "repos": rows,
    }


def _gh_in_work_issues(repo_slug: str) -> list[str]:
    try:
        issues = _gh_json([
            "issue",
            "list",
            "--repo",
            repo_slug,
            "--label",
            "in-work",
            "--state",
            "open",
            "--limit",
            "5",
            "--json",
            "number,title",
        ])
        if isinstance(issues, list):
            return [f"#{i['number']}: {str(i.get('title', '')).strip()}" for i in issues if "number" in i]
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
        pass
    return []


def _format_security_cell(row: dict[str, Any]) -> str:
    gate = row.get("security_gate") or "unknown"
    dep = row.get("dependabot_alerts")
    cql = row.get("codeql_alerts")
    sec = row.get("secret_alerts")
    pp = row.get("push_protection")
    alerts = []
    if isinstance(dep, int):
        alerts.append(f"D:{dep}")
    if isinstance(cql, int):
        alerts.append(f"C:{cql}")
    if isinstance(sec, int):
        alerts.append(f"S:{sec}")
    pp_label = "PP:on" if pp is True else ("PP:off" if pp is False else "")
    extras = ", ".join([x for x in (" ".join(alerts), pp_label) if x])
    return f"{gate} ({extras})" if extras else gate


def format_fleet_markdown(report: dict[str, Any]) -> str:
    """Format a collect_fleet_status() report as a readable Markdown table."""
    latest = report.get("latest_boilerplate_version") or "unknown"
    lines = [
        f"Boilerplate latest release: `v{latest}`",
        "",
        "| Repository | App Release | Boilerplate | Status vs Latest | Security Center | `main` Protected | Discussions | Pages | In Work | Notes |",
        "| :--- | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |",
    ]
    for row in report.get("repos") or []:
        notes = []
        if row.get("stale_repo"):
            notes.append("stale `boilerplate.repo` (`m5stack-stopwatch-template`)")
        if row.get("status") == "untracked (legacy)":
            notes.append("needs `project.py adopt`")
        elif row.get("status") == "untracked":
            notes.append("pre-boilerplate")
        if row.get("security_gate") == "failed":
            notes.append("Security Scan failed")
        note_str = "; ".join(notes) or "-"
        bp_cell = f"`v{row['boilerplate_version']}` (`{row['boilerplate_revision']}`)" if row["boilerplate_version"] != "-" else "`-`"
        in_work_list = row.get("in_work") or []
        in_work_cell = "; ".join(in_work_list) if in_work_list else "No"
        lines.append(
            f"| `{row['name']}` | `{row['app_release']}` | {bp_cell} | **{row['status']}** | "
            f"{_format_security_cell(row)} | "
            f"{'Yes' if row['main_protected'] else 'No'} | "
            f"{'Yes' if row['discussions'] else 'No'} | "
            f"{'Yes' if row['pages'] else 'No'} | {in_work_cell} | {note_str} |"
        )
    return "\n".join(lines)

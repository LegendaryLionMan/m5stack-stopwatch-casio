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
TAG_NAMESPACE = "refs/boilerplate/tags"
MAIN_REF = "refs/boilerplate/main"

# Key spellings seen in sibling lineage blocks (English and Portuguese).
_LINEAGE_KEYS = {
    "repo": ("repo", "repository", "repositorio", "repositório"),
    "version": ("version", "versao", "versão"),
    "revision": ("revision", "revisao", "revisão", "sha"),
    "synced_at": ("synced_at", "sincronizado_em", "data"),
}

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
    pat = pattern.replace("\\", "/")
    while pat.startswith("./"):
        pat = pat[2:]
    if pat.endswith("/**"):
        prefix = pat[:-3].rstrip("/")
        return rel_posix == prefix or rel_posix.startswith(prefix + "/")
    return fnmatch.fnmatchcase(rel_posix, pat)


def classify_path(rel_path: str, manifest: dict[str, Any]) -> str:
    """Classify a repo-relative path into project_owned, template_only, managed, merge, or unclassified."""
    rel_posix = rel_path.replace("\\", "/")
    while rel_posix.startswith("./"):
        rel_posix = rel_posix[2:]
    for category in ("project_owned", "template_only", "managed", "merge"):
        for pattern in manifest.get(category, ()):
            if _match_pattern(rel_posix, pattern):
                return category
    return "unclassified"


def _load_manifest_at_ref(root: Path, git_ref: str) -> dict[str, Any] | None:
    proc = subprocess.run(
        ["git", "show", f"{git_ref}:{MANIFEST_PATH}"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        data = json.loads(proc.stdout)
        if all(isinstance(data.get(k), list) for k in ("managed", "merge", "project_owned")):
            return data
    except (ValueError, json.JSONDecodeError):
        pass
    return None


def classify_path_reconciled(
    rel_path: str,
    *,
    local_manifest: dict[str, Any],
    base_manifest: dict[str, Any] | None = None,
    target_manifest: dict[str, Any] | None = None,
) -> str:
    """Conservatively reconcile classification across base, local, and target manifests."""
    local_cat = classify_path(rel_path, local_manifest)
    base_cat = classify_path(rel_path, base_manifest) if base_manifest else "unclassified"
    target_cat = classify_path(rel_path, target_manifest) if target_manifest else "unclassified"

    if "project_owned" in (local_cat, base_cat):
        return "project_owned"
    if "template_only" in (target_cat, local_cat):
        return "template_only"
    if target_cat == "managed":
        return "managed"
    if target_cat == "merge" and local_cat == "unclassified":
        return "merge"
    if local_cat != "unclassified":
        return local_cat
    if target_cat != "unclassified":
        return target_cat
    return base_cat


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


def _pick_lineage_field(entry: dict[str, Any], field: str) -> Any:
    for key in _LINEAGE_KEYS[field]:
        if entry.get(key) not in (None, ""):
            return entry[key]
    return None


def read_lineage(state: dict[str, Any], repo: str = DEFAULT_REPO) -> dict[str, Any] | None:
    """Return the lineage entry for ``repo`` from ``project-status.json``.

    Accepts either the standard ``boilerplate`` object or a list of objects (dual-boilerplate
    repos) with English or Portuguese keys (``repositorio``/``versao``/``revisao``/``sincronizado_em``)
    and optional ``v``-prefixed SemVer versions. Falls back to ``template_revision``.
    """
    if not isinstance(state, dict):
        return None
    target_canon = canonical_repo(repo).lower()
    block = state.get("boilerplate")
    entries = block if isinstance(block, list) else ([block] if isinstance(block, dict) else [])
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_repo = str(_pick_lineage_field(entry, "repo") or "").strip()
        canon_entry_repo = canonical_repo(raw_repo) if raw_repo else ""
        if canon_entry_repo and canon_entry_repo.lower() != target_canon:
            continue
        if not raw_repo and len(entries) > 1:
            continue
        raw_version = _pick_lineage_field(entry, "version")
        try:
            version = normalize_version(str(raw_version)) if raw_version is not None else None
        except ValueError:
            version = None
        revision = _pick_lineage_field(entry, "revision") or state.get("template_revision")
        synced_at = _pick_lineage_field(entry, "synced_at")
        non_standard = isinstance(block, list) or not (
            isinstance(block, dict)
            and {"repo", "version", "revision", "synced_at"} <= block.keys()
            and isinstance(raw_version, str)
            and not raw_version.strip().startswith("v")
        )
        effective_repo = canonical_repo(raw_repo) if raw_repo else canonical_repo(repo)
        return {
            "repo": effective_repo,
            "recorded_repo": raw_repo or canonical_repo(repo),
            "stale_repo": bool(raw_repo and effective_repo != raw_repo),
            "version": version,
            "revision": str(revision).strip() if revision else None,
            "synced_at": str(synced_at).strip() if synced_at else None,
            "non_standard": non_standard,
        }
    return None


def write_lineage(state: dict[str, Any], lineage: dict[str, Any], repo: str = DEFAULT_REPO) -> dict[str, Any]:
    """Store ``lineage`` for ``repo`` in ``state``; preserves other boilerplates in list blocks."""
    target_canon = canonical_repo(lineage.get("repo") or repo)
    entry: dict[str, Any] = {
        "repo": target_canon,
        "version": normalize_version(str(lineage["version"])),
        "revision": str(lineage["revision"]),
        "synced_at": str(lineage.get("synced_at") or date.today().isoformat()),
    }
    for extra_key in ("pending_target_version", "pending_target_revision", "pending_merge_paths"):
        if lineage.get(extra_key):
            entry[extra_key] = lineage[extra_key]
    block = state.get("boilerplate")
    if isinstance(block, list):
        updated_list: list[Any] = []
        replaced = False
        for item in block:
            raw_repo = str(_pick_lineage_field(item, "repo") or "").strip() if isinstance(item, dict) else ""
            if isinstance(item, dict) and raw_repo and canonical_repo(raw_repo).lower() == target_canon.lower():
                if not replaced:
                    updated_list.append(entry)
                    replaced = True
                continue
            updated_list.append(item)
        if not replaced:
            updated_list.append(entry)
        state["boilerplate"] = updated_list
    else:
        state["boilerplate"] = entry
    state["template_revision"] = entry["revision"]
    return state


def get_version_info(
    root: Path,
    *,
    offline: bool = False,
    remote_url: str | None = None,
) -> dict[str, Any]:
    root = Path(root).resolve()
    state = _read_status_json(root)
    kind = state.get("kind")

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
        stale_repo = False
        non_standard = False
    else:
        lineage = read_lineage(state)
        if lineage:
            repo = lineage["repo"]
            raw_repo = lineage["recorded_repo"]
            stale_repo = lineage["stale_repo"]
            current_version = lineage["version"]
            revision = lineage["revision"]
            synced_at = lineage["synced_at"]
            non_standard = lineage["non_standard"]
        else:
            raw_repo = DEFAULT_REPO
            repo = DEFAULT_REPO
            stale_repo = False
            current_version = None
            revision = state.get("template_revision")
            synced_at = None
            non_standard = False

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
    elif non_standard:
        hint = "Lineage uses a non-standard block; `adopt` normalizes it in project-status.json."

    return {
        "kind": kind,
        "project_name": state.get("name"),
        "boilerplate_repo": repo,
        "recorded_repo": raw_repo or repo,
        "stale_repo": stale_repo,
        "non_standard_lineage": non_standard,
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

    write_lineage(
        state,
        {
            "repo": canonical_repo(repo),
            "version": norm_ver,
            "revision": resolved_rev,
            "synced_at": date.today().isoformat(),
        },
        repo=canonical_repo(repo),
    )
    _write_status_json(root, state)
    return read_lineage(state, repo=canonical_repo(repo)) or {}


def fetch_boilerplate(root: Path, repo: str = DEFAULT_REPO, *, remote_url: str | None = None) -> str:
    """Fetch upstream tags and main into ``refs/boilerplate/*`` without touching ``refs/tags/*``."""
    url = _remote_url_for(canonical_repo(repo), remote_url)
    subprocess.run(
        [
            "git",
            "fetch",
            "--quiet",
            "--no-tags",
            url,
            f"+refs/tags/v*:{TAG_NAMESPACE}/v*",
            f"+refs/heads/main:{MAIN_REF}",
        ],
        cwd=root,
        check=True,
    )
    return url


def ensure_boilerplate_remote(root: Path, repo: str, *, remote_url: str | None = None) -> str:
    """Backward-compatible alias that fetches into ``refs/boilerplate/*``."""
    return fetch_boilerplate(root, repo, remote_url=remote_url)


def _resolve_refs(
    root: Path,
    info: dict[str, Any],
    *,
    to_version: str | None = None,
    remote_url: str | None = None,
) -> tuple[str, str, str | None, str]:
    repo = info["boilerplate_repo"]
    fetch_boilerplate(root, repo, remote_url=remote_url)

    target_ver = normalize_version(to_version) if to_version else None
    if not target_ver:
        latest = resolve_latest_release(repo, remote_url=remote_url)
        if not latest:
            tags_out = subprocess.check_output(
                ["git", "for-each-ref", "--format=%(refname:strip=3)", TAG_NAMESPACE],
                cwd=root,
                text=True,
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

    to_ref = f"{TAG_NAMESPACE}/v{target_ver}"
    subprocess.run(["git", "rev-parse", "--verify", f"{to_ref}^{{commit}}"], cwd=root, check=True, capture_output=True)

    from_ver = info.get("current_version")
    from_rev = info.get("current_revision")
    from_ref = None
    if from_rev:
        if subprocess.run(["git", "rev-parse", "--verify", f"{from_rev}^{{commit}}"], cwd=root, capture_output=True).returncode == 0:
            from_ref = from_rev
    if not from_ref and from_ver:
        tag_ref = f"{TAG_NAMESPACE}/v{from_ver}"
        if subprocess.run(["git", "rev-parse", "--verify", f"{tag_ref}^{{commit}}"], cwd=root, capture_output=True).returncode == 0:
            from_ref = tag_ref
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


def _diff_entries(
    root: Path,
    from_ref: str,
    to_ref: str,
    local_manifest: dict[str, Any],
    *,
    base_manifest: dict[str, Any] | None = None,
    target_manifest: dict[str, Any] | None = None,
) -> dict[str, list[dict[str, str]]]:
    raw = subprocess.check_output(
        ["git", "diff", "--name-status", "--no-renames", from_ref, to_ref],
        cwd=root,
        text=True,
    )
    grouped: dict[str, list[dict[str, str]]] = {
        "managed": [],
        "merge": [],
        "project_owned": [],
        "template_only": [],
        "unclassified": [],
    }
    for line in raw.splitlines():
        if not line.strip():
            continue
        status, _, path = line.partition("\t")
        cat = classify_path_reconciled(
            path,
            local_manifest=local_manifest,
            base_manifest=base_manifest,
            target_manifest=target_manifest,
        )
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
    local_manifest = load_manifest(root)
    base_manifest = _load_manifest_at_ref(root, from_ref)
    target_manifest = _load_manifest_at_ref(root, to_ref)
    grouped = _diff_entries(
        root,
        from_ref,
        to_ref,
        local_manifest,
        base_manifest=base_manifest,
        target_manifest=target_manifest,
    )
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


def repair_boilerplate(
    root: Path,
    *,
    to_version: str | None = None,
    remote_url: str | None = None,
) -> dict[str, Any]:
    """Backfill missing managed files from the recorded or target boilerplate revision."""
    root = Path(root).resolve()
    info = get_version_info(root, remote_url=remote_url)
    repo = info["boilerplate_repo"]
    if remote_url or not (info.get("current_revision") and subprocess.run(
        ["git", "rev-parse", "--verify", f"{info['current_revision']}^{{commit}}"],
        cwd=root, capture_output=True
    ).returncode == 0):
        fetch_boilerplate(root, repo, remote_url=remote_url)

    target_ref = None
    if to_version:
        target_ref = f"{TAG_NAMESPACE}/v{normalize_version(to_version)}"
    elif info.get("current_version"):
        cand = f"{TAG_NAMESPACE}/v{info['current_version']}"
        if subprocess.run(["git", "rev-parse", "--verify", f"{cand}^{{commit}}"], cwd=root, capture_output=True).returncode == 0:
            target_ref = cand
    if not target_ref and info.get("current_revision"):
        target_ref = info["current_revision"]
    if not target_ref:
        raise ValueError("Cannot locate boilerplate revision to repair from.")

    local_manifest = load_manifest(root)
    target_manifest = _load_manifest_at_ref(root, target_ref) or local_manifest
    tracked_raw = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", target_ref],
        cwd=root,
        text=True,
    )
    restored: list[str] = []
    for rel in tracked_raw.splitlines():
        if not rel.strip():
            continue
        cat = classify_path_reconciled(rel, local_manifest=local_manifest, target_manifest=target_manifest)
        if cat != "managed":
            continue
        dst = root / rel
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            content = subprocess.check_output(["git", "show", f"{target_ref}:{rel}"], cwd=root)
            dst.write_bytes(content)
            restored.append(rel)
    return {"ref": target_ref, "restored": restored}


def _matches_target_ref(root: Path, to_ref: str, item: dict[str, str]) -> bool:
    """Return True when the local working tree already matches ``to_ref`` for ``item``."""
    rel = item["path"]
    status = item["status"][:1].upper()
    target_path = root / rel
    if status == "D":
        return not target_path.exists()
    if not target_path.is_file():
        return False
    proc = subprocess.run(["git", "show", f"{to_ref}:{rel}"], cwd=root, capture_output=True)
    if proc.returncode != 0:
        return False
    return target_path.read_bytes() == proc.stdout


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
    skipped_absent_local: list[str] = []
    candidate_items: list[dict[str, str]] = []
    for cat in categories:
        for item in plan["changes"][cat]:
            if cat == "merge" and item["status"][:1].upper() == "M" and not (root / item["path"]).exists():
                skipped_absent_local.append(item["path"])
                continue
            candidate_items.append(item)
    selected_paths = [
        item["path"] for item in candidate_items if not _matches_target_ref(root, to_ref, item)
    ]
    pending_merge_paths = (
        [
            item["path"]
            for item in plan["changes"]["merge"]
            if not _matches_target_ref(root, to_ref, item)
            and not (item["status"][:1].upper() == "M" and not (root / item["path"]).exists())
        ]
        if managed_only
        else []
    )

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
        existing_lineage = read_lineage(state) or {}
        repo = canonical_repo(existing_lineage.get("repo"))
        if pending_merge_paths:
            # Keep baseline version/revision until merge-classified paths are also reconciled.
            base_ver = plan["from_version"] or existing_lineage.get("version") or target_ver
            base_rev = existing_lineage.get("revision") or subprocess.check_output(
                ["git", "rev-parse", f"{from_ref}^{{commit}}"], cwd=root, text=True
            ).strip()
            write_lineage(
                state,
                {
                    "repo": repo,
                    "version": base_ver,
                    "revision": base_rev,
                    "synced_at": existing_lineage.get("synced_at") or date.today().isoformat(),
                    "pending_target_version": target_ver,
                    "pending_target_revision": target_rev,
                    "pending_merge_paths": pending_merge_paths,
                },
                repo=repo,
            )
        else:
            write_lineage(
                state,
                {
                    "repo": repo,
                    "version": target_ver,
                    "revision": target_rev,
                    "synced_at": date.today().isoformat(),
                },
                repo=repo,
            )
        _write_status_json(root, state)

    return {
        "branch": branch_name,
        "from_version": plan["from_version"],
        "to_version": target_ver,
        "target_revision": target_rev,
        "applied_paths": applied_paths,
        "pending_merge_paths": pending_merge_paths,
        "skipped_absent_local": skipped_absent_local,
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

        lineage = read_lineage(status_json) if status_json else None
        raw_bp_repo = lineage["recorded_repo"] if lineage else ""
        recorded_ver = lineage["version"] if lineage else None
        recorded_rev = (lineage["revision"] if lineage else None) or (status_json or {}).get("template_revision")
        non_standard_lineage = bool(lineage and lineage.get("non_standard"))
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
            "stale_repo": bool(lineage and lineage.get("stale_repo")),
            "non_standard_lineage": non_standard_lineage,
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
        if row.get("non_standard_lineage"):
            notes.append("non-standard lineage block (`adopt` normalizes it)")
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

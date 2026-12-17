#!/usr/bin/env python3
"""Release on merge — shared by every repository built from the LegendaryLionMan WebApp Boilerplate.

Rule (``04. Documentation/HARNESS-RULES.md``, rule 7):

- every pull request merged into the default branch publishes a release;
- fewer than 5 pull requests in the release  -> patch bump (``v1.4.2`` -> ``v1.4.3``);
- 5 or more pull requests in the release     -> minor bump (``v1.4.3`` -> ``v1.5.0``);
- the major number changes only when the owner runs the workflow by hand with ``bump: major``.

`.github/workflows/auto-release.yml` drives this script. Everything that differs between
repositories lives in ``tools/release.json`` (project-owned); this file is managed by the
boilerplate and must stay identical everywhere.

Subcommands:

- ``prepare``  find the PRs merged since the last tag, pick the bump, rewrite every version
               field, roll the CHANGELOG and run the project's ``after_bump`` commands;
               prints a JSON plan.
- ``guard``    fail when the working tree's version differs from ``--base`` (used by CI so a
               pull request from any harness, LLM or person cannot change the version). The
               release workflow's own pull request (branch release/vX.Y.Z, title
               "release: vX.Y.Z", a higher version, same repository) is let through.
- ``get``      print one value from ``tools/release.json`` for the workflow.
- ``notes``    print the CHANGELOG section of a version (release notes).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "tools" / "release.json"
BUMPS = ("auto", "patch", "minor", "major")
SEMVER = r"(\d+\.\d+\.\d+)"
MONTHS_PT = (
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
)
DEFAULTS = {
    "branch": "main",
    "tag_prefix": "v",
    "minor_threshold": 5,
    # A project's first release (no tag of its own yet) looks at this many first-parent commits.
    "first_release_scan": 500,
    "files": [],
    "after_bump": [],
    "setup": "",
    "verify": "",
    "check_workflows": [],
    "publish": [],
    "changelog": {
        "path": "CHANGELOG.md",
        "unreleased": "## [Unreleased]",
        "heading": "## [v{version}] - {date}",
        "changes_heading": "### Changed",
        "pr_heading": "### Pull requests",
    },
}


# --------------------------------------------------------------------------- config
def load_config(root: Path = REPO_ROOT) -> dict:
    raw = json.loads((root / "tools" / "release.json").read_text(encoding="utf-8"))
    cfg = {**DEFAULTS, **raw}
    cfg["changelog"] = {**DEFAULTS["changelog"], **raw.get("changelog", {})}
    if "version_file" not in cfg:
        raise SystemExit("tools/release.json needs a version_file {path, pattern}")
    return cfg


def date_fields(day: dt.date) -> dict:
    return {
        "date": day.isoformat(),
        "date_de": day.strftime("%d.%m.%Y"),
        "date_pt": f"{day.day} de {MONTHS_PT[day.month - 1]} de {day.year}",
    }


# --------------------------------------------------------------------------- the rule
def next_version(current: str, part: str) -> str:
    major, minor, patch = (int(x) for x in current.split("."))
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    if part == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise ValueError(f"Unknown bump {part!r}")


def decide_bump(pr_count: int, requested: str = "auto", threshold: int = 5) -> str | None:
    """Return the bump to apply, or None when there is nothing to release."""
    if requested not in BUMPS:
        raise ValueError(f"Unknown bump {requested!r}")
    if requested != "auto":
        return requested  # chosen by hand in the workflow form (major needs the owner)
    if pr_count <= 0:
        return None
    return "minor" if pr_count >= threshold else "patch"


def is_release_pr(pr: dict) -> bool:
    """The workflow's own ``release: vX.Y.Z`` pull requests never count as released work."""
    return re.match(r"release: v?\d+\.\d+\.\d+$", pr.get("title", "")) is not None


def prs_until_release(commits: list[list[dict]]) -> list[dict]:
    """Merged PRs of first-parent commits (newest first) up to a release merge, which ends the range."""
    prs: dict[int, dict] = {}
    for found in commits:
        if any(is_release_pr(pr) for pr in found):
            break
        for pr in found:
            prs.setdefault(pr["number"], pr)
    return sorted(prs.values(), key=lambda p: p["number"])


def release_version_of(prs: list[dict]) -> str | None:
    for pr in prs:
        match = re.match(r"release: v?(\d+\.\d+\.\d+)$", pr.get("title", ""))
        if match:
            return match.group(1)
    return None


# --------------------------------------------------------------------------- files
def _pattern_regex(pattern: str, version: str | None = None) -> str:
    """Regex for a ``{version}`` pattern: the given version, or any SemVer when None."""
    if "{version}" not in pattern:
        raise SystemExit(f"Pattern without {{version}}: {pattern!r}")
    before, after = pattern.split("{version}", 1)
    middle = re.escape(version) + r"(?![0-9])" if version else SEMVER
    return re.escape(before) + middle + re.escape(after)


def read_version(cfg: dict, root: Path = REPO_ROOT, text: str | None = None) -> str:
    vf = cfg["version_file"]
    if text is None:
        text = (root / vf["path"]).read_text(encoding="utf-8")
    match = re.search(_pattern_regex(vf["pattern"]), text)
    if not match:
        raise SystemExit(f"No version matching {vf['pattern']!r} in {vf['path']}")
    return match.group(1)


def apply_version(cfg: dict, root: Path, old: str, new: str, day: dt.date) -> list[str]:
    """Write ``new`` into the version file and every entry of ``files``; each must match."""
    fields = {"version": new, **date_fields(day)}
    entries = [cfg["version_file"], *cfg["files"]]
    changed: list[str] = []
    for entry in entries:
        path = root / entry["path"]
        text = path.read_text(encoding="utf-8")
        if "regex" in entry:
            updated, count = re.subn(entry["regex"], entry["replace"].format(**fields), text)
        else:
            replacement = entry["pattern"].replace("{version}", new)
            updated, count = re.subn(_pattern_regex(entry["pattern"], old), lambda _m: replacement, text)
        if count == 0:
            raise SystemExit(f"tools/release.json: {entry.get('pattern') or entry.get('regex')!r} not found in {entry['path']}")
        if updated != text:
            path.write_text(updated, encoding="utf-8", newline="\n")
            changed.append(entry["path"])
    return changed


def roll_changelog(text: str, cl: dict, version: str, day: dt.date, prs: list[dict]) -> str:
    """Move the ``unreleased`` notes (if any) under a new dated heading and list the pull requests."""
    heading = cl["heading"].format(version=version, **date_fields(day))
    pr_lines = "\n".join(f"- {pr['title']} (#{pr['number']})" for pr in prs)
    version_heading = re.compile(_heading_regex(cl["heading"]), re.M)

    unreleased = cl.get("unreleased") or ""
    start = text.find(unreleased + "\n") if unreleased else -1
    if start != -1:
        body_start = start + len(unreleased) + 1
        nxt = version_heading.search(text, body_start)
        body_end = nxt.start() if nxt else len(text)
        body = text[body_start:body_end].strip("\n")
        insert_at, tail = body_start, text[body_end:]
        prefix = text[:insert_at] + "\n"
    else:
        body = ""
        nxt = version_heading.search(text)
        insert_at = nxt.start() if nxt else len(text)
        prefix, tail = text[:insert_at], text[insert_at:]
        if prefix and not prefix.endswith("\n\n"):
            prefix = prefix.rstrip("\n") + "\n\n"

    if not body:
        body = cl["changes_heading"] + "\n" + (pr_lines or "- Maintenance release.")
    elif pr_lines:
        body += "\n\n" + cl["pr_heading"] + "\n" + pr_lines
    return prefix + f"{heading}\n\n{body}\n\n" + tail.lstrip("\n")


def _heading_regex(heading: str) -> str:
    """Regex matching any version heading written with the configured template."""
    out, i = "^", 0
    for match in re.finditer(r"\{(version|date|date_de|date_pt)\}", heading):
        out += re.escape(heading[i:match.start()])
        out += SEMVER if match.group(1) == "version" else ".+?"
        i = match.end()
    return out + re.escape(heading[i:]) + "$"


def changelog_section(text: str, cl: dict, version: str) -> str:
    regex = re.compile(_heading_regex(cl["heading"]), re.M)
    for match in regex.finditer(text):
        if match.group(1) == version:
            nxt = regex.search(text, match.end())
            return text[match.end():nxt.start() if nxt else len(text)].strip("\n") + "\n"
    raise SystemExit(f"No CHANGELOG section for {version}")


# --------------------------------------------------------------------------- git / GitHub
def _run(*cmd: str) -> str:
    return subprocess.run(cmd, cwd=REPO_ROOT, check=True, capture_output=True, text=True).stdout.strip()


def _pulls_of(repo: str, ref: str, branch: str) -> list[dict]:
    out = _run(
        "gh", "api", f"repos/{repo}/commits/{ref}/pulls",
        "--jq", f'[.[] | select(.merged_at != null and .base.ref == "{branch}") | {{number, title}}]',
    )
    return json.loads(out or "[]")


def last_release_tag(tags: list[str], current: str, prefix: str = "v") -> str | None:
    """Newest ``<prefix>X.Y.Z`` tag that is not newer than the project's version.

    A project cloned from the boilerplate inherits the boilerplate's own tags (``v1.0.0``,
    ``v1.1.0``, ...), which are newer than a fresh project's ``0.1.0``: they are ignored.
    ``None`` when the project has no release yet (its first release counts every PR).
    """
    best: tuple[tuple[int, ...], str] | None = None
    for tag in tags:
        match = re.fullmatch(re.escape(prefix) + SEMVER, tag.strip())
        if not match:
            continue
        key = _version_key(match.group(1))
        if key <= _version_key(current) and (best is None or key > best[0]):
            best = (key, tag.strip())
    return best[1] if best else None


def merged_prs_since_last_tag(repo: str, cfg: dict, current: str | None = None) -> tuple[str | None, list[dict]]:
    current = current or read_version(cfg)
    tags = _run("git", "tag", "--merged", "HEAD", "--list", f"{cfg['tag_prefix']}*").splitlines()
    tag = last_release_tag(tags, current, cfg["tag_prefix"])
    if tag:
        shas = _run("git", "rev-list", "--first-parent", f"{tag}..HEAD").split()
    else:
        limit = int(cfg.get("first_release_scan", DEFAULTS["first_release_scan"]))
        shas = _run("git", "rev-list", "--first-parent", f"--max-count={limit + 1}", "HEAD").split()
        if len(shas) > limit:
            shas = shas[:limit]
            print(
                f"Note: first release; only the newest {limit} commits were checked for merged pull requests "
                '(raise "first_release_scan" in tools/release.json to count more).',
                file=sys.stderr,
            )
    return tag, prs_until_release([_pulls_of(repo, sha, cfg["branch"]) for sha in shas])


def tag_exists(tag: str) -> bool:
    found = subprocess.run(
        ["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"], cwd=REPO_ROOT, capture_output=True, text=True,
    )
    return found.returncode == 0


def pending_release_info(repo: str, cfg: dict) -> tuple[str | None, str | None]:
    """Return ``(version, commit_sha)`` of the newest untagged release merge since the last release tag."""
    tags = _run("git", "tag", "--merged", "HEAD", "--list", f"{cfg['tag_prefix']}*").splitlines()
    current = read_version(cfg)
    last_tag = last_release_tag(tags, current, cfg["tag_prefix"])
    if last_tag:
        shas = _run("git", "rev-list", "--first-parent", f"{last_tag}..HEAD").split()
    else:
        limit = int(cfg.get("first_release_scan", DEFAULTS["first_release_scan"]))
        shas = _run("git", "rev-list", "--first-parent", f"--max-count={min(limit, 50)}", "HEAD").split()

    for sha in shas:
        version = release_version_of(_pulls_of(repo, sha, cfg["branch"]))
        if version is None:
            continue
        tagged = subprocess.run(
            ["git", "rev-parse", "-q", "--verify", f"refs/tags/{cfg['tag_prefix']}{version}"],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        if tagged.returncode != 0:
            return version, sha
        return None, None
    return None, None


def pending_release(repo: str, cfg: dict) -> str | None:
    """Version of an untagged release merge reachable on the default branch."""
    version, _sha = pending_release_info(repo, cfg)
    return version


# --------------------------------------------------------------------------- commands
def cmd_prepare(args: argparse.Namespace) -> int:
    cfg = load_config()
    old = read_version(cfg)
    tag, prs = merged_prs_since_last_tag(args.repo, cfg, old)
    bump = decide_bump(len(prs), args.bump, cfg["minor_threshold"])
    pending, pending_commit = pending_release_info(args.repo, cfg)
    if pending:
        bump = None  # finish the interrupted release (tag + publish) before starting a new one
    plan = {
        "last_tag": tag,
        "prs": prs,
        "bump": bump,
        "from": old,
        "pending_tag": pending,
        "pending_commit": pending_commit,
        "version": None,
    }
    if bump is not None:
        new = next_version(old, bump)
        if tag_exists(f"{cfg['tag_prefix']}{new}"):
            raise SystemExit(
                f"Tag {cfg['tag_prefix']}{new} already exists but the version is {old}: it was probably inherited "
                "from the boilerplate when this repository was cloned. Delete it (git push origin "
                f":refs/tags/{cfg['tag_prefix']}{new} and git tag -d {cfg['tag_prefix']}{new}) and run the workflow again."
            )
        today = dt.datetime.now(dt.timezone.utc).date()
        plan["version"] = new
        plan["files"] = apply_version(cfg, REPO_ROOT, old, new, today)
        cl = cfg["changelog"]
        path = REPO_ROOT / cl["path"]
        path.write_text(roll_changelog(path.read_text(encoding="utf-8"), cl, new, today, prs), encoding="utf-8", newline="\n")
        env = {**os.environ, "RELEASE_VERSION": new}
        for command in cfg["after_bump"]:
            print(f"$ {command}", file=sys.stderr)
            subprocess.run(command, shell=True, cwd=REPO_ROOT, check=True, env=env, stdout=sys.stderr)  # nosec B602: command is read from repo-owned tools/release.json
    print(json.dumps(plan, ensure_ascii=False))
    return 0


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def release_pr_of(event: dict, cfg: dict, base: str, head: str) -> bool:
    """True for the release workflow's own pull request: release/vX.Y.Z titled "release: vX.Y.Z".

    It is opened with RELEASE_TOKEN (or GITHUB_TOKEN) by .github/workflows/auto-release.yml.
    The check keeps harnesses from bumping versions by accident; it is not an access control.
    """
    pr = event.get("pull_request") or {}
    tag = f"{cfg['tag_prefix']}{head}"
    same_repo = (pr.get("head", {}).get("repo") or {}).get("full_name") == (pr.get("base", {}).get("repo") or {}).get("full_name")
    return (
        same_repo
        and pr.get("head", {}).get("ref") == f"release/{tag}"
        and pr.get("title") == f"release: {tag}"
        and _version_key(head) > _version_key(base)
    )


def _github_event() -> dict:
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path or not Path(path).is_file():
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def is_template_bootstrap_pr(base_ref: str, root: Path, base_ver: str, head_ver: str) -> bool:
    """True only when initializing a cloned template (kind: template -> project) cleanly at 0.1.0."""
    if head_ver != "0.1.0" or base_ver == "0.1.0":
        return False
    status_path = root / "project-status.json"
    if not status_path.is_file():
        return False
    try:
        base_raw = subprocess.check_output(
            ["git", "show", f"{base_ref}:project-status.json"],
            cwd=root,
            text=True,
            stderr=subprocess.DEVNULL,
        )
        base_status = json.loads(base_raw)
        head_status = json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
        return False
    if not isinstance(base_status, dict) or not isinstance(head_status, dict):
        return False
    if base_status.get("kind") != "template" or head_status.get("kind") != "project":
        return False
    head_name = str(head_status.get("name") or "").strip()
    base_name = str(base_status.get("name") or "").strip()
    if not head_name or head_name == base_name:
        return False
    bp = head_status.get("boilerplate")
    if isinstance(bp, list):
        bp = bp[0] if bp else None
    if not isinstance(bp, dict) or not str(bp.get("repo") or "").strip():
        return False
    return True


def cmd_guard(args: argparse.Namespace) -> int:
    cfg = load_config()
    path = cfg["version_file"]["path"]
    base_text = _run("git", "show", f"{args.base}:{path}")
    base, head = read_version(cfg, text=base_text), read_version(cfg)
    if base != head and release_pr_of(_github_event(), cfg, base, head):
        print(f"Release pull request: version {base} -> {head} by the release workflow.")
        return 0
    if base != head and is_template_bootstrap_pr(args.base, REPO_ROOT, base, head):
        print(f"Template bootstrap pull request: initialized new project at v{head} from boilerplate v{base}.")
        return 0
    if base != head:
        print(
            f"::error::This pull request changes the version ({base} -> {head}). Versions are bumped only by "
            "the release workflow after the merge (HARNESS-RULES.md rule 7, Release on merge). Describe the "
            "change under the CHANGELOG's Unreleased section instead.",
        )
        return 1
    print(f"Version unchanged ({head}).")
    return 0


def tag_mismatches(cfg: dict, root: Path, tag: str) -> list[str]:
    """Why ``tag`` cannot be published from the checkout at ``root`` (empty when it can).

    The tag must be ``<prefix>MAJOR.MINOR.PATCH`` and every version field, plus the
    CHANGELOG heading, must carry exactly that version.
    """
    prefix = cfg["tag_prefix"]
    if not re.fullmatch(re.escape(prefix) + r"\d+\.\d+\.\d+", tag):
        return [f"{tag!r} is not a release tag ({prefix}MAJOR.MINOR.PATCH)"]
    version = tag[len(prefix):]
    problems: list[str] = []
    current = read_version(cfg, root)
    if current != version:
        problems.append(f"{cfg['version_file']['path']} has {current}, the tag says {version}")
    for entry in cfg["files"]:
        text = (root / entry["path"]).read_text(encoding="utf-8")
        if "regex" in entry:  # the same precedence as apply_version
            if "{version}" not in entry.get("replace", ""):
                continue  # a date-only field: nothing to compare with the tag
            matches = [m.group(0) for m in re.finditer(entry["regex"], text)]
            if not matches:
                problems.append(f"{entry['path']}: regex {entry['regex']!r} not found")
            elif any(version not in found for found in matches):
                problems.append(f"{entry['path']}: regex {entry['regex']!r} matches text without {version}")
        elif "pattern" in entry:
            if not re.search(_pattern_regex(entry["pattern"], version), text):
                problems.append(f"{entry['path']}: {entry['pattern'].replace('{version}', version)!r} not found")
    changelog = (root / cfg["changelog"]["path"]).read_text(encoding="utf-8")
    try:
        has_section = bool(changelog_section(changelog, cfg["changelog"], version).strip())
    except SystemExit:
        has_section = False
    if not has_section:
        problems.append(f"{cfg['changelog']['path']} has no section for {version}")
    return problems


def cmd_check_tag(args: argparse.Namespace) -> int:
    problems = tag_mismatches(load_config(), REPO_ROOT, args.tag)
    if problems:
        for problem in problems:
            print(f"::error::{problem}", file=sys.stderr)
        return 1
    print(f"{args.tag} matches every version field.")
    return 0


def cmd_get(args: argparse.Namespace) -> int:
    value = load_config()
    for key in args.key.split("."):
        value = value[key]
    if isinstance(value, list):
        for item in value:
            print(" ".join(str(v) for v in item.values()) if isinstance(item, dict) else item)
    else:
        print(value)
    return 0


def cmd_notes(args: argparse.Namespace) -> int:
    cfg = load_config()
    version = args.version.removeprefix(cfg["tag_prefix"])
    text = (REPO_ROOT / cfg["changelog"]["path"]).read_text(encoding="utf-8")
    sys.stdout.write(changelog_section(text, cfg["changelog"], version))
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="Pick the bump from merged PRs and update every version field")
    p.add_argument("--repo", required=True, help="owner/name of the GitHub repository")
    p.add_argument("--bump", default="auto", choices=BUMPS)
    p.set_defaults(func=cmd_prepare)
    g = sub.add_parser("guard", help="Fail if the version differs from --base")
    g.add_argument("--base", required=True, help="git ref of the pull request's base")
    g.set_defaults(func=cmd_guard)
    k = sub.add_parser("get", help="Print a value of tools/release.json")
    k.add_argument("key")
    k.set_defaults(func=cmd_get)
    c = sub.add_parser("check-tag", help="Fail unless the checkout's version fields all match a release tag")
    c.add_argument("tag")
    c.set_defaults(func=cmd_check_tag)
    n = sub.add_parser("notes", help="Print the CHANGELOG section of a version")
    n.add_argument("version")
    n.set_defaults(func=cmd_notes)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

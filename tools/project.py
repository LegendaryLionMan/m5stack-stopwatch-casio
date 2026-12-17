"""Local project status, verification, and template generation."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from functools import partial
import gzip
import html
from html.parser import HTMLParser
import importlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from typing import Any
import uuid
import zipfile
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import boilerplate_upgrade  # noqa: E402
import check_documentation  # noqa: E402
import flash_update  # noqa: E402
import render_branding  # noqa: E402
STATUS_FILE = "project-status.json"
BUG_REPORT = "03. Testing/BUG_REPORT.md"
BUG_LOG_MARKER = "<!-- project-bug-log -->"
EMPTY_BUG_LOG = """

## Active findings

| ID | Title | Severity | Status | Next action |
| --- | --- | --- | --- | --- |

## Finding details

## Debug sessions
"""
TESTING_REPORT = "03. Testing/TESTING.md"
EVIDENCE_LOG_MARKER = "<!-- project-evidence-log -->"
EMPTY_EVIDENCE_LOG = """

## Project evidence

For a new app, log evidence here for that app’s own revision.

| Date | Scope | Result |
| --- | --- | --- |
"""
STAGES = {
    "00": "00. Requirements/REQUIREMENTS.md",
    "01": "01. Planning/PLAN.md",
    "02": "02. Implementation/README.md",
    "03": "03. Testing/TESTING.md",
    "04": "04. Documentation/DEVELOPMENT.md",
    "05": "05. Go-Live/RELEASE.md",
}
MODULE_TARGETS = {
    "lvgl": "m5stack-stopwatch-lvgl",
    "power": "m5stack-stopwatch-power",
    "setup": "m5stack-stopwatch-setup",
    "setup-ap": "m5stack-stopwatch-setup-ap",
}
FIRMWARE = "02. Implementation/firmware"
HOST_TESTS = "03. Testing/host"


class QuickReference(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sections = set()
        self.references = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "h2" and attributes.get("id"):
            self.sections.add(attributes["id"])
        if tag in {"a", "img", "link", "script"}:
            attribute = "href" if tag in {"a", "link"} else "src"
            if attributes.get(attribute):
                self.references.append((tag, attributes[attribute]))


def check_owner_card(root, quick_ref="quick-reference.html"):
    card_path = Path(root) / quick_ref
    card = QuickReference()
    card.feed(card_path.read_text(encoding="utf-8"))
    if not {"controls", "usb"}.issubset(card.sections):
        raise ValueError("The owner card needs controls and USB diagnostics sections.")
    for tag, reference in card.references:
        link = urlsplit(reference)
        if link.scheme == "data":
            continue
        if link.scheme or link.netloc:
            if tag != "a":
                raise ValueError(f"The owner card needs a local asset for offline use: {reference}")
        elif link.path:
            rel = unquote(link.path)
            if not (card_path.parent / rel).is_file() and not (Path(root) / rel).is_file():
                raise ValueError(f"Broken owner card reference: {reference}")


def read_status(root):
    state = json.loads((root / STATUS_FILE).read_text(encoding="utf-8"))
    if (
        not isinstance(state, dict)
        or state.get("kind") not in ("template", "project")
        or not isinstance(state.get("stage"), str)
        or state["stage"] not in STAGES
        or any(
            not isinstance(state.get(key), str) or not state[key].strip()
            for key in ("name", "focus")
        )
    ):
        raise ValueError(f"Invalid project fields in {STATUS_FILE}.")
    if state["kind"] == "project":
        lineage_block = state.get("boilerplate")
        parsed_lineage = boilerplate_upgrade.read_lineage(state) if lineage_block is not None else None
        rev_candidates = [state.get("template_revision")]
        if lineage_block is not None:
            if parsed_lineage is None or not parsed_lineage.get("version"):
                raise ValueError(f"Invalid 'boilerplate' block in {STATUS_FILE}.")
            boilerplate_upgrade.parse_semver(parsed_lineage["version"])
            rev_candidates.append(parsed_lineage.get("revision"))
        valid_revs = [
            r for r in rev_candidates
            if isinstance(r, str) and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", r)
        ]
        if not valid_revs:
            raise ValueError(f"Record the full template revision in {STATUS_FILE}.")
    return state


def write_status(root, state):
    contents = json.dumps(state, indent=2, ensure_ascii=False) + "\n"
    with tempfile.TemporaryDirectory(dir=root) as directory:
        temporary = Path(directory) / STATUS_FILE
        temporary.write_text(contents, encoding="utf-8", newline="\n")
        temporary.replace(root / STATUS_FILE)


def check_skills_parity(root):
    agents_dir = root / ".agents/skills"
    github_dir = root / ".github/skills"
    if not agents_dir.is_dir() or not github_dir.is_dir():
        raise ValueError("Both .agents/skills and .github/skills directories are required.")
    agent_skills = sorted(p.name for p in agents_dir.iterdir() if p.is_dir())
    github_skills = sorted(p.name for p in github_dir.iterdir() if p.is_dir())
    if not agent_skills:
        raise ValueError("No skills found under .agents/skills.")
    if agent_skills != github_skills:
        raise ValueError(
            f"Skill directory mismatch between .agents/skills ({agent_skills}) and .github/skills ({github_skills})."
        )
    for skill in agent_skills:
        agent_dir = agents_dir / skill
        github_dir_skill = github_dir / skill
        if not (agent_dir / "SKILL.md").is_file() or not (github_dir_skill / "SKILL.md").is_file():
            raise ValueError(f"Missing SKILL.md for skill '{skill}'.")
        agent_files = sorted(p.relative_to(agent_dir).as_posix() for p in agent_dir.rglob("*") if p.is_file())
        github_files = sorted(p.relative_to(github_dir_skill).as_posix() for p in github_dir_skill.rglob("*") if p.is_file())
        if agent_files != github_files:
            raise ValueError(
                f"Skill file mismatch between .agents/skills/{skill} ({agent_files}) and .github/skills/{skill} ({github_files})."
            )
        for rel in agent_files:
            if (agent_dir / rel).read_bytes() != (github_dir_skill / rel).read_bytes():
                raise ValueError(f"Skill drift detected between .agents/skills and .github/skills for '{skill}/{rel}'.")


TEMPLATE_ONLY_PREFIXES = (f"{FIRMWARE}/", "03. Testing/companion/")
TEMPLATE_ONLY_FILES = {
    "04. Documentation/PROJECTS.md",
    ".github/workflows/release.yml",
    "04. Documentation/firmware-selector.html",
}


def uses_project_verification(state):
    return state.get("kind") == "project" and bool(state.get("verification"))


def project_checks(state):
    checks = state.get("verification")
    if not isinstance(checks, list) or not checks:
        raise ValueError(f"{STATUS_FILE} must list verification commands.")
    for entry in checks:
        if not isinstance(entry, dict) or entry.get("scope") not in ("host", "build"):
            raise ValueError("Each verification entry needs a host or build scope.")
        command = entry.get("command")
        if (
            not isinstance(entry.get("name"), str)
            or not entry["name"].strip()
            or not isinstance(command, list)
            or not command
            or not all(isinstance(part, str) and part for part in command)
        ):
            raise ValueError("Each verification entry needs a name and command.")
    return checks


def _resolve_executable(name):
    found = shutil.which(name)
    if found:
        return found
    for alternative in {
        "powershell": ("pwsh",),
        "pwsh": ("powershell",),
        "python": ("python3",),
        "python3": ("python",),
    }.get(name, ()):
        found = shutil.which(alternative)
        if found:
            return found
    if name in ("python", "python3"):
        return sys.executable
    raise ValueError(f"Install {name} and put it on PATH.")


def verify_project(state, native_only, root=ROOT):
    check(root)
    checks = [
        ("security audit", [sys.executable, "tools/security_audit.py"]),
        ("host tests", [sys.executable, "-B", "-m", "unittest", "discover", "-s", HOST_TESTS]),
    ]
    for entry in project_checks(state):
        if native_only and entry["scope"] == "build":
            continue
        checks.append((entry["name"], entry["command"]))
    failures = []
    for name, command in checks:
        try:
            resolved = [_resolve_executable(command[0]), *command[1:]]
            print("Running " + subprocess.list2cmdline([str(part) for part in resolved]), flush=True)
            subprocess.run(resolved, cwd=root, check=True)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            failures.append(name)
            print(f"Failed {name}: {error}", file=sys.stderr, flush=True)
    if failures:
        raise ValueError("Failed verification checks: " + ", ".join(failures))


def check(root):
    root = Path(root)
    state = read_status(root)
    quick_ref = str(state.get("quick_reference") or "quick-reference.html").strip()
    header_banner = str(state.get("header_banner") or "04. Documentation/header-banner.png").strip()
    if "companion_index" in state:
        comp_val = state["companion_index"]
        companion_req = (str(comp_val).strip(),) if isinstance(comp_val, str) and comp_val.strip() else ()
    else:
        companion_req = ("companion/index.html",)
    required = (
        "README.md",
        "AGENTS.md",
        "CLAUDE.md",
        "GEMINI.md",
        "CHANGELOG.md",
        "LICENSE",
        "SECURITY.md",
        ".editorconfig",
        quick_ref,
        BUG_REPORT,
        "platformio.ini",
        "02. Implementation/MODULES.md",
        "04. Documentation/STRUCTURE-POLICY.md",
        "04. Documentation/WRITING-GUIDE.md",
        "04. Documentation/VISUAL-GUIDE.md",
        "04. Documentation/GLOSSARY.md",
        "04. Documentation/firmware-selector.html",
        *companion_req,
        "tools/check_documentation.py",
        "tools/embed_companion.py",
        "tools/check_owner_card.py",
        "tools/lvgl_sdl_flags.py",
        "tools/lvgl_replay.py",
        "tools/security_audit.py",
        "tools/security_gate.py",
        "tools/deps_check.py",
        "tools/deps-policy.json",
        "tools/auto_release.py",
        "tools/release.json",
        "tools/firmware_budget.py",
        "tools/branding.json",
        "tools/render_branding.py",
        "tools/qa_capture.py",
        "tools/boilerplate_upgrade.py",
        "tools/boilerplate-manifest.json",
        "tools/bench_hw.py",
        "tools/build_pages_hub.py",
        "tools/release_package.py",
        "tools/flash_update.py",
        "tools/png_inspect.py",
        header_banner,
        "04. Documentation/USER_MANUAL.md",
        "04. Documentation/PROJECTS.md",
        "04. Documentation/BOILERPLATE-UPGRADES.md",
        "04. Documentation/HARDWARE-PLAYBOOK.md",
        "04. Documentation/STACK-REFERENCE.md",
        "03. Testing/companion/package.json",
        "03. Testing/companion/package-lock.json",
        "03. Testing/companion/companion.test.cjs",
        f"{HOST_TESTS}/test_verification.py",
        f"{HOST_TESTS}/test_lvgl_replay.py",
        f"{HOST_TESTS}/test_hygiene.py",
        f"{HOST_TESTS}/test_documentation.py",
        f"{HOST_TESTS}/test_boilerplate_upgrade.py",
        f"{FIRMWARE}/include/lv_conf.h",
        f"{FIRMWARE}/include/stopwatch_modules/lvgl/timer_view.h",
        *(f"{FIRMWARE}/include/stopwatch_modules/{module}.h" for module in ("display", "power", "setup", "setup_button")),
        *(f"{FIRMWARE}/src/modules/{source}.cpp" for source in (
            "display_view", "display_native", "display_esp32", "power", "setup",
        )),
        *(
            path
            for skill in (
                "stopwatch-project",
                "maintain-project-docs",
                "boilerplate-upgrade",
                "boilerplate-contribute",
                "stopwatch-quick-reference",
                "stopwatch-device-bringup",
                "stopwatch-power-telemetry",
                "stopwatch-ui-layout",
                "stopwatch-sensors-audio",
                "stopwatch-storage-safemode",
                "security-and-deps",
            )
            for path in (f".agents/skills/{skill}/SKILL.md", f".github/skills/{skill}/SKILL.md")
        ),
        ".github/copilot-instructions.md",
        ".github/CONTRIBUTING.md",
        ".github/release.yml",
        ".github/dependabot.yml",
        ".github/ISSUE_TEMPLATE/bug_report.md",
        ".github/ISSUE_TEMPLATE/feature_request.md",
        ".github/ISSUE_TEMPLATE/boilerplate_learning.md",
        ".github/ISSUE_TEMPLATE/config.yml",
        ".github/workflows/verify.yml",
        ".github/workflows/auto-release.yml",
        ".github/workflows/release.yml",
        ".github/workflows/security-scan.yml",
        ".github/workflows/deps-check.yml",
        ".github/workflows/dependency-review.yml",
        ".github/workflows/pages.yml",
        ".githooks/pre-push",
        "04. Documentation/GIT-WORKFLOW.md",
        *STAGES.values(),
    )
    if uses_project_verification(state):
        project_checks(state)
        required = tuple(
            item for item in required
            if not item.startswith(TEMPLATE_ONLY_PREFIXES) and item not in TEMPLATE_ONLY_FILES
        )
    missing = [item for item in required if not (root / item).is_file()]
    if missing:
        raise ValueError("Missing project files: " + ", ".join(missing))
    check_owner_card(root, quick_ref=quick_ref)
    check_skills_parity(root)
    doc_profile_errors = check_documentation.check_profile_consistency(root)
    if doc_profile_errors:
        raise ValueError("; ".join(doc_profile_errors))
    return state


def reset_bug_log(checkout):
    report = checkout / BUG_REPORT
    guidance, marker, _ = report.read_text(encoding="utf-8").partition(BUG_LOG_MARKER)
    if not marker:
        raise ValueError(f"Missing project bug log marker in {BUG_REPORT}.")
    report.write_text(guidance + marker + EMPTY_BUG_LOG, encoding="utf-8", newline="\n")


def reset_testing_log(checkout):
    testing = checkout / TESTING_REPORT
    guidance, marker, _ = testing.read_text(encoding="utf-8").partition(EVIDENCE_LOG_MARKER)
    if not marker:
        raise ValueError(f"Missing project evidence log marker in {TESTING_REPORT}.")
    testing.write_text(guidance + marker + EMPTY_EVIDENCE_LOG, encoding="utf-8", newline="\n")


def reset_changelog(checkout, name, revision, boilerplate_version="1.2.0"):
    today = date.today().isoformat()
    contents = "\n".join([
        "# Changelog",
        "",
        f"All notable changes to **{name}** are documented in this file.",
        "",
        "The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), "
        "and this project adheres to [Semantic Versioning](https://semver.org/).",
        "",
        "## [Unreleased]",
        "",
        f"## [v0.1.0] - {today}",
        "",
        "### Added",
        (
            f"- Initialized **{name}** from "
            f"`{boilerplate_upgrade.DEFAULT_REPO}` (`v{boilerplate_version}`, `{revision}`)."
        ),
        "- Default `LICENSE` is MIT; replace `LICENSE` and state the chosen license if distributing under different terms.",
        "",
    ])
    (checkout / "CHANGELOG.md").write_text(contents, encoding="utf-8", newline="\n")


def _split_banner_title(name: str) -> tuple[str, str]:
    words = [w for w in name.strip().split() if w]
    if len(words) >= 2:
        return " ".join(words[:-1]).upper(), words[-1].upper()
    return (words[0].upper() if words else "STOPWATCH"), ""


BOILERPLATE_ONLY_TOPICS = {"boilerplate", "template", "github-template", "ai-agents"}
_TOPIC_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,49}$")


def validate_github_topics(topics):
    if not isinstance(topics, list) or not topics:
        raise ValueError("tools/branding.json github.topics must be a non-empty list.")
    if len(topics) > 20:
        raise ValueError("GitHub allows at most 20 repository topics.")
    seen = set()
    cleaned = []
    for raw in topics:
        if not isinstance(raw, str) or not _TOPIC_RE.fullmatch(raw):
            raise ValueError(
                f"Invalid GitHub topic {raw!r}: use lowercase letters, digits, and hyphens (max 50 chars)."
            )
        if raw not in seen:
            seen.add(raw)
            cleaned.append(raw)
    return cleaned


def build_branch_protection_payload(required_check: str = "merge-ready") -> dict:
    """Return solo-owner safe main branch protection payload requiring CI status check."""
    return {
        "required_status_checks": {
            "strict": True,
            "contexts": [required_check],
        },
        "enforce_admins": True,
        "required_pull_request_reviews": {
            "dismiss_stale_reviews": False,
            "require_code_owner_reviews": False,
            "required_approving_review_count": 0,
        },
        "restrictions": None,
        "allow_force_pushes": False,
        "allow_deletions": False,
        "required_conversation_resolution": False,
    }


def _resolve_github_slug(root: Path, repo: str | None) -> str:
    if repo:
        return repo
    proc = subprocess.run(
        ["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    slug = proc.stdout.strip()
    if not slug:
        raise ValueError("Could not resolve GitHub owner/repo; pass --repo explicitly.")
    return slug


def sync_github_metadata(
    root=ROOT,
    *,
    repo=None,
    dry_run=False,
    enable_delete_branch=True,
    enable_discussions=False,
    enable_codeql=False,
    enable_security=False,
    protect_main=False,
    required_check="merge-ready",
):
    branding = render_branding.load_branding_config(Path(root) / "tools" / "branding.json")
    gh_cfg = branding.get("github") or {}
    description = str(gh_cfg.get("description") or "").strip()
    homepage = str(gh_cfg.get("homepage") or "").strip()
    topics = validate_github_topics(gh_cfg.get("topics") or [])
    if not description:
        raise ValueError("tools/branding.json github.description is required.")

    cmd = ["gh", "repo", "edit"]
    if repo:
        cmd.append(repo)
    cmd.extend(["--description", description])
    if homepage:
        cmd.extend(["--homepage", homepage])
    if enable_delete_branch:
        cmd.append("--delete-branch-on-merge")
    if enable_discussions:
        cmd.append("--enable-discussions")
    for topic in topics:
        cmd.extend(["--add-topic", topic])

    protection_payload = build_branch_protection_payload(required_check) if protect_main else None
    codeql_payload = {"state": "configured", "query_suite": "default"} if (enable_codeql or enable_security) else None

    plan = {
        "repo": repo or "<current>",
        "description": description,
        "homepage": homepage,
        "topics": topics,
        "delete_branch_on_merge": enable_delete_branch,
        "enable_discussions": enable_discussions,
        "enable_codeql": enable_codeql or enable_security,
        "enable_security": enable_security,
        "codeql_default_setup": codeql_payload,
        "protect_main": protect_main,
        "branch_protection": protection_payload,
        "command": cmd,
    }
    if not dry_run:
        subprocess.run(cmd, cwd=root, check=True)
        slug = _resolve_github_slug(Path(root), repo) if (protect_main or enable_codeql or enable_security) else None
        if protect_main and protection_payload is not None and slug:
            subprocess.run(
                ["gh", "api", "-X", "PUT", f"repos/{slug}/branches/main/protection", "--input", "-"],
                cwd=root,
                input=json.dumps(protection_payload),
                text=True,
                check=True,
            )
        if enable_security and slug:
            plan["security_sync"] = boilerplate_upgrade.enable_repo_security(slug)
        elif enable_codeql and codeql_payload is not None and slug:
            subprocess.run(
                ["gh", "api", "-X", "PATCH", f"repos/{slug}/code-scanning/default-setup", "--input", "-"],
                cwd=root,
                input=json.dumps(codeql_payload),
                text=True,
                check=True,
            )
    return plan


def _refresh_banner(root, branding_path):
    checker = Path(root) / "tools" / "check_visuals.py"
    if checker.is_file() and (checker.parent / "screen-map.json").is_file():
        subprocess.run([sys.executable, str(checker), "--render-banner"], cwd=root, check=True)
    else:
        render_branding.render_banner(
            config_path=branding_path, out_path=Path(root) / "04. Documentation" / "header-banner.png"
        )


def bump_version(root: Path, version: str, *, skip_banner: bool = False) -> dict:
    """Atomically sync version in tools/branding.json, README.md, and header-banner.png."""
    root = Path(root).resolve()
    norm = boilerplate_upgrade.normalize_version(version)
    branding_path = root / "tools" / "branding.json"
    cfg = render_branding.load_branding_config(branding_path)
    cfg["version"] = norm
    pills = list(cfg.get("pills") or [])
    updated_pills = []
    matched_pill = False
    for pill in pills:
        item = dict(pill)
        label = str(item.get("label", ""))
        new_label = re.sub(r"\bv\d+\.\d+\.\d+\b", f"v{norm}", label)
        if new_label != label:
            matched_pill = True
        item["label"] = new_label
        updated_pills.append(item)
    if not matched_pill and updated_pills:
        updated_pills[-1] = {"label": f"v{norm} · MIT", "tone": updated_pills[-1].get("tone", "gold")}
    cfg["pills"] = updated_pills
    branding_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    readme_path = root / "README.md"
    if readme_path.is_file():
        readme = readme_path.read_text(encoding="utf-8")
        readme = re.sub(r"release-v\d+\.\d+\.\d+-", f"release-v{norm}-", readme)
        readme = re.sub(r"Release v\d+\.\d+\.\d+", f"Release v{norm}", readme)
        readme = re.sub(r"/releases/tag/v\d+\.\d+\.\d+", f"/releases/tag/v{norm}", readme)
        readme = re.sub(r"\[`v\d+\.\d+\.\d+`\]", f"[`v{norm}`]", readme)
        readme_path.write_text(readme, encoding="utf-8", newline="\n")

    banner_rendered = False
    if not skip_banner:
        _refresh_banner(root, branding_path)
        banner_rendered = True

    return {
        "version": norm,
        "branding_updated": True,
        "readme_updated": readme_path.is_file(),
        "banner_rendered": banner_rendered,
    }


def _detect_project_repo_slug(checkout: Path, explicit_repo: str | None = None) -> str | None:
    if explicit_repo and "/" in explicit_repo.strip():
        cand = explicit_repo.strip()
        if cand != boilerplate_upgrade.DEFAULT_REPO:
            return cand
    if (checkout / ".git").exists():
        try:
            url = subprocess.check_output(
                ["git", "remote", "get-url", "origin"],
                cwd=checkout,
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            slug = _parse_github_slug_from_url(url)
            if slug and slug not in {
                boilerplate_upgrade.DEFAULT_REPO,
                "LegendaryLionMan/m5stack-stopwatch-template",
            }:
                return slug
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def _rewrite_readme_identity(
    readme: str,
    *,
    name: str,
    project_repo: str | None,
) -> str:
    readme = re.sub(
        r'<h1 align="center">.*?</h1>',
        f'<h1 align="center">{html.escape(name)}</h1>',
        readme,
        count=1,
        flags=re.DOTALL,
    )
    readme = re.sub(r"release-v\d+\.\d+\.\d+-", "release-v0.1.0-", readme)
    readme = re.sub(r"Release v\d+\.\d+\.\d+", "Release v0.1.0", readme)
    readme = re.sub(r"/releases/tag/v\d+\.\d+\.\d+", "/releases/tag/v0.1.0", readme)
    readme = re.sub(r"\[`v\d+\.\d+\.\d+`\]", "[`v0.1.0`]", readme)

    bp_repo = boilerplate_upgrade.DEFAULT_REPO
    if project_repo and "/" in project_repo:
        owner, slug = project_repo.split("/", 1)
        pages_url = f"https://{owner.lower()}.github.io/{slug}/"
        readme = readme.replace(
            f"https://legendarylionman.github.io/legendarylionman-m5stack-stopwatch-boilerplate/",
            pages_url,
        )
        # Preserve explicit boilerplate lineage attribution lines while rewriting project URLs.
        rewritten_lines: list[str] = []
        for line in readme.splitlines(keepends=True):
            if "Use this template" in line or "boilerplate" in line.lower() and (
                "CHANGELOG.md" in line or "BOILERPLATE-UPGRADES.md" in line or "new?template_name" in line
            ):
                rewritten_lines.append(line)
            else:
                rewritten_lines.append(
                    line.replace(bp_repo, project_repo).replace(
                        "LegendaryLionMan/m5stack-stopwatch-template", project_repo
                    )
                )
        readme = "".join(rewritten_lines)
    else:
        # Unknown remote: unwrap release/CI badges linking to boilerplate & omit stale Pages URL.
        readme = re.sub(
            rf'<a href="https://github\.com/{re.escape(bp_repo)}/(?:releases|actions)[^"]*">(<img [^>]+>)</a>',
            r"\1",
            readme,
        )
        readme = re.sub(
            rf'\[`v0\.1\.0`\]\(https://github\.com/{re.escape(bp_repo)}/releases/tag/v0\.1\.0\)',
            "`v0.1.0`",
            readme,
        )
        readme = readme.replace(
            "https://legendarylionman.github.io/legendarylionman-m5stack-stopwatch-boilerplate/",
            "#quick-start",
        )
    return readme


def _reset_branding_and_readme(
    checkout: Path,
    name: str,
    *,
    skip_banner: bool = False,
    repo: str | None = None,
) -> None:
    project_repo = _detect_project_repo_slug(checkout, explicit_repo=repo)
    title_white, title_gold = _split_banner_title(name)
    branding_path = checkout / "tools" / "branding.json"
    cfg = render_branding.load_branding_config(branding_path)
    cfg["eyebrow"] = f"{name.upper()} · M5STACK STOPWATCH C152"
    cfg["title_white"] = title_white
    cfg["title_gold"] = title_gold
    cfg["subtitle"] = "M5Stack StopWatch C152 Application"
    cfg["description"] = (
        f"Custom ESP32-S3R8 StopWatch firmware, native tests, and offline setup companion for {name}."
    )
    cfg["version"] = "0.1.0"
    pills = list(cfg.get("pills") or [])
    if pills:
        pills[-1] = {"label": "v0.1.0 · MIT", "tone": pills[-1].get("tone", "gold")}
        cfg["pills"] = pills
    gh_cfg = dict(cfg.get("github") or {})
    base_topics = [t for t in (gh_cfg.get("topics") or []) if t not in BOILERPLATE_ONLY_TOPICS]
    if not base_topics:
        base_topics = ["m5stack", "m5stack-stopwatch", "esp32-s3", "lvgl", "platformio", "smartwatch"]
    gh_cfg["description"] = (
        f"{name} — M5Stack StopWatch C152 (ESP32-S3R8 · 468×468 AMOLED) firmware and offline setup companion."
    )
    gh_cfg["topics"] = base_topics
    if project_repo:
        owner, slug = project_repo.split("/", 1)
        gh_cfg["repo"] = project_repo
        gh_cfg["homepage"] = f"https://{owner.lower()}.github.io/{slug}/"
    else:
        gh_cfg.pop("repo", None)
        gh_cfg["homepage"] = ""
    cfg["github"] = gh_cfg
    branding_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    readme_path = checkout / "README.md"
    if readme_path.is_file():
        readme = readme_path.read_text(encoding="utf-8")
        readme = _rewrite_readme_identity(readme, name=name, project_repo=project_repo)
        readme_path.write_text(readme, encoding="utf-8", newline="\n")

    if not skip_banner:
        try:
            _refresh_banner(checkout, branding_path)
        except (ImportError, OSError, ValueError, subprocess.SubprocessError) as error:
            print(
                f"Warning: could not re-render header-banner.png ({error}). "
                "Run `python tools/render_branding.py` in an environment with Chrome/Edge or Playwright.",
                file=sys.stderr,
            )


def _is_offline(offline: bool = False) -> bool:
    if offline:
        return True
    return os.environ.get("STOPWATCH_OFFLINE", "").strip().lower() in ("1", "true", "yes")


def _parse_github_slug_from_url(url: str) -> str | None:
    match = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?$", url.strip(), re.IGNORECASE)
    return match.group(1) if match else None


def check_remote_main_freshness(
    root: Path = ROOT,
    *,
    offline: bool = False,
    remote: str = "origin",
    branch: str = "main",
    timeout: int = 8,
) -> dict:
    root = Path(root).resolve()
    if _is_offline(offline):
        return {
            "status": "offline",
            "remote": remote,
            "branch": branch,
            "head_sha": "",
            "remote_sha": "",
            "behind": False,
            "detail": "Skipped online remote check (offline mode).",
        }
    if not (root / ".git").exists():
        return {
            "status": "no-git",
            "remote": remote,
            "branch": branch,
            "head_sha": "",
            "remote_sha": "",
            "behind": False,
            "detail": "Not a Git checkout.",
        }
    try:
        head_sha = subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=root,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return {
            "status": "unborn",
            "remote": remote,
            "branch": branch,
            "head_sha": "",
            "remote_sha": "",
            "behind": False,
            "detail": "No local HEAD commit yet.",
        }
    try:
        subprocess.check_output(
            ["git", "remote", "get-url", remote],
            cwd=root,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return {
            "status": "no-remote",
            "remote": remote,
            "branch": branch,
            "head_sha": head_sha,
            "remote_sha": "",
            "behind": False,
            "detail": f"No Git remote named '{remote}'.",
        }
    try:
        proc = subprocess.run(
            ["git", "ls-remote", "--heads", remote, f"refs/heads/{branch}"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return {
            "status": "unavailable",
            "remote": remote,
            "branch": branch,
            "head_sha": head_sha,
            "remote_sha": "",
            "behind": False,
            "detail": f"Could not reach online {remote}/{branch}.",
        }
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        return {
            "status": "unborn",
            "remote": remote,
            "branch": branch,
            "head_sha": head_sha,
            "remote_sha": "",
            "behind": False,
            "detail": f"Remote {remote}/{branch} does not exist yet.",
        }
    remote_sha = lines[0].split()[0]
    if remote_sha == head_sha:
        return {
            "status": "up-to-date",
            "remote": remote,
            "branch": branch,
            "head_sha": head_sha,
            "remote_sha": remote_sha,
            "behind": False,
            "detail": f"HEAD matches online {remote}/{branch} ({remote_sha[:7]}).",
        }
    anc = subprocess.run(
        ["git", "merge-base", "--is-ancestor", remote_sha, head_sha],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if anc.returncode == 0:
        return {
            "status": "ahead",
            "remote": remote,
            "branch": branch,
            "head_sha": head_sha,
            "remote_sha": remote_sha,
            "behind": False,
            "detail": f"Branch includes online {remote}/{branch} ({remote_sha[:7]}).",
        }
    return {
        "status": "behind",
        "remote": remote,
        "branch": branch,
        "head_sha": head_sha,
        "remote_sha": remote_sha,
        "behind": True,
        "detail": (
            f"BEHIND online {remote}/{branch} ({remote_sha[:7]} vs HEAD {head_sha[:7]}); "
            f"run `git fetch {remote} && git pull --ff-only` (or rebase)."
        ),
    }


def check_online_in_work_issues(
    root: Path = ROOT,
    *,
    offline: bool = False,
    timeout: int = 8,
) -> dict:
    root = Path(root).resolve()
    if _is_offline(offline):
        return {"status": "offline", "repo": "", "issues": []}
    if not (root / ".git").exists():
        return {"status": "no-git", "repo": "", "issues": []}
    try:
        origin_url = subprocess.check_output(
            ["git", "remote", "get-url", "origin"],
            cwd=root,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return {"status": "no-remote", "repo": "", "issues": []}
    slug = _parse_github_slug_from_url(origin_url)
    if not slug:
        return {"status": "no-github-remote", "repo": "", "issues": []}
    try:
        proc = subprocess.run(
            ["gh", "issue", "list", "--repo", slug, "--label", "in-work", "--state", "open", "--json", "number,title,url"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True,
        )
        issues = json.loads(proc.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
        return {"status": "unavailable", "repo": slug, "issues": []}
    return {"status": "ok", "repo": slug, "issues": issues}


def online_sync_report(
    root: Path = ROOT,
    *,
    offline: bool = False,
    remote_url: str | None = None,
) -> dict:
    root = Path(root).resolve()
    eff_offline = _is_offline(offline)
    remote_main = check_remote_main_freshness(root, offline=eff_offline)
    try:
        bp_info = boilerplate_upgrade.get_version_info(root, offline=eff_offline, remote_url=remote_url)
    except (OSError, ValueError):
        bp_info = None
    github_locks = check_online_in_work_issues(root, offline=eff_offline)
    return {
        "offline": eff_offline,
        "remote_main": remote_main,
        "boilerplate": bp_info,
        "github_locks": github_locks,
    }


def _print_online_sync_lines(online: dict, state: dict | None = None) -> None:
    rm = online.get("remote_main") or {}
    if rm:
        status = rm.get("status")
        detail = rm.get("detail") or status
        prefix = "WARNING — " if rm.get("behind") else ""
        print(f"{prefix}Online {rm.get('remote', 'origin')}/{rm.get('branch', 'main')}: {detail}")
    bp = online.get("boilerplate")
    if isinstance(bp, dict):
        cur = bp.get("current_version")
        latest = bp.get("latest_version")
        st = bp.get("status")
        if st == "update-available":
            hint = "run `python tools/project.py upgrade --check`" if (state or {}).get("kind") == "project" else "sync local main/tags"
            print(f"WARNING — Online boilerplate: v{cur or 'untracked'} -> v{latest} available ({hint}).")
        elif latest:
            print(f"Online boilerplate ({bp.get('boilerplate_repo')}): v{cur or 'untracked'} vs latest v{latest} ({st}).")
        elif st == "offline":
            print(f"Online boilerplate ({bp.get('boilerplate_repo')}): v{cur or 'untracked'} (offline).")
        else:
            print(f"Online boilerplate ({bp.get('boilerplate_repo')}): v{cur or 'untracked'} ({st}).")
    gh_locks = online.get("github_locks") or {}
    for issue in gh_locks.get("issues") or []:
        print(f"IN WORK (GitHub #{issue.get('number')}): {issue.get('title')} — {issue.get('url')}")


def show_status(state, root=ROOT, *, offline=False, remote_url=None):
    document = STAGES[state["stage"]]
    print(state["name"])
    print(f"Stage: {document.split('/')[0]}")
    print(f"Focus: {state['focus']}")
    print(f"Read: {document}")
    parsed_lineage = boilerplate_upgrade.read_lineage(state) if isinstance(state, dict) else None
    if parsed_lineage and parsed_lineage.get("version"):
        short_rev = str(parsed_lineage.get("revision") or "")[:10]
        sync_note = f", synced {parsed_lineage['synced_at']}" if parsed_lineage.get("synced_at") else ""
        print(f"Boilerplate: {parsed_lineage['repo']} v{parsed_lineage['version']} ({short_rev}{sync_note})")
    elif "template_revision" in state:
        print(f"Template revision: {state['template_revision']}")
    for label, info in lock_status_summary(Path(root)).items():
        if info and not info.get("expired"):
            print(f"IN WORK ({label}): locked by {info.get('owner')} until {info.get('expires_at')} — {info.get('note')}")
    _print_online_sync_lines(online_sync_report(Path(root), offline=offline, remote_url=remote_url), state=state)


def lock_file_path(root: Path, *, hardware: bool = False, hw_lock_path: Path | None = None) -> Path:
    if hardware:
        return hw_lock_path or (Path.home() / ".stopwatch-hw.lock.json")
    return Path(root).resolve() / ".tmp" / "llm.lock.json"


def _parse_utc(ts: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def read_lock(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    exp = _parse_utc(str(data.get("expires_at") or ""))
    expired = bool(exp and datetime.now(timezone.utc) > exp)
    out = dict(data)
    out["expired"] = expired
    out["path"] = str(path)
    return out


def lock_status_summary(root: Path, *, hw_lock_path: Path | None = None) -> dict[str, dict | None]:
    return {
        "repo": read_lock(lock_file_path(root, hardware=False)),
        "hardware": read_lock(lock_file_path(root, hardware=True, hw_lock_path=hw_lock_path)),
    }


def _parse_issue_number(ref: Any) -> int | None:
    if isinstance(ref, int):
        return ref
    text = str(ref or "").strip()
    if text.isdigit():
        return int(text)
    match = re.search(r"/issues/(\d+)$", text)
    return int(match.group(1)) if match else None


def _write_lock_exclusive(path: Path, payload: dict) -> None:
    data = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def acquire_lock(
    root: Path,
    *,
    owner: str,
    note: str = "",
    ttl_minutes: int = 120,
    hardware: bool = False,
    force: bool = False,
    github: bool = False,
    repo: str | None = None,
    hw_lock_path: Path | None = None,
    lease_id: str | None = None,
    renew: bool = False,
) -> dict:
    owner_clean = owner.strip()
    if not owner_clean:
        raise ValueError("Pass --owner <agent-or-name> to acquire an In-Work lock.")
    if ttl_minutes <= 0:
        raise ValueError("--ttl must be positive minutes.")
    path = lock_file_path(root, hardware=hardware, hw_lock_path=hw_lock_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    scope = "hardware" if hardware else "repo"

    now = datetime.now(timezone.utc).replace(microsecond=0)
    expires = now + timedelta(minutes=ttl_minutes)
    active_lease = lease_id.strip() if lease_id else uuid.uuid4().hex
    payload: dict[str, Any] = {
        "scope": scope,
        "owner": owner_clean,
        "lease_id": active_lease,
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "note": note.strip() or ("Active physical watch session" if hardware else "Active LLM session"),
        "created_at": now.isoformat().replace("+00:00", "Z"),
        "expires_at": expires.isoformat().replace("+00:00", "Z"),
    }

    if renew:
        existing = read_lock(path)
        if not existing:
            raise ValueError(f"Cannot renew: no active {scope} lock at {path}.")
        if existing.get("expired"):
            raise ValueError(f"Cannot renew expired {scope} lock; acquire a fresh lock.")
        if existing.get("owner") != owner_clean or not lease_id or existing.get("lease_id") != lease_id:
            raise ValueError(f"Cannot renew {scope} lock: owner or lease_id mismatch.")
        renewed = dict(existing)
        renewed.pop("expired", None)
        renewed.pop("path", None)
        renewed["expires_at"] = expires.isoformat().replace("+00:00", "Z")
        if note.strip():
            renewed["note"] = note.strip()
        tmp = path.parent / f".tmp-lock-{uuid.uuid4().hex[:8]}"
        tmp.write_text(json.dumps(renewed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        tmp.replace(path)
        renewed["path"] = str(path)
        return renewed

    acquired = False
    for _ in range(4):
        try:
            _write_lock_exclusive(path, payload)
            acquired = True
            break
        except FileExistsError:
            existing = read_lock(path)
            if existing is None:
                try:
                    path.unlink()
                    continue
                except OSError:
                    continue
            if existing.get("expired") or force:
                stale_tag = f".tmp-stale-{uuid.uuid4().hex[:8]}"
                stale_tmp = path.parent / stale_tag
                try:
                    path.replace(stale_tmp)
                    stale_tmp.unlink(missing_ok=True)
                    continue
                except FileNotFoundError:
                    continue
                except OSError as error:
                    raise ValueError(f"Concurrent lock contention on {path}: {error}") from error
            raise ValueError(
                f"Blocked: {'C152 hardware' if hardware else 'repository'} is IN WORK by "
                f"{existing.get('owner')} (lease {existing.get('lease_id', 'legacy')}) on "
                f"{existing.get('host')} until {existing.get('expires_at')} "
                f"({existing.get('note') or 'no note'}). Wait or pass --force."
            )

    if not acquired:
        raise ValueError(f"Blocked: could not exclusively acquire lock at {path} due to concurrent claims.")

    if github:
        try:
            slug = _resolve_github_slug(Path(root), repo)
            subprocess.run(
                [
                    "gh", "label", "create", "in-work", "--repo", slug,
                    "--color", "d93f0b",
                    "--description", "Actively locked by an AI agent or developer session",
                    "--force",
                ],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            )
            issue_url = subprocess.check_output(
                [
                    "gh", "issue", "create", "--repo", slug,
                    "--label", "in-work",
                    "--title", f"[IN WORK] {payload['note']} ({owner_clean})",
                    "--body", (
                        f"Locked by `{owner_clean}` on `{payload['host']}` until `{payload['expires_at']}`.\n\n"
                        f"<!-- lock-lease:{payload['lease_id']} scope:{scope} -->\n"
                        "Another agent or contributor should coordinate before editing or flashing."
                    ),
                ],
                cwd=root,
                text=True,
            ).strip()
            payload["github_repo"] = slug
            payload["github_issue"] = issue_url
            issue_num = _parse_issue_number(issue_url)
            if issue_num is not None:
                payload["github_issue_number"] = issue_num
            tmp = path.parent / f".tmp-lock-{uuid.uuid4().hex[:8]}"
            tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
            tmp.replace(path)
        except Exception:
            path.unlink(missing_ok=True)
            raise

    payload["path"] = str(path)
    return payload


def release_lock(
    root: Path,
    *,
    owner: str | None = None,
    lease_id: str | None = None,
    hardware: bool = False,
    github: bool = False,
    repo: str | None = None,
    force: bool = False,
    hw_lock_path: Path | None = None,
) -> dict:
    path = lock_file_path(root, hardware=hardware, hw_lock_path=hw_lock_path)
    existing = read_lock(path)
    if existing and not force:
        if lease_id and existing.get("lease_id") != lease_id:
            raise ValueError(
                f"Lock release refused: lease_id mismatch (held by {existing.get('owner')})."
            )
        if owner and existing.get("owner") != owner.strip():
            raise ValueError(
                f"Lock release refused: held by {existing.get('owner')}, not {owner.strip()}."
            )

    closed_issues: list[int] = []
    if github and existing:
        issue_num = _parse_issue_number(existing.get("github_issue_number") or existing.get("github_issue"))
        if issue_num is not None:
            slug = str(existing.get("github_repo") or "").strip() or _resolve_github_slug(Path(root), repo)
            try:
                subprocess.run(
                    [
                        "gh", "issue", "close", str(issue_num), "--repo", slug,
                        "--comment", f"Session finished; In-Work lock ({existing.get('lease_id', 'local')}) released.",
                    ],
                    cwd=root,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                closed_issues.append(issue_num)
            except (OSError, subprocess.SubprocessError) as error:
                retry_state = dict(existing)
                retry_state.pop("expired", None)
                retry_state.pop("path", None)
                retry_state["pending_github_close"] = True
                retry_state["github_close_error"] = str(error)
                retry_state["github_close_retry_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
                tmp = path.parent / f".tmp-lock-{uuid.uuid4().hex[:8]}"
                tmp.write_text(json.dumps(retry_state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
                tmp.replace(path)
                raise ValueError(
                    f"Failed to close stored In-Work GitHub issue #{issue_num}; lock retained for retry: {error}"
                ) from error

    removed = False
    if path.is_file():
        path.unlink()
        removed = True
    elif not force and existing is None:
        return {"released": False, "path": str(path), "closed_issues": closed_issues}
    return {"released": removed, "path": str(path), "closed_issues": closed_issues}


def run(command):
    print("Running " + subprocess.list2cmdline([str(part) for part in command]), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def build_folder():
    return Path(os.environ.get("PLATFORMIO_BUILD_DIR", ROOT / ".pio" / "build"))


def check_embedded_companion():
    header = build_folder() / MODULE_TARGETS["setup-ap"] / "stopwatch_companion_html.h"
    generated = header.read_text(encoding="utf-8")
    encoded = bytes(int(byte, 16) for byte in re.findall(r"\b0x([0-9a-f]{2})\b", generated))
    companion = (ROOT / "companion/index.html").read_text(encoding="utf-8")
    if gzip.decompress(encoded) != companion.encode("utf-8"):
        raise ValueError("The embedded setup page differs from the desktop companion.")
    print("The embedded setup page matches the desktop companion.")


def _require_pio(pio: str | None) -> str:
    if not pio:
        raise ValueError("Install PlatformIO Core and put pio on PATH.")
    return pio


def _run_pio(pio: str | None, args: list[str]) -> None:
    run([_require_pio(pio), *args])


def verify_lvgl_replay(pio, capture_dir=None):
    _run_pio(pio, ["run", "-e", "native-lvgl"])
    program = "program.exe" if os.name == "nt" else "program"
    executable = build_folder() / "native-lvgl" / program
    if capture_dir is not None:
        target = Path(capture_dir).expanduser().resolve()
        target.mkdir(parents=True, exist_ok=True)
        run([sys.executable, "tools/lvgl_replay.py", executable, target])
        return
    with tempfile.TemporaryDirectory(prefix="stopwatch-lvgl-") as scratch:
        run([sys.executable, "tools/lvgl_replay.py", executable, scratch])


def verify_companion_browser():
    node = shutil.which("node")
    if not node:
        raise ValueError("Install Node.js to run the companion browser checks.")
    run([node, "--test", "03. Testing/companion/companion.test.cjs"])


def verify_firmware(pio, environment):
    _run_pio(pio, ["run", "-e", environment])
    if environment == MODULE_TARGETS["setup-ap"]:
        check_embedded_companion()


def verify(native_only, modules, capture_dir=None):
    check(ROOT)
    pio = shutil.which("pio") or shutil.which("platformio")
    checks = [
        ("security audit", partial(run, [sys.executable, "tools/security_audit.py"])),
        ("offline security gate", partial(run, [sys.executable, "tools/security_gate.py", "--profile", "stopwatch", "--offline", "--fail-on", "high"])),
        ("verification workflow", partial(run, [sys.executable, "-B", "-m", "unittest", "discover", "-s", HOST_TESTS])),
        ("native timer tests", partial(_run_pio, pio, ["test", "-e", "native"])),
        ("native console demo", partial(_run_pio, pio, ["run", "-e", "native", "-t", "exec"])),
    ]
    if "lvgl" in modules:
        checks.append(("LVGL replay", partial(verify_lvgl_replay, pio, capture_dir)))
    if {"setup", "setup-ap"}.intersection(modules):
        checks.extend((
            ("owner card", partial(run, [sys.executable, "tools/check_owner_card.py"])),
            ("companion browser", verify_companion_browser),
        ))
    if not native_only:
        targets = ["m5stack-stopwatch"]
        targets.extend(target for module, target in MODULE_TARGETS.items() if module in modules)
        checks.extend((target, partial(verify_firmware, pio, target)) for target in targets)

    failures = []
    for name, check_one in checks:
        try:
            check_one()
        except (OSError, ValueError, subprocess.SubprocessError, EOFError) as error:
            failures.append(name)
            print(f"Failed {name}: {error}", file=sys.stderr, flush=True)
    if failures:
        raise ValueError("Failed verification checks: " + ", ".join(failures))


def _probe_command(command):
    try:
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=10, check=True)
        return proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else "ok"
    except (OSError, subprocess.SubprocessError):
        return None


def doctor_report(root=ROOT, *, offline=False, remote_url=None):
    root = Path(root).resolve()
    layout_ok = True
    layout_error = None
    state = None
    try:
        state = check(root)
    except (OSError, ValueError) as error:
        layout_ok = False
        layout_error = str(error)

    security_audit = importlib.import_module("security_audit")
    findings = security_audit.scan_repo(root)

    hooks_path = None
    if (root / ".git").exists():
        try:
            hooks_path = subprocess.check_output(
                ["git", "config", "--local", "--get", "core.hooksPath"],
                cwd=root, text=True, stderr=subprocess.DEVNULL,
            ).strip()
        except subprocess.SubprocessError:
            hooks_path = None

    browser = None
    try:
        check_owner_card_mod = importlib.import_module("check_owner_card")
        browser = check_owner_card_mod.browser_path()
    except (ImportError, OSError, ValueError):
        browser = None

    pio = shutil.which("pio") or shutil.which("platformio")
    gxx = shutil.which("g++")
    pkg_config = shutil.which("pkg-config")
    sdl2_version = _probe_command([pkg_config, "--modversion", "sdl2"]) if pkg_config else None
    node = shutil.which("node")

    stale_boilerplate_repo = None
    if isinstance(state, dict):
        parsed_lineage = boilerplate_upgrade.read_lineage(state)
        if parsed_lineage and parsed_lineage.get("stale_repo"):
            stale_boilerplate_repo = parsed_lineage.get("recorded_repo")

    return {
        "root": str(root),
        "python": sys.version.split()[0],
        "git": _probe_command(["git", "--version"]),
        "hooks_path": hooks_path,
        "push_guard_active": hooks_path == ".githooks",
        "project_status": state,
        "stale_boilerplate_repo": stale_boilerplate_repo,
        "active_locks": {k: v for k, v in lock_status_summary(root).items() if v and not v.get("expired")},
        "online": online_sync_report(root, offline=offline, remote_url=remote_url),
        "layout_ok": layout_ok,
        "layout_error": layout_error,
        "security_audit_findings": len(findings),
        "toolchains": {
            "pio": pio,
            "g++": gxx,
            "pkg_config": pkg_config,
            "sdl2": sdl2_version,
            "node": node,
            "companion_node_modules": (root / "03. Testing/companion/node_modules").is_dir(),
            "browser": browser,
        },
    }


def print_doctor(report):
    print(f"StopWatch Doctor — {report['root']}")
    print(f"Python: {report['python']} | Git: {report['git'] or 'missing'}")
    hooks_value = report["hooks_path"] or "unset"
    guard_status = "enabled" if report["push_guard_active"] else f"not active ({hooks_value})"
    print(f"Push guard (.githooks): {guard_status}")
    if report["project_status"]:
        st = report["project_status"]
        print(f"Stage: {st['stage']} ({st['kind']}) — {st['focus']}")
    if report.get("stale_boilerplate_repo"):
        print(
            f"Warning: stale boilerplate.repo `{report['stale_boilerplate_repo']}` in {STATUS_FILE}; "
            f"update to `{boilerplate_upgrade.DEFAULT_REPO}`."
        )
    for label, info in (report.get("active_locks") or {}).items():
        print(
            f"IN WORK ({label}): locked by {info.get('owner')} until {info.get('expires_at')} "
            f"({info.get('note') or 'no note'})"
        )
    _print_online_sync_lines(report.get("online") or {}, state=report.get("project_status"))
    print(f"Layout & skill parity: {'OK' if report['layout_ok'] else 'FAILED: ' + str(report['layout_error'])}")
    print(f"Security audit: {report['security_audit_findings']} finding(s)")
    tools_info = report["toolchains"]
    print("Optional & firmware toolchains:")
    print(f"  pio: {'found' if tools_info['pio'] else 'missing (required for firmware/native C++ builds)'}")
    print(f"  g++: {'found' if tools_info['g++'] else 'missing (required for native tests/SDL preview)'}")
    print(f"  sdl2 (pkg-config): {tools_info['sdl2'] or 'missing (required for --module lvgl)'}")
    print(f"  node: {'found' if tools_info['node'] else 'missing (required for --module setup browser tests)'}")
    print(f"  companion node_modules: {'installed' if tools_info['companion_node_modules'] else 'not installed (run npm --prefix \"03. Testing/companion\" ci)'}")
    print(f"  Chrome/Edge: {'found' if tools_info['browser'] else 'missing (required for owner card & companion tests)'}")


def _boilerplate_version_for(root: Path) -> str:
    branding = root / "tools" / "branding.json"
    if branding.is_file():
        data = json.loads(branding.read_text(encoding="utf-8"))
        ver = data.get("version")
        if isinstance(ver, str) and ver.strip():
            return boilerplate_upgrade.normalize_version(ver)
    return "1.2.0"


def _resolve_upstream_boilerplate_sha(
    root: Path,
    boilerplate_version: str,
    *,
    offline: bool = False,
    remote_url: str | None = None,
) -> str | None:
    if offline:
        return None
    tag = f"v{boilerplate_upgrade.normalize_version(boilerplate_version)}"
    urls = [remote_url] if remote_url else [boilerplate_upgrade._remote_url_for(boilerplate_upgrade.DEFAULT_REPO)]
    for url in urls:
        if not url:
            continue
        try:
            proc = subprocess.run(
                ["git", "ls-remote", "--tags", url, f"refs/tags/{tag}^{{}}", f"refs/tags/{tag}"],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=10,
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
            if peeled or direct:
                return peeled or direct
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def _initialize_project_tree(
    checkout: Path,
    name: str,
    revision: str,
    boilerplate_version: str,
    *,
    skip_banner: bool = False,
    init_git: bool = False,
    repo: str | None = None,
) -> None:
    write_status(checkout, {
        "name": name,
        "kind": "project",
        "stage": "00",
        "focus": "Define the smallest user flow and its acceptance criteria.",
        "template_revision": revision,
        "boilerplate": {
            "repo": boilerplate_upgrade.DEFAULT_REPO,
            "version": boilerplate_version,
            "revision": revision,
            "synced_at": date.today().isoformat(),
        },
    })
    reset_bug_log(checkout)
    reset_testing_log(checkout)
    reset_changelog(checkout, name, revision, boilerplate_version)
    fleet_wf = checkout / ".github" / "workflows" / "fleet-check.yml"
    if fleet_wf.is_file():
        fleet_wf.unlink()
    release_wf = checkout / ".github" / "workflows" / "release.yml"
    if release_wf.is_file():
        release_text = release_wf.read_text(encoding="utf-8")
        release_text = release_text.replace(" --all --out ", " --env m5stack-stopwatch --out ")
        release_wf.write_text(release_text, encoding="utf-8", newline="\n")
    _reset_branding_and_readme(checkout, name, skip_banner=skip_banner, repo=repo)
    check(checkout)
    if init_git:
        subprocess.run(["git", "init", "-b", "main"], cwd=checkout, check=True)
    hook = checkout / ".githooks/pre-push"
    hook.chmod(hook.stat().st_mode | 0o111)
    if (checkout / ".git").exists():
        subprocess.run(["git", "config", "--local", "core.hooksPath", ".githooks"], cwd=checkout, check=True)


def new_project(name, destination, *, skip_banner=False, repo=None):
    name = name.strip()
    if not name:
        raise ValueError("Enter a project name.")
    destination = destination.expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"Choose a new directory. Already exists: {destination}")

    revision = subprocess.check_output(
        ["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, text=True
    ).strip()
    boilerplate_version = _boilerplate_version_for(ROOT)
    committed_tree = subprocess.check_output(
        ["git", "archive", "--format=zip", revision], cwd=ROOT
    )
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        checkout = Path(directory) / "checkout"
        with zipfile.ZipFile(io.BytesIO(committed_tree)) as archive:
            archive.extractall(checkout)
        if check(checkout)["kind"] != "template":
            raise ValueError("Run new from a committed template checkout.")
        _initialize_project_tree(
            checkout, name, revision, boilerplate_version, skip_banner=skip_banner, init_git=True, repo=repo
        )

        if os.name == "nt":
            # On Windows rename fails if the destination already exists.
            checkout.rename(destination)
        else:
            destination.mkdir()
            try:
                checkout.replace(destination)
            except OSError:
                destination.rmdir()
                raise
    print(f"Created {destination} from v{boilerplate_version} ({revision})")


def init_project(
    name,
    *,
    skip_banner=False,
    force=False,
    root=ROOT,
    revision=None,
    remote_url=None,
    offline=False,
    repo=None,
):
    root = Path(root).resolve()
    name = name.strip()
    if not name:
        raise ValueError("Enter a project name.")
    state = check(root)
    if state["kind"] == "project" and not force:
        raise ValueError("Project is already initialized. Pass --force to re-initialize.")
    boilerplate_version = _boilerplate_version_for(root)
    resolved_rev = revision.strip() if revision else _resolve_upstream_boilerplate_sha(
        root, boilerplate_version, offline=_is_offline(offline), remote_url=remote_url
    )
    if not resolved_rev:
        resolved_rev = "0" * 40
        if (root / ".git").exists():
            try:
                resolved_rev = subprocess.check_output(
                    ["git", "rev-parse", "--verify", "HEAD"], cwd=root, text=True
                ).strip()
            except subprocess.SubprocessError:
                resolved_rev = "0" * 40
    _initialize_project_tree(
        root, name, resolved_rev, boilerplate_version, skip_banner=skip_banner, init_git=False, repo=repo
    )
    print(f"Initialized {root} as '{name}' from boilerplate v{boilerplate_version} ({resolved_rev})")


def check_generation():
    if check(ROOT)["kind"] != "template":
        print("Generation check applies to the source template.")
        return
    with tempfile.TemporaryDirectory(prefix="stopwatch-generation-") as temp:
        checkout = Path(temp) / "Generated StopWatch"
        new_project("Generation smoke test", checkout)
        state = check(checkout)
        branch = subprocess.check_output(
            ["git", "branch", "--show-current"], cwd=checkout, text=True
        ).strip()
        revision = subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, text=True
        ).strip()
        bp = state.get("boilerplate") or {}
        if (
            branch != "main" or state["stage"] != "00"
            or state["template_revision"] != revision
            or bp.get("revision") != revision
            or bp.get("repo") != boilerplate_upgrade.DEFAULT_REPO
            or (checkout / ".pio").exists()
        ):
            raise ValueError("Generated project has unexpected Git, stage, lineage, or build state.")
        branding = json.loads((checkout / "tools" / "branding.json").read_text(encoding="utf-8"))
        if branding.get("version") != "0.1.0":
            raise ValueError("Generated project did not reset tools/branding.json version to 0.1.0.")
        report = (checkout / BUG_REPORT).read_text(encoding="utf-8")
        if report.partition(BUG_LOG_MARKER)[2] != EMPTY_BUG_LOG:
            raise ValueError("Generated project inherited entries in the bug log.")
        testing = (checkout / TESTING_REPORT).read_text(encoding="utf-8")
        if testing.partition(EVIDENCE_LOG_MARKER)[2] != EMPTY_EVIDENCE_LOG:
            raise ValueError("Generated project inherited template entries in the evidence log.")
        changelog = (checkout / "CHANGELOG.md").read_text(encoding="utf-8")
        if "Generation smoke test" not in changelog or revision not in changelog:
            raise ValueError("Generated project did not reset CHANGELOG.md cleanly.")
        if not (checkout / "LICENSE").is_file():
            raise ValueError("Generated project is missing default MIT LICENSE.")
        hooks_path = subprocess.check_output(
            ["git", "config", "--local", "--get", "core.hooksPath"], cwd=checkout, text=True
        ).strip()
        if hooks_path != ".githooks" or not os.access(checkout / ".githooks/pre-push", os.X_OK):
            raise ValueError("Generated project did not enable its main push guard.")
        print("Generated project passed layout, lineage, banner, bug/evidence log, license, and Git checks.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    status_cmd = commands.add_parser("status", help="Show the current stage, active locks, and online freshness.")
    status_cmd.add_argument("--offline", action="store_true", help="Skip online origin/main and GitHub release checks.")
    status_cmd.add_argument("--remote-url", default=None, help=argparse.SUPPRESS)
    commands.add_parser("check", help="Validate status and lifecycle files.")
    doctor = commands.add_parser("doctor", help="Inspect repository health, online freshness, and local toolchains.")
    doctor.add_argument("--json", action="store_true", help="Print doctor output as JSON.")
    doctor.add_argument("--offline", action="store_true", help="Skip online origin/main and GitHub release checks.")
    doctor.add_argument("--strict-online", action="store_true", help="Fail if behind origin/main, outdated vs boilerplate, or remote unreachable.")
    doctor.add_argument("--remote-url", default=None, help=argparse.SUPPRESS)
    commands.add_parser("check-generation", help="Check a fresh project from the committed template.")
    stage = commands.add_parser("set-stage", help="Record a stage and its current focus.")
    stage.add_argument("stage", choices=STAGES)
    stage.add_argument("focus")
    verification = commands.add_parser("verify", help="Run native and firmware checks.")
    verification.add_argument("--native-only", action="store_true")
    verification.add_argument(
        "--module", action="append", choices=MODULE_TARGETS, default=[],
        help="Add checks for an opt-in module. Repeat to check several.",
    )
    verification.add_argument(
        "--capture-dir", type=Path, default=None,
        help="Optional directory to save round LVGL replay PNG captures.",
    )
    new = commands.add_parser("new", help="Start a project from the committed template.")
    new.add_argument("name")
    new.add_argument("destination", type=Path)
    new.add_argument("--skip-banner", action="store_true", help="Skip re-rendering 04. Documentation/header-banner.png.")
    new.add_argument("--repo", default=None, help="Optional GitHub owner/repo slug to rewrite README links.")

    init = commands.add_parser("init", help="Initialize this repository in place after 'Use this template'.")
    init.add_argument("name")
    init.add_argument("--skip-banner", action="store_true", help="Skip re-rendering 04. Documentation/header-banner.png.")
    init.add_argument("--force", action="store_true", help="Re-initialize even if kind is already 'project'.")
    init.add_argument("--revision", default=None, help="Optional upstream boilerplate commit SHA override.")
    init.add_argument("--offline", action="store_true", help="Skip querying upstream boilerplate release SHA.")
    init.add_argument("--repo", default=None, help="Optional GitHub owner/repo slug.")
    init.add_argument("--remote-url", default=None, help=argparse.SUPPRESS)

    version_cmd = commands.add_parser("version", help="Compare recorded boilerplate version with latest release.")
    version_cmd.add_argument("--offline", action="store_true", help="Skip remote GitHub/git tag queries.")
    version_cmd.add_argument("--json", action="store_true", help="Output JSON.")
    version_cmd.add_argument("--remote-url", default=None, help=argparse.SUPPRESS)

    adopt = commands.add_parser("adopt", help="Record starting boilerplate lineage in an existing project.")
    adopt.add_argument("--version", required=True, help="Baseline boilerplate version (e.g. 1.1.0).")
    adopt.add_argument("--revision", default=None, help="Baseline boilerplate commit SHA.")
    adopt.add_argument("--repo", default=boilerplate_upgrade.DEFAULT_REPO)
    adopt.add_argument("--remote-url", default=None, help=argparse.SUPPRESS)

    upgrade = commands.add_parser("upgrade", help="Inspect or apply updates from the boilerplate repository.")
    upgrade_mode = upgrade.add_mutually_exclusive_group(required=True)
    upgrade_mode.add_argument("--check", action="store_true", help="Show changelog and upgrade notes between versions.")
    upgrade_mode.add_argument("--plan", action="store_true", help="Preview managed/merge/project-owned diffs.")
    upgrade_mode.add_argument("--apply", action="store_true", help="Apply upgrade patch on a new branch via 3-way merge.")
    upgrade_mode.add_argument("--repair", action="store_true", help="Backfill missing managed files from recorded boilerplate revision.")
    upgrade.add_argument("--to", default=None, help="Target boilerplate tag or version (default: latest release).")
    upgrade.add_argument("--branch", default=None, help="Branch name to create for --apply.")
    upgrade.add_argument("--managed-only", action="store_true", help="Only apply 'managed' paths, skipping 'merge' paths.")
    upgrade.add_argument("--remote-url", default=None, help=argparse.SUPPRESS)

    sync_gh = commands.add_parser("sync-github", help="Sync description, topics, and homepage from tools/branding.json.")
    sync_gh.add_argument("--repo", default=None, help="Optional owner/repo target (defaults to current GitHub remote).")
    sync_gh.add_argument("--dry-run", action="store_true", help="Print the validated GitHub metadata plan without editing.")
    sync_gh.add_argument("--no-delete-branch", action="store_true", help="Do not pass --delete-branch-on-merge.")
    sync_gh.add_argument("--enable-discussions", action="store_true", help="Enable GitHub Discussions on the repository.")
    sync_gh.add_argument("--enable-codeql", action="store_true", help="Enable GitHub CodeQL default code-scanning setup.")
    sync_gh.add_argument("--enable-security", action="store_true", help="Enable Dependabot alerts, automated fixes, secret scanning, push protection & CodeQL.")
    sync_gh.add_argument(
        "--protect-main",
        action="store_true",
        help="Apply solo-owner branch protection on main requiring the status check below.",
    )
    sync_gh.add_argument(
        "--required-check",
        default="merge-ready",
        help="Required CI status check context when --protect-main is used (default: merge-ready).",
    )

    fleet_cmd = commands.add_parser("fleet", help="Inspect boilerplate lineage across public sibling repositories.")
    fleet_cmd.add_argument("--owner", default="LegendaryLionMan", help="GitHub owner/org to query.")
    fleet_cmd.add_argument("--prefix", default="m5stack-stopwatch-", help="Repository name prefix filter.")
    fleet_cmd.add_argument("--no-boilerplate", action="store_true", help="Exclude the source boilerplate repo.")
    fleet_cmd.add_argument("--json", action="store_true", help="Output JSON instead of a Markdown table.")
    fleet_cmd.add_argument("--markdown", action="store_true", help="Output a Markdown table (default).")

    bump_cmd = commands.add_parser("bump", help="Sync a new SemVer version across branding.json, README.md, and banner.")
    bump_cmd.add_argument("version", help="Semantic version (e.g. 1.4.0 or v1.4.0).")
    bump_cmd.add_argument("--skip-banner", action="store_true", help="Skip re-rendering header-banner.png.")

    lock_cmd = commands.add_parser("lock", help="Mark this repo or C152 USB hardware as IN WORK for other agents.")
    lock_cmd.add_argument("--status", action="store_true", help="Show active local repo and hardware locks.")
    lock_cmd.add_argument("--owner", default="", help="Agent or owner holding the lock (e.g. codex, claude, lion).")
    lock_cmd.add_argument("--note", default="", help="Short description of the active task.")
    lock_cmd.add_argument("--ttl", type=int, default=120, help="Lock expiration in minutes (default: 120).")
    lock_cmd.add_argument("--hardware", action="store_true", help="Lock shared physical C152 USB watch access (~/.stopwatch-hw.lock.json).")
    lock_cmd.add_argument("--github", action="store_true", help="Also open an [IN WORK] GitHub issue with label 'in-work'.")
    lock_cmd.add_argument("--repo", default=None, help="Optional owner/repo target when --github is set.")
    lock_cmd.add_argument("--lease-id", default=None, help="Lease ID for renewal.")
    lock_cmd.add_argument("--renew", action="store_true", help="Extend expiry on an active matching lock.")
    lock_cmd.add_argument("--force", action="store_true", help="Override an existing active lock.")

    unlock_cmd = commands.add_parser("unlock", help="Release the IN WORK lock on this repo or C152 USB hardware.")
    unlock_cmd.add_argument("--owner", default=None, help="Verify lock owner before releasing.")
    unlock_cmd.add_argument("--lease-id", default=None, help="Verify lease_id before releasing.")
    unlock_cmd.add_argument("--hardware", action="store_true", help="Release the shared C152 USB hardware lock.")
    unlock_cmd.add_argument("--github", action="store_true", help="Close only the stored 'in-work' GitHub issue for this lock.")
    unlock_cmd.add_argument("--repo", default=None, help="Optional owner/repo target when --github is set.")
    unlock_cmd.add_argument("--force", action="store_true", help="Force release despite owner/lease mismatch or missing local lock.")

    upd_cmd = commands.add_parser("update", help="Data-preserving verified OTA slot firmware update over USB.")
    upd_cmd.add_argument("--port", required=True, help="Serial port (e.g. COM3 or /dev/ttyACM0).")
    upd_cmd.add_argument("--package", type=Path, required=True, help="Path to *-firmware.bin app image.")
    upd_cmd.add_argument("--metadata", type=Path, required=True, help="Path to release-metadata.json.")
    upd_cmd.add_argument("--profile", default="m5stack-stopwatch", help="Firmware profile key.")
    upd_cmd.add_argument("--dry-run", action="store_true", help="Validate partition/slot/range without writing flash.")

    args = parser.parse_args()

    try:
        if args.command == "status":
            show_status(read_status(ROOT), root=ROOT, offline=args.offline, remote_url=args.remote_url)
        elif args.command == "check":
            check(ROOT)
            print("Project files and status are valid.")
        elif args.command == "doctor":
            report = doctor_report(ROOT, offline=args.offline, remote_url=args.remote_url)
            if args.json:
                print(json.dumps(report, indent=2, ensure_ascii=False))
            else:
                print_doctor(report)
            if not report["layout_ok"] or report["security_audit_findings"] > 0:
                raise ValueError("Doctor found layout or security audit issues.")
            if args.strict_online:
                online = report.get("online") or {}
                rm = online.get("remote_main") or {}
                bp = online.get("boilerplate") or {}
                gh_locks = online.get("github_locks") or {}
                strict_errors = []
                if rm.get("behind"):
                    strict_errors.append(rm.get("detail") or "behind origin/main")
                elif rm.get("status") == "unavailable":
                    strict_errors.append(rm.get("detail") or "online origin/main unreachable")
                if bp.get("status") == "update-available":
                    strict_errors.append(
                        f"boilerplate update available: v{bp.get('current_version')} -> v{bp.get('latest_version')}"
                    )
                if gh_locks.get("issues"):
                    strict_errors.append(f"open GitHub in-work lock(s): {len(gh_locks['issues'])}")
                if strict_errors:
                    raise ValueError("Strict online check failed: " + "; ".join(strict_errors))
        elif args.command == "check-generation":
            if uses_project_verification(read_status(ROOT)):
                print("check-generation applies to the boilerplate template only; skipped.")
            else:
                check_generation()
        elif args.command == "set-stage":
            if not args.focus.strip():
                raise ValueError("Describe the focus of the stage.")
            state = check(ROOT)
            state.update(stage=args.stage, focus=args.focus.strip())
            write_status(ROOT, state)
            show_status(state)
        elif args.command == "verify":
            state = read_status(ROOT)
            if uses_project_verification(state):
                verify_project(state, args.native_only, root=ROOT)
            else:
                verify(args.native_only, set(args.module), args.capture_dir)
        elif args.command == "new":
            new_project(args.name, args.destination, skip_banner=args.skip_banner, repo=args.repo)
        elif args.command == "init":
            init_project(
                args.name,
                skip_banner=args.skip_banner,
                force=args.force,
                revision=args.revision,
                remote_url=args.remote_url,
                offline=args.offline,
                repo=args.repo,
            )
        elif args.command == "version":
            info = boilerplate_upgrade.get_version_info(
                ROOT, offline=_is_offline(args.offline), remote_url=args.remote_url
            )
            if args.json:
                print(json.dumps(info, indent=2, ensure_ascii=False))
            else:
                print(f"Boilerplate: {info['boilerplate_repo']}")
                print(f"Recorded version: {info['current_version'] or 'untracked'} ({info['current_revision'] or 'no revision'})")
                print(f"Latest release: {info['latest_version'] or 'unavailable'} ({info['status']})")
        elif args.command == "adopt":
            lineage = boilerplate_upgrade.adopt_boilerplate(
                ROOT, args.version, revision=args.revision, repo=args.repo, remote_url=args.remote_url
            )
            print(json.dumps(lineage, indent=2, ensure_ascii=False))
        elif args.command == "upgrade":
            if args.check:
                res = boilerplate_upgrade.upgrade_check(ROOT, to_version=args.to, remote_url=args.remote_url)
                print(f"Upgrade notes from {res['from_version'] or 'unknown'} -> {res['to_version']}:")
                for entry in res["entries"]:
                    print(f"\n## [v{entry['version']}] - {entry['date']}")
                    print(entry["upgrade_notes"] or entry["body"])
            elif args.plan:
                res = boilerplate_upgrade.upgrade_plan(ROOT, to_version=args.to, remote_url=args.remote_url)
                print(f"Upgrade plan {res['from_ref']} -> {res['to_ref']}:")
                for category in ("managed", "merge", "project_owned", "unclassified"):
                    items = res["changes"][category]
                    print(f"  {category} ({len(items)}):")
                    for item in items:
                        print(f"    {item['status']}  {item['path']}")
            elif args.repair:
                res = boilerplate_upgrade.repair_boilerplate(ROOT, to_version=args.to, remote_url=args.remote_url)
                print(json.dumps(res, indent=2, ensure_ascii=False))
            elif args.apply:
                res = boilerplate_upgrade.upgrade_apply(
                    ROOT,
                    to_version=args.to,
                    branch=args.branch,
                    remote_url=args.remote_url,
                    managed_only=args.managed_only,
                )
                print(json.dumps(res, indent=2, ensure_ascii=False))
                if res["conflicts"]:
                    raise ValueError("Upgrade applied with 3-way conflicts: " + ", ".join(res["conflicts"]))
        elif args.command == "sync-github":
            plan = sync_github_metadata(
                ROOT,
                repo=args.repo,
                dry_run=args.dry_run,
                enable_delete_branch=not args.no_delete_branch,
                enable_discussions=args.enable_discussions,
                enable_codeql=args.enable_codeql,
                enable_security=args.enable_security,
                protect_main=args.protect_main,
                required_check=args.required_check,
            )
            print(json.dumps(plan, indent=2, ensure_ascii=False))
        elif args.command == "fleet":
            report = boilerplate_upgrade.collect_fleet_status(
                owner=args.owner,
                prefix=args.prefix,
                include_boilerplate=not args.no_boilerplate,
            )
            if args.json:
                print(json.dumps(report, indent=2, ensure_ascii=False))
            else:
                print(boilerplate_upgrade.format_fleet_markdown(report))
        elif args.command == "bump":
            res = bump_version(ROOT, args.version, skip_banner=args.skip_banner)
            print(json.dumps(res, indent=2, ensure_ascii=False))
        elif args.command == "lock":
            if args.status:
                print(json.dumps(lock_status_summary(ROOT), indent=2, ensure_ascii=False))
            else:
                res = acquire_lock(
                    ROOT,
                    owner=args.owner,
                    note=args.note,
                    ttl_minutes=args.ttl,
                    hardware=args.hardware,
                    force=args.force,
                    github=args.github,
                    repo=args.repo,
                    lease_id=args.lease_id,
                    renew=args.renew,
                )
                print(json.dumps(res, indent=2, ensure_ascii=False))
        elif args.command == "unlock":
            res = release_lock(
                ROOT,
                owner=args.owner,
                lease_id=args.lease_id,
                hardware=args.hardware,
                github=args.github,
                repo=args.repo,
                force=args.force,
            )
            print(json.dumps(res, indent=2, ensure_ascii=False))
        elif args.command == "update":
            plan = flash_update.perform_cli_update(
                port=args.port,
                package_path=args.package.resolve(),
                metadata_path=args.metadata.resolve(),
                profile=args.profile,
                dry_run=args.dry_run,
            )
            print(json.dumps({
                "profile": plan.profile,
                "active_slot": plan.active_slot,
                "target_slot": plan.target_slot,
                "target_offset": hex(plan.target_offset),
                "sector_range": [hex(plan.sector_start), hex(plan.sector_end)],
                "next_otadata_offset": hex(plan.next_otadata_offset),
                "next_otadata_seq": plan.next_otadata_seq,
                "dry_run": args.dry_run,
            }, indent=2))
    except (OSError, ValueError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Project command failed: {error}\n")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""tools/check_documentation.py — Deterministic & advisory documentation quality checks (`TPL-014`).

Deterministic checks block CI only on objective, repeatable failures:
  - Missing local file/image links and broken Markdown `#anchor` links.
  - Missing text equivalents on `<img>`, `<svg>`, and Mermaid blocks.
  - Known starter firmware profiles in `PROFILE_CATALOG` / `firmware-selector.html`
    conflicting with `platformio.ini` inheritance and `-D STOPWATCH_MODULE_*` flags.

Advisory mode (`--advisory`) runs non-blocking readability & terminology checks
(`<= 20` words per instruction step, `<= 25` words per description sentence, `<= 6`
sentences per paragraph, passive voice, glossary terms) excluding code, URLs, tables,
and historical logs (`<!-- project-evidence-log -->`, `<!-- project-bug-log -->`).
"""
from __future__ import annotations

import argparse
from configparser import ConfigParser
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import unquote, urlsplit

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
SKIP_DIRS = {".git", ".pio", "node_modules", ".venv", "venv", ".tmp", "__pycache__"}

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_MD_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_ORDERED_STEP_RE = re.compile(r"^\s*\d+\.\s+(.+)$")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9`\"'])")
_PASSIVE_RE = re.compile(
    r"\b(?:is|are|was|were|be|been)\s+(?:[a-z]+ed|written|shown|kept|cleared|stored|sent|run)\s+by\b",
    re.IGNORECASE,
)
_TERM_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\breset(?:ting|s|ted)?\s+the\s+(?:watch|device|esp32|board)\b", re.IGNORECASE),
        "Prefer 'restart' for rebooting hardware; reserve 'reset' for zeroing the stopwatch timer.",
    ),
    (
        re.compile(r"\bfull\s+wipe\s+install\b", re.IGNORECASE),
        "Use canonical term 'Fresh Install' (and state NVS 0x9000-0xDFFF erasure warning).",
    ),
)

_EXPECTED_PROFILE_FLAGS: dict[str, tuple[str, ...]] = {
    "default": (),
    "lvgl": ("STOPWATCH_MODULE_LVGL",),
    "power": ("STOPWATCH_MODULE_POWER",),
    "setup": ("STOPWATCH_MODULE_POWER", "STOPWATCH_MODULE_SETUP"),
    "setup-ap": ("STOPWATCH_MODULE_POWER", "STOPWATCH_MODULE_SETUP", "STOPWATCH_MODULE_SETUP_AP"),
}


class _HtmlInspector(HTMLParser):
    """Collect local references, image alt texts, and SVG accessibility labels."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.references: list[tuple[str, str, int]] = []
        self.missing_img_alts: list[int] = []
        self.svg_errors: list[int] = []
        self._figure_has_caption: list[bool] = []
        self._in_svg = False
        self._svg_line = 0
        self._svg_has_label = False
        self._svg_has_title = False
        self._in_svg_title = False
        self._title_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        line, _col = self.getpos()
        if tag == "figure":
            self._figure_has_caption.append(False)
        elif tag == "figcaption" and self._figure_has_caption:
            self._figure_has_caption[-1] = True
        elif tag == "img":
            src = attr_map.get("src", "").strip()
            if src:
                self.references.append(("img", src, line))
            if not attr_map.get("alt", "").strip():
                self.missing_img_alts.append(line)
        elif tag in {"a", "link"}:
            href = attr_map.get("href", "").strip()
            if href:
                self.references.append((tag, href, line))
        elif tag == "script":
            src = attr_map.get("src", "").strip()
            if src:
                self.references.append(("script", src, line))
        elif tag == "svg":
            self._in_svg = True
            self._svg_line = line
            has_aria = bool(attr_map.get("aria-label", "").strip() or attr_map.get("aria-labelledby", "").strip())
            is_decorative = attr_map.get("aria-hidden", "").lower() == "true"
            self._svg_has_label = has_aria or is_decorative
            self._svg_has_title = False
        elif self._in_svg and tag == "title":
            self._in_svg_title = True
            self._title_buf = []

    def handle_data(self, data: str) -> None:
        if self._in_svg_title:
            self._title_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._in_svg_title:
            if "".join(self._title_buf).strip():
                self._svg_has_title = True
            self._in_svg_title = False
        elif tag == "svg" and self._in_svg:
            in_captioned_fig = bool(self._figure_has_caption and self._figure_has_caption[-1])
            if not (self._svg_has_label or self._svg_has_title or in_captioned_fig):
                self.svg_errors.append(self._svg_line)
            self._in_svg = False
        elif tag == "figure" and self._figure_has_caption:
            self._figure_has_caption.pop()


def github_anchor_slugs(md_path: Path) -> set[str]:
    """Compute GitHub-compatible heading anchor slugs for a Markdown file."""
    slugs: set[str] = set()
    counts: dict[str, int] = {}
    in_fence = False
    for raw_line in md_path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = _HEADING_RE.match(raw_line)
        if not m:
            continue
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", m.group(2))
        text = re.sub(r"<[^>]+>", "", text).replace("`", "")
        base = re.sub(r"[^\w\s-]", "", text.lower(), flags=re.UNICODE).strip().replace(" ", "-")
        if not base:
            continue
        n = counts.get(base, 0)
        counts[base] = n + 1
        slugs.add(base if n == 0 else f"{base}-{n}")
    return slugs


def _read_status_overrides(root: Path) -> dict[str, Any]:
    status_path = root / "project-status.json"
    if not status_path.is_file():
        return {}
    try:
        data = json.loads(status_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def check_markdown_links(root: Path) -> list[str]:
    """Return blocking errors for broken internal Markdown links, images, and anchors."""
    root = Path(root).resolve()
    slug_cache: dict[Path, set[str]] = {}
    errors: list[str] = []

    for md in sorted(root.rglob("*.md")):
        if any(part in SKIP_DIRS for part in md.parts):
            continue
        in_fence = False
        for lineno, line in enumerate(md.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            line_no_code = re.sub(r"`[^`]+`", "", line)
            for m in _MD_IMG_RE.finditer(line_no_code):
                alt_text, raw_href = m.group(1).strip(), m.group(2).strip("<>")
                if not alt_text:
                    errors.append(f"{md.relative_to(root).as_posix()}:{lineno}: image {raw_href!r} is missing alt text.")
                if not raw_href.startswith(("http://", "https://", "data:")):
                    file_part = raw_href.partition("#")[0]
                    target = (md.parent / unquote(file_part)).resolve()
                    if not target.exists():
                        errors.append(f"{md.relative_to(root).as_posix()}:{lineno}: missing local image {raw_href}")
            for m in _MD_LINK_RE.finditer(line_no_code):
                href = m.group(2).strip("<>")
                if href.startswith(("http://", "https://", "mailto:", "file://")):
                    continue
                file_part, _, anchor = href.partition("#")
                target = md if not file_part else (md.parent / unquote(file_part)).resolve()
                if not target.exists():
                    errors.append(f"{md.relative_to(root).as_posix()}:{lineno} -> missing {href}")
                    continue
                if anchor and target.is_file() and target.suffix.lower() == ".md":
                    if target not in slug_cache:
                        slug_cache[target] = github_anchor_slugs(target)
                    if anchor not in slug_cache[target]:
                        errors.append(
                            f"{md.relative_to(root).as_posix()}:{lineno} -> missing anchor #{anchor} in {target.name}"
                        )
    return errors


def check_mermaid_equivalents(root: Path) -> list[str]:
    """Ensure every fenced Mermaid diagram has written text (steps/table/summary) in its section."""
    root = Path(root).resolve()
    errors: list[str] = []
    for md in sorted(root.rglob("*.md")):
        if any(part in SKIP_DIRS for part in md.parts):
            continue
        lines = md.read_text(encoding="utf-8", errors="replace").splitlines()
        in_mermaid = False
        mermaid_start = 0
        blocks: list[tuple[int, int]] = []
        for idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not in_mermaid and stripped.startswith("```mermaid"):
                in_mermaid = True
                mermaid_start = idx
            elif in_mermaid and stripped.startswith("```"):
                blocks.append((mermaid_start, idx))
                in_mermaid = False
        for start, end in blocks:
            sec_start = 0
            for i in range(start - 2, -1, -1):
                if lines[i].lstrip().startswith("#"):
                    sec_start = i + 1
                    break
            sec_end = len(lines)
            for i in range(end, len(lines)):
                if lines[i].lstrip().startswith("#"):
                    sec_end = i
                    break
            neighbor_lines = lines[sec_start:start - 1] + lines[end:sec_end]
            cleaned = [
                ln.strip()
                for ln in neighbor_lines
                if ln.strip()
                and not ln.strip().startswith(("```", "<!--"))
                and not re.fullmatch(r"[-:| ]+", ln.strip())
            ]
            if not cleaned:
                errors.append(
                    f"{md.relative_to(root).as_posix()}:{start}: Mermaid block lacks a nearby written text equivalent."
                )
    return errors


def check_html_surfaces(root: Path, status: dict[str, Any] | None = None) -> list[str]:
    """Verify local assets and image/SVG text equivalents on configured owner HTML files."""
    root = Path(root).resolve()
    state = status if status is not None else _read_status_overrides(root)
    candidates: list[Path] = []
    quick_rel = str(state.get("quick_reference") or "quick-reference.html").strip()
    if quick_rel:
        candidates.append(root / quick_rel)
    if "companion_index" in state:
        comp_val = state["companion_index"]
        if isinstance(comp_val, str) and comp_val.strip():
            candidates.append(root / comp_val.strip())
    else:
        candidates.append(root / "companion/index.html")
    selector_path = root / "04. Documentation" / "firmware-selector.html"
    if selector_path.is_file():
        candidates.append(selector_path)

    errors: list[str] = []
    seen: set[Path] = set()
    for html_path in candidates:
        resolved = html_path.resolve()
        if resolved in seen or not html_path.is_file():
            continue
        seen.add(resolved)
        inspector = _HtmlInspector()
        inspector.feed(html_path.read_text(encoding="utf-8", errors="replace"))
        rel = html_path.relative_to(root).as_posix()
        for line in inspector.missing_img_alts:
            errors.append(f"{rel}:{line}: <img> is missing non-empty alt text.")
        for line in inspector.svg_errors:
            errors.append(f"{rel}:{line}: <svg> needs aria-label, aria-labelledby, <title>, or <figcaption>.")
        for tag, ref, line in inspector.references:
            parsed = urlsplit(ref)
            if parsed.scheme in {"data", "mailto", "javascript"}:
                continue
            if parsed.scheme or parsed.netloc:
                if tag != "a":
                    errors.append(f"{rel}:{line}: external asset forbidden in offline HTML: {ref}")
                continue
            if parsed.path:
                target_rel = unquote(parsed.path)
                if not (html_path.parent / target_rel).exists() and not (root / target_rel).exists():
                    errors.append(f"{rel}:{line}: missing referenced local file {ref}")
    return errors


def _resolve_platformio_env_flags(ini_path: Path) -> dict[str, set[str]]:
    parser = ConfigParser(interpolation=None)
    parser.read(ini_path, encoding="utf-8")
    raw_flags: dict[str, set[str]] = {}
    extends_map: dict[str, list[str]] = {}
    for section in parser.sections():
        if not section.startswith("env:"):
            continue
        env_name = section[4:].strip()
        flags_text = parser.get(section, "build_flags", fallback="")
        raw_flags[env_name] = set(re.findall(r"-D\s*([A-Za-z0-9_]+)", flags_text))
        ext_raw = parser.get(section, "extends", fallback="")
        extends_map[env_name] = [part.strip().removeprefix("env:") for part in ext_raw.splitlines() if part.strip()]

    resolved: dict[str, set[str]] = {}

    def resolve(env_name: str, stack: set[str]) -> set[str]:
        if env_name in resolved:
            return resolved[env_name]
        if env_name in stack:
            return set(raw_flags.get(env_name, set()))
        acc = set(raw_flags.get(env_name, set()))
        next_stack = stack | {env_name}
        for parent in extends_map.get(env_name, []):
            if parent in raw_flags:
                acc |= resolve(parent, next_stack)
        resolved[env_name] = acc
        return acc

    for env_name in raw_flags:
        resolve(env_name, set())
    return resolved


def check_profile_consistency(root: Path) -> list[str]:
    """Cross-check selector/catalog starter profile capabilities against platformio.ini flags."""
    root = Path(root).resolve()
    ini_path = root / "platformio.ini"
    selector_path = root / "04. Documentation" / "firmware-selector.html"
    if not (ini_path.is_file() and selector_path.is_file()):
        return []

    env_flags = _resolve_platformio_env_flags(ini_path)
    if not {"m5stack-stopwatch-lvgl", "m5stack-stopwatch-setup-ap"}.issubset(env_flags):
        # Derived app ships custom/single watch environments rather than the 5-profile starter catalog.
        return []

    text = selector_path.read_text(encoding="utf-8", errors="replace")
    m = re.search(
        r'<script[^>]+id="profile-catalog-data"[^>]*>(.*?)</script>',
        text,
        re.DOTALL | re.IGNORECASE,
    )
    if not m:
        return ["04. Documentation/firmware-selector.html: missing #profile-catalog-data JSON block."]
    try:
        payload = json.loads(m.group(1))
    except json.JSONDecodeError as exc:
        return [f"04. Documentation/firmware-selector.html: invalid #profile-catalog-data JSON ({exc})."]

    profiles = {p.get("key"): p for p in (payload.get("profiles") or []) if isinstance(p, dict)}
    errors: list[str] = []

    hub_path = root / "tools" / "build_pages_hub.py"
    if hub_path.is_file():
        hub_src = hub_path.read_text(encoding="utf-8", errors="replace")
        for key in _EXPECTED_PROFILE_FLAGS:
            if f'"{key}":' not in hub_src:
                errors.append(f"tools/build_pages_hub.py: PROFILE_CATALOG missing starter key {key!r}.")

    for key, expected_flags in _EXPECTED_PROFILE_FLAGS.items():
        entry = profiles.get(key)
        if not entry:
            errors.append(f"04. Documentation/firmware-selector.html: missing profile {key!r}.")
            continue
        env_name = str(entry.get("env") or "").strip()
        if env_name not in env_flags:
            errors.append(f"04. Documentation/firmware-selector.html: env {env_name!r} missing in platformio.ini.")
            continue
        actual_module_flags = {f for f in env_flags[env_name] if f.startswith("STOPWATCH_MODULE_")}
        if actual_module_flags != set(expected_flags):
            errors.append(
                f"Profile {key!r} ({env_name}) flags in platformio.ini {sorted(actual_module_flags)} "
                f"do not match expected {list(expected_flags)}."
            )
        declared_flags = set(entry.get("required_flags") or [])
        if declared_flags != actual_module_flags:
            errors.append(
                f"04. Documentation/firmware-selector.html profile {key!r} required_flags "
                f"{sorted(declared_flags)} disagree with platformio.ini {sorted(actual_module_flags)}."
            )
    return errors


def check_repo(root: Path = REPO_ROOT) -> list[str]:
    """Run all deterministic blocking documentation checks."""
    root = Path(root).resolve()
    status = _read_status_overrides(root)
    errors: list[str] = []
    errors.extend(check_markdown_links(root))
    errors.extend(check_mermaid_equivalents(root))
    errors.extend(check_html_surfaces(root, status=status))
    errors.extend(check_profile_consistency(root))
    return errors


def _strip_inline_markup(text: str) -> str:
    text = re.sub(r"`[^`]+`", " token ", text)
    text = re.sub(r"https?://\S+", " url ", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[*_~]+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def advisory_suggestions(root: Path = REPO_ROOT) -> list[dict[str, Any]]:
    """Return non-blocking readability & terminology hints with file:line locations."""
    root = Path(root).resolve()
    suggestions: list[dict[str, Any]] = []

    for md in sorted(root.rglob("*.md")):
        if any(part in SKIP_DIRS for part in md.parts):
            continue
        rel = md.relative_to(root).as_posix()
        lines = md.read_text(encoding="utf-8", errors="replace").splitlines()
        in_fence = False
        in_frontmatter = bool(lines and lines[0].strip() == "---")
        para_lines: list[tuple[int, str]] = []

        def flush_paragraph() -> None:
            if not para_lines:
                return
            start_line = para_lines[0][0]
            joined = " ".join(text for _ln, text in para_lines)
            clean = _strip_inline_markup(joined)
            if not clean:
                para_lines.clear()
                return
            sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(clean) if s.strip()]
            if len(sentences) > 6:
                suggestions.append({
                    "path": rel,
                    "line": start_line,
                    "rule": "advisory.paragraph_too_long",
                    "message": f"Paragraph has {len(sentences)} sentences (target <= 6).",
                })
            for sent in sentences:
                words = re.findall(r"[A-Za-z0-9'-]+", sent)
                if len(words) > 25:
                    suggestions.append({
                        "path": rel,
                        "line": start_line,
                        "rule": "advisory.sentence_too_long",
                        "message": f"Descriptive sentence has {len(words)} words (target <= 25).",
                    })
                    break
            para_lines.clear()

        for lineno, raw in enumerate(lines, start=1):
            stripped = raw.strip()
            if in_frontmatter:
                if lineno > 1 and stripped == "---":
                    in_frontmatter = False
                continue
            if "<!-- project-evidence-log -->" in stripped or "<!-- project-bug-log -->" in stripped:
                flush_paragraph()
                break
            if stripped.startswith("```"):
                flush_paragraph()
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            if (
                not stripped
                or stripped.startswith(("#", "|", ">", "<!--", "---", "<details", "</details", "<summary"))
            ):
                flush_paragraph()
                continue

            step_match = _ORDERED_STEP_RE.match(raw)
            if step_match:
                flush_paragraph()
                clean_bullet = _strip_inline_markup(step_match.group(1))
                words = re.findall(r"[A-Za-z0-9'-]+", clean_bullet)
                if len(words) > 20:
                    suggestions.append({
                        "path": rel,
                        "line": lineno,
                        "rule": "advisory.step_too_long",
                        "message": f"Instruction step has {len(words)} words (target <= 20).",
                    })
            elif stripped.startswith(("- ", "* ")):
                flush_paragraph()
                clean_bullet = _strip_inline_markup(stripped[2:])
            else:
                clean_bullet = _strip_inline_markup(stripped)
                para_lines.append((lineno, stripped))

            if _PASSIVE_RE.search(clean_bullet):
                suggestions.append({
                    "path": rel,
                    "line": lineno,
                    "rule": "advisory.passive_voice",
                    "message": "Consider active voice.",
                })
            for pat, hint in _TERM_HINTS:
                if pat.search(clean_bullet):
                    suggestions.append({
                        "path": rel,
                        "line": lineno,
                        "rule": "advisory.terminology_candidate",
                        "message": hint,
                    })

        flush_paragraph()
    return suggestions


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="Repository root to inspect.")
    parser.add_argument(
        "--advisory",
        action="store_true",
        help="Run non-blocking readability and terminology review instead of blocking checks.",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON output file.")
    args = parser.parse_args(argv)
    root = args.root.resolve()

    if args.advisory:
        hints = advisory_suggestions(root)
        if args.json_out:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(json.dumps({"advisory": hints}, indent=2) + "\n", encoding="utf-8")
        print(f"### Documentation Advisory Review ({len(hints)} suggestion(s))")
        for item in hints[:60]:
            print(f"- `{item['path']}:{item['line']}` (`{item['rule']}`): {item['message']}")
        if len(hints) > 60:
            print(f"- ... and {len(hints) - 60} more suggestion(s).")
        return 0

    errors = check_repo(root)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps({"errors": errors}, indent=2) + "\n", encoding="utf-8")
    if errors:
        print(f"DOCUMENTATION CHECK FAILED ({len(errors)} error(s)):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("DOCUMENTATION CHECK PASSED: 0 broken links/anchors, missing text equivalents, or profile mismatches.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

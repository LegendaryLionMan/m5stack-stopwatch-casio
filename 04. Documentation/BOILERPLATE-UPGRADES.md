# Boilerplate Lineage & Upgrade Specification

This specification defines a cross-boilerplate contract for tracking which boilerplate version a project was created from, checking upstream changes, and safely applying updates without overwriting project-specific code or documentation. Both **M5Stack StopWatch Boilerplate** (`legendarylionman-m5stack-stopwatch-boilerplate`) and **WebApp Boilerplate** (`legendarylionman-webapp-boilerplate`) share this contract.

---

## 1. Lineage Block in `project-status.json`

Every project initialized from a boilerplate (`kind == "project"`) records a `boilerplate` object in `project-status.json`:

```json
{
  "name": "My App",
  "kind": "project",
  "stage": "00",
  "focus": "Define the smallest user flow and its acceptance criteria.",
  "template_revision": "0123456789abcdef0123456789abcdef01234567",
  "boilerplate": {
    "repo": "LegendaryLionMan/legendarylionman-m5stack-stopwatch-boilerplate",
    "version": "1.1.0",
    "revision": "0123456789abcdef0123456789abcdef01234567",
    "synced_at": "2026-12-09"
  }
}
```

| Field | Meaning |
| :--- | :--- |
| `repo` | Canonical `<owner>/<name>` GitHub repository of the upstream boilerplate |
| `version` | Normalized SemVer (`MAJOR.MINOR.PATCH`) of the boilerplate release currently synced |
| `revision` | Full 40-char (SHA-1) or 64-char (SHA-256) Git commit SHA of that boilerplate release |
| `synced_at` | ISO-8601 date (`YYYY-MM-DD`) when the project was initialized, adopted, or last upgraded |

`template_revision` is retained alongside `boilerplate` for backward compatibility with older tooling.

For multi-boilerplate repositories (such as apps combining both WebApp and StopWatch boilerplates), `boilerplate` MAY also be a JSON list of entries, and `read_lineage()` also accepts Portuguese field spellings (`repositorio`, `versao`, `revisao`, `sincronizado_em`) with optional `v`-prefixed versions. `write_lineage()` (used by `adopt` and `upgrade --apply`) rewrites only the matching repository's entry in standard English form (`repo`, `version`, `revision`, `synced_at`) while preserving all other entries in the list intact.

---

## 2. Manifest Format (`tools/boilerplate-manifest.json`)

Each boilerplate ships a `tools/boilerplate-manifest.json` classifying repository paths into three tiers:

```json
{
  "schema_version": 1,
  "boilerplate_repo": "LegendaryLionMan/<boilerplate-name>",
  "managed": ["tools/project.py", "03. Testing/host/**", ".github/workflows/release.yml", ".github/workflows/pages.yml"],
  "merge": ["README.md", "AGENTS.md", ".github/workflows/verify.yml", "platformio.ini"],
  "project_owned": ["project-status.json", "CHANGELOG.md", "00. Requirements/**", "02. Implementation/firmware/**"]
}
```

### Classification Rules & Precedence

1. **`project_owned` is evaluated first** and **never** modified by `upgrade --apply`.
2. **`managed`** covers boilerplate automation, governance policies, skills, CI workflows, and host hygiene tests. Applied cleanly via 3-way patch (`git apply --3way`).
3. **`merge`** covers shared entry files (`README.md`, `AGENTS.md`, `platformio.ini`, owner card, companion UI, shared docs) that derived projects commonly customize. Applied via `git apply --3way` so project edits are preserved or surfaced cleanly as conflict markers for review. Pass `--managed-only` to skip `merge` files during an upgrade.
4. **`unclassified`** paths (any path not matching a rule) default to **skipped** so unexpected files are never overwritten silently.

Pattern matching uses POSIX `/` paths: exact paths, `prefix/**` (matches `prefix` and everything beneath `prefix/`), and glob patterns.

---

## 3. Changelog Convention (`### Upgrade notes for derived projects`)

Every SemVer release section (`## [vX.Y.Z] - YYYY-MM-DD`) in the boilerplate's `CHANGELOG.md` MUST include an explicit subsection:

```markdown
### Upgrade notes for derived projects
- Summary of new tools/commands, breaking changes, or manual follow-up steps.
- Exact commands to run after applying the patch (e.g. `python tools/project.py check`).
```

When an owner or AI agent asks *"what is your boilerplate version vs latest, and what changed?"*, tools and agents parse these sections between the project's `boilerplate.version` and the target release.

---

## 4. Standard CLI Contract

```mermaid
flowchart LR
  Ver["1. project.py version<br/>(Compare local vs latest)"] --> Check["2. project.py upgrade --check<br/>(Read CHANGELOG upgrade notes)"]
  Check --> Plan["3. project.py upgrade --plan<br/>(Review managed / merge / skipped)"]
  Plan --> Apply["4. project.py upgrade --apply<br/>(3-way patch on new branch; never touches project_owned)"]
  Apply --> PR["5. Run checks & merge via PR"]
```

**Equivalent upgrade steps:** Compare versions (`version`), read upstream notes (`upgrade --check`), preview file tiers (`upgrade --plan`), apply on a clean branch (`upgrade --apply`), and verify before merging through a pull request.

Every compliant boilerplate exposes these commands (here via `python tools/project.py`):

| Command | Behavior |
| :--- | :--- |
| `init <name> [--skip-banner] [--force]` | Initialize an in-place checkout created via GitHub **"Use this template"**; writes `boilerplate` lineage, resets logs/changelog/branding, renders `header-banner.png`, activates `.githooks`. |
| `new <name> <dest> [--skip-banner]` | Create a new standalone checkout from committed `HEAD` with the same initialization. |
| `status [--offline]` | Print current stage/focus, local locks, live online `origin/main` freshness, upstream boilerplate release status, and open GitHub `in-work` issues (`STOPWATCH_OFFLINE=1` or `--offline` skips network queries). |
| `doctor [--offline] [--strict-online] [--json]` | Run layout, security, toolchain, and online freshness checks (`--strict-online` fails if behind `origin/main`, outdated vs upstream boilerplate, remote unreachable, or an `in-work` issue is open). |
| `version [--offline] [--json]` | Compare `boilerplate.version` in `project-status.json` against the latest upstream GitHub release (`gh release view` with `git ls-remote --tags` fallback; `--offline` skips network queries). |
| `adopt --version <X.Y.Z> [--revision <sha>] [--repo <owner/repo>]` | Record starting `boilerplate` lineage in an existing repository that predates the boilerplate or `init`/`new`. Deprecated `m5stack-stopwatch-template` slugs are normalized automatically. |
| `fleet [--owner <owner>] [--prefix <prefix>] [--json]` | Query all public sibling repos on GitHub and report app release, boilerplate version vs latest, `main` protection, Discussions, Pages, and open `in-work` blockers. |
| `bump <X.Y.Z> [--skip-banner]` | Sync a SemVer version atomically across `tools/branding.json`, `README.md`, and `04. Documentation/header-banner.png`. |
| `lock [--status \| --owner <name>] [--note <text>] [--ttl 120] [--hardware] [--github]` | Acquire or inspect an active "In Work" blocker for the local repo (`.tmp/llm.lock.json`), shared C152 hardware (`~/.stopwatch-hw.lock.json`), and optional GitHub `in-work` issue so parallel LLMs do not collide. Release with `unlock`. |
| `upgrade --check [--to vX.Y.Z]` | Print `CHANGELOG.md` entries and `Upgrade notes for derived projects` between recorded and target versions. |
| `upgrade --plan [--to vX.Y.Z]` | Fetch upstream tags and `main` into namespaced `refs/boilerplate/tags/*` / `refs/boilerplate/main` (without touching project `refs/tags/*`), prefer recorded `revision` as baseline, and list diff paths grouped by `managed`, `merge`, `project_owned (skipped)`, and `unclassified (skipped)`. |
| `upgrade --apply [--to vX.Y.Z] [--branch <name>] [--managed-only]` | Require a clean working tree, branch from current HEAD, apply a restricted binary patch (`managed` + optional `merge`) via `git apply --3way`, update the matching `boilerplate` entry in `project-status.json` on clean apply (preserving other list entries if present), and print verification + PR steps. |

---

## 5. Project Registry Policy (`04. Documentation/PROJECTS.md`)

- Public boilerplates maintain a registry in `04. Documentation/PROJECTS.md` (and a showcase section in `README.md`) listing **public** repositories built with or adopted into the boilerplate.
- **Privacy rule**: Private repositories are **never** listed unless the repository owner explicitly opts in.
- Pre-boilerplate repositories (`kind` previously unversioned) are listed with status **`adopted`** once they adopt the contract or serve as a reference implementation.
- Derived repositories with custom directory structures can keep managed boilerplate tools unchanged by declaring optional fields in `project-status.json`: `"verification"`, `"quick_reference"`, `"companion_index"` (`null` or custom path), `"header_banner"`, `"qa_gallery_mode"` (`"full"`, `"dials-only"`, or `"none"`), `"extra_allowed_root_dirs"`, and `"extra_allowed_root_files"`.

---

## 6. Upstream Learning Loop (`boilerplate-contribute`)

Derived projects promote reusable C152 hardware discoveries, LVGL/M5GFX optimizations, QA improvements, and zero-fork tooling hooks back upstream to the boilerplate via the synced `boilerplate-contribute` skill (PR on `learn/<topic>` or `.github/ISSUE_TEMPLATE/boilerplate_learning.md`), keeping `.agents/skills/` and `.github/skills/` identical and stripping app-specific logic or credentials.

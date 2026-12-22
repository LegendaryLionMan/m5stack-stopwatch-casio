# Optional project sharing after release

Use this step only when the owner wants to share an existing public StopWatch release.
Each run prepares one review package. Pushes, merges, tags and release events never start it.
GitHub's normal release and Pages workflows continue independently.

## Read-only eligibility check

If using the CLI, install GitHub CLI and use a checkout with its GitHub origin.
If using a shallow clone, fetch the release commit first.
Run from the repository root with authenticated read access.

```console
python tools/publication.py status
```

The first public, stable GitHub Release unlocks preparation. A tag alone does not qualify.
Private repositories, drafts, prereleases and unverified results stop preparation.
If GitHub is unavailable, retry the check later. Never infer eligibility from a local version file.

## Choose one run

| Mode | What to review |
|---|---|
| launch | Check all five destinations for existing entries before creating anything. |
| patch | Verify GitHub and the M5Burner candidate. Skip unchanged listings and discussions. |
| feature | Update existing listings, append a Hackaday log and reply in the existing LVGL thread. |

## Local package

**Warning.** Preparation downloads a merged firmware image and creates files under the ignored `.tmp/publication/` directory.
If you want a local draft, replace TAG with the exact tag reported by status, including its leading v.

```console
python tools/publication.py prepare --tag TAG --kind launch
```

Each run uses a new directory. Read START-HERE.md and review.json first.
Only the latest stable release is accepted. A changed release or moved tag stops preparation.
The tool checks GitHub asset digests, SHA256SUMS.txt, C152 release metadata, the tagged revision and the default merged image.
Artwork comes from that commit. A nonstandard banner is omitted. Check all captions and version labels yourself.

## Manual GitHub alternative

**Warning.** A workflow artifact on a public repository is downloadable. Keep confidential drafts local.
If the owner wants a public review artifact, use Actions → Prepare StopWatch publication → Run workflow.
Choose the default branch, the exact published tag and the mode.
Only the personal repository owner can run this job. Organization repositories can use the local command.
Download the artifact within seven days. No third-party credentials are required.
This job cannot post to the destinations, create releases or change repository contents.

## Manual handoff

**Warning.** Public posts and uploads expose content outside your repository. Confirm the destination and material with the owner before submitting.

- **GitHub.** Check the existing release, README and owner hub. Use the existing release link.
- **[M5Ware](https://m5ware.com/submit).** Search for the project first. Use the repository URL and identify the StopWatch C152.
- **[Hackaday.io](https://hackaday.io/projects).** Describe an engineering decision. Add a photo or labeled simulator capture. An [editorial tip](https://hackaday.com/submit-a-tip/) is separate.
- **[LVGL Forum](https://forum.lvgl.io/c/my-projects/10).** Show the user interface and input handling. Verify that the release actually uses LVGL.
- **[M5Burner](https://docs.m5stack.com/en/uiflow/m5burner/publish).** Follow the dedicated device checks below.

### M5Burner device checks

**Warning.** A fresh install erases settings. Back up your device before testing.
If the target, format or flash offsets are uncertain, stop before uploading or flashing.
Confirm support for the C152 and the merged release format in M5Burner. Never upload a personal device dump.
If approved, test the exact image on a C152, including boot, controls and setup.
Check the visibility setting before uploading. Verify the shared installation before making it public.
Keep share codes private until distribution is approved. No M5Burner compatibility is implied by a passing hash check.

## Maintain one entry per project

Use [tools/publication.json](../tools/publication.json) for optional project copy. An empty object uses tagged project and branding data.
If customizing, set repository to the exact owner/repo. Optional fields are title, summary, build, ui and listings.
The listings dictionary accepts public HTTPS links keyed by M5Burner, M5Ware, Hackaday and LVGL.
Omit tracking parameters, private codes and credentials. Retain the review record outside the checkout if you need durable history.
Record the submission date, accepted URL, status and tag separately. A submission can still be pending review.
If maintaining links in version control, bundle changes with the next planned PR to avoid an unnecessary release.
If the template is reused, clear any copied project-specific overrides before the first run.

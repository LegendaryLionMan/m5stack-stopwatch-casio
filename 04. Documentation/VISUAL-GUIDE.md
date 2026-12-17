# StopWatch Visual & Diagram Guide (`TPL-013`)

Choose the simplest visual format that removes ambiguity without adding maintenance drift or online dependencies.

---

## 1. Visual Format Selection

| Need | Preferred Format | Where Source Lives | Required Text Equivalent |
| :--- | :--- | :--- | :--- |
| **Compare options, pins, or states** | Markdown table | Directly in the owning `.md` file | Table cells already serve as text. |
| **Explain branching decisions or flows** | Mermaid `flowchart` / `sequenceDiagram` | Inline fenced `mermaid` block in owning `.md` | Numbered steps or decision table beside the diagram naming every branch outcome. |
| **Show physical controls & bezel geometry** | Annotated inline `<svg>` | `quick-reference.html` / owning HTML | Explicit `aria-label` / `<title>`, `<figcaption>`, and control list. |
| **Help owners pick a firmware offline** | Self-contained offline HTML + static fallback table | `04. Documentation/firmware-selector.html` | Static comparison table visible even when scripts are unavailable. |

---

## 2. Diagram & Interactive UI Standards

1. **One maintained source per topic.** Keep each diagram in its primary guide (for example, install vs. update flow in [`05. Go-Live/RELEASE.md`](../05.%20Go-Live/RELEASE.md), bring-up recovery in [`DEVELOPMENT.md`](DEVELOPMENT.md)) and link to it elsewhere.
2. **Explicit branch outcomes.** Label every decision edge (`Yes` / `No`, `Pass` / `Fail`) and end every failure path with a concrete recovery step or **Stop** state.
3. **Zero external dependencies for offline HTML.** `quick-reference.html`, `companion/index.html`, and `04. Documentation/firmware-selector.html` must load with **0 external HTTP(S) asset requests**.
4. **Never combine selection with flashing.** The offline firmware selector informs the owner only; it must never open Web Serial or initiate flash writes.
5. **Cross-device & accessibility gates.** Verify `360`, `390`, `768`, `1024`, and `1440 px` viewports for:
   - `0 px` horizontal overflow;
   - `>= 44×44 px` interactive tap targets;
   - keyboard navigation with visible `:focus-visible` outlines;
   - readable light/dark contrast, safe-area insets, and `@media (prefers-reduced-motion: reduce)`;
   - strictly one-page print layout on `quick-reference.html` (`tools/check_owner_card.py`).

Every `<img>`, `<svg>`, and Mermaid diagram is verified automatically for accessible text equivalents by `tools/check_documentation.py`.

## VIS-001 · Shared screen guide

The checked-in 468 × 468 capture and `tools/screen-map.json` own the callouts. Coordinates start in the upper left. Use the left column first.
The README includes a 2× image and an expandable list. The offline card uses an inline SVG and responsive text.

### Read-only checks

Run `python tools/check_visuals.py` for badge, gallery, PNG size, fingerprints and generated sections.
With Playwright and Chrome available, run `python tools/check_owner_card.py --responsive` to test six widths and A4 printing.
Inspect callouts at 360 and 1120 px. Check the release number and dial on the banner.

### Local generators

**Warning.** These commands replace tracked files. Review your working tree first.

- If labels or pins change, run `python tools/check_visuals.py --render-map` with Playwright Chromium installed.
- If artwork changes, run `python tools/check_visuals.py --render-banner`. Use both switches when the capture changes.
- If you adopt this check, configure the README and card markers, renderer, designated dial and release hook together.

The renderer selects the configured output path. Review visible text and clipping even when fingerprints match. Keep project captures and lock data local to the app.

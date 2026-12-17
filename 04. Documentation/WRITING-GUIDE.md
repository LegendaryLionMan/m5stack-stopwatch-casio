# StopWatch Writing Guide (`TPL-012`)

Use practical Simplified Technical English (STE) principles across all M5Stack StopWatch instructions, CLI help, and owner interfaces. Keep commands, identifiers, units, and measured uncertainty exact.

---

## 1. Review Targets

Use these numbers as **non-blocking review targets** (checked by `python tools/check_documentation.py --advisory`):

| Element | Target | Note |
| :--- | :--- | :--- |
| **Instruction step** | `<= 20` words | Give **one action per step**; split compound steps into numbered items. |
| **Descriptive sentence** | `<= 25` words | State **one topic per paragraph**; prefer active voice. |
| **Paragraph length** | `<= 6` sentences | Use short paragraphs, lists, or tables instead of walls of prose. |

Code blocks, inline code, URLs, Markdown tables, and historical rows below `<!-- project-evidence-log -->` are excluded from word-count advice.

---

## 2. Procedural Writing Rules

1. **Put conditions before actions.** Write *"When the watch runs `setup-ap`, hold Button B for 1.6 s."* — never bury the required profile at the end.
2. **Put warnings before irreversible actions.** Warn about NVS erasure (`0x9000–0xDFFF`) *before* any Fresh Install step or browser unlock control.
3. **State expected results and recovery paths.** Say what the reader observes next (for example, `StopWatch ready`) and what to do if a check fails.
4. **Stop on update verification failure.** Never suggest erasing NVS or running a Fresh Install automatically when a data-preserving update check fails.
5. **Separate command side effects explicitly.** Never combine read-only checks, local file generators, physical watch commands, and remote GitHub mutations in one unnamed code block.
6. **Preserve installed vs. requested identity.** Clearly distinguish the firmware currently on the watch from the candidate image you plan to build or flash.
7. **Distinguish vendor specs from measured evidence.** Quote vendor specifications (`466×466` panel spec, `M5StopWatch-PowerDemo` currents) separately from your own measured device results (`observed` vs. `pending`).
8. **Use canonical terms.** Follow [GLOSSARY.md](GLOSSARY.md) consistently across README, skills, CLI output, and HTML pages.

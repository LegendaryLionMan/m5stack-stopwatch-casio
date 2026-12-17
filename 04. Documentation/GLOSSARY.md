# StopWatch Canonical Glossary (`TPL-012`)

Use one exact term for each concept across documentation, HTML interfaces, skills, and tool output. Derived projects may add app-specific terms in an optional `project_owned` file named `GLOSSARY-LOCAL.md` in `04. Documentation/`.

| Canonical Term | Meaning | Do Not Confuse With |
| :--- | :--- | :--- |
| **Reset** | Return the stopwatch elapsed timer to `00:00.0` (Button B short press or Touch `B Reset`). Keeps running or paused state. | **Restart** |
| **Restart** | Reboot the ESP32-S3 microcontroller (power cycle, `watchdog_reset`, or reset pin). Leaves NVS settings intact. | **Reset** |
| **Fresh install** | Write a full `*-merged.bin` image from flash offset `0x0000` (via Browser Web Flasher or full flash erase). **Overwrites saved NVS settings (`0x9000–0xDFFF`).** | **Update** |
| **Update** | Write an app-only `*-firmware.bin` image to the inactive OTA slot (`app0` or `app1`) and advance `otadata` via `tools/flash_update.py`, keeping NVS intact. Requires `SW1 hello`, matching `release-metadata.json`, and valid `otadata`. | **Fresh install** |
| **Dry run (`--dry-run`)** | Run `tools/flash_update.py --dry-run` to probe the watch (`SW1 hello` + `esptool read_flash`) and verify target offsets **without writing flash**. Contacts the connected watch; not an offline check. | **Offline check** |
| **USB setup** | Browser configuration over USB-C Web Serial (`companion/index.html` in Chrome or Edge). Available on both **`setup`** and **`setup-ap`** profiles. | **Watch hotspot** |
| **Watch hotspot** | Ephemeral WPA2 Wi-Fi access point (`192.168.4.1`) toggled by holding Button B for `~1.6 s`. Available **only on the `setup-ap` profile**. | **USB setup** |
| **Offline check** | Verification that touches neither a physical watch nor the network (for example, `python tools/project.py check`, `security_audit.py`, `--offline` gates). | **Dry run** |
| **Installed firmware** | The firmware currently programmed on the physical StopWatch flash (`profile`, `firmwareFamily`, active OTA slot). | **Requested image** |
| **Requested image** | The local `.bin` file selected to build, package, dry-run, or flash onto the watch. | **Installed firmware** |
| **Observed** | Behavior directly seen and logged with date, revision, board revision (`C152` or `C152-V11`), command, and output on physical hardware or live execution. | **Pending** / **Vendor spec** |
| **Pending** | A required test or physical check that has not yet been executed on the target revision or hardware board. | **Observed** |
| **Vendor spec** | Published manufacturer figure (e.g., `466×466` CO5300 datasheet resolution, `M5StopWatch-PowerDemo` reference currents). Always cite source when quoting. | **Measured value** |
| **Measured value** | Value measured on our C152 hardware (`468×468` drawable canvas, `8,386,215 B` free PSRAM, or voltage-estimated battery % from `M5PM1` with no coulomb counter). | **Vendor spec** |

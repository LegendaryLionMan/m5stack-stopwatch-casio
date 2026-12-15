# M5Stack StopWatch Ecosystem — Official Sources & Public Repositories

Reviewed 2026-12-11. Directory of official **M5Stack StopWatch C152 (`ESP32-S3R8`)**, **LVGL 9.6 (`lvgl.io/docs/open`)**, and **ESP32-S3 / ESP-IDF** hardware/SDK repositories (primary technical references for this boilerplate, summarized in [STACK-REFERENCE.md](STACK-REFERENCE.md)) alongside public simulators, reference firmwares, and community feature examples.

> Before porting code or assets from any external repository, inspect its `LICENSE`, retain required notices, and record the upstream repository and commit SHA in your project plan.

---

## 1. Official M5Stack Technical Sources & Hardware Docs

Start here when debugging bring-up, display panels (`CO5300`), power rails (`M5PM1` / `M5IOE1`), touch (`CST820` / C152-V11), audio (`ES8311` + `AW8737A`), or sleep currents:

| Repository / Source | Technical Focus & What This Boilerplate Uses It For |
| :--- | :--- |
| [m5stack/M5StopWatch-UserDemo](https://github.com/m5stack/M5StopWatch-UserDemo) | Official ESP-IDF 5.5.5 hardware evaluation & factory demo (supports C152 & C152-V11 touch controllers, multi-app HAL, IMU, Audio FFT, Badge AP, and FluidBox). |
| [m5stack/M5StopWatch-PowerDemo](https://github.com/m5stack/M5StopWatch-PowerDemo) | Official ESP-IDF 5.5.5 power benchmark suite documenting production currents (`8.89 µA` M5PM1 L0 shutdown, `20.49 µA` L1 standby with BMI270/RX8130 sleep configs). |
| [m5stack/M5Unified](https://github.com/m5stack/M5Unified) | Core starter dependency for buttons, touch, power telemetry, RTC, microphone, speaker, and `BMI270` IMU. |
| [m5stack/M5GFX](https://github.com/m5stack/M5GFX) | Core starter dependency for `CO5300` `468×468` QSPI AMOLED bring-up, panel detection, fonts, and sprite buffers. |
| [m5stack/M5PM1](https://github.com/m5stack/M5PM1) | Official PMIC driver/reference for battery %, battery mV, USB VBUS voltage, charge state, and shutdown rails. |
| [m5stack/M5IOE1](https://github.com/m5stack/M5IOE1) | I/O expander library for panel power sequencing, button inputs, and haptic vibration control. |
| [m5stack/arduino-esp32](https://github.com/m5stack/arduino-esp32) | M5Stack Arduino board definitions and variant files (this boilerplate pins versions separately in `platformio.ini`). |
| [m5stack/uiflow-micropython](https://github.com/m5stack/uiflow-micropython) & [UiFlow2 Guide](https://docs.m5stack.com/en/uiflow2/stopwatch/program) | Rapid MicroPython hardware prototyping and comparing board pin/peripheral defaults. |
| [m5stack/M5UnitUnified](https://github.com/m5stack/M5UnitUnified) | Unified driver framework when attaching external Grove / I2C M5 Units. |
| [C152 Hardware Manual](https://docs.m5stack.com/en/core/StopWatch), [M5Burner](https://docs.m5stack.com/en/download) & [Factory Restore](https://docs.m5stack.com/en/guide/stopwatch/restore_factory) | Pin maps, schematics, download/bootloader mode, and official factory firmware recovery images. |

---

## 2. Build, Flashing & UI Upstreams

| Repository | Reach for it when |
| :--- | :--- |
| [platformio/platform-espressif32](https://github.com/platformio/platform-espressif32) | Checking ESP32-S3 toolchain packages, board manifests, and build flags. |
| [espressif/esptool](https://github.com/espressif/esptool) | Diagnosing USB upload, bootloader recovery (`esptool v5` kebab-case CLI), flash partitions, and `qio_opi` artifacts. |
| [espressif/esp-idf](https://github.com/espressif/esp-idf) & [ESP32-S3 Docs](https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/index.html) | Light/deep sleep wake sources, `ULP-RISC-V`, `NimBLE`, `ESP-NOW`, `ESP-DSP` / PIE SIMD, HWCDC USB-Serial/JTAG, and core dumps. |
| **[LVGL 9.6 Open Docs (`lvgl.io/docs/open`)](https://lvgl.io/docs/open)** · [lvgl/lvgl](https://github.com/lvgl/lvgl) | Official LVGL 9.6 portal (`LV_EVENT_INVALIDATE_AREA` rounder, dual partial PSRAM buffers, `lv_observer`, round `lv_scale`, `lv_group`, `TinyTTF`, `ThorVG`/`lv_lottie`, `LV_USE_SYSMON`). |
| [ArduinoJson v7 Docs](https://arduinojson.org/) & [ESP Web Tools](https://esphome.github.io/esp-web-tools/) | Embedded JSON `Filter` parsing (`v7.4`) and same-origin GitHub Pages USB Web Serial flashing (`manifest.json` + `*-merged.bin`). |

---

## 3. Simulators, Reference Architectures & Multi-App Hubs

Learn desktop emulation, PlatformIO/ESP-IDF structure, golden-frame regression testing, and multi-app navigation:

| Repository | What to Learn / Example Scope |
| :--- | :--- |
| [zqqf16/M5StopWatch-QEMU](https://github.com/zqqf16/M5StopWatch-QEMU) | Run unmodified ESP32-S3 factory firmware in QEMU with display, buttons, touch, IMU, battery, serial console, and browser UI. |
| [ochyai/m5stack-stopwatch-simulator](https://github.com/ochyai/m5stack-stopwatch-simulator) | macOS C++ compiler-driven simulator using device font metrics, replayable sessions, and golden-frame checks. |
| [Moskic/M5StopWatch-UserDemo-Arduino](https://github.com/Moskic/M5StopWatch-UserDemo-Arduino) | MIT Arduino/PlatformIO rewrite of official `M5StopWatch-UserDemo` using `M5Unified`, LVGL, Audio FFT, and Badge AP. |
| [jacobe603/m5stack-stopwatch-reference](https://github.com/jacobe603/m5stack-stopwatch-reference) | Hardware-verified C152 reference & multi-app firmware structured for LLM-assisted development. |
| [esphub-ai/awesome-m5stack-stopwatch](https://github.com/esphub-ai/awesome-m5stack-stopwatch) | ESP-IDF v5.5.4 wireless OTA app catalog (`chronotrace`, `factory-demo`, `xiaozhi` AI voice assistant). |
| [wujin941005/stopwatch-hub](https://github.com/wujin941005/stopwatch-hub) | Multi-app C152 firmware hub and app-switching UI patterns. |
| [wararyo/M5StopWatch-wararyoLauncher](https://github.com/wararyo/M5StopWatch-wararyoLauncher) | Host multi-firmware launcher architecture (`M5StopWatch-MultiFirm`). |
| [bmorcelli/Launcher](https://github.com/bmorcelli/Launcher) | Community multi-firmware SD/OTA launcher patterns (verify C152 partition compatibility before flashing). |

---

## 4. Public Community Feature Examples (By Capability)

### A. AI Companions, Voice (`ES8311` Mic/Speaker), BLE & ESP-NOW Bridges

Great references for audio capture/playback, BLE GATT, WebSocket/MQTT status rings, and host-companion protocols:

| Repository | Key Feature / Project Idea |
| :--- | :--- |
| [GOROman/vibewatch](https://github.com/GOROman/vibewatch) | Tactile M5Stack StopWatch controller for AI-assisted coding workflows. |
| [ananhq/anan-iphone-use](https://github.com/ananhq/anan-iphone-use) | ESP32-S3 MCP firmware for iPhone USB input with guided C152 board adaptation. |
| [styles01/hermes-watch](https://github.com/styles01/hermes-watch) | Push-to-talk voice remote, procedural avatar, status ring, desktop simulator, and Wi-Fi OTA. |
| [digitsisyph/codex-micro-stopwatch](https://github.com/digitsisyph/codex-micro-stopwatch) | BLE controller, quota dashboard, and optional USB microphone bridge. |
| [liptoxli/M5stopwatch-vibecoding](https://github.com/liptoxli/M5stopwatch-vibecoding) | Coding status dial, BLE voice controller, and macOS virtual microphone pipeline. |
| [alexjc-tech/cc-island](https://github.com/alexjc-tech/cc-island) | AI coding usage monitor rendered cleanly on the round AMOLED screen. |
| [Do-fei/kurisu-codex-stopwatch](https://github.com/Do-fei/kurisu-codex-stopwatch) | Character-themed AI usage, state ring, and voice workflow companion. |
| [BTCUP99/jax-stopwatch](https://github.com/BTCUP99/jax-stopwatch) | Push-to-talk voice-to-webhook / agent trigger from the wrist. |
| [EthanM2025/meme](https://github.com/EthanM2025/meme) | Press-to-talk handheld voice input paired with a macOS companion server. |
| [s-iwaki-d/m5stack-claude-meter](https://github.com/s-iwaki-d/m5stack-claude-meter) | Standalone Wi-Fi usage meter with session/weekly radial rings (no host daemon needed). |
| [allinnb/hermes-gadget-sdk](https://github.com/allinnb/hermes-gadget-sdk) & [Adolanium/hermes-gadget-sdk](https://github.com/Adolanium/hermes-gadget-sdk) | Voice & text workflows across ESP32 firmware, host client, and simulator. |
| [samyeei/dot-on-wrist](https://github.com/samyeei/dot-on-wrist) | Wrist bridge connecting AI voice prompts across StopWatch and host clients. |
| [Zane-SI/baize-watch](https://github.com/Zane-SI/baize-watch) | Desktop telemetry monitor service paired with StopWatch firmware. |
| [Dissipative-ATLAS/Stopwatch-Micro](https://github.com/Dissipative-ATLAS/Stopwatch-Micro) & [xuruiray/Stopwatch-Micro](https://github.com/xuruiray/Stopwatch-Micro) | Bilingual UI and wireless quota/companion compatibility layers. |
| [s-iwaki-d/esp32-muse-g2](https://github.com/s-iwaki-d/esp32-muse-g2) | StopWatch-to-glasses bridge over BLE & Cloudflare Workers. |
| [Googler0825/m5-stopwatch-dashboard-oss](https://github.com/Googler0825/m5-stopwatch-dashboard-oss) | Open-source status dashboard for 3D printers and local AI activity. |
| [janrod/voiceink-button](https://github.com/janrod/voiceink-button) | Encrypted ESP-NOW wireless push-to-talk remote with companion dongle. |
| [vokako/kiro-stopwatch](https://github.com/vokako/kiro-stopwatch) | BLE HID keyboard, sensor hub, virtual mic, animated avatar, and browser dashboard. |
| [GOROman/muse-stopwatch](https://github.com/GOROman/muse-stopwatch) | C152 wearable app and companion architecture. |
| [Jiaranbb/voice-coding-badge](https://github.com/Jiaranbb/voice-coding-badge) | Voice-coding badge firmware on StopWatch hardware. |
| [omiya-bonsai/M5STOPWATCH-CodexMonitor](https://github.com/omiya-bonsai/M5STOPWATCH-CodexMonitor) | Arduino MQTT status dial with radial gauges and `M5IOE1` vibration alerts. |
| [vigorcao/stopwatch_aiagent](https://github.com/vigorcao/stopwatch_aiagent) | Animated companion pet firmware paired with a macOS helper. |
| [minmengxhw-cpu/sinan-stopwatch](https://github.com/minmengxhw-cpu/sinan-stopwatch), [micbou80/red-stopwatch](https://github.com/micbou80/red-stopwatch) & [clu729/StopWatch](https://github.com/clu729/StopWatch) | Additional voice assistant & desktop companion firmware explorations. |

### B. Graphics, 60 FPS Avatars, Particle/Fluid Physics & `BMI270` IMU Games

Study direct-render framebuffers, circular clipping math, tilt/shake physics, and touch interaction:

| Repository | Key Feature / Project Idea |
| :--- | :--- |
| [Trentct/m5stack-stopwatch-avatar](https://github.com/Trentct/m5stack-stopwatch-avatar) | Procedural 60 FPS animated avatar engine tuned for the round AMOLED panel. |
| [robustonian/M5StopWatch-Flux](https://github.com/robustonian/M5StopWatch-Flux) | Direct-render neon particle watch face (`~1,300` particles reacting to `BMI270` tilt, shake & `CST820` touch). |
| [Yuikawa-Akira/SpherePongWars](https://github.com/Yuikawa-Akira/SpherePongWars) | Real-time generative circular Pong Wars with touch, IMU control, and haptic feedback. |
| [nananauno/M5-guruguru](https://github.com/nananauno/M5-guruguru) | Interactive IMU/touch character follower demo. |
| [omiya-bonsai/STOPWATCH-FluidBox](https://github.com/omiya-bonsai/STOPWATCH-FluidBox) | Real-time fluid physics simulation (later integrated into official `M5StopWatch-UserDemo`). |
| [Corvelis/keshin2d-m5stack](https://github.com/Corvelis/keshin2d-m5stack) | 2D character rendering demo (`Keshin2D`) running on StopWatch & CoreS3. |
| [VolosR/M5Stopwatch](https://github.com/VolosR/M5Stopwatch) | Lightweight custom C/GFX UI example for StopWatch. |
| [Mar-A-git/StopWatch_Action](https://github.com/Mar-A-git/StopWatch_Action) | Two-watch interactive `ESP-NOW` motion game. |
| [oliverxing2025/StopWatch-ChronoTrace](https://github.com/oliverxing2025/StopWatch-ChronoTrace) | Particle clock and fluid simulation watch face. |
| [hortense667/PocketTuring](https://github.com/hortense667/PocketTuring) | Real-time Turing reaction-diffusion pattern shader on round AMOLED. |
| [wzc-ok/m5stopwatch_gravity_maze_demo](https://github.com/wzc-ok/m5stopwatch_gravity_maze_demo) | Tilt-controlled gravity maze game extending official UserDemo (EN/ZH docs). |
| [NagArgon/M5StopWatch-Drops](https://github.com/NagArgon/M5StopWatch-Drops) | IMU-driven physics toy where circular badges tumble and stack. |
| [m-tkg/M5StopwatchEarth](https://github.com/m-tkg/M5StopwatchEarth) | 3D Earth globe with live day/night terminator shading. |
| [xuruiray/Ratchet-StopWatch](https://github.com/xuruiray/Ratchet-StopWatch) | Standalone `Ratchet` Mooncake app extracted from `M5StopWatch-UserDemo`. |

### C. BLE HID Remotes, Automotive/OBD-II, Learning & Everyday Utilities

Practical templates for BLE HID keyboards/mice, OBD-II CAN/BLE telemetry, timers, and flashcard apps:

| Repository | Key Feature / Project Idea |
| :--- | :--- |
| [yanxuceo/knoedel-watch](https://github.com/yanxuceo/knoedel-watch) | Animated flashcard & vocabulary trainer (German course on round AMOLED). |
| [temosy/m5-stopwatch-pics](https://github.com/temosy/m5-stopwatch-pics) | BLE traffic-signal (PICS) receiver & circular HUD prototype. |
| [cerary/OBD-HUB-WATCH](https://github.com/cerary/OBD-HUB-WATCH) | Automotive OBD-II (`OBDLink CX`) round gauge with G-force, data freshness & power management. |
| [six-ddc/M5StopWatch-Kids](https://github.com/six-ddc/M5StopWatch-Kids) | Kids flashcard & arithmetic/English learning firmware. |
| [3110/M5WatchClicker](https://github.com/3110/M5WatchClicker) | BLE presentation clicker remote using StopWatch buttons. |
| [timit3-github/even-r1-m5stopwatch](https://github.com/timit3-github/even-r1-m5stopwatch) | Even R1 smart-ring / BLE compatible wrist remote. |
| [tallboyzt/fmo-stopwatch](https://github.com/tallboyzt/fmo-stopwatch) | Amateur radio (`FMO`) companion firmware. |
| [ywang408/m5-stopwatch-pomodoro](https://github.com/ywang408/m5-stopwatch-pomodoro) | Focused Pomodoro countdown timer for the 1.75" round AMOLED. |
| [xisai/M5Stack_Stopwatch_BLE_Mouse](https://github.com/xisai/M5Stack_Stopwatch_BLE_Mouse) & [Yeq6X/m5stopwatch-ble-mouse](https://github.com/Yeq6X/m5stopwatch-ble-mouse) | BLE HID trackpad/mouse with touch drag & scroll gestures. |
| [ukogan/stopwatchhacks](https://github.com/ukogan/stopwatchhacks) | Bluetooth HID Google TV remote. |
| [aigamoid/pulsedial](https://github.com/aigamoid/pulsedial) | Unofficial Spotify media remote for StopWatch. |
| [ShinoharaTa/m5stopwatch-badge](https://github.com/ShinoharaTa/m5stopwatch-badge) | Conference avatar + social QR code badge firmware. |
| [chenshixin/baby-feed-watch](https://github.com/chenshixin/baby-feed-watch) | Standalone baby-feeding timer & tracker. |
| [e7h4n/coffee-watch](https://github.com/e7h4n/coffee-watch) | Brew-ratio & pour-over timer specification and prototype. |
| [Rickybit/stopwatch-navi](https://github.com/Rickybit/stopwatch-navi) | BLE turn-by-turn arrow navigation display. |
| [101ta28/m5stopwatch-slide-switcher](https://github.com/101ta28/m5stopwatch-slide-switcher) | Minimal slide-switcher remote. |
| [nananauno/LaundryDispenser](https://github.com/nananauno/LaundryDispenser) | Automated laundry dispenser controller built with StopWatch. |

### D. Boilerplate Reference Implementations (`LegendaryLionMan/m5stack-stopwatch-*`)

| Repository | What to Learn / Example Scope |
| :--- | :--- |
| [LegendaryLionMan/m5stack-stopwatch-casio](https://github.com/LegendaryLionMan/m5stack-stopwatch-casio) | `~49 FPS` partial-invalidation LVGL 9.6 dial, Open-Meteo weather, DST alarm, NVS safe mode, and Web Serial + SoftAP Setup Hub. |
| [LegendaryLionMan/m5stack-stopwatch-bearwatch](https://github.com/LegendaryLionMan/m5stack-stopwatch-bearwatch) | Financial line/candlestick charts, price alerts, golden PNG regression suite, and Web Setup Hub. |
| [LegendaryLionMan/m5stack-stopwatch-ampwatch](https://github.com/LegendaryLionMan/m5stack-stopwatch-ampwatch) | Streaming MP3/AAC Web Radio via `ES8311` + `AW8737A`, 46-brick bezel spectrum visualizers, DSP EQ, and curved playlist UI. |
| [LegendaryLionMan/m5stack-stopwatch-pixelpocketcolor](https://github.com/LegendaryLionMan/m5stack-stopwatch-pixelpocketcolor) | Retro 8-bit virtual pet (`10` species, `3` round mini-games, `BMI270` step care, burn-in-safe `#000000` AOD, dual-slot CRC NVS saves, and `24`-entry `LogRing` USB diagnostics). |

---

## 5. Where Our Power Telemetry Came From

- **Radio Watch and Casio** use the official [M5Unified power API](https://github.com/m5stack/M5Unified/blob/master/src/utility/Power_Class.hpp) in each project's `src/hw/device_power.cpp`. Radio reads battery percentage, battery voltage, VBUS voltage and charge state. Its adapter treats unavailable voltage values as absent and checks VBUS or charge state before battery sleep. The serial and setup presentation are project code.
- **Bear Watch** uses `M5.Power.getBatteryLevel()` for diagnostics and serial status in `src/main_esp32.cpp`. Its broader status payload comes from the app.
- **Future ports** can start with `M5StopWatch-PowerDemo` and the sibling adapter that exercised it. Record the `M5Unified` version and verify units, unavailable values, USB versus battery readings, and any sleep behavior on a physical watch.

Before copying code or media, review the upstream license, retain required notices, and record the source revision. For upgrades, review upstream changes and run the relevant native, firmware, and physical checks against the selected version.

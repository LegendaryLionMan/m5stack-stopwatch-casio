---
name: stopwatch-power-telemetry
description: Add or diagnose M5Stack StopWatch C152 battery, charging and USB VBUS telemetry, or verify that AMOLED idle, sleep, and wake work on USB and battery.
---

# StopWatch power and telemetry

1. Start with [STACK-REFERENCE.md](../../../04.%20Documentation/STACK-REFERENCE.md), [the ecosystem map's telemetry references](../../../04.%20Documentation/M5STACK-ECOSYSTEM.md#5-where-our-power-telemetry-came-from), official [`m5stack/M5StopWatch-PowerDemo`](https://github.com/m5stack/M5StopWatch-PowerDemo) benchmarks (`~8.89 µA` `M5PM1` `L0` shutdown, `~20.49 µA` `L1` standby with `LDO3V3_EN_PP` powering only `RX8130CE` + `BMI270`), and [Playbook Section 3](../../../04.%20Documentation/HARDWARE-PLAYBOOK.md#3-cpu-scaling-zero-lag-input--usb-safe-sleep). **Safety:** on early `v1.0` body stickers, the pin marked `BAT` is `5V IN` (fixed in `v1.0.1`). Compare `M5Unified`'s `M5.Power` (`M5PM1` `0x6E`) API at the pinned version with the Radio Watch and Casio adapters before adding another driver.
2. Keep CPU floor at `80 MHz` (never `40 MHz`, which breaks M5GFX QSPI / internal I²C) and boost to `240 MHz` before rendering transitions. Keep validity and units explicit in both the device adapter and its UI or protocol, verify unavailable readings, and pace I²C polling around touch/IMU traffic.
3. For AOD or sleep changes, verify USB serial stays usable when USB is attached. Check that battery sleep restores the screen and clears wake sources on rejection or failure. Record the observed cause for button, timer, and other supported wake paths in the [test matrix](../../../03.%20Testing/TESTING.md).
4. Capture readings with USB attached, on battery, and during attach/detach. Compare against the known setup, include the board revision and firmware version, and record which power transitions and inputs were actually observed.

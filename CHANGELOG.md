# Changelog

All notable changes to the **Innova Fancoil Climate Control** project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [2.0.0] - 2026-12-09

### ⚠️ Breaking Changes
* **Home Assistant `2026.11.0+` Minimum Version**: The custom integration now targets Home Assistant `2026.11.0+` (`hacs.json`), using Home Assistant's native `modbus` / `usb` core dependencies, `modbus-connection`, `probatio`, and `SerialPortSelector` (`serialx` + ESPHome `serial_proxy`).
* **ESPHome `2026.11.0+` & `esp-idf`**: All ESPHome example configurations and packages now target ESPHome `2026.11.0+`; Atom Lite (`ESP32`) configurations have been migrated from the deprecated `arduino` framework to `esp-idf`.

### ✨ Added
* **Shared Core Modbus Bus & Native Serial Proxy Support**: Switched connection lifecycle to `homeassistant.components.modbus.async_get_unit` and `async_get_temporary_unit` so multiple fancoil slave IDs share a single RS-485 serial port or RTU-over-TCP bridge cleanly, alongside native `SerialPortSelector` support (`serialx` and ESPHome `serial_proxy`).
* **Automatic Board Family Detection (`board_family: auto`)**: Added [`InnovaFancoil.async_detect_board_family`](innova_modbus/src/innova_modbus/device.py) and set Auto-detect as the setup default so `n273025d` (Modern) vs `n273025c` (Legacy) controllers are detected automatically during setup or reconfiguration.
* **Home Assistant Repairs (`filter_cleaning_required` & `hardware_fault`)**: Active air filter cleaning alerts (bit 10) and hardware sensor/bus faults automatically raise localized Home Assistant Repair issues and clear themselves once resolved (or on entry removal).
* **Translated `enum` Status Sensors & Dynamic Setpoint Bounds**: Converted Operating Status and Fan Status to `SensorDeviceClass.ENUM` using `InnovaOperatingStatus` / `InnovaFanStatus` with full English and Dutch state translations; added the `Enforce Web Setpoint Limits` (`web_setpoint_restriction`) configuration switch and dynamic `min_temp` / `max_temp` support honoring `SPL_W` / `SPH_W`.
* **Live Disconnect Detection, Enriched `DeviceInfo` & `quality_scale.yaml`**: Subscribed to `ModbusUnit.on_connection_lost` for instant offline availability updates, added `hw_version` (firmware ID) and `configuration_url` (ESPHome web UI link) to device metadata, and added `custom_components/innova_climate/quality_scale.yaml`.
* **Home Assistant Integration Test Suite & Type Checking**: Added a comprehensive `pytest-homeassistant-custom-component` suite (`tests/`) covering setup/unload, config/discovery/reconfigure/options flows, entity actions, all 8 platforms, Repairs, diagnostics redaction, device triggers, and repository parity/Hassfest consistency, plus strict `mypy` and expanded `ruff` checks.
* **`innova_modbus` v0.3.0**: Added native `modbus_connection.ModbusUnit` support (`set_message_spacing`, `require_timeout`), `async_validate()`, `async_detect_board_family()`, `async_set_setpoint_restriction()`, `InnovaOperatingStatus` / `InnovaFanStatus` enums, and PEP 561 `py.typed` typing markers supporting Python `3.12–3.14`.
* **Marketplace & Brand Standards**: Added `categories` (`climate`) and `connectivity` (`modbus`) to `manifest.json`, complete redesigned `brand/` (`icon`/`logo`) assets, Dependabot automation, and HA device registry lookup via `async_get_device_by_identifier`.

### 🔄 Changed
* **Schemas, Actions & Entities**: Migrated `config_flow.py`, `services.py`, and `device_trigger.py` to `probatio`; migrated entity actions (`set_supervisor_mode`, `set_room_temperature_offset`, `set_keypad_lock`) to `service.async_register_platform_entity_service`; moved action strings into `translations/{en,nl}.json` (removed redundant `strings.json`); added `InnovaConfigEntry` typing and `PARALLEL_UPDATES` across all platforms; updated `t1_sensor_offset` to `NumberDeviceClass.TEMPERATURE_DELTA` (`"temperature_delta"` in ESPHome packages); and removed hardcoded switch icons in favor of `icons.json`.
* **Coordinator & Config Flow Hardening**: Improved initial alarm/window-contact baseline tracking to prevent spurious startup events, ensured `device_id` is included in bus events, narrowed Zeroconf matching to `("innova", "fancoil")` with automatic IP updates by MAC address, enabled editing `board_family` in Reconfigure with `unique_id` collision checks, and switched manual refresh button presses to immediate `async_refresh()`.
* **ESPHome 2027.3-Ready Legacy Packages**: Replaced deprecated `force_new_range` with `reuse_previous_range: false` and split slow registers onto a dedicated `300s` `modbus_controller` (`innova_fan_slow`) in `packages/innova_n273025{d,c}.yaml` to eliminate all `skip_updates` deprecation warnings.

### 🐛 Fixed
* **Optional Register Skipping (`innova_modbus`)**: Transient `ModbusTimeoutError` / `ModbusConnectionError` failures no longer permanently mark optional register batches (such as `FSW` flap register `457`) as unsupported; batches are only skipped when the device explicitly returns an illegal-address/illegal-function Modbus exception.
* **Hassfest Compliance**: Fixed duplicate state/default icon definitions in `icons.json`, normalized `manifest.json` key ordering, removed leftover single-quoted translation placeholders, and updated ESPHome C++ component signatures to `const StringRef &`.

---

## [1.1.0] - 2026-11-09

### ✨ Added
* **Water Temperature $T_2$ Threshold Controls (#6)**:
  * Added **Minimum Water Temperature Heating ($L_{LO}$)** (`Register 510` on `n273025d` / `Register 218` on `n273025c`, $20.0\ ^\circ\text{C} \text{ to } 50.0\ ^\circ\text{C}$) and **Maximum Water Temperature Cooling ($L_{HI}$)** (`Register 511` / `Register 219`, $5.0\ ^\circ\text{C} \text{ to } 25.0\ ^\circ\text{C}$) across the Home Assistant integration (`number` entities), `innova-modbus` library, and standalone ESPHome YAML packages.
* **Filomuro Multi-Position Flap Control (`Register 457`)**:
  * Added `InnovaFlapMode` (`auto` -> `0`, `position_1` -> `1`, `position_2` -> `2`, `position_3` -> `3`, `swing` -> `7`).
  * Added dedicated **Flap Position** (`select`) entity and multi-position `swing_modes` on the **Thermostat** (`climate`) entity so Filomuro and Airleaf dampers can be opened fully (`Position 3`), held at intermediate angles (`Position 1` / `Position 2`), returned to `Auto`, or set to `Oscillating Swing` (`7`).
* **Display LED & Setpoint Range Controls (`n273025d`)**:
  * Added **Turn Off Display LED** (`switch`, Program Register `553` Bit 11) for bedroom stealth mode.
  * Added **Web Minimum Setpoint ($SP_{L,W}$)** (`Register 453`) and **Web Maximum Setpoint ($SP_{H,W}$)** (`Register 454`) configuration `number` entities.
* **Home Assistant 2026.11 Marketplace & Quality Scale Updates**:
  * Updated `hacs.json` (`homeassistant: "2025.1.0"`), added `"loggers"` to `manifest.json` for 1-click UI debug logging, redacted network host/IP in `diagnostics.py`, and updated documentation for the Home Assistant Marketplace transition.

### 🐛 Fixed & Optimized
* **Fixed Filomuro Halfway-Opening Flap Bug**: Previously, toggling Flap Swing ON wrote `1` (`Position 1` = fixed 45° / halfway open on Filomuro) instead of `7` (`Oscillating Swing`).
* **Fixed Operational Status, Fan Status & `HVACAction` Decoding**:
  * Parsed Program Register (`553` / `201`) before Status Register (`150` / `104`) so `power_on` is always synchronized before evaluating status bits.
  * Prioritized Water-Wait Fan-Stop status bits (`Bits 2–6` on modern, `Bits 2–4` on legacy) over active Cooling/Heating bits (`Bits 0–1`), accurately reporting `HVACAction.IDLE` and `"Fan Stopped (Water T2 too cold/warm...)"` when the unit is waiting on heat pump water temperature.
  * Reported `"Stopped (Target reached)"` for `fan_status_description` when the room setpoint is satisfied and `fan_rpm == 0`.
* **Eliminated Post-Write UI Bounce**: Added `async_notify_write(delay=2.0)` to `InnovaCoordinator` so optimistic state updates broadcast immediately while debouncing the hardware follow-up poll by 2.0 seconds until the PCB settles.
* **Fast / Slow Register Polling & Optional Register Fallback**: Split Modbus reads into fast telemetry batches (every poll) and slow configuration batches (every 6th poll or after writes), cutting RS485 traffic by ~43% and gracefully handling older firmware revisions that reject optional registers (`218–219`, `457`, `510–511`).
* **Legacy `n273025c` Decoding Parity**: Unified float rounding, disconnected probe detection (`<= -30.0 °C`), window contact polarity, and `web_*` supervisor flags between modern and legacy boards.

---

## [1.0.0] - 2026-08-31

### 🚀 Major Architectural Milestone: Native Home Assistant HACS Integration

This release introduces a native Home Assistant Custom Integration and a lightweight dual-mode ESPHome bridge architecture, eliminating heavy microcontroller C++ compilation while unlocking 1-click HACS updates.

### ✨ Added
* **Native Home Assistant Custom Integration (`custom_components/innova_climate/`)**:
  * Full climate thermostat entity supporting `Off`, `Heat`, `Cool`, `Auto` modes.
  * Real-time HVAC action state reporting (`heating`, `cooling`, `idle`, `off`).
  * Precise 0.5 °C temperature stepping (16.0 °C to 30.0 °C).
  * Fan modes (`Auto`, `Low / Night`, `High / Max`) and presets (`Sleep`, `Boost`, `None`).
  * Sensors: Room Temperature ($T_1$), Inlet Water Temperature ($T_2$), Coil Water Temperature ($T_3$), Relative Humidity ($RH$).
  * Dynamic diagnostic sensors: Operating status, fan speed status, alarm fault codes, and firmware version ($v1.9$).
  * Binary sensors: Problem alarm sensor, window contact ($IN1$), and temperature probe connectivity ($T_2$, $T_3$).
  * Controls: Remote Supervisor Mode switch, touch keypad lock switch, motorized flap swing switch, room temp calibration offset slider ($-1.2\ ^\circ\text{C}$ to $+1.2\ ^\circ\text{C}$), and manual refresh button.
  * Event entity: Dispatches Home Assistant bus events and automation triggers for alarms, fault clearances, and air filter maintenance.
* **Dual-Mode ESPHome Stream Server Bridge (`examples/`)**:
  * Pre-configured for **M5Stack NanoC6** (`m5nanoc6-serial-proxy.yaml`) and **M5Stack Atom Lite** (`m5atom-serial-proxy.yaml`).
  * Runs Modbus RTU-over-TCP stream server on **port 8899** alongside native ESPHome API serial proxy and Bluetooth BLE Proxy.
* **Standalone `innova-modbus` Python Device Library (`innova_modbus/`)**:
  * Async Python library with automated hardware board family detection (`n273025d` modern & `n273025c` legacy bridge).
  * Cross-version PyModbus compatibility supporting PyModbus 3.8 through 3.13+ (`device_id` / `slave` / `unit` keyword adaptation).
  * Comprehensive Pytest unit test suite with 100% test coverage.
* **Hardware-Aware Smart Sensor Filtering**:
  * Automatically filters out unconnected hardware probes on 2-pipe fancoil systems (such as unused $T_3$ coil probes returning $-51.0\ ^\circ\text{C}$ open circuit and uninstalled $RH$ humidity sensors).
* **Brand Assets & Translations**:
  * High-resolution icons and logos (`icon.png`, `icon@2x.png`) for Home Assistant and HACS.
  * Complete Material Design Icons mapping (`icons.json`).
  * 100% dual-language localization in **Dutch (`nl.json`)** and **English (`en.json`)**.
* **Centralized 8-Chapter Technical Wiki (`docs/wiki/`)**:
  * Complete documentation covering thermodynamics, continuous inverter BLDC regulation, low-temp heat pump operation ($< 30^\circ\text{C}$ water), Modbus register maps, and step-by-step setup guides.
* **Automated GitHub Actions CI**:
  * Official Home Assistant Hassfest validation, HACS action validation, Pytest matrix (Python 3.12 & 3.13), and ESPHome configuration tests.

### 🛡️ Backwards Compatibility
* Preserved legacy standalone ESPHome C++ components (`components/innova_climate/`) and packages (`packages/`) for users who wish to keep their existing on-device C++ setups without recompilation overhead.

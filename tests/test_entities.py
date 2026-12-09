"""Tests for all Innova Climate entity platforms."""

from __future__ import annotations

import pytest
from homeassistant.components.climate import (
    ATTR_FAN_MODE,
    ATTR_HVAC_MODE,
    ATTR_PRESET_MODE,
    ATTR_SWING_MODE,
    FAN_AUTO,
    FAN_HIGH,
    FAN_LOW,
    PRESET_BOOST,
    PRESET_NONE,
    PRESET_SLEEP,
    SERVICE_SET_FAN_MODE,
    SERVICE_SET_HVAC_MODE,
    SERVICE_SET_PRESET_MODE,
    SERVICE_SET_SWING_MODE,
    SERVICE_SET_TEMPERATURE,
    SWING_OFF,
    SWING_ON,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.components.climate import (
    DOMAIN as CLIMATE_DOMAIN,
)
from homeassistant.components.number import (
    ATTR_VALUE,
    SERVICE_SET_VALUE,
    NumberDeviceClass,
)
from homeassistant.components.number import DOMAIN as NUMBER_DOMAIN
from homeassistant.components.select import ATTR_OPTION, SERVICE_SELECT_OPTION
from homeassistant.components.select import DOMAIN as SELECT_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_TEMPERATURE,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from modbus_connection import ModbusTimeoutError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
)

from custom_components.innova_climate.const import (
    CONF_BOARD_FAMILY,
    CONF_CONNECTION_TYPE,
    CONF_HOST,
    CONF_PORT,
    CONF_SLAVE_ID,
    CONNECTION_TYPE_TCP,
    DOMAIN,
    EVENT_INNOVA_ALARM,
)
from custom_components.innova_climate.innova_modbus import (
    InnovaBoardFamily,
    InnovaFanStatus,
    InnovaOperatingStatus,
    InnovaRegistersModern,
)
from custom_components.innova_climate.switch import SWITCH_DESCRIPTIONS
from tests.conftest import MockModbusUnit, build_legacy_registers


async def test_climate_entity_state_and_controls(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test climate entity attributes, controls, validation, and error wrapping."""
    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    entity_id = "climate.innova_fancoil_1_thermostat"
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == HVACMode.HEAT
    assert state.attributes["current_temperature"] == 21.5
    assert state.attributes["temperature"] == 22.0
    assert state.attributes["current_humidity"] == 48.0
    assert state.attributes["hvac_action"] == HVACAction.HEATING
    assert state.attributes["fan_mode"] == FAN_AUTO
    assert state.attributes["preset_mode"] == PRESET_NONE
    assert state.attributes["swing_mode"] == SWING_OFF
    assert state.attributes["supported_features"] & ClimateEntityFeature.SWING_MODE

    # Set target temperature
    await hass.services.async_call(
        CLIMATE_DOMAIN,
        SERVICE_SET_TEMPERATURE,
        {ATTR_ENTITY_ID: entity_id, ATTR_TEMPERATURE: 23.5},
        blocking=True,
    )
    assert (InnovaRegistersModern.SP, 235) in patch_modbus_unit.written_registers
    assert hass.states.get(entity_id).attributes["temperature"] == 23.5

    # Set fan mode -> low (Night) -> preset becomes sleep
    await hass.services.async_call(
        CLIMATE_DOMAIN,
        SERVICE_SET_FAN_MODE,
        {ATTR_ENTITY_ID: entity_id, ATTR_FAN_MODE: FAN_LOW},
        blocking=True,
    )
    assert (InnovaRegistersModern.PRG, 1) in patch_modbus_unit.written_registers
    state = hass.states.get(entity_id)
    assert state.attributes["fan_mode"] == FAN_LOW
    assert state.attributes["preset_mode"] == PRESET_SLEEP

    # Set preset boost -> max fan speed
    await hass.services.async_call(
        CLIMATE_DOMAIN,
        SERVICE_SET_PRESET_MODE,
        {ATTR_ENTITY_ID: entity_id, ATTR_PRESET_MODE: PRESET_BOOST},
        blocking=True,
    )
    assert (InnovaRegistersModern.PRG, 2) in patch_modbus_unit.written_registers
    state = hass.states.get(entity_id)
    assert state.attributes["fan_mode"] == FAN_HIGH
    assert state.attributes["preset_mode"] == PRESET_BOOST

    # Set swing mode -> swing_on (register 7)
    await hass.services.async_call(
        CLIMATE_DOMAIN,
        SERVICE_SET_SWING_MODE,
        {ATTR_ENTITY_ID: entity_id, ATTR_SWING_MODE: SWING_ON},
        blocking=True,
    )
    assert (InnovaRegistersModern.FSW, 7) in patch_modbus_unit.written_registers
    assert hass.states.get(entity_id).attributes["swing_mode"] == SWING_ON

    # Set HVAC mode -> cool, then turn off & turn on
    await hass.services.async_call(
        CLIMATE_DOMAIN,
        SERVICE_SET_HVAC_MODE,
        {ATTR_ENTITY_ID: entity_id, ATTR_HVAC_MODE: HVACMode.COOL},
        blocking=True,
    )
    assert (InnovaRegistersModern.MAN, 2) in patch_modbus_unit.written_registers
    assert hass.states.get(entity_id).state == HVACMode.COOL

    await hass.services.async_call(
        CLIMATE_DOMAIN,
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: entity_id},
        blocking=True,
    )
    assert hass.states.get(entity_id).state == HVACMode.OFF

    await hass.services.async_call(
        CLIMATE_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: entity_id},
        blocking=True,
    )
    assert hass.states.get(entity_id).state == HVACMode.COOL

    # Invalid fan/preset/swing option raises ServiceValidationError
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_SET_FAN_MODE,
            {ATTR_ENTITY_ID: entity_id, ATTR_FAN_MODE: "turbo"},
            blocking=True,
        )

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_SET_PRESET_MODE,
            {ATTR_ENTITY_ID: entity_id, ATTR_PRESET_MODE: "eco"},
            blocking=True,
        )

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_SET_SWING_MODE,
            {ATTR_ENTITY_ID: entity_id, ATTR_SWING_MODE: "invalid_flap"},
            blocking=True,
        )

    # Modbus write timeout raises HomeAssistantError
    patch_modbus_unit.write_error = ModbusTimeoutError("Write failed")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_SET_TEMPERATURE,
            {ATTR_ENTITY_ID: entity_id, ATTR_TEMPERATURE: 20.0},
            blocking=True,
        )


async def test_sensor_and_platform_filtering_modern_vs_legacy(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test modern vs legacy smart entity filtering and entity registry defaults."""
    # 1. Modern board exposes T3, RH, flap_position_select, and disabled-by-default entities
    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    assert (
        hass.states.get("sensor.innova_fancoil_1_inlet_water_temperature_t2").state
        == "42.0"
    )
    assert (
        hass.states.get("sensor.innova_fancoil_1_coil_water_temperature_t3").state
        == "40.5"
    )
    assert hass.states.get("sensor.innova_fancoil_1_relative_humidity").state == "48.0"
    assert hass.states.get("sensor.innova_fancoil_1_firmware_version").state == "v1.9"
    assert (
        hass.states.get("sensor.innova_fancoil_1_operating_status").state
        == InnovaOperatingStatus.HEATING.value
    )
    assert (
        hass.states.get("sensor.innova_fancoil_1_fan_status").state
        == InnovaFanStatus.RUNNING.value
    )
    assert (
        hass.states.get(
            "binary_sensor.innova_fancoil_1_coil_water_probe_t3_connected"
        ).state
        == STATE_ON
    )
    assert hass.states.get("select.innova_fancoil_1_flap_position") is not None

    dev_reg = dr.async_get(hass)
    device_entry = dev_reg.async_get_device_by_identifier(
        (DOMAIN, f"{tcp_config_entry.entry_id}_1"),
        tcp_config_entry.entry_id,
    )
    assert device_entry is not None
    assert device_entry.hw_version == "1190"
    assert device_entry.configuration_url == "http://192.168.1.80"

    ent_reg = er.async_get(hass)
    prefix = f"{tcp_config_entry.entry_id}_1"
    for disabled_key in (
        "flap_swing",
        "web_setpoint_restriction",
        "web_min_setpoint",
        "web_max_setpoint",
    ):
        domain = (
            "switch"
            if disabled_key in ("flap_swing", "web_setpoint_restriction")
            else "number"
        )
        reg_entry = ent_reg.async_get_entity_id(
            domain, DOMAIN, f"{prefix}_{disabled_key}"
        )
        assert reg_entry is not None
        entity_obj = ent_reg.async_get(reg_entry)
        assert entity_obj is not None
        assert entity_obj.disabled_by == er.RegistryEntryDisabler.INTEGRATION

    assert await hass.config_entries.async_unload(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    # 2. Legacy board omits T3 sensor (disconnected), RH sensor (absent), flap entities & SWING_MODE
    patch_modbus_unit.registers = build_legacy_registers()
    legacy_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Legacy Innova (ID 3)",
        unique_id="innova_tcp_192.168.1.90_8899_3",
        data={
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP,
            CONF_HOST: "192.168.1.90",
            CONF_PORT: 8899,
            CONF_SLAVE_ID: 3,
            CONF_BOARD_FAMILY: InnovaBoardFamily.N273025C,
        },
    )
    legacy_entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(legacy_entry.entry_id)
    await hass.async_block_till_done()

    legacy_prefix = f"{legacy_entry.entry_id}_3"
    assert (
        ent_reg.async_get_entity_id(
            "sensor", DOMAIN, f"{legacy_prefix}_coil_water_temperature"
        )
        is None
    )
    assert (
        ent_reg.async_get_entity_id(
            "sensor", DOMAIN, f"{legacy_prefix}_relative_humidity"
        )
        is None
    )
    assert (
        ent_reg.async_get_entity_id("switch", DOMAIN, f"{legacy_prefix}_flap_swing")
        is None
    )
    assert (
        ent_reg.async_get_entity_id(
            "select", DOMAIN, f"{legacy_prefix}_flap_position_select"
        )
        is None
    )

    climate_state = hass.states.get("climate.innova_fancoil_3_thermostat")
    assert climate_state is not None
    assert not (
        climate_state.attributes["supported_features"] & ClimateEntityFeature.SWING_MODE
    )
    assert (
        hass.states.get(
            "binary_sensor.innova_fancoil_3_coil_water_probe_t3_connected"
        ).state
        == STATE_OFF
    )


async def test_switches_selects_numbers_and_button(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test switch, select, number, and button platforms."""
    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    # Switches have no hardcoded icon on entity descriptions and rely on icons.json
    for description in SWITCH_DESCRIPTIONS:
        assert description.icon is None

    switch_id = "switch.innova_fancoil_1_turn_off_display_led"
    switch_state = hass.states.get(switch_id)
    assert switch_state is not None
    assert switch_state.state == STATE_OFF
    assert "icon" not in switch_state.attributes

    await hass.services.async_call(
        "switch", SERVICE_TURN_ON, {ATTR_ENTITY_ID: switch_id}, blocking=True
    )
    assert (InnovaRegistersModern.WEB, 0x0001) in patch_modbus_unit.written_registers
    assert hass.states.get(switch_id).state == STATE_ON

    await hass.services.async_call(
        "switch", SERVICE_TURN_OFF, {ATTR_ENTITY_ID: switch_id}, blocking=True
    )
    assert hass.states.get(switch_id).state == STATE_OFF

    # Select entities
    fan_select = "select.innova_fancoil_1_fan_speed"
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: fan_select, ATTR_OPTION: "max"},
        blocking=True,
    )
    assert hass.states.get(fan_select).state == "max"

    seasonal_select = "select.innova_fancoil_1_seasonal_mode"
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: seasonal_select, ATTR_OPTION: "cooling"},
        blocking=True,
    )
    assert hass.states.get(seasonal_select).state == "cooling"

    flap_select = "select.innova_fancoil_1_flap_position"
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: flap_select, ATTR_OPTION: "position_2"},
        blocking=True,
    )
    assert (InnovaRegistersModern.FSW, 2) in patch_modbus_unit.written_registers
    assert hass.states.get(flap_select).state == "position_2"

    # Invalid select option fails with ValueError/ServiceValidationError from HA selector or entity
    with pytest.raises((ServiceValidationError, ValueError)):
        await hass.services.async_call(
            SELECT_DOMAIN,
            SERVICE_SELECT_OPTION,
            {ATTR_ENTITY_ID: flap_select, ATTR_OPTION: "bogus"},
            blocking=True,
        )

    # Number entities (t1_sensor_offset uses TEMPERATURE_DELTA)
    offset_id = "number.innova_fancoil_1_room_temperature_offset"
    offset_state = hass.states.get(offset_id)
    assert offset_state is not None
    assert (
        offset_state.attributes["device_class"] == NumberDeviceClass.TEMPERATURE_DELTA
    )

    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: offset_id, ATTR_VALUE: 0.4},
        blocking=True,
    )
    assert (InnovaRegistersModern.OS1, 4) in patch_modbus_unit.written_registers
    assert hass.states.get(offset_id).state == "0.4"

    # Button triggers immediate refresh and raises HomeAssistantError on refresh failure
    button_id = "button.innova_fancoil_1_refresh_data"
    patch_modbus_unit.registers[0] = 240  # Update room temp to 24.0 °C
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: button_id}, blocking=True
    )
    assert (
        hass.states.get("climate.innova_fancoil_1_thermostat").attributes[
            "current_temperature"
        ]
        == 24.0
    )

    patch_modbus_unit.read_error = ModbusTimeoutError("Read failed")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "button", "press", {ATTR_ENTITY_ID: button_id}, blocking=True
        )


async def test_event_entity_and_bus_events_on_transitions(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test baseline poll emits 0 events and transitions emit expected events."""
    events = async_capture_events(hass, EVENT_INNOVA_ALARM)

    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    event_entity_id = "event.innova_fancoil_1_alarm_event_notifications"
    assert len(events) == 0
    assert hass.states.get(event_entity_id).state == STATE_UNKNOWN

    coordinator = tcp_config_entry.runtime_data

    # 1. Generic alarm bit 0 -> "alarm"
    patch_modbus_unit.registers[InnovaRegistersModern.ALARMS] = 1 << 0
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert events[-1].data["event_type"] == "alarm"
    assert hass.states.get(event_entity_id).attributes["event_type"] == "alarm"

    # 2. Filter cleaning bit 10 -> "filter_cleaning_required"
    patch_modbus_unit.registers[InnovaRegistersModern.ALARMS] = 1 << 10
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert events[-1].data["event_type"] == "filter_cleaning_required"
    assert (
        hass.states.get(event_entity_id).attributes["event_type"]
        == "filter_cleaning_required"
    )

    # 3. Clear alarms -> "alarm_cleared"
    patch_modbus_unit.registers[InnovaRegistersModern.ALARMS] = 0
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert events[-1].data["event_type"] == "alarm_cleared"
    assert hass.states.get(event_entity_id).attributes["event_type"] == "alarm_cleared"

    # 4. Window contact open (bit 8 in register 151) -> "window_opened"
    patch_modbus_unit.registers[InnovaRegistersModern.ALARMS] = 1 << 8
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert any(ev.data["event_type"] == "window_opened" for ev in events)
    assert hass.states.get(event_entity_id).attributes["event_type"] == "window_opened"
    assert (
        hass.states.get("binary_sensor.innova_fancoil_1_window_contact_in1").state
        == STATE_ON
    )

    # 5. Window contact closed -> "window_closed"
    patch_modbus_unit.registers[InnovaRegistersModern.ALARMS] = 0
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert events[-1].data["event_type"] == "window_closed"
    assert hass.states.get(event_entity_id).attributes["event_type"] == "window_closed"
    assert (
        hass.states.get("binary_sensor.innova_fancoil_1_window_contact_in1").state
        == STATE_OFF
    )


async def test_dynamic_setpoint_limits_and_repair_issues(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test dynamic climate min/max_temp limits, setpoint restriction switch, and Repair issue lifecycle."""
    patch_modbus_unit.registers[InnovaRegistersModern.SPL_W] = 185  # 18.5 °C
    patch_modbus_unit.registers[InnovaRegistersModern.SPH_W] = 255  # 25.5 °C
    patch_modbus_unit.registers[InnovaRegistersModern.WEB] = 0x0000

    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    climate_id = "climate.innova_fancoil_1_thermostat"
    # Disabled web setpoint restriction keeps default 16.0 - 30.0 bounds
    climate_state = hass.states.get(climate_id)
    assert climate_state.attributes["min_temp"] == 16.0
    assert climate_state.attributes["max_temp"] == 30.0

    # Enable disabled-by-default switch and toggle it ON
    ent_reg = er.async_get(hass)
    switch_id = ent_reg.async_get_entity_id(
        "switch", DOMAIN, f"{tcp_config_entry.entry_id}_1_web_setpoint_restriction"
    )
    assert switch_id is not None
    ent_reg.async_update_entity(switch_id, disabled_by=None)
    await hass.config_entries.async_reload(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "switch", SERVICE_TURN_ON, {ATTR_ENTITY_ID: switch_id}, blocking=True
    )
    assert (InnovaRegistersModern.WEB, 0x0020) in patch_modbus_unit.written_registers
    climate_state = hass.states.get(climate_id)
    assert climate_state.attributes["min_temp"] == 18.5
    assert climate_state.attributes["max_temp"] == 25.5

    # Repair issues are created when filter/fault bits appear and deleted when cleared
    coordinator = tcp_config_entry.runtime_data
    issue_reg = ir.async_get(hass)
    filter_id = f"filter_cleaning_{tcp_config_entry.entry_id}"
    fault_id = f"hardware_fault_{tcp_config_entry.entry_id}"

    patch_modbus_unit.registers[InnovaRegistersModern.ALARMS] = (1 << 10) | (1 << 1)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    filter_issue = issue_reg.async_get_issue(DOMAIN, filter_id)
    fault_issue = issue_reg.async_get_issue(DOMAIN, fault_id)
    assert filter_issue is not None
    assert filter_issue.severity == ir.IssueSeverity.WARNING
    assert fault_issue is not None
    assert fault_issue.severity == ir.IssueSeverity.ERROR

    # Clear both alarms -> repair issues automatically removed
    patch_modbus_unit.registers[InnovaRegistersModern.ALARMS] = 0
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert issue_reg.async_get_issue(DOMAIN, filter_id) is None
    assert issue_reg.async_get_issue(DOMAIN, fault_id) is None

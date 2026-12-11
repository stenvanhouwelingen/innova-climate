"""Tests for Innova Climate actions / services."""

from __future__ import annotations

import probatio
import pytest
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from modbus_connection import ModbusTimeoutError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.innova_climate.const import (
    ATTR_ENABLED,
    ATTR_LOCKED,
    ATTR_OFFSET,
    DOMAIN,
    SERVICE_SET_KEYPAD_LOCK,
    SERVICE_SET_ROOM_TEMP_OFFSET,
    SERVICE_SET_SUPERVISOR_MODE,
)
from custom_components.innova_climate.innova_modbus import InnovaRegistersModern
from tests.conftest import MockModbusUnit


async def test_services_execute_on_targeted_climate_entity(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test all 3 entity actions target the climate entity and update hardware registers."""
    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    entity_id = "climate.innova_fancoil_1_thermostat"
    assert hass.states.get(entity_id) is not None

    await hass.services.async_call(
        DOMAIN,
        SERVICE_SET_SUPERVISOR_MODE,
        {ATTR_ENTITY_ID: entity_id, ATTR_ENABLED: True},
        blocking=True,
    )
    assert (InnovaRegistersModern.WEB, 0x000C) in patch_modbus_unit.written_registers
    assert (
        hass.states.get("switch.innova_fancoil_1_remote_supervisor_mode").state == "on"
    )

    await hass.services.async_call(
        DOMAIN,
        SERVICE_SET_ROOM_TEMP_OFFSET,
        {ATTR_ENTITY_ID: entity_id, ATTR_OFFSET: -0.5},
        blocking=True,
    )
    assert (InnovaRegistersModern.OS1, 65531) in patch_modbus_unit.written_registers
    assert (
        hass.states.get("number.innova_fancoil_1_room_temperature_offset").state
        == "-0.5"
    )

    await hass.services.async_call(
        DOMAIN,
        SERVICE_SET_KEYPAD_LOCK,
        {ATTR_ENTITY_ID: entity_id, ATTR_LOCKED: True},
        blocking=True,
    )
    assert (InnovaRegistersModern.PRG, 0x0008) in patch_modbus_unit.written_registers
    assert hass.states.get("switch.innova_fancoil_1_keypad_lock").state == "on"


async def test_services_validation_and_error_handling(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test schema range validation and HomeAssistantError wrapping on Modbus failures."""
    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    entity_id = "climate.innova_fancoil_1_thermostat"

    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_ROOM_TEMP_OFFSET,
            {ATTR_ENTITY_ID: entity_id, ATTR_OFFSET: 2.5},
            blocking=True,
        )

    patch_modbus_unit.write_error = ModbusTimeoutError("Write timed out")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_KEYPAD_LOCK,
            {ATTR_ENTITY_ID: entity_id, ATTR_LOCKED: True},
            blocking=True,
        )

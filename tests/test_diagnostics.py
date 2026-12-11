"""Tests for Innova Climate diagnostics."""

from __future__ import annotations

from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.innova_climate.const import CONF_HOST, CONF_SERIAL_PORT
from custom_components.innova_climate.diagnostics import (
    async_get_config_entry_diagnostics,
)
from tests.conftest import MockModbusUnit


async def test_diagnostics_redacts_sensitive_fields(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test diagnostics redacts host/serial_port while exposing device telemetry."""
    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    diag = await async_get_config_entry_diagnostics(hass, tcp_config_entry)
    assert diag["config_entry"]["data"][CONF_HOST] == REDACTED
    assert diag["device"]["slave_id"] == 1
    assert diag["device"]["board_family"] == "n273025d"
    assert diag["device"]["state"]["room_temperature"] == 21.5
    assert diag["device"]["state"]["target_temperature"] == 22.0


async def test_diagnostics_redacts_serial_port(
    hass: HomeAssistant,
    serial_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test diagnostics redacts serial_port on serial entries."""
    assert await hass.config_entries.async_setup(serial_config_entry.entry_id)
    await hass.async_block_till_done()

    diag = await async_get_config_entry_diagnostics(hass, serial_config_entry)
    assert diag["config_entry"]["data"][CONF_SERIAL_PORT] == REDACTED

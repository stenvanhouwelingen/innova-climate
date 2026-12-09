"""Tests for Innova Climate integration setup, unload, and coordinator lifecycle."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from modbus_connection import ModbusTimeoutError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.innova_climate.const import CONF_SCAN_INTERVAL
from tests.conftest import MockModbusUnit


async def test_setup_and_unload_entry(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test setting up and unloading a config entry cancels pending timers cleanly."""
    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    assert tcp_config_entry.state is ConfigEntryState.LOADED
    coordinator = tcp_config_entry.runtime_data
    assert coordinator.device.slave_id == 1

    # Trigger a debounced refresh timer, then unload before it fires
    await coordinator.async_notify_write(delay=10.0)
    assert coordinator._pending_refresh_unsub is not None

    assert await hass.config_entries.async_unload(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    assert tcp_config_entry.state is ConfigEntryState.NOT_LOADED
    assert coordinator._pending_refresh_unsub is None


async def test_setup_entry_comm_failure_raises_not_ready(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test initial communication failure puts entry in SETUP_RETRY."""
    patch_modbus_unit.read_error = ModbusTimeoutError("No response")

    await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    assert tcp_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_entry_link_conflict_raises_not_ready(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
) -> None:
    """Test HomeAssistantError from async_get_unit puts entry in SETUP_RETRY."""
    with patch(
        "custom_components.innova_climate.async_get_unit",
        side_effect=HomeAssistantError("Conflicting baudrate"),
    ):
        await hass.config_entries.async_setup(tcp_config_entry.entry_id)
        await hass.async_block_till_done()

    assert tcp_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_options_update_reloads_entry(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test updating options reloads the config entry with the new poll interval."""
    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    hass.config_entries.async_update_entry(
        tcp_config_entry, options={CONF_SCAN_INTERVAL: 30}
    )
    await hass.async_block_till_done()

    assert tcp_config_entry.state is ConfigEntryState.LOADED
    assert (
        tcp_config_entry.runtime_data.update_interval.total_seconds()
        == pytest.approx(30.0)
    )

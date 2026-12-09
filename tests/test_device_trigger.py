"""Tests for Innova Climate device automation triggers."""

from __future__ import annotations

from homeassistant.components.automation import DOMAIN as AUTOMATION_DOMAIN
from homeassistant.const import CONF_DEVICE_ID, CONF_DOMAIN, CONF_PLATFORM, CONF_TYPE
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.innova_climate.const import DOMAIN, EVENT_INNOVA_ALARM
from custom_components.innova_climate.device_trigger import (
    TRIGGER_TYPES,
    async_get_triggers,
)
from tests.conftest import MockModbusUnit


async def test_device_triggers_listed_and_isolated_by_device_id(
    hass: HomeAssistant,
    tcp_config_entry: MockConfigEntry,
    patch_modbus_unit: MockModbusUnit,
) -> None:
    """Test device triggers list all types and fire only for the matching device_id."""
    assert await hass.config_entries.async_setup(tcp_config_entry.entry_id)
    await hass.async_block_till_done()

    dev_reg = dr.async_get(hass)
    device_entry = dev_reg.async_get_device_by_identifier(
        (DOMAIN, f"{tcp_config_entry.entry_id}_1"),
        tcp_config_entry.entry_id,
    )
    assert device_entry is not None

    triggers = await async_get_triggers(hass, device_entry.id)
    assert {t[CONF_TYPE] for t in triggers} == set(TRIGGER_TYPES)

    calls: list[ServiceCall] = []

    @callback
    def _record_call(call: ServiceCall) -> None:
        calls.append(call)

    hass.services.async_register("test", "triggered", _record_call)

    assert await async_setup_component(
        hass,
        AUTOMATION_DOMAIN,
        {
            AUTOMATION_DOMAIN: [
                {
                    "trigger": {
                        CONF_PLATFORM: "device",
                        CONF_DOMAIN: DOMAIN,
                        CONF_DEVICE_ID: device_entry.id,
                        CONF_TYPE: "alarm",
                    },
                    "action": {
                        "service": "test.triggered",
                    },
                }
            ]
        },
    )
    await hass.async_block_till_done()

    # Fire event for a DIFFERENT device_id -> must NOT trigger
    hass.bus.async_fire(
        EVENT_INNOVA_ALARM,
        {CONF_DEVICE_ID: "other_device_id", "event_type": "alarm"},
    )
    await hass.async_block_till_done()
    assert len(calls) == 0

    # Fire event for THIS device_id -> MUST trigger
    hass.bus.async_fire(
        EVENT_INNOVA_ALARM,
        {CONF_DEVICE_ID: device_entry.id, "event_type": "alarm"},
    )
    await hass.async_block_till_done()
    assert len(calls) == 1

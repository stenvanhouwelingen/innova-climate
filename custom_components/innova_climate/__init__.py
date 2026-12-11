"""The Innova Climate integration."""

from __future__ import annotations

from homeassistant.components.modbus import async_get_unit
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_BOARD_FAMILY,
    CONF_SCAN_INTERVAL,
    CONF_SLAVE_ID,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_SLAVE_ID,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import InnovaConfigEntry, InnovaDataUpdateCoordinator
from .helpers import create_modbus_params
from .innova_modbus import InnovaBoardFamily, InnovaFancoil
from .services import async_setup_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Innova Climate integration."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: InnovaConfigEntry) -> bool:
    """Set up Innova Climate from a config entry."""
    data = entry.data
    slave_id = int(data.get(CONF_SLAVE_ID, DEFAULT_SLAVE_ID))
    board_family = InnovaBoardFamily(
        data.get(CONF_BOARD_FAMILY, InnovaBoardFamily.N273025D)
    )
    poll_interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_POLL_INTERVAL))

    params = create_modbus_params(data)
    try:
        unit = async_get_unit(hass, entry, params, slave_id)
    except HomeAssistantError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="connection_in_use",
            translation_placeholders={"error": str(err)},
        ) from err

    device = InnovaFancoil(
        connection=unit,
        slave_id=slave_id,
        board_family=board_family,
    )

    coordinator = InnovaDataUpdateCoordinator(
        hass,
        entry,
        device,
        poll_interval=poll_interval,
    )
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    entry.async_on_unload(coordinator.async_cancel_pending_refresh)
    entry.async_on_unload(
        unit.on_connection_lost(coordinator.async_handle_connection_lost)
    )
    entry.async_on_unload(entry.add_update_listener(async_update_options))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_update_options(hass: HomeAssistant, entry: InnovaConfigEntry) -> None:
    """Handle options update."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: InnovaConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: InnovaConfigEntry) -> None:
    """Clean up active repair issues when a config entry is removed."""
    from homeassistant.helpers import issue_registry as ir

    ir.async_delete_issue(hass, DOMAIN, f"filter_cleaning_{entry.entry_id}")
    ir.async_delete_issue(hass, DOMAIN, f"hardware_fault_{entry.entry_id}")

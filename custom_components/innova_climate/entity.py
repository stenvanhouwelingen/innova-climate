"""Base entity for Innova Climate integration."""

from __future__ import annotations

from collections.abc import Coroutine
from typing import Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from modbus_connection import ModbusError

from .const import CONF_CONNECTION_TYPE, CONF_HOST, CONNECTION_TYPE_TCP, DOMAIN
from .coordinator import InnovaDataUpdateCoordinator


class InnovaEntity(CoordinatorEntity[InnovaDataUpdateCoordinator]):
    """Base class for all Innova Climate entities."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: InnovaDataUpdateCoordinator,
        entity_key: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_key = entity_key
        self._attr_unique_id = f"{coordinator.device_identifier}_{entity_key}"

    @property
    def device_info(self) -> DeviceInfo:
        """Return device registry information."""
        board_family = self.coordinator.device.board_family
        sw_version = (
            f"v{self.coordinator.data.firmware_release}"
            if self.coordinator.data.firmware_release is not None
            else None
        )
        hw_version = (
            str(self.coordinator.data.firmware_id)
            if self.coordinator.data.firmware_id is not None
            else None
        )
        configuration_url: str | None = None
        entry_data = self.coordinator.config_entry.data
        if entry_data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_TCP:
            host = str(entry_data.get(CONF_HOST, "")).strip()
            if host:
                formatted_host = (
                    f"[{host}]" if ":" in host and not host.startswith("[") else host
                )
                configuration_url = f"http://{formatted_host}"
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.device_identifier)},
            name=f"Innova Fancoil ({self.coordinator.device.slave_id})",
            manufacturer="Innova",
            model=f"Fancoil Control Board ({board_family.upper()})",
            sw_version=sw_version,
            hw_version=hw_version,
            configuration_url=configuration_url,
        )

    async def _async_execute_command(self, coro: Coroutine[Any, Any, None]) -> None:
        """Execute a Modbus write command and broadcast updated state."""
        try:
            await coro
        except (ModbusError, OSError, TimeoutError, RuntimeError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        await self.coordinator.async_notify_write()

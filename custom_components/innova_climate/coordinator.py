"""DataUpdateCoordinator for Innova Climate integration."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from modbus_connection import ModbusError

from .const import DEFAULT_POLL_INTERVAL, DOMAIN, EVENT_INNOVA_ALARM
from .innova_modbus import InnovaBoardFamily, InnovaData, InnovaFancoil

_LOGGER = logging.getLogger(__name__)

MODERN_HARDWARE_FAULT_MASK = 0x00D7  # Bits 0, 1, 2, 4, 6, 7
LEGACY_HARDWARE_FAULT_MASK = 0x0017  # Bits 0, 1, 2, 4

type InnovaConfigEntry = ConfigEntry[InnovaDataUpdateCoordinator]


class InnovaDataUpdateCoordinator(DataUpdateCoordinator[InnovaData]):
    """Coordinator to manage polling data from the Innova Fancoil."""

    config_entry: InnovaConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: InnovaConfigEntry,
        device: InnovaFancoil,
        poll_interval: int = DEFAULT_POLL_INTERVAL,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN}_{device.slave_id}",
            update_interval=timedelta(seconds=poll_interval),
        )
        self.device = device
        self._prev_alarms: int | None = None
        self._prev_window_open: bool | None = None
        self._event_callbacks: list[Callable[[str, dict[str, Any]], None]] = []
        self._pending_refresh_unsub: CALLBACK_TYPE | None = None

    @property
    def device_identifier(self) -> str:
        """Return the unique identifier used in the device registry."""
        return f"{self.config_entry.entry_id}_{self.device.slave_id}"

    @callback
    def async_cancel_pending_refresh(self) -> None:
        """Cancel any scheduled debounced post-write refresh."""
        if self._pending_refresh_unsub is not None:
            self._pending_refresh_unsub()
            self._pending_refresh_unsub = None

    async def async_notify_write(self, delay: float = 2.0) -> None:
        """Broadcast optimistic state immediately and schedule a debounced hardware poll."""
        self.async_set_updated_data(self.device.data)
        self.async_cancel_pending_refresh()

        @callback
        def _async_delayed_refresh(_now: datetime) -> None:
            self._pending_refresh_unsub = None
            self.config_entry.async_create_task(
                self.hass,
                self.async_request_refresh(),
                name=f"{DOMAIN}_debounced_refresh_{self.device.slave_id}",
            )

        self._pending_refresh_unsub = async_call_later(
            self.hass, delay, _async_delayed_refresh
        )

    def register_event_listener(
        self, callback_fn: Callable[[str, dict[str, Any]], None]
    ) -> Callable[[], None]:
        """Register a callback for alarm events."""
        self._event_callbacks.append(callback_fn)

        def remove() -> None:
            if callback_fn in self._event_callbacks:
                self._event_callbacks.remove(callback_fn)

        return remove

    @callback
    def async_handle_connection_lost(self) -> None:
        """Immediately mark coordinator entities unavailable when Modbus link drops."""
        self.async_set_update_error(
            UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="communication_error",
                translation_placeholders={"error": "Connection lost"},
            )
        )

    async def _async_update_data(self) -> InnovaData:
        """Fetch the latest data from the fancoil."""
        try:
            data = await self.device.async_update()
        except (ModbusError, OSError, TimeoutError, RuntimeError) as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="communication_error",
                translation_placeholders={"error": str(err)},
            ) from err

        self._sync_repair_issues(data)
        self._check_and_fire_events(data)
        return data

    def _sync_repair_issues(self, data: InnovaData) -> None:
        """Create or clear Home Assistant Repair issues based on fancoil alarms."""
        entry_id = self.config_entry.entry_id
        filter_issue_id = f"filter_cleaning_{entry_id}"
        fault_issue_id = f"hardware_fault_{entry_id}"

        if data.board_family == InnovaBoardFamily.N273025D and bool(
            data.raw_alarms & (1 << 10)
        ):
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                filter_issue_id,
                is_fixable=False,
                is_persistent=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="filter_cleaning_required",
                translation_placeholders={"name": self.config_entry.title},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, filter_issue_id)

        fault_mask = (
            MODERN_HARDWARE_FAULT_MASK
            if data.board_family == InnovaBoardFamily.N273025D
            else LEGACY_HARDWARE_FAULT_MASK
        )
        if bool(data.raw_alarms & fault_mask):
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                fault_issue_id,
                is_fixable=False,
                is_persistent=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="hardware_fault",
                translation_placeholders={
                    "name": self.config_entry.title,
                    "fault": data.alarm_description,
                },
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, fault_issue_id)

    def _check_and_fire_events(self, data: InnovaData) -> None:
        """Check for state transitions and fire Home Assistant bus events."""
        # Establish baseline on the very first successful poll without firing spurious events.
        if self._prev_alarms is None:
            self._prev_alarms = data.raw_alarms
        elif data.raw_alarms != self._prev_alarms:
            if data.raw_alarms > 0:
                event_type = "alarm"
                if data.raw_alarms & (1 << 10):
                    event_type = "filter_cleaning_required"
                self._fire_event(
                    event_type=event_type,
                    data={
                        "alarm_code": data.raw_alarms,
                        "description": data.alarm_description,
                        "status": data.status_description,
                    },
                )
            elif self._prev_alarms > 0:
                self._fire_event(
                    event_type="alarm_cleared",
                    data={
                        "alarm_code": 0,
                        "description": "All faults cleared",
                    },
                )
            self._prev_alarms = data.raw_alarms

        if self._prev_window_open is None:
            self._prev_window_open = data.window_contact_open
        elif data.window_contact_open != self._prev_window_open:
            self._fire_event(
                event_type="window_opened"
                if data.window_contact_open
                else "window_closed",
                data={"window_contact_open": data.window_contact_open},
            )
            self._prev_window_open = data.window_contact_open

    def _fire_event(self, event_type: str, data: dict[str, Any]) -> None:
        """Dispatch bus event and notify registered event entities."""
        device_entry = dr.async_get(self.hass).async_get_device_by_identifier(
            (DOMAIN, self.device_identifier),
            self.config_entry.entry_id,
        )
        event_payload: dict[str, Any] = {
            "device_slave_id": self.device.slave_id,
            "board_family": str(self.device.board_family),
            "event_type": event_type,
            **data,
        }
        if device_entry is not None:
            event_payload["device_id"] = device_entry.id

        self.hass.bus.async_fire(EVENT_INNOVA_ALARM, event_payload)

        for callback_fn in self._event_callbacks:
            try:
                callback_fn(event_type, data)
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Error dispatching event callback: %s", err)

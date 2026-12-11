"""Config flow for Innova Climate integration with Auto-Discovery."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import probatio
from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import selector
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from modbus_connection import ModbusError

from .const import (
    BOARD_FAMILY_AUTO,
    CONF_BAUDRATE,
    CONF_BOARD_FAMILY,
    CONF_CONNECTION_TYPE,
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_SERIAL_PORT,
    CONF_SLAVE_ID,
    CONNECTION_TYPE_SERIAL,
    CONNECTION_TYPE_TCP,
    DEFAULT_BAUDRATE,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_SLAVE_ID,
    DEFAULT_TCP_PORT,
    DOMAIN,
)
from .helpers import create_modbus_params
from .innova_modbus import InnovaBoardFamily, InnovaFancoil

_LOGGER = logging.getLogger(__name__)

CONF_MAC = "mac"
BAUDRATE_OPTIONS = ["9600", "19200", "38400", "57600", "115200"]


def _build_unique_id(data: Mapping[str, Any]) -> str:
    """Build a deterministic unique ID for a Modbus connection and slave ID."""
    conn_type = data.get(CONF_CONNECTION_TYPE, CONNECTION_TYPE_TCP)
    slave_id = int(data[CONF_SLAVE_ID])
    if conn_type == CONNECTION_TYPE_SERIAL:
        return f"innova_serial_{data[CONF_SERIAL_PORT]}_{slave_id}"
    return f"innova_tcp_{data[CONF_HOST]}_{int(data[CONF_PORT])}_{slave_id}"


def _build_entry_title(
    data: Mapping[str, Any], discovered_name: str | None = None
) -> str:
    """Build a human-readable title for the config entry."""
    if discovered_name:
        return f"Innova Fancoil ({discovered_name})"
    conn_type = data.get(CONF_CONNECTION_TYPE, CONNECTION_TYPE_TCP)
    slave_id = int(data[CONF_SLAVE_ID])
    if conn_type == CONNECTION_TYPE_SERIAL:
        return f"Innova Fancoil ({data[CONF_SERIAL_PORT]} ID {slave_id})"
    return f"Innova Fancoil ({data[CONF_HOST]}:{int(data[CONF_PORT])} ID {slave_id})"


def _board_family_selector() -> selector.SelectSelector:
    """Return a translated selector for Innova board family."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                BOARD_FAMILY_AUTO,
                InnovaBoardFamily.N273025D,
                InnovaBoardFamily.N273025C,
            ],
            translation_key="board_family",
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _baudrate_selector() -> selector.SelectSelector:
    """Return a translated selector for RS-485 baud rate."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=BAUDRATE_OPTIONS,
            translation_key="baudrate",
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


async def _async_validate_connection(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> InnovaBoardFamily:
    """Validate that the fancoil responds over Modbus and resolve board family."""
    slave_id = int(data[CONF_SLAVE_ID])
    raw_family = data.get(CONF_BOARD_FAMILY, BOARD_FAMILY_AUTO)
    async with async_get_temporary_unit(
        hass, create_modbus_params(data), slave_id
    ) as unit:
        if raw_family == BOARD_FAMILY_AUTO:
            return await InnovaFancoil.async_detect_board_family(
                connection=unit,
                slave_id=slave_id,
            )
        board_family = InnovaBoardFamily(raw_family)
        device = InnovaFancoil(
            connection=unit,
            slave_id=slave_id,
            board_family=board_family,
        )
        await device.async_validate()
        return board_family


class InnovaClimateConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Innova Climate with Auto-Discovery."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._discovered_name: str | None = None
        self._discovered_host: str | None = None
        self._discovered_mac: str | None = None

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Handle automatic ZeroConf/mDNS discovery of ESPHome proxy devices."""
        name = discovery_info.hostname.rstrip(".").split(".")[0]
        host = str(discovery_info.host)
        raw_mac = discovery_info.properties.get("mac")
        mac = str(raw_mac).lower() if raw_mac else None

        # Only auto-trigger for devices identifying as Innova or Fancoil proxies.
        if not any(k in name.lower() for k in ("innova", "fancoil")):
            return self.async_abort(reason="not_innova_device")

        if mac:
            matched_default_slave = False
            for entry in self._async_current_entries():
                if entry.data.get(CONF_MAC) != mac:
                    continue
                if entry.data.get(CONF_CONNECTION_TYPE) == CONNECTION_TYPE_TCP:
                    old_host = entry.data.get(CONF_HOST)
                    port = int(entry.data.get(CONF_PORT, DEFAULT_TCP_PORT))
                    slave_id = int(entry.data.get(CONF_SLAVE_ID, DEFAULT_SLAVE_ID))
                    if old_host != host:
                        updated_data = {**entry.data, CONF_HOST: host}
                        new_unique_id = (
                            f"innova_tcp_{host}_{port}_{slave_id}"
                            if entry.unique_id
                            == f"innova_tcp_{old_host}_{port}_{slave_id}"
                            else entry.unique_id
                        )
                        self.hass.config_entries.async_update_entry(
                            entry,
                            data=updated_data,
                            unique_id=new_unique_id,
                        )
                        self.hass.config_entries.async_schedule_reload(entry.entry_id)
                    if slave_id == DEFAULT_SLAVE_ID:
                        matched_default_slave = True
            if matched_default_slave:
                return self.async_abort(reason="already_configured")

        unique_id = f"innova_tcp_{host}_{DEFAULT_TCP_PORT}_{DEFAULT_SLAVE_ID}"
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})

        self._discovered_name = name
        self._discovered_host = host
        self._discovered_mac = mac
        self.context["title_placeholders"] = {"name": name}

        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm setup of automatically discovered Innova serial proxy device."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            port = int(user_input[CONF_PORT])
            slave_id = int(user_input[CONF_SLAVE_ID])
            board_family = user_input.get(CONF_BOARD_FAMILY, BOARD_FAMILY_AUTO)

            entry_data: dict[str, Any] = {
                CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP,
                CONF_HOST: host,
                CONF_PORT: port,
                CONF_SLAVE_ID: slave_id,
                CONF_BOARD_FAMILY: board_family,
            }
            if self._discovered_mac:
                entry_data[CONF_MAC] = self._discovered_mac

            unique_id = _build_unique_id(entry_data)
            await self.async_set_unique_id(unique_id)
            self._abort_if_unique_id_configured()

            try:
                resolved_family = await _async_validate_connection(
                    self.hass, entry_data
                )
            except HomeAssistantError:
                errors["base"] = "device_in_use"
            except (ModbusError, OSError, TimeoutError, RuntimeError) as err:
                _LOGGER.debug("Discovery connection check failed: %s", err)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during discovery confirmation")
                errors["base"] = "unknown"
            else:
                entry_data[CONF_BOARD_FAMILY] = resolved_family
                return self.async_create_entry(
                    title=_build_entry_title(
                        entry_data,
                        discovered_name=self._discovered_name or host,
                    ),
                    data=entry_data,
                )

        default_host = (
            user_input[CONF_HOST]
            if user_input is not None
            else (self._discovered_host or "innova-fancoil.local")
        )
        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_HOST, default=default_host
                ): selector.TextSelector(),
                probatio.Required(
                    CONF_PORT,
                    default=int(user_input[CONF_PORT])
                    if user_input is not None
                    else DEFAULT_TCP_PORT,
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=65535, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                probatio.Required(
                    CONF_SLAVE_ID,
                    default=int(user_input[CONF_SLAVE_ID])
                    if user_input is not None
                    else DEFAULT_SLAVE_ID,
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=254, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                probatio.Required(
                    CONF_BOARD_FAMILY,
                    default=user_input.get(CONF_BOARD_FAMILY, BOARD_FAMILY_AUTO)
                    if user_input is not None
                    else BOARD_FAMILY_AUTO,
                ): _board_family_selector(),
            }
        )

        return self.async_show_form(
            step_id="discovery_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "name": self._discovered_name or "Innova Fancoil",
            },
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual setup - choose connection method."""
        if user_input is not None:
            conn_type = user_input[CONF_CONNECTION_TYPE]
            if conn_type == CONNECTION_TYPE_SERIAL:
                return await self.async_step_serial()
            return await self.async_step_tcp()

        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_CONNECTION_TYPE, default=CONNECTION_TYPE_TCP
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[CONNECTION_TYPE_TCP, CONNECTION_TYPE_SERIAL],
                        translation_key="connection_type",
                        mode=selector.SelectSelectorMode.LIST,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle serial port or ESPHome serial_proxy configuration."""
        errors: dict[str, str] = {}

        if user_input is not None:
            serial_port = str(user_input[CONF_SERIAL_PORT]).strip()
            baudrate = int(user_input[CONF_BAUDRATE])
            slave_id = int(user_input[CONF_SLAVE_ID])
            board_family = user_input.get(CONF_BOARD_FAMILY, BOARD_FAMILY_AUTO)

            entry_data: dict[str, Any] = {
                CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
                CONF_SERIAL_PORT: serial_port,
                CONF_BAUDRATE: baudrate,
                CONF_SLAVE_ID: slave_id,
                CONF_BOARD_FAMILY: board_family,
            }
            unique_id = _build_unique_id(entry_data)

            await self.async_set_unique_id(unique_id)
            self._abort_if_unique_id_configured()

            try:
                resolved_family = await _async_validate_connection(
                    self.hass, entry_data
                )
            except HomeAssistantError:
                errors["base"] = "device_in_use"
            except (ModbusError, OSError, TimeoutError, RuntimeError) as err:
                _LOGGER.debug("Serial connection check failed: %s", err)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during serial setup")
                errors["base"] = "unknown"
            else:
                entry_data[CONF_BOARD_FAMILY] = resolved_family
                return self.async_create_entry(
                    title=_build_entry_title(entry_data),
                    data=entry_data,
                )

        schema_dict: dict[probatio.Marker, Any] = {
            probatio.Required(
                CONF_SERIAL_PORT,
                default=user_input[CONF_SERIAL_PORT]
                if user_input is not None
                else probatio.UNDEFINED,
            ): selector.SerialPortSelector(),
            probatio.Required(
                CONF_BAUDRATE,
                default=str(user_input[CONF_BAUDRATE])
                if user_input is not None
                else str(DEFAULT_BAUDRATE),
            ): _baudrate_selector(),
            probatio.Required(
                CONF_SLAVE_ID,
                default=int(user_input[CONF_SLAVE_ID])
                if user_input is not None
                else DEFAULT_SLAVE_ID,
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=254, mode=selector.NumberSelectorMode.BOX
                )
            ),
            probatio.Required(
                CONF_BOARD_FAMILY,
                default=user_input.get(CONF_BOARD_FAMILY, BOARD_FAMILY_AUTO)
                if user_input is not None
                else BOARD_FAMILY_AUTO,
            ): _board_family_selector(),
        }

        return self.async_show_form(
            step_id="serial",
            data_schema=probatio.Schema(schema_dict),
            errors=errors,
        )

    async def async_step_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle Modbus RTU-over-TCP network bridge configuration."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            port = int(user_input[CONF_PORT])
            slave_id = int(user_input[CONF_SLAVE_ID])
            board_family = user_input.get(CONF_BOARD_FAMILY, BOARD_FAMILY_AUTO)

            entry_data: dict[str, Any] = {
                CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP,
                CONF_HOST: host,
                CONF_PORT: port,
                CONF_SLAVE_ID: slave_id,
                CONF_BOARD_FAMILY: board_family,
            }
            unique_id = _build_unique_id(entry_data)

            await self.async_set_unique_id(unique_id)
            self._abort_if_unique_id_configured()

            try:
                resolved_family = await _async_validate_connection(
                    self.hass, entry_data
                )
            except HomeAssistantError:
                errors["base"] = "device_in_use"
            except (ModbusError, OSError, TimeoutError, RuntimeError) as err:
                _LOGGER.debug("TCP connection check failed: %s", err)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during TCP setup")
                errors["base"] = "unknown"
            else:
                entry_data[CONF_BOARD_FAMILY] = resolved_family
                return self.async_create_entry(
                    title=_build_entry_title(entry_data),
                    data=entry_data,
                )

        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_HOST,
                    default=user_input[CONF_HOST]
                    if user_input is not None
                    else "192.168.1.80",
                ): selector.TextSelector(),
                probatio.Required(
                    CONF_PORT,
                    default=int(user_input[CONF_PORT])
                    if user_input is not None
                    else DEFAULT_TCP_PORT,
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=65535, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                probatio.Required(
                    CONF_SLAVE_ID,
                    default=int(user_input[CONF_SLAVE_ID])
                    if user_input is not None
                    else DEFAULT_SLAVE_ID,
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=254, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                probatio.Required(
                    CONF_BOARD_FAMILY,
                    default=user_input.get(CONF_BOARD_FAMILY, BOARD_FAMILY_AUTO)
                    if user_input is not None
                    else BOARD_FAMILY_AUTO,
                ): _board_family_selector(),
            }
        )

        return self.async_show_form(
            step_id="tcp",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle re-configuration of an existing Innova Climate entry."""
        errors: dict[str, str] = {}
        reconfigure_entry = self._get_reconfigure_entry()
        conn_type = reconfigure_entry.data.get(
            CONF_CONNECTION_TYPE, CONNECTION_TYPE_TCP
        )

        if user_input is not None:
            updated_input: dict[str, Any] = dict(user_input)
            if CONF_HOST in updated_input:
                updated_input[CONF_HOST] = str(updated_input[CONF_HOST]).strip()
            if CONF_SERIAL_PORT in updated_input:
                updated_input[CONF_SERIAL_PORT] = str(
                    updated_input[CONF_SERIAL_PORT]
                ).strip()
            if CONF_PORT in updated_input:
                updated_input[CONF_PORT] = int(updated_input[CONF_PORT])
            if CONF_BAUDRATE in updated_input:
                updated_input[CONF_BAUDRATE] = int(updated_input[CONF_BAUDRATE])
            if CONF_SLAVE_ID in updated_input:
                updated_input[CONF_SLAVE_ID] = int(updated_input[CONF_SLAVE_ID])

            merged_data = {**reconfigure_entry.data, **updated_input}
            new_unique_id = _build_unique_id(merged_data)

            for existing in self._async_current_entries():
                if (
                    existing.entry_id != reconfigure_entry.entry_id
                    and existing.unique_id == new_unique_id
                ):
                    return self.async_abort(reason="already_configured")

            try:
                resolved_family = await _async_validate_connection(
                    self.hass, merged_data
                )
            except HomeAssistantError:
                errors["base"] = "device_in_use"
            except (ModbusError, OSError, TimeoutError, RuntimeError) as err:
                _LOGGER.debug("Reconfigure connection check failed: %s", err)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during reconfiguration")
                errors["base"] = "unknown"
            else:
                updated_input[CONF_BOARD_FAMILY] = resolved_family
                merged_data[CONF_BOARD_FAMILY] = resolved_family
                return self.async_update_reload_and_abort(
                    reconfigure_entry,
                    unique_id=new_unique_id,
                    title=_build_entry_title(merged_data),
                    data_updates=updated_input,
                )

        current = user_input if user_input is not None else reconfigure_entry.data
        board_default = current.get(CONF_BOARD_FAMILY, InnovaBoardFamily.N273025D)

        if conn_type == CONNECTION_TYPE_SERIAL:
            schema = probatio.Schema(
                {
                    probatio.Required(
                        CONF_SERIAL_PORT,
                        default=current.get(CONF_SERIAL_PORT),
                    ): selector.SerialPortSelector(),
                    probatio.Required(
                        CONF_BAUDRATE,
                        default=str(current.get(CONF_BAUDRATE, DEFAULT_BAUDRATE)),
                    ): _baudrate_selector(),
                    probatio.Required(
                        CONF_SLAVE_ID,
                        default=int(current.get(CONF_SLAVE_ID, DEFAULT_SLAVE_ID)),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=1, max=254, mode=selector.NumberSelectorMode.BOX
                        )
                    ),
                    probatio.Required(
                        CONF_BOARD_FAMILY, default=board_default
                    ): _board_family_selector(),
                }
            )
        else:
            schema = probatio.Schema(
                {
                    probatio.Required(
                        CONF_HOST,
                        default=current.get(CONF_HOST, "192.168.1.80"),
                    ): selector.TextSelector(),
                    probatio.Required(
                        CONF_PORT,
                        default=int(current.get(CONF_PORT, DEFAULT_TCP_PORT)),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=1, max=65535, mode=selector.NumberSelectorMode.BOX
                        )
                    ),
                    probatio.Required(
                        CONF_SLAVE_ID,
                        default=int(current.get(CONF_SLAVE_ID, DEFAULT_SLAVE_ID)),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=1, max=254, mode=selector.NumberSelectorMode.BOX
                        )
                    ),
                    probatio.Required(
                        CONF_BOARD_FAMILY, default=board_default
                    ): _board_family_selector(),
                }
            )

        return self.async_show_form(
            step_id="reconfigure", data_schema=schema, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow for this handler."""
        return InnovaClimateOptionsFlow()


class InnovaClimateOptionsFlow(OptionsFlow):
    """Handle options for Innova Climate."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL])},
            )

        current_poll = int(
            self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_POLL_INTERVAL)
        )

        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_SCAN_INTERVAL, default=current_poll
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=2,
                        max=120,
                        unit_of_measurement="seconds",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            }
        )

        return self.async_show_form(step_id="init", data_schema=schema)

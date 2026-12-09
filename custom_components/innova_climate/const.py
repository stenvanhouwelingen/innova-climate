"""Constants for the Innova Climate integration."""

from __future__ import annotations

from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "innova_climate"

# Configuration Keys
CONF_CONNECTION_TYPE: Final = "connection_type"
CONF_SERIAL_PORT: Final = "serial_port"
CONF_BAUDRATE: Final = "baudrate"
CONF_HOST: Final = "host"
CONF_PORT: Final = "port"
CONF_SLAVE_ID: Final = "slave_id"
CONF_BOARD_FAMILY: Final = "board_family"
CONF_SCAN_INTERVAL: Final = "scan_interval"

# Connection Types
CONNECTION_TYPE_SERIAL: Final = "serial"
CONNECTION_TYPE_TCP: Final = "tcp"
BOARD_FAMILY_AUTO: Final = "auto"

# Defaults
DEFAULT_BAUDRATE: Final = 9600
DEFAULT_TCP_PORT: Final = 8899
DEFAULT_SLAVE_ID: Final = 1
DEFAULT_POLL_INTERVAL: Final = 10  # seconds

# Events
EVENT_INNOVA_ALARM: Final = "innova_climate_alarm"

# Services / Actions
SERVICE_SET_SUPERVISOR_MODE: Final = "set_supervisor_mode"
SERVICE_SET_ROOM_TEMP_OFFSET: Final = "set_room_temperature_offset"
SERVICE_SET_KEYPAD_LOCK: Final = "set_keypad_lock"

ATTR_ENABLED: Final = "enabled"
ATTR_OFFSET: Final = "offset"
ATTR_LOCKED: Final = "locked"

# Platforms
PLATFORMS: Final[list[Platform]] = [
    Platform.CLIMATE,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.SELECT,
    Platform.NUMBER,
    Platform.BUTTON,
    Platform.EVENT,
]

"""Shared fixtures for Innova Climate Home Assistant integration tests."""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.innova_climate.const import (
    CONF_BAUDRATE,
    CONF_BOARD_FAMILY,
    CONF_CONNECTION_TYPE,
    CONF_HOST,
    CONF_PORT,
    CONF_SERIAL_PORT,
    CONF_SLAVE_ID,
    CONNECTION_TYPE_SERIAL,
    CONNECTION_TYPE_TCP,
    DEFAULT_BAUDRATE,
    DEFAULT_SLAVE_ID,
    DEFAULT_TCP_PORT,
    DOMAIN,
)
from custom_components.innova_climate.innova_modbus import InnovaBoardFamily


class MockModbusUnit:
    """In-memory mock implementation of modbus_connection.ModbusUnit."""

    def __init__(self, registers: dict[int, int] | None = None) -> None:
        self.registers: dict[int, int] = dict(registers) if registers else {}
        self.written_registers: list[tuple[int, int]] = []
        self.connected: bool = True
        self.message_spacing: float | None = None
        self.timeout: float | None = None
        self.read_error: Exception | None = None
        self.write_error: Exception | None = None
        self.connection_lost_callbacks: list[Callable[[], None]] = []

    def set_message_spacing(self, seconds: float) -> None:
        """Record configured message spacing."""
        self.message_spacing = seconds

    def require_timeout(self, seconds: float | None) -> None:
        """Record requested per-request timeout."""
        self.timeout = seconds

    def on_connection_lost(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Register a connection-lost callback."""
        self.connection_lost_callbacks.append(callback)

        def _unsub() -> None:
            if callback in self.connection_lost_callbacks:
                self.connection_lost_callbacks.remove(callback)

        return _unsub

    def trigger_connection_lost(self) -> None:
        """Invoke all registered connection-lost callbacks."""
        self.connected = False
        for cb in list(self.connection_lost_callbacks):
            cb()

    async def disconnect(self) -> None:
        """Simulate disconnecting."""
        self.connected = False

    async def read_holding_registers(self, address: int, count: int) -> list[int]:
        """Return mocked holding registers."""
        if self.read_error is not None:
            raise self.read_error
        return [self.registers.get(address + i, 0) for i in range(count)]

    async def write_register(self, address: int, value: int) -> None:
        """Write mocked holding register."""
        if self.write_error is not None:
            raise self.write_error
        self.written_registers.append((address, value))
        self.registers[address] = value


def build_modern_registers() -> dict[int, int]:
    """Return a realistic modern n273025d register map."""
    return {
        0: 215,  # Room temp: 21.5 °C
        1: 420,  # Inlet water T2: 42.0 °C
        2: 405,  # Coil water T3: 40.5 °C
        20: 480,  # Relative humidity: 48.0%
        150: 0x0002,  # Heating active (bit 1)
        151: 0x0000,  # No alarms
        198: 19,  # FW release: 1.9
        199: 1190,  # FW ID
        302: 160,  # SPL_W: 16.0 °C
        303: 300,  # SPH_W: 30.0 °C
        305: 220,  # Target setpoint: 22.0 °C
        457: 0,  # Flap mode: Auto
        510: 250,  # LLO: 25.0 °C
        511: 180,  # LHI: 18.0 °C
        530: 0,  # OS1 offset: 0.0 °C
        553: 0x0000,  # Power ON, Auto fan, Keypad unlocked
        556: 1,  # Heating mode
        557: 0x0000,  # Web flags clear
    }


def build_legacy_registers() -> dict[int, int]:
    """Return a realistic legacy n273025c register map."""
    return {
        0: 205,  # Room temp: 20.5 °C
        1: 125,  # Inlet water T2: 12.5 °C
        2: 65026,  # Disconnected T3 (-51.0 °C)
        20: 0,  # No RH sensor
        104: 0x1001,  # Cooling active (bit 0) + T3 fault flag (bit 12)
        105: 0x0000,  # No alarms
        201: 0x0000,  # Power ON, Auto fan
        218: 270,  # LLO: 27.0 °C
        219: 190,  # LHI: 19.0 °C
        231: 210,  # Target setpoint: 21.0 °C
        233: 5,  # Cooling mode
        242: 0,  # OS1 offset: 0.0 °C
        245: 160,  # SPL_W
        246: 300,  # SPH_W
        247: 0x0000,  # Web flags
    }


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable loading custom_components in all Home Assistant tests."""


@pytest.fixture
def mock_unit() -> MockModbusUnit:
    """Return a default MockModbusUnit populated with modern board registers."""
    return MockModbusUnit(build_modern_registers())


@pytest.fixture
def patch_modbus_unit(mock_unit: MockModbusUnit) -> Generator[MockModbusUnit]:
    """Patch HA modbus unit acquisition helpers to return mock_unit."""

    @asynccontextmanager
    async def _fake_temp_unit(hass: HomeAssistant, params: Any, unit_id: int) -> Any:
        yield mock_unit

    with (
        patch(
            "custom_components.innova_climate.async_get_unit",
            return_value=mock_unit,
        ),
        patch(
            "custom_components.innova_climate.config_flow.async_get_temporary_unit",
            side_effect=_fake_temp_unit,
        ),
    ):
        yield mock_unit


@pytest.fixture
def tcp_config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Create and register a TCP config entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Innova Fancoil (192.168.1.80:8899 ID 1)",
        unique_id="innova_tcp_192.168.1.80_8899_1",
        data={
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP,
            CONF_HOST: "192.168.1.80",
            CONF_PORT: DEFAULT_TCP_PORT,
            CONF_SLAVE_ID: DEFAULT_SLAVE_ID,
            CONF_BOARD_FAMILY: InnovaBoardFamily.N273025D,
        },
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def serial_config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Create and register a legacy serial config entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Innova Fancoil (/dev/ttyUSB0 ID 2)",
        unique_id="innova_serial_/dev/ttyUSB0_2",
        data={
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
            CONF_SERIAL_PORT: "/dev/ttyUSB0",
            CONF_BAUDRATE: DEFAULT_BAUDRATE,
            CONF_SLAVE_ID: 2,
            CONF_BOARD_FAMILY: InnovaBoardFamily.N273025C,
        },
    )
    entry.add_to_hass(hass)
    return entry

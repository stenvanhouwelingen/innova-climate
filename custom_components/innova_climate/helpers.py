"""Helper utilities for the Innova Climate integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from modbus_connection import ModbusSerialParams

from .const import (
    CONF_BAUDRATE,
    CONF_CONNECTION_TYPE,
    CONF_HOST,
    CONF_PORT,
    CONF_SERIAL_PORT,
    CONNECTION_TYPE_SERIAL,
    DEFAULT_BAUDRATE,
    DEFAULT_TCP_PORT,
)


def create_modbus_params(data: Mapping[str, Any]) -> ModbusSerialParams:
    """Build backend-neutral Modbus link parameters from config entry data."""
    conn_type = data.get(CONF_CONNECTION_TYPE, CONNECTION_TYPE_SERIAL)

    if conn_type == CONNECTION_TYPE_SERIAL:
        serial_port = str(data[CONF_SERIAL_PORT])
        if serial_port.startswith("socket://"):
            return ModbusSerialParams(
                device=serial_port,
                baudrate=115200,
                framer="rtu",
            )
        return ModbusSerialParams(
            device=serial_port,
            baudrate=int(data.get(CONF_BAUDRATE, DEFAULT_BAUDRATE)),
            bytesize=8,
            parity="N",
            stopbits=1,
            framer="rtu",
        )

    host = str(data[CONF_HOST])
    host_literal = f"[{host}]" if ":" in host and not host.startswith("[") else host
    port = int(data.get(CONF_PORT, DEFAULT_TCP_PORT))
    return ModbusSerialParams(
        device=f"socket://{host_literal}:{port}",
        baudrate=115200,
        framer="rtu",
    )

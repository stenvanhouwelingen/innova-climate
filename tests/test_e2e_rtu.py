"""End-to-end tests using a real local RTU-over-TCP Modbus wire server (no mock unit)."""

from __future__ import annotations

import asyncio
import contextlib
import struct

from homeassistant.components.climate import (
    DOMAIN as CLIMATE_DOMAIN,
)
from homeassistant.components.climate import (
    SERVICE_SET_TEMPERATURE,
    HVACMode,
)
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, ATTR_TEMPERATURE, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.innova_climate.const import (
    ATTR_ENABLED,
    BOARD_FAMILY_AUTO,
    CONF_BOARD_FAMILY,
    CONF_CONNECTION_TYPE,
    CONF_HOST,
    CONF_PORT,
    CONF_SLAVE_ID,
    CONNECTION_TYPE_TCP,
    DOMAIN,
    SERVICE_SET_SUPERVISOR_MODE,
)
from custom_components.innova_climate.innova_modbus import InnovaBoardFamily
from tests.conftest import build_legacy_registers, build_modern_registers


def _crc16_modbus(data: bytes) -> int:
    """Compute standard Modbus RTU CRC-16."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc >> 1) ^ 0xA001) if (crc & 1) else (crc >> 1)
    return crc


class _MultiSlaveRtuServer:
    """In-process TCP RTU server supporting multiple Modbus slave IDs."""

    def __init__(
        self,
        slaves: dict[int, dict[int, int]],
        reject_regs: dict[int, set[int]] | None = None,
    ) -> None:
        self.slaves: dict[int, dict[int, int]] = {
            sid: dict(regs) for sid, regs in slaves.items()
        }
        self.reject_regs: dict[int, set[int]] = reject_regs or {}
        self.writers: list[asyncio.StreamWriter] = []
        self.server: asyncio.Server | None = None

    async def start(self) -> int:
        """Start listening on 127.0.0.1 and return assigned ephemeral port."""
        self.server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0)
        assert self.server.sockets
        return int(self.server.sockets[0].getsockname()[1])

    async def drop_clients(self) -> None:
        """Forcibly close active client TCP connections."""
        for writer in list(self.writers):
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()
        self.writers.clear()

    async def stop(self) -> None:
        """Shut down the test server cleanly."""
        await self.drop_clients()
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        """Serve Modbus RTU FC03 (read) and FC06 (write) requests with CRC validation."""
        self.writers.append(writer)
        try:
            while True:
                req = await reader.readexactly(8)
                slave_id, fc, addr, val_or_cnt = struct.unpack(">BBHH", req[:6])
                if _crc16_modbus(req[:6]) != struct.unpack("<H", req[6:8])[0]:
                    continue

                regs = self.slaves.get(slave_id)
                if regs is None:
                    continue

                if addr in self.reject_regs.get(slave_id, set()):
                    payload = bytes([slave_id, fc | 0x80, 0x02])
                    writer.write(payload + struct.pack("<H", _crc16_modbus(payload)))
                    await writer.drain()
                    continue

                if fc == 3:
                    payload = bytearray([slave_id, fc, val_or_cnt * 2])
                    for offset in range(val_or_cnt):
                        payload.extend(struct.pack(">H", regs.get(addr + offset, 0)))
                    payload.extend(struct.pack("<H", _crc16_modbus(bytes(payload))))
                    writer.write(bytes(payload))
                    await writer.drain()
                elif fc == 6:
                    regs[addr] = val_or_cnt
                    writer.write(req)
                    await writer.drain()
        except asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError:
            pass
        finally:
            if writer in self.writers:
                self.writers.remove(writer)


async def test_real_ha_stack_two_shared_fancoils_over_rtu_tcp(
    hass: HomeAssistant,
    socket_enabled: None,
) -> None:
    """Verify full stack (HA config flow -> shared ModbusConnection -> entities -> disconnect) over real RTU-TCP."""
    server = _MultiSlaveRtuServer(
        slaves={
            1: build_modern_registers(),
            2: build_legacy_registers(),
        },
        reject_regs={2: {198, 305, 457}},
    )
    port = await server.start()
    try:
        # 1. Add slave 1 (modern) through real config flow with auto-detection
        res1 = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        res1 = await hass.config_entries.flow.async_configure(
            res1["flow_id"], {CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP}
        )
        res1 = await hass.config_entries.flow.async_configure(
            res1["flow_id"],
            {
                CONF_HOST: "127.0.0.1",
                CONF_PORT: port,
                CONF_SLAVE_ID: 1,
                CONF_BOARD_FAMILY: BOARD_FAMILY_AUTO,
            },
        )
        await hass.async_block_till_done()
        assert res1["type"] is FlowResultType.CREATE_ENTRY
        entry1 = res1["result"]
        assert entry1.data[CONF_BOARD_FAMILY] == InnovaBoardFamily.N273025D
        assert entry1.state is ConfigEntryState.LOADED

        # 2. Add slave 2 (legacy) sharing the SAME TCP socket port via auto-detection
        res2 = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        res2 = await hass.config_entries.flow.async_configure(
            res2["flow_id"], {CONF_CONNECTION_TYPE: CONNECTION_TYPE_TCP}
        )
        res2 = await hass.config_entries.flow.async_configure(
            res2["flow_id"],
            {
                CONF_HOST: "127.0.0.1",
                CONF_PORT: port,
                CONF_SLAVE_ID: 2,
                CONF_BOARD_FAMILY: BOARD_FAMILY_AUTO,
            },
        )
        await hass.async_block_till_done()
        assert res2["type"] is FlowResultType.CREATE_ENTRY
        entry2 = res2["result"]
        assert entry2.data[CONF_BOARD_FAMILY] == InnovaBoardFamily.N273025C
        assert entry2.state is ConfigEntryState.LOADED

        # 3. Verify live states on both shared units
        st1 = hass.states.get("climate.innova_fancoil_1_thermostat")
        st2 = hass.states.get("climate.innova_fancoil_2_thermostat")
        assert st1 is not None
        assert st1.state == HVACMode.HEAT
        assert st1.attributes["current_temperature"] == 21.5
        assert st2 is not None
        assert st2.state == HVACMode.COOL
        assert st2.attributes["current_temperature"] == 20.5

        # 4. Execute live Modbus writes through HA services
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_SET_TEMPERATURE,
            {
                ATTR_ENTITY_ID: "climate.innova_fancoil_1_thermostat",
                ATTR_TEMPERATURE: 24.0,
            },
            blocking=True,
        )
        assert server.slaves[1][305] == 240

        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_SUPERVISOR_MODE,
            {
                ATTR_ENTITY_ID: "climate.innova_fancoil_2_thermostat",
                ATTR_ENABLED: True,
            },
            blocking=True,
        )
        assert server.slaves[2][247] == 0x000C

        # 5. Drop socket connection -> both entries immediately mark entities unavailable
        await server.drop_clients()
        await asyncio.sleep(0.2)
        await hass.async_block_till_done()
        assert (
            hass.states.get("climate.innova_fancoil_1_thermostat").state
            == STATE_UNAVAILABLE
        )
        assert (
            hass.states.get("climate.innova_fancoil_2_thermostat").state
            == STATE_UNAVAILABLE
        )

        # 6. Unload both entries cleanly
        assert await hass.config_entries.async_unload(entry1.entry_id)
        assert await hass.config_entries.async_unload(entry2.entry_id)
        await hass.async_block_till_done()
    finally:
        await server.stop()

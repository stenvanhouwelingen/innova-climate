"""Innova Fancoil Modbus Device Controller."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol

from modbus_connection import (
    ModbusConnectionError,
    ModbusExceptionError,
    ModbusTimeoutError,
    ModbusUnit,
)

from .const import (
    FLAP_MODE_TO_REG,
    MIN_COMMAND_INTERVAL_SECONDS,
    InnovaAction,
    InnovaBoardFamily,
    InnovaFanSpeed,
    InnovaFanStatus,
    InnovaFlapMode,
    InnovaMode,
    InnovaOperatingStatus,
    InnovaRegistersLegacy,
    InnovaRegistersModern,
)
from .model import InnovaData

_LOGGER = logging.getLogger(__name__)

OPTIONAL_BATCHES: set[tuple[int, int]] = {
    (218, 2),  # Legacy LLO / LHI water temp thresholds
    (457, 1),  # Modern Flap Swing (only on motorized louver models)
    (510, 2),  # Modern LLO / LHI water temp thresholds (Firmware 2.0+)
}
SLOW_POLL_MODULO = 6  # Poll static/config registers every 6th cycle (~60s)
DEFAULT_REQUEST_TIMEOUT_SECONDS = 2.0


def _is_unsupported_register_error(err: Exception) -> bool:
    """Return True only when the device explicitly rejected a register batch."""
    if isinstance(
        err, (ModbusTimeoutError, ModbusConnectionError, TimeoutError, OSError)
    ):
        return False
    if isinstance(err, ModbusExceptionError):
        return True
    msg = str(err).lower()
    return "illegal data address" in msg or "illegal function" in msg


class ModbusConnectionProtocol(Protocol):
    """Legacy protocol for Modbus unit connection interface."""

    async def read_holding_registers(self, address: int, count: int) -> list[int]:
        """Read a range of holding registers."""
        ...

    async def write_holding_register(self, address: int, value: int) -> None:
        """Write a single holding register."""
        ...


class InnovaFancoil:
    """Device controller for an Innova Fancoil unit over Modbus."""

    def __init__(
        self,
        connection: ModbusUnit | ModbusConnectionProtocol | Any,
        slave_id: int = 1,
        board_family: InnovaBoardFamily = InnovaBoardFamily.N273025D,
    ) -> None:
        """Initialize the Innova fancoil device."""
        self._connection: ModbusUnit | Any = connection
        self._slave_id = slave_id
        self._board_family = board_family
        self.data: InnovaData = InnovaData(board_family=board_family)
        self._lock = asyncio.Lock()
        self._register_cache: dict[int, int] = {}
        self._unsupported_batches: set[tuple[int, int]] = set()
        self._poll_count: int = 0
        self._uses_managed_pacing = False

        if hasattr(connection, "set_message_spacing"):
            connection.set_message_spacing(MIN_COMMAND_INTERVAL_SECONDS)
            self._uses_managed_pacing = True
        if hasattr(connection, "require_timeout"):
            connection.require_timeout(DEFAULT_REQUEST_TIMEOUT_SECONDS)

    @property
    def slave_id(self) -> int:
        """Return the Modbus slave address."""
        return self._slave_id

    @property
    def board_family(self) -> InnovaBoardFamily:
        """Return the active board family."""
        return self._board_family

    def _is_modbus_unit(self) -> bool:
        """Return True if the underlying connection follows the ModbusUnit interface."""
        return isinstance(self._connection, ModbusUnit) or (
            hasattr(self._connection, "set_message_spacing")
            or hasattr(self._connection, "on_connection_lost")
            or (
                hasattr(self._connection, "write_register")
                and not hasattr(self._connection, "write_holding_register")
            )
        )

    async def async_validate(self) -> None:
        """Verify live communication with the fancoil by reading core registers."""
        async with self._lock:
            vals = await self._read_registers(0, 3)
            if len(vals) < 3:
                raise RuntimeError(
                    f"Unexpected register count ({len(vals)}) reading core registers from slave {self._slave_id}"
                )

    @classmethod
    async def async_detect_board_family(
        cls,
        connection: ModbusUnit | ModbusConnectionProtocol | Any,
        slave_id: int = 1,
    ) -> InnovaBoardFamily:
        """Auto-detect modern (n273025d) vs legacy (n273025c) board family."""
        probe = cls(
            connection=connection,
            slave_id=slave_id,
            board_family=InnovaBoardFamily.N273025D,
        )
        await probe.async_validate()

        async with probe._lock:
            # 1. Try modern FW_RELEASE / FW_ID registers (198, 199)
            try:
                fw_vals = await probe._read_registers(
                    InnovaRegistersModern.FW_RELEASE, 2
                )
                if len(fw_vals) >= 2 and (fw_vals[0] > 0 or fw_vals[1] > 0):
                    return InnovaBoardFamily.N273025D
            except (
                ModbusConnectionError,
                ModbusTimeoutError,
                TimeoutError,
                OSError,
            ):
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Modern FW probe skipped for slave %d: %s", slave_id, err)

            # 2. Try modern target setpoint register (305)
            try:
                sp_modern = await probe._read_registers(InnovaRegistersModern.SP, 1)
                if sp_modern and 50 <= sp_modern[0] <= 400:
                    return InnovaBoardFamily.N273025D
            except (
                ModbusConnectionError,
                ModbusTimeoutError,
                TimeoutError,
                OSError,
            ):
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Modern SP probe skipped for slave %d: %s", slave_id, err)

            # 3. Try legacy target setpoint register (231)
            try:
                sp_legacy = await probe._read_registers(InnovaRegistersLegacy.SP, 1)
                if sp_legacy and 50 <= sp_legacy[0] <= 400:
                    return InnovaBoardFamily.N273025C
            except (
                ModbusConnectionError,
                ModbusTimeoutError,
                TimeoutError,
                OSError,
            ):
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Legacy SP probe skipped for slave %d: %s", slave_id, err)

        return InnovaBoardFamily.N273025D

    async def async_update(self) -> InnovaData:
        """Fetch all device registers in safe batches and parse into InnovaData."""
        async with self._lock:
            include_slow = (
                self._poll_count % SLOW_POLL_MODULO == 0
            ) or not self._register_cache
            self._poll_count += 1

            if self._board_family == InnovaBoardFamily.N273025D:
                # Modern board batch list (Max 3 registers per request)
                fast_batches = [
                    (0, 3),  # Regs 0, 1, 2 (T_AIR, T_WATER_2, T_WATER_4)
                    (20, 1),  # Reg 20 (RH)
                    (150, 2),  # Regs 150, 151 (Status, Alarms)
                    (305, 1),  # Reg 305 (Target Setpoint)
                    (457, 1),  # Reg 457 (Flap Swing)
                    (553, 1),  # Reg 553 (PRG Program Control)
                    (556, 2),  # Regs 556, 557 (Seasonal Mode, Web Flags)
                ]
                slow_batches = [
                    (198, 2),  # Regs 198, 199 (FW_Release, FW_ID)
                    (302, 2),  # Regs 302, 303 (SPL_W, SPH_W)
                    (
                        510,
                        2,
                    ),  # Regs 510, 511 (LLO Min Heating Water Temp, LHI Max Cooling Water Temp)
                    (530, 1),  # Reg 530 (T1 Sensor Offset)
                ]
            else:
                # Legacy board batch list
                fast_batches = [
                    (0, 3),  # Regs 0, 1, 2 (T_AIR, T_WATER_2, T_WATER_4)
                    (20, 1),  # Reg 20 (RH)
                    (104, 2),  # Regs 104, 105 (Status, Alarms)
                    (201, 1),  # Reg 201 (PRG Program Control)
                    (231, 1),  # Reg 231 (Target Setpoint)
                    (233, 1),  # Reg 233 (Seasonal Mode)
                ]
                slow_batches = [
                    (
                        218,
                        2,
                    ),  # Regs 218, 219 (LLO Min Heating Water Temp, LHI Max Cooling Water Temp)
                    (242, 1),  # Reg 242 (T1 Sensor Offset)
                    (245, 3),  # Regs 245, 246, 247 (SPL_W, SPH_W, Web Flags)
                ]

            raw_batches = fast_batches + (slow_batches if include_slow else [])
            batches = [b for b in raw_batches if b not in self._unsupported_batches]

            read_any = False
            for start_addr, count in batches:
                try:
                    vals = await self._read_registers(start_addr, count)
                    read_any = True
                    for i, val in enumerate(vals):
                        self._register_cache[start_addr + i] = val
                except Exception as err:  # noqa: BLE001
                    if (
                        start_addr,
                        count,
                    ) in OPTIONAL_BATCHES and _is_unsupported_register_error(err):
                        self._unsupported_batches.add((start_addr, count))
                        _LOGGER.debug(
                            "Optional Modbus registers at %d (count %d) not supported by firmware, skipping on future polls: %s",
                            start_addr,
                            count,
                            err,
                        )
                    else:
                        _LOGGER.warning(
                            "Failed to read Modbus registers starting at %d (count %d): %s",
                            start_addr,
                            count,
                            err,
                        )
                if not self._uses_managed_pacing:
                    await asyncio.sleep(MIN_COMMAND_INTERVAL_SECONDS)

            if not read_any:
                raise RuntimeError(
                    f"Failed to communicate with Innova Fancoil (slave_id={self._slave_id}): No registers could be read"
                )

            if self._board_family == InnovaBoardFamily.N273025D:
                self.data = InnovaData.from_registers_modern(self._register_cache)
            else:
                self.data = InnovaData.from_registers_legacy(self._register_cache)

            return self.data

    async def async_set_target_temperature(self, temperature: float) -> None:
        """Set the target room temperature setpoint."""
        async with self._lock:
            # Round to 0.5 °C step and convert to 0.1 scale (e.g. 21.5 -> 215)
            val = round(temperature * 10.0)
            reg = (
                InnovaRegistersModern.SP
                if self._board_family == InnovaBoardFamily.N273025D
                else InnovaRegistersLegacy.SP
            )
            await self._write_register(reg, val)
            self.data.target_temperature = round(temperature, 1)

    async def async_set_mode(self, mode: InnovaMode) -> None:
        """Set the seasonal operating mode (Heating, Cooling, Auto, or Off)."""
        async with self._lock:
            if mode == InnovaMode.OFF:
                await self._set_power_unlocked(False)
                self.data.mode = InnovaMode.OFF
                return

            # Ensure unit is powered on first
            await self._set_power_unlocked(True)

            if self._board_family == InnovaBoardFamily.N273025D:
                reg = InnovaRegistersModern.MAN
                val = (
                    1
                    if mode == InnovaMode.HEATING
                    else (2 if mode == InnovaMode.COOLING else 0)
                )
            else:
                reg = InnovaRegistersLegacy.MAN
                val = (
                    3
                    if mode == InnovaMode.HEATING
                    else (5 if mode == InnovaMode.COOLING else 0)
                )

            await self._write_register(reg, val)
            self.data.mode = mode

    async def async_set_fan_speed(self, fan_speed: InnovaFanSpeed) -> None:
        """Set the ventilation fan speed mode."""
        async with self._lock:
            prg_reg = (
                InnovaRegistersModern.PRG
                if self._board_family == InnovaBoardFamily.N273025D
                else InnovaRegistersLegacy.PRG
            )

            current_prg = self.data.raw_program
            # Clear low 3 bits [2:0]
            base_prg = current_prg & ~0x07

            if self._board_family == InnovaBoardFamily.N273025D:
                speed_bits = (
                    1
                    if fan_speed == InnovaFanSpeed.NIGHT
                    else (2 if fan_speed == InnovaFanSpeed.MAX else 0)
                )
            else:
                speed_bits = (
                    1
                    if fan_speed == InnovaFanSpeed.NIGHT
                    else (3 if fan_speed == InnovaFanSpeed.MAX else 0)
                )

            new_prg = base_prg | speed_bits
            await self._write_register(prg_reg, new_prg)
            self.data.fan_speed = fan_speed
            self.data.raw_program = new_prg

    async def async_set_power(self, power_on: bool) -> None:
        """Turn the fancoil ON or into Standby (OFF)."""
        async with self._lock:
            await self._set_power_unlocked(power_on)

    async def _set_power_unlocked(self, power_on: bool) -> None:
        """Internal helper to set power register while lock is held."""
        prg_reg = (
            InnovaRegistersModern.PRG
            if self._board_family == InnovaBoardFamily.N273025D
            else InnovaRegistersLegacy.PRG
        )

        current_prg = self.data.raw_program
        if self._board_family == InnovaBoardFamily.N273025D:
            # Bit 4 is Standby (1 = OFF, 0 = ON)
            new_prg = (current_prg & ~0x0010) if power_on else (current_prg | 0x0010)
        else:
            # Bit 7 is Standby (1 = OFF, 0 = ON)
            new_prg = (current_prg & ~0x0080) if power_on else (current_prg | 0x0080)

        await self._write_register(prg_reg, new_prg)
        self.data.power_on = power_on
        self.data.raw_program = new_prg
        if not power_on:
            self.data.action = InnovaAction.STANDBY
            self.data.operating_status = InnovaOperatingStatus.STANDBY
            self.data.fan_status = InnovaFanStatus.STOPPED_STANDBY
            self.data.status_description = "Standby"
            self.data.fan_status_description = "Stopped (Standby)"
        elif self.data.action == InnovaAction.STANDBY:
            self.data.action = InnovaAction.IDLE
            self.data.operating_status = InnovaOperatingStatus.IDLE
            self.data.fan_status = InnovaFanStatus.STOPPED_TARGET_REACHED
            self.data.status_description = "Idle"
            self.data.fan_status_description = "Stopped (Target reached)"

    async def async_set_supervisor_mode(self, enable: bool) -> None:
        """Enable or disable remote supervisor mode (locks local panel buttons)."""
        async with self._lock:
            web_reg = (
                InnovaRegistersModern.WEB
                if self._board_family == InnovaBoardFamily.N273025D
                else InnovaRegistersLegacy.WEB
            )

            current_web = self.data.raw_web_flags
            # Supervisor locks power toggle (bit 3) and mode button (bit 2)
            if enable:
                new_web = current_web | (1 << 3) | (1 << 2)
            else:
                new_web = current_web & ~((1 << 3) | (1 << 2))

            await self._write_register(web_reg, new_web)
            self.data.supervisor_mode = enable
            self.data.raw_web_flags = new_web

    async def async_set_led_off(self, led_off: bool) -> None:
        """Turn off or on the front status LED / display lighting (Bit 0 of WEB register)."""
        async with self._lock:
            web_reg = (
                InnovaRegistersModern.WEB
                if self._board_family == InnovaBoardFamily.N273025D
                else InnovaRegistersLegacy.WEB
            )
            current_web = self.data.raw_web_flags
            new_web = (current_web | (1 << 0)) if led_off else (current_web & ~(1 << 0))
            await self._write_register(web_reg, new_web)
            self.data.web_led_off = led_off
            self.data.raw_web_flags = new_web

    async def async_set_setpoint_restriction(self, enabled: bool) -> None:
        """Enable or disable web setpoint min/max bounds (Bit 5 of WEB register)."""
        async with self._lock:
            web_reg = (
                InnovaRegistersModern.WEB
                if self._board_family == InnovaBoardFamily.N273025D
                else InnovaRegistersLegacy.WEB
            )
            current_web = self.data.raw_web_flags
            new_web = (current_web | (1 << 5)) if enabled else (current_web & ~(1 << 5))
            await self._write_register(web_reg, new_web)
            self.data.web_enable_setpoint_restriction = enabled
            self.data.raw_web_flags = new_web

    async def async_set_flap_swing(self, swing: bool) -> None:
        """Enable or disable motorized flap continuous swing (Filomuro)."""
        await self.async_set_flap_mode(
            InnovaFlapMode.SWING if swing else InnovaFlapMode.AUTO
        )

    async def async_set_flap_mode(self, flap_mode: InnovaFlapMode | str) -> None:
        """Set motorized flap mode / position (0=Auto, 1=Pos1, 2=Pos2, 3=Pos3, 7=Swing)."""
        if self._board_family != InnovaBoardFamily.N273025D:
            return
        async with self._lock:
            mode_enum = InnovaFlapMode(flap_mode)
            val = FLAP_MODE_TO_REG[mode_enum]
            await self._write_register(InnovaRegistersModern.FSW, val)
            self.data.raw_flap = val
            self.data.flap_mode = mode_enum
            self.data.flap_swing = mode_enum == InnovaFlapMode.SWING

    async def async_set_keypad_lock(self, locked: bool) -> None:
        """Lock or unlock the physical on-board touch panel."""
        async with self._lock:
            prg_reg = (
                InnovaRegistersModern.PRG
                if self._board_family == InnovaBoardFamily.N273025D
                else InnovaRegistersLegacy.PRG
            )
            current_prg = self.data.raw_program
            bit = 3 if self._board_family == InnovaBoardFamily.N273025D else 4
            new_prg = (
                (current_prg | (1 << bit)) if locked else (current_prg & ~(1 << bit))
            )

            await self._write_register(prg_reg, new_prg)
            self.data.keypad_locked = locked
            self.data.raw_program = new_prg

    async def async_set_room_temp_offset(self, offset: float) -> None:
        """Set calibration offset for T1 room air sensor (-1.2 °C to +1.2 °C)."""
        async with self._lock:
            val = round(offset * 10.0)
            # Convert signed int16 to uint16 word for Modbus transmission
            if val < 0:
                val = (val + 65536) & 0xFFFF
            reg = (
                InnovaRegistersModern.OS1
                if self._board_family == InnovaBoardFamily.N273025D
                else InnovaRegistersLegacy.OS1
            )
            await self._write_register(reg, val)
            self.data.room_temp_offset = round(offset, 1)

    async def async_set_min_water_temp_heating(self, temperature: float) -> None:
        """Set minimum water temperature for heating (LLO)."""
        async with self._lock:
            val = round(temperature * 10.0)
            reg = (
                InnovaRegistersModern.LLO
                if self._board_family == InnovaBoardFamily.N273025D
                else InnovaRegistersLegacy.LLO
            )
            await self._write_register(reg, val)
            self.data.min_water_temp_heating = round(temperature, 1)

    async def async_set_max_water_temp_cooling(self, temperature: float) -> None:
        """Set maximum water temperature for cooling (LHI)."""
        async with self._lock:
            val = round(temperature * 10.0)
            reg = (
                InnovaRegistersModern.LHI
                if self._board_family == InnovaBoardFamily.N273025D
                else InnovaRegistersLegacy.LHI
            )
            await self._write_register(reg, val)
            self.data.max_water_temp_cooling = round(temperature, 1)

    async def async_set_min_setpoint_limit(self, temperature: float) -> None:
        """Set web minimum setpoint limit (SPL_W)."""
        async with self._lock:
            val = round(temperature * 10.0)
            reg = (
                InnovaRegistersModern.SPL_W
                if self._board_family == InnovaBoardFamily.N273025D
                else InnovaRegistersLegacy.SPL_W
            )
            await self._write_register(reg, val)
            self.data.web_min_setpoint = round(temperature, 1)

    async def async_set_max_setpoint_limit(self, temperature: float) -> None:
        """Set web maximum setpoint limit (SPH_W)."""
        async with self._lock:
            val = round(temperature * 10.0)
            reg = (
                InnovaRegistersModern.SPH_W
                if self._board_family == InnovaBoardFamily.N273025D
                else InnovaRegistersLegacy.SPH_W
            )
            await self._write_register(reg, val)
            self.data.web_max_setpoint = round(temperature, 1)

    async def _read_registers(self, start_addr: int, count: int) -> list[int]:
        """Read a chunk of holding registers from the Modbus connection."""
        if not hasattr(self._connection, "read_holding_registers"):
            raise RuntimeError(
                f"Unsupported connection backend: {type(self._connection)}"
            )

        if self._is_modbus_unit():
            res: Any = await self._connection.read_holding_registers(start_addr, count)
        else:
            res = None
            for kw in (
                {"slave": self._slave_id},
                {"device_id": self._slave_id},
                {"unit": self._slave_id},
            ):
                try:
                    res = await self._connection.read_holding_registers(
                        address=start_addr,
                        count=count,
                        **kw,
                    )
                    break
                except TypeError:
                    continue
            if res is None:
                res = await self._connection.read_holding_registers(
                    address=start_addr,
                    count=count,
                )

        if hasattr(res, "isError") and res.isError():
            raise RuntimeError(f"Modbus read error: {res}")
        if hasattr(res, "registers"):
            return [int(v) for v in res.registers]
        if isinstance(res, (list, tuple)):
            return [int(v) for v in res]
        raise RuntimeError(f"Unsupported Modbus read response: {type(res)}")

    async def _write_register(self, address: int, value: int) -> None:
        """Write a single holding register value to the Modbus connection."""
        if self._is_modbus_unit() and hasattr(self._connection, "write_register"):
            await self._connection.write_register(address, value)
        elif hasattr(self._connection, "write_register"):
            res: Any = None
            wrote = False
            for kw in (
                {"slave": self._slave_id},
                {"device_id": self._slave_id},
                {"unit": self._slave_id},
            ):
                try:
                    res = await self._connection.write_register(
                        address=address,
                        value=value,
                        **kw,
                    )
                    wrote = True
                    break
                except TypeError:
                    continue
            if not wrote:
                res = await self._connection.write_register(
                    address=address,
                    value=value,
                )
            if hasattr(res, "isError") and res.isError():
                raise RuntimeError(f"Modbus write error: {res}")
        elif hasattr(self._connection, "write_holding_register"):
            res = None
            wrote = False
            for kw in (
                {"slave": self._slave_id},
                {"device_id": self._slave_id},
                {"unit": self._slave_id},
            ):
                try:
                    res = await self._connection.write_holding_register(
                        address=address,
                        value=value,
                        **kw,
                    )
                    wrote = True
                    break
                except TypeError:
                    continue
            if not wrote:
                res = await self._connection.write_holding_register(
                    address=address,
                    value=value,
                )
            if hasattr(res, "isError") and res.isError():
                raise RuntimeError(f"Modbus write error: {res}")
        else:
            raise RuntimeError(
                f"Unsupported connection backend: {type(self._connection)}"
            )

        self._register_cache[address] = value
        if not self._uses_managed_pacing:
            await asyncio.sleep(MIN_COMMAND_INTERVAL_SECONDS)

"""Unit tests for Innova Modbus device operations."""

import pytest
from innova_modbus.const import (
    MIN_COMMAND_INTERVAL_SECONDS,
    InnovaBoardFamily,
    InnovaFanSpeed,
    InnovaFlapMode,
    InnovaMode,
    InnovaRegistersLegacy,
    InnovaRegistersModern,
)
from innova_modbus.device import InnovaFancoil
from modbus_connection import (
    ExceptionCode,
    IllegalDataAddressError,
    ModbusTimeoutError,
)


class MockModbusUnit:
    """Mock ModbusUnit backend compatible with modbus-connection."""

    def __init__(self, register_map: dict[int, int] | None = None) -> None:
        self.registers: dict[int, int] = dict(register_map) if register_map else {}
        self.written_registers: list[tuple[int, int]] = []
        self.message_spacing: float | None = None
        self.timeout: float | None = None
        self.connected: bool = True

    def set_message_spacing(self, seconds: float) -> None:
        """Record configured message spacing."""
        self.message_spacing = seconds

    def require_timeout(self, seconds: float | None) -> None:
        """Record requested per-request timeout."""
        self.timeout = seconds

    async def read_holding_registers(self, address: int, count: int) -> list[int]:
        """Mock reading registers."""
        return [self.registers.get(address + i, 0) for i in range(count)]

    async def write_register(self, address: int, value: int) -> None:
        """Mock writing registers."""
        self.written_registers.append((address, value))
        self.registers[address] = value


class LegacyMockModbusConnection:
    """Legacy mock Modbus connection backend for backwards-compatibility tests."""

    def __init__(self, register_map: dict[int, int] | None = None) -> None:
        self.registers = dict(register_map) if register_map else {}
        self.written_registers: list[tuple[int, int]] = []

    async def read_holding_registers(
        self, address: int, count: int, slave: int = 1
    ) -> list[int]:
        """Mock reading registers."""
        return [self.registers.get(address + i, 0) for i in range(count)]

    async def write_holding_register(
        self, address: int, value: int, slave: int = 1
    ) -> None:
        """Mock writing registers."""
        self.written_registers.append((address, value))
        self.registers[address] = value


@pytest.mark.asyncio
async def test_device_async_update_and_commands() -> None:
    """Test device update and control commands over ModbusUnit."""
    mock_regs = {
        0: 220,  # T1: 22.0 °C
        1: 500,  # T2: 50.0 °C
        2: 480,  # T3: 48.0 °C
        20: 450,  # RH: 45.0%
        150: 0x0002,  # Status: Heating (bit 1)
        151: 0,
        305: 210,  # Setpoint: 21.0 °C
        553: 0x0000,  # Auto fan, Power ON
        556: 1,  # Heating
    }
    mock_unit = MockModbusUnit(mock_regs)
    device = InnovaFancoil(
        connection=mock_unit, slave_id=1, board_family=InnovaBoardFamily.N273025D
    )

    assert mock_unit.message_spacing == MIN_COMMAND_INTERVAL_SECONDS
    assert mock_unit.timeout == 2.0

    await device.async_validate()

    data = await device.async_update()
    assert data.room_temperature == 22.0
    assert data.target_temperature == 21.0
    assert data.mode == InnovaMode.HEATING

    # 1. Test setting target temperature
    await device.async_set_target_temperature(23.5)
    assert (InnovaRegistersModern.SP, 235) in mock_unit.written_registers
    assert device.data.target_temperature == 23.5

    # 2. Test setting fan speed
    await device.async_set_fan_speed(InnovaFanSpeed.MAX)
    assert (InnovaRegistersModern.PRG, 0x0002) in mock_unit.written_registers
    assert device.data.fan_speed == InnovaFanSpeed.MAX

    # 3. Test setting mode to Cooling
    await device.async_set_mode(InnovaMode.COOLING)
    assert (InnovaRegistersModern.MAN, 2) in mock_unit.written_registers
    assert device.data.mode == InnovaMode.COOLING

    # 4. Test setting mode to OFF
    await device.async_set_mode(InnovaMode.OFF)
    assert (
        InnovaRegistersModern.PRG,
        0x0012,
    ) in mock_unit.written_registers  # Bit 4 set (standby)
    assert device.data.mode == InnovaMode.OFF

    # 5. Test supervisor mode
    await device.async_set_supervisor_mode(True)
    assert (InnovaRegistersModern.WEB, 0x000C) in mock_unit.written_registers
    assert device.data.supervisor_mode is True

    # 6. Test flap swing & multi-position flap control
    await device.async_set_flap_swing(True)
    assert (InnovaRegistersModern.FSW, 7) in mock_unit.written_registers
    assert device.data.flap_swing is True
    assert device.data.flap_mode == InnovaFlapMode.SWING

    await device.async_set_flap_mode(InnovaFlapMode.POSITION_1)
    assert (InnovaRegistersModern.FSW, 1) in mock_unit.written_registers
    assert device.data.flap_mode == InnovaFlapMode.POSITION_1
    assert device.data.flap_swing is False

    await device.async_set_flap_swing(False)
    assert (InnovaRegistersModern.FSW, 0) in mock_unit.written_registers
    assert device.data.flap_swing is False
    assert device.data.flap_mode == InnovaFlapMode.AUTO

    # 6b. Test display LED off and setpoint limits
    await device.async_set_led_off(True)
    assert device.data.web_led_off is True
    await device.async_set_min_setpoint_limit(18.0)
    assert (InnovaRegistersModern.SPL_W, 180) in mock_unit.written_registers
    assert device.data.web_min_setpoint == 18.0
    await device.async_set_max_setpoint_limit(26.0)
    assert (InnovaRegistersModern.SPH_W, 260) in mock_unit.written_registers
    assert device.data.web_max_setpoint == 26.0

    # 7. Test min heating water temp and max cooling water temp (Modern)
    await device.async_set_min_water_temp_heating(25.5)
    assert (InnovaRegistersModern.LLO, 255) in mock_unit.written_registers
    assert device.data.min_water_temp_heating == 25.5

    await device.async_set_max_water_temp_cooling(18.0)
    assert (InnovaRegistersModern.LHI, 180) in mock_unit.written_registers
    assert device.data.max_water_temp_cooling == 18.0

    # 8. Test min heating water temp and max cooling water temp (Legacy connection & board)
    legacy_conn = LegacyMockModbusConnection({218: 300, 219: 200})
    legacy_device = InnovaFancoil(
        connection=legacy_conn, slave_id=1, board_family=InnovaBoardFamily.N273025C
    )
    await legacy_device.async_set_min_water_temp_heating(26.0)
    assert (InnovaRegistersLegacy.LLO, 260) in legacy_conn.written_registers
    assert legacy_device.data.min_water_temp_heating == 26.0

    await legacy_device.async_set_max_water_temp_cooling(19.5)
    assert (InnovaRegistersLegacy.LHI, 195) in legacy_conn.written_registers
    assert legacy_device.data.max_water_temp_cooling == 19.5


@pytest.mark.asyncio
async def test_async_validate_failures() -> None:
    """Verify async_validate propagates Modbus errors and empty responses."""

    class FailingUnit(MockModbusUnit):
        async def read_holding_registers(self, address: int, count: int) -> list[int]:
            raise ModbusTimeoutError("Timed out")

    failing_device = InnovaFancoil(connection=FailingUnit(), slave_id=1)
    with pytest.raises(ModbusTimeoutError):
        await failing_device.async_validate()

    class EmptyUnit(MockModbusUnit):
        async def read_holding_registers(self, address: int, count: int) -> list[int]:
            return []

    empty_device = InnovaFancoil(connection=EmptyUnit(), slave_id=1)
    with pytest.raises(RuntimeError, match="Unexpected register count"):
        await empty_device.async_validate()


@pytest.mark.asyncio
async def test_fast_slow_polling_and_optional_batch_skipping() -> None:
    """Verify slow batches are cached and optional batches skip only on protocol exceptions."""
    read_calls: list[tuple[int, int]] = []
    raise_timeout_for_457 = True

    class TrackingUnit(MockModbusUnit):
        async def read_holding_registers(self, address: int, count: int) -> list[int]:
            read_calls.append((address, count))
            if (address, count) == (457, 1):
                if raise_timeout_for_457:
                    raise ModbusTimeoutError("Transient bus timeout")
                raise IllegalDataAddressError(ExceptionCode.ILLEGAL_DATA_ADDRESS)
            return await super().read_holding_registers(address, count)

    conn = TrackingUnit({0: 215, 198: 15, 199: 1190, 510: 250, 511: 180})
    device = InnovaFancoil(
        connection=conn, slave_id=1, board_family=InnovaBoardFamily.N273025D
    )

    # First poll (poll_count=0): transient timeout on (457, 1) must NOT permanently skip it
    data1 = await device.async_update()
    assert data1.firmware_release == 1.5
    assert data1.min_water_temp_heating == 25.0
    assert (198, 2) in read_calls
    assert (510, 2) in read_calls
    assert (457, 1) not in device._unsupported_batches

    # Second poll (poll_count=1): skips slow batches, retries (457, 1), gets IllegalDataAddressError -> skips permanently
    read_calls.clear()
    raise_timeout_for_457 = False
    data2 = await device.async_update()
    assert (198, 2) not in read_calls
    assert (510, 2) not in read_calls
    assert (457, 1) in read_calls
    assert (457, 1) in device._unsupported_batches
    assert data2.firmware_release == 1.5
    assert data2.min_water_temp_heating == 25.0

    # Third poll (poll_count=2): (457, 1) is now skipped
    read_calls.clear()
    await device.async_update()
    assert (457, 1) not in read_calls


@pytest.mark.asyncio
async def test_detect_board_family_and_setpoint_restriction() -> None:
    """Verify board family auto-detection (modern FW, modern SP, legacy SP, offline) and setpoint restriction."""
    # 1. Modern board detected via firmware registers (198, 199)
    modern_fw_unit = MockModbusUnit({0: 215, 1: 420, 2: 400, 198: 19, 199: 1190})
    assert (
        await InnovaFancoil.async_detect_board_family(modern_fw_unit, slave_id=1)
        == InnovaBoardFamily.N273025D
    )

    # 2. Modern board without FW registers falls back to register 305 (modern SP)
    modern_sp_unit = MockModbusUnit({0: 215, 1: 420, 2: 400, 305: 220})
    assert (
        await InnovaFancoil.async_detect_board_family(modern_sp_unit, slave_id=1)
        == InnovaBoardFamily.N273025D
    )

    # 3. Legacy board rejects 198 and 305 with IllegalDataAddressError and responds on 231
    class LegacyProbeUnit(MockModbusUnit):
        async def read_holding_registers(self, address: int, count: int) -> list[int]:
            if address in (198, 305):
                raise IllegalDataAddressError(ExceptionCode.ILLEGAL_DATA_ADDRESS)
            return await super().read_holding_registers(address, count)

    legacy_unit = LegacyProbeUnit({0: 205, 1: 125, 2: 65026, 231: 210})
    assert (
        await InnovaFancoil.async_detect_board_family(legacy_unit, slave_id=2)
        == InnovaBoardFamily.N273025C
    )

    # 4. Offline device propagates timeout error
    class TimeoutUnit(MockModbusUnit):
        async def read_holding_registers(self, address: int, count: int) -> list[int]:
            raise ModbusTimeoutError("Device unreachable")

    with pytest.raises(ModbusTimeoutError):
        await InnovaFancoil.async_detect_board_family(TimeoutUnit(), slave_id=1)

    # 5. async_set_setpoint_restriction toggles bit 5 on WEB register
    ctrl_unit = MockModbusUnit({0: 215, 557: 0x0000})
    device = InnovaFancoil(connection=ctrl_unit, slave_id=1)
    await device.async_set_setpoint_restriction(True)
    assert (InnovaRegistersModern.WEB, 0x0020) in ctrl_unit.written_registers
    assert device.data.web_enable_setpoint_restriction is True
    await device.async_set_setpoint_restriction(False)
    assert (InnovaRegistersModern.WEB, 0x0000) in ctrl_unit.written_registers
    assert device.data.web_enable_setpoint_restriction is False

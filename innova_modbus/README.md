# innova-modbus

A backend-neutral, typed asynchronous Python library (`v0.3.0`) for controlling **Innova Fancoils** (OSMO, AirLeaf, FÄRNA, Filomuro, Filoterra) over Modbus RTU or Modbus RTU-over-TCP.

Built for **Python 3.12–3.14** using [`modbus-connection`](https://home-assistant-libs.github.io/modbus-connection/) (`tmodbus` / `pymodbus` backend-neutral) with PEP 561 type annotations (`py.typed`).

## Supported Board Families

1. **`n273025d`** (Modern on-board and M7 wall controllers: ECA789, PUB-30, EEB749, ECA844, ECA044)
2. **`n273025c`** (Legacy touchscreen and Modbus bridge retrofits: INN-FR-B32, ECA644, EDA649)

## Key Capabilities

* **Native `modbus_connection.ModbusUnit` Integration**: Automatically configures hardware message pacing (`set_message_spacing(0.15)`) and per-request timeouts (`require_timeout(2.0)`), while retaining backwards compatibility with legacy async Modbus clients.
* **Connection Validation & Auto-Detection (`async_validate()`, `async_detect_board_family()`)**: Fast hardware probe reads for setup/reconfiguration flows and automatic `n273025d` vs `n273025c` board-family detection without caching stale partial registers.
* **Smart Probe & Register Decoding**: Automatically detects probe presence ($T_2$, $T_3$, relative humidity) and handles modern and legacy register maps seamlessly.
* **Safe Optional Register Handling**: Transient timeouts or connection errors never permanently skip optional features such as motorized Filomuro flap control (`Register 457`).

## Quick Usage Example

```python
import asyncio
from innova_modbus import InnovaFancoil, InnovaMode
from modbus_connection import ModbusSerialParams
from modbus_connection.tmodbus import ModbusConnection


async def main() -> None:
    params = ModbusSerialParams(
        device="socket://192.168.1.80:8899",
        baudrate=115200,
        framer="rtu",
    )
    conn = ModbusConnection(params)
    try:
        unit = conn.for_unit(1)
        board_family = await InnovaFancoil.async_detect_board_family(unit, slave_id=1)
        fancoil = InnovaFancoil(unit, slave_id=1, board_family=board_family)

        data = await fancoil.async_update()
        print(f"Room: {data.room_temperature}°C, Target: {data.target_temperature}°C")

        await fancoil.async_set_mode(InnovaMode.HEATING)
        await fancoil.async_set_target_temperature(21.5)
    finally:
        await conn.close()


asyncio.run(main())
```

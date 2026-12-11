"""Innova Fancoil Modbus Library."""

from .const import (
    FLAP_MODE_TO_REG,
    MAX_REGISTERS_PER_READ,
    MIN_COMMAND_INTERVAL_SECONDS,
    REG_TO_FLAP_MODE,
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
from .device import InnovaFancoil
from .model import InnovaData

__version__ = "0.3.0"
__all__ = [
    "FLAP_MODE_TO_REG",
    "MAX_REGISTERS_PER_READ",
    "MIN_COMMAND_INTERVAL_SECONDS",
    "REG_TO_FLAP_MODE",
    "InnovaAction",
    "InnovaBoardFamily",
    "InnovaData",
    "InnovaFanSpeed",
    "InnovaFanStatus",
    "InnovaFancoil",
    "InnovaFlapMode",
    "InnovaMode",
    "InnovaOperatingStatus",
    "InnovaRegistersLegacy",
    "InnovaRegistersModern",
]

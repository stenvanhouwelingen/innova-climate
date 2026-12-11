"""Climate platform for Innova Climate integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.components.climate.const import (
    FAN_AUTO,
    FAN_HIGH,
    FAN_LOW,
    PRESET_BOOST,
    PRESET_NONE,
    PRESET_SLEEP,
    SWING_OFF,
    SWING_ON,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import InnovaConfigEntry, InnovaDataUpdateCoordinator
from .entity import InnovaEntity
from .innova_modbus import (
    InnovaAction,
    InnovaBoardFamily,
    InnovaFanSpeed,
    InnovaFlapMode,
    InnovaMode,
)

PARALLEL_UPDATES = 1

FAN_MODE_MAP = {
    FAN_AUTO: InnovaFanSpeed.AUTO,
    FAN_LOW: InnovaFanSpeed.NIGHT,
    FAN_HIGH: InnovaFanSpeed.MAX,
}

REVERSE_FAN_MAP = {
    InnovaFanSpeed.AUTO: FAN_AUTO,
    InnovaFanSpeed.NIGHT: FAN_LOW,
    InnovaFanSpeed.MAX: FAN_HIGH,
}

HVAC_MODE_MAP = {
    HVACMode.OFF: InnovaMode.OFF,
    HVACMode.HEAT: InnovaMode.HEATING,
    HVACMode.COOL: InnovaMode.COOLING,
    HVACMode.AUTO: InnovaMode.AUTO,
}

SWING_MODE_MAP = {
    SWING_OFF: InnovaFlapMode.AUTO,
    "position_1": InnovaFlapMode.POSITION_1,
    "position_2": InnovaFlapMode.POSITION_2,
    "position_3": InnovaFlapMode.POSITION_3,
    SWING_ON: InnovaFlapMode.SWING,
}

REVERSE_SWING_MAP = {
    InnovaFlapMode.AUTO: SWING_OFF,
    InnovaFlapMode.POSITION_1: "position_1",
    InnovaFlapMode.POSITION_2: "position_2",
    InnovaFlapMode.POSITION_3: "position_3",
    InnovaFlapMode.SWING: SWING_ON,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: InnovaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Innova Climate platform."""
    coordinator = entry.runtime_data
    async_add_entities([InnovaClimateEntity(coordinator)])


class InnovaClimateEntity(InnovaEntity, ClimateEntity):
    """Innova Fancoil Climate entity."""

    _attr_translation_key = "thermostat"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 0.5

    def __init__(self, coordinator: InnovaDataUpdateCoordinator) -> None:
        """Initialize the climate entity."""
        super().__init__(coordinator, "climate")
        self._attr_hvac_modes = [
            HVACMode.OFF,
            HVACMode.HEAT,
            HVACMode.COOL,
            HVACMode.AUTO,
        ]
        self._attr_fan_modes = [
            FAN_AUTO,
            FAN_LOW,
            FAN_HIGH,
        ]
        self._attr_preset_modes = [
            PRESET_NONE,
            PRESET_SLEEP,
            PRESET_BOOST,
        ]
        self._attr_swing_modes = [
            SWING_OFF,
            "position_1",
            "position_2",
            "position_3",
            SWING_ON,
        ]
        features = (
            ClimateEntityFeature.TARGET_TEMPERATURE
            | ClimateEntityFeature.FAN_MODE
            | ClimateEntityFeature.PRESET_MODE
            | ClimateEntityFeature.TURN_OFF
            | ClimateEntityFeature.TURN_ON
        )
        if coordinator.device.board_family == InnovaBoardFamily.N273025D:
            features |= ClimateEntityFeature.SWING_MODE
        self._attr_supported_features = features

    @property
    def min_temp(self) -> float:
        """Return minimum target temperature respecting hardware SPL_W when enabled."""
        data = self.coordinator.data
        if (
            data.web_enable_setpoint_restriction
            and 5.0 <= data.web_min_setpoint < data.web_max_setpoint <= 40.0
        ):
            return data.web_min_setpoint
        return 16.0

    @property
    def max_temp(self) -> float:
        """Return maximum target temperature respecting hardware SPH_W when enabled."""
        data = self.coordinator.data
        if (
            data.web_enable_setpoint_restriction
            and 5.0 <= data.web_min_setpoint < data.web_max_setpoint <= 40.0
        ):
            return data.web_max_setpoint
        return 30.0

    @property
    def current_temperature(self) -> float | None:
        """Return the current room air temperature."""
        return self.coordinator.data.room_temperature

    @property
    def target_temperature(self) -> float | None:
        """Return the target temperature setpoint."""
        return self.coordinator.data.target_temperature

    @property
    def current_humidity(self) -> float | None:
        """Return the relative humidity if fitted."""
        return self.coordinator.data.relative_humidity

    @property
    def hvac_mode(self) -> HVACMode:
        """Return current operating mode."""
        if not self.coordinator.data.power_on:
            return HVACMode.OFF
        mode = self.coordinator.data.mode
        if mode == InnovaMode.HEATING:
            return HVACMode.HEAT
        if mode == InnovaMode.COOLING:
            return HVACMode.COOL
        if mode == InnovaMode.AUTO:
            return HVACMode.AUTO
        return HVACMode.OFF

    @property
    def hvac_action(self) -> HVACAction:
        """Return current active action."""
        if not self.coordinator.data.power_on:
            return HVACAction.OFF
        act = self.coordinator.data.action
        if act == InnovaAction.HEATING:
            return HVACAction.HEATING
        if act == InnovaAction.COOLING:
            return HVACAction.COOLING
        if act == InnovaAction.STANDBY:
            return HVACAction.OFF
        return HVACAction.IDLE

    @property
    def fan_mode(self) -> str:
        """Return current fan speed mode."""
        return REVERSE_FAN_MAP.get(self.coordinator.data.fan_speed, FAN_AUTO)

    @property
    def preset_mode(self) -> str:
        """Return the current preset mode."""
        if self.coordinator.data.fan_speed == InnovaFanSpeed.NIGHT:
            return PRESET_SLEEP
        if self.coordinator.data.fan_speed == InnovaFanSpeed.MAX:
            return PRESET_BOOST
        return PRESET_NONE

    @property
    def swing_mode(self) -> str:
        """Return the current swing mode."""
        return REVERSE_SWING_MAP.get(self.coordinator.data.flap_mode, SWING_OFF)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature."""
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self._async_execute_command(
                self.coordinator.device.async_set_target_temperature(float(temp))
            )

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new target HVAC mode."""
        if hvac_mode not in HVAC_MODE_MAP:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_option",
                translation_placeholders={"option": str(hvac_mode)},
            )
        await self._async_execute_command(
            self.coordinator.device.async_set_mode(HVAC_MODE_MAP[hvac_mode])
        )

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set new target fan speed."""
        if fan_mode not in FAN_MODE_MAP:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_option",
                translation_placeholders={"option": fan_mode},
            )
        await self._async_execute_command(
            self.coordinator.device.async_set_fan_speed(FAN_MODE_MAP[fan_mode])
        )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set new preset mode (Night / Boost / None)."""
        if preset_mode == PRESET_SLEEP:
            target_speed = InnovaFanSpeed.NIGHT
        elif preset_mode == PRESET_BOOST:
            target_speed = InnovaFanSpeed.MAX
        elif preset_mode == PRESET_NONE:
            target_speed = InnovaFanSpeed.AUTO
        else:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_option",
                translation_placeholders={"option": preset_mode},
            )
        await self._async_execute_command(
            self.coordinator.device.async_set_fan_speed(target_speed)
        )

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        """Set new target swing mode."""
        if swing_mode not in SWING_MODE_MAP:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_option",
                translation_placeholders={"option": swing_mode},
            )
        await self._async_execute_command(
            self.coordinator.device.async_set_flap_mode(SWING_MODE_MAP[swing_mode])
        )

    async def async_turn_on(self) -> None:
        """Turn on the fancoil."""
        await self._async_execute_command(self.coordinator.device.async_set_power(True))

    async def async_turn_off(self) -> None:
        """Turn off the fancoil (Standby)."""
        await self._async_execute_command(
            self.coordinator.device.async_set_power(False)
        )

    async def async_set_supervisor_mode(self, enabled: bool) -> None:
        """Enable or disable remote supervisor mode via entity action."""
        await self._async_execute_command(
            self.coordinator.device.async_set_supervisor_mode(enabled)
        )

    async def async_set_room_temperature_offset(self, offset: float) -> None:
        """Set room temperature calibration offset via entity action."""
        await self._async_execute_command(
            self.coordinator.device.async_set_room_temp_offset(offset)
        )

    async def async_set_keypad_lock(self, locked: bool) -> None:
        """Enable or disable physical keypad lock via entity action."""
        await self._async_execute_command(
            self.coordinator.device.async_set_keypad_lock(locked)
        )

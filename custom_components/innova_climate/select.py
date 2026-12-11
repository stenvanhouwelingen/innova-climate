"""Select platform for Innova Climate integration."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from homeassistant.components.select import (
    SelectEntity,
    SelectEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import InnovaConfigEntry, InnovaDataUpdateCoordinator
from .entity import InnovaEntity
from .innova_modbus import (
    InnovaBoardFamily,
    InnovaData,
    InnovaFancoil,
    InnovaFanSpeed,
    InnovaFlapMode,
    InnovaMode,
)

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class InnovaSelectEntityDescription(SelectEntityDescription):
    """Describes Innova select entity."""

    current_option_fn: Callable[[InnovaData], str]
    set_option_fn: Callable[[InnovaFancoil, str], Coroutine[Any, Any, None]]


SELECT_DESCRIPTIONS: tuple[InnovaSelectEntityDescription, ...] = (
    InnovaSelectEntityDescription(
        key="fan_speed_select",
        translation_key="fan_speed_select",
        options=[InnovaFanSpeed.AUTO, InnovaFanSpeed.NIGHT, InnovaFanSpeed.MAX],
        entity_category=EntityCategory.CONFIG,
        current_option_fn=lambda data: str(data.fan_speed),
        set_option_fn=lambda device, opt: device.async_set_fan_speed(
            InnovaFanSpeed(opt)
        ),
    ),
    InnovaSelectEntityDescription(
        key="seasonal_mode_select",
        translation_key="seasonal_mode_select",
        options=[InnovaMode.AUTO, InnovaMode.HEATING, InnovaMode.COOLING],
        entity_category=EntityCategory.CONFIG,
        current_option_fn=lambda data: (
            str(data.mode) if data.mode != InnovaMode.OFF else str(InnovaMode.AUTO)
        ),
        set_option_fn=lambda device, opt: device.async_set_mode(InnovaMode(opt)),
    ),
    InnovaSelectEntityDescription(
        key="flap_position_select",
        translation_key="flap_position_select",
        options=[
            InnovaFlapMode.AUTO,
            InnovaFlapMode.POSITION_1,
            InnovaFlapMode.POSITION_2,
            InnovaFlapMode.POSITION_3,
            InnovaFlapMode.SWING,
        ],
        entity_category=EntityCategory.CONFIG,
        current_option_fn=lambda data: str(data.flap_mode),
        set_option_fn=lambda device, opt: device.async_set_flap_mode(
            InnovaFlapMode(opt)
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: InnovaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Innova Climate select entities."""
    coordinator = entry.runtime_data
    entities: list[InnovaSelectEntity] = []
    for description in SELECT_DESCRIPTIONS:
        if (
            description.key == "flap_position_select"
            and coordinator.device.board_family != InnovaBoardFamily.N273025D
        ):
            continue
        entities.append(InnovaSelectEntity(coordinator, description))
    async_add_entities(entities)


class InnovaSelectEntity(InnovaEntity, SelectEntity):
    """Representation of an Innova Fancoil select entity."""

    entity_description: InnovaSelectEntityDescription

    def __init__(
        self,
        coordinator: InnovaDataUpdateCoordinator,
        description: InnovaSelectEntityDescription,
    ) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def current_option(self) -> str | None:
        """Return currently selected option."""
        return self.entity_description.current_option_fn(self.coordinator.data)

    async def async_select_option(self, option: str) -> None:
        """Change selected option."""
        options = self.entity_description.options or []
        if option not in options:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_option",
                translation_placeholders={"option": option},
            )
        await self._async_execute_command(
            self.entity_description.set_option_fn(self.coordinator.device, option)
        )

"""Button platform for Innova Climate integration."""

from __future__ import annotations

from homeassistant.components.button import (
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import InnovaConfigEntry, InnovaDataUpdateCoordinator
from .entity import InnovaEntity

PARALLEL_UPDATES = 1

BUTTON_DESCRIPTIONS: tuple[ButtonEntityDescription, ...] = (
    ButtonEntityDescription(
        key="force_refresh",
        translation_key="force_refresh",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: InnovaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Innova Climate button entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        InnovaButtonEntity(coordinator, description)
        for description in BUTTON_DESCRIPTIONS
    )


class InnovaButtonEntity(InnovaEntity, ButtonEntity):
    """Representation of an Innova Fancoil button entity."""

    entity_description: ButtonEntityDescription

    def __init__(
        self,
        coordinator: InnovaDataUpdateCoordinator,
        description: ButtonEntityDescription,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        """Handle button press."""
        await self.coordinator.async_refresh()
        if not self.coordinator.last_update_success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="communication_error",
                translation_placeholders={
                    "error": str(self.coordinator.last_exception or "refresh failed")
                },
            )

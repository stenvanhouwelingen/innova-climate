"""Actions / services for the Innova Climate integration."""

from __future__ import annotations

import probatio
from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service

from .const import (
    ATTR_ENABLED,
    ATTR_LOCKED,
    ATTR_OFFSET,
    DOMAIN,
    SERVICE_SET_KEYPAD_LOCK,
    SERVICE_SET_ROOM_TEMP_OFFSET,
    SERVICE_SET_SUPERVISOR_MODE,
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions of the Innova Climate integration."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_SUPERVISOR_MODE,
        entity_domain=CLIMATE_DOMAIN,
        schema={probatio.Required(ATTR_ENABLED): cv.boolean},
        func="async_set_supervisor_mode",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_ROOM_TEMP_OFFSET,
        entity_domain=CLIMATE_DOMAIN,
        schema={
            probatio.Required(ATTR_OFFSET): probatio.All(
                probatio.Coerce(float),
                probatio.Range(min=-1.2, max=1.2),
            )
        },
        func="async_set_room_temperature_offset",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_KEYPAD_LOCK,
        entity_domain=CLIMATE_DOMAIN,
        schema={probatio.Required(ATTR_LOCKED): cv.boolean},
        func="async_set_keypad_lock",
    )

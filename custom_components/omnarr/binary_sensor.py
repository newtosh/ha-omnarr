"""Connectivity sensor for an Omnarr server."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import OmnarrCoordinator, OmnarrEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the reachable entity."""
    coordinator: OmnarrCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities([OmnarrReachableBinarySensor(coordinator)])


class OmnarrReachableBinarySensor(OmnarrEntity, BinarySensorEntity):
    """On when /api/health answered, including when the session cookie is rejected."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_translation_key = "reachable"
    _attr_name = "Reachable"

    def __init__(self, coordinator: OmnarrCoordinator) -> None:
        super().__init__(coordinator, "reachable")

    @property
    def available(self) -> bool:
        # A connectivity sensor reports off when the host is down.
        return True

    @property
    def is_on(self) -> bool:
        if not self.coordinator.last_update_success:
            return False
        return bool((self.coordinator.data or {}).get("reachable"))

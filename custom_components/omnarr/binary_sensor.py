"""Connectivity sensor for an Omnarr server."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .artwork import artwork_url_template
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

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        data = self.coordinator.data or {}
        token = self.coordinator.cover_token
        entry_id = self._entry.entry_id
        return {
            "omnarr_role": "reachable",
            "entry_id": entry_id,
            "base_url": self.coordinator.client.base_url,
            "cover_token": token,
            "artwork_url_template": artwork_url_template(entry_id, token),
            "auth_ok": bool(data.get("auth_ok")),
        }

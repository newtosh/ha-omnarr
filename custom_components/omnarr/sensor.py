"""Sensors for Omnarr version, requests, wanted items, and recent activity."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import (
    OmnarrCoordinator,
    OmnarrEntity,
    activity_view,
    pending_view,
    wanted_view,
)

SENSORS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="version",
        translation_key="version",
        name="Version",
        icon="mdi:tag-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="pending_requests",
        translation_key="pending_requests",
        name="Pending requests",
        icon="mdi:inbox-arrow-down",
    ),
    SensorEntityDescription(
        key="wanted",
        translation_key="wanted",
        name="Wanted",
        icon="mdi:bookmark-outline",
    ),
    SensorEntityDescription(
        key="activity",
        translation_key="activity",
        name="Recent activity",
        icon="mdi:history",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the Omnarr sensors."""
    coordinator: OmnarrCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities(OmnarrSensor(coordinator, description) for description in SENSORS)


class OmnarrSensor(OmnarrEntity, SensorEntity):
    """One value from the coordinator payload."""

    def __init__(self, coordinator: OmnarrCoordinator, description: SensorEntityDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        data = self.coordinator.data or {}
        if self.entity_description.key == "version":
            health = data.get("health")
            if not isinstance(health, dict) or health.get("version") in (None, ""):
                return False
            if data.get("auth_ok") is False:
                return True
            return self.coordinator.last_update_success
        return self.coordinator.last_update_success and bool(data.get("auth_ok"))

    @property
    def native_value(self) -> str | int | None:
        data = self.coordinator.data or {}
        key = self.entity_description.key
        if key == "version":
            health = data.get("health") or {}
            version = health.get("version") if isinstance(health, dict) else None
            return None if version is None else str(version)
        if key == "pending_requests":
            count, _attrs = pending_view(data.get("requests"), **self._artwork_context())
            return count
        if key == "wanted":
            count, _attrs = wanted_view(data.get("wanted"), **self._artwork_context())
            return count
        if key == "activity":
            state, _attrs = activity_view(data.get("activity"), **self._artwork_context())
            return state
        return None

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        data = self.coordinator.data or {}
        key = self.entity_description.key
        context = self._artwork_context()
        if key == "pending_requests":
            _count, attrs = pending_view(data.get("requests"), **context)
        elif key == "wanted":
            _count, attrs = wanted_view(data.get("wanted"), **context)
        elif key == "activity":
            _state, attrs = activity_view(data.get("activity"), **context)
        else:
            return None
        return {"omnarr_role": key, "entry_id": self._entry.entry_id, **attrs}

    def _artwork_context(self) -> dict[str, str]:
        return {"entry_id": self._entry.entry_id, "token": self.coordinator.cover_token}

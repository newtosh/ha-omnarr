"""Data update coordinator for one Omnarr config entry."""

from __future__ import annotations

import logging
import secrets
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)

from .api import CannotConnect, OmnarrClient, OmnarrError, RateLimited
from .artwork import ARTWORK_FIELDS, annotate_tree, with_artwork
from .const import (
    CONF_BASE_URL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

_ACTIVITY_KEYS = (
    "sonarr",
    "radarr",
    "requests",
    "games",
    "books",
    "wanted_books",
    "watching",
    "coming",
    "readalongs",
)
_LIST_KEYS = ("records", "queue", "items", "results")
_ATTR_LIMIT = 20
_STATE_LIMIT = 255

type OmnarrData = dict[str, Any]


def scan_interval_seconds(entry: ConfigEntry) -> int:
    """Return the configured poll interval, clamped to a safe range."""
    raw = entry.options.get("scan_interval", DEFAULT_SCAN_INTERVAL)
    try:
        seconds = int(raw)
    except (TypeError, ValueError):
        seconds = DEFAULT_SCAN_INTERVAL
    return max(MIN_SCAN_INTERVAL, min(MAX_SCAN_INTERVAL, seconds))


def device_info(entry: ConfigEntry, data: OmnarrData | None) -> DeviceInfo:
    """Device shared by every entity of this config entry."""
    health = (data or {}).get("health") if isinstance(data, dict) else None
    version = health.get("version") if isinstance(health, dict) else None
    info = DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Omnarr",
        model="Omnarr",
        configuration_url=entry.data.get(CONF_BASE_URL),
    )
    if version is not None:
        info["sw_version"] = str(version)
    return info


def pending_view(
    payload: dict[str, Any] | None,
    *,
    entry_id: str | None = None,
    token: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Pending count plus a short list for extra state attributes."""
    if not isinstance(payload, dict):
        return 0, {"requests": [], "screens": []}
    request_rows = _rows(payload.get("requests"))
    requests = [
        _artwork(_pick(row, ("id", "kind", "title", "status", "by", "created", "note")), entry_id, token)
        for row in request_rows
    ]
    screens = [
        _artwork(
            _pick(row, ("kind", "title", "status", "created", "ready_at", "work_id", "partial")),
            entry_id,
            token,
        )
        for row in _rows(payload.get("screens"))
    ]
    pending = payload.get("pending")
    if not isinstance(pending, int):
        pending = sum(1 for row in requests if row.get("status") == "pending")
    return pending, {
        "pending": pending,
        "requests": requests[:_ATTR_LIMIT],
        "screens": screens[:_ATTR_LIMIT],
    }


def wanted_view(
    payload: dict[str, Any] | None,
    *,
    entry_id: str | None = None,
    token: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Wanted count plus a short list for extra state attributes."""
    items = _rows(payload.get("items") if isinstance(payload, dict) else None)
    slim = [
        _artwork(_pick(row, ("id", "title", "author", "format", "status", "work_id")), entry_id, token)
        for row in items
    ]
    attrs: dict[str, Any] = {"items": slim[:_ATTR_LIMIT]}
    if isinstance(payload, dict) and "retry_days" in payload:
        attrs["retry_days"] = payload["retry_days"]
    return len(items), attrs


def activity_view(
    payload: dict[str, Any] | None,
    *,
    entry_id: str | None = None,
    token: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Short state (count and latest title, at most 255 characters) plus recent items."""
    items: list[dict[str, Any]] = []
    if isinstance(payload, dict):
        for source in _ACTIVITY_KEYS:
            items.extend(_activity_rows(source, payload.get(source)))
    if not items:
        return "0", {"items": []}
    title = items[0].get("title") or items[0].get("source") or "event"
    state = f"{len(items)}: {title}"[:_STATE_LIMIT]
    slim = [
        _artwork({**item, "title": str(item.get("title") or "")[:200]}, entry_id, token)
        for item in items[:_ATTR_LIMIT]
    ]
    return state, {"items": slim}


def _activity_rows(source: str, value: Any) -> list[dict[str, Any]]:
    rows: list[Any]
    if isinstance(value, list):
        rows = value
    elif isinstance(value, dict):
        rows = []
        for key in _LIST_KEYS:
            if isinstance(value.get(key), list):
                rows = value[key]
                break
    else:
        return []
    items: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = row.get("title") or row.get("item") or row.get("name") or row.get("type") or ""
        status = row.get("status")
        if isinstance(status, (dict, list)):
            status = None
        item: dict[str, Any] = {"source": source, "title": str(title), "status": status}
        for key in (*ARTWORK_FIELDS, "artwork_url", "id", "work_id", "kind", "year", "format", "author"):
            value = row.get(key)
            if value not in (None, ""):
                item[key] = value
        items.append(item)
    return items


def _rows(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, dict)]


def _pick(row: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    picked = {key: row.get(key) for key in keys}
    for key in (*ARTWORK_FIELDS, "artwork_url"):
        value = row.get(key)
        if value not in (None, ""):
            picked[key] = value
    return picked


def _artwork(row: dict[str, Any], entry_id: str | None, token: str | None) -> dict[str, Any]:
    return with_artwork(row, entry_id=entry_id, token=token)


class OmnarrCoordinator(DataUpdateCoordinator[OmnarrData]):
    """Poll health without auth, then the signed-in library endpoints."""

    def __init__(self, hass: Any, client: OmnarrClient, entry: ConfigEntry) -> None:
        self.client = client
        self.cover_token = secrets.token_urlsafe(32)
        super().__init__(
            hass,
            _LOGGER,
            name=f"Omnarr {entry.title}",
            update_interval=timedelta(seconds=scan_interval_seconds(entry)),
            config_entry=entry,
        )

    async def _async_update_data(self) -> OmnarrData:
        # /api/health is public, so reachability stays valid when the session is rejected.
        try:
            health = await self.client.health()
        except RateLimited as err:
            raise UpdateFailed("Omnarr rate limited the request") from err
        except OmnarrError as err:
            raise UpdateFailed(str(err) or "Cannot reach Omnarr") from err

        entry_id = self.config_entry.entry_id if self.config_entry else None
        token = self.cover_token
        payload: OmnarrData = {
            "reachable": True,
            "health": health,
            "auth_ok": True,
            "requests": None,
            "wanted": None,
            "activity": None,
        }
        try:
            payload["requests"] = annotate_tree(await self.client.requests(), entry_id=entry_id, token=token)
            payload["wanted"] = annotate_tree(await self.client.wanted(), entry_id=entry_id, token=token)
            payload["activity"] = annotate_tree(await self.client.activity(), entry_id=entry_id, token=token)
        except ConfigEntryAuthFailed:
            _LOGGER.warning("Omnarr rejected the saved credentials for %s", self.client.base_url)
            payload["auth_ok"] = False
            payload["requests"] = None
            payload["wanted"] = None
            payload["activity"] = None
            if self.config_entry:
                self.config_entry.async_start_reauth(self.hass)
            return payload
        except RateLimited as err:
            raise UpdateFailed("Omnarr rate limited the request") from err
        except (CannotConnect, OmnarrError) as err:
            raise UpdateFailed(str(err) or "Omnarr request failed") from err
        return payload


class OmnarrEntity(CoordinatorEntity[OmnarrCoordinator]):
    """Entity attached to the config entry device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: OmnarrCoordinator, unique_suffix: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        if entry is None:
            raise RuntimeError("Omnarr coordinator is missing its config entry")
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{unique_suffix}"

    @property
    def device_info(self) -> DeviceInfo:
        return device_info(self._entry, self.coordinator.data)

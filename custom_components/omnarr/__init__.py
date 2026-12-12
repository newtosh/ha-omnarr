"""Omnarr integration: session-cookie bridge from Home Assistant to Omnarr 1.1.0."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .api import OmnarrClient
from .artwork import annotate_search
from .const import (
    BOOK_FORMATS,
    CARD_PATH,
    CONF_BASE_URL,
    DOMAIN,
    PLATFORMS,
    REQUEST_TYPES,
    SCREEN_KINDS,
    SEARCH_FILTERS,
    SEARCH_NUMERIC,
    SERVICE_REQUEST,
    SERVICE_SEARCH,
    VERSION,
)
from .coordinator import OmnarrCoordinator
from .http import async_register_http

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    """Register the Lovelace card, the cover proxy, and omnarr/info."""
    await _async_register_card(hass)
    async_register_http(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Connect to Omnarr and create entities for this server."""
    client = OmnarrClient(
        entry.data[CONF_BASE_URL],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        verify_ssl=bool(entry.data.get(CONF_VERIFY_SSL, True)),
    )
    coordinator = OmnarrCoordinator(hass, client, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await coordinator.async_shutdown()
        await client.async_close()
        raise

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "api": client,
        "coordinator": coordinator,
        "cover_token": coordinator.cover_token,
        "entry_id": entry.entry_id,
    }
    _async_register_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(coordinator.async_shutdown)
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove entities and close this entry's cookie session."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    runtime = hass.data[DOMAIN].pop(entry.entry_id)
    await runtime["coordinator"].async_shutdown()
    await runtime["api"].async_close()
    if not hass.data[DOMAIN]:
        hass.data.pop(DOMAIN)
        for service in (SERVICE_SEARCH, SERVICE_REQUEST):
            if hass.services.has_service(DOMAIN, service):
                hass.services.async_remove(DOMAIN, service)
    return True


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload when options or credentials change."""
    await hass.config_entries.async_reload(entry.entry_id)


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_SEARCH):
        return

    async def handle_search(call: ServiceCall) -> ServiceResponse:
        runtime = _runtime(hass, call.data.get("entry_id"))
        result = await runtime["api"].search(_search_params(call.data))
        return annotate_search(result, entry_id=runtime["entry_id"], token=runtime["cover_token"])

    async def handle_request(call: ServiceCall) -> ServiceResponse:
        runtime = _runtime(hass, call.data.get("entry_id"))
        result = await _submit(runtime["api"], call.data)
        await runtime["coordinator"].async_request_refresh()
        return result

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEARCH,
        handle_search,
        schema=_search_schema(),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REQUEST,
        handle_request,
        schema=_request_schema(),
        supports_response=SupportsResponse.OPTIONAL,
    )


def _runtime(hass: HomeAssistant, entry_id: str | None) -> dict[str, Any]:
    runtimes: dict[str, Any] = hass.data.get(DOMAIN) or {}
    if entry_id:
        runtime = runtimes.get(entry_id)
        if runtime is None:
            raise ServiceValidationError(f"No Omnarr config entry {entry_id}")
        return runtime
    if len(runtimes) == 1:
        return next(iter(runtimes.values()))
    if not runtimes:
        raise ServiceValidationError("Omnarr is not configured")
    raise ServiceValidationError("entry_id is required when more than one Omnarr is configured")


def _search_params(data: dict[str, Any]) -> dict[str, Any]:
    params: dict[str, Any] = {}
    query = data.get("query")
    if query:
        params["q"] = query
    for key in SEARCH_FILTERS:
        value = data.get(key)
        if value in (None, ""):
            continue
        params[key] = value
    return params


async def _submit(api: OmnarrClient, data: dict[str, Any]) -> dict[str, Any]:
    request_type = data["request_type"]
    if request_type == "screen":
        kind = data.get("kind")
        if kind == "show":
            kind = "tv"
        tmdb = data.get("tmdb")
        if kind not in SCREEN_KINDS or not str(tmdb or "").isdigit():
            raise ServiceValidationError("Screen requests need kind movie or tv and a numeric tmdb id")
        body: dict[str, Any] = {"kind": kind, "tmdb": str(tmdb)}
        if data.get("title"):
            body["title"] = data["title"]
        return await api.request_screen(body)
    if request_type == "game":
        game = (data.get("game") or data.get("title") or "").strip()
        platform = (data.get("platform") or "").strip()
        if not game or not platform:
            raise ServiceValidationError("Game requests need a game and a platform")
        return await api.request_game({"game": game, "platform": platform})
    if request_type == "book":
        release = data.get("release")
        if not isinstance(release, dict) or "source" not in release or "source_id" not in release:
            raise ServiceValidationError("Book downloads need release.source and release.source_id")
        body = {"release": release}
        for key in ("title", "format", "work", "author", "provider", "book_id"):
            if data.get(key) not in (None, ""):
                body[key] = data[key]
        return await api.request_book(body)
    if request_type == "wanted":
        fmt = data.get("format")
        if fmt not in BOOK_FORMATS:
            raise ServiceValidationError("Wanted requests need format ebook, audiobook, or comic")
        if not (data.get("work") or str(data.get("title") or "").strip()):
            raise ServiceValidationError("Wanted requests need a work id or a title")
        body = {"format": fmt}
        for key in ("work", "title", "author", "provider", "book_id"):
            if data.get(key) not in (None, ""):
                body[key] = data[key]
        return await api.add_wanted(body)
    raise ServiceValidationError("request_type must be screen, game, book, or wanted")


def _search_schema() -> vol.Schema:
    fields: dict[Any, Any] = {
        vol.Required("query"): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
    for key in SEARCH_FILTERS:
        if key in SEARCH_NUMERIC:
            fields[vol.Optional(key)] = vol.Any(vol.Coerce(int), cv.string)
        else:
            fields[vol.Optional(key)] = cv.string
    return vol.Schema(fields)


def _request_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required("request_type"): vol.In(REQUEST_TYPES),
            vol.Optional("entry_id"): cv.string,
            vol.Optional("kind"): cv.string,
            vol.Optional("tmdb"): vol.Any(str, int),
            vol.Optional("title"): cv.string,
            vol.Optional("game"): cv.string,
            vol.Optional("platform"): cv.string,
            vol.Optional("format"): vol.In(BOOK_FORMATS),
            vol.Optional("work"): cv.string,
            vol.Optional("author"): cv.string,
            vol.Optional("provider"): cv.string,
            vol.Optional("book_id"): cv.string,
            vol.Optional("release"): dict,
        }
    )


async def _async_register_card(hass: HomeAssistant) -> None:
    """Serve the card and ask the frontend to load it. Failure must not block setup."""
    http = getattr(hass, "http", None)
    card = Path(__file__).parent / "www" / "omnarr-search-card.js"
    if http is not None and hasattr(http, "async_register_static_paths") and card.is_file():
        from homeassistant.components.http import StaticPathConfig

        try:
            await http.async_register_static_paths([StaticPathConfig(CARD_PATH, str(card), False)])
        except Exception:
            _LOGGER.warning("Could not serve the Omnarr search card", exc_info=True)
    try:
        from homeassistant.components.frontend import add_extra_js_url

        add_extra_js_url(hass, f"{CARD_PATH}?v={VERSION}")
    except Exception:
        _LOGGER.debug("Frontend is not ready for the Omnarr card yet", exc_info=True)

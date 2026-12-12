"""Cover proxy and the ``omnarr/info`` websocket command.

``<img>`` in Lovelace does not send Home Assistant's bearer token, so the
cover view is open (``requires_auth = False``) and gated by a per-entry token
checked in constant time. The view only ever requests ``{base}/api/cover/{key}``.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from aiohttp import web
from homeassistant.components import websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import config_validation as cv

from .api import CannotConnect, OmnarrError, RateLimited
from .artwork import artwork_url_template, token_matches
from .const import DOMAIN
from .coordinator import activity_view, pending_view, wanted_view

_LOGGER = logging.getLogger(__name__)
_HTTP_KEY = "omnarr_http_registered"

_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}


class OmnarrCoverView(HomeAssistantView):
    """Proxy one Omnarr thumbnail for the dashboard."""

    # `{key:.+}` is aiohttp's path capture (the same idea as `{key:path}`).
    url = "/api/omnarr/{entry_id}/cover/{key:.+}"
    name = "api:omnarr:cover"
    requires_auth = False

    async def get(self, request: web.Request, entry_id: str, key: str) -> web.Response:
        """Return image bytes, or 403 when the token is missing or wrong."""
        hass: HomeAssistant = request.app["hass"]
        runtime = _runtimes(hass).get(entry_id)
        if runtime is None:
            return web.Response(status=404)
        if not token_matches(runtime.get("cover_token", ""), request.query.get("token")):
            return web.Response(status=403)
        try:
            body, content_type = await runtime["api"].fetch_cover(key)
        except ValueError:
            return web.Response(status=400)
        except ConfigEntryAuthFailed:
            return web.Response(status=401)
        except RateLimited:
            return web.Response(status=429)
        except (CannotConnect, OmnarrError):
            return web.Response(status=502)
        return web.Response(
            body=body,
            content_type=content_type if content_type in _IMAGE_TYPES else "image/jpeg",
            headers={"Cache-Control": "private, max-age=3600"},
        )


@callback
@websocket_api.websocket_command(
    {
        vol.Required("type"): "omnarr/info",
        vol.Optional("entry_id"): cv.string,
    }
)
def ws_omnarr_info(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Base URL, cover token, and the short lists the search card renders."""
    entry_id = msg.get("entry_id") or None
    try:
        payload = info_payload(hass, entry_id)
    except KeyError:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "No Omnarr config entry")
        return
    connection.send_result(msg["id"], payload)


def async_register_http(hass: HomeAssistant) -> None:
    """Register the cover view and websocket command once per Home Assistant."""
    if hass.data.get(_HTTP_KEY):
        return
    http = getattr(hass, "http", None)
    if http is None:
        return
    try:
        http.register_view(OmnarrCoverView)
        websocket_api.async_register_command(hass, ws_omnarr_info)
    except Exception:
        _LOGGER.warning("Could not register the Omnarr cover proxy", exc_info=True)
        return
    hass.data[_HTTP_KEY] = True


def info_payload(hass: HomeAssistant, entry_id: str | None) -> dict[str, Any]:
    """One entry, or every entry when ``entry_id`` is omitted."""
    runtimes = _runtimes(hass)
    if entry_id:
        runtime = runtimes.get(entry_id)
        if runtime is None:
            raise KeyError(entry_id)
        return {"entries": [_entry_info(entry_id, runtime)]}
    return {"entries": [_entry_info(key, runtime) for key, runtime in runtimes.items()]}


def _entry_info(entry_id: str, runtime: dict[str, Any]) -> dict[str, Any]:
    coordinator = runtime["coordinator"]
    data = coordinator.data or {}
    token = runtime["cover_token"]
    kwargs = {"entry_id": entry_id, "token": token}
    pending, requests = pending_view(data.get("requests"), **kwargs)
    wanted, wanted_attrs = wanted_view(data.get("wanted"), **kwargs)
    _state, activity = activity_view(data.get("activity"), **kwargs)
    return {
        "entry_id": entry_id,
        "base_url": runtime["api"].base_url,
        "cover_token": token,
        "artwork_url_template": artwork_url_template(entry_id, token),
        "reachable": bool(data.get("reachable")) and bool(coordinator.last_update_success),
        "auth_ok": bool(data.get("auth_ok")),
        "pending": pending,
        "wanted": wanted,
        "requests": requests.get("requests", []),
        "screens": requests.get("screens", []),
        "wanted_items": wanted_attrs.get("items", []),
        "activity": activity.get("items", []),
    }


def _runtimes(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    data = hass.data.get(DOMAIN) or {}
    return {key: value for key, value in data.items() if isinstance(value, dict) and "api" in value}

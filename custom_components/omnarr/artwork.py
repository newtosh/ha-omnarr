"""Artwork URLs for Omnarr covers.

Omnarr 1.1.0 serves 480px JPEG thumbnails at ``{base}/api/cover/{key}``
(``key`` is ``source:source_id``). Lovelace ``<img>`` tags cannot send the
``omnarr_session`` cookie, so those paths are rewritten to the Home Assistant
proxy. Ordinary ``https://`` poster URLs (TMDB and similar) pass through.
"""

from __future__ import annotations

import hmac
import ipaddress
import re
from typing import Any
from urllib.parse import quote, unquote

from yarl import URL

# ponytail: one path segment, matching Omnarr's /api/cover/{key}. Allow a slash
# only if that route starts accepting source ids that contain one.
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,300}$")
ARTWORK_FIELDS = ("cover", "poster", "thumb", "cover_key", "unit_key")
_COVER_MARKERS = ("/api/cover/", "api/cover/")


def valid_cover_key(key: str) -> str:
    """Return ``key`` when it cannot escape ``/api/cover/``."""
    if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
        raise ValueError("invalid cover key")
    if key.lower().startswith("http") or ".." in key:
        raise ValueError("invalid cover key")
    return key


def cover_request_url(base: str, key: str) -> str:
    """Absolute Omnarr cover URL. The host, port, and path prefix must stay put."""
    key = valid_cover_key(key)
    base_url = URL(base)
    if base_url.scheme not in {"http", "https"} or not base_url.host:
        raise ValueError("invalid cover key")
    url = f"{base.rstrip('/')}/api/cover/{key}"
    target = URL(url)
    if (
        target.scheme != base_url.scheme
        or target.host != base_url.host
        or target.port != base_url.port
        or (target.raw_user or "") != (base_url.raw_user or "")
        or target.query_string
        or target.fragment
    ):
        raise ValueError("invalid cover key")
    prefix = f"{base_url.raw_path.rstrip('/')}/api/cover/"
    if not target.raw_path.startswith(prefix):
        raise ValueError("invalid cover key")
    if unquote(target.raw_path[len(prefix) :]) != key:
        raise ValueError("invalid cover key")
    return url


def token_matches(expected: str, presented: object) -> bool:
    """Constant-time token check. Missing and wrong tokens both fail."""
    if not isinstance(expected, str) or not isinstance(presented, str):
        return False
    if not expected or not presented:
        return False
    return hmac.compare_digest(expected, presented)


def proxy_artwork_url(entry_id: str, token: str, key: str) -> str:
    """Home Assistant cover URL a browser can load without the Omnarr cookie."""
    key = valid_cover_key(key)
    return (
        f"/api/omnarr/{quote(entry_id, safe='')}/cover/{quote(key, safe=':')}"
        f"?token={quote(token, safe='')}"
    )


def artwork_url_template(entry_id: str, token: str) -> str:
    """Same shape as :func:`proxy_artwork_url`, with a literal ``{key}``."""
    return f"/api/omnarr/{quote(entry_id, safe='')}/cover/{{key}}?token={quote(token, safe='')}"


def resolve_artwork_url(
    item: dict[str, Any],
    *,
    entry_id: str | None,
    token: str | None,
) -> str | None:
    """First usable cover on ``item``, as a proxy path or a safe https URL."""
    for field in ARTWORK_FIELDS:
        raw = item.get(field)
        if not isinstance(raw, str) or not raw.strip():
            continue
        url = _one_artwork(raw.strip(), entry_id=entry_id, token=token)
        if url:
            return url
    return None


def with_artwork(
    row: dict[str, Any],
    *,
    entry_id: str | None,
    token: str | None,
) -> dict[str, Any]:
    """Copy ``row`` and set ``artwork_url`` when a cover can be shown."""
    out = dict(row)
    url = resolve_artwork_url(out, entry_id=entry_id, token=token)
    if url:
        out["artwork_url"] = url
    else:
        out.pop("artwork_url", None)
    return out


def annotate_tree(value: Any, *, entry_id: str | None, token: str | None) -> Any:
    """Add ``artwork_url`` to every object in a requests, wanted, or activity payload."""
    if isinstance(value, list):
        return [annotate_tree(item, entry_id=entry_id, token=token) for item in value]
    if isinstance(value, dict):
        out = {
            key: annotate_tree(item, entry_id=entry_id, token=token) if isinstance(item, (dict, list)) else item
            for key, item in value.items()
        }
        if any(isinstance(out.get(field), str) and str(out.get(field)).strip() for field in ARTWORK_FIELDS):
            return with_artwork(out, entry_id=entry_id, token=token)
        return out
    return value


def annotate_search(result: dict[str, Any], *, entry_id: str, token: str) -> dict[str, Any]:
    """Attach ``artwork_url`` to each search hit. Other fields stay as Omnarr sent them."""
    items = result.get("items")
    if not isinstance(items, list):
        return result
    out = dict(result)
    out["items"] = [
        with_artwork(item, entry_id=entry_id, token=token) if isinstance(item, dict) else item for item in items
    ]
    return out


def _one_artwork(value: str, *, entry_id: str | None, token: str | None) -> str | None:
    key = _cover_key(value)
    if key is not None:
        return _proxy(key, entry_id, token)
    if value.lower().startswith("https://"):
        return _safe_https(value)
    if "://" in value or value.startswith("//"):
        return None
    return _proxy(value, entry_id, token)


def _cover_key(value: str) -> str | None:
    lower = value.lower()
    for marker in _COVER_MARKERS:
        pos = lower.find(marker)
        if pos == -1:
            continue
        # A marker mid-host (not a path) is not a cover. Require start or a slash before it.
        if pos > 0 and lower[pos] != "/":
            continue
        key = value[pos + len(marker) :].split("?", 1)[0].split("#", 1)[0].strip("/")
        return key or None
    return None


def _proxy(key: str, entry_id: str | None, token: str | None) -> str | None:
    if not entry_id or not token:
        return None
    try:
        return proxy_artwork_url(entry_id, token, key)
    except ValueError:
        return None


def _safe_https(value: str) -> str | None:
    """External poster URL a browser may load. Not an address, not a credential."""
    if any(char in value for char in " \t\r\n\\"):
        return None
    try:
        parsed = URL(value)
    except ValueError:
        return None
    if parsed.scheme != "https" or not parsed.host or parsed.user or parsed.password:
        return None
    host = parsed.host.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost")):
        return None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return value
    return None

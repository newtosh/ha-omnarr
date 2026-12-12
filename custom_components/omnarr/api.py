"""HTTP client for Omnarr 1.1.0.

Omnarr has no API key. POST /api/auth/login sets a 90-day httponly
`omnarr_session` cookie scoped to the install path (for example `/omnarr/`).
The cookie has to live in a dedicated aiohttp session; Home Assistant's shared
session does not keep cookies.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import aiohttp
from aiohttp.resolver import ThreadedResolver
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from yarl import URL

from .artwork import cover_request_url

_LOGGER = logging.getLogger(__name__)

_LOGIN_PATH = "/api/auth/login"


class OmnarrError(HomeAssistantError):
    """Omnarr returned an error or an unexpected payload."""


class CannotConnect(OmnarrError):
    """The Omnarr server could not be reached."""


class InvalidAuth(OmnarrError):
    """Username or password was rejected."""


class RateLimited(OmnarrError):
    """Omnarr refused the call with HTTP 429.

    Login failures are limited to 8 per 5 minutes. Callers must not retry in a loop.
    """


class UnknownError(OmnarrError):
    """The server answered with something this integration does not understand."""


def normalize_base_url(value: str) -> str:
    """Return a canonical base URL with no trailing slash.

    The path is preserved, so a root install (`https://host`) and a subpath
    install (`https://host/omnarr`) both stay valid. Scheme and host are
    lowercased so the same server cannot be added twice under different casing.
    """
    raw = (value or "").strip()
    if not raw:
        raise ValueError("URL is required")
    parsed = URL(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.host:
        raise ValueError("URL must start with http:// or https:// and include a host")
    path = parsed.raw_path.rstrip("/")
    rebuilt = URL.build(
        scheme=parsed.scheme.lower(),
        host=parsed.host.lower(),
        port=parsed.port,
        path=path,
        encoded=True,
    )
    return str(rebuilt).rstrip("/")


class OmnarrClient:
    """One Omnarr server, one cookie jar, one re-login at a time."""

    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        verify_ssl: bool = True,
    ) -> None:
        self._base = normalize_base_url(base_url)
        self._username = username
        self._password = password
        self._verify_ssl = verify_ssl
        self._session: aiohttp.ClientSession | None = None
        # One re-login at a time so a burst of 401s cannot trip the 8-failures/5-min limit.
        self._lock = asyncio.Lock()
        self._authed = False

    @property
    def base_url(self) -> str:
        """Normalized base URL, without a trailing slash."""
        return self._base

    async def async_close(self) -> None:
        """Close the dedicated client session."""
        session = self._session
        self._session = None
        self._authed = False
        if session is not None and not session.closed:
            await session.close()

    async def health(self) -> dict[str, Any]:
        """GET /api/health. This route is unauthenticated on Omnarr 1.1.0."""
        status, body = await self._send("GET", "/api/health")
        if status == 429:
            raise RateLimited("Too many attempts; wait 5 minutes")
        if status >= 400 or not isinstance(body, dict):
            raise CannotConnect(f"Health check failed ({status})")
        return body

    async def async_authenticate(self) -> None:
        """Log in once. Used by the config flow; raises InvalidAuth, not a reauth error."""
        async with self._lock:
            await self._login()
            self._authed = True

    async def search(self, params: dict[str, Any]) -> dict[str, Any]:
        """GET /api/search."""
        body = await self._request("GET", "/api/search", params=_query(params))
        if not isinstance(body, dict):
            raise UnknownError("Search payload was not an object")
        return body

    async def requests(self) -> dict[str, Any]:
        """GET /api/requests."""
        return await self._object("GET", "/api/requests")

    async def wanted(self) -> dict[str, Any]:
        """GET /api/wanted."""
        return await self._object("GET", "/api/wanted")

    async def activity(self) -> dict[str, Any]:
        """GET /api/activity."""
        return await self._object("GET", "/api/activity")

    async def request_screen(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST /api/request/screen."""
        return await self._object("POST", "/api/request/screen", json=body)

    async def request_game(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST /api/request/game."""
        return await self._object("POST", "/api/request/game", json=body)

    async def request_book(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST /api/request/book/download."""
        return await self._object("POST", "/api/request/book/download", json=body)

    async def add_wanted(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST /api/wanted."""
        return await self._object("POST", "/api/wanted", json=body)

    async def fetch_cover(self, key: str) -> tuple[bytes, str]:
        """GET ``{base}/api/cover/{key}`` and return image bytes plus a media type.

        Redirects are not followed. A 401 logs in once and retries, sharing the
        same lock as the JSON client so a burst cannot trip Omnarr's login limit.
        """
        url = cover_request_url(self._base, key)
        await self._ensure_login()
        status, raw, content_type = await self._read_url(url)
        if status == 401:
            status, raw, content_type = await self._relogin_url(url)
        if status == 401:
            raise ConfigEntryAuthFailed("Invalid Omnarr credentials")
        if status == 429:
            raise RateLimited("Too many attempts; wait 5 minutes")
        if status != 200 or not raw:
            raise OmnarrError(f"Cover failed ({status})")
        media = content_type.split(";", 1)[0].strip().lower()
        if media not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
            raise OmnarrError("Cover was not an image")
        return raw, media

    async def _object(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        body = await self._request(method, path, **kwargs)
        if not isinstance(body, dict):
            raise UnknownError(f"{path} payload was not an object")
        return body

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        await self._ensure_login()
        status, body = await self._send(method, path, **kwargs)
        if status == 401:
            status, body = await self._relogin_once(method, path, **kwargs)
        return self._interpret(status, body)

    async def _ensure_login(self) -> None:
        if self._authed:
            return
        async with self._lock:
            if self._authed:
                return
            try:
                await self._login()
            except InvalidAuth as err:
                raise ConfigEntryAuthFailed("Invalid Omnarr credentials") from err
            self._authed = True

    async def _read_url(self, url: str) -> tuple[int, bytes, str]:
        session = await self._async_session()
        try:
            async with session.get(url, allow_redirects=False) as response:
                raw = await response.read()
                return response.status, raw, response.headers.get("Content-Type", "")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CannotConnect(str(err) or "Cannot connect to Omnarr") from err

    async def _relogin_url(self, url: str) -> tuple[int, bytes, str]:
        """Retry one cover fetch after a single shared re-login."""
        async with self._lock:
            status, raw, content_type = await self._read_url(url)
            if status != 401:
                self._authed = True
                return status, raw, content_type
            self._authed = False
            try:
                await self._login()
            except InvalidAuth as err:
                raise ConfigEntryAuthFailed("Invalid Omnarr credentials") from err
            self._authed = True
            return await self._read_url(url)

    async def _relogin_once(self, method: str, path: str, **kwargs: Any) -> tuple[int, Any]:
        """Retry a 401 once, with a single in-flight login shared by every waiter."""
        async with self._lock:
            status, body = await self._send(method, path, **kwargs)
            if status != 401:
                self._authed = True
                return status, body
            self._authed = False
            try:
                await self._login()
            except InvalidAuth as err:
                raise ConfigEntryAuthFailed("Invalid Omnarr credentials") from err
            self._authed = True
            return await self._send(method, path, **kwargs)

    async def _login(self) -> None:
        status, body = await self._send(
            "POST",
            _LOGIN_PATH,
            json={"username": self._username, "password": self._password},
        )
        if status == 401:
            raise InvalidAuth("Wrong username or password")
        if status == 429:
            raise RateLimited("Too many attempts; wait 5 minutes")
        if status >= 400 or not isinstance(body, dict) or body.get("ok") is not True:
            raise UnknownError(self._detail(body) or f"Login failed ({status})")

    def _interpret(self, status: int, body: Any) -> Any:
        if status == 401:
            raise ConfigEntryAuthFailed("Invalid Omnarr credentials")
        if status == 429:
            raise RateLimited("Too many attempts; wait 5 minutes")
        if status >= 400:
            raise OmnarrError(self._detail(body) or f"Omnarr returned HTTP {status}")
        return body

    async def _send(self, method: str, path: str, **kwargs: Any) -> tuple[int, Any]:
        session = await self._async_session()
        url = f"{self._base}{path}"
        try:
            async with session.request(method, url, **kwargs) as response:
                raw = await response.read()
                return response.status, _decode(raw)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CannotConnect(str(err) or "Cannot connect to Omnarr") from err

    async def _async_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            # unsafe=True keeps cookies for IP hosts. The default jar drops them,
            # which would force a fresh login on every poll.
            # ThreadedResolver avoids aiodns/c-ares, which leaves a daemon thread behind.
            connector_kwargs: dict[str, Any] = {"resolver": ThreadedResolver()}
            if not self._verify_ssl:
                connector_kwargs["ssl"] = False
            self._session = aiohttp.ClientSession(
                cookie_jar=aiohttp.CookieJar(unsafe=True),
                connector=aiohttp.TCPConnector(**connector_kwargs),
                timeout=aiohttp.ClientTimeout(total=30),
            )
        return self._session

    @staticmethod
    def _detail(body: Any) -> str:
        if isinstance(body, dict):
            detail = body.get("detail") or body.get("error")
            if detail:
                return str(detail)
        if isinstance(body, str) and body:
            return body
        return ""


def _decode(raw: bytes) -> Any:
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw.decode(errors="replace")[:300]


def _query(params: dict[str, Any]) -> dict[str, str]:
    query: dict[str, str] = {}
    for key, value in params.items():
        if value is None or value == "":
            continue
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        query[key] = str(value)
    return query

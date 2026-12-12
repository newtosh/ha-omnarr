"""Authenticated artwork proxy: token, path lock, and session re-login."""

from __future__ import annotations

from aiohttp import TCPConnector, web
from aiohttp.resolver import ThreadedResolver
from custom_components.omnarr.const import DOMAIN
from custom_components.omnarr.http import ws_omnarr_info
from homeassistant.components import websocket_api
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.fake_omnarr import FakeOmnarr


class _HTTP:
    """Just enough of hass.http for the cover view. The test hass does not start HTTP."""

    def __init__(self, hass) -> None:
        self.app = web.Application()
        self.app["hass"] = hass

    def register_view(self, view) -> None:
        if isinstance(view, type):
            view = view()
        view.register(self.app["hass"], self.app, self.app.router)


def _entry(fake: FakeOmnarr) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Omnarr",
        data={
            "base_url": fake.base,
            "username": "ha-bridge",
            "password": "secret",
            "verify_ssl": True,
        },
        options={"scan_interval": 3600},
        unique_id=fake.base,
    )


async def _setup(hass, fake: FakeOmnarr) -> MockConfigEntry:
    if getattr(hass, "http", None) is None:
        hass.http = _HTTP(hass)
    entry = _entry(fake)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _cover_calls(fake: FakeOmnarr) -> list[dict]:
    return [call for call in fake.calls if call["api"].startswith("/api/cover/")]


async def _client(aiohttp_client, hass):
    """HTTP client that does not start aiodns. The default resolver leaves a thread behind."""
    return await aiohttp_client(
        hass.http.app,
        connector=TCPConnector(resolver=ThreadedResolver()),
        connector_owner=True,
    )


async def test_valid_token_returns_proxied_image(hass, aiohttp_client) -> None:
    """A browser without Home Assistant's bearer token still gets the JPEG."""
    fake = await FakeOmnarr().start()
    entry = await _setup(hass, fake)
    token = hass.data[DOMAIN][entry.entry_id]["cover_token"]
    reachable = next(
        state
        for state in hass.states.async_all("binary_sensor")
        if state.attributes.get("omnarr_role") == "reachable"
    )
    client = await _client(aiohttp_client, hass)
    try:
        missing = await client.get(f"/api/omnarr/{entry.entry_id}/cover/calibre:42")
        wrong = await client.get(
            f"/api/omnarr/{entry.entry_id}/cover/calibre:42",
            params={"token": "not-the-token"},
        )
        assert not _cover_calls(fake)
        ok = await client.get(
            f"/api/omnarr/{entry.entry_id}/cover/calibre:42",
            params={"token": token},
        )
        body = await ok.read()
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()
    assert missing.status == 403
    assert wrong.status == 403
    assert ok.status == 200
    assert body == b"\xff\xd8\xff\xd9"
    assert ok.headers["Cache-Control"] == "private, max-age=3600"
    assert ok.content_type == "image/jpeg"
    assert [call["api"] for call in _cover_calls(fake)] == ["/api/cover/calibre:42"]
    assert "omnarr_session=" in (_cover_calls(fake)[0]["cookie"] or "")
    assert reachable.attributes["entry_id"] == entry.entry_id
    assert reachable.attributes["cover_token"] == token
    assert reachable.attributes["base_url"] == fake.base
    assert "{key}" in reachable.attributes["artwork_url_template"]


async def test_path_traversal_is_rejected(hass, aiohttp_client) -> None:
    """A token does not authorize any URL except ``{base}/api/cover/{key}``."""
    fake = await FakeOmnarr().start()
    entry = await _setup(hass, fake)
    token = hass.data[DOMAIN][entry.entry_id]["cover_token"]
    client = await _client(aiohttp_client, hass)
    try:
        before = len(fake.calls)
        slash = await client.get(
            f"/api/omnarr/{entry.entry_id}/cover/a/b",
            params={"token": token},
        )
        encoded = await client.get(
            f"/api/omnarr/{entry.entry_id}/cover/%2e%2e%2f%2e%2e",
            params={"token": token},
        )
        unknown = await client.get(f"/api/omnarr/missing/cover/calibre:1?token={token}")
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()
    assert slash.status == 400
    assert encoded.status == 400
    assert unknown.status == 404
    assert not any(call["api"].startswith("/api/cover/") for call in fake.calls[before:])


async def test_cover_401_relogin_once(hass, aiohttp_client) -> None:
    """An expired session cookie logs in once and then returns the image."""
    fake = await FakeOmnarr().start()
    entry = await _setup(hass, fake)
    token = hass.data[DOMAIN][entry.entry_id]["cover_token"]
    fake.session_revoked = True
    client = await _client(aiohttp_client, hass)
    try:
        response = await client.get(
            f"/api/omnarr/{entry.entry_id}/cover/stash:3",
            params={"token": token},
        )
        body = await response.read()
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()
    assert response.status == 200
    assert body == b"\xff\xd8\xff\xd9"
    assert fake.login_calls == 2
    covers = _cover_calls(fake)
    assert covers[-1]["api"] == "/api/cover/stash:3"
    assert "omnarr_session=sess-2" in (covers[-1]["cookie"] or "")


async def test_cover_redirect_is_not_followed(hass, aiohttp_client) -> None:
    """A 302 from Omnarr is not fetched. The proxy stays on the cover URL."""
    fake = await FakeOmnarr().start()
    entry = await _setup(hass, fake)
    token = hass.data[DOMAIN][entry.entry_id]["cover_token"]
    fake.cover_status = 302
    client = await _client(aiohttp_client, hass)
    try:
        response = await client.get(
            f"/api/omnarr/{entry.entry_id}/cover/calibre:1",
            params={"token": token},
            allow_redirects=False,
        )
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()
    assert response.status == 502
    assert [call["api"] for call in _cover_calls(fake)] == ["/api/cover/calibre:1"]
    assert not any(call["path"].endswith("/secret") for call in fake.calls)


async def test_subpath_cover_uses_the_install_prefix(hass, aiohttp_client) -> None:
    """A base URL of /omnarr proxies /omnarr/api/cover/{key}, not the site root."""
    fake = await FakeOmnarr(prefix="/omnarr").start()
    entry = await _setup(hass, fake)
    token = hass.data[DOMAIN][entry.entry_id]["cover_token"]
    client = await _client(aiohttp_client, hass)
    try:
        response = await client.get(
            f"/api/omnarr/{entry.entry_id}/cover/calibre:42",
            params={"token": token},
        )
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()
    assert response.status == 200
    assert [call["path"] for call in _cover_calls(fake)] == ["/omnarr/api/cover/calibre:42"]


async def test_ws_info_exposes_the_proxy_token(hass) -> None:
    """omnarr/info gives the card the base URL and cover token with no extra config."""
    fake = await FakeOmnarr().start()
    fake.requests_body = {
        "requests": [{"id": 1, "title": "Dune", "status": "pending", "cover": "calibre:7"}],
        "pending": 1,
        "screens": [],
    }
    entry = await _setup(hass, fake)
    token = hass.data[DOMAIN][entry.entry_id]["cover_token"]
    assert "omnarr/info" in hass.data[websocket_api.DOMAIN]

    class _Connection:
        def send_result(self, _msg_id, result) -> None:
            self.result = result

        def send_error(self, _msg_id, code, message, **_kwargs) -> None:
            raise AssertionError(f"{code}: {message}")

    connection = _Connection()
    try:
        ws_omnarr_info(hass, connection, {"id": 1, "type": "omnarr/info", "entry_id": entry.entry_id})
        info = connection.result["entries"][0]
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()
    assert info["entry_id"] == entry.entry_id
    assert info["base_url"] == fake.base
    assert info["cover_token"] == token
    assert info["pending"] == 1
    assert info["requests"][0]["artwork_url"] == f"/api/omnarr/{entry.entry_id}/cover/calibre:7?token={token}"
    assert info["artwork_url_template"].endswith(f"/cover/{{key}}?token={token}")

"""Config flow, duplicate detection, and reauthentication."""

from __future__ import annotations

from custom_components.omnarr.const import DOMAIN
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState

from tests.fake_omnarr import FakeOmnarr

USER = {
    "username": "ha-bridge",
    "password": "secret",
    "verify_ssl": True,
    "scan_interval": 3600,
}


async def _start(hass, url: str, **overrides):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "form"
    data = {"base_url": url, **USER, **overrides}
    return await hass.config_entries.flow.async_configure(result["flow_id"], data)


async def test_user_flow_normalizes_subpath(hass) -> None:
    """A trailing slash is stored off, and a subpath is part of the base URL."""
    fake = await FakeOmnarr(prefix="/omnarr").start()
    try:
        result = await _start(hass, fake.base + "/")
        await hass.async_block_till_done()
        assert result["type"] == "create_entry"
        assert result["data"]["base_url"] == fake.base
        assert result["data"]["username"] == "ha-bridge"
        assert result["data"]["verify_ssl"] is True
        assert result["options"]["scan_interval"] == 3600
        assert result["result"].unique_id == fake.base
        assert result["result"].state is ConfigEntryState.LOADED
        assert any(call["path"] == "/omnarr/api/health" for call in fake.calls)
    finally:
        await hass.config_entries.async_unload(result["result"].entry_id)
        await hass.async_block_till_done()
        await fake.stop()


async def test_duplicate_base_url_is_aborted(hass) -> None:
    """The same server with a trailing slash is not added twice and is not logged into again."""
    fake = await FakeOmnarr().start()
    try:
        created = await _start(hass, fake.base)
        await hass.async_block_till_done()
        logins = fake.login_calls
        again = await _start(hass, fake.base + "/")
        assert again["type"] == "abort"
        assert again["reason"] == "already_configured"
        assert fake.login_calls == logins
    finally:
        await hass.config_entries.async_unload(created["result"].entry_id)
        await hass.async_block_till_done()
        await fake.stop()


async def test_cannot_connect(hass) -> None:
    """A closed port is cannot_connect."""
    result = await _start(hass, "http://127.0.0.1:9")
    assert result["type"] == "form"
    assert result["errors"]["base"] == "cannot_connect"


async def test_invalid_auth(hass) -> None:
    """A wrong password is invalid_auth and is not retried."""
    fake = await FakeOmnarr().start()
    try:
        result = await _start(hass, fake.base, password="nope")
        assert result["type"] == "form"
        assert result["errors"]["base"] == "invalid_auth"
        assert fake.login_calls == 1
    finally:
        await fake.stop()


async def test_rate_limited(hass) -> None:
    """HTTP 429 on login is its own error."""
    fake = await FakeOmnarr().start()
    fake.login_status = 429
    try:
        result = await _start(hass, fake.base)
        assert result["type"] == "form"
        assert result["errors"]["base"] == "rate_limited"
        assert fake.login_calls == 1
    finally:
        await fake.stop()


async def test_unknown_login_error(hass) -> None:
    """An unexpected login status is unknown, not a connection failure."""
    fake = await FakeOmnarr().start()
    fake.login_status = 500
    try:
        result = await _start(hass, fake.base)
        assert result["type"] == "form"
        assert result["errors"]["base"] == "unknown"
    finally:
        await fake.stop()


async def test_invalid_url(hass) -> None:
    """A URL without a scheme is unknown and does not raise out of the flow."""
    result = await _start(hass, "not a url")
    assert result["type"] == "form"
    assert result["errors"]["base"] == "unknown"


async def test_reauth_replaces_the_password(hass) -> None:
    """Reauth rejects a bad password, then stores a good one."""
    fake = await FakeOmnarr().start()
    try:
        created = await _start(hass, fake.base)
        await hass.async_block_till_done()
        entry = created["result"]
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id, "unique_id": entry.unique_id},
            data=entry.data,
        )
        assert result["type"] == "form"
        assert result["step_id"] == "reauth_confirm"
        bad = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "ha-bridge", "password": "nope"}
        )
        assert bad["type"] == "form"
        assert bad["errors"]["base"] == "invalid_auth"
        good = await hass.config_entries.flow.async_configure(
            bad["flow_id"], {"username": "ha-bridge", "password": "secret"}
        )
        await hass.async_block_till_done()
        assert good["type"] == "abort"
        assert good["reason"] == "reauth_successful"
        assert entry.data["password"] == "secret"
    finally:
        await hass.config_entries.async_unload(created["result"].entry_id)
        await hass.async_block_till_done()
        await fake.stop()


async def test_options_update_scan_interval(hass) -> None:
    """The scan interval can change without re-entering the password."""
    fake = await FakeOmnarr().start()
    try:
        created = await _start(hass, fake.base)
        await hass.async_block_till_done()
        entry = created["result"]
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] == "form"
        result = await hass.config_entries.options.async_configure(result["flow_id"], {"scan_interval": 120})
        await hass.async_block_till_done()
        assert result["type"] == "create_entry"
        assert entry.options["scan_interval"] == 120
    finally:
        await hass.config_entries.async_unload(created["result"].entry_id)
        await hass.async_block_till_done()
        await fake.stop()

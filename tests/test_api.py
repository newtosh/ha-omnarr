"""Omnarr client: cookies, subpaths, single-flight re-login, and rate limits."""

from __future__ import annotations

import asyncio

import pytest
from custom_components.omnarr.api import (
    CannotConnect,
    OmnarrClient,
    RateLimited,
    normalize_base_url,
)
from homeassistant.exceptions import ConfigEntryAuthFailed

from tests.fake_omnarr import FakeOmnarr


def test_normalize_base_url_strips_slash_and_keeps_subpath() -> None:
    """Root and /omnarr installs both survive normalization."""
    assert normalize_base_url("https://omnarr.example.com/omnarr/") == (
        "https://omnarr.example.com/omnarr"
    )
    assert normalize_base_url("HTTPS://OMNARR.EXAMPLE.COM/omnarr") == (
        "https://omnarr.example.com/omnarr"
    )
    assert normalize_base_url("https://example.test/") == "https://example.test"
    with pytest.raises(ValueError):
        normalize_base_url("not a url")


async def test_health_does_not_login() -> None:
    """Reachability uses the public health route."""
    fake = await FakeOmnarr().start()
    client = OmnarrClient(fake.base, "ha-bridge", "secret")
    try:
        health = await client.health()
    finally:
        await client.async_close()
        await fake.stop()
    assert health["version"] == "1.1.0"
    assert fake.login_calls == 0
    assert fake.calls[0]["api"] == "/api/health"


async def test_session_cookie_is_reused() -> None:
    """One login, then later polls send the same omnarr_session cookie."""
    fake = await FakeOmnarr().start()
    client = OmnarrClient(fake.base, "ha-bridge", "secret")
    try:
        await client.requests()
        await client.activity()
    finally:
        await client.async_close()
        await fake.stop()
    assert fake.login_calls == 1
    authed = [call for call in fake.calls if call["api"] in {"/api/requests", "/api/activity"}]
    assert len(authed) == 2
    assert all("omnarr_session=" in (call["cookie"] or "") for call in authed)
    assert authed[0]["cookie"] == authed[1]["cookie"]


async def test_subpath_cookie_is_scoped_to_the_prefix() -> None:
    """A base URL of /omnarr calls /omnarr/api and keeps the cookie on that path."""
    fake = await FakeOmnarr(prefix="/omnarr").start()
    client = OmnarrClient(fake.base + "/", "ha-bridge", "secret")
    try:
        await client.health()
        await client.requests()
        paths = [path for (_domain, path) in client._session.cookie_jar._cookies]
    finally:
        await client.async_close()
        await fake.stop()
    assert client.base_url.endswith("/omnarr")
    assert {call["path"] for call in fake.calls} == {
        "/omnarr/api/health",
        "/omnarr/api/auth/login",
        "/omnarr/api/requests",
    }
    assert "/omnarr" in paths
    wanted = next(call for call in fake.calls if call["api"] == "/api/requests")
    assert "omnarr_session=" in (wanted["cookie"] or "")


async def test_parallel_401s_login_once() -> None:
    """Expired sessions share one re-login instead of stampeding the rate limit."""
    fake = await FakeOmnarr().start()
    client = OmnarrClient(fake.base, "ha-bridge", "secret")
    try:
        await client.requests()
        fake.session_revoked = True
        fake.hold_login = True
        first = asyncio.create_task(client.requests())
        second = asyncio.create_task(client.activity())
        await asyncio.wait_for(fake.login_started.wait(), timeout=2)
        await asyncio.sleep(0.1)
        assert fake.login_calls == 2
        fake.release_login.set()
        await first
        await second
    finally:
        await client.async_close()
        await fake.stop()
    assert fake.login_calls == 2


async def test_login_rate_limit_is_not_retried() -> None:
    """HTTP 429 on login is raised once and does not hammer the server."""
    fake = await FakeOmnarr().start()
    fake.login_status = 429
    client = OmnarrClient(fake.base, "ha-bridge", "secret")
    try:
        with pytest.raises(RateLimited):
            await client.requests()
    finally:
        await client.async_close()
        await fake.stop()
    assert fake.login_calls == 1
    assert not any(call["api"] == "/api/requests" for call in fake.calls)


async def test_data_rate_limit_is_not_retried() -> None:
    """HTTP 429 on a poll is returned immediately, without another login."""
    fake = await FakeOmnarr().start()
    client = OmnarrClient(fake.base, "ha-bridge", "secret")
    try:
        await client.requests()
        fake.rate_limit_paths.add("/api/requests")
        with pytest.raises(RateLimited):
            await client.requests()
    finally:
        await client.async_close()
        await fake.stop()
    assert fake.login_calls == 1
    assert sum(1 for call in fake.calls if call["api"] == "/api/requests") == 2


async def test_invalid_credentials_raise_auth_failed() -> None:
    """A rejected password becomes ConfigEntryAuthFailed after a single attempt."""
    fake = await FakeOmnarr().start()
    client = OmnarrClient(fake.base, "ha-bridge", "wrong")
    try:
        with pytest.raises(ConfigEntryAuthFailed):
            await client.requests()
    finally:
        await client.async_close()
        await fake.stop()
    assert fake.login_calls == 1


async def test_connection_error() -> None:
    """Nothing listening is a connection error, not an auth error."""
    client = OmnarrClient("http://127.0.0.1:9", "ha-bridge", "secret")
    try:
        with pytest.raises(CannotConnect):
            await client.health()
    finally:
        await client.async_close()

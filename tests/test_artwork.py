"""Artwork URL normalization for search results and coordinator rows."""

from __future__ import annotations

import pytest
from custom_components.omnarr.artwork import (
    cover_request_url,
    resolve_artwork_url,
    token_matches,
)
from custom_components.omnarr.const import DOMAIN, VERSION
from custom_components.omnarr.coordinator import activity_view
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.fake_omnarr import FakeOmnarr

ENTRY = "entry1"
TOKEN = "cover-token"


def test_version_is_bumped_for_the_card_cache() -> None:
    """The frontend cache-bust query uses the integration version."""
    assert VERSION == "0.3.0"


def test_https_poster_passes_through_and_cover_keys_use_the_proxy() -> None:
    """TMDB posters stay put. Omnarr cover paths and bare keys become the proxy."""
    poster = "https://image.tmdb.org/t/p/w500/abc.jpg"
    assert resolve_artwork_url({"poster": poster}, entry_id=ENTRY, token=TOKEN) == poster
    assert (
        resolve_artwork_url({"cover": "api/cover/calibre:42"}, entry_id=ENTRY, token=TOKEN)
        == f"/api/omnarr/{ENTRY}/cover/calibre:42?token={TOKEN}"
    )
    assert (
        resolve_artwork_url({"unit_key": "komga:9"}, entry_id=ENTRY, token=TOKEN)
        == f"/api/omnarr/{ENTRY}/cover/komga:9?token={TOKEN}"
    )
    # A cover key wins over a later external poster.
    both = resolve_artwork_url(
        {"cover": "calibre:7", "poster": poster},
        entry_id=ENTRY,
        token=TOKEN,
    )
    assert both.endswith("/cover/calibre:7?token=cover-token")


def test_unsafe_artwork_references_are_dropped() -> None:
    """Traversal, credentials, plain http, and loopback addresses are not artwork."""
    assert resolve_artwork_url({"cover": "../etc/passwd"}, entry_id=ENTRY, token=TOKEN) is None
    assert resolve_artwork_url({"cover": "api/cover/../../etc/passwd"}, entry_id=ENTRY, token=TOKEN) is None
    assert resolve_artwork_url({"poster": "http://evil.test/x.jpg"}, entry_id=ENTRY, token=TOKEN) is None
    assert (
        resolve_artwork_url({"poster": "https://user:pass@image.tmdb.org/x.jpg"}, entry_id=ENTRY, token=TOKEN)
        is None
    )
    assert resolve_artwork_url({"poster": "https://127.0.0.1/x.jpg"}, entry_id=ENTRY, token=TOKEN) is None
    assert resolve_artwork_url({"thumb": "javascript:alert(1)"}, entry_id=ENTRY, token=TOKEN) is None


def test_cover_request_url_stays_on_the_configured_host() -> None:
    """The proxy target is only ``{base}/api/cover/{key}``, including a subpath install."""
    assert (
        cover_request_url("https://omnarr.example.com/omnarr", "calibre:42")
        == "https://omnarr.example.com/omnarr/api/cover/calibre:42"
    )
    for key in ("../x", "..", "foo/../../etc", "%2e%2e", "http://evil.test", "/etc/passwd", "a/b", ""):
        with pytest.raises(ValueError):
            cover_request_url("https://omnarr.example.com/omnarr", key)


def test_token_compare_rejects_missing_and_wrong_values() -> None:
    """The cover view uses this check for the query token."""
    assert token_matches(TOKEN, TOKEN) is True
    assert token_matches(TOKEN, "cover-tokem") is False
    assert token_matches(TOKEN, None) is False
    assert token_matches(TOKEN, "") is False
    assert token_matches("", TOKEN) is False


def test_activity_rows_keep_a_proxy_artwork_url() -> None:
    """Recent activity keeps the cover key and a ready-to-use artwork URL."""
    _state, attrs = activity_view(
        {"sonarr": {"records": [{"title": "Dune", "status": "downloading", "cover": "sonarr:8", "work_id": "w8"}]}},
        entry_id=ENTRY,
        token=TOKEN,
    )
    item = attrs["items"][0]
    assert item["cover"] == "sonarr:8"
    assert item["work_id"] == "w8"
    assert item["artwork_url"] == f"/api/omnarr/{ENTRY}/cover/sonarr:8?token={TOKEN}"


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


async def test_search_response_includes_artwork_url(hass) -> None:
    """omnarr.search normalizes cover keys and passes through https posters."""
    fake = await FakeOmnarr().start()
    fake.search_body = {
        "total": 2,
        "offset": 0,
        "items": [
            {"id": "w1", "kind": "book", "title": "Dune", "cover": "calibre:7", "authors": ["Herbert"]},
            {"id": "w2", "kind": "movie", "title": "Arrival", "poster": "https://image.tmdb.org/t/p/w500/arr.jpg"},
        ],
        "facets": {},
    }
    fake.activity_body = {"books": [{"title": "Dune", "cover": "calibre:7", "work_id": "w1"}]}
    entry = _entry(fake)
    entry.add_to_hass(hass)
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        response = await hass.services.async_call(
            DOMAIN,
            "search",
            {"query": "Dune"},
            blocking=True,
            return_response=True,
        )
        token = hass.data[DOMAIN][entry.entry_id]["cover_token"]
        activity = hass.data[DOMAIN][entry.entry_id]["coordinator"].data["activity"]
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()
    assert response["items"][0]["cover"] == "calibre:7"
    assert response["items"][0]["artwork_url"] == f"/api/omnarr/{entry.entry_id}/cover/calibre:7?token={token}"
    assert response["items"][1]["artwork_url"] == "https://image.tmdb.org/t/p/w500/arr.jpg"
    assert response["items"][0]["title"] == "Dune"
    assert activity["books"][0]["artwork_url"] == f"/api/omnarr/{entry.entry_id}/cover/calibre:7?token={token}"

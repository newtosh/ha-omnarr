"""omnarr.search and omnarr.request."""

from __future__ import annotations

import pytest
from custom_components.omnarr.const import DOMAIN
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.fake_omnarr import FakeOmnarr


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
    entry = _entry(fake)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_search_returns_upstream_results(hass) -> None:
    """Search forwards q and the Omnarr filters and returns the JSON body."""
    fake = await FakeOmnarr().start()
    fake.search_body = {
        "total": 1,
        "offset": 0,
        "items": [{"id": "w1", "kind": "book", "title": "Dune", "authors": ["Herbert"]}],
        "facets": {},
    }
    entry = await _setup(hass, fake)
    try:
        response = await hass.services.async_call(
            DOMAIN,
            "search",
            {"query": "Dune", "kind": "book", "limit": 5, "author": "Herbert"},
            blocking=True,
            return_response=True,
        )
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()
    assert response["items"][0]["title"] == "Dune"
    search = next(call for call in fake.calls if call["api"] == "/api/search")
    assert search["query"]["q"] == "Dune"
    assert search["query"]["kind"] == "book"
    assert search["query"]["limit"] == "5"
    assert search["query"]["author"] == "Herbert"


async def test_search_recent_sort_omits_an_empty_query(hass) -> None:
    """Recently added is an empty query sorted by added, descending."""
    fake = await FakeOmnarr().start()
    fake.search_body = {"total": 0, "offset": 0, "items": [], "facets": {}}
    entry = await _setup(hass, fake)
    try:
        response = await hass.services.async_call(
            DOMAIN,
            "search",
            {"query": "", "sort": "added", "order": "desc", "limit": 12, "kind": "show"},
            blocking=True,
            return_response=True,
        )
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()
    assert response["items"] == []
    search = next(call for call in fake.calls if call["api"] == "/api/search")
    assert "q" not in search["query"]
    assert search["query"]["sort"] == "added"
    assert search["query"]["order"] == "desc"
    assert search["query"]["limit"] == "12"
    assert search["query"]["kind"] == "show"


async def test_request_hits_each_upstream_route_and_refreshes(hass) -> None:
    """Screen, game, book, and wanted requests use the Omnarr 1.1.0 paths."""
    fake = await FakeOmnarr().start()
    entry = await _setup(hass, fake)
    polls_before = sum(1 for call in fake.calls if call["api"] == "/api/requests")
    try:
        screen = await hass.services.async_call(
            DOMAIN,
            "request",
            {"request_type": "screen", "kind": "show", "tmdb": 550, "title": "Fight Club"},
            blocking=True,
            return_response=True,
        )
        game = await hass.services.async_call(
            DOMAIN,
            "request",
            {"request_type": "game", "game": "Outer Wilds", "platform": "PC"},
            blocking=True,
            return_response=True,
        )
        book = await hass.services.async_call(
            DOMAIN,
            "request",
            {
                "request_type": "book",
                "title": "Dune",
                "release": {"source": "shelfmark", "source_id": "abc", "title": "Dune"},
            },
            blocking=True,
            return_response=True,
        )
        wanted = await hass.services.async_call(
            DOMAIN,
            "request",
            {"request_type": "wanted", "title": "Neuromancer", "author": "Gibson", "format": "ebook"},
            blocking=True,
            return_response=True,
        )
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()

    posts = [call for call in fake.calls if call["method"] == "POST" and call["api"] != "/api/auth/login"]
    by_path = {call["api"]: call["json"] for call in posts}
    assert by_path["/api/request/screen"] == {"kind": "tv", "tmdb": "550", "title": "Fight Club"}
    assert by_path["/api/request/game"] == {"game": "Outer Wilds", "platform": "PC"}
    assert by_path["/api/request/book/download"]["release"] == {
        "source": "shelfmark",
        "source_id": "abc",
        "title": "Dune",
    }
    assert by_path["/api/wanted"] == {"format": "ebook", "title": "Neuromancer", "author": "Gibson"}
    assert screen["ok"] is True
    assert game["ok"] is True
    assert book["ok"] is True
    assert wanted["ok"] is True
    polls_after = sum(1 for call in fake.calls if call["api"] == "/api/requests" and call["method"] == "GET")
    # Home Assistant coalesces coordinator refreshes, so several requests share one poll.
    assert polls_after >= polls_before + 1


async def test_request_rejects_a_screen_without_tmdb(hass) -> None:
    """The service checks the same fields Omnarr would reject with HTTP 400."""
    fake = await FakeOmnarr().start()
    entry = await _setup(hass, fake)
    try:
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN,
                "request",
                {"request_type": "screen", "kind": "movie", "title": "Dune"},
                blocking=True,
                return_response=True,
            )
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()
    assert not any(call["api"] == "/api/request/screen" for call in fake.calls)


async def test_entry_id_selects_one_server(hass) -> None:
    """With two servers, search without entry_id is rejected and entry_id picks one."""
    first = await FakeOmnarr().start()
    second = await FakeOmnarr().start()
    entry_one = await _setup(hass, first)
    entry_two = await _setup(hass, second)
    second.search_body = {"total": 1, "offset": 0, "items": [{"title": "from-two"}], "facets": {}}
    try:
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN,
                "search",
                {"query": "Dune"},
                blocking=True,
                return_response=True,
            )
        response = await hass.services.async_call(
            DOMAIN,
            "search",
            {"query": "Dune", "entry_id": entry_two.entry_id},
            blocking=True,
            return_response=True,
        )
    finally:
        await hass.config_entries.async_unload(entry_one.entry_id)
        await hass.config_entries.async_unload(entry_two.entry_id)
        await hass.async_block_till_done()
        await first.stop()
        await second.stop()
    assert response["items"][0]["title"] == "from-two"
    assert not any(call["api"] == "/api/search" for call in first.calls)
    assert any(call["api"] == "/api/search" for call in second.calls)

"""Coordinator data and the entities built from it."""

from __future__ import annotations

from custom_components.omnarr.const import DOMAIN
from custom_components.omnarr.coordinator import activity_view
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.fake_omnarr import FakeOmnarr


def test_activity_state_is_capped_at_255_characters() -> None:
    """Home Assistant rejects sensor states longer than 255 characters."""
    state, attrs = activity_view({"sonarr": {"records": [{"title": "A" * 400, "status": "downloading"}]}})
    assert len(state) == 255
    assert state.startswith("1: ")
    assert len(attrs["items"][0]["title"]) == 200

    empty, empty_attrs = activity_view({})
    assert empty == "0"
    assert empty_attrs == {"items": []}


def _entry(fake: FakeOmnarr, **data) -> MockConfigEntry:
    payload = {
        "base_url": fake.base,
        "username": "ha-bridge",
        "password": "secret",
        "verify_ssl": True,
    }
    payload.update(data)
    return MockConfigEntry(
        domain=DOMAIN,
        title="Omnarr",
        data=payload,
        options={"scan_interval": 3600},
        unique_id=payload["base_url"],
    )


def _entity(hass, entry: MockConfigEntry, platform: str, suffix: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{suffix}")
    assert entity_id
    return entity_id


async def test_entities_expose_health_requests_wanted_and_activity(hass) -> None:
    """Each polled route shows up on the config-entry device."""
    fake = await FakeOmnarr().start()
    fake.requests_body = {
        "requests": [
            {"id": 1, "kind": "screen", "title": "Dune", "status": "pending", "by": "ada", "created": 1, "note": None},
        ],
        "pending": 1,
        "screens": [{"kind": "movie", "title": "Dune", "status": "wanted", "work_id": "w1", "partial": False}],
    }
    fake.wanted_body = {
        "items": [
            {
                "id": 4,
                "title": "Neuromancer",
                "author": "Gibson",
                "format": "ebook",
                "status": "searching",
                "work_id": "b1",
            }
        ],
        "retry_days": 7,
    }
    fake.activity_body = {
        "sonarr": {"records": [{"title": "The Expanse S01E01", "status": "downloading"}]},
        "wanted_books": [{"title": "Neuromancer", "status": "searching"}],
    }
    entry = _entry(fake)
    entry.add_to_hass(hass)
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        reachable = hass.states.get(_entity(hass, entry, "binary_sensor", "reachable"))
        version = hass.states.get(_entity(hass, entry, "sensor", "version"))
        pending = hass.states.get(_entity(hass, entry, "sensor", "pending_requests"))
        wanted = hass.states.get(_entity(hass, entry, "sensor", "wanted"))
        activity = hass.states.get(_entity(hass, entry, "sensor", "activity"))

        assert reachable.state == "on"
        assert version.state == "1.1.0"
        assert pending.state == "1"
        assert pending.attributes["requests"][0]["title"] == "Dune"
        assert pending.attributes["screens"][0]["work_id"] == "w1"
        assert wanted.state == "1"
        assert wanted.attributes["items"][0]["title"] == "Neuromancer"
        assert wanted.attributes["retry_days"] == 7
        assert activity.state == "2: The Expanse S01E01"
        assert len(activity.state) <= 255
        assert [item["title"] for item in activity.attributes["items"]] == ["The Expanse S01E01", "Neuromancer"]
        assert fake.login_calls == 1
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()


async def test_auth_failure_keeps_reachability(hass) -> None:
    """A bad password still reports the server up and starts reauth."""
    fake = await FakeOmnarr().start()
    fake.login_status = 401
    entry = _entry(fake)
    entry.add_to_hass(hass)
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        reachable = hass.states.get(_entity(hass, entry, "binary_sensor", "reachable"))
        version = hass.states.get(_entity(hass, entry, "sensor", "version"))
        pending = hass.states.get(_entity(hass, entry, "sensor", "pending_requests"))
        assert reachable.state == "on"
        assert version.state == "1.1.0"
        assert pending.state == "unavailable"
        flows = hass.config_entries.flow.async_progress()
        assert any(flow["context"]["source"] == "reauth" for flow in flows)
        assert fake.login_calls == 1
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()


async def test_unreachable_host_reports_off(hass) -> None:
    """A failed health check leaves the connectivity sensor off once an entry exists.

    Setup itself retries later; this covers a poll that previously succeeded.
    """
    fake = await FakeOmnarr().start()
    entry = _entry(fake)
    entry.add_to_hass(hass)
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await fake.stop()
        coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
        await coordinator.async_refresh()
        reachable = hass.states.get(_entity(hass, entry, "binary_sensor", "reachable"))
        assert reachable.state == "off"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

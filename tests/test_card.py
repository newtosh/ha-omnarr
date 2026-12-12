"""The bundled Lovelace card calls the integration services and confirms first."""

from pathlib import Path


def test_search_card_confirms_before_requesting() -> None:
    """The card searches through omnarr.search and only then confirms a request."""
    text = Path("custom_components/omnarr/www/omnarr-search-card.js").read_text()
    assert "omnarr-search-card" in text
    assert "call_service" in text
    assert "Confirm request" in text
    assert "request_type" in text
    assert "return_response: true" in text
    assert "Open in Omnarr" in text
    assert "artwork_url" in text
    assert "#work=" in text
    assert "#q=" in text
    assert "#kind=movie" in text
    assert "omnarr/info" in text
    assert 'data-tab="recent"' in text
    assert 'data-tab="requests"' in text
    assert "show_header" in text
    assert "show_links" in text
    assert "Open Omnarr" in text
    assert "↗" in text
    assert "#kind=show" in text
    assert "a.ext" in text


def test_recent_card_is_a_poster_grid_on_the_same_script() -> None:
    """Recently added is a second card in the existing search-card bundle."""
    text = Path("custom_components/omnarr/www/omnarr-search-card.js").read_text()
    assert 'customElements.define("omnarr-recent-card"' in text
    assert 'type: "omnarr-recent-card"' in text
    assert 'query: ""' in text
    assert 'sort: "added"' in text
    assert 'order: "desc"' in text
    assert "dedupeWorks" in text
    assert "work_id" in text
    assert "aspect-ratio: 2 / 3" in text
    assert "object-fit: cover" in text
    assert 'aria-label="Refresh"' in text
    assert "Nothing added recently." in text
    assert "Omnarr is offline." in text
    assert "default_kind" in text
    assert "show_tabs" in text

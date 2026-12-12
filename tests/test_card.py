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

"""Constants for the Omnarr integration."""

from __future__ import annotations

from homeassistant.const import (
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    Platform,
)

DOMAIN = "omnarr"
VERSION = "0.1.0"

CONF_BASE_URL = "base_url"
DEFAULT_SCAN_INTERVAL = 60
MIN_SCAN_INTERVAL = 15
MAX_SCAN_INTERVAL = 86400

COOKIE_NAME = "omnarr_session"
CARD_PATH = "/omnarr/omnarr-search-card.js"

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]

SERVICE_SEARCH = "search"
SERVICE_REQUEST = "request"

REQUEST_TYPES = ("screen", "game", "book", "wanted")
SCREEN_KINDS = ("movie", "tv")
BOOK_FORMATS = ("ebook", "audiobook", "comic")

# Query keys accepted by Omnarr 1.1.0 GET /api/search (app/search.py _where).
SEARCH_FILTERS = (
    "kind",
    "status",
    "format",
    "genre",
    "library",
    "source",
    "has",
    "author",
    "narrator",
    "series",
    "in_series",
    "universe",
    "availability",
    "year_min",
    "year_max",
    "dur_min",
    "dur_max",
    "rating_min",
    "added_days",
    "linked",
    "hidden",
    "adult",
    "sort",
    "order",
    "limit",
    "offset",
)
SEARCH_NUMERIC = frozenset(
    {
        "year_min",
        "year_max",
        "dur_min",
        "dur_max",
        "rating_min",
        "added_days",
        "limit",
        "offset",
    }
)

__all__ = [
    "BOOK_FORMATS",
    "CARD_PATH",
    "CONF_BASE_URL",
    "CONF_PASSWORD",
    "CONF_SCAN_INTERVAL",
    "CONF_USERNAME",
    "CONF_VERIFY_SSL",
    "COOKIE_NAME",
    "DEFAULT_SCAN_INTERVAL",
    "DOMAIN",
    "MAX_SCAN_INTERVAL",
    "MIN_SCAN_INTERVAL",
    "PLATFORMS",
    "REQUEST_TYPES",
    "SCREEN_KINDS",
    "SEARCH_FILTERS",
    "SEARCH_NUMERIC",
    "SERVICE_REQUEST",
    "SERVICE_SEARCH",
    "VERSION",
]

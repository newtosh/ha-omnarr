# Omnarr for Home Assistant

> **Unofficial community integration** — not affiliated with or endorsed by [tamengual/omnarr](https://github.com/tamengual/omnarr).

Custom integration that signs in to [Omnarr 1.1.0](https://github.com/tamengual/omnarr) with the `omnarr_session` cookie and exposes the library to Home Assistant. Omnarr 1.1.0 has no API key. Login is `POST {base}/api/auth/login`, which sets a 90-day httponly cookie scoped to the install path (`/` or `/omnarr/`).

Example base URL: `https://omnarr.example.com/omnarr`

## Install with HACS

1. In HACS, open **Integrations**.
2. Open the menu and choose **Custom repositories**.
3. Add `https://github.com/newtosh/ha-omnarr` as category **Integration**.
4. Download **Omnarr for Home Assistant** and restart Home Assistant.

The repository layout HACS expects is `custom_components/omnarr` plus `hacs.json` at the root.

## ha-bridge user

Create a dedicated Omnarr account for Home Assistant, for example `ha-bridge`.

- Give it **can_request** if requests should start immediately.
- **can_ask** without **can_request** still works: Omnarr queues the request and returns `{"ok": true, "queued": true, ...}` until an admin approves it.
- Failed logins are limited to **8 every 5 minutes**. A wrong password in the config flow is not retried in a loop. Wait 5 minutes before trying again.

The password is stored in the config entry, the same way other Home Assistant integrations store passwords. Keep the account limited to requesting media.

## Configuration

Settings → Devices & services → Add integration → **Omnarr for Home Assistant**.

| Field | Required | Meaning |
| --- | --- | --- |
| URL | yes | Omnarr base URL. A trailing slash is removed. A subpath such as `/omnarr` is kept, and every API call is `{base}/api/...`. |
| Username | yes | The ha-bridge user. |
| Password | yes | That user's password. |
| Verify SSL certificate | yes, default on | Turn off only when Home Assistant cannot verify the certificate. |
| Scan interval | yes, default 60 seconds | How often to poll. Minimum 15 seconds, maximum 24 hours. Change it later under **Configure** without re-entering the password. |

Setup checks `GET /api/health` (no login) and then `POST /api/auth/login`.

| Error | When |
| --- | --- |
| Cannot connect | The host does not answer, or `/api/health` is not healthy. |
| Invalid username or password | Login returned HTTP 401. |
| Too many login attempts | Login returned HTTP 429. |
| Unexpected error | Anything else. |

The same base URL cannot be added twice. `https://host/omnarr` and `https://host/omnarr/` are the same server. If the saved password later fails, Home Assistant starts a reauthentication flow; reachability stays available while that happens.

## Entities

One device per config entry.

| Entity | Source | State |
| --- | --- | --- |
| Reachable | `GET /api/health` | On when the health check answered. This call is unauthenticated, so the sensor stays on when the password is rejected and turns off when the host cannot be reached. Device class: connectivity. |
| Version | `GET /api/health` | Omnarr version string. |
| Pending requests | `GET /api/requests` | The `pending` count. Attributes include the request rows and screen rows. |
| Wanted | `GET /api/wanted` | Number of wanted items. Attributes include title, author, format, and status. |
| Recent activity | `GET /api/activity` | A short summary, at most 255 characters: `{count}: {latest title}`. Attributes include the recent rows (queues, requests, wanted books, and similar). |

## Services

`omnarr.search` always returns a response. It calls `GET /api/search`. `query` is sent as `q`. Optional filters match Omnarr's search parameters (`kind`, `format`, `genre`, `author`, `limit`, and the rest of the library filters). Pass `entry_id` when more than one Omnarr is configured.

```yaml
service: omnarr.search
data:
  query: Dune
  kind: book
  limit: 20
```

`omnarr.request` submits one confirmed request and then refreshes the coordinator. The response is Omnarr's JSON (optional for callers that do not need it).

| `request_type` | Omnarr route | Required fields |
| --- | --- | --- |
| `screen` | `POST /api/request/screen` | `kind` (`movie` or `tv`; `show` is sent as `tv`) and numeric `tmdb`. Optional `title`. |
| `game` | `POST /api/request/game` | `game` and `platform`. |
| `book` | `POST /api/request/book/download` | `release` object with `source` and `source_id`. |
| `wanted` | `POST /api/wanted` | `format` (`ebook`, `audiobook`, or `comic`) and either `work` or `title`. Optional `author`, `provider`, `book_id`. |

```yaml
service: omnarr.request
data:
  request_type: screen
  kind: movie
  tmdb: "550"
  title: Fight Club
```

## Artwork

Omnarr serves 480px JPEG thumbnails at `{base}/api/cover/{key}` (the key looks like `calibre:42`). That route needs the `omnarr_session` cookie, which a Lovelace `<img>` does not send.

Home Assistant proxies it at `/api/omnarr/{entry_id}/cover/{key}?token=...`. The view is unauthenticated, because image tags cannot send a bearer token, and the per-entry token is checked in constant time. A missing or wrong token is HTTP 403. The proxy only requests `{base}/api/cover/{key}` on the config entry's server: path traversal and any other host are rejected, and redirects are not followed. Responses use `Cache-Control: private, max-age=3600`.

`omnarr.search`, the pending, wanted, and activity attributes, and the `omnarr/info` websocket command add `artwork_url` when Omnarr returns `cover`, `poster`, `thumb`, `unit_key`, or `cover_key`. An `api/cover/...` path becomes the proxy URL. A normal `https://` poster (for example a TMDB image) is left as-is. The reachable entity also exposes `base_url`, `entry_id`, `cover_token`, and `artwork_url_template` so the card does not need extra configuration.

## Media tab cards

The integration serves `omnarr-search-card.js` at `/omnarr/omnarr-search-card.js?v=0.3.0` and registers it with the frontend, so a normal Home Assistant install does not need a separate dashboard resource. That file defines both cards.

If a card does not appear in the picker, add a dashboard resource manually:

- URL: `/omnarr/omnarr-search-card.js`
- Type: JavaScript module

### Search

```yaml
type: custom:omnarr-search-card
show_header: true   # default. false hides the title, Online pill, and Pending / Wanted counters
show_links: false   # default. true also lists Movies, TV, Books, and Comics
# entry_id: abc123  # only when more than one Omnarr is configured
```

`show_header` defaults to true. Set it to false when the dashboard heading already shows Online, Pending, and Wanted.

`show_links` defaults to false (`compact` is the same). The card then shows one text link, **Open Omnarr ↗**, at the top right of the header. With the header hidden, that link sits on the right of the Search / Recent / Requests tabs. `show_links: true` adds **Movies** (`#kind=movie`), **TV** (`#kind=show`), **Books** (`#kind=book`), and **Comics** (`#kind=comic`), each with ↗.

Tabs are **Search**, **Recent** (activity), and **Requests** (pending requests and wanted items).

Each hit is a poster row. The image is `artwork_url` (lazy-loaded, with an icon when there is no cover). The title, author or year, and kind, format, source, and status are on the row. **Open in Omnarr** uses `#work={id}` when the item has a work id, otherwise `#q=` plus the title, so the tap lands in Omnarr's own UI.

Search calls `omnarr.search`. **Request** opens a confirmation step (TMDB id, platform, or book format). Nothing is submitted until **Confirm request**, which calls `omnarr.request`.

### Recently added

```yaml
type: custom:omnarr-recent-card
# title: Recently added
default_kind: all   # all, movie, tv, book, or comic. tv searches kind show
limit: 12
# columns: 4        # omit for 2 columns on a narrow card and 4 on a wide one
show_tabs: true
# entry_id: abc123
```

The card calls `omnarr.search` with an empty `query`, `sort: added`, and `order: desc`. Tabs are **All**, **Movies**, **TV**, **Books**, and **Comics**. The same work is shown once (`work_id`, or the same title, kind, and year). Posters are 2:3, use the proxied `artwork_url`, and show a placeholder when a work has no cover. The caption is the title plus year, author, and kind. A poster opens that work in Omnarr (`#work=`, or `#q=` plus the title) in a new tab. **Refresh** loads the shelf again. The card also shows loading, empty, and offline states.

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest
```

GitHub Actions runs the same ruff check and pytest suite on Python 3.12, checks the card JavaScript with `node --check`, and validates the integration with hassfest and HACS.

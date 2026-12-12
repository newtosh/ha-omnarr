# Omnarr for Home Assistant

Custom integration that signs in to [Omnarr 1.1.0](https://github.com/tamengual/omnarr) with the `omnarr_session` cookie and exposes the library to Home Assistant. Omnarr 1.1.0 has no API key. Login is `POST {base}/api/auth/login`, which sets a 90-day httponly cookie scoped to the install path (`/` or `/omnarr/`).

Example base URL: `https://omnarr.example.com/omnarr`

## Install with HACS

1. In HACS, open **Integrations**.
2. Open the menu and choose **Custom repositories**.
3. Add `https://github.com/newtosh/ha-omnarr` as category **Integration**.
4. Download **Omnarr** and restart Home Assistant.

The repository layout HACS expects is `custom_components/omnarr` plus `hacs.json` at the root.

## ha-bridge user

Create a dedicated Omnarr account for Home Assistant, for example `ha-bridge`.

- Give it **can_request** if requests should start immediately.
- **can_ask** without **can_request** still works: Omnarr queues the request and returns `{"ok": true, "queued": true, ...}` until an admin approves it.
- Failed logins are limited to **8 every 5 minutes**. A wrong password in the config flow is not retried in a loop. Wait 5 minutes before trying again.

The password is stored in the config entry, the same way other Home Assistant integrations store passwords. Keep the account limited to requesting media.

## Configuration

Settings → Devices & services → Add integration → **Omnarr**.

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

## Media tab card

The integration serves `omnarr-search-card.js` at `/omnarr/omnarr-search-card.js` and registers it with the frontend, so a normal Home Assistant install does not need a separate dashboard resource.

If the card does not appear in the picker, add a dashboard resource manually:

- URL: `/omnarr/omnarr-search-card.js`
- Type: JavaScript module

Add it to the view you use as the Media tab:

```yaml
type: custom:omnarr-search-card
# entry_id: abc123   # only when more than one Omnarr is configured
```

Search calls `omnarr.search`. **Request** opens a confirmation step (TMDB id, platform, or book format). Nothing is submitted until **Confirm request**, which calls `omnarr.request`.

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest
```

GitHub Actions runs the same ruff check and pytest suite on Python 3.12.

// Omnarr search card. Loaded by the integration at /omnarr/omnarr-search-card.js.
class OmnarrSearchCard extends HTMLElement {
  static getStubConfig() {
    return {};
  }

  setConfig(config) {
    this._config = config || {};
    if (this._hass) {
      this._ensure();
    }
  }

  set hass(hass) {
    this._hass = hass;
    this._ensure();
    if (this._built && !this._infoRequested) {
      this._infoRequested = true;
      this._loadInfo();
    }
    this._paintChrome();
    this._paintActiveList();
  }

  getCardSize() {
    return 6;
  }

  _ensure() {
    if (this._built || !this._hass) {
      return;
    }
    this._built = true;
    this._tab = "search";
    this._items = [];
    this._pending = null;
    this._status = "";
    this._error = "";
    this._busy = false;
    this._wsInfo = null;
    this._listSig = "";
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { padding: 12px 12px 16px; }
        h2 { margin: 0; font-size: 1.15rem; font-weight: 600; }
        .top, .counts, .actions, form, .confirm { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
        .top { justify-content: space-between; }
        .brand { display: flex; gap: 8px; align-items: center; min-width: 0; }
        .pill {
          font-size: 0.75rem;
          line-height: 1.4;
          border-radius: 999px;
          padding: 2px 8px;
          color: var(--text-primary-color, #fff);
        }
        .pill.on { background: var(--success-color, #2e7d32); }
        .pill.off { background: var(--error-color, #c62828); }
        .pill.warn { background: var(--warning-color, #ef6c00); }
        .counts { color: var(--secondary-text-color); font-size: 0.85rem; }
        .counts button {
          background: transparent;
          color: inherit;
          border: 0;
          padding: 4px 0;
          cursor: pointer;
        }
        .counts b { color: var(--primary-text-color); font-weight: 600; }
        .jumps, .tabs { display: flex; gap: 6px; }
        .jumps { overflow-x: auto; margin: 10px 0; -webkit-overflow-scrolling: touch; }
        .jumps a, .badges span { white-space: nowrap; }
        .jumps a, a.ghost, button.ghost {
          text-decoration: none;
          color: var(--primary-text-color);
          background: transparent;
          border: 1px solid var(--divider-color, #ccc);
          border-radius: 999px;
          padding: 6px 10px;
          font: inherit;
          font-size: 0.85rem;
        }
        .tabs { margin: 4px 0 12px; border-bottom: 1px solid var(--divider-color, #e0e0e0); }
        .tabs button {
          flex: 1;
          background: transparent;
          color: var(--primary-text-color);
          border: 0;
          border-bottom: 2px solid transparent;
          border-radius: 0;
          padding: 8px 4px;
          cursor: pointer;
        }
        .tabs button[aria-selected="true"] {
          color: var(--primary-color);
          border-bottom-color: var(--primary-color);
          font-weight: 600;
        }
        form input, form select, .confirm input, .confirm select, button.primary {
          font: inherit;
          border-radius: 8px;
          padding: 8px;
        }
        form input, form select, .confirm input, .confirm select {
          color: var(--primary-text-color);
          background: var(--card-background-color, transparent);
          border: 1px solid var(--divider-color, #ccc);
        }
        input[type="search"] { flex: 1 1 140px; min-width: 0; }
        button.primary {
          background: var(--primary-color);
          color: var(--text-primary-color, #fff);
          border: 0;
          cursor: pointer;
        }
        button:disabled { opacity: 0.6; cursor: default; }
        .grid { display: grid; grid-template-columns: 1fr; gap: 4px; }
        .media {
          display: flex;
          gap: 10px;
          align-items: flex-start;
          min-width: 0;
          padding: 8px 0;
          border-top: 1px solid var(--divider-color, #e0e0e0);
        }
        .poster {
          width: 72px;
          aspect-ratio: 2 / 3;
          flex: 0 0 auto;
          border-radius: 8px;
          overflow: hidden;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.12));
          color: var(--secondary-text-color);
          display: block;
        }
        .poster img, .poster svg { width: 100%; height: 100%; object-fit: cover; display: block; }
        .body { min-width: 0; flex: 1; }
        .title {
          color: var(--primary-text-color);
          font-weight: 600;
          text-decoration: none;
          overflow-wrap: anywhere;
        }
        .sub, .group-label, .message { color: var(--secondary-text-color); font-size: 0.85rem; }
        .badges { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
        .badges span {
          font-size: 0.72rem;
          padding: 1px 6px;
          border-radius: 999px;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.12));
        }
        .actions { margin-top: 8px; }
        .confirm {
          margin-top: 12px;
          padding: 12px;
          border: 1px solid var(--divider-color, #ccc);
          border-radius: 8px;
        }
        .message { margin: 8px 0 0; }
        .error { color: var(--error-color, #db4437); }
        .group-label { margin: 12px 0 0; font-weight: 600; }
        @media (min-width: 720px) {
          .poster { width: 96px; }
          .grid { grid-template-columns: 1fr 1fr; gap: 8px 16px; }
        }
      </style>
      <ha-card>
        <div class="top">
          <div class="brand">
            <h2>Omnarr</h2>
            <span class="pill" hidden></span>
          </div>
          <div class="counts">
            <button type="button" data-jump="requests">Pending <b class="pending">–</b></button>
            <button type="button" data-jump="requests">Wanted <b class="wanted">–</b></button>
          </div>
        </div>
        <nav class="jumps"></nav>
        <div class="tabs" role="tablist">
          <button type="button" role="tab" data-tab="search" aria-selected="true">Search</button>
          <button type="button" role="tab" data-tab="recent" aria-selected="false">Recent</button>
          <button type="button" role="tab" data-tab="requests" aria-selected="false">Requests</button>
        </div>
        <section data-panel="search">
          <form>
            <input type="search" name="query" aria-label="Search Omnarr" placeholder="Search" />
            <select name="kind" aria-label="Media type">
              <option value="">Any type</option>
              <option value="movie">Movie</option>
              <option value="show">TV</option>
              <option value="book">Book</option>
              <option value="comic">Comic</option>
              <option value="game">Game</option>
            </select>
            <button class="primary" type="submit">Search</button>
          </form>
          <div class="results"></div>
          <div class="confirm" hidden></div>
        </section>
        <section data-panel="recent" hidden></section>
        <section data-panel="requests" hidden></section>
        <p class="message"></p>
      </ha-card>
    `;
    this._form = this.shadowRoot.querySelector("form");
    this._results = this.shadowRoot.querySelector(".results");
    this._confirm = this.shadowRoot.querySelector(".confirm");
    this._message = this.shadowRoot.querySelector(".message");
    this._pill = this.shadowRoot.querySelector(".pill");
    this._jumps = this.shadowRoot.querySelector(".jumps");
    this._pendingCount = this.shadowRoot.querySelector(".pending");
    this._wantedCount = this.shadowRoot.querySelector(".wanted");
    this._panels = {
      search: this.shadowRoot.querySelector('[data-panel="search"]'),
      recent: this.shadowRoot.querySelector('[data-panel="recent"]'),
      requests: this.shadowRoot.querySelector('[data-panel="requests"]'),
    };
    this._form.addEventListener("submit", (event) => {
      event.preventDefault();
      this._search();
    });
    this.shadowRoot.querySelectorAll("[data-tab]").forEach((button) => {
      button.addEventListener("click", () => this._selectTab(button.dataset.tab));
    });
    this.shadowRoot.querySelectorAll("[data-jump]").forEach((button) => {
      button.addEventListener("click", () => this._selectTab(button.dataset.jump));
    });
    this._paintChrome();
  }

  async _loadInfo() {
    const data = {};
    if (this._config && this._config.entry_id) {
      data.entry_id = this._config.entry_id;
    }
    try {
      this._wsInfo = await this._hass.callWS({ type: "omnarr/info", ...data });
    } catch (_err) {
      this._wsInfo = null;
    }
    this._paintChrome();
    this._paintActiveList();
  }

  _snapshot() {
    return this._fromStates() || this._fromWs();
  }

  _fromStates() {
    const hass = this._hass;
    if (!hass || !hass.states) {
      return null;
    }
    const wanted = this._config && this._config.entry_id;
    const all = Object.values(hass.states);
    const role = (name) =>
      all.filter(
        (state) =>
          state.attributes &&
          state.attributes.omnarr_role === name &&
          (!wanted || state.attributes.entry_id === wanted)
      );
    const reach = role("reachable");
    if (!wanted && reach.length > 1) {
      return { ambiguous: true };
    }
    if (reach.length !== 1) {
      return null;
    }
    const attrs = reach[0].attributes;
    const entryId = attrs.entry_id;
    const same = (name) =>
      all.find(
        (state) => state.attributes && state.attributes.omnarr_role === name && state.attributes.entry_id === entryId
      );
    const pending = same("pending_requests");
    const wantedState = same("wanted");
    const activity = same("activity");
    return {
      baseUrl: safeBase(attrs.base_url),
      online: reach[0].state === "on",
      authOk: attrs.auth_ok !== false,
      pending: countOf(pending),
      wanted: countOf(wantedState),
      requests: listOf(pending, "requests"),
      screens: listOf(pending, "screens"),
      wantedItems: listOf(wantedState, "items"),
      activity: listOf(activity, "items"),
    };
  }

  _fromWs() {
    const body = this._wsInfo;
    if (!body || !Array.isArray(body.entries)) {
      return null;
    }
    const wanted = this._config && this._config.entry_id;
    let entries = body.entries;
    if (wanted) {
      entries = entries.filter((entry) => entry.entry_id === wanted);
    }
    if (!wanted && entries.length > 1) {
      return { ambiguous: true };
    }
    if (entries.length !== 1) {
      return null;
    }
    const entry = entries[0];
    return {
      baseUrl: safeBase(entry.base_url),
      online: !!entry.reachable,
      authOk: entry.auth_ok !== false,
      pending: entry.pending,
      wanted: entry.wanted,
      requests: entry.requests || [],
      screens: entry.screens || [],
      wantedItems: entry.wanted_items || [],
      activity: entry.activity || [],
    };
  }

  _selectTab(tab) {
    this._tab = tab;
    this._listSig = "";
    this.shadowRoot.querySelectorAll("[data-tab]").forEach((button) => {
      button.setAttribute("aria-selected", button.dataset.tab === tab ? "true" : "false");
    });
    Object.entries(this._panels).forEach(([name, panel]) => {
      panel.hidden = name !== tab;
    });
    this._paintActiveList();
  }

  _paintChrome() {
    if (!this._built) {
      return;
    }
    const snap = this._snapshot();
    if (!snap || snap.ambiguous) {
      this._pill.hidden = true;
      this._pendingCount.textContent = "–";
      this._wantedCount.textContent = "–";
      this._jumps.replaceChildren();
      if (snap && snap.ambiguous) {
        this._error = "Set entry_id on the card when more than one Omnarr is configured.";
        this._drawMessage();
      }
      return;
    }
    const label = !snap.online ? "Offline" : snap.authOk ? "Online" : "Sign-in needed";
    this._pill.hidden = false;
    this._pill.textContent = label;
    this._pill.className = !snap.online ? "pill off" : snap.authOk ? "pill on" : "pill warn";
    this._pendingCount.textContent = snap.pending == null || snap.pending === "" ? "–" : String(snap.pending);
    this._wantedCount.textContent = snap.wanted == null || snap.wanted === "" ? "–" : String(snap.wanted);
    this._paintJumps(snap.baseUrl);
  }

  _paintJumps(base) {
    const links = base
      ? [
          ["Open Omnarr", `${base}/`],
          ["Movies", `${base}/#kind=movie`],
          ["TV", `${base}/#kind=tv`],
          ["Books", `${base}/#kind=book`],
          ["Comics", `${base}/#kind=comic`],
        ]
      : [];
    const sig = links.map((pair) => pair[1]).join("|");
    if (sig === this._jumpSig) {
      return;
    }
    this._jumpSig = sig;
    this._jumps.replaceChildren();
    for (const [label, href] of links) {
      this._jumps.append(externalLink(href, label, "ghost"));
    }
  }

  _paintActiveList() {
    if (!this._built || this._tab === "search") {
      return;
    }
    const snap = this._snapshot();
    const panel = this._panels[this._tab];
    if (!snap || snap.ambiguous) {
      panel.replaceChildren();
      return;
    }
    const blocks =
      this._tab === "recent"
        ? [["Recent", snap.activity, false]]
        : [
            ["Pending", snap.requests.concat(snap.screens || []), false],
            ["Wanted", snap.wantedItems, false],
          ];
    const sig = JSON.stringify(blocks);
    if (sig === this._listSig) {
      return;
    }
    this._listSig = sig;
    panel.replaceChildren();
    for (const [label, items] of blocks) {
      const heading = document.createElement("div");
      heading.className = "group-label";
      heading.textContent = items.length ? label : `${label}: nothing here.`;
      panel.append(heading);
      if (items.length) {
        panel.append(mediaGrid(items, snap.baseUrl, null));
      }
    }
  }

  async _search() {
    const query = this._form.querySelector('[name="query"]').value.trim();
    if (!query || this._busy) {
      return;
    }
    this._busy = true;
    this._error = "";
    this._status = "";
    this._pending = null;
    this._drawConfirm();
    this._drawMessage();
    const data = { query, limit: 24 };
    const kind = this._form.querySelector('[name="kind"]').value;
    if (kind) {
      data.kind = kind;
    }
    if (this._config.entry_id) {
      data.entry_id = this._config.entry_id;
    }
    try {
      const response = await this._call("search", data);
      const body = response && response.response ? response.response : response;
      this._items = (body && body.items) || [];
      this._status = this._items.length ? "" : "No matches.";
    } catch (err) {
      this._items = [];
      this._error = (err && err.message) || "Search failed.";
    } finally {
      this._busy = false;
      this._drawResults();
      this._drawMessage();
    }
  }

  _drawResults() {
    const snap = this._snapshot();
    const base = snap && !snap.ambiguous ? snap.baseUrl : "";
    this._results.replaceChildren();
    if (!this._items.length) {
      return;
    }
    this._results.append(mediaGrid(this._items, base, (item) => this._ask(item)));
  }

  _ask(item) {
    const kind = item.kind || "";
    const authors = Array.isArray(item.authors) ? item.authors : [];
    if (kind === "movie" || kind === "show" || kind === "tv") {
      this._pending = {
        request_type: "screen",
        title: item.title || "",
        fields: {
          kind: kind === "movie" ? "movie" : "tv",
          tmdb: tmdbOf(item),
          title: item.title || "",
        },
        needs: "tmdb",
      };
    } else if (kind === "game") {
      this._pending = {
        request_type: "game",
        title: item.title || "",
        fields: { game: item.title || "", platform: "" },
        needs: "platform",
      };
    } else if (kind === "book" || kind === "comic" || kind === "audiobook") {
      this._pending = {
        request_type: "wanted",
        title: item.title || "",
        fields: {
          title: item.title || "",
          author: authors[0] || item.author || "",
          work: item.id || "",
          format: kind === "comic" ? "comic" : kind === "audiobook" ? "audiobook" : "ebook",
        },
        needs: "format",
      };
    } else {
      this._error = "This result cannot be requested from the card.";
      this._drawMessage();
      return;
    }
    this._error = "";
    this._drawConfirm();
    this._drawMessage();
  }

  _drawConfirm() {
    this._confirm.replaceChildren();
    if (!this._pending) {
      this._confirm.hidden = true;
      return;
    }
    this._confirm.hidden = false;
    const pending = this._pending;
    const label = document.createElement("div");
    label.textContent = `Request “${pending.title || "this title"}”?`;
    this._confirm.append(label);
    if (pending.needs === "tmdb") {
      this._confirm.append(field("TMDB id", "text", pending.fields.tmdb, (value) => {
        pending.fields.tmdb = value.trim();
      }));
    } else if (pending.needs === "platform") {
      this._confirm.append(field("Platform", "text", pending.fields.platform, (value) => {
        pending.fields.platform = value.trim();
      }));
    } else if (pending.needs === "format") {
      const select = document.createElement("select");
      select.setAttribute("aria-label", "Format");
      for (const format of ["ebook", "audiobook", "comic"]) {
        const option = document.createElement("option");
        option.value = format;
        option.textContent = format;
        option.selected = format === pending.fields.format;
        select.append(option);
      }
      select.addEventListener("change", () => {
        pending.fields.format = select.value;
      });
      this._confirm.append(select);
    }
    const confirm = document.createElement("button");
    confirm.type = "button";
    confirm.className = "primary";
    confirm.textContent = "Confirm request";
    confirm.addEventListener("click", () => this._confirmRequest());
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "ghost";
    cancel.textContent = "Cancel";
    cancel.addEventListener("click", () => {
      this._pending = null;
      this._drawConfirm();
    });
    this._confirm.append(confirm, cancel);
  }

  async _confirmRequest() {
    const pending = this._pending;
    if (!pending || this._busy) {
      return;
    }
    const data = { request_type: pending.request_type, ...pending.fields };
    if (this._config.entry_id) {
      data.entry_id = this._config.entry_id;
    }
    Object.keys(data).forEach((key) => {
      if (data[key] === "") {
        delete data[key];
      }
    });
    this._busy = true;
    try {
      const response = await this._call("request", data);
      const body = response && response.response ? response.response : response;
      this._status = (body && (body.message || (body.queued ? "Sent for approval" : "Request sent"))) || "Request sent";
      this._error = "";
      this._pending = null;
      this._drawConfirm();
    } catch (err) {
      this._error = (err && err.message) || "Request failed.";
    } finally {
      this._busy = false;
      this._drawMessage();
    }
  }

  _drawMessage() {
    this._message.textContent = this._error || this._status || "";
    this._message.className = this._error ? "message error" : "message";
  }

  async _call(service, data) {
    return this._hass.callWS({
      type: "call_service",
      domain: "omnarr",
      service,
      service_data: data,
      return_response: true,
    });
  }
}

function mediaGrid(items, base, onRequest) {
  const grid = document.createElement("div");
  grid.className = "grid";
  for (const item of items) {
    grid.append(mediaCard(item, base, onRequest));
  }
  return grid;
}

function mediaCard(item, base, onRequest) {
  const row = document.createElement("article");
  row.className = "media";
  const href = itemLink(base, item, !!onRequest);
  row.append(posterLink(item, href));
  const body = document.createElement("div");
  body.className = "body";
  const title = document.createElement(href ? "a" : "div");
  title.className = "title";
  title.textContent = item.title || "Untitled";
  if (href) {
    title.href = href;
    title.target = "_blank";
    title.rel = "noopener noreferrer";
  }
  const sub = document.createElement("div");
  sub.className = "sub";
  sub.textContent = subtitle(item);
  body.append(title);
  if (sub.textContent) {
    body.append(sub);
  }
  const badges = badgeRow(item);
  if (badges) {
    body.append(badges);
  }
  const actions = document.createElement("div");
  actions.className = "actions";
  if (href) {
    actions.append(externalLink(href, "Open in Omnarr", "ghost"));
  }
  if (onRequest && canRequest(item)) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ghost";
    button.textContent = "Request";
    button.addEventListener("click", () => onRequest(item));
    actions.append(button);
  }
  if (actions.childElementCount) {
    body.append(actions);
  }
  row.append(body);
  return row;
}

function posterLink(item, href) {
  const wrap = document.createElement(href ? "a" : "div");
  wrap.className = "poster";
  if (href) {
    wrap.href = href;
    wrap.target = "_blank";
    wrap.rel = "noopener noreferrer";
    wrap.setAttribute("aria-label", `Open ${item.title || "item"} in Omnarr`);
  }
  const src = safeArt(item.artwork_url);
  if (!src) {
    wrap.append(fallbackPoster());
    return wrap;
  }
  const img = document.createElement("img");
  img.alt = "";
  img.loading = "lazy";
  img.decoding = "async";
  img.src = src;
  img.addEventListener("error", () => {
    img.replaceWith(fallbackPoster());
  });
  wrap.append(img);
  return wrap;
}

function fallbackPoster() {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 40 60");
  svg.setAttribute("aria-hidden", "true");
  const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  rect.setAttribute("x", "8");
  rect.setAttribute("y", "10");
  rect.setAttribute("width", "24");
  rect.setAttribute("height", "36");
  rect.setAttribute("rx", "2");
  rect.setAttribute("fill", "none");
  rect.setAttribute("stroke", "currentColor");
  rect.setAttribute("stroke-width", "1.5");
  const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
  line.setAttribute("d", "M14 22h12M14 28h12M14 34h8");
  line.setAttribute("fill", "none");
  line.setAttribute("stroke", "currentColor");
  line.setAttribute("stroke-width", "1.5");
  svg.append(rect, line);
  return svg;
}

function subtitle(item) {
  const authors = Array.isArray(item.authors) ? item.authors.filter(Boolean).join(", ") : item.author || "";
  return [authors, item.year].filter((part) => part !== undefined && part !== null && part !== "").join(" · ");
}

function badgeRow(item) {
  const info = item.info || {};
  const status = item.availability || info.availability || item.status;
  const formats = Array.isArray(item.formats) ? item.formats : [];
  const values = [item.kind, item.format, ...formats, item.source, status].filter(
    (part) => part !== undefined && part !== null && part !== ""
  );
  if (!values.length) {
    return null;
  }
  const row = document.createElement("div");
  row.className = "badges";
  const seen = new Set();
  for (const value of values) {
    const text = String(value);
    if (seen.has(text)) {
      continue;
    }
    seen.add(text);
    const badge = document.createElement("span");
    badge.textContent = text;
    row.append(badge);
  }
  return row;
}

function itemLink(base, item, workFromId) {
  if (!base) {
    return "";
  }
  const work = item.work_id || item.work || (workFromId ? item.id : "");
  if (work !== undefined && work !== null && String(work) !== "") {
    return `${base}/#work=${encodeURIComponent(String(work))}`;
  }
  const title = item.title || "";
  if (title) {
    return `${base}/#q=${encodeURIComponent(title)}`;
  }
  return `${base}/`;
}

function canRequest(item) {
  const kind = item.kind || "";
  return ["movie", "show", "tv", "game", "book", "comic", "audiobook"].includes(kind);
}

function externalLink(href, text, className) {
  const link = document.createElement("a");
  link.href = href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.className = className || "";
  link.textContent = text;
  return link;
}

function safeBase(url) {
  if (typeof url !== "string" || !/^https?:\/\//i.test(url) || /[\s<>"']/.test(url)) {
    return "";
  }
  return url.replace(/\/$/, "");
}

function safeArt(url) {
  if (typeof url !== "string") {
    return "";
  }
  if (url.startsWith("/api/omnarr/") || url.startsWith("https://")) {
    return url;
  }
  return "";
}

function countOf(state) {
  if (!state || state.state === "unavailable" || state.state === "unknown") {
    return null;
  }
  return state.state;
}

function listOf(state, key) {
  const value = state && state.attributes && state.attributes[key];
  return Array.isArray(value) ? value : [];
}

function field(label, type, value, onInput) {
  const input = document.createElement("input");
  input.type = type;
  input.value = value || "";
  input.setAttribute("aria-label", label);
  input.placeholder = label;
  input.addEventListener("input", () => onInput(input.value));
  return input;
}

function tmdbOf(item) {
  const info = item.info || {};
  const ids = info.ids || info.external_ids || {};
  return String(info.tmdb || info.tmdb_id || ids.tmdb || item.tmdb || "");
}

if (!customElements.get("omnarr-search-card")) {
  customElements.define("omnarr-search-card", OmnarrSearchCard);
}

window.customCards = window.customCards || [];
window.customCards.push({
  type: "omnarr-search-card",
  name: "Omnarr Search",
  description: "Search Omnarr with artwork and open it in the native UI",
  preview: false,
});

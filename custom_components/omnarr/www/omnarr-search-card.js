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
  }

  getCardSize() {
    return 4;
  }

  _ensure() {
    if (this._built || !this._hass) {
      return;
    }
    this._built = true;
    this._items = [];
    this._pending = null;
    this._status = "";
    this._error = "";
    this._busy = false;
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <style>
        ha-card { padding: 16px; }
        h2 { margin: 0 0 12px; font-size: 1.1rem; font-weight: 500; }
        form, .confirm { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
        input, select, button {
          font: inherit;
          color: var(--primary-text-color);
          background: var(--card-background-color, transparent);
          border: 1px solid var(--divider-color, #ccc);
          border-radius: 4px;
          padding: 8px;
        }
        input[type="search"] { flex: 1 1 160px; }
        button {
          background: var(--primary-color);
          color: var(--text-primary-color, #fff);
          border: 0;
          cursor: pointer;
        }
        button.ghost {
          background: transparent;
          color: var(--primary-text-color);
          border: 1px solid var(--divider-color, #ccc);
        }
        button:disabled { opacity: 0.6; cursor: default; }
        ul { list-style: none; margin: 12px 0 0; padding: 0; }
        li {
          display: flex;
          gap: 8px;
          align-items: center;
          justify-content: space-between;
          padding: 8px 0;
          border-top: 1px solid var(--divider-color, #e0e0e0);
        }
        .meta { color: var(--secondary-text-color); font-size: 0.85rem; }
        .confirm {
          margin-top: 12px;
          padding: 12px;
          border: 1px solid var(--divider-color, #ccc);
          border-radius: 4px;
        }
        .message { margin: 8px 0 0; }
        .error { color: var(--error-color, #db4437); }
      </style>
      <ha-card>
        <h2>Omnarr</h2>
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
          <button type="submit">Search</button>
        </form>
        <div class="results"></div>
        <div class="confirm" hidden></div>
        <p class="message"></p>
      </ha-card>
    `;
    this._form = this.shadowRoot.querySelector("form");
    this._results = this.shadowRoot.querySelector(".results");
    this._confirm = this.shadowRoot.querySelector(".confirm");
    this._message = this.shadowRoot.querySelector(".message");
    this._form.addEventListener("submit", (event) => {
      event.preventDefault();
      this._search();
    });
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
    this._results.replaceChildren();
    if (!this._items.length) {
      return;
    }
    const list = document.createElement("ul");
    for (const item of this._items) {
      const row = document.createElement("li");
      const text = document.createElement("div");
      const title = document.createElement("div");
      title.textContent = item.title || "Untitled";
      const meta = document.createElement("div");
      meta.className = "meta";
      const authors = Array.isArray(item.authors) ? item.authors.filter(Boolean).join(", ") : "";
      meta.textContent = [item.kind, item.year, authors].filter(Boolean).join(" · ");
      text.append(title, meta);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "ghost";
      button.textContent = "Request";
      button.addEventListener("click", () => this._ask(item));
      row.append(text, button);
      list.append(row);
    }
    this._results.append(list);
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
          author: authors[0] || "",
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
  description: "Search Omnarr and confirm a request",
  preview: false,
});

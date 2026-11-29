import { Icon, fmtDateTime, html, t, useEffect, useRef, useState } from "../lib.js";
import { CATEGORIES, LogEntry, NoteForm } from "../logview.js";
import { get, useStore } from "../store.js";
import { Card, Empty, Select } from "../ui.js";
import { AlertRow } from "./room.js";

const PAGE = 60;

export function LogbookPage({ query }) {
  const rooms = useStore((s) => (s.state ? s.state.rooms : []));
  const [room, setRoom] = useState(query.room || "");
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState("");
  const [applied, setApplied] = useState("");
  const [entries, setEntries] = useState(null);
  const [more, setMore] = useState(false);
  const request = useRef(0);

  useEffect(() => {
    const timer = setTimeout(() => setApplied(search.trim()), 300);
    return () => clearTimeout(timer);
  }, [search]);

  const load = async (before) => {
    const id = ++request.current;
    const params = new URLSearchParams({ limit: String(PAGE) });
    if (room) params.set("room", room);
    if (category) params.set("category", category);
    if (applied) params.set("q", applied);
    if (before) params.set("before", String(before));
    const page = await get(`/logbook?${params}`).catch(() => []);
    if (id !== request.current) return;
    setEntries((current) => (before && current ? [...current, ...page] : page));
    setMore(page.length === PAGE);
  };
  useEffect(() => {
    load();
  }, [room, category, applied]);

  return html`<div class="stack" style=${{ gap: "16px" }}>
    <div class="page-head"><h1>${t("nav.logbook")}</h1></div>
    <${Card} title=${t("log.add_note")}><${NoteForm} rooms=${rooms} roomId=${room} onSaved=${() => load()} /><//>
    <div class="toolbar">
      <span style=${{ width: "200px" }}><${Select} value=${room} onChange=${setRoom} label=${t("log.room")}
        options=${[{ value: "", label: t("log.all_rooms") }, ...rooms.map((r) => ({ value: String(r.id), label: r.name }))]} /></span>
      <span style=${{ width: "190px" }}><${Select} value=${category} onChange=${setCategory} label=${t("log.category")}
        options=${[{ value: "", label: t("log.all_categories") }, ...CATEGORIES.map((c) => ({ value: c, label: t(`logcat.${c}`) }))]} /></span>
      <span class="row grow" style=${{ minWidth: "180px", position: "relative" }}>
        <input class="input" type="search" placeholder=${t("log.search")} value=${search} onInput=${(e) => setSearch(e.target.value)}
          aria-label=${t("log.search")} />
      </span>
    </div>
    <section class="card"><div class="card-body">
      ${entries === null ? html`<${Empty} icon="refresh-cw">${t("app.loading")}<//>`
        : entries.length ? entries.map((entry) => html`<${LogEntry} key=${entry.id} entry=${entry} />`)
          : html`<${Empty} icon="notebook-pen">${t("log.empty")}<//>`}
      ${more ? html`<div class="row" style=${{ justifyContent: "center", paddingTop: "12px" }}>
        <button type="button" class="btn" onClick=${() => load(entries[entries.length - 1].id)}>
          <${Icon} name="chevron-down" />${t("log.load_more")}
        </button>
      </div>` : null}
    </div></section>
  </div>`;
}

export function AlertsPage() {
  const state = useStore();
  const [history, setHistory] = useState(null);
  const active = state ? state.alerts : [];
  const signature = active.map((alert) => `${alert.id}:${alert.acked_at}`).join(",");
  useEffect(() => {
    get("/alerts?limit=150").then(setHistory).catch(() => setHistory([]));
  }, [signature]);
  if (!state) return html`<${Empty} icon="refresh-cw">${t("app.loading")}<//>`;
  const rooms = state.rooms;
  const past = (history || []).filter((alert) => alert.ended_at);
  return html`<div class="stack" style=${{ gap: "16px" }}>
    <div class="page-head">
      <h1>${t("nav.alerts")}</h1>
      <a class="btn" href="#/system/notify"><${Icon} name="bell" />${t("system.tab.notify")}</a>
    </div>
    ${active.length
      ? html`<div class="stack" style=${{ gap: "8px" }}>${active.map((alert) => html`<${AlertRow} key=${alert.id} alert=${alert} showRoom />`)}</div>`
      : html`<div class="card"><${Empty} icon="circle-check">${t("alert.none")}<//></div>`}
    <${Card} title=${t("alert.history")}>
      ${past.length ? html`<div class="table-wrap"><table class="data">
        <thead><tr>
          <th>${t("alert.col.title")}</th><th>${t("alert.col.room")}</th><th>${t("alert.col.from")}</th>
          <th>${t("alert.col.to")}</th><th>${t("alert.col.ack")}</th>
        </tr></thead>
        <tbody>
          ${past.map((alert) => {
            const room = rooms.find((r) => r.id === alert.room_id);
            return html`<tr key=${alert.id}>
              <td><b>${alert.title}</b><div class="small muted">${alert.message}</div></td>
              <td>${room ? html`<a href=${`#/room/${room.id}`}>${room.name}</a>` : "–"}</td>
              <td class="num nowrap">${fmtDateTime(alert.started_at)}</td>
              <td class="num nowrap">${fmtDateTime(alert.ended_at)}</td>
              <td>${alert.acked_by || (alert.acked_at ? "✓" : "–")}</td>
            </tr>`;
          })}
        </tbody>
      </table></div>` : html`<p class="muted">${t("alert.history_empty")}</p>`}
    <//>
  </div>`;
}

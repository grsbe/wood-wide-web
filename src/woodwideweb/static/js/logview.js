import { Icon, fmtDateTime, html, lang, t, useState } from "./lib.js";
import { api, attempt, useStore } from "./store.js";

export const CATEGORIES = ["settings", "profile", "override", "mapping", "alarm", "note", "system"];
const CATEGORY_ICON = {
  settings: "sliders-horizontal", profile: "sprout", override: "hand", mapping: "cpu", alarm: "bell",
  note: "notebook-pen", system: "settings",
};
const SECTIONS = new Set(["temperature", "humidity", "co2", "ventilation", "light", "uv", "circulation", "alarms", "notify", "spread"]);

function pathLabel(path) {
  const [head, ...rest] = path.split(".");
  if (SECTIONS.has(head) && rest.length) {
    const section = head === "notify" || head === "spread" ? t(`field.${head}`) : t(`set.section.${head}`);
    return `${section} · ${fieldLabel(rest.join("."))}`;
  }
  return fieldLabel(path);
}

function fieldLabel(key) {
  const text = t(`field.${key}`);
  return text === `field.${key}` ? key : text;
}

function show(value, rooms) {
  if (value === null || value === undefined) return "–";
  if (value === true) return t("value.on");
  if (value === false) return t("value.off");
  if (typeof value === "number") return lang() === "de" ? String(value).replace(".", ",") : String(value);
  const text = t(`value.${value}`);
  return text === `value.${value}` ? String(value) : text;
}

export function LogEntry({ entry, showRoom = true }) {
  const rooms = useStore((s) => (s.state ? s.state.rooms : []));
  const room = rooms.find((r) => r.id === entry.room_id);
  const details = entry.details || {};
  const changes = details.changes || [];
  const [open, setOpen] = useState(false);
  const shown = open ? changes : changes.slice(0, 4);
  const display = (change, value) => (change.path === "room_id" ? (rooms.find((r) => r.id === value) || {}).name || show(value) : show(value));
  return html`<div class="log">
    <div class="when">${fmtDateTime(entry.ts)}</div>
    <div>
      <div class="what">${entry.summary}</div>
      ${details.comment ? html`<div class="small">„${details.comment}“</div>` : null}
      ${details.message ? html`<div class="small muted">${details.message}</div>` : null}
      ${changes.length ? html`<div class="diff">
        ${shown.map((change) => html`<div key=${change.path}>
          <span class="muted">${pathLabel(change.path)}:</span>
          <span class="old">${display(change, change.old)}</span>
          <span>→</span><span class="new">${display(change, change.new)}</span>
        </div>`)}
        ${changes.length > 4 ? html`<div><button type="button" class="btn ghost sm" onClick=${() => setOpen(!open)}>
          ${open ? t("log.less") : t("log.more", { n: changes.length - 4 })}
        </button></div>` : null}
      </div>` : null}
      <div class="meta">
        <span class="tag"><${Icon} name=${CATEGORY_ICON[entry.category] || "info"} class="sm" />${t(`logcat.${entry.category}`)}</span>
        ${showRoom && room ? html`<a class="tag" href=${`#/room/${room.id}`}>${room.name}</a>` : null}
        ${entry.actor ? html`<span class="tag"><${Icon} name="user" class="sm" />${entry.actor}</span>` : null}
      </div>
    </div>
  </div>`;
}

export function NoteForm({ roomId, onSaved, rooms }) {
  const [text, setText] = useState("");
  const [room, setRoom] = useState(roomId ?? "");
  const [busy, setBusy] = useState(false);
  const save = async (event) => {
    event.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    const ok = await attempt(api("POST", "/logbook", { text, room_id: room === "" ? null : Number(room) }), t("log.note_saved"));
    setBusy(false);
    if (ok) {
      setText("");
      if (onSaved) onSaved();
    }
  };
  return html`<form class="stack" style=${{ gap: "8px" }} onSubmit=${save}>
    <textarea class="input" placeholder=${t("log.note_placeholder")} value=${text} maxlength="4000"
      onInput=${(e) => setText(e.target.value)} aria-label=${t("log.note")}></textarea>
    <div class="row wrap">
      ${rooms ? html`<select class="input" style=${{ width: "auto" }} value=${room} onChange=${(e) => setRoom(e.target.value)}
        aria-label=${t("log.room")}>
        <option value="">${t("log.no_room")}</option>
        ${rooms.map((r) => html`<option key=${r.id} value=${r.id}>${r.name}</option>`)}
      </select>` : null}
      <span class="grow"></span>
      <button type="submit" class="btn primary" disabled=${busy || !text.trim()}>
        <${Icon} name="plus" />${t("log.add_note")}
      </button>
    </div>
  </form>`;
}

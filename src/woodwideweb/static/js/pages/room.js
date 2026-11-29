import { OutputStrips, RangePicker, SLOTS, TimeChart, useSeries } from "../chart.js";
import { MetricTile, PhaseLine, ROLE_ICON, outputFault, reasonText } from "../climate.js";
import {
  Icon, METRICS, UNITS, DIGITS, clone, cx, fmtDuration, fmtMetric, fmtTime, html, num, same, t, useEffect, useInterval,
  useState,
} from "../lib.js";
import { LogEntry, NoteForm } from "../logview.js";
import { SettingsForm, countChanges, isValid } from "../settings-form.js";
import { api, attempt, get, roomById, useStore } from "../store.js";
import { Card, Empty, Modal, NumberInput, Segmented, Select, Status, Switch, ask, useLoad } from "../ui.js";

const DURATIONS = [15, 60, 240, 1440, 0];

export function durationLabel(minutes) {
  return minutes ? fmtDuration(minutes * 60) : t("override.permanent");
}

export function OutputRow({ output, minutes }) {
  const [level, setLevel] = useState(output.manual_level);
  const role = t(`role.${output.role}`);
  const fault = outputFault(output);
  const setMode = (mode) =>
    attempt(api("POST", `/outputs/${output.id}/mode`, {
      mode, minutes: mode === "auto" || !minutes ? null : minutes,
      level: output.kind === "pwm" && Number.isFinite(level) ? Math.round(level) : null,
    }));
  const percent = output.kind === "pwm" && output.desired ? ` ${num(output.desired / 10, 0)} %` : "";
  return html`<div class=${cx("output-row live", output.on && "on")}>
    <div class="lamp"><${Icon} name=${ROLE_ICON[output.role]} /></div>
    <div class="grow">
      <div class="row wrap" style=${{ gap: "8px" }}>
        <span class="name">${output.label}</span>
        <span class="state">${output.on ? t("value.on") : t("value.off")}${percent}</span>
        ${role.toLowerCase() === output.label.toLowerCase() ? null : html`<span class="tag">${role}</span>`}
        ${output.mode !== "auto" ? html`<span class="tag"><${Icon} name="hand" class="sm" />${t("output.manual")}</span>` : null}
      </div>
      <div class="small muted">${reasonText(output)}</div>
      ${fault ? html`<div class="small status st-alarm"><${Icon} name="triangle-alert" class="sm" />${fault}</div>` : null}
    </div>
    <div class="ctl row wrap" style=${{ justifyContent: "flex-end", gap: "6px" }}>
      ${output.kind === "pwm" ? html`<${NumberInput} value=${level} onChange=${setLevel} unit="%" min=${1} max=${100}
        label=${t("output.level")} />` : null}
      <${Segmented} small value=${output.mode} onChange=${setMode} label=${output.label} options=${[
        { value: "auto", label: t("mode.auto") }, { value: "on", label: t("mode.on") }, { value: "off", label: t("mode.off") },
      ]} />
    </div>
  </div>`;
}

function ApplyDialog({ room, profile, index, onClose }) {
  const phase = profile.phases[index];
  const [restart, setRestart] = useState(true);
  const [comment, setComment] = useState("");
  const apply = async () => {
    const ok = await attempt(
      api("POST", `/rooms/${room.id}/profile`, { profile_id: profile.id, phase_index: index, restart_clock: restart, comment }),
      t("phase.applied", { phase: phase.name }));
    if (ok) onClose(true);
  };
  const s = phase.settings;
  const band = (metric) => (s[metric].enabled
    ? `${fmtMetric(metric, s[metric].low)}–${fmtMetric(metric, s[metric].high)} ${UNITS[metric]}` : t("mstatus.neutral"));
  return html`<${Modal} title=${t("phase.apply_title", { phase: phase.name })} onClose=${() => onClose(false)} footer=${html`
    <button type="button" class="btn" onClick=${() => onClose(false)}>${t("action.cancel")}</button>
    <button type="button" class="btn primary" onClick=${apply}><${Icon} name="check" />${t("phase.apply")}</button>`}>
    <div class="stack">
      <p class="muted">${t("phase.apply_text", { room: room.name, profile: profile.name })}</p>
      <dl class="kv">
        ${METRICS.map((metric) => html`<dt key=${metric}>${t(`metric.${metric}`)}</dt><dd>${band(metric)}</dd>`)}
        <dt>${t("set.section.light")}</dt><dd>${t(`set.light.mode.${s.light.mode}`)}</dd>
        ${phase.days ? html`<dt>${t("phase.planned")}</dt><dd>${fmtDuration(phase.days * 86400)}</dd>` : null}
      </dl>
      ${phase.notes ? html`<pre class="notes">${phase.notes}</pre>` : null}
      <${Switch} checked=${restart} onChange=${setRestart} label=${t("phase.restart_clock")} />
      <label class="field">${t("settings.comment")}
        <input class="input" value=${comment} maxlength="500" onInput=${(e) => setComment(e.target.value)} />
      </label>
    </div>
  <//>`;
}

function PhaseCard({ room }) {
  const { data: profiles } = useLoad(() => get("/profiles"), [room.phase && room.phase.profile_id, room.phase && room.phase.phase_index]);
  const [dialog, setDialog] = useState(null);
  const [pick, setPick] = useState("");
  if (!profiles) return null;
  const phase = room.phase;
  const profile = phase ? profiles.find((p) => p.id === phase.profile_id) : profiles.find((p) => String(p.id) === pick);
  const next = phase && profile && phase.phase_index + 1 < profile.phases.length ? phase.phase_index + 1 : null;
  return html`<${Card} title=${t("phase.title")} actions=${html`<a class="btn ghost sm" href="#/profiles">${t("nav.profiles")}</a>`}>
    <div class="stack">
      ${phase ? html`<div class="row wrap spread">
        <div><b>${phase.profile}</b><div><${PhaseLine} room=${room} /></div></div>
        ${next !== null ? html`<button type="button" class="btn" onClick=${() => setDialog({ profile, index: next })}>
          ${t("phase.next", { phase: profile.phases[next].name })}<${Icon} name="chevron-right" class="sm" />
        </button>` : null}
      </div>` : html`<div class="row wrap">
        <span class="muted grow">${t("phase.none")}</span>
        <${Select} value=${pick} onChange=${setPick} label=${t("nav.profiles")}
          options=${[{ value: "", label: t("phase.choose") }, ...profiles.map((p) => ({ value: String(p.id), label: p.name }))]} />
      </div>`}
      ${profile ? html`<div class="steps">
        ${profile.phases.map((item, index) => html`<button type="button" key=${index}
          class=${cx("step", phase && index === phase.phase_index && "current")}
          onClick=${() => setDialog({ profile, index })}>${item.name}</button>`)}
      </div>` : null}
    </div>
    ${dialog ? html`<${ApplyDialog} room=${room} profile=${dialog.profile} index=${dialog.index} onClose=${() => setDialog(null)} />` : null}
  <//>`;
}

export function RoomCharts({ room, range, onRange, showSensors, height = 200 }) {
  const state = useStore();
  const base = state ? state.system.sample_interval_s : 15;
  const metrics = METRICS.filter((metric) => room.metrics[metric].sources > 0);
  const sensors = room.sensors.filter((sensor) => sensor.role === "room" || sensor.role === "inflow");
  const items = metrics.map((metric) => `room:${room.id}:${metric}`);
  if (showSensors) {
    for (const sensor of sensors) {
      for (const metric of metrics) if (sensor.caps.includes(metric)) items.push(`sensor:${sensor.id}:${metric}`);
    }
  }
  for (const output of room.outputs) items.push(`output:${output.id}:value`);
  const { data, loading, error } = useSeries(items, range, 480);
  if (!metrics.length) return html`<${Empty} icon="chart-line">${t("room.unconfigured")}<//>`;
  if (error && !data) return html`<${Empty} icon="circle-alert">${error}<//>`;
  if (!data) return html`<${Empty} icon="refresh-cw">${t("chart.loading")}<//>`;
  const envelope = data.step > base;
  const zoom = onRange ? (from, to) => onRange({ from, to }) : undefined;
  return html`<div class="stack">
    ${metrics.map((metric) => {
      const entry = data.byKey[`room:${room.id}:${metric}`];
      if (!entry) return null;
      const lines = [{
        key: "room", label: showSensors ? t("chart.room_value") : room.name, color: SLOTS[0], avg: entry.avg,
        min: envelope ? entry.min : null, max: envelope ? entry.max : null,
      }];
      if (showSensors) {
        sensors.forEach((sensor, index) => {
          const series = data.byKey[`sensor:${sensor.id}:${metric}`];
          if (series) {
            lines.push({
              key: `s${sensor.id}`, color: SLOTS[1 + (index % 7)], avg: series.avg,
              label: sensor.role === "inflow" ? `${sensor.label} (${t("sensor_role.inflow")})` : sensor.label,
            });
          }
        });
      }
      const hasBand = entry.band_low && entry.band_low.some((value) => value !== null);
      return html`<${TimeChart} key=${metric} title=${t(`metric.${metric}`)} unit=${UNITS[metric]} digits=${DIGITS[metric]}
        t=${data.t} lines=${lines} band=${hasBand ? { low: entry.band_low, high: entry.band_high } : null}
        range=${[data.from, data.to]} height=${height} syncKey=${`room-${room.id}`} onZoom=${zoom} loading=${loading} />`;
    })}
    <${OutputStrips} title=${t("room.outputs")} t=${data.t} range=${[data.from, data.to]} step=${data.step} loading=${loading}
      items=${room.outputs.filter((o) => data.byKey[`output:${o.id}:value`]).map((o) => {
        const role = t(`role.${o.role}`);
        const label = role.toLowerCase() === o.label.toLowerCase() ? o.label : `${o.label} · ${role}`;
        return { key: o.id, label, values: data.byKey[`output:${o.id}:value`].avg };
      })} />
  </div>`;
}

function SensorTable({ room }) {
  if (!room.sensors.length) return html`<${Empty} icon="cpu">${t("room.no_sensors")}<//>`;
  const cell = (sensor, metric) => html`<td class="r live">
    ${sensor.values[metric] === null || sensor.values[metric] === undefined ? "–" : fmtMetric(metric, sensor.values[metric])}
    ${sensor.role === "room" && sensor.caps.includes(metric) && !sensor.use[metric]
      ? html` <span class="muted" title=${t("sensor.excluded")}>○</span>` : null}
  </td>`;
  return html`<div class="table-wrap"><table class="data">
    <thead><tr>
      <th>${t("sensor.name")}</th><th>${t("sensor.role")}</th>
      <th class="r">°C</th><th class="r">%</th><th class="r">ppm</th><th class="r">${t("sensor.age")}</th>
    </tr></thead>
    <tbody>
      ${room.sensors.map((sensor) => html`<tr key=${sensor.id}>
        <td><b>${sensor.label}</b></td>
        <td>${t(`sensor_role.${sensor.role}`)}</td>
        ${cell(sensor, "temperature")}${cell(sensor, "humidity")}${cell(sensor, "co2")}
        <td class="r">${sensor.stale
          ? html`<${Status} status="nodata" label=${sensor.age_s === null ? t("sensor.never") : fmtDuration(sensor.age_s)} />`
          : fmtDuration(sensor.age_s)}</td>
      </tr>`)}
    </tbody>
  </table></div>`;
}

function RoomLog({ room }) {
  const { data, reload } = useLoad(() => get(`/logbook?room=${room.id}&limit=8`), [room.id]);
  useInterval(reload, 30000);
  return html`<${Card} title=${t("nav.logbook")} actions=${html`<a class="btn ghost sm" href=${`#/logbook?room=${room.id}`}>${t("action.all")}</a>`}>
    <${NoteForm} roomId=${room.id} onSaved=${reload} />
    <div style=${{ marginTop: "10px" }}>
      ${data && data.length ? data.map((entry) => html`<${LogEntry} key=${entry.id} entry=${entry} showRoom=${false} />`)
        : html`<p class="muted small">${t("log.empty")}</p>`}
    </div>
  <//>`;
}

function RoomAlerts({ room, alerts }) {
  const mine = alerts.filter((alert) => alert.room_id === room.id);
  if (!mine.length) return null;
  return html`<div class="stack" style=${{ gap: "8px" }}>
    ${mine.map((alert) => html`<${AlertRow} key=${alert.id} alert=${alert} />`)}
  </div>`;
}

export function AlertRow({ alert, showRoom }) {
  const rooms = useStore((s) => (s.state ? s.state.rooms : []));
  const room = showRoom ? rooms.find((r) => r.id === alert.room_id) : null;
  const status = alert.severity === "critical" ? "alarm" : alert.severity === "warning" ? "warn" : "neutral";
  return html`<div class=${cx("card pad row top", `st-${status}`)} style=${{ borderLeft: "4px solid var(--st)" }}>
    <${Icon} name=${alert.severity === "critical" ? "siren" : alert.severity === "warning" ? "triangle-alert" : "info"}
      class="lg" />
    <div class="grow">
      <div style=${{ fontWeight: 650 }}>${alert.title}</div>
      <div class="small">${alert.message}</div>
      <div class="small muted">
        ${t("alert.since", { time: fmtTime(alert.started_at), d: fmtDuration(Date.now() / 1000 - alert.started_at) })}
        ${room ? html` · <a href=${`#/room/${room.id}`}>${room.name}</a>` : null}
        ${alert.acked_at ? ` · ${t("alert.acked_by", { name: alert.acked_by || "?" })}` : ""}
      </div>
    </div>
    ${alert.acked_at ? null : html`<button type="button" class="btn sm"
      onClick=${() => attempt(api("POST", `/alerts/${alert.id}/ack`), t("alert.acked"))}>
      <${Icon} name="check" class="sm" />${t("alert.ack")}
    </button>`}
  </div>`;
}

function Snooze({ room }) {
  const [open, setOpen] = useState(false);
  const snooze = (minutes) => {
    setOpen(false);
    attempt(api("POST", `/rooms/${room.id}/snooze`, { minutes }));
  };
  if (room.snooze_until) {
    return html`<button type="button" class="btn" onClick=${() => snooze(0)}>
      <${Icon} name="bell-off" />${t("snooze.until", { time: fmtTime(room.snooze_until) })}
    </button>`;
  }
  return html`<span style=${{ position: "relative" }}>
    <button type="button" class="btn" onClick=${() => setOpen(!open)} aria-expanded=${String(open)}>
      <${Icon} name="bell-off" />${t("snooze.button")}<${Icon} name="chevron-down" class="sm" />
    </button>
    ${open ? html`<div class="card" style=${{ position: "absolute", right: 0, top: "42px", zIndex: 10, padding: "6px", minWidth: "170px" }}>
      <div class="small muted" style=${{ padding: "4px 8px" }}>${t("snooze.hint")}</div>
      ${[30, 60, 120, 240].map((minutes) => html`<button type="button" key=${minutes} class="btn ghost"
        style=${{ width: "100%", justifyContent: "flex-start" }} onClick=${() => snooze(minutes)}>
        ${fmtDuration(minutes * 60)}
      </button>`)}
    </div>` : null}
  </span>`;
}

export function RoomPage({ id, sub }) {
  const state = useStore();
  const [range, setRange] = useState({ preset: "24h" });
  const [showSensors, setShowSensors] = useState(false);
  const [minutes, setMinutes] = useState(60);
  if (!state) return html`<${Empty} icon="refresh-cw">${t("app.loading")}<//>`;
  const room = roomById(state, id);
  if (!room) return html`<${Empty} icon="circle-help">${t("room.missing")} <a href="#/">${t("nav.overview")}</a><//>`;
  if (sub === "settings") return html`<${RoomSettings} room=${room} />`;
  const metrics = METRICS.filter((metric) => room.metrics[metric].status !== "absent");
  const toggleActive = async () => {
    if (room.active && !(await ask({ title: t("room.deactivate"), text: t("room.deactivate.text"), confirm: t("room.deactivate") }))) return;
    attempt(api("PATCH", `/rooms/${room.id}`, { active: !room.active }));
  };
  return html`<div class="stack" style=${{ gap: "16px" }}>
    <div class="page-head">
      <a class="btn ghost icon-only" href="#/" aria-label=${t("nav.overview")}><${Icon} name="arrow-left" /></a>
      <h1>${room.name}</h1>
      <${Status} status=${room.status} pill />
      <${Snooze} room=${room} />
      <button type="button" class="btn" onClick=${toggleActive}>
        <${Icon} name="power" />${room.active ? t("room.deactivate") : t("room.activate")}
      </button>
      <a class="btn primary" href=${`#/room/${room.id}/settings`}><${Icon} name="sliders-horizontal" />${t("nav.settings")}</a>
    </div>
    ${room.error ? html`<div class="card pad status st-alarm"><${Icon} name="siren" />${room.error}</div>` : null}
    <${RoomAlerts} room=${room} alerts=${state.alerts} />
    ${metrics.length ? html`<div class="grid three">
      ${metrics.map((metric) => html`<div class="card pad" key=${metric}>
        <${MetricTile} metric=${metric} m=${room.metrics[metric]} />
      </div>`)}
    </div>` : html`<div class="card"><${Empty} icon="cpu">${t("room.unconfigured")} <a href="#/system">${t("overview.assign")}</a><//></div>`}
    <div class="grid two">
      <${Card} title=${t("room.outputs")} actions=${room.outputs.length ? html`<label class="row small muted">
        ${t("override.duration")}
        <select class="input" style=${{ width: "auto", minHeight: "30px", padding: "2px 8px" }} value=${minutes}
          onChange=${(e) => setMinutes(Number(e.target.value))}>
          ${DURATIONS.map((value) => html`<option key=${value} value=${value}>${durationLabel(value)}</option>`)}
        </select></label>` : null}>
        ${room.outputs.length
          ? room.outputs.map((output) => html`<${OutputRow} key=${output.id} output=${output} minutes=${minutes} />`)
          : html`<p class="muted">${t("room.no_outputs")} <a href="#/system">${t("overview.assign")}</a></p>`}
      <//>
      <div class="stack">
        <${PhaseCard} room=${room} />
        <${Card} title=${t("room.sensors")}><${SensorTable} room=${room} /><//>
      </div>
    </div>
    <div class="toolbar" style=${{ margin: "4px 0 0" }}>
      <h2 style=${{ marginRight: "auto" }}>${t("nav.history")}</h2>
      <${Switch} checked=${showSensors} onChange=${setShowSensors} label=${t("chart.sensors")} />
      <${RangePicker} range=${range} onChange=${setRange} presets=${["1h", "6h", "24h", "7d"]} />
    </div>
    <${RoomCharts} room=${room} range=${range} onRange=${setRange} showSensors=${showSensors} />
    <${RoomLog} room=${room} />
  </div>`;
}

function RoomSettings({ room }) {
  const [detail, setDetail] = useState(null);
  const [draft, setDraft] = useState(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState(room.name);
  useEffect(() => {
    get(`/rooms/${room.id}`).then((data) => {
      setDetail(data);
      setDraft(clone(data.settings));
    });
  }, [room.id]);
  if (!detail || !draft) return html`<${Empty} icon="refresh-cw">${t("app.loading")}<//>`;
  const changes = countChanges(detail.settings, draft);
  const roles = new Set(room.outputs.map((output) => output.role));
  const save = async () => {
    setBusy(true);
    const result = await attempt(api("PUT", `/rooms/${room.id}/settings`, { settings: draft, comment }), t("settings.saved"));
    setBusy(false);
    if (result) {
      setDetail(result);
      setDraft(clone(result.settings));
      setComment("");
    }
  };
  const rename = () => name.trim() && name !== room.name && attempt(api("PATCH", `/rooms/${room.id}`, { name: name.trim() }), t("settings.saved"));
  const remove = async () => {
    if (!(await ask({ title: t("room.delete"), text: t("room.delete.text", { room: room.name }), confirm: t("room.delete"), danger: true }))) return;
    if (await attempt(api("DELETE", `/rooms/${room.id}`))) location.hash = "#/";
  };
  return html`<div class="stack" style=${{ gap: "16px" }}>
    <div class="page-head">
      <a class="btn ghost icon-only" href=${`#/room/${room.id}`} aria-label=${room.name}><${Icon} name="arrow-left" /></a>
      <h1>${room.name} · ${t("nav.settings")}</h1>
      ${detail.phase ? html`<span class="tag">${detail.phase.profile} · ${detail.phase.phase}${detail.modified || changes
        ? ` · ${t("settings.modified")}` : ""}</span>` : null}
    </div>
    <${SettingsForm} value=${draft} original=${detail.settings} onChange=${setDraft} roles=${roles} />
    <${Card} title=${t("settings.room")}>
      <div class="form-row">
        <div class="lbl">${t("settings.room_name")}</div>
        <div class="row"><input class="input" value=${name} maxlength="60" onInput=${(e) => setName(e.target.value)}
          aria-label=${t("settings.room_name")} />
          <button type="button" class="btn" disabled=${!name.trim() || name === room.name} onClick=${rename}>${t("action.save")}</button></div>
      </div>
      <div class="form-row">
        <div class="lbl">${t("settings.room_kind")}</div>
        <div><${Select} value=${room.kind} label=${t("settings.room_kind")}
          onChange=${(kind) => attempt(api("PATCH", `/rooms/${room.id}`, { kind }))}
          options=${["incubation", "pinning", "fruiting", "harvest", "storage", "corridor", "other"].map((kind) => ({ value: kind, label: t(`kind.${kind}`) }))} /></div>
      </div>
      <div class="form-row">
        <div class="lbl">${t("room.delete")}<span class="hint">${t("room.delete.hint")}</span></div>
        <div><button type="button" class="btn danger" onClick=${remove}><${Icon} name="trash-2" />${t("room.delete")}</button></div>
      </div>
    <//>
    ${changes ? html`<div class="savebar">
      <b>${t(changes === 1 ? "settings.change_one" : "settings.change_many", { n: changes })}</b>
      <input class="input grow" style=${{ minWidth: "160px", width: "auto" }} placeholder=${t("settings.comment_placeholder")}
        value=${comment} maxlength="500" onInput=${(e) => setComment(e.target.value)} aria-label=${t("settings.comment")} />
      <button type="button" class="btn" onClick=${() => setDraft(clone(detail.settings))}>${t("action.discard")}</button>
      <button type="button" class="btn primary" disabled=${busy || !isValid(draft)} onClick=${save}
        title=${isValid(draft) ? "" : t("settings.invalid")}>
        <${Icon} name="save" />${t("action.save")}
      </button>
    </div>` : null}
  </div>`;
}

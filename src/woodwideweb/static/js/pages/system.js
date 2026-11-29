import { ROLE_ICON } from "../climate.js";
import {
  Icon, METRICS, UNITS, ago, clone, cx, fmtBytes, fmtDateTime, fmtDuration, fmtMetric, hasNaN, html, lang, num, same, setLang,
  t,
  useEffect, useState,
} from "../lib.js";
import { api, attempt, disconnect, get, loadSession, setActor, toast, update, useStore } from "../store.js";
import { Card, Empty, NumberInput, Segmented, Select, Status, Switch, Tabs, ask } from "../ui.js";

const OUTPUT_ROLES = ["none", "humidifier", "fresh_air", "exhaust", "circulation", "light", "uv", "heater", "cooler",
  "dehumidifier", "manual"];
const SENSOR_ROLES = ["room", "inflow", "ambient", "none"];

function LabelInput({ value, placeholder, onSave, label }) {
  const [text, setText] = useState(value || "");
  useEffect(() => setText(value || ""), [value]);
  const commit = () => text.trim() !== (value || "") && onSave(text.trim());
  return html`<input class="input" style=${{ minWidth: "110px" }} value=${text} placeholder=${placeholder} maxlength="60"
    aria-label=${label} onInput=${(e) => setText(e.target.value)} onBlur=${commit}
    onKeyDown=${(e) => e.key === "Enter" && e.target.blur()} />`;
}

function DeviceCard({ device, rooms, single }) {
  const assigned = device.sensors.filter((x) => x.room_id !== null).length + device.outputs.filter((x) => x.room_id !== null).length;
  const [open, setOpen] = useState(single || assigned === 0);
  const roomOptions = [{ value: "", label: t("devices.unassigned") }, ...rooms.map((r) => ({ value: String(r.id), label: r.name }))];
  const patchSensor = (sensor, body) => attempt(api("PATCH", `/sensors/${sensor.id}`, body));
  const patchOutput = (output, body) => attempt(api("PATCH", `/outputs/${output.id}`, body));
  const roomValue = (value) => (value === "" ? null : Number(value));
  const assignAll = (value) => value && attempt(api("POST", `/devices/${device.id}/assign/${value}`), t("devices.assigned"));
  const remove = async () => {
    const text = t("devices.delete.text", { device: device.name });
    if (!(await ask({ title: t("devices.delete"), text, confirm: t("devices.delete"), danger: true }))) return;
    attempt(api("DELETE", `/devices/${device.id}`));
  };
  const watchdog = async () => {
    if (!(await ask({ title: t("devices.watchdog"), text: t("devices.watchdog.text"), confirm: t("devices.watchdog.start") }))) return;
    attempt(api("POST", `/devices/${device.id}/watchdog-test`));
  };
  const result = device.test_result;
  return html`<section class="card">
    <div class="card-head" style=${{ flexWrap: "wrap", paddingBottom: open ? 0 : "14px" }}>
      <button type="button" class="btn ghost sm icon-only" onClick=${() => setOpen(!open)} aria-expanded=${String(open)}
        aria-label=${t("devices.expand")}><${Icon} name=${open ? "chevron-down" : "chevron-right"} /></button>
      <h2 style=${{ marginRight: 0 }}>${device.name}</h2>
      <${Status} status=${device.online ? "ok" : "alarm"} pill label=${device.online ? t("devices.online") : t("devices.offline")} />
      <span class="muted small grow">
        ${t("devices.prefix")} <code>${device.prefix}</code> · ${t("devices.last_seen")} ${ago(device.last_seen)}
        · ${t("devices.interval", { s: num(device.interval_s, 1) })}
        · ${t("devices.summary", { sensors: device.sensors.length, outputs: device.outputs.length, assigned })}
      </span>
      <span style=${{ width: "270px" }}><${Select} value="" onChange=${assignAll} label=${t("devices.assign_all")}
        options=${[{ value: "", label: t("devices.assign_all") }, ...rooms.map((r) => ({ value: String(r.id), label: r.name }))]} /></span>
      <button type="button" class="btn sm" onClick=${watchdog} disabled=${Boolean(device.test) || !device.online}>
        <${Icon} name="shield-check" class="sm" />${t("devices.watchdog")}
      </button>
      <button type="button" class="btn ghost sm danger icon-only" onClick=${remove} aria-label=${t("devices.delete")}>
        <${Icon} name="trash-2" class="sm" /></button>
    </div>
    ${open ? html`<div class="card-body stack">
      <div class="row wrap">
        <span class="small muted">${t("devices.name")}</span>
        <span style=${{ width: "220px" }}><${LabelInput} value=${device.name === device.prefix ? "" : device.name}
          placeholder=${device.prefix} label=${t("devices.name")}
          onSave=${(name) => attempt(api("PATCH", `/devices/${device.id}`, { name }))} /></span>
      </div>
      ${device.test ? html`<div class="status st-warn"><${Icon} name="timer" />
        ${t("devices.watchdog.running", { s: device.test.elapsed_s, limit: device.test.limit_s })}</div>` : null}
      ${result && !device.test ? html`<div class=${cx("status", result.result === "ok" ? "st-ok" : "st-alarm")} style=${{ whiteSpace: "normal" }}>
        <${Icon} name=${result.result === "ok" ? "shield-check" : "triangle-alert"} />
        ${t(`devices.watchdog.${result.result}`, { s: result.seconds })} (${fmtDateTime(result.at)})
      </div>` : null}

      <h3>${t("devices.sensors")}</h3>
      ${device.sensors.length ? html`<div class="table-wrap"><table class="data">
        <thead><tr>
          <th>${t("devices.col.name")}</th><th>${t("devices.col.label")}</th><th class="r">${t("devices.col.values")}</th>
          <th class="r">${t("sensor.age")}</th><th>${t("devices.col.room")}</th><th>${t("sensor.role")}</th>
          <th>${t("devices.col.use")}</th>
        </tr></thead>
        <tbody>
          ${device.sensors.map((sensor) => html`<tr key=${sensor.id}>
            <td><code>${sensor.name}</code></td>
            <td><${LabelInput} value=${sensor.label === sensor.name ? "" : sensor.label} placeholder=${sensor.name}
              label=${t("devices.col.label")} onSave=${(label) => patchSensor(sensor, { label })} /></td>
            <td class="r nowrap live">${METRICS.filter((m) => sensor.values[m] !== null && sensor.values[m] !== undefined)
              .map((m) => `${fmtMetric(m, sensor.values[m])} ${UNITS[m]}`).join(" · ") || "–"}</td>
            <td class="r nowrap">${sensor.stale ? html`<${Status} status="nodata" label=${sensor.age_s === null ? "–" : fmtDuration(sensor.age_s)} />`
              : fmtDuration(sensor.age_s)}</td>
            <td><${Select} value=${sensor.room_id === null ? "" : String(sensor.room_id)} options=${roomOptions}
              label=${t("devices.col.room")} onChange=${(value) => patchSensor(sensor, { room_id: roomValue(value) })} /></td>
            <td><${Select} value=${sensor.role} label=${t("sensor.role")}
              options=${SENSOR_ROLES.map((role) => ({ value: role, label: t(`sensor_role.${role}`) }))}
              onChange=${(role) => patchSensor(sensor, { role })} /></td>
            <td class="nowrap">${METRICS.filter((m) => sensor.caps.includes(m)).map((m) => html`<label key=${m} class="row"
              style=${{ display: "inline-flex", gap: "4px", marginRight: "10px" }}>
              <input type="checkbox" checked=${sensor.use[m]} disabled=${sensor.role !== "room"}
                onChange=${(e) => patchSensor(sensor, { [`use_${m}`]: e.target.checked })} />${UNITS[m]}
            </label>`)}</td>
          </tr>`)}
        </tbody>
      </table></div>` : html`<p class="muted small">${t("devices.no_sensors")}</p>`}

      <h3>${t("devices.outputs")}</h3>
      ${device.outputs.length ? html`<div class="table-wrap"><table class="data">
        <thead><tr>
          <th>${t("devices.col.name")}</th><th>${t("devices.col.label")}</th><th class="r">${t("devices.col.state")}</th>
          <th>${t("devices.col.room")}</th><th>${t("devices.col.role")}</th><th>${t("devices.col.kind")}</th>
          <th>${t("devices.col.test")}</th>
        </tr></thead>
        <tbody>
          ${device.outputs.map((output) => html`<tr key=${output.id}>
            <td class="nowrap"><${Icon} name=${ROLE_ICON[output.role]} class="sm" /> <code>${output.name}</code></td>
            <td><${LabelInput} value=${output.label === output.name ? "" : output.label} placeholder=${output.name}
              label=${t("devices.col.label")} onSave=${(label) => patchOutput(output, { label })} /></td>
            <td class="r nowrap live">${output.reported === null ? "–" : `${num(output.reported / 10, 0)} %`}
              ${output.mismatch || output.silent ? html` <${Icon} name="triangle-alert" class="sm"
                title=${t(output.silent ? "output.silent_short" : "output.mismatch_short")} />` : null}</td>
            <td><${Select} value=${output.room_id === null ? "" : String(output.room_id)} options=${roomOptions}
              label=${t("devices.col.room")} onChange=${(value) => patchOutput(output, { room_id: roomValue(value) })} /></td>
            <td><${Select} value=${output.role} label=${t("devices.col.role")}
              options=${OUTPUT_ROLES.map((role) => ({ value: role, label: t(`role.${role}`) }))}
              onChange=${(role) => patchOutput(output, { role })} /></td>
            <td class="nowrap"><div class="row">
              <${Select} value=${output.kind} label=${t("devices.col.kind")}
                options=${[{ value: "switch", label: t("devices.kind.switch") }, { value: "pwm", label: t("devices.kind.pwm") }]}
                onChange=${(kind) => patchOutput(output, { kind })} />
              ${output.kind === "pwm" ? html`<${NumberInput} value=${output.on_level} unit="%" min=${1} max=${100}
                label=${t("output.level")}
                onChange=${(on_level) => Number.isFinite(on_level) && patchOutput(output, { on_level: Math.round(on_level) })} />` : null}
            </div></td>
            <td>${output.room_id !== null && output.role !== "none" ? html`<${Segmented} small value=${output.mode}
              label=${output.label} onChange=${(mode) => attempt(api("POST", `/outputs/${output.id}/mode`, { mode, minutes: mode === "auto" ? null : 5 }))}
              options=${[{ value: "auto", label: t("mode.auto") }, { value: "on", label: t("mode.on") }, { value: "off", label: t("mode.off") }]} />`
              : html`<span class="muted small">${t("devices.assign_first")}</span>`}</td>
          </tr>`)}
        </tbody>
      </table></div>` : html`<p class="muted small">${t("devices.no_outputs")}</p>`}
    </div>` : null}
  </section>`;
}

function Devices({ info }) {
  const state = useStore();
  const [name, setName] = useState("");
  if (!state) return null;
  const addRoom = async (event) => {
    event.preventDefault();
    if (await attempt(api("POST", "/rooms", { name: name.trim() }), t("devices.room_added"))) setName("");
  };
  const host = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname)
    ? `<${t("devices.connect.this_host")}>` : location.hostname;
  return html`<div class="stack" style=${{ gap: "16px" }}>
    <${Card} title=${t("devices.connect")}>
      <p class="small muted" style=${{ marginBottom: "10px" }}>${t("devices.connect.text")}</p>
      <dl class="kv">
        <dt>Broker URI</dt><dd><code>mqtt://${host}:1883</code></dd>
        <dt>${t("devices.connect.user")}</dt><dd>${info && info.config.mqtt_auth ? t("devices.connect.user_env") : t("devices.connect.anonymous")}</dd>
        <dt>Topic Prefix</dt><dd>${t("devices.connect.prefix")}</dd>
        <dt>Output Alive Timeout</dt><dd>${t("devices.connect.alive", { s: info ? num(info.config.alive_interval_s, 0) : "5" })}</dd>
      </dl>
    <//>
    ${state.devices.length
      ? state.devices.map((device) => html`<${DeviceCard} key=${device.id} device=${device} rooms=${state.rooms}
          single=${state.devices.length === 1} />`)
      : html`<div class="card"><${Empty} icon="unplug">${t("overview.no_devices.hint")}<//></div>`}
    <${Card} title=${t("devices.rooms")}>
      <form class="row wrap" onSubmit=${addRoom}>
        <input class="input grow" style=${{ width: "auto", minWidth: "200px" }} placeholder=${t("devices.room_name")} value=${name}
          maxlength="60" onInput=${(e) => setName(e.target.value)} aria-label=${t("devices.room_name")} />
        <button type="submit" class="btn" disabled=${!name.trim()}><${Icon} name="plus" />${t("devices.add_room")}</button>
      </form>
      <p class="hint" style=${{ marginTop: "8px" }}>${t("devices.rooms.hint")}</p>
    <//>
  </div>`;
}

function useSystemSettings(info, reload) {
  const [draft, setDraft] = useState(null);
  useEffect(() => {
    if (info) setDraft(clone(info.settings));
  }, [info]);
  const save = async () => {
    if (await attempt(api("PUT", "/system/settings", draft), t("settings.saved"))) reload();
  };
  return { draft, setDraft, save, dirty: Boolean(info && draft && !same(info.settings, draft)) && !hasNaN(draft) };
}

function Notify({ info, reload }) {
  const { draft, setDraft, save, dirty } = useSystemSettings(info, reload);
  const [testing, setTesting] = useState(false);
  if (!draft) return html`<${Empty} icon="refresh-cw">${t("app.loading")}<//>`;
  const n = draft.notify;
  const put = (key) => (value) => setDraft({ ...draft, notify: { ...n, [key]: value } });
  const text = (key, label, hint, type = "text") => html`<div class="form-row">
    <div class="lbl">${label}${hint ? html`<span class="hint">${hint}</span>` : null}</div>
    <div style=${{ flex: "1 1 260px" }}><input class="input" type=${type} value=${n[key]} aria-label=${label}
      autocomplete="off" onInput=${(e) => put(key)(e.target.value)} /></div>
  </div>`;
  const test = async () => {
    setTesting(true);
    const result = await attempt(api("POST", "/system/notify-test"));
    setTesting(false);
    if (!result) return;
    toast(result.ok ? t("notify.test_ok") : t("notify.test_failed", { error: result.error }), result.ok ? "info" : "error");
  };
  const priorities = [1, 2, 3, 4, 5].map((value) => ({ value: String(value), label: `${value} · ${t(`notify.priority.${value}`)}` }));
  return html`<div class="stack" style=${{ gap: "16px" }}>
    <${Card} title="ntfy">
      <p class="small muted" style=${{ marginBottom: "8px" }}>${t("notify.intro")}</p>
      <div class="form-row"><div class="lbl">${t("notify.enabled")}</div><div><${Switch} checked=${n.enabled} onChange=${put("enabled")} /></div></div>
      ${text("server", t("notify.server"), t("notify.server.hint"))}
      ${text("topic", t("notify.topic"), t("notify.topic.hint"))}
      ${text("token", t("notify.token"), t("notify.token.hint"), "password")}
      <div class="form-row"><div class="lbl">${t("notify.min_severity")}</div><div>
        <${Select} value=${n.min_severity} onChange=${put("min_severity")} label=${t("notify.min_severity")}
          options=${["info", "warning", "critical"].map((value) => ({ value, label: t(`severity.${value}`) }))} /></div></div>
      <div class="form-row"><div class="lbl">${t("notify.priority_critical")}</div><div>
        <${Select} value=${String(n.priority_critical)} onChange=${(v) => put("priority_critical")(Number(v))} options=${priorities}
          label=${t("notify.priority_critical")} /></div></div>
      <div class="form-row"><div class="lbl">${t("notify.priority_warning")}</div><div>
        <${Select} value=${String(n.priority_warning)} onChange=${(v) => put("priority_warning")(Number(v))} options=${priorities}
          label=${t("notify.priority_warning")} /></div></div>
      <div class="form-row"><div class="lbl">${t("notify.repeat")}<span class="hint">${t("notify.repeat.hint")}</span></div><div>
        <${NumberInput} value=${n.repeat_hours} onChange=${put("repeat_hours")} unit="h" min=${0} max=${168} label=${t("notify.repeat")} /></div></div>
      <div class="form-row"><div class="lbl">${t("notify.resolved")}</div><div><${Switch} checked=${n.notify_resolved} onChange=${put("notify_resolved")} /></div></div>
      <div class="row wrap" style=${{ justifyContent: "flex-end", marginTop: "12px" }}>
        ${info.health.notify_error ? html`<span class="status st-alarm grow" style=${{ whiteSpace: "normal" }}>
          <${Icon} name="triangle-alert" />${info.health.notify_error}</span>` : null}
        <button type="button" class="btn" disabled=${testing || dirty || !n.topic} onClick=${test}
          title=${dirty ? t("notify.save_first") : ""}><${Icon} name="bell" />${t("notify.test")}</button>
        <button type="button" class="btn primary" disabled=${!dirty} onClick=${save}><${Icon} name="save" />${t("action.save")}</button>
      </div>
    <//>
    <${Card} title=${t("notify.heartbeat")}>
      <p class="small muted">${info.config.heartbeat ? t("notify.heartbeat.on") : t("notify.heartbeat.off")}</p>
    <//>
  </div>`;
}

function Data({ info, reload }) {
  const { draft, setDraft, save, dirty } = useSystemSettings(info, reload);
  const [busy, setBusy] = useState(false);
  if (!draft) return html`<${Empty} icon="refresh-cw">${t("app.loading")}<//>`;
  const put = (key) => (value) => setDraft({ ...draft, [key]: value });
  const spread = (key) => (value) => setDraft({ ...draft, spread: { ...draft.spread, [key]: value } });
  const row = (label, hint, control) => html`<div class="form-row">
    <div class="lbl">${label}${hint ? html`<span class="hint">${hint}</span>` : null}</div><div>${control}</div></div>`;
  const backup = async () => {
    setBusy(true);
    await attempt(api("POST", "/system/backup"), t("data.backup_done"));
    setBusy(false);
    reload();
  };
  const storage = info.storage;
  return html`<div class="stack" style=${{ gap: "16px" }}>
    <${Card} title=${t("data.backups")} actions=${html`<button type="button" class="btn sm" disabled=${busy} onClick=${backup}>
      <${Icon} name="database" class="sm" />${t("data.backup_now")}</button>`}>
      <p class="small muted" style=${{ marginBottom: "8px" }}>
        ${t("data.backups.text", { hour: info.config.backup_hour, keep: info.config.backup_keep })}
      </p>
      ${storage.backups.length ? html`<div class="table-wrap"><table class="data">
        <thead><tr><th>${t("data.col.file")}</th><th>${t("data.col.created")}</th><th class="r">${t("data.col.size")}</th><th></th></tr></thead>
        <tbody>${storage.backups.map((item) => html`<tr key=${item.name}>
          <td><code>${item.name}</code></td><td class="num">${fmtDateTime(item.created_at)}</td>
          <td class="r">${fmtBytes(item.size)}</td>
          <td class="r"><a class="btn sm" href=${`api/system/backups/${item.name}`} download><${Icon} name="download" class="sm" />${t("action.download")}</a></td>
        </tr>`)}</tbody>
      </table></div>` : html`<p class="muted">${t("data.no_backups")}</p>`}
    <//>
    <${Card} title=${t("data.storage")}>
      <dl class="kv" style=${{ marginBottom: "10px" }}>
        <dt>${t("data.db_size")}</dt><dd>${fmtBytes(storage.db_bytes)}</dd>
        <dt>${t("data.disk_free")}</dt><dd>${fmtBytes(info.health.disk_free)}</dd>
        <dt>${t("data.since")}</dt><dd>${storage.first_rollup ? fmtDateTime(storage.first_rollup) : "–"}</dd>
        <dt>${t("data.sample")}</dt><dd>${t("data.sample.text", { s: info.config.sample_interval_s })}</dd>
      </dl>
      ${row(t("data.raw_days"), t("data.raw_days.hint"), html`<${NumberInput} value=${draft.raw_retention_days}
        onChange=${put("raw_retention_days")} unit=${t("unit.days")} min=${1} max=${3650} label=${t("data.raw_days")} />`)}
      ${row(t("data.rollup_days"), t("data.rollup_days.hint"), html`<${NumberInput} value=${draft.rollup_retention_days}
        onChange=${put("rollup_retention_days")} unit=${t("unit.days")} min=${0} max=${36500} label=${t("data.rollup_days")} />`)}
    <//>
    <${Card} title=${t("data.thresholds")}>
      ${row(t("data.fresh"), t("data.fresh.hint"), html`<${NumberInput} value=${draft.fresh_s} onChange=${put("fresh_s")} unit="s"
        min=${10} max=${3600} label=${t("data.fresh")} />`)}
      ${row(t("data.device_timeout"), t("data.device_timeout.hint"), html`<${NumberInput} value=${draft.device_timeout_s}
        onChange=${put("device_timeout_s")} unit="s" min=${5} max=${600} label=${t("data.device_timeout")} />`)}
      ${METRICS.map((metric) => row(t("data.spread", { metric: t(`metric.${metric}`) }), metric === "temperature" ? t("data.spread.hint") : null,
        html`<${NumberInput} value=${draft.spread[metric]} onChange=${spread(metric)} unit=${UNITS[metric]} min=${0.1}
          label=${t("data.spread", { metric: t(`metric.${metric}`) })} />`))}
    <//>
    ${dirty ? html`<div class="savebar"><span class="grow"><b>${t("profile.unsaved")}</b></span>
      <button type="button" class="btn" onClick=${() => setDraft(clone(info.settings))}>${t("action.discard")}</button>
      <button type="button" class="btn primary" onClick=${save}><${Icon} name="save" />${t("action.save")}</button></div>` : null}
  </div>`;
}

function Info({ info }) {
  const session = useStore((s) => s.session);
  const actor = useStore((s) => s.actor);
  const [name, setName] = useState(actor);
  const [theme, setTheme] = useState(localStorage.getItem("www.theme") || "auto");
  const [language, setLanguage] = useState(lang());
  const pickTheme = (value) => {
    setTheme(value);
    window.wwwTheme.set(value === "auto" ? null : value);
  };
  const pickLanguage = (value) => {
    setLang(value);
    setLanguage(value);
    update({ lang: value });
  };
  const logout = async () => {
    await attempt(api("POST", "/logout"));
    disconnect();
    loadSession();
  };
  const h = info ? info.health : null;
  const c = info ? info.config : null;
  return html`<div class="stack" style=${{ gap: "16px" }}>
    <${Card} title=${t("info.this_browser")}>
      <div class="form-row"><div class="lbl">${t("info.name")}<span class="hint">${t("info.name.hint")}</span></div>
        <div class="row"><input class="input" value=${name} maxlength="40" onInput=${(e) => setName(e.target.value)} aria-label=${t("info.name")} />
          <button type="button" class="btn" disabled=${name.trim() === actor} onClick=${() => setActor(name.trim())}>${t("action.save")}</button></div></div>
      <div class="form-row"><div class="lbl">${t("info.language")}</div>
        <div><${Segmented} value=${language} onChange=${pickLanguage} label=${t("info.language")}
          options=${[{ value: "de", label: "Deutsch" }, { value: "en", label: "English" }]} /></div></div>
      <div class="form-row"><div class="lbl">${t("info.theme")}</div>
        <div><${Segmented} value=${theme} onChange=${pickTheme} label=${t("info.theme")} options=${[
          { value: "auto", label: t("info.theme.auto") }, { value: "light", label: t("info.theme.light") },
          { value: "dark", label: t("info.theme.dark") }]} /></div></div>
      ${session && session.required ? html`<div class="form-row"><div class="lbl">${t("info.session")}</div>
        <div><button type="button" class="btn" onClick=${logout}><${Icon} name="log-out" />${t("info.logout")}</button></div></div>` : null}
    <//>
    ${h ? html`<${Card} title=${t("info.server")}>
      <dl class="kv">
        <dt>Version</dt><dd>${h.version}</dd>
        <dt>${t("info.uptime")}</dt><dd>${fmtDuration(h.uptime_s)}</dd>
        <dt>${t("info.control")}</dt><dd><${Status} status=${h.ok ? "ok" : "alarm"}
          label=${t("info.control.text", { s: num(h.tick_age_s, 1), every: num(c.control_interval_s, 0) })} /></dd>
        <dt>MQTT</dt><dd><${Status} status=${h.mqtt ? "ok" : "alarm"}
          label=${`${c.mqtt_host}:${c.mqtt_port}${h.mqtt ? "" : ` · ${h.mqtt_error || t("info.disconnected")}`}`} /></dd>
        <dt>${t("info.mqtt_auth")}</dt><dd>${c.mqtt_auth ? t("value.on") : html`<${Status} status="warn" label=${t("info.open")} />`}</dd>
        <dt>${t("info.web_auth")}</dt><dd>${c.web_auth ? t("value.on") : html`<${Status} status="warn" label=${t("info.open")} />`}</dd>
        <dt>${t("info.alive")}</dt><dd>${t("info.alive.text", { alive: num(c.alive_interval_s, 0), refresh: num(c.refresh_interval_s, 0) })}</dd>
        <dt>${t("info.shutdown")}</dt><dd>${t(`info.shutdown.${c.shutdown_outputs}`)}</dd>
        <dt>${t("info.timezone")}</dt><dd>${h.timezone}</dd>
        <dt>${t("info.errors")}</dt><dd>${t("info.errors.text", { db: h.db_errors, tick: h.tick_errors, bad: h.bad_messages })}</dd>
        <dt>${t("data.backups")}</dt><dd>${h.backup_error ? html`<${Status} status="alarm" label=${h.backup_error} />` : h.last_backup || "–"}</dd>
      </dl>
    <//>` : null}
  </div>`;
}

export function SystemPage({ tab }) {
  const [info, setInfo] = useState(null);
  const [version, setVersion] = useState(0);
  const current = ["devices", "notify", "data", "info"].includes(tab) ? tab : "devices";
  useEffect(() => {
    get("/system").then(setInfo).catch(() => {});
  }, [version, current]);
  const reload = () => setVersion((v) => v + 1);
  return html`<div>
    <div class="page-head"><h1>${t("nav.system")}</h1></div>
    <${Tabs} value=${current} onChange=${(value) => (location.hash = `#/system/${value}`)} options=${[
      { value: "devices", label: t("system.tab.devices") }, { value: "notify", label: t("system.tab.notify") },
      { value: "data", label: t("system.tab.data") }, { value: "info", label: t("system.tab.info") },
    ]} />
    ${current === "devices" ? html`<${Devices} info=${info} />` : null}
    ${current === "notify" ? html`<${Notify} info=${info} reload=${reload} />` : null}
    ${current === "data" ? html`<${Data} info=${info} reload=${reload} />` : null}
    ${current === "info" ? html`<${Info} info=${info} />` : null}
  </div>`;
}

import { Icon, METRICS, METRIC_ICON, UNITS, cx, fmtDuration, fmtMetric, fmtTime, html, num, t, withUnit } from "./lib.js";
import { STATUS_ICON, Status } from "./ui.js";

export const ROLE_ICON = {
  humidifier: "waves", dehumidifier: "droplet", fresh_air: "wind", exhaust: "air-vent", circulation: "fan",
  light: "lightbulb", uv: "zap", heater: "flame", cooler: "snowflake", manual: "hand", none: "circle-dashed",
  ventilation: "wind",
};
const ROLE_METRIC = {
  humidifier: "humidity", dehumidifier: "humidity", heater: "temperature", cooler: "temperature",
  fresh_air: "co2", exhaust: "co2",
};
const RAISING = new Set(["humidifier", "heater"]);

export function metricClass(status) {
  if (status === "ok") return "ok";
  if (status === "low" || status === "high") return "warn";
  if (status === "alarm_low" || status === "alarm_high") return "alarm";
  if (status === "nodata") return "nodata";
  return "neutral";
}

export function BandMeter({ m, scale }) {
  const lo = Math.min(m.alarm_low ?? m.low, m.low);
  const hi = Math.max(m.alarm_high ?? m.high, m.high);
  const pad = Math.max((hi - lo) * 0.15, (m.high - m.low) * 0.3);
  const d0 = lo - pad;
  const d1 = hi + pad;
  const pos = (v) => `${Math.min(100, Math.max(0, ((v - d0) / (d1 - d0)) * 100))}%`;
  const width = `${((m.high - m.low) / (d1 - d0)) * 100}%`;
  const status = metricClass(m.status);
  const off = !m.enabled;
  return html`<div>
    <div class=${cx("meter", off && "off", `st-${status}`)} role="img"
      aria-label=${t("meter.aria", { low: m.low, high: m.high })}>
      <span class="band" style=${{ left: pos(m.low), width }}></span>
      ${!off && m.alarm_low !== null ? html`<span class="limit" style=${{ left: pos(m.alarm_low) }}></span>` : null}
      ${!off && m.alarm_high !== null ? html`<span class="limit" style=${{ left: pos(m.alarm_high) }}></span>` : null}
      ${m.value !== null ? html`<span class="mark live" style=${{ left: pos(m.value) }}></span>` : null}
    </div>
    ${scale ? html`<div class="meter-scale" style=${{ marginTop: "5px" }}>
      <span>${m.alarm_low !== null ? `${t("meter.alarm")} ${fmtMetric(scale, m.alarm_low)}` : ""}</span>
      <span>${t("meter.target")} ${fmtMetric(scale, m.low)}–${fmtMetric(scale, m.high)} ${UNITS[scale]}</span>
      <span>${m.alarm_high !== null ? `${t("meter.alarm")} ${fmtMetric(scale, m.alarm_high)}` : ""}</span>
    </div>` : null}
  </div>`;
}

export function MetricTile({ metric, m, compact }) {
  const status = metricClass(m.status);
  const value = html`<span class="value live">${fmtMetric(metric, m.value)}<small>${UNITS[metric]}</small></span>`;
  if (compact) {
    return html`<div class="metric compact" title=${`${t(`metric.${metric}`)}: ${t(`mstatus.${m.status}`)}`}>
      <${Icon} name=${METRIC_ICON[metric]} />${value}
      ${m.enabled ? html`<${BandMeter} m=${m} />` : html`<span class="muted small">${t("mstatus.neutral")}</span>`}
      ${m.enabled ? html`<span class="muted small num nowrap" title=${t("meter.target")}>
        ${fmtMetric(metric, m.low)}–${fmtMetric(metric, m.high)}</span>` : html`<span></span>`}
    </div>`;
  }
  return html`<div class="metric">
    <span class="label"><${Icon} name=${METRIC_ICON[metric]} class="sm" />${t(`metric.${metric}`)}</span>
    ${value}
    ${m.enabled ? html`<${BandMeter} m=${m} scale=${metric} />` : null}
    <div class="row spread small">
      <${Status} status=${status} label=${t(`mstatus.${m.status}`)} />
      <span class="muted">${m.sources
        ? t("metric.sources", { valid: m.valid, total: m.sources }) + (m.valid > 1 ? ` · ±${fmtMetric(metric, m.spread / 2)}` : "")
        : ""}</span>
    </div>
  </div>`;
}

export function reasonText(output) {
  const r = output.reason;
  if (!r) return output.role === "none" ? t("reason.unassigned") : "";
  const metric = ROLE_METRIC[output.role];
  const q = (v) => (metric ? withUnit(metric, v) : num(v, 1));
  const until = r.until ? ` ${t("reason.until", { time: fmtTime(r.until) })}` : "";
  switch (r.code) {
    case "below": return t("reason.below", { value: q(r.value), on: q(r.on), off: q(r.off) });
    case "above": return t("reason.above", { value: q(r.value), on: q(r.on), off: q(r.off) });
    case "satisfied":
      return t(RAISING.has(output.role) ? "reason.satisfied_raise" : "reason.satisfied_lower", { value: q(r.value), on: q(r.on) });
    case "co2_high": return t("reason.co2_high", { value: q(r.value), on: q(r.on), off: q(r.off) });
    case "idle": return r.value !== undefined && r.value !== null ? t("reason.idle_co2", { value: q(r.value), on: q(r.on) }) : t("reason.idle");
    case "cooling": return t("reason.cooling", { value: withUnit("temperature", r.value), inflow: withUnit("temperature", r.inflow) });
    case "heating": return t("reason.heating", { value: withUnit("temperature", r.value), inflow: withUnit("temperature", r.inflow) });
    case "interval":
      return t("reason.interval", {
        on: r.on_s !== undefined ? fmtDuration(r.on_s) : fmtDuration(r.on_min * 60), every: fmtDuration(r.every_min * 60),
      });
    case "schedule":
      return t("reason.schedule", {
        from: r.from, length: r.hours !== undefined ? fmtDuration(r.hours * 3600) : fmtDuration(r.minutes * 60),
      });
    case "max_run_pause": return t("reason.max_run_pause", { d: fmtDuration(r.remaining_s) });
    case "min_switch": return t("reason.min_switch", { d: fmtDuration(r.remaining_s) });
    case "manual_on": return t("reason.manual_on") + until;
    case "manual_off": return t("reason.manual_off") + until;
    default: return t(`reason.${r.code}`);
  }
}

export function outputFault(output) {
  if (!output.online) return t("output.offline");
  if (output.silent) return t("output.silent");
  if (output.mismatch) return t("output.mismatch", { want: num(output.mismatch.want / 10, 0), have: num(output.mismatch.have / 10, 0) });
  return null;
}

export function OutputChip({ output }) {
  const fault = outputFault(output);
  const label = t(`role.${output.role}`);
  const title = `${output.label}: ${reasonText(output)}${fault ? ` · ${fault}` : ""}`;
  return html`<span class=${cx("chip live", output.on && "on", output.mode !== "auto" && "manual", fault && "fault")} title=${title}>
    <${Icon} name=${ROLE_ICON[output.role]} class="sm" />${label}
    ${output.mode !== "auto" ? html`<${Icon} name="hand" class="sm" title=${t("output.manual")} />` : null}
    ${fault ? html`<${Icon} name="triangle-alert" class="sm" title=${fault} />` : null}
  </span>`;
}

function distinctRoles(outputs) {
  const seen = new Map();
  for (const output of outputs) {
    const key = output.role === "exhaust" || output.role === "fresh_air" ? "ventilation" : output.role;
    const entry = seen.get(key);
    if (!entry) seen.set(key, { ...output, role: key });
    else {
      entry.on = entry.on || output.on;
      entry.mismatch = entry.mismatch || output.mismatch;
      entry.silent = entry.silent || output.silent;
      entry.online = entry.online && output.online;
      if (output.mode !== "auto") entry.mode = output.mode;
    }
  }
  return [...seen.values()];
}

export function OutputChips({ outputs }) {
  const items = distinctRoles(outputs.filter((o) => o.role !== "manual" || o.on));
  if (!items.length) return null;
  return html`<div class="chips">${items.map((o) => html`<${OutputChip} key=${o.role} output=${o} />`)}</div>`;
}

export function FloorPlan({ rooms, selected }) {
  const placed = rooms.filter((r) => r.layout.w && r.layout.h);
  if (!placed.length) return null;
  const x0 = Math.min(...placed.map((r) => r.layout.x));
  const y0 = Math.min(...placed.map((r) => r.layout.y));
  const width = Math.max(...placed.map((r) => r.layout.x + r.layout.w)) - x0;
  const height = Math.max(...placed.map((r) => r.layout.y + r.layout.h)) - y0;
  const pct = (value, total) => `${(value / total) * 100}%`;
  return html`<div class="plan" style=${{ aspectRatio: `${width} / ${height}` }} role="group" aria-label=${t("overview.plan")}>
    ${placed.map((room) => {
      const { x, y, w, h } = room.layout;
      const narrow = w / h < 0.3;
      const tight = !narrow && w / width < 0.36;
      const on = distinctRoles(room.outputs.filter((o) => o.on));
      const shown = METRICS.filter((metric) => room.metrics[metric].status !== "absent").slice(0, narrow ? 2 : 3);
      const style = { left: pct(x - x0, width), top: pct(y - y0, height), width: pct(w, width), height: pct(h, height) };
      return html`<a
        key=${room.id}
        class=${cx("room", `st-${room.status}`, narrow && "narrow", tight && "tight", selected === room.id && "selected")}
        style=${style}
        href=${`#/room/${room.id}`}
        aria-label=${`${room.name}: ${t(`status.${room.status}`)}`}
      >
        <span class="rname"><${Icon} name=${STATUS_ICON[room.status]} /><span>${room.name.replaceAll("/", "/\u200b")}</span></span>
        <span class="vals live">
          ${shown.map((metric) => html`<span key=${metric}>
            ${fmtMetric(metric, room.metrics[metric].value)}<small> ${UNITS[metric]}</small>
          </span>`)}
        </span>
        ${narrow ? null : html`<span class="acts live">
          ${on.map((o) => html`<${Icon} key=${o.role} name=${ROLE_ICON[o.role]} title=${t(`role.${o.role}`)} />`)}
        </span>`}
      </a>`;
    })}
  </div>`;
}

export function PhaseLine({ room }) {
  const phase = room.phase;
  if (!phase) return html`<span class="muted small">${t(`kind.${room.kind}`)}</span>`;
  const day = phase.day
    ? ` · ${phase.days ? t("phase.day_of", { day: phase.day, days: num(phase.days, 0) }) : t("phase.day", { day: phase.day })}`
    : "";
  return html`<span class="muted small">${phase.phase}${day}</span>`;
}

export function RoomCard({ room, alerts }) {
  const mine = alerts.filter((a) => a.room_id === room.id).slice(0, 2);
  const metrics = METRICS.filter((metric) => room.metrics[metric].status !== "absent");
  return html`<a class=${cx("card room-card", `st-${room.status}`)} href=${`#/room/${room.id}`}>
    <div class="head">
      <div class="grow"><h2>${room.name}</h2><${PhaseLine} room=${room} /></div>
      <${Status} status=${room.status} pill />
    </div>
    ${room.status === "unconfigured"
      ? html`<p class="muted small">${t("room.unconfigured")}</p>`
      : html`<div class="stack" style=${{ gap: "8px" }}>
          ${metrics.map((metric) => html`<${MetricTile} key=${metric} metric=${metric} m=${room.metrics[metric]} compact />`)}
        </div>`}
    <${OutputChips} outputs=${room.outputs} />
    ${mine.map((a) => html`<div key=${a.id} class=${cx("alert-line", a.severity === "critical" ? "st-alarm" : "st-warn")}>
      <${Icon} name=${a.severity === "critical" ? "siren" : "triangle-alert"} class="sm" /><span>${a.title}</span>
    </div>`)}
  </a>`;
}

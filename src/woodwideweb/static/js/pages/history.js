import { RangePicker, SLOTS, TimeChart, resolveRange, useSeries } from "../chart.js";
import { DIGITS, Icon, METRICS, UNITS, html, t, useState } from "../lib.js";
import { roomById, useStore } from "../store.js";
import { Empty, Select, Switch } from "../ui.js";
import { RoomCharts } from "./room.js";

function CompareCharts({ rooms, range, onRange }) {
  const lists = METRICS.map((metric) => rooms.filter((room) => room.metrics[metric].sources > 0));
  const items = METRICS.flatMap((metric, index) => lists[index].map((room) => `room:${room.id}:${metric}`));
  const { data, loading, error } = useSeries(items, range, 480);
  if (!items.length) return html`<${Empty} icon="chart-line">${t("history.no_rooms")}<//>`;
  if (error && !data) return html`<${Empty} icon="circle-alert">${error}<//>`;
  if (!data) return html`<${Empty} icon="refresh-cw">${t("chart.loading")}<//>`;
  return html`<div class="stack">
    ${METRICS.map((metric, index) => {
      const lines = lists[index]
        .map((room) => {
          const entry = data.byKey[`room:${room.id}:${metric}`];
          return entry && { key: `r${room.id}`, label: room.name, color: SLOTS[rooms.indexOf(room) % SLOTS.length], avg: entry.avg };
        })
        .filter(Boolean);
      if (!lines.length) return null;
      return html`<${TimeChart} key=${metric} title=${t(`metric.${metric}`)} unit=${UNITS[metric]} digits=${DIGITS[metric]}
        t=${data.t} lines=${lines} range=${[data.from, data.to]} height=${250} syncKey="compare"
        onZoom=${(from, to) => onRange({ from, to })} loading=${loading} />`;
    })}
  </div>`;
}

export function HistoryPage({ query }) {
  const state = useStore();
  const [range, setRange] = useState({ preset: "24h" });
  const [showSensors, setShowSensors] = useState(false);
  const [choice, setChoice] = useState(query.room || "");
  if (!state) return html`<${Empty} icon="refresh-cw">${t("app.loading")}<//>`;
  const rooms = state.rooms;
  const measured = rooms.filter((room) => room.sensors.length);
  const selected = choice === "all" ? null : roomById(state, choice) || measured[0] || null;
  const value = choice === "all" || !selected ? "all" : String(selected.id);
  const [from, to] = resolveRange(range);
  const link = (kind, ids, source) => `api/export.csv?kind=${kind}&ids=${ids.join(",")}&from=${from}&to=${to}&source=${source}`;
  const roomIds = selected ? [selected.id] : rooms.map((room) => room.id);
  const sensorIds = selected ? selected.sensors.map((sensor) => sensor.id) : [];
  const long = to - from > 14 * 86400;
  return html`<div class="stack" style=${{ gap: "16px" }}>
    <div class="page-head"><h1>${t("nav.history")}</h1></div>
    <div class="toolbar">
      <${RangePicker} range=${range} onChange=${setRange} presets=${["1h", "6h", "24h", "7d", "30d", "90d"]} />
      <span style=${{ width: "220px" }}>
        <${Select} value=${value} onChange=${setChoice} label=${t("history.room")} options=${[
          ...rooms.map((room) => ({ value: String(room.id), label: room.name })),
          { value: "all", label: t("history.compare") },
        ]} />
      </span>
      ${selected ? html`<${Switch} checked=${showSensors} onChange=${setShowSensors} label=${t("chart.sensors")} />` : null}
      <span class="grow"></span>
      <a class="btn" href=${link("room", roomIds, long ? "rollup" : "raw")} download>
        <${Icon} name="file-down" />${t("history.export_rooms")}
      </a>
      ${sensorIds.length ? html`<a class="btn" href=${link("sensor", sensorIds, long ? "rollup" : "raw")} download>
        <${Icon} name="file-down" />${t("history.export_sensors")}
      </a>` : null}
    </div>
    <p class="hint">${t("history.hint")}</p>
    ${selected
      ? html`<${RoomCharts} key=${selected.id} room=${selected} range=${range} onRange=${setRange} showSensors=${showSensors}
          height=${250} />`
      : html`<${CompareCharts} rooms=${rooms} range=${range} onRange=${setRange} />`}
  </div>`;
}

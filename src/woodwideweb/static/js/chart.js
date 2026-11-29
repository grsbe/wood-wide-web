import uPlot from "../vendor/uplot.js";
import {
  Icon, cssVar, cx, fmtDateTime, fmtDay, fmtTime, getTimezone, html, num, t, useEffect, useLayoutEffect, useRef,
  useState, useTheme,
} from "./lib.js";
import { get } from "./store.js";
import { Segmented } from "./ui.js";

export const SLOTS = ["--s1", "--s2", "--s3", "--s4", "--s5", "--s6", "--s7", "--s8"];
export const PRESETS = { "1h": 3600, "6h": 21600, "24h": 86400, "7d": 604800, "30d": 2592000, "90d": 7776000 };
const Y_AXIS = 52;
const PAD_RIGHT = 14;
const FONT = '11px system-ui, -apple-system, "Segoe UI", sans-serif';

export function resolveRange(range) {
  if (range.preset) {
    const to = Math.floor(Date.now() / 1000);
    return [to - PRESETS[range.preset], to];
  }
  return [range.from, range.to];
}

export function useSeries(items, range, points = 600) {
  const [result, setResult] = useState({ data: null, loading: true, error: null });
  const key = items.join(",");
  useEffect(() => {
    if (!key) {
      setResult({ data: null, loading: false, error: null });
      return undefined;
    }
    let live = true;
    const load = () => {
      const [from, to] = resolveRange(range);
      setResult((previous) => ({ ...previous, loading: true }));
      get(`/series?items=${encodeURIComponent(key)}&from=${from}&to=${to}&points=${points}`)
        .then((data) => {
          if (!live) return;
          const byKey = {};
          for (const entry of data.series) byKey[`${entry.kind}:${entry.id}:${entry.metric}`] = entry;
          setResult({ data: { ...data, from, to, byKey }, loading: false, error: null });
        })
        .catch((error) => live && setResult((previous) => ({ ...previous, loading: false, error: error.message })));
    };
    load();
    const timer = range.preset ? setInterval(load, Math.min(60000, Math.max(15000, PRESETS[range.preset] * 5))) : null;
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [key, range.preset, range.from, range.to, points]);
  return result;
}

export function RangePicker({ range, onChange, presets = ["1h", "6h", "24h", "7d", "30d"] }) {
  const options = presets.map((value) => ({ value, label: t(`range.${value}`) }));
  return html`<div class="row wrap">
    <${Segmented} value=${range.preset || null} options=${options} onChange=${(preset) => onChange({ preset })}
      label=${t("range.label")} />
    ${range.preset ? null : html`<span class="tag">
      ${fmtDateTime(range.from)} – ${fmtDateTime(range.to)}
      <button type="button" class="btn ghost sm icon-only" onClick=${() => onChange({ preset: "24h" })}
        aria-label=${t("range.reset")}><${Icon} name="x" class="sm" /></button>
    </span>`}
  </div>`;
}

function rgba(hex, opacity) {
  const value = parseInt(hex.replace("#", ""), 16);
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${opacity})`;
}

function xTicks(u, splits, axisIndex, foundSpace, foundIncrement) {
  let lastDay = null;
  return splits.map((seconds) => {
    const day = fmtDay(seconds);
    if (foundIncrement >= 86400) return day;
    const label = day === lastDay ? fmtTime(seconds) : `${fmtTime(seconds)}\n${day}`;
    lastDay = day;
    return label;
  });
}

function build(props, visible, rangeRef, tip, container) {
  const { t: xs, band, digits = 1, height = 210, syncKey, onZoom } = props;
  const ink2 = cssVar("--ink-2");
  const grid = cssVar("--grid");
  const surface = cssVar("--surface");
  const hidden = { stroke: "transparent", width: 0, points: { show: false } };
  const data = [xs];
  const series = [{}];
  const bands = [];
  const rows = [];
  if (band) {
    data.push(band.high, band.low);
    series.push({ ...hidden }, { ...hidden });
    bands.push({ series: [1, 2], fill: rgba(cssVar("--neutral"), 0.2) });
  }
  for (const line of visible) {
    const color = cssVar(line.color);
    if (line.min && line.max) {
      data.push(line.max, line.min);
      series.push({ ...hidden }, { ...hidden });
      bands.push({ series: [data.length - 2, data.length - 1], fill: rgba(color, 0.12) });
    }
    data.push(line.avg);
    const samples = line.avg.reduce((count, value) => count + (value !== null), 0);
    series.push({ label: line.label, stroke: color, width: 2, points: { show: samples < 3, size: 6 }, spanGaps: false });
    rows.push({ index: data.length - 1, color, label: line.label });
  }
  const isLine = new Set(rows.map((row) => row.index));
  const timezone = getTimezone();
  const options = {
    width: Math.max(120, container.clientWidth),
    height,
    padding: [10, PAD_RIGHT, 0, 0],
    legend: { show: false },
    tzDate: timezone ? (seconds) => uPlot.tzDate(new Date(seconds * 1000), timezone) : undefined,
    cursor: {
      y: false,
      drag: { x: Boolean(onZoom), y: false, setScale: false },
      sync: syncKey ? { key: syncKey } : undefined,
      points: {
        size: (u, index) => (isLine.has(index) ? 10 : 0),
        width: 2,
        stroke: () => surface,
        fill: (u, index) => series[index].stroke,
      },
    },
    scales: {
      x: { time: true, range: () => rangeRef.current },
      y: {
        range: (u, min, max) => {
          if (min === null || max === null) return [0, 1];
          const pad = Math.max((max - min) * 0.12, Math.abs(max) * 0.01, 0.5 / 10 ** digits);
          return [min - pad, max + pad];
        },
      },
    },
    axes: [
      { stroke: ink2, font: FONT, size: 38, space: 64, values: xTicks, grid: { stroke: grid, width: 1 },
        ticks: { show: false } },
      { stroke: ink2, font: FONT, size: Y_AXIS, values: (u, ticks) => ticks.map((v) => num(v, digits)),
        grid: { stroke: grid, width: 1 }, ticks: { show: false } },
    ],
    series,
    bands,
    hooks: {
      setCursor: [
        (u) => {
          const { idx, left } = u.cursor;
          if (idx === null || idx === undefined || left === undefined || left < 0) {
            tip.style.display = "none";
            return;
          }
          const when = document.createElement("div");
          when.className = "when";
          when.textContent = fmtDateTime(u.data[0][idx]);
          const lines = rows.map((row) => {
            const element = document.createElement("div");
            element.className = "line";
            const key = document.createElement("span");
            key.className = "key";
            key.style.background = row.color;
            const value = document.createElement("b");
            const raw = u.data[row.index][idx];
            value.textContent = raw === null || raw === undefined ? "–" : `${num(raw, digits)} ${props.unit || ""}`;
            const name = document.createElement("span");
            name.className = "name";
            name.textContent = row.label;
            element.append(key, value, name);
            return element;
          });
          if (band && band.low[idx] !== null && band.low[idx] !== undefined) {
            const element = document.createElement("div");
            element.className = "line name";
            element.textContent = `${t("chart.target")} ${num(band.low[idx], digits)}–${num(band.high[idx], digits)}`;
            lines.push(element);
          }
          tip.replaceChildren(when, ...lines);
          tip.style.display = "block";
          const x = u.over.offsetLeft + left;
          const flip = x + tip.offsetWidth + 16 > container.clientWidth;
          tip.style.left = `${flip ? x - tip.offsetWidth - 12 : x + 12}px`;
          tip.style.top = `${u.over.offsetTop + 6}px`;
        },
      ],
      setSelect: [
        (u) => {
          if (!onZoom || u.select.width < 6) return;
          const from = Math.floor(u.posToVal(u.select.left, "x"));
          const to = Math.ceil(u.posToVal(u.select.left + u.select.width, "x"));
          u.setSelect({ left: 0, top: 0, width: 0, height: 0 }, false);
          if (to - from >= 60) onZoom(from, to);
        },
      ],
    },
  };
  return new uPlot(options, data, container);
}

export function TimeChart(props) {
  const { t: xs, lines, band, unit, digits = 1, height = 210, range, loading, title, actions } = props;
  const container = useRef();
  const plot = useRef();
  const rangeRef = useRef(range);
  rangeRef.current = range;
  const theme = useTheme();
  const [off, setOff] = useState([]);
  const [table, setTable] = useState(false);
  const visible = lines.filter((line) => !off.includes(line.key));
  const shape = JSON.stringify([
    theme, height, digits, unit, Boolean(band), Boolean(props.onZoom), props.syncKey, getTimezone(), table,
    visible.map((line) => [line.key, line.label, line.color, Boolean(line.min)]),
  ]);
  const hasData = lines.some((line) => line.avg.some((value) => value !== null));

  useLayoutEffect(() => {
    if (table || !container.current) return undefined;
    const tip = document.createElement("div");
    tip.className = "chart-tip";
    tip.style.display = "none";
    const instance = build(props, visible, rangeRef, tip, container.current);
    container.current.appendChild(tip);
    plot.current = instance;
    const observer = new ResizeObserver(() => {
      const width = container.current ? container.current.clientWidth : 0;
      if (width > 0 && Math.abs(width - instance.width) > 1) instance.setSize({ width, height });
    });
    observer.observe(container.current);
    const hide = () => (tip.style.display = "none");
    container.current.addEventListener("mouseleave", hide);
    return () => {
      observer.disconnect();
      instance.destroy();
      tip.remove();
      plot.current = null;
    };
  }, [shape]);

  useEffect(() => {
    if (!plot.current || table) return;
    const data = [xs];
    if (band) data.push(band.high, band.low);
    for (const line of visible) {
      if (line.min && line.max) data.push(line.max, line.min);
      data.push(line.avg);
    }
    plot.current.setData(data);
  }, [xs, lines, band, range && range[0], range && range[1]]);

  const toggle = (key) => setOff((current) => (current.includes(key) ? current.filter((k) => k !== key) : [...current, key]));
  return html`<section class="card chart-card">
    <div class="card-head">
      <h2>${title}${unit ? html` <span class="muted small">(${unit})</span>` : null}</h2>
      ${actions}
      <button type="button" class="btn ghost sm icon-only" aria-pressed=${String(table)} onClick=${() => setTable(!table)}
        title=${t("chart.table")} aria-label=${t("chart.table")}><${Icon} name="table-2" /></button>
    </div>
    <div class="card-body">
      ${lines.length > 1 || band ? html`<div class="legend">
        ${lines.length > 1 ? lines.map((line) => html`<button type="button" key=${line.key}
          class=${cx(off.includes(line.key) && "off")} onClick=${() => toggle(line.key)}>
          <span class="key" style=${{ background: `var(${line.color})` }}></span>${line.label}
        </button>`) : null}
        ${band ? html`<span class="row" style=${{ gap: "6px" }}>
          <span class="key box" style=${{ background: "var(--neutral)" }}></span>${t("chart.target")}
        </span>` : null}
      </div>` : null}
      ${table
        ? html`<${DataTable} xs=${xs} lines=${lines} digits=${digits} />`
        : html`<div class=${cx("chart", loading && "loading")} ref=${container} style=${{ height: `${height}px` }}>
            ${hasData ? null : html`<div class="chart-empty" style=${{ position: "absolute", inset: 0, zIndex: 2 }}>
              ${loading ? t("chart.loading") : t("chart.empty")}
            </div>`}
          </div>`}
    </div>
  </section>`;
}

function DataTable({ xs, lines, digits }) {
  const rows = [];
  for (let i = xs.length - 1; i >= 0 && rows.length < 300; i--) {
    if (lines.some((line) => line.avg[i] !== null)) rows.push(i);
  }
  if (!rows.length) return html`<div class="chart-empty" style=${{ height: "120px" }}>${t("chart.empty")}</div>`;
  return html`<div class="table-wrap" style=${{ maxHeight: "320px", overflowY: "auto" }}>
    <table class="data">
      <thead><tr><th>${t("chart.time")}</th>${lines.map((line) => html`<th class="r" key=${line.key}>${line.label}</th>`)}</tr></thead>
      <tbody>
        ${rows.map((i) => html`<tr key=${i}>
          <td class="num">${fmtDateTime(xs[i])}</td>
          ${lines.map((line) => html`<td class="r" key=${line.key}>${num(line.avg[i], digits)}</td>`)}
        </tr>`)}
      </tbody>
    </table>
  </div>`;
}

function Strip({ xs, values, range, step }) {
  const canvas = useRef();
  const theme = useTheme();
  useEffect(() => {
    const element = canvas.current;
    if (!element) return undefined;
    const draw = () => {
      const ratio = window.devicePixelRatio || 1;
      const width = (element.width = Math.max(1, Math.round(element.clientWidth * ratio)));
      const heightPx = (element.height = Math.max(1, Math.round(element.clientHeight * ratio)));
      const context = element.getContext("2d");
      context.clearRect(0, 0, width, heightPx);
      context.fillStyle = cssVar("--accent");
      const [from, to] = range;
      const scale = width / (to - from);
      for (let i = 0; i < xs.length; i++) {
        const value = values[i];
        if (!value) continue;
        context.globalAlpha = 0.25 + (0.75 * Math.min(1000, value)) / 1000;
        const left = (xs[i] - step - from) * scale;
        context.fillRect(Math.floor(left), 0, Math.max(1, Math.ceil(step * scale)), heightPx);
      }
    };
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(element);
    return () => observer.disconnect();
  }, [xs, values, range[0], range[1], theme]);
  return html`<canvas ref=${canvas}></canvas>`;
}

export function OutputStrips({ t: xs, range, step, items, title, loading }) {
  if (!items.length) return null;
  return html`<section class="card chart-card">
    <div class="card-head"><h2>${title} <span class="muted small">(${t("chart.duty")})</span></h2></div>
    <div class=${cx("card-body", loading && "loading")}>
      ${items.map((item) => {
        const valid = item.values.filter((value) => value !== null);
        const duty = valid.length ? valid.reduce((sum, value) => sum + value, 0) / valid.length / 10 : null;
        return html`<div key=${item.key} style=${{ padding: "4px 0" }}>
          <div class="row spread small" style=${{ padding: `0 ${PAD_RIGHT}px 2px ${Y_AXIS}px` }}>
            <span style=${{ fontWeight: 600 }}>${item.label}</span>
            <span class="muted num">${duty === null ? "–" : `${num(duty, 0)} %`}</span>
          </div>
          <div style=${{ padding: `0 ${PAD_RIGHT}px 0 ${Y_AXIS}px` }}>
            <div class="strip-bar"><${Strip} xs=${xs} values=${item.values} range=${range} step=${step} /></div>
          </div>
        </div>`;
      })}
    </div>
  </section>`;
}

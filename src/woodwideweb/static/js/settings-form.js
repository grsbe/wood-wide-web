import { Icon, METRIC_ICON, UNITS, cx, fmtMetric, html, same, t } from "./lib.js";
import { NumberInput, Select, Switch } from "./ui.js";

const get = (object, path) => path.split(".").reduce((value, key) => (value == null ? value : value[key]), object);

function set(object, path, value) {
  const [head, ...rest] = path.split(".");
  return { ...object, [head]: rest.length ? set(object[head], rest.join("."), value) : value };
}

function addMinutes(time, minutes) {
  const [h, m] = time.split(":").map(Number);
  const total = (((h * 60 + m + Math.round(minutes)) % 1440) + 1440) % 1440;
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

function switching(metric, band) {
  const quarter = (band.high - band.low) / 4;
  const q = (v) => `${fmtMetric(metric, v)} ${UNITS[metric]}`;
  return { raiseOn: q(band.low + quarter), lowerOn: q(band.high - quarter), mid: q((band.low + band.high) / 2) };
}

const MIN_WIDTH = { temperature: 0.4, humidity: 1, co2: 40 };

/** Mirrors the checks of the server so that mistakes are explained before saving. */
export function validateSettings(s) {
  const problems = {};
  const add = (section, text) => {
    if (!(problems[section] || []).includes(text)) problems[section] = [...(problems[section] || []), text];
  };
  for (const [section, values] of Object.entries(s)) {
    if (Object.values(values).some((value) => typeof value === "number" && Number.isNaN(value))) {
      add(section, t("set.error.number"));
    }
  }
  for (const metric of Object.keys(MIN_WIDTH)) {
    const band = s[metric];
    if (band.high - band.low < MIN_WIDTH[metric]) {
      add(metric, t("set.error.width", { min: `${fmtMetric(metric, MIN_WIDTH[metric])} ${UNITS[metric]}` }));
    }
    if (band.alarm_low !== null && band.alarm_low > band.low) add(metric, t("set.error.alarm_low"));
    if (band.alarm_high !== null && band.alarm_high < band.high) add(metric, t("set.error.alarm_high"));
  }
  if (s.humidity.interval_on_s > s.humidity.interval_every_min * 60) add("humidity", t("set.error.interval"));
  const v = s.ventilation;
  if (v.interval_on_min > v.interval_every_min || v.fallback_on_min > v.fallback_every_min) {
    add("ventilation", t("set.error.interval"));
  }
  if (s.circulation.on_min > s.circulation.every_min) add("circulation", t("set.error.interval"));
  return problems;
}

export const isValid = (settings) => Object.keys(validateSettings(settings)).length === 0;

export function countChanges(a, b, path = "") {
  if (a && b && typeof a === "object" && typeof b === "object") {
    return [...new Set([...Object.keys(a), ...Object.keys(b)])].reduce(
      (total, key) => total + countChanges(a[key], b[key], path ? `${path}.${key}` : key), 0);
  }
  return Object.is(a, b) ? 0 : 1;
}

export function SettingsForm({ value, original, onChange, roles }) {
  const s = value;
  const problems = validateSettings(s);
  const has = (...names) => !roles || names.some((name) => roles.has(name));
  const changed = (...paths) => Boolean(original) && paths.some((path) => !same(get(s, path), get(original, path)));
  const put = (path) => (next) => onChange(set(s, path, next));

  const row = (paths, label, hint, control) => html`<div class=${cx("form-row", changed(...paths) && "changed")}>
    <div class="lbl">${label}${hint ? html`<span class="hint">${hint}</span>` : null}</div>
    <div>${control}</div>
  </div>`;
  const toggle = (path, label, hint) =>
    row([path], label, hint, html`<${Switch} checked=${get(s, path)} onChange=${put(path)} />`);
  const number = (path, label, unit, options = {}) =>
    row([path], label, options.hint, html`<${NumberInput} value=${get(s, path)} onChange=${put(path)} unit=${unit}
      min=${options.min} max=${options.max} nullable=${options.nullable} label=${label} />`);
  const choice = (path, label, values, hint) =>
    row([path], label, hint, html`<${Select} value=${get(s, path)} onChange=${put(path)} label=${label}
      options=${values.map((v) => ({ value: v, label: t(`set.${path}.${v}`) }))} />`);
  const time = (path, label, hint) =>
    row([path], label, hint, html`<input class="input" type="time" style=${{ width: "120px" }} value=${get(s, path)}
      aria-label=${label} onChange=${(e) => e.target.value && put(path)(e.target.value)} />`);
  const band = (metric) => {
    const cell = (key, nullable) => html`<label class="field">${t(`set.band.${key}`)}
      <${NumberInput} value=${s[metric][key]} onChange=${put(`${metric}.${key}`)} nullable=${nullable}
        label=${`${t(`metric.${metric}`)} ${t(`set.band.${key}`)}`} />
    </label>`;
    const paths = ["alarm_low", "low", "high", "alarm_high"].map((key) => `${metric}.${key}`);
    return html`<div class=${cx("form-row", changed(...paths) && "changed")}>
      <div class="band-edit grow">${cell("alarm_low", true)}${cell("low")}${cell("high")}${cell("alarm_high", true)}</div>
    </div>`;
  };
  const section = (key, icon, body, note) => html`<section class="card" key=${key}>
    <div class="card-head"><${Icon} name=${icon} />
      <h2>${t(`set.section.${key}`)}${UNITS[key] ? html` <span class="muted small">(${UNITS[key]})</span>` : null}</h2>
    </div>
    <div class="card-body">
      ${(problems[key] || []).map((text) => html`<p class="status st-alarm small" role="alert" key=${text}
        style=${{ whiteSpace: "normal", marginBottom: "6px" }}><${Icon} name="circle-alert" class="sm" />${text}</p>`)}
      ${note && !problems[key] ? html`<p class="hint" style=${{ marginBottom: "6px" }}>${note}</p>` : null}${body}
    </div>
  </section>`;

  const temperature = switching("temperature", s.temperature);
  const humidity = switching("humidity", s.humidity);
  const co2 = switching("co2", s.co2);
  const intervalUsed = s.humidity.mode === "interval" || (s.humidity.mode === "auto" && s.humidity.fallback === "interval");
  const temperatureHint = !has("heater", "cooler")
    ? t("set.temperature.monitor_only")
    : [
        has("heater") && roles ? t("set.hint.heater", { on: temperature.raiseOn, off: temperature.mid }) : null,
        has("cooler") && roles ? t("set.hint.cooler", { on: temperature.lowerOn, off: temperature.mid }) : null,
        !roles ? t("set.hint.heater", { on: temperature.raiseOn, off: temperature.mid }) : null,
        !roles ? t("set.hint.cooler", { on: temperature.lowerOn, off: temperature.mid }) : null,
      ].filter(Boolean).join(" · ");

  return html`<div class="grid two">
    ${section("temperature", METRIC_ICON.temperature, html`
      ${toggle("temperature.enabled", t("set.enabled"), t("set.enabled.hint"))}
      ${band("temperature")}
      ${toggle("temperature.vent_assist", t("set.temperature.vent_assist"), t("set.temperature.vent_assist.hint"))}
    `, s.temperature.enabled ? temperatureHint : null)}

    ${section("humidity", METRIC_ICON.humidity, html`
      ${toggle("humidity.enabled", t("set.enabled"), t("set.enabled.hint"))}
      ${band("humidity")}
      ${choice("humidity.mode", t("set.humidity.mode"), ["auto", "interval", "off"])}
      ${s.humidity.mode === "auto" ? choice("humidity.fallback", t("set.humidity.fallback"), ["off", "interval"],
        t("set.humidity.fallback.hint")) : null}
      ${intervalUsed ? number("humidity.interval_on_s", t("set.humidity.interval_on_s"), "s", { min: 5, max: 3600 }) : null}
      ${intervalUsed ? number("humidity.interval_every_min", t("set.humidity.interval_every_min"), "min", { min: 1, max: 1440 }) : null}
      ${s.humidity.mode === "auto" ? number("humidity.max_run_min", t("set.humidity.max_run_min"), "min",
        { min: 0, max: 1440, hint: t("set.humidity.max_run_min.hint") }) : null}
      ${s.humidity.mode === "auto" && s.humidity.max_run_min > 0
        ? number("humidity.pause_min", t("set.humidity.pause_min"), "min", { min: 1, max: 240 }) : null}
    `, !has("humidifier") ? t("set.humidity.no_output")
      : s.humidity.mode === "auto" && s.humidity.enabled ? t("set.hint.humidifier", { on: humidity.raiseOn, off: humidity.mid }) : null)}

    ${section("co2", METRIC_ICON.co2, html`
      ${toggle("co2.enabled", t("set.enabled"), t("set.enabled.hint"))}
      ${band("co2")}
      ${toggle("co2.control", t("set.co2.control"))}
    `, !has("fresh_air", "exhaust") ? t("set.co2.no_output")
      : s.co2.enabled && s.co2.control ? t("set.hint.vent", { on: co2.lowerOn, off: co2.mid }) : null)}

    ${section("ventilation", "wind", html`
      ${toggle("ventilation.interval_enabled", t("set.ventilation.interval_enabled"), t("set.ventilation.interval_enabled.hint"))}
      ${s.ventilation.interval_enabled ? number("ventilation.interval_on_min", t("set.ventilation.on"), "min", { min: 0.5, max: 1440 }) : null}
      ${s.ventilation.interval_enabled ? number("ventilation.interval_every_min", t("set.ventilation.every"), "min", { min: 1, max: 1440 }) : null}
      ${number("ventilation.fallback_on_min", t("set.ventilation.fallback_on"), "min",
        { min: 0, max: 1440, hint: t("set.ventilation.fallback.hint") })}
      ${number("ventilation.fallback_every_min", t("set.ventilation.fallback_every"), "min", { min: 1, max: 1440 })}
    `)}

    ${section("light", "lightbulb", html`
      ${choice("light.mode", t("set.mode"), ["off", "schedule", "on"])}
      ${s.light.mode === "schedule" ? time("light.on_time", t("set.on_time")) : null}
      ${s.light.mode === "schedule" ? number("light.hours", t("set.light.hours"), "h", {
        min: 0, max: 24, hint: t("set.until", { time: addMinutes(s.light.on_time, s.light.hours * 60) }),
      }) : null}
    `)}

    ${section("uv", "zap", html`
      ${choice("uv.mode", t("set.mode"), ["off", "schedule", "with_ventilation"])}
      ${s.uv.mode === "schedule" ? time("uv.on_time", t("set.on_time")) : null}
      ${s.uv.mode === "schedule" ? number("uv.minutes", t("set.uv.minutes"), "min", {
        min: 1, max: 1440, hint: t("set.until", { time: addMinutes(s.uv.on_time, s.uv.minutes) }),
      }) : null}
    `, t("set.uv.note"))}

    ${section("circulation", "fan", html`
      ${choice("circulation.mode", t("set.mode"), ["off", "on", "interval", "with_humidifier"])}
      ${s.circulation.mode === "interval" ? number("circulation.on_min", t("set.ventilation.on"), "min", { min: 0.5, max: 1440 }) : null}
      ${s.circulation.mode === "interval" ? number("circulation.every_min", t("set.ventilation.every"), "min", { min: 1, max: 1440 }) : null}
    `)}

    ${section("alarms", "bell", html`
      ${toggle("alarms.enabled", t("set.alarms.enabled"), t("set.alarms.enabled.hint"))}
      ${number("alarms.delay_min", t("set.alarms.delay_min"), "min", { min: 0, max: 1440, hint: t("set.alarms.delay_min.hint") })}
    `)}
  </div>`;
}

import {
  html, render, useState, useEffect, useLayoutEffect, useRef, useMemo, useCallback,
} from "../vendor/preact-htm.js";
import { ICONS } from "./icons.js";
import de from "./i18n/de.js";
import en from "./i18n/en.js";

export { html, render, useState, useEffect, useLayoutEffect, useRef, useMemo, useCallback };

// ---- language and formatting --------------------------------------------------------------

const TABLES = { de, en };
let language = localStorage.getItem("www.lang");

export const lang = () => language || "de";

export function setLang(value, remember = true) {
  language = value in TABLES ? value : "de";
  if (remember) localStorage.setItem("www.lang", language);
  document.documentElement.lang = language;
  formatters.clear();
}

export function hasStoredLang() {
  return localStorage.getItem("www.lang") !== null;
}

export function t(key, params) {
  let text = TABLES[lang()][key] ?? TABLES.en[key] ?? key;
  if (params) for (const [name, value] of Object.entries(params)) text = text.replaceAll(`{${name}}`, value);
  return text;
}

export const UNITS = { temperature: "°C", humidity: "%", co2: "ppm", pressure: "hPa", value: "%" };
export const DIGITS = { temperature: 1, humidity: 1, co2: 0, pressure: 0, value: 0 };
export const METRICS = ["temperature", "humidity", "co2"];
export const METRIC_ICON = { temperature: "thermometer", humidity: "droplets", co2: "cloud" };

const formatters = new Map();

function cached(key, make) {
  if (!formatters.has(key)) formatters.set(key, make());
  return formatters.get(key);
}

export function num(value, digits = 1) {
  if (value === null || value === undefined || Number.isNaN(value)) return "–";
  const format = cached(`n${digits}`, () =>
    new Intl.NumberFormat(lang(), { minimumFractionDigits: digits, maximumFractionDigits: digits }));
  return format.format(value);
}

export const fmtMetric = (metric, value) => num(value, DIGITS[metric] ?? 1);
export const withUnit = (metric, value) => (value === null || value === undefined ? "–" : `${fmtMetric(metric, value)} ${UNITS[metric]}`);

let timezone;
export const setTimezone = (value) => {
  if (value !== timezone) {
    timezone = value;
    formatters.clear();
  }
};
export const getTimezone = () => timezone;

function dateFormat(key, options) {
  return cached(key, () => new Intl.DateTimeFormat(lang(), { timeZone: timezone, ...options }));
}

export function fmtDateTime(seconds, withSeconds = false) {
  if (!seconds) return "–";
  const options = { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" };
  if (withSeconds) options.second = "2-digit";
  return dateFormat(`dt${withSeconds}`, options).format(seconds * 1000);
}

export function fmtTime(seconds) {
  return seconds ? dateFormat("t", { hour: "2-digit", minute: "2-digit" }).format(seconds * 1000) : "–";
}

export function fmtDay(seconds) {
  return seconds ? dateFormat("d", { day: "2-digit", month: "2-digit" }).format(seconds * 1000) : "–";
}

export function fmtDuration(seconds) {
  if (seconds === null || seconds === undefined) return "–";
  const s = Math.max(0, Math.round(seconds));
  if (s < 90) return t("dur.s", { n: s });
  if (s < 3600) return t("dur.min", { n: Math.round(s / 60) });
  if (s < 172800) {
    const hours = s / 3600;
    return t("dur.h", { n: num(hours, hours >= 10 || Math.abs(hours - Math.round(hours)) < 0.05 ? 0 : 1) });
  }
  return t("dur.d", { n: Math.round(s / 86400) });
}

export function ago(seconds, nowSeconds = Date.now() / 1000) {
  return seconds ? t("ago", { d: fmtDuration(nowSeconds - seconds) }) : "–";
}

export function fmtBytes(bytes) {
  if (bytes === null || bytes === undefined) return "–";
  if (bytes < 1e6) return `${num(bytes / 1e3, 0)} kB`;
  if (bytes < 1e9) return `${num(bytes / 1e6, 1)} MB`;
  return `${num(bytes / 1e9, 2)} GB`;
}

// ---- small helpers ------------------------------------------------------------------------

export const cx = (...parts) => parts.filter(Boolean).join(" ");
export const clone = (value) => JSON.parse(JSON.stringify(value));
export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
export const hasNaN = (value) =>
  typeof value === "number" ? Number.isNaN(value) : Boolean(value) && typeof value === "object" && Object.values(value).some(hasNaN);

export function Icon({ name, class: extra, title }) {
  return html`<svg
    class=${cx("icon", extra)}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="2"
    stroke-linecap="round"
    stroke-linejoin="round"
    role=${title ? "img" : "presentation"}
    aria-label=${title || null}
    aria-hidden=${title ? null : "true"}
    dangerouslySetInnerHTML=${{ __html: ICONS[name] || "" }}
  ></svg>`;
}

export function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export function useTheme() {
  const [theme, setTheme] = useState(window.wwwTheme.get());
  useEffect(() => {
    const listener = (event) => setTheme(event.detail);
    window.addEventListener("www-theme", listener);
    return () => window.removeEventListener("www-theme", listener);
  }, []);
  return theme;
}

export function useInterval(callback, ms) {
  const saved = useRef(callback);
  saved.current = callback;
  useEffect(() => {
    if (!ms) return undefined;
    const id = setInterval(() => saved.current(), ms);
    return () => clearInterval(id);
  }, [ms]);
}

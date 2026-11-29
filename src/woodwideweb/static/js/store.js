import { hasStoredLang, setLang, setTimezone, t, useEffect, useRef, useState } from "./lib.js";

const STALE_MS = 10000;
const listeners = new Set();

export const store = {
  state: null,
  session: null,
  connected: false,
  stale: true,
  lastMessage: 0,
  toasts: [],
  actor: localStorage.getItem("www.actor") || "",
};

export function update(patch) {
  Object.assign(store, patch);
  listeners.forEach((listener) => listener());
}

export function useStore(selector = (s) => s.state) {
  const [, redraw] = useState(0);
  const selected = selector(store);
  const latest = useRef();
  latest.current = { selector, selected };
  useEffect(() => {
    const listener = () => {
      if (latest.current.selector(store) !== latest.current.selected) redraw((n) => n + 1);
    };
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, []);
  return selected;
}

let toastId = 0;
export function toast(message, kind = "info") {
  const id = ++toastId;
  update({ toasts: [...store.toasts, { id, message, kind }] });
  setTimeout(() => update({ toasts: store.toasts.filter((x) => x.id !== id) }), kind === "error" ? 9000 : 3500);
}

export function setActor(name) {
  localStorage.setItem("www.actor", name);
  update({ actor: name });
}

// ---- HTTP ---------------------------------------------------------------------------------

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function describe(data) {
  const detail = data && data.detail;
  if (Array.isArray(detail)) {
    return detail
      .map((e) => `${(e.loc || []).slice(1).join(".")}: ${String(e.msg).replace(/^Value error, /, "")}`)
      .join("\n");
  }
  return detail || (typeof data === "string" ? data : JSON.stringify(data));
}

export async function api(method, path, body) {
  const headers = { "X-Requested-With": "woodwideweb" };
  if (store.actor) headers["X-Actor"] = encodeURIComponent(store.actor);
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(`api${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
    });
  } catch (error) {
    throw new ApiError(0, t("error.network"));
  }
  if (response.status === 401 && path !== "/login") {
    update({ session: { ...(store.session || {}), authenticated: false } });
    throw new ApiError(401, t("error.login"));
  }
  const isJson = (response.headers.get("content-type") || "").includes("json");
  const data = isJson ? await response.json() : await response.text();
  if (!response.ok) throw new ApiError(response.status, describe(data));
  return data;
}

export const get = (path) => api("GET", path);

/** Runs an action, reports failures as a toast and returns undefined in that case. */
export async function attempt(promise, success) {
  try {
    const result = await promise;
    if (success) toast(success);
    return result === undefined ? true : result;
  } catch (error) {
    toast(error.message || String(error), "error");
    return undefined;
  }
}

// ---- live state ---------------------------------------------------------------------------

let source;

export async function loadSession() {
  try {
    const session = await get("/session");
    if (!hasStoredLang()) setLang(session.language, false);
    update({ session });
    if (!session.required || session.authenticated) connect();
  } catch (error) {
    update({ session: store.session || { required: false, authenticated: false, offline: true } });
    setTimeout(loadSession, 3000);
  }
}

export function connect() {
  if (source) source.close();
  source = new EventSource("api/events");
  source.onmessage = (event) => {
    const state = JSON.parse(event.data);
    setTimezone(state.system.timezone);
    update({ state, connected: true, stale: false, lastMessage: Date.now() });
  };
  source.onerror = () => {
    update({ connected: false });
    if (source.readyState === EventSource.CLOSED) setTimeout(loadSession, 3000);
  };
}

export function disconnect() {
  if (source) source.close();
  source = null;
  update({ state: null, connected: false, stale: true });
}

setInterval(() => {
  const stale = Date.now() - store.lastMessage > STALE_MS;
  if (stale !== store.stale) update({ stale });
}, 2000);

// ---- lookups ------------------------------------------------------------------------------

export const roomById = (state, id) => (state ? state.rooms.find((room) => room.id === Number(id)) : undefined);
export const deviceById = (state, id) => (state ? state.devices.find((device) => device.id === id) : undefined);

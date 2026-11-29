import { Icon, cx, html, render, t, useEffect, useState } from "./lib.js";
import { HistoryPage } from "./pages/history.js";
import { AlertsPage, LogbookPage } from "./pages/logbook.js";
import { Overview } from "./pages/overview.js";
import { ProfilesPage } from "./pages/profiles.js";
import { RoomPage } from "./pages/room.js";
import { SystemPage } from "./pages/system.js";
import { api, loadSession, setActor, useStore } from "./store.js";
import { Dialogs, Empty, Modal, Toasts } from "./ui.js";

const LOGO = html`<svg viewBox="0 0 32 32" aria-hidden="true">
  <path d="M4.5 16.5C4.5 9.9 9.7 5 16 5s11.5 4.9 11.5 11.5c0 1.1-.9 1.7-2 1.7h-19c-1.1 0-2-.6-2-1.7Z" fill="currentColor"/>
  <path d="M12.8 18.2h6.4v6a3.2 3.2 0 0 1-6.4 0v-6Z" fill="currentColor" opacity="0.55"/>
  <circle cx="11.5" cy="11.8" r="1.7" fill="var(--accent)"/>
  <circle cx="19.8" cy="10.6" r="1.3" fill="var(--accent)"/>
  <circle cx="16.4" cy="14.4" r="1.1" fill="var(--accent)"/>
</svg>`;

function parseRoute() {
  const [path, search = ""] = (location.hash.replace(/^#/, "") || "/").split("?");
  return { parts: path.split("/").filter(Boolean), query: Object.fromEntries(new URLSearchParams(search)) };
}

function useRoute() {
  const [route, setRoute] = useState(parseRoute());
  useEffect(() => {
    const onChange = () => {
      setRoute(parseRoute());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

function Login() {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    try {
      await api("POST", "/login", { password });
      setError("");
      await loadSession();
    } catch (failure) {
      setError(failure.status === 429 ? t("login.locked") : failure.status === 401 ? t("login.wrong") : failure.message);
    }
    setBusy(false);
  };
  return html`<div class="login">
    <form class="card stack" onSubmit=${submit}>
      <div class="brand" style=${{ fontSize: "19px" }}>${LOGO}<span>Wood Wide Web</span></div>
      <label class="field">${t("login.password")}
        <input class="input" type="password" autocomplete="current-password" autofocus value=${password}
          onInput=${(e) => setPassword(e.target.value)} />
      </label>
      ${error ? html`<div class="status st-alarm" style=${{ whiteSpace: "normal" }}><${Icon} name="circle-alert" />${error}</div>` : null}
      <button type="submit" class="btn primary" disabled=${busy || !password}>${t("login.submit")}</button>
    </form>
  </div>`;
}

function NameDialog({ onClose }) {
  const actor = useStore((s) => s.actor);
  const [name, setName] = useState(actor);
  const save = (event) => {
    event.preventDefault();
    setActor(name.trim());
    onClose();
  };
  return html`<${Modal} title=${t("info.name")} onClose=${onClose}>
    <form class="stack" onSubmit=${save}>
      <p class="muted">${t("info.name.hint")}</p>
      <input class="input" value=${name} maxlength="40" autofocus onInput=${(e) => setName(e.target.value)} aria-label=${t("info.name")} />
      <div class="row" style=${{ justifyContent: "flex-end" }}>
        <button type="submit" class="btn primary">${t("action.save")}</button>
      </div>
    </form>
  <//>`;
}

function Shell() {
  const route = useRoute();
  const state = useStore();
  const stale = useStore((s) => s.stale);
  const actor = useStore((s) => s.actor);
  const [naming, setNaming] = useState(false);
  const [page, a, b] = route.parts;
  const alerts = state ? state.alerts.filter((alert) => !alert.acked_at && alert.severity !== "info") : [];
  const critical = alerts.some((alert) => alert.severity === "critical");
  const links = [
    { key: "", href: "#/", icon: "layout-dashboard", label: t("nav.overview"), match: !page || page === "room" },
    { key: "history", href: "#/history", icon: "chart-line", label: t("nav.history") },
    { key: "logbook", href: "#/logbook", icon: "notebook-pen", label: t("nav.logbook") },
    { key: "alerts", href: "#/alerts", icon: "bell", label: t("nav.alerts"), count: alerts.length },
    { key: "profiles", href: "#/profiles", icon: "sprout", label: t("nav.profiles") },
    { key: "system", href: "#/system", icon: "settings", label: t("nav.system") },
  ];
  let view;
  if (!page) view = html`<${Overview} />`;
  else if (page === "room") view = html`<${RoomPage} key=${`${a}-${b || ""}`} id=${a} sub=${b} />`;
  else if (page === "history") view = html`<${HistoryPage} query=${route.query} />`;
  else if (page === "logbook") view = html`<${LogbookPage} query=${route.query} />`;
  else if (page === "alerts") view = html`<${AlertsPage} />`;
  else if (page === "profiles") view = html`<${ProfilesPage} id=${a} />`;
  else if (page === "system") view = html`<${SystemPage} tab=${a} />`;
  else view = html`<${Empty} icon="circle-help">${t("app.not_found")} <a href="#/">${t("nav.overview")}</a><//>`;
  const system = state ? state.system : null;
  return html`<div class=${cx("shell", stale && "stale")}>
    <header class="topbar">
      <div class="topbar-inner">
        <a class="brand" href="#/">${LOGO}<span>Wood Wide Web</span></a>
        <nav class="nav" aria-label=${t("nav.label")}>
          ${links.map((link) => html`<a key=${link.key} href=${link.href}
            class=${cx((link.match ?? page === link.key) && "active")} aria-current=${(link.match ?? page === link.key) ? "page" : null}>
            <${Icon} name=${link.icon} /><span class="label">${link.label}</span>
            ${link.count ? html`<span class=${cx("count", !critical && "warn")}>${link.count}</span>` : null}
          </a>`)}
        </nav>
        <button type="button" class="btn ghost sm" onClick=${() => setNaming(true)} title=${t("info.name")}>
          <${Icon} name="user" class="sm" /><span>${actor || t("app.set_name")}</span>
        </button>
      </div>
    </header>
    ${stale ? html`<div class="banner" role="alert"><${Icon} name="wifi-off" />${t("app.stale")}</div>` : null}
    ${!stale && system && !system.mqtt ? html`<div class="banner" role="alert"><${Icon} name="unplug" />
      ${t("app.mqtt_down")}${system.mqtt_error ? ` (${system.mqtt_error})` : ""}</div>` : null}
    ${!stale && system && system.mqtt && !system.ready ? html`<div class="banner info"><${Icon} name="timer" />${t("app.warmup")}</div>` : null}
    <main class="main">${view}</main>
    ${naming ? html`<${NameDialog} onClose=${() => setNaming(false)} />` : null}
    <${Dialogs} />
    <${Toasts} />
  </div>`;
}

function App() {
  const session = useStore((s) => s.session);
  useStore((s) => s.lang);
  useEffect(() => {
    loadSession();
  }, []);
  if (!session) return html`<div class="login"><${Empty} icon="refresh-cw">${t("app.loading")}<//></div>`;
  if (session.offline) return html`<div class="login"><${Empty} icon="wifi-off">${t("app.unreachable")}<//></div>`;
  if (session.required && !session.authenticated) return html`<${Login} /><${Toasts} />`;
  return html`<${Shell} />`;
}

render(html`<${App} />`, document.getElementById("app"));

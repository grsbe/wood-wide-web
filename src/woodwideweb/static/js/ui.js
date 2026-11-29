import { Icon, cx, html, lang, t, useEffect, useRef, useState } from "./lib.js";
import { store, update, useStore } from "./store.js";

export const STATUS_ICON = {
  ok: "circle-check", warn: "triangle-alert", nodata: "circle-help", alarm: "siren",
  inactive: "circle-minus", unconfigured: "circle-dashed", neutral: "circle-dashed",
};

export function Status({ status, label, pill }) {
  const text = label ?? t(`status.${status}`);
  if (pill) return html`<span class=${cx("pill", `st-${status}`)}><span class="dot"></span>${text}</span>`;
  return html`<span class=${cx("status", `st-${status}`)}><${Icon} name=${STATUS_ICON[status] || "circle-dashed"} />${text}</span>`;
}

export function Segmented({ value, options, onChange, small, label }) {
  return html`<div class=${cx("seg", small && "sm")} role="group" aria-label=${label || null}>
    ${options.map((option) => html`<button
      type="button"
      key=${option.value}
      aria-pressed=${String(option.value === value)}
      disabled=${option.disabled || null}
      onClick=${() => option.value !== value && onChange(option.value)}
    >${option.label}</button>`)}
  </div>`;
}

export function Switch({ checked, onChange, label, disabled }) {
  return html`<label class="switch">
    <input type="checkbox" checked=${checked} disabled=${disabled || null} onChange=${(e) => onChange(e.target.checked)} />
    <span class="track"></span>${label ? html`<span>${label}</span>` : null}
  </label>`;
}

function show(value) {
  if (value === null || value === undefined || Number.isNaN(value)) return "";
  return lang() === "de" ? String(value).replace(".", ",") : String(value);
}

export function NumberInput({ value, onChange, unit, nullable, placeholder, disabled, min, max, id, label }) {
  const [draft, setDraft] = useState(show(value));
  const [invalid, setInvalid] = useState(false);
  const emitted = useRef(value);
  useEffect(() => {
    if (!Object.is(value, emitted.current)) {
      emitted.current = value;
      setDraft(show(value));
      setInvalid(false);
    }
  }, [value]);
  const onInput = (event) => {
    const text = event.target.value;
    setDraft(text);
    const trimmed = text.trim().replace(",", ".");
    const parsed = trimmed === "" ? null : Number(trimmed);
    const bad = parsed === null
      ? !nullable
      : !Number.isFinite(parsed) || (min !== undefined && parsed < min) || (max !== undefined && parsed > max);
    setInvalid(bad);
    onChange((emitted.current = bad ? NaN : parsed));
  };
  return html`<span class="with-unit">
    <input
      id=${id || null}
      class=${cx("input num-in", invalid && "invalid")}
      type="text"
      inputmode="decimal"
      value=${draft}
      placeholder=${placeholder || (nullable ? "–" : "")}
      disabled=${disabled || null}
      aria-label=${label || null}
      aria-invalid=${invalid ? "true" : null}
      onInput=${onInput}
    />${unit ? html`<span class="unit">${unit}</span>` : null}
  </span>`;
}

export function Select({ value, options, onChange, disabled, label }) {
  return html`<select class="input" value=${value ?? ""} disabled=${disabled || null} aria-label=${label || null}
    onChange=${(e) => onChange(e.target.value)}>
    ${options.map((o) => html`<option key=${o.value} value=${o.value ?? ""}>${o.label}</option>`)}
  </select>`;
}

export function Tabs({ value, options, onChange }) {
  return html`<div class="tabs" role="tablist">
    ${options.map((o) => html`<button type="button" role="tab" key=${o.value} aria-selected=${String(o.value === value)}
      onClick=${() => onChange(o.value)}>${o.label}</button>`)}
  </div>`;
}

export function Modal({ title, onClose, children, footer, wide }) {
  useEffect(() => {
    const onKey = (event) => event.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return html`<div class="backdrop" onMouseDown=${(e) => e.target === e.currentTarget && onClose()}>
    <div class=${cx("modal", wide && "wide")} role="dialog" aria-modal="true" aria-label=${title}>
      <div class="modal-head">
        <h2>${title}</h2>
        <button type="button" class="btn ghost icon-only" onClick=${onClose} aria-label=${t("action.close")}>
          <${Icon} name="x" />
        </button>
      </div>
      <div class="modal-body">${children}</div>
      ${footer ? html`<div class="modal-foot">${footer}</div>` : null}
    </div>
  </div>`;
}

export function ask(options) {
  return new Promise((resolve) => update({ dialog: { ...options, resolve } }));
}

export function Dialogs() {
  const dialog = useStore((s) => s.dialog);
  if (!dialog) return null;
  const close = (answer) => {
    update({ dialog: null });
    dialog.resolve(answer);
  };
  return html`<${Modal}
    title=${dialog.title}
    onClose=${() => close(false)}
    footer=${html`
      <button type="button" class="btn" onClick=${() => close(false)}>${t("action.cancel")}</button>
      <button type="button" class=${cx("btn primary", dialog.danger && "danger-fill")} onClick=${() => close(true)}>
        ${dialog.confirm || t("action.ok")}
      </button>`}
  ><p class="muted">${dialog.text}</p><//>`;
}

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  return html`<div class="toasts" role="status" aria-live="polite">
    ${toasts.map((item) => html`<div key=${item.id} class=${cx("toast", item.kind)}>
      <${Icon} name=${item.kind === "error" ? "circle-alert" : "check"} /><span>${item.message}</span>
    </div>`)}
  </div>`;
}

export function Empty({ icon = "info", children }) {
  return html`<div class="empty"><${Icon} name=${icon} class="lg" /><div>${children}</div></div>`;
}

export function Card({ title, actions, children, class: extra, pad = true }) {
  return html`<section class=${cx("card", extra)}>
    ${title || actions ? html`<div class="card-head"><h2>${title}</h2>${actions}</div>` : null}
    <div class=${pad ? "card-body" : null}>${children}</div>
  </section>`;
}

export function useLoad(loader, deps = []) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let live = true;
    loader()
      .then((result) => live && (setData(result), setError(null)))
      .catch((failure) => live && setError(failure.message || String(failure)));
    return () => {
      live = false;
    };
  }, [...deps, version]);
  return { data, error, reload: () => setVersion((v) => v + 1), setData };
}

export function actorName() {
  return store.actor;
}

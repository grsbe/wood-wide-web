import { Icon, METRICS, UNITS, clone, cx, fmtMetric, html, num, same, t, useEffect, useState } from "../lib.js";
import { SettingsForm, isValid } from "../settings-form.js";
import { api, attempt, get, useStore } from "../store.js";
import { Card, Empty, NumberInput, ask, useLoad } from "../ui.js";

const bandText = (settings, metric) =>
  settings[metric].enabled ? `${fmtMetric(metric, settings[metric].low)}–${fmtMetric(metric, settings[metric].high)}` : "–";

function ProfileList() {
  const { data: profiles, reload } = useLoad(() => get("/profiles"));
  const rooms = useStore((s) => (s.state ? s.state.rooms : []));
  if (!profiles) return html`<${Empty} icon="refresh-cw">${t("app.loading")}<//>`;
  const duplicate = async (profile) => {
    const copy = { name: `${profile.name} ${t("profile.copy_suffix")}`, species: profile.species,
      description: profile.description, phases: profile.phases };
    if (await attempt(api("POST", "/profiles", copy), t("profile.saved"))) reload();
  };
  const remove = async (profile) => {
    const text = t("profile.delete.text", { profile: profile.name });
    if (!(await ask({ title: t("profile.delete"), text, confirm: t("profile.delete"), danger: true }))) return;
    if (await attempt(api("DELETE", `/profiles/${profile.id}`))) reload();
  };
  return html`<div class="stack" style=${{ gap: "16px" }}>
    <div class="page-head">
      <h1>${t("nav.profiles")}</h1>
      <a class="btn primary" href="#/profiles/new"><${Icon} name="plus" />${t("profile.new")}</a>
    </div>
    <p class="hint">${t("profile.hint")}</p>
    ${profiles.map((profile) => html`<${Card} key=${profile.id} title=${profile.name} actions=${html`
      <button type="button" class="btn ghost sm" onClick=${() => duplicate(profile)}><${Icon} name="copy" class="sm" />${t("profile.duplicate")}</button>
      <a class="btn sm" href=${`#/profiles/${profile.id}`}><${Icon} name="pencil" class="sm" />${t("action.edit")}</a>
      <button type="button" class="btn ghost sm danger" onClick=${() => remove(profile)} aria-label=${t("profile.delete")}>
        <${Icon} name="trash-2" class="sm" /></button>`}>
      <div class="stack">
        ${profile.species ? html`<div class="muted"><i>${profile.species}</i></div>` : null}
        ${profile.description ? html`<p class="small muted">${profile.description}</p>` : null}
        <div class="table-wrap"><table class="data">
          <thead><tr>
            <th>${t("profile.phase")}</th><th class="r">${t("profile.days")}</th>
            ${METRICS.map((metric) => html`<th class="r" key=${metric}>${t(`metric.${metric}`)} (${UNITS[metric]})</th>`)}
            <th>${t("set.section.light")}</th>
          </tr></thead>
          <tbody>
            ${profile.phases.map((phase, index) => html`<tr key=${index}>
              <td><b>${phase.name}</b></td>
              <td class="r">${phase.days ? num(phase.days, 0) : "–"}</td>
              ${METRICS.map((metric) => html`<td class="r" key=${metric}>${bandText(phase.settings, metric)}</td>`)}
              <td>${phase.settings.light.mode === "schedule"
                ? `${phase.settings.light.on_time} · ${num(phase.settings.light.hours, 0)} h`
                : t(`set.light.mode.${phase.settings.light.mode}`)}</td>
            </tr>`)}
          </tbody>
        </table></div>
        ${profile.rooms.length ? html`<div class="row wrap small muted">${t("profile.used_in")}
          ${profile.rooms.map((id) => {
            const room = rooms.find((r) => r.id === id);
            return room ? html`<a class="tag" key=${id} href=${`#/room/${id}`}>${room.name}</a>` : null;
          })}
        </div>` : null}
      </div>
    <//>`)}
  </div>`;
}

function ProfileEditor({ id }) {
  const [original, setOriginal] = useState(null);
  const [draft, setDraft] = useState(null);
  const [index, setIndex] = useState(0);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    Promise.all([get("/profiles"), get("/meta")]).then(([profiles, meta]) => {
      const found = profiles.find((p) => String(p.id) === String(id));
      const blank = { name: "", species: "", description: "",
        phases: [{ name: t("profile.phase_default"), days: null, notes: "", settings: meta.default_settings }] };
      const start = found ? { name: found.name, species: found.species, description: found.description, phases: found.phases } : blank;
      setOriginal({ value: clone(start), defaults: meta.default_settings, exists: Boolean(found) });
      setDraft(clone(start));
    });
  }, [id]);
  if (!draft) return html`<${Empty} icon="refresh-cw">${t("app.loading")}<//>`;
  const phase = draft.phases[Math.min(index, draft.phases.length - 1)];
  const current = Math.min(index, draft.phases.length - 1);
  const setPhase = (patch) =>
    setDraft({ ...draft, phases: draft.phases.map((item, i) => (i === current ? { ...item, ...patch } : item)) });
  const addPhase = () => {
    const settings = clone(phase ? phase.settings : original.defaults);
    setDraft({ ...draft, phases: [...draft.phases, { name: t("profile.phase_default"), days: null, notes: "", settings }] });
    setIndex(draft.phases.length);
  };
  const removePhase = () => {
    setDraft({ ...draft, phases: draft.phases.filter((_, i) => i !== current) });
    setIndex(Math.max(0, current - 1));
  };
  const move = (delta) => {
    const phases = [...draft.phases];
    const target = current + delta;
    if (target < 0 || target >= phases.length) return;
    [phases[current], phases[target]] = [phases[target], phases[current]];
    setDraft({ ...draft, phases });
    setIndex(target);
  };
  const save = async () => {
    setBusy(true);
    const request = original.exists ? api("PUT", `/profiles/${id}`, draft) : api("POST", "/profiles", draft);
    const result = await attempt(request, t("profile.saved"));
    setBusy(false);
    if (result) location.hash = "#/profiles";
  };
  const dirty = !same(original.value, draft);
  const invalid = draft.phases.findIndex((item) => !isValid(item.settings) || Number.isNaN(item.days));
  return html`<div class="stack" style=${{ gap: "16px" }}>
    <div class="page-head">
      <a class="btn ghost icon-only" href="#/profiles" aria-label=${t("nav.profiles")}><${Icon} name="arrow-left" /></a>
      <h1>${original.exists ? draft.name || t("profile.new") : t("profile.new")}</h1>
    </div>
    <${Card} title=${t("profile.basics")}>
      <div class="grid two">
        <label class="field">${t("profile.name")}
          <input class="input" value=${draft.name} maxlength="80" onInput=${(e) => setDraft({ ...draft, name: e.target.value })} />
        </label>
        <label class="field">${t("profile.species")}
          <input class="input" value=${draft.species} maxlength="80" onInput=${(e) => setDraft({ ...draft, species: e.target.value })} />
        </label>
      </div>
      <label class="field" style=${{ marginTop: "12px" }}>${t("profile.description")}
        <textarea class="input" value=${draft.description} maxlength="4000"
          onInput=${(e) => setDraft({ ...draft, description: e.target.value })}></textarea>
      </label>
    <//>
    <${Card} title=${t("profile.phases")} actions=${html`
      <button type="button" class="btn sm" onClick=${addPhase}><${Icon} name="plus" class="sm" />${t("profile.add_phase")}</button>`}>
      <div class="steps" style=${{ marginBottom: "14px" }}>
        ${draft.phases.map((item, i) => html`<button type="button" key=${i} class=${cx("step", i === current && "current")}
          onClick=${() => setIndex(i)}>${i + 1}. ${item.name || "…"}</button>`)}
      </div>
      ${phase ? html`<div class="stack">
        <div class="row wrap top">
          <label class="field grow" style=${{ minWidth: "200px" }}>${t("profile.phase_name")}
            <input class="input" value=${phase.name} maxlength="80" onInput=${(e) => setPhase({ name: e.target.value })} />
          </label>
          <label class="field">${t("profile.days")}
            <${NumberInput} value=${phase.days} onChange=${(days) => setPhase({ days })} nullable min=${0} max=${365}
              unit=${t("unit.days")} />
          </label>
          <div class="row" style=${{ paddingTop: "22px" }}>
            <button type="button" class="btn icon-only" onClick=${() => move(-1)} disabled=${current === 0}
              aria-label=${t("profile.move_up")}><${Icon} name="chevron-left" /></button>
            <button type="button" class="btn icon-only" onClick=${() => move(1)} disabled=${current === draft.phases.length - 1}
              aria-label=${t("profile.move_down")}><${Icon} name="chevron-right" /></button>
            <button type="button" class="btn danger icon-only" onClick=${removePhase} disabled=${draft.phases.length < 2}
              aria-label=${t("profile.remove_phase")}><${Icon} name="trash-2" /></button>
          </div>
        </div>
        <label class="field">${t("profile.notes")}
          <textarea class="input" style=${{ minHeight: "110px" }} value=${phase.notes} maxlength="4000"
            onInput=${(e) => setPhase({ notes: e.target.value })}></textarea>
        </label>
      </div>` : null}
    <//>
    ${phase ? html`<${SettingsForm} key=${current} value=${phase.settings} onChange=${(settings) => setPhase({ settings })} />` : null}
    <div class="savebar">
      <span class="grow muted">${invalid >= 0
        ? html`<span class="status st-alarm"><${Icon} name="circle-alert" />${t("profile.invalid_phase", {
            phase: draft.phases[invalid].name || invalid + 1 })}</span>`
        : dirty ? t("profile.unsaved") : t("profile.no_changes")}</span>
      <a class="btn" href="#/profiles">${t("action.cancel")}</a>
      <button type="button" class="btn primary" disabled=${busy || !dirty || !draft.name.trim() || invalid >= 0}
        onClick=${save}>
        <${Icon} name="save" />${t("action.save")}
      </button>
    </div>
  </div>`;
}

export function ProfilesPage({ id }) {
  return id ? html`<${ProfileEditor} key=${id} id=${id} />` : html`<${ProfileList} />`;
}

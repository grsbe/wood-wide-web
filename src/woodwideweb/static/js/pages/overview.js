import { FloorPlan, RoomCard } from "../climate.js";
import { Icon, cx, fmtDateTime, html, t } from "../lib.js";
import { useStore } from "../store.js";
import { Empty, STATUS_ICON } from "../ui.js";

export function Overview() {
  const state = useStore();
  if (!state) return html`<${Empty} icon="refresh-cw">${t("app.loading")}<//>`;
  const { rooms, alerts, devices } = state;
  const critical = alerts.filter((a) => a.severity === "critical").length;
  const warnings = alerts.filter((a) => a.severity === "warning").length;
  const troubled = rooms.filter((r) => ["warn", "nodata"].includes(r.status)).length;
  const beyond = rooms.filter((r) => r.status === "alarm").length;
  const status = critical || beyond ? "alarm" : warnings || troubled ? "warn" : "ok";
  const title = critical
    ? t(critical === 1 ? "overview.alarm_one" : "overview.alarm_many", { n: critical })
    : beyond
      ? t(beyond === 1 ? "overview.limit_one" : "overview.limit_many", { n: beyond })
      : warnings
        ? t(warnings === 1 ? "overview.warning_one" : "overview.warning_many", { n: warnings })
        : troubled
          ? t("overview.out_of_band", { n: troubled })
          : t("overview.all_good");
  const active = rooms.filter((r) => r.active).length;
  const online = devices.filter((d) => d.online).length;
  const loose = devices.some((d) => d.outputs.some((o) => o.role === "none" || !o.room_id) && !d.outputs.some((o) => o.room_id));
  return html`<div class="stack" style=${{ gap: "16px" }}>
    <a class=${cx("card hero", `st-${status}`)} href=${alerts.length ? "#/alerts" : "#/"} style=${{ color: "inherit", textDecoration: "none" }}>
      <${Icon} name=${STATUS_ICON[status]} />
      <div class="grow">
        <div class="title">${title}</div>
        <div class="muted small">
          ${t("overview.summary", { rooms: active, online, devices: devices.length })} · ${t("overview.as_of")} ${fmtDateTime(state.ts, true)}
        </div>
      </div>
      ${alerts.length ? html`<${Icon} name="chevron-right" class="sm" />` : null}
    </a>
    ${devices.length === 0 ? html`<div class="card pad row"><${Icon} name="unplug" /><div class="grow">
      <b>${t("overview.no_devices")}</b><div class="muted small">${t("overview.no_devices.hint")}</div>
    </div><a class="btn" href="#/system">${t("nav.system")}</a></div>` : null}
    ${loose ? html`<div class="card pad row"><${Icon} name="cpu" /><div class="grow">
      <b>${t("overview.unassigned")}</b><div class="muted small">${t("overview.unassigned.hint")}</div>
    </div><a class="btn" href="#/system">${t("overview.assign")}</a></div>` : null}
    <div class="overview">
      <section class="card pad plan-card">
        <${FloorPlan} rooms=${rooms} />
        <div class="plan-legend">
          ${["ok", "warn", "nodata", "alarm", "inactive"].map((key) => html`<span class=${cx("status", `st-${key}`)} key=${key}>
            <${Icon} name=${STATUS_ICON[key]} class="sm" />${t(`status.${key}`)}
          </span>`)}
        </div>
      </section>
      <div class="grid cards">
        ${rooms.map((room) => html`<${RoomCard} key=${room.id} room=${room} alerts=${alerts} />`)}
      </div>
    </div>
  </div>`;
}

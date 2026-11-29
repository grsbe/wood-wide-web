// Browser click-through of the main flows against a running stack with simulated controllers.
//
//   docker compose --profile sim up -d --build
//   cd tests/e2e && npm install && node smoke.js            (BASE=http://localhost:8080 by default)
//
// Uses an installed Chrome or Edge (BROWSER=chrome|msedge), no browser download.
const { chromium } = require("playwright-core");

const BASE = process.env.BASE || "http://localhost:8080";
const CHANNEL = process.env.BROWSER || (process.platform === "win32" ? "msedge" : "chrome");
const ROOM = 3;
const NOTE = `Charge ${Date.now()} eingeräumt`;
const WRITE = { "X-Requested-With": "woodwideweb", "Content-Type": "application/json" };
const results = [];
const problems = [];
let expectedErrors = 0;

function check(name, condition, detail = "") {
  results.push(`${condition ? "PASS" : "FAIL"}  ${name}${detail ? `  -> ${detail}` : ""}`);
  if (!condition) process.exitCode = 1;
}

async function main() {
  const browser = await chromium.launch({ channel: CHANNEL, headless: true });
  const context = await browser.newContext({ viewport: { width: 1360, height: 900 }, locale: "de-DE" });
  await context.addInitScript(() => localStorage.setItem("www.lang", "de"));
  const page = await context.newPage();
  page.on("pageerror", (error) => problems.push(`[pageerror] ${error.message}`));
  page.on("response", (response) => {
    if (response.status() < 400) return;
    if (response.status() === 422 && expectedErrors > 0) expectedErrors -= 1;
    else problems.push(`[http ${response.status()}] ${response.request().method()} ${response.url()}`);
  });
  const go = async (route) => {
    await page.goto(`${BASE}/#${route}`);
    await page.waitForTimeout(1200);
  };
  const api = (path, method = "GET", body) =>
    page.evaluate(
      async ([p, m, b, headers]) => {
        const response = await fetch(`api${p}`, { method: m, headers: m === "GET" ? {} : headers, body: b ? JSON.stringify(b) : undefined });
        return response.json();
      },
      [path, method, body, WRITE],
    );
  const room = async () => (await api("/state")).rooms.find((r) => r.id === ROOM);

  // ---- known starting point ----------------------------------------------------------------
  await go("/");
  await page.waitForSelector(".room-card");
  const profiles = await api("/profiles");
  for (const stale of profiles.filter((p) => p.name === "Smoke Test")) await api(`/profiles/${stale.id}`, "DELETE");
  const groos = profiles.find((p) => p.name.includes("Groos"));
  await api(`/rooms/${ROOM}/profile`, "POST", { profile_id: groos.id, phase_index: 2 });
  await api(`/rooms/${ROOM}/snooze`, "POST", { minutes: 0 });
  const name = (await room()).name;

  // ---- overview ------------------------------------------------------------------------------
  await go("/");
  check("overview shows a card per room", (await page.locator(".room-card").count()) >= 7);
  check("floor plan shows the seven rooms of the building", (await page.locator(".plan .room").count()) === 7);
  check("headline reports the overall state", (await page.locator(".hero .title").innerText()).length > 3);

  await page.locator(".topbar button", { has: page.locator("svg") }).last().click();
  await page.locator(".modal input").fill("Smoke");
  await page.locator(".modal button[type=submit]").click();
  check("name is shown in the header", await page.getByRole("button", { name: "Smoke" }).isVisible());

  await page.locator(".plan .room", { hasText: name }).click();
  await page.waitForSelector(".output-row");
  check("a room on the plan opens its page", (await page.locator("h1").innerText()).includes(name));
  check("room page shows three values", (await page.locator(".metric .value").count()) === 3);

  // ---- manual override ---------------------------------------------------------------------
  const light = page.locator(".output-row", { hasText: "Licht" });
  let lamp = (await room()).outputs.find((o) => o.role === "light");
  const scheduled = lamp.on;
  await light.getByRole("button", { name: scheduled ? "Aus" : "Ein", exact: true }).click();
  await page.waitForTimeout(4000);
  lamp = (await room()).outputs.find((o) => o.role === "light");
  const forced = scheduled ? 0 : 1000;
  check("a manual switch reaches the controller", lamp.mode !== "auto" && lamp.reported === forced, JSON.stringify([lamp.mode, lamp.reported]));
  check("the override has an end", lamp.override_until !== null);
  check("the row shows manual control", (await light.innerText()).includes("Hand"));
  await light.getByRole("button", { name: "Auto", exact: true }).click();
  await page.waitForTimeout(4000);
  lamp = (await room()).outputs.find((o) => o.role === "light");
  check(
    "back on automatic the schedule decides again",
    lamp.mode === "auto" && lamp.on === scheduled && lamp.reported === lamp.desired && lamp.reason.code === "schedule",
    JSON.stringify([lamp.mode, lamp.reported, lamp.reason.code]),
  );

  // ---- settings ------------------------------------------------------------------------------
  await page.getByRole("link", { name: /Einstellungen/ }).click();
  await page.waitForSelector(".band-edit");
  const low = page.getByLabel("Luftfeuchte Ziel von");
  await low.fill("86,5");
  await page.waitForSelector(".savebar");
  check("save bar counts the change", (await page.locator(".savebar b").innerText()).includes("1 Änderung"));
  const humidity = page.locator("section.card", { hasText: "Zielbereich verwenden" }).nth(1);
  check("switching points follow the edit", (await humidity.innerText()).includes("88,6"));
  await low.fill("99");
  check("an impossible band is explained", (await humidity.innerText()).includes("mindestens"));
  check("and cannot be saved", await page.locator(".savebar .btn.primary").isDisabled());
  await low.fill("abc");
  check("text that is not a number blocks saving", await page.locator(".savebar .btn.primary").isDisabled());
  await low.fill("86,5");
  await page.locator(".savebar input").fill("etwas feuchter fahren");
  await page.locator(".savebar .btn.primary").click();
  await page.waitForTimeout(1200);
  check("setting is stored", (await api(`/rooms/${ROOM}`)).settings.humidity.low === 86.5);
  check("save bar disappears after saving", (await page.locator(".savebar").count()) === 0);
  const entry = (await api(`/logbook?room=${ROOM}&category=settings`))[0];
  check(
    "logbook records who changed what and why",
    entry.actor === "Smoke" && entry.details.comment === "etwas feuchter fahren" && entry.details.changes[0].path === "humidity.low",
    JSON.stringify(entry.details.changes),
  );

  expectedErrors = 1;
  const rejected = await api(`/rooms/${ROOM}/settings`, "PUT", { settings: { humidity: { low: 99, high: 90 } } });
  check("the server refuses an impossible band on its own", JSON.stringify(rejected).includes("high must be"));

  // ---- phase, alarm pause, notes -------------------------------------------------------------
  await go(`/room/${ROOM}`);
  await page.getByRole("button", { name: /Weiter zu/ }).click();
  await page.waitForSelector(".modal");
  await page.locator(".modal .btn.primary").click();
  await page.waitForTimeout(1200);
  const applied = await api(`/rooms/${ROOM}`);
  check("the next phase is applied", applied.phase.phase === "Erntephase" && applied.phase.day === 1 && applied.settings.humidity.high === 90);

  await page.getByRole("button", { name: /Alarme pausieren/ }).click();
  await page.locator(".card", { hasText: "Klimaalarme" }).getByRole("button", { name: "1 h", exact: true }).click();
  await page.waitForTimeout(2500);
  check("the alarm pause is shown", await page.getByRole("button", { name: /Alarme pausiert bis/ }).isVisible());

  await page.locator("textarea").first().fill(NOTE);
  await page.getByRole("button", { name: /Notiz eintragen/ }).click();
  await page.waitForTimeout(1200);
  check("a note appears in the room's logbook", (await page.locator(".log").first().innerText()).includes(NOTE));

  await go("/logbook");
  await page.waitForSelector(".log");
  check("logbook lists entries", (await page.locator(".log").count()) >= 5);
  await page.locator("input[type=search]").fill(NOTE);
  await page.waitForTimeout(900);
  check("logbook search finds the note", (await page.locator(".log").count()) === 1);

  // ---- history -------------------------------------------------------------------------------
  await go("/history");
  await page.getByRole("button", { name: "1 h", exact: true }).click();
  await page.waitForTimeout(2500);
  check("history draws charts", (await page.locator(".uplot").count()) >= 3);
  await page.locator("select").first().selectOption("all");
  await page.waitForTimeout(2500);
  check("comparison draws one chart per quantity", (await page.locator(".uplot").count()) === 3);
  check("comparison names the rooms in a legend", (await page.locator(".legend button").count()) >= 6);
  const csv = await page.evaluate(async () => {
    const link = document.querySelector('a[href*="export.csv"]');
    return (await (await fetch(link.getAttribute("href"))).text()).split("\n")[0];
  });
  check("CSV export delivers rows", csv.startsWith("time_utc,epoch,id,name,temperature"), csv);

  // ---- profiles ------------------------------------------------------------------------------
  await go("/profiles");
  await page.getByRole("link", { name: /Neues Profil/ }).click();
  await page.waitForSelector(".savebar");
  await page.locator("label.field", { hasText: "Name" }).first().locator("input").fill("Smoke Test");
  await page.getByLabel("Temperatur Ziel bis").fill("18");
  await page.locator(".savebar .btn.primary").click();
  await page.waitForTimeout(1500);
  const made = (await api("/profiles")).find((p) => p.name === "Smoke Test");
  check("a profile is created with the edited band", Boolean(made) && made.phases[0].settings.temperature.high === 18);
  if (made) await api(`/profiles/${made.id}`, "DELETE");

  // ---- system --------------------------------------------------------------------------------
  await go("/system");
  await page.waitForSelector("section.card h2");
  const prefix = (await api("/state")).devices.find((d) => d.outputs.some((o) => o.room_id === ROOM)).prefix;
  const card = page.locator("section.card", { hasText: prefix }).first();
  await card.getByRole("button", { name: /Details/ }).click();
  const spare = card.locator("tr", { hasText: "OUT7" });
  await spare.locator("select").nth(1).selectOption("circulation");
  await page.waitForTimeout(2500);
  check("an output can be given a function", (await room()).outputs.some((o) => o.name === "OUT7" && o.role === "circulation"));
  await spare.locator("select").nth(1).selectOption("none");
  await page.waitForTimeout(1500);

  await go("/system/data");
  await page.getByRole("button", { name: /Jetzt sichern/ }).click();
  await page.waitForTimeout(3000);
  check("a backup can be created", (await page.locator("table.data code").count()) >= 1);
  await go("/system/info");
  check("info shows the server state", (await page.locator(".kv").last().innerText()).includes("MQTT"));
  await go("/alerts");
  check("alarm page renders", (await page.locator("h1").innerText()).includes("Alarme"));

  await go("/system/info");
  await page.getByRole("button", { name: "English" }).click();
  await page.waitForTimeout(600);
  check("the interface switches to English", await page.getByRole("link", { name: /Logbook/ }).isVisible());
  await page.getByRole("button", { name: "Deutsch" }).click();

  // ---- phone ---------------------------------------------------------------------------------
  const phone = await browser.newContext({ viewport: { width: 390, height: 800 }, locale: "de-DE" });
  const small = await phone.newPage();
  await small.goto(`${BASE}/#/`);
  await small.waitForSelector(".room-card");
  const nav = await small.locator(".nav").boundingBox();
  check("on a phone the navigation sits at the bottom", nav.y > 700, `y=${Math.round(nav.y)}`);
  const width = await small.evaluate(() => document.documentElement.scrollWidth);
  check("on a phone nothing scrolls sideways", width <= 390, `width=${width}`);

  // ---- leave the room as it was ----------------------------------------------------------------
  await api(`/rooms/${ROOM}/profile`, "POST", { profile_id: groos.id, phase_index: 2 });
  await api(`/rooms/${ROOM}/snooze`, "POST", { minutes: 0 });
  await browser.close();
}

main()
  .catch((error) => {
    results.push(`ABORTED  ${error.message.split("\n")[0]}`);
    process.exitCode = 1;
  })
  .finally(() => {
    console.log(results.join("\n"));
    console.log(problems.length ? `BROWSER PROBLEMS:\n${[...new Set(problems)].join("\n")}` : "no browser errors");
    process.exit(process.exitCode || 0);
  });

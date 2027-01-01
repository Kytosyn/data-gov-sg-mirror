#!/usr/bin/env node
// Headless-Chromium UI check for the SG Government Data Archive explorer.
//
// Zero npm dependencies: drives Chrome over the DevTools Protocol using Node's
// built-in WebSocket (Node >= 22). Works fully offline against a file:// page.
//
//   node tests/ui_browser_check.mjs full <index.html|url> --expect <expect.json>
//   node tests/ui_browser_check.mjs fixture <hostile.html> --expect <expect.json>
//
// The page argument is a local path, a file:// URL or an http(s):// URL, so the
// same checks run against a file, a local static server and a live deployment.
//
// Prints one JSON object: { ok, checks: [{name, ok, detail}], observations }
// Exit codes: 0 all checks passed, 1 a check failed, 2 browser/node unavailable.

import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Page argument: a local path, a file:// URL or a http(s):// URL.
function pageUrl(target) {
  if (/^https?:\/\//i.test(target) || target.startsWith("file://")) return target;
  return "file://" + path.resolve(target);
}

function findChrome() {
  const candidates = [];
  if (process.env.CHROME) candidates.push(process.env.CHROME);
  const pw = path.join(os.homedir(), ".cache", "ms-playwright");
  if (fs.existsSync(pw)) {
    for (const entry of fs.readdirSync(pw).sort().reverse()) {
      if (entry.startsWith("chromium-")) {
        candidates.push(path.join(pw, entry, "chrome-linux64", "chrome"));
      }
      if (entry.startsWith("chromium_headless_shell-")) {
        candidates.push(path.join(pw, entry, "chrome-headless-shell-linux64", "chrome-headless-shell"));
      }
    }
  }
  for (const name of ["chromium", "chromium-browser", "google-chrome", "chrome"]) {
    const r = spawnSync("which", [name], { encoding: "utf8" });
    if (r.status === 0 && r.stdout.trim()) candidates.push(r.stdout.trim());
  }
  return candidates.find((p) => fs.existsSync(p)) || null;
}

class Page {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.id = 0;
    this.pending = new Map();
    this.sessionId = null;
    this.consoleErrors = [];
  }

  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((resolve, reject) => {
      this.ws.onopen = () => resolve();
      this.ws.onerror = (ev) => reject(new Error("devtools websocket error: " + (ev.message || "connect failed")));
    });
    this.ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error("cdp error for " + msg.method + ": " + JSON.stringify(msg.error)));
        else resolve(msg.result);
      } else if (msg.method) {
        this.handleEvent(msg);
      }
    };
    const { targetId } = await this.send("Target.createTarget", { url: "about:blank" });
    const attached = await this.send("Target.attachToTarget", { targetId, flatten: true });
    this.sessionId = attached.sessionId;
    await this.send("Page.enable", {}, this.sessionId);
    await this.send("Runtime.enable", {}, this.sessionId);
    await this.send("Log.enable", {}, this.sessionId);
  }

  handleEvent(msg) {
    if (msg.method === "Runtime.exceptionThrown") {
      const d = msg.params.exceptionDetails || {};
      const desc = (d.exception && (d.exception.description || d.exception.value)) || d.text || "unknown";
      this.consoleErrors.push("exception: " + desc);
    } else if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") {
      this.consoleErrors.push("console.error: " +
        (msg.params.args || []).map((a) => a.value || a.description || "").join(" "));
    } else if (msg.method === "Log.entryAdded" && msg.params.entry && msg.params.entry.level === "error") {
      this.consoleErrors.push("log: " + msg.params.entry.text);
    }
  }

  send(method, params = {}, sessionId = undefined) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      const payload = { id, method, params };
      if (sessionId) payload.sessionId = sessionId;
      this.ws.send(JSON.stringify(payload));
    });
  }

  async evaluate(expression) {
    const res = await this.send("Runtime.evaluate", {
      expression, returnByValue: true, awaitPromise: true,
    }, this.sessionId);
    if (res.exceptionDetails) {
      const d = res.exceptionDetails;
      throw new Error("page evaluate failed: " + ((d.exception && d.exception.description) || d.text));
    }
    return res.result.value;
  }

  async goto(url, timeoutMs = 30000) {
    await this.send("Page.navigate", { url }, this.sessionId);
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      try {
        const ready = await this.evaluate(
          "document.readyState === 'complete' && !!document.getElementById('rows') && document.querySelectorAll('#rows tr').length > 0");
        if (ready) return;
      } catch (err) { /* execution context may still be swapping during navigation */ }
      await sleep(100);
    }
    throw new Error("page did not finish rendering within " + timeoutMs + " ms");
  }

  close() {
    try { if (this.ws) this.ws.close(); } catch (err) { /* ignore */ }
  }
}

async function launchChrome(chromePath) {
  const userDir = fs.mkdtempSync(path.join(os.tmpdir(), "sg-gov-ui-"));
  const isHeadlessShell = chromePath.includes("headless-shell");
  const args = [
    "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--disable-extensions",
    "--no-first-run", "--mute-audio", "--remote-debugging-port=0",
    `--user-data-dir=${userDir}`, "--window-size=1280,900", "about:blank",
  ];
  if (!isHeadlessShell) args.unshift("--headless=new");
  const child = spawn(chromePath, args, { stdio: ["ignore", "pipe", "pipe"] });
  let stderr = "";
  const wsUrl = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("chrome did not expose devtools within 20 s: " + stderr.slice(0, 500))), 20000);
    child.stderr.on("data", (buf) => {
      stderr += buf.toString();
      const match = stderr.match(/DevTools listening on (ws:\/\/\S+)/);
      if (match) { clearTimeout(timer); resolve(match[1]); }
    });
    child.on("exit", (code) => {
      clearTimeout(timer);
      reject(new Error("chrome exited early (code " + code + "): " + stderr.slice(0, 500)));
    });
  });
  const cleanup = () => {
    try { child.kill("SIGKILL"); } catch (err) { /* ignore */ }
    try { fs.rmSync(userDir, { recursive: true, force: true }); } catch (err) { /* ignore */ }
  };
  return { wsUrl, cleanup };
}

const fmt = (n) => Number(n).toLocaleString("en-US");

class Checks {
  constructor() {
    this.items = [];
  }
  add(name, ok, detail = "") {
    this.items.push({ name, ok: !!ok, detail: String(detail) });
    return !!ok;
  }
  equal(name, actual, expected) {
    const ok = JSON.stringify(actual) === JSON.stringify(expected);
    return this.add(name, ok, ok ? "" : `actual=${JSON.stringify(actual)} expected=${JSON.stringify(expected)}`);
  }
}

const READ_STATE = `(() => {
  const stats = Array.from(document.querySelectorAll("#stats .stat")).map((el) => el.textContent.trim());
  const rows = Array.from(document.querySelectorAll("#rows tr"));
  const emptyEl = document.querySelector("#rows td.empty");
  return {
    title: document.title,
    stats,
    rowCount: rows.length,
    emptyText: emptyEl ? emptyEl.textContent.trim() : "",
    pinfo: document.getElementById("pinfo").textContent,
    prevDisabled: document.getElementById("prev").disabled,
    nextDisabled: document.getElementById("next").disabled,
    firstRowText: rows.length ? rows[0].textContent.trim() : "",
  };
})()`;

function parseCount(text) {
  return Number(String(text).replace(/[^0-9]/g, ""));
}

// Reads the insights region (#insights) rendered for the current filter:
// region label, awarded total/count, the excluded-collections line and the two
// top-5 tables (caption, scoped headers, row cells as text).
const READ_INSIGHTS = `(() => {
  const region = document.getElementById("insights");
  if (!region) return { missing: true };
  const body = document.getElementById("insights-body");
  const el = (id) => document.getElementById(id);
  const tableOf = (id) => {
    const table = el(id);
    if (!table) return null;
    return {
      caption: (table.querySelector("caption") || { textContent: "" }).textContent.trim(),
      scopeHeaders: table.querySelectorAll("thead th[scope='col']").length,
      headers: Array.from(table.querySelectorAll("thead th")).map((th) => th.textContent.trim()),
      rows: Array.from(table.querySelectorAll("tbody tr")).map((tr) =>
        Array.from(tr.children).map((td) => td.textContent.trim())),
    };
  };
  const heading = region.querySelector("h2");
  const emptyEl = body ? body.querySelector(".sgd-insights__empty") : null;
  return {
    missing: false,
    role: region.getAttribute("role") || "",
    label: region.getAttribute("aria-label") || "",
    heading: heading ? heading.textContent.trim() : "",
    text: region.textContent || "",
    hasScopeLabel: (region.textContent || "").includes("Contract awards only"),
    emptyText: emptyEl ? emptyEl.textContent.trim() : "",
    total: el("insights-total") ? el("insights-total").textContent.trim() : null,
    count: el("insights-count") ? el("insights-count").textContent.trim() : null,
    excluded: el("insights-excluded") ? el("insights-excluded").textContent.trim() : null,
    suppliers: tableOf("insights-suppliers"),
    agencies: tableOf("insights-agencies"),
  };
})()`;

async function setFilters(page, filters) {
  const merged = Object.assign({
    q: "", kind: "", agency: "", cat: "", fresh: "", dfrom: "", dto: "", vmin: "", vmax: "", sort: "date-desc",
  }, filters || {});
  await page.evaluate(`(() => {
    const values = ${JSON.stringify(merged)};
    for (const [id, value] of Object.entries(values)) {
      const el = document.getElementById(id);
      if (!el) throw new Error("missing control #" + id);
      el.value = value;
    }
    document.getElementById("q").dispatchEvent(new Event("input", { bubbles: true }));
    return true;
  })()`);
}

// Apply a filter state and time the synchronous filter+sort+render work
// (performance.now() around the input event, same task, so paint is excluded).
async function timeFilters(page, filters) {
  const merged = Object.assign({
    q: "", kind: "", agency: "", cat: "", fresh: "", dfrom: "", dto: "", vmin: "", vmax: "", sort: "date-desc",
  }, filters || {});
  return page.evaluate(`(() => {
    const values = ${JSON.stringify(merged)};
    for (const [id, value] of Object.entries(values)) {
      const el = document.getElementById(id);
      if (!el) throw new Error("missing control #" + id);
      el.value = value;
    }
    const t0 = performance.now();
    document.getElementById("q").dispatchEvent(new Event("input", { bubbles: true }));
    const rows = document.querySelectorAll("#rows tr").length;
    const t1 = performance.now();
    return { ms: t1 - t0, rows };
  })()`);
}

function parseMoney(text) {
  if (!text || text.includes("—") && text.replace("—", "").trim() === "")
    return null;
  if (text.startsWith("—")) return null;
  let t = text.replace("/mo", "").trim();
  const neg = t.startsWith("−");
  if (neg) t = t.slice(1);
  const m = t.match(/^S\$([\d,.]+)(B|M)?$/);
  if (!m) return NaN;
  let v = Number(m[1].replace(/,/g, ""));
  if (m[2] === "B") v *= 1e9;
  if (m[2] === "M") v *= 1e6;
  return neg ? -v : v;
}

async function readValueColumn(page) {
  return page.evaluate(
    `Array.from(document.querySelectorAll("#rows tr")).map((tr) => tr.children.length >= 6 ? tr.children[5].textContent.trim() : null)`);
}

async function collectAllValues(page) {
  const values = [];
  let guard = 0;
  for (;;) {
    values.push(...await readValueColumn(page));
    if (await page.evaluate(`document.getElementById("next").disabled`)) break;
    await page.evaluate(`document.getElementById("next").click()`);
    if (++guard > 200) throw new Error("paging loop did not terminate");
  }
  return values;
}

async function runFull(page, expect, checks, obs) {
  await page.goto(pageUrl(process.argv[3]));

  // -- initial render -------------------------------------------------------
  const initial = await page.evaluate(READ_STATE);
  obs.initial = initial;
  const meta = expect.meta;
  checks.add("title names snapshot and counts",
    initial.title.includes(`${fmt(meta.datasets)} datasets`) &&
    initial.title.includes(`${fmt(meta.byKind.contract)} contract awards`) &&
    initial.title.includes(`${fmt(meta.byKind.tender)} tenders`) &&
    initial.title.includes(`${fmt(meta.byKind.budget)} budget lines`) &&
    initial.title.includes(`snapshot ${meta.snapshot}`), initial.title);
  checks.equal("initial matching count", parseCount(initial.stats[0]), expect.initialMatching);
  checks.equal("initial datasets stat", parseCount(initial.stats[1]), meta.datasets);
  checks.equal("initial contracts stat", parseCount(initial.stats[2]), meta.byKind.contract);
  checks.equal("initial tenders stat", parseCount(initial.stats[3]), meta.byKind.tender);
  checks.equal("initial budget stat", parseCount(initial.stats[4]), meta.byKind.budget);
  checks.equal("initial agencies seen stat", parseCount(initial.stats[5]), meta.agencies);
  checks.equal("initial records in archive stat", parseCount(initial.stats[6]), meta.records);
  checks.equal("initial rows rendered", initial.rowCount, Math.min(100, expect.initialMatching));
  const totalPages = Math.max(1, Math.ceil(expect.initialMatching / 100));
  checks.add("initial pager text",
    initial.pinfo.startsWith(`Showing 1–100 of ${fmt(expect.initialMatching)}`) &&
    initial.pinfo.includes(`page 1 of ${fmt(totalPages)}`), initial.pinfo);
  checks.add("initial prev disabled", initial.prevDisabled === true);
  checks.add("initial next enabled", initial.nextDisabled === false);

  const options = await page.evaluate(`({
    kind: Array.from(document.querySelectorAll("#kind option")).map((o) => o.value),
    kindLabels: Array.from(document.querySelectorAll("#kind option")).map((o) => o.textContent),
    agency: Array.from(document.querySelectorAll("#agency option")).map((o) => o.textContent),
    agencyValues: Array.from(document.querySelectorAll("#agency option")).map((o) => o.value),
    cat: Array.from(document.querySelectorAll("#cat option")).map((o) => o.textContent),
    catValues: Array.from(document.querySelectorAll("#cat option")).map((o) => o.value),
  })`);
  obs.options = { kind: options.kind, agencyCount: options.agency.length, catCount: options.cat.length };
  checks.equal("kind options", options.kind, ["", "dataset", "contract", "tender", "budget"]);
  checks.add("kind labels carry counts",
    options.kindLabels[1].includes(fmt(meta.datasets)) &&
    options.kindLabels[2].includes(fmt(meta.byKind.contract)) &&
    options.kindLabels[3].includes(fmt(meta.byKind.tender)) &&
    options.kindLabels[4].includes(fmt(meta.byKind.budget)), options.kindLabels.join(" | "));
  checks.equal("agency option count (All + every agency)", options.agency.length, 1 + meta.agencies);
  checks.equal("category option count (All + every category)", options.cat.length, 1 + meta.categories);
  checks.add("agency options match payload AG",
    JSON.stringify(options.agencyValues.slice(1)) === JSON.stringify(expect.agencies), options.agency.length);
  checks.add("category options match payload CAT",
    JSON.stringify(options.catValues.slice(1)) === JSON.stringify(expect.categories), options.cat.length);

  // -- accessibility markup, metadata and fonts ------------------------------
  const markup = await page.evaluate(`(() => {
    const ids = ["q","kind","agency","cat","fresh","sort","dfrom","dto","vmin","vmax","prev","next"];
    const controls = ids.map((id) => {
      const el = document.getElementById(id);
      return {
        id, exists: !!el,
        labels: el && el.labels ? el.labels.length : 0,
        ariaLabel: el ? (el.getAttribute("aria-label") || "") : "",
        text: el ? (el.textContent || "").trim() : "",
      };
    });
    const stats = document.getElementById("stats");
    const table = document.getElementById("tbl");
    const caption = table ? table.querySelector("caption") : null;
    const contentOf = (sel, attr) => {
      const el = document.querySelector(sel);
      return el ? el.getAttribute(attr) : "";
    };
    const icon = document.querySelector('link[rel="icon"]');
    return {
      controls,
      statsLive: stats ? stats.getAttribute("aria-live") : null,
      statsRole: stats ? stats.getAttribute("role") : null,
      caption: caption ? caption.textContent.trim() : "",
      scopedHeaders: document.querySelectorAll("#tbl thead th[scope='col']").length,
      lang: document.documentElement.getAttribute("lang") || "",
      themeColor: contentOf('meta[name="theme-color"]', "content"),
      description: contentOf('meta[name="description"]', "content"),
      ogTitle: contentOf('meta[property="og:title"]', "content"),
      favicon: icon ? icon.getAttribute("href") : "",
      hasThemeAttr: document.documentElement.hasAttribute("data-theme"),
      themeToggles: Array.from(document.querySelectorAll("button, input[type=button], [role=switch]"))
        .filter((b) => /theme|dark mode|light mode/i.test((b.textContent || "") + " " + (b.getAttribute("aria-label") || ""))).length,
      fontFamily: getComputedStyle(document.body).fontFamily,
    };
  })()`);
  obs.markup = markup;
  const unnamed = markup.controls.filter((c) => !c.exists || (!(c.labels >= 1) && !c.ariaLabel && !c.text));
  checks.add("every control exists with an accessible name", unnamed.length === 0, JSON.stringify(unnamed));
  const named = markup.controls.filter((c) => c.labels >= 1 || c.ariaLabel || c.text);
  checks.equal("all 12 controls have an accessible name", named.length, 12);
  checks.add("form controls are labelled with label[for] or aria-label",
    markup.controls.filter((c) => c.labels >= 1 || c.ariaLabel).length >= 10,
    markup.controls.filter((c) => c.labels >= 1 || c.ariaLabel).map((c) => c.id).join(","));
  checks.add("result count is a polite live region", markup.statsLive === "polite" && markup.statsRole === "status",
    markup.statsLive + "/" + markup.statsRole);
  checks.add("table has a caption and scoped column headers", markup.caption.length > 0 && markup.scopedHeaders === 6,
    markup.caption + " / " + markup.scopedHeaders);
  checks.add("document language is declared", markup.lang === "en", markup.lang);
  checks.add("theme-color meta is #0c0f12", markup.themeColor.toLowerCase() === "#0c0f12", markup.themeColor);
  checks.add("favicon is a self-contained data URI", markup.favicon.startsWith("data:image/svg+xml,"),
    markup.favicon.slice(0, 48));
  checks.add("no manual theme toggle and no data-theme attribute",
    markup.hasThemeAttr === false && markup.themeToggles === 0,
    "data-theme=" + markup.hasThemeAttr + " toggles=" + markup.themeToggles);
  checks.add("og:title names the snapshot and the dataset count",
    markup.ogTitle.includes(`snapshot ${meta.snapshot}`) && markup.ogTitle.includes(`${fmt(meta.datasets)} datasets`),
    markup.ogTitle);
  checks.add("meta description present", markup.description.length > 20, markup.description.slice(0, 60));
  checks.add("Fira Sans is the computed UI font", /Fira Sans/.test(markup.fontFamily), markup.fontFamily);

  const fontStatus = await page.evaluate(`document.fonts.ready.then(() => ({
    firaSans: document.fonts.check('16px "Fira Sans"'),
    firaCode: document.fonts.check('16px "Fira Code"'),
    loaded: Array.from(document.fonts).filter((f) => f.status === "loaded").map((f) => f.family + " " + f.weight),
  }))`);
  obs.fonts = fontStatus;
  checks.add("embedded Fira Sans and Fira Code faces load in the browser",
    fontStatus.firaSans && fontStatus.firaCode && fontStatus.loaded.length >= 2,
    JSON.stringify(fontStatus));

  // -- prefers-color-scheme: dark is the default, light follows the device ---
  async function themeColors(value) {
    await page.send("Emulation.setEmulatedMedia",
      { features: [{ name: "prefers-color-scheme", value }] }, page.sessionId);
    await sleep(80);
    return page.evaluate(`(() => {
      const body = getComputedStyle(document.body);
      const root = getComputedStyle(document.documentElement);
      return { bg: body.backgroundColor, text: body.color, scheme: root.colorScheme };
    })()`);
  }
  const darkTheme = await themeColors("dark");
  const lightTheme = await themeColors("light");
  await page.send("Emulation.setEmulatedMedia", { features: [] }, page.sessionId);
  await sleep(50);
  obs.theme = { dark: darkTheme, light: lightTheme };
  checks.equal("prefers-color-scheme: dark body background #0c0f12", darkTheme.bg, "rgb(12, 15, 18)");
  checks.equal("prefers-color-scheme: dark body text #e8ecef", darkTheme.text, "rgb(232, 236, 239)");
  checks.add("prefers-color-scheme: dark color-scheme dark", String(darkTheme.scheme).includes("dark"), darkTheme.scheme);
  checks.equal("prefers-color-scheme: light body background #f4f6f7", lightTheme.bg, "rgb(244, 246, 247)");
  checks.equal("prefers-color-scheme: light body text #0c0f12", lightTheme.text, "rgb(12, 15, 18)");
  checks.add("prefers-color-scheme: light color-scheme light", String(lightTheme.scheme).includes("light"), lightTheme.scheme);

  // -- freshness summary strip and filter ------------------------------------
  const fresh = await page.evaluate(`({
    chips: Array.from(document.querySelectorAll("#freshness .kyt-badge")).map((el) => el.textContent.trim()),
    options: Array.from(document.querySelectorAll("#fresh option")).map((o) => ({ value: o.value, text: o.textContent })),
  })`);
  obs.freshness = fresh;
  checks.equal("freshness filter options", fresh.options.map((o) => o.value),
    ["", "fresh", "recent", "aging", "old", "stale"]);
  const freshKeys = ["fresh", "recent", "aging", "old", "stale"];
  checks.add("freshness chips carry the bucket counts",
    fresh.chips.length === 5 && freshKeys.every((k, i) => fresh.chips[i].includes(fmt(expect.freshness[k]))),
    fresh.chips.join(" | "));
  checks.add("freshness filter labels carry the bucket counts",
    fresh.options.slice(1).every((o) => o.text.includes(fmt(expect.freshness[o.value]))),
    fresh.options.map((o) => o.text).join(" | "));

  // -- paging ---------------------------------------------------------------
  await page.evaluate(`document.getElementById("next").click()`);
  const page2 = await page.evaluate(READ_STATE);
  checks.add("next page pager text",
    page2.pinfo.startsWith(`Showing 101–200 of ${fmt(expect.initialMatching)}`) &&
    page2.pinfo.includes("page 2 of"), page2.pinfo);
  checks.add("next page shows different rows", page2.firstRowText !== initial.firstRowText);
  checks.add("prev enabled on page 2", page2.prevDisabled === false);
  await page.evaluate(`document.getElementById("prev").click()`);
  const back1 = await page.evaluate(READ_STATE);
  checks.add("prev returns to first page", back1.firstRowText === initial.firstRowText && back1.prevDisabled === true,
    back1.pinfo);

  // -- filter / search queries ---------------------------------------------
  obs.queries = {};
  for (const query of expect.queries) {
    await setFilters(page, query.filters);
    const state = await page.evaluate(READ_STATE);
    obs.queries[query.name] = state;
    const detail = `${query.name}: ${state.pinfo} | ${state.stats.join(" / ")}`;
    const prefix = query.name + ": ";
    checks.add(prefix + "matching count", parseCount(state.stats[0]) === query.total, detail);
    checks.equal(prefix + "byKind stats", [
      parseCount(state.stats[1]), parseCount(state.stats[2]),
      parseCount(state.stats[3]), parseCount(state.stats[4]),
    ], [query.byKind.dataset, query.byKind.contract, query.byKind.tender, query.byKind.budget]);
    checks.add(prefix + "agencies stat", parseCount(state.stats[5]) === query.agencies, detail);
    if (query.total === 0) {
      checks.add(prefix + "empty state",
        state.emptyText === "No records match these filters." &&
        state.pinfo === "No results" && state.prevDisabled && state.nextDisabled &&
        state.rowCount === 1, `${state.emptyText} | ${state.pinfo}`);
    } else {
      const shown = Math.min(100, query.total);
      checks.add(prefix + "row count", state.rowCount === shown, state.rowCount);
      checks.add(prefix + "pager text",
        state.pinfo.startsWith(`Showing 1–${fmt(shown)} of ${fmt(query.total)}`) &&
        state.pinfo.includes(`page 1 of ${fmt(Math.max(1, Math.ceil(query.total / 100)))}`) &&
        state.prevDisabled === true && state.nextDisabled === (query.total <= 100),
        state.pinfo);
    }
  }

  // -- sorting: nulls last, monotonic values ---------------------------------
  async function checkSort(query, direction) {
    const prefix = `sort(${query.name}): `;
    await setFilters(page, query.filters);
    const values = await collectAllValues(page);
    const parsed = values.map(parseMoney);
    const bad = parsed.some((v) => Number.isNaN(v));
    checks.add(prefix + "values parse", !bad, values.slice(0, 3).join(" | "));
    if (bad) return;
    const numeric = parsed.filter((v) => v !== null);
    const nulls = parsed.length - numeric.length;
    checks.equal(prefix + "row total", values.length, query.total);
    checks.equal(prefix + "numeric count", numeric.length, query.numeric);
    checks.equal(prefix + "null count", nulls, query.nulls);
    let monotonic = true;
    for (let i = 1; i < numeric.length; i++) {
      if (direction === "asc" && numeric[i] < numeric[i - 1]) monotonic = false;
      if (direction === "desc" && numeric[i] > numeric[i - 1]) monotonic = false;
    }
    checks.add(prefix + "values ordered", monotonic,
      `${numeric.slice(0, 3).join(", ")} ... ${numeric.slice(-3).join(", ")}`);
    const firstNull = parsed.indexOf(null);
    checks.add(prefix + "nulls last",
      firstNull === -1 || parsed.slice(firstNull).every((v) => v === null),
      `firstNull=${firstNull}`);
  }
  const ascQuery = expect.queries.find((q) => q.name === "state_property_asc");
  const descQuery = expect.queries.find((q) => q.name === "state_property_desc");
  await checkSort(ascQuery, "asc");
  await checkSort(descQuery, "desc");

  // -- insights: contract-award rollup over the whole filtered set -----------
  obs.insights = {};
  const insightStates = {};
  for (const item of expect.insights || []) {
    await setFilters(page, item.filters || {});
    const ins = await page.evaluate(READ_INSIGHTS);
    insightStates[item.name] = ins;
    obs.insights[item.name] = {
      total: ins.total, count: ins.count, excluded: ins.excluded, emptyText: ins.emptyText,
      suppliers: ins.suppliers ? ins.suppliers.rows.length : null,
      agencies: ins.agencies ? ins.agencies.rows.length : null,
    };
    const prefix = `insights(${item.name}): `;
    checks.add(prefix + "labelled region, heading and scope label",
      ins.role === "region" && ins.label === "Insights for this filter" &&
      ins.heading.length > 0 && ins.hasScopeLabel,
      `${ins.role} | ${ins.label} | ${ins.heading} | scope=${ins.hasScopeLabel}`);
    checks.add(prefix + "no NaN / undefined / Infinity",
      !/NaN|undefined|Infinity/.test(ins.text), ins.text.slice(0, 240));
    const exp = item.expected;
    if (exp.empty) {
      checks.add(prefix + "empty state sentence and no tables",
        ins.emptyText === exp.emptyText && ins.total === null && ins.count === null &&
        ins.excluded === null && ins.suppliers === null && ins.agencies === null,
        `${ins.emptyText} | total=${ins.total} suppliers=${!!ins.suppliers} agencies=${!!ins.agencies}`);
      continue;
    }
    checks.add(prefix + "awarded total and row count",
      ins.total === exp.totalText && ins.count === exp.countText,
      `${ins.total} / ${ins.count} vs ${exp.totalText} / ${exp.countText}`);
    checks.add(prefix + "excluded collections line",
      exp.excludedText ? ins.excluded === exp.excludedText : ins.excluded === null,
      `${ins.excluded} vs ${JSON.stringify(exp.excludedText)}`);
    const wantSup = exp.suppliers.map((s) => [s.name, s.valueText, s.rowsText, s.shareText]);
    checks.add(prefix + "top 5 suppliers (name, awarded, rows, share)",
      !!ins.suppliers && ins.suppliers.rows.length <= 5 &&
      ins.suppliers.caption.startsWith("Top 5 suppliers") && ins.suppliers.scopeHeaders === 4 &&
      JSON.stringify(ins.suppliers.rows) === JSON.stringify(wantSup),
      JSON.stringify(ins.suppliers && ins.suppliers.rows) + " vs " + JSON.stringify(wantSup));
    const wantAg = exp.agencies.map((a) => [a.name, a.valueText, a.rowsText]);
    checks.add(prefix + "top 5 agencies (name, awarded, rows)",
      !!ins.agencies && ins.agencies.rows.length <= 5 &&
      ins.agencies.caption.startsWith("Top 5 agencies") && ins.agencies.scopeHeaders === 3 &&
      JSON.stringify(ins.agencies.rows) === JSON.stringify(wantAg),
      JSON.stringify(ins.agencies && ins.agencies.rows) + " vs " + JSON.stringify(wantAg));
  }

  // Sorting must not change the rollup; a supplier search narrows it.
  const hdbState = insightStates["hdb_contracts"];
  const hdbFilters = ((expect.insights || []).find((x) => x.name === "hdb_contracts") || {}).filters || {};
  const signature = (ins) => JSON.stringify([ins.total, ins.count, ins.excluded,
    ins.suppliers && ins.suppliers.rows, ins.agencies && ins.agencies.rows]);
  for (const sort of ["value-asc", "agency-asc", "title-asc"]) {
    await setFilters(page, Object.assign({}, hdbFilters, { sort }));
    const ins = await page.evaluate(READ_INSIGHTS);
    checks.add(`insights: sorting by ${sort} keeps the numbers unchanged`,
      !!hdbState && signature(ins) === signature(hdbState), signature(ins).slice(0, 220));
  }
  const narrowedState = insightStates["supplier_search"];
  checks.add("insights: filtering by a supplier narrows the rollup",
    !!hdbState && !!narrowedState &&
    parseCount(narrowedState.count) < parseCount(hdbState.count) &&
    narrowedState.suppliers.rows.length <= hdbState.suppliers.rows.length,
    `${narrowedState && narrowedState.count} < ${hdbState && hdbState.count}`);

  // -- dataset row rendering: link, coverage, description, format tag --------
  await setFilters(page, { q: expect.dataset.id, kind: "dataset" });
  const datasetRow = await page.evaluate(`(() => {
    const row = document.querySelector("#rows tr");
    if (!row) return null;
    const a = row.querySelector("td.name a");
    const sub = row.querySelector("td.name .sub2");
    const desc = row.querySelector("td.name .sgd-desc");
    const catTag = row.querySelector("td.cat .kyt-badge");
    const dateEl = row.querySelector("td.date");
    const ageTip = dateEl ? dateEl.querySelector("[title]") : null;
    return {
      anchor: a ? { href: a.getAttribute("href"), target: a.getAttribute("target"), rel: a.getAttribute("rel"), text: a.textContent } : null,
      sub2: sub ? sub.textContent : "",
      descText: desc ? desc.textContent.trim() : "",
      descTitle: desc ? (desc.getAttribute("title") || "") : "",
      catTag: catTag ? catTag.textContent.trim() : "",
      catTagClass: catTag ? catTag.getAttribute("class") : "",
      ageTitle: ageTip ? (ageTip.getAttribute("title") || "") : "",
      text: row.textContent,
    };
  })()`);
  obs.datasetRow = datasetRow;
  checks.add("dataset row found", !!datasetRow);
  if (datasetRow) {
    checks.equal("dataset link href", datasetRow.anchor && datasetRow.anchor.href,
      `https://data.gov.sg/datasets/${expect.dataset.id}/view`);
    checks.add("dataset link target/rel",
      datasetRow.anchor && datasetRow.anchor.target === "_blank" &&
      String(datasetRow.anchor.rel).includes("noopener"), JSON.stringify(datasetRow.anchor));
    checks.equal("dataset link text", datasetRow.anchor && datasetRow.anchor.text, expect.dataset.name);
    checks.add("coverage line shown",
      datasetRow.sub2.includes(`coverage ${expect.dataset.covStart.slice(0, 10)} → ${expect.dataset.covEnd.slice(0, 10)}`),
      datasetRow.sub2);
    checks.equal("dataset description shown on the row", datasetRow.descText, expect.dataset.description);
    checks.equal("dataset description carries the full text as title", datasetRow.descTitle,
      expect.dataset.descriptionFull);
    checks.equal("dataset format tag text", datasetRow.catTag, expect.dataset.format);
    checks.add("dataset format tag is a kyt badge", /kyt-badge/.test(datasetRow.catTagClass), datasetRow.catTagClass);
    checks.add("freshness badge explains the age in its title",
      datasetRow.ageTitle.startsWith("Updated ") && datasetRow.ageTitle.includes("snapshot"),
      datasetRow.ageTitle);
  }

  await setFilters(page, { q: expect.deprecated.id, kind: "dataset" });
  const dep = await page.evaluate(`(() => {
    const badges = Array.from(document.querySelectorAll("#rows .tag.k-deprecated")).map((el) => el.textContent.trim());
    return { badges, rows: document.querySelectorAll("#rows tr").length };
  })()`);
  obs.deprecated = dep;
  checks.add("deprecated badge rendered", dep.badges.length >= 1 && dep.badges.includes("deprecated"),
    JSON.stringify(dep));

  // -- search speed: synchronous filter + sort + render latency --------------
  const timingCases = [
    ["all_newest_first", {}],
    ["all_title_asc", { sort: "title-asc" }],
    ["all_agency_asc", { sort: "agency-asc" }],
    ["search_glossary", { q: "glossary" }],
    ["search_singapore", { q: "singapore" }],
    ["search_multiword", { q: "ministry budget" }],
    ["kind_contract_value_desc", { kind: "contract", sort: "value-desc" }],
    ["insights_all_contracts_agency_asc", { kind: "contract", sort: "agency-asc" }],
    ["fresh_stale", { kind: "dataset", fresh: "stale" }],
  ];
  obs.timing = {};
  for (const [name, filters] of timingCases) {
    const measured = await timeFilters(page, filters);
    obs.timing[name] = Math.round(measured.ms * 10) / 10;
    checks.add(`search speed: ${name} under 1000 ms`, measured.ms < 1000, `${measured.ms.toFixed(1)} ms`);
  }
  checks.add("insights: largest case (all 17,825 contract awards) renders under 1000 ms",
    obs.timing["insights_all_contracts_agency_asc"] < 1000,
    `${obs.timing["insights_all_contracts_agency_asc"]} ms`);
  await setFilters(page, { kind: "contract" });
  const largest = await page.evaluate(READ_INSIGHTS);
  const largestExpected = ((expect.insights || []).find((x) => x.name === "all_contracts") || {}).expected || {};
  checks.add("insights: largest case awarded total and row count",
    largest.total === largestExpected.totalText && largest.count === largestExpected.countText,
    `${largest.total} / ${largest.count} vs ${largestExpected.totalText} / ${largestExpected.countText}`);
  await setFilters(page, {});

  // -- console hygiene -------------------------------------------------------
  checks.add("no console errors or uncaught exceptions", page.consoleErrors.length === 0,
    page.consoleErrors.join(" || "));
}

async function runFixture(page, expect, checks, obs) {
  await page.goto(pageUrl(process.argv[3]));
  const state = await page.evaluate(READ_STATE);
  obs.initial = state;
  checks.equal("fixture total rows", parseCount(state.stats[0]), expect.total);
  checks.equal("fixture rows rendered", state.rowCount, Math.min(100, expect.total));

  // Insights on the hostile fixture: a blank-party contract row and an
  // ampersand/angle-bracket agency — all rendered as text, never markup.
  const insightDom = await page.evaluate(`(() => {
    const region = document.getElementById("insights");
    return {
      injected: document.querySelectorAll("#insights img, #insights svg, #insights b, #insights i, #insights u, #insights em, #insights x, #insights script").length,
      text: region ? region.textContent : "",
      total: document.getElementById("insights-total") ? document.getElementById("insights-total").textContent.trim() : null,
      suppliers: document.getElementById("insights-suppliers")
        ? Array.from(document.querySelectorAll("#insights-suppliers tbody tr"))
            .map((tr) => Array.from(tr.children).map((td) => td.textContent.trim()))
        : null,
    };
  })()`);
  obs.insights = { injected: insightDom.injected, total: insightDom.total,
    suppliers: insightDom.suppliers ? insightDom.suppliers.length : null };
  checks.equal("no element injected into insights", insightDom.injected, 0);
  checks.add("insights renders hostile agency and supplier as text",
    insightDom.text.includes(expect.hostileAgency) && insightDom.text.includes("<i>supplier</i>"),
    insightDom.text.slice(0, 240));
  checks.add("insights shows one (not stated) supplier line when fewer than 5 named suppliers exist",
    insightDom.text.includes("(not stated)"), insightDom.text.slice(0, 240));
  checks.add("insights awarded total on the hostile fixture",
    insightDom.total === expect.insightsTotal, `${insightDom.total} vs ${expect.insightsTotal}`);

  const dom = await page.evaluate(`({
    injected: document.querySelectorAll("#rows img, #rows svg, #rows b, #rows i, #rows u, #rows em, #rows x, #rows script").length,
    rowsText: document.getElementById("rows").textContent,
    xss: typeof window.__xss,
    scripts: document.querySelectorAll("script").length,
    anchors: Array.from(document.querySelectorAll("#rows td.name a")).map((a) => ({
      href: a.getAttribute("href"), rel: a.getAttribute("rel"), target: a.getAttribute("target"), text: a.textContent,
    })),
    agencyOptions: Array.from(document.querySelectorAll("#agency option")).map((o) => o.textContent),
    agencyChildren: document.querySelectorAll("#agency option *").length,
    catOptions: Array.from(document.querySelectorAll("#cat option")).map((o) => o.textContent),
    catChildren: document.querySelectorAll("#cat option *").length,
    catCellText: Array.from(document.querySelectorAll("#rows td.cat")).map((el) => el.textContent.trim()),
    catCellChildren: document.querySelectorAll("#rows td.cat .kyt-badge *").length,
    descChildren: document.querySelectorAll("#rows td.name .sgd-desc *").length,
    descTexts: Array.from(document.querySelectorAll("#rows td.name .sgd-desc")).map((el) => el.textContent.trim()),
    statsChildren: document.querySelectorAll("#stats img, #stats svg, #stats u, #stats i, #stats em").length,
    title: document.title,
  })`);
  obs.dom = { injected: dom.injected, xss: dom.xss, scripts: dom.scripts, anchors: dom.anchors.length };

  checks.equal("no element injected into rows", dom.injected, 0);
  checks.equal("no script element injected", dom.scripts, 1);
  checks.equal("window.__xss never set", dom.xss, "undefined");
  checks.equal("no element injected into stats", dom.statsChildren, 0);
  checks.add("hostile dataset name rendered as text", dom.rowsText.includes(expect.hostileName));
  checks.add("hostile second dataset name rendered as text", dom.rowsText.includes("Dataset With Hostile ID"));
  checks.add("hostile dataset description rendered as text", dom.rowsText.includes(expect.hostileDesc),
    dom.descTexts.join(" | ").slice(0, 200));
  checks.equal("no elements inside description lines", dom.descChildren, 0);
  checks.equal("no elements inside format tags", dom.catCellChildren, 0);
  checks.add("hostile dataset format tag rendered as text",
    dom.catCellText.includes(expect.hostileFormat), JSON.stringify(dom.catCellText));
  checks.add("hostile id dataset has no link",
    dom.anchors.every((a) => !a.href.includes("<b") && !a.text.includes("Dataset With Hostile ID")),
    JSON.stringify(dom.anchors.map((a) => a.text).slice(0, 4)));
  const evilAnchor = dom.anchors.find((a) => a.href && a.href.includes(expect.datasetId));
  checks.add("valid dataset keeps its link",
    !!evilAnchor && evilAnchor.href === `https://data.gov.sg/datasets/${expect.datasetId}/view` &&
    evilAnchor.target === "_blank" && String(evilAnchor.rel).includes("noopener"), JSON.stringify(evilAnchor));

  checks.add("agency dropdown has the raw hostile agency as text",
    dom.agencyOptions.includes(expect.hostileAgency), JSON.stringify(dom.agencyOptions));
  checks.equal("no elements inside agency options", dom.agencyChildren, 0);
  checks.add("category dropdown has hostile category as text",
    dom.catOptions.some((o) => o.startsWith("<b>cat</b> (")) &&
    dom.catOptions.some((o) => o.startsWith("<svg onload=window.__xss=7> (")),
    JSON.stringify(dom.catOptions));
  checks.equal("no elements inside category options", dom.catChildren, 0);

  // description-only search still works on the escaped page
  await setFilters(page, { q: "glossarytoken" });
  const descSearch = await page.evaluate(`({
    matching: Number(document.querySelector("#stats .stat").textContent.replace(/[^0-9]/g, "")),
    injected: document.querySelectorAll("#rows img, #rows svg, #rows b, #rows i, #rows u, #rows em, #rows x, #rows script").length,
    rowsText: document.getElementById("rows").textContent,
  })`);
  obs.descSearch = { matching: descSearch.matching, injected: descSearch.injected };
  checks.add("description-only search finds the dataset", descSearch.matching === 1, descSearch.matching);
  checks.equal("description search results stay escaped", descSearch.injected, 0);
  checks.add("description search shows the hostile description as text",
    descSearch.rowsText.includes(expect.hostileDesc));

  // search still works on the escaped page and keeps rows escaped
  await setFilters(page, { q: "supplier" });
  const afterSearch = await page.evaluate(`({
    matching: Number(document.querySelector("#stats .stat").textContent.replace(/[^0-9]/g, "")),
    injected: document.querySelectorAll("#rows img, #rows svg, #rows b, #rows i, #rows u, #rows em, #rows x, #rows script").length,
    rowsText: document.getElementById("rows").textContent,
  })`);
  obs.afterSearch = { matching: afterSearch.matching, injected: afterSearch.injected };
  checks.add("search finds supplier party text", afterSearch.matching >= 1, afterSearch.matching);
  checks.equal("search results stay escaped", afterSearch.injected, 0);
  checks.add("searched row shows hostile party as text", afterSearch.rowsText.includes("<i>supplier</i>"));

  await setFilters(page, { q: "quoted" });
  const quoted = await page.evaluate(`({
    matching: Number(document.querySelector("#stats .stat").textContent.replace(/[^0-9]/g, "")),
    injected: document.querySelectorAll("#rows img, #rows svg, #rows b, #rows i, #rows u, #rows em, #rows x, #rows script").length,
  })`);
  obs.afterQuoted = quoted;
  checks.add("search finds hostile dataset/record text", quoted.matching >= 3, JSON.stringify(quoted));
  checks.equal("quoted results stay escaped", quoted.injected, 0);

  checks.add("no console errors or uncaught exceptions", page.consoleErrors.length === 0,
    page.consoleErrors.join(" || "));
}

async function main() {
  const mode = process.argv[2];
  if (!["full", "fixture"].includes(mode)) {
    console.error("usage: ui_browser_check.mjs <full|fixture> <html-path|url> --expect <json>");
    process.exit(2);
  }
  let expectPath = null;
  for (let i = 4; i < process.argv.length; i++) {
    if (process.argv[i] === "--expect") expectPath = process.argv[i + 1];
  }
  const expect = JSON.parse(fs.readFileSync(expectPath, "utf8"));
  const chromePath = findChrome();
  if (!chromePath) {
    process.stdout.write(JSON.stringify({ ok: false, unavailable: "no chrome binary found" }) + "\n");
    process.exit(2);
  }

  let chrome = null;
  let page = null;
  try {
    chrome = await launchChrome(chromePath);
    page = new Page(chrome.wsUrl);
    await page.connect();
    const checks = new Checks();
    const observations = {};
    if (mode === "full") {
      await runFull(page, expect, checks, observations);
    } else {
      await runFixture(page, expect, checks, observations);
    }
    const ok = checks.items.every((c) => c.ok);
    process.stdout.write(JSON.stringify({ ok, checks: checks.items, observations }) + "\n");
    cleanup(chrome, page);
    process.exit(ok ? 0 : 1);
  } catch (err) {
    cleanup(chrome, page);
    process.stdout.write(JSON.stringify({
      ok: false,
      error: String((err && err.stack) || err),
      consoleErrors: page ? page.consoleErrors : [],
    }) + "\n");
    process.exit(1);
  }
}

function cleanup(chrome, page) {
  if (page) page.close();
  if (chrome) chrome.cleanup();
}

main();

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
    ["fresh_stale", { kind: "dataset", fresh: "stale" }],
  ];
  obs.timing = {};
  for (const [name, filters] of timingCases) {
    const measured = await timeFilters(page, filters);
    obs.timing[name] = Math.round(measured.ms * 10) / 10;
    checks.add(`search speed: ${name} under 1000 ms`, measured.ms < 1000, `${measured.ms.toFixed(1)} ms`);
  }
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

// ---------------------------------------------------------------------------
// CSV export mode: drive #export, capture the exported CSV and write it out.
//
// The CSV itself is asserted in Python (tests/test_export.py) with the stdlib
// csv parser — this mode only runs the page and hands the bytes back. The
// Blob is captured by wrapping URL.createObjectURL / revokeObjectURL and
// document.createElement("a"); a real download is also performed and compared
// byte for byte, so the object URL is proven to survive revocation.

const CSV_COLUMNS = ["title", "collection", "agency", "category", "date", "value",
  "unit", "party", "reference", "note", "dataset_id", "description"];

// RFC 4180 parser (quoted fields, doubled quotes, LF or CRLF, embedded newlines).
function parseCsv(text) {
  const records = [];
  let row = [];
  let field = "";
  let quoted = false;
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"') {
        if (text[i + 1] === '"') { field += '"'; i += 2; continue; }
        quoted = false; i += 1; continue;
      }
      field += ch; i += 1; continue;
    }
    if (ch === '"' && field === "") { quoted = true; i += 1; continue; }
    if (ch === ",") { row.push(field); field = ""; i += 1; continue; }
    if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i += 1;
      row.push(field); field = "";
      records.push(row); row = [];
      i += 1; continue;
    }
    field += ch; i += 1;
  }
  if (field !== "" || row.length) { row.push(field); records.push(row); }
  return records;
}

async function captureExport(page) {
  return page.evaluate(`(async () => {
    if (!window.__exportProbe) {
      const origCreate = URL.createObjectURL.bind(URL);
      const origRevoke = URL.revokeObjectURL.bind(URL);
      const origCreateEl = document.createElement.bind(document);
      window.__exportProbe = { calls: [], revokes: [], anchors: [] };
      URL.createObjectURL = function (blob) {
        const url = origCreate(blob);
        window.__exportProbe.calls.push({ blob, url });
        return url;
      };
      URL.revokeObjectURL = function (url) {
        window.__exportProbe.revokes.push(url);
        return origRevoke(url);
      };
      document.createElement = function (tag) {
        const el = origCreateEl(tag);
        if (String(tag).toLowerCase() === "a") window.__exportProbe.anchors.push(el);
        return el;
      };
    }
    const probe = window.__exportProbe;
    const before = { calls: probe.calls.length, revokes: probe.revokes.length, anchors: probe.anchors.length };
    const btn = document.getElementById("export");
    if (!btn) return { missing: true };
    const disabled = btn.disabled;
    const button = { text: (btn.textContent || "").trim(), className: btn.className || "", type: btn.getAttribute("type") || "" };
    const pinfo = document.getElementById("pinfo");
    const row = btn.parentElement;
    if (!disabled) btn.click();
    const call = probe.calls.length > before.calls ? probe.calls[probe.calls.length - 1] : null;
    const anchor = probe.anchors.length > before.anchors ? probe.anchors[probe.anchors.length - 1] : null;
    let text = null;
    let bom = null;
    if (call) {
      const buf = new Uint8Array(await call.blob.arrayBuffer());
      bom = [buf[0], buf[1], buf[2]];
      // ignoreBOM keeps the U+FEFF character in the string (Blob.text() strips it)
      text = new TextDecoder("utf-8", { ignoreBOM: true }).decode(buf);
    }
    return {
      disabled, button, captured: !!call, text, bom,
      url: call ? call.url : "",
      blobType: call ? call.blob.type : "",
      blobSize: call ? call.blob.size : 0,
      revokes: probe.revokes.slice(before.revokes),
      anchor: anchor ? { download: anchor.download, href: anchor.href, inDom: document.contains(anchor) } : null,
      sameRowAsPinfo: !!(pinfo && row && pinfo.parentElement === row),
      rowTag: row ? row.tagName : "",
      rowClass: row ? row.className : "",
    };
  })()`);
}

function waitForDownload(dir, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const names = fs.existsSync(dir) ? fs.readdirSync(dir) : [];
    const done = names.filter((name) => !name.endsWith(".crdownload") && !name.startsWith("."));
    if (done.length) return done.sort();
    spawnSync("sleep", ["0.1"]);
  }
  return [];
}

async function runCsv(page, expect, checks, obs) {
  await page.goto(pageUrl(process.argv[3]));
  obs.cases = {};
  await page.evaluate(`(() => {
    const btn = document.getElementById("export");
    window.__exportButton = btn ? {
      exists: true,
      text: (btn.textContent || "").trim(),
      className: btn.className,
      type: (btn.getAttribute("type") || ""),
      disabled: btn.disabled,
      ariaLabel: btn.getAttribute("aria-label") || "",
      labelled: btn.labels ? btn.labels.length : 0,
    } : { exists: false };
    return true;
  })()`);
  const button = await page.evaluate(`window.__exportButton`);
  obs.button = button;
  checks.add("export button exists with text \"Export CSV\"", button.exists && button.text === "Export CSV", JSON.stringify(button));
  checks.add("export button uses the kyt secondary small button classes",
    button.exists && button.className.split(/\s+/).sort().join(" ") === "kyt-btn kyt-btn--secondary kyt-btn--sm",
    button.className);
  checks.add("export button is a real button element", button.exists && button.type === "button", button.type);

  for (const c of expect.cases || []) {
    await setFilters(page, c.filters || {});
    const result = await captureExport(page);
    if (c.out && result.text != null) fs.writeFileSync(c.out, result.text, "utf8");
    const info = {
      disabled: result.disabled, captured: result.captured, blobType: result.blobType,
      blobSize: result.blobSize, revokes: result.revokes || [], url: result.url || "",
      anchor: result.anchor || null, button: result.button || null,
      sameRowAsPinfo: !!result.sameRowAsPinfo, rowTag: result.rowTag || "", rowClass: result.rowClass || "",
      textLength: result.text ? result.text.length : 0,
    };
    obs.cases[c.name] = info;
    const prefix = `export[${c.name}]: `;
    checks.add(prefix + "button sits on the pager row with #pinfo",
      info.sameRowAsPinfo && info.rowTag === "NAV" && /\bpager\b/.test(info.rowClass),
      `${info.rowTag}.${info.rowClass}`);
    if (c.expectDisabled) {
      checks.add(prefix + "button disabled with 0 results", info.disabled === true && info.captured === false,
        `disabled=${info.disabled} captured=${info.captured}`);
      checks.add(prefix + "no blob and no revoke when disabled",
        info.blobSize === 0 && info.revokes.length === 0, JSON.stringify(info.revokes));
      continue;
    }
    checks.add(prefix + "button enabled", info.disabled === false, String(info.disabled));
    checks.add(prefix + "Blob created with the text/csv type", info.captured === true &&
      /^text\/csv/.test(info.blobType), info.blobType);
    checks.add(prefix + "download filename", !!info.anchor && /^sg-gov-data-\d{4}-\d{2}-\d{2}-\d+rows\.csv$/.test(info.anchor.download),
      info.anchor ? info.anchor.download : "no anchor");
    if (c.expectFile && info.anchor) checks.equal(prefix + "download filename matches the result count", info.anchor.download, c.expectFile);
    checks.add(prefix + "anchor href is the object URL", !!info.anchor && info.anchor.href === info.url,
      `${info.anchor ? info.anchor.href : "none"} vs ${info.url}`);
    checks.add(prefix + "temporary anchor removed from the DOM", !!info.anchor && info.anchor.inDom === false,
      String(info.anchor ? info.anchor.inDom : "no anchor"));
    checks.add(prefix + "object URL revoked afterwards",
      info.revokes.length === 1 && info.revokes[0] === info.url, JSON.stringify(info.revokes));
    const text = result.text || "";
    checks.equal(prefix + "Blob bytes start with the UTF-8 BOM (EF BB BF)", result.bom, [0xef, 0xbb, 0xbf]);
    checks.add(prefix + "CSV starts with U+FEFF", text.charCodeAt(0) === 0xfeff, "U+" + text.charCodeAt(0).toString(16));
    const records = parseCsv(text.replace(/^\ufeff/, ""));
    checks.equal(prefix + "header line", records.length ? records[0] : null, CSV_COLUMNS);
    checks.equal(prefix + "header line is the first physical line",
      text.replace(/^\ufeff/, "").split("\n")[0], CSV_COLUMNS.join(","));
    checks.add(prefix + "records end with LF and no CR", text.endsWith("\n") && !text.includes("\r"),
      "endsLF=" + text.endsWith("\n"));
    checks.add(prefix + "every record has 12 columns",
      records.every((r) => r.length === CSV_COLUMNS.length),
      JSON.stringify(records.map((r) => r.length).slice(0, 5)));
    if (c.expectRows != null) {
      checks.equal(prefix + "data row count is the full filtered set (not 100)", records.length - 1, c.expectRows);
    }
  }

  if (expect.download) {
    const d = expect.download;
    fs.mkdirSync(d.dir, { recursive: true });
    await page.goto(pageUrl(process.argv[3]));
    await page.send("Browser.setDownloadBehavior",
      { behavior: "allow", downloadPath: d.dir, eventsEnabled: false });
    await setFilters(page, d.filters || {});
    await page.evaluate(`document.getElementById("export").click()`);
    const files = waitForDownload(d.dir, 15000);
    obs.download = { files };
    checks.add("real download lands with the expected filename",
      files.length === 1 && files[0] === d.expectFile, JSON.stringify(files));
    if (files.length === 1) {
      const bytes = fs.readFileSync(path.join(d.dir, files[0]));
      fs.writeFileSync(d.out, bytes);
      obs.download.bytes = bytes.length;
      checks.add("downloaded file starts with the UTF-8 BOM bytes",
        bytes.length > 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf,
        bytes.slice(0, 3).toString("hex"));
      const head = bytes.subarray(3).toString("utf8").split("\n")[0];
      checks.equal("downloaded file header line", head, CSV_COLUMNS.join(","));
      if (d.compareTo && fs.existsSync(d.compareTo)) {
        const captured = fs.readFileSync(d.compareTo);
        checks.equal("real download is byte-identical to the captured Blob text (object URL survived revocation)",
          bytes.equals(captured), true);
        checks.equal("real download byte size matches the captured Blob", bytes.length, captured.length);
      }
    }
  }

  checks.add("no console errors or uncaught exceptions", page.consoleErrors.length === 0,
    page.consoleErrors.join(" || "));
}

async function main() {
  const mode = process.argv[2];
  if (!["full", "fixture", "csv"].includes(mode)) {
    console.error("usage: ui_browser_check.mjs <full|fixture|csv> <html-path|url> --expect <json>");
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
    } else if (mode === "csv") {
      await runCsv(page, expect, checks, observations);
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

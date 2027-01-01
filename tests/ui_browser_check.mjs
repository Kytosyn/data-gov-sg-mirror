#!/usr/bin/env node
// Headless-Chromium UI check for the SG Government Data Archive explorer.
//
// Zero npm dependencies: drives Chrome over the DevTools Protocol using Node's
// built-in WebSocket (Node >= 22). Works fully offline against a file:// page.
//
//   node tests/ui_browser_check.mjs full <index.html|url> --expect <expect.json>
//   node tests/ui_browser_check.mjs fixture <hostile.html> --expect <expect.json>
//   node tests/ui_browser_check.mjs hash <index.html|url> --expect <expect.json>
//   node tests/ui_browser_check.mjs empty <index.html|url> --expect <expect.json>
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

  // Navigate without waiting for the explorer to render (e.g. about:blank).
  async navigate(url, timeoutMs = 15000) {
    await this.send("Page.navigate", { url }, this.sessionId);
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      try {
        const ready = await this.evaluate("document.readyState === 'complete'");
        if (ready) return;
      } catch (err) { /* execution context may still be swapping during navigation */ }
      await sleep(80);
    }
    throw new Error("navigation to " + url + " did not settle within " + timeoutMs + " ms");
  }

  // Reload the current URL as a fresh document. A token written into window
  // before the reload proves the document really was replaced (a stale
  // evaluation from the old context can otherwise look "ready").
  async reload(timeoutMs = 30000) {
    const token = "t" + Date.now() + Math.floor(Math.random() * 1e6);
    await this.evaluate(`window.__reloadToken = ${JSON.stringify(token)}; true`);
    await this.send("Page.reload", {}, this.sessionId);
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      try {
        const ready = await this.evaluate(
          "document.readyState === 'complete' && window.__reloadToken !== " + JSON.stringify(token) +
          " && !!document.getElementById('rows') && document.querySelectorAll('#rows tr').length > 0");
        if (ready === true) return;
      } catch (err) { /* execution context may still be swapping during reload */ }
      await sleep(100);
    }
    throw new Error("page did not finish reloading within " + timeoutMs + " ms");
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
  const emptyEl = document.querySelector("#rows td.empty .sgd-empty__msg");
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
// mode "hash": shareable deep links — the URL hash mirrors filters, sort, page
// ---------------------------------------------------------------------------

const READ_HASH_STATE = `(() => {
  const val = (id) => { const el = document.getElementById(id); return el ? el.value : null; };
  const first = document.querySelector("#rows tr");
  return {
    hash: location.hash,
    q: val("q"), kind: val("kind"), agency: val("agency"), cat: val("cat"), fresh: val("fresh"),
    dfrom: val("dfrom"), dto: val("dto"), vmin: val("vmin"), vmax: val("vmax"), sort: val("sort"),
    matching: Number(document.querySelector("#stats .stat").textContent.replace(/[^0-9]/g, "")),
    statsText: document.getElementById("stats").textContent,
    rowCount: document.querySelectorAll("#rows tr").length,
    firstRowText: first ? first.textContent.trim() : "",
    pinfo: document.getElementById("pinfo").textContent,
    prevDisabled: document.getElementById("prev").disabled,
    nextDisabled: document.getElementById("next").disabled,
    historyLength: history.length,
  };
})()`;

// Poll a page expression until it is truthy (hashchange/popstate handlers run
// asynchronously after history.back()/forward()).
async function waitFor(page, expr, timeoutMs = 8000, label = "") {
  const start = Date.now();
  let last = null;
  while (Date.now() - start < timeoutMs) {
    try {
      const v = await page.evaluate(expr);
      last = v;
      if (v) return v;
    } catch (err) { last = String(err); }
    await sleep(80);
  }
  throw new Error("waitFor timed out" + (label ? " (" + label + ")" : "") + ": " + JSON.stringify(last));
}

async function runHash(page, expect, checks, obs) {
  const base = pageUrl(process.argv[3]);
  const hashUrl = (h) => base + "#" + h;

  // -- (e) bare URL, no hash: the default view, and the URL stays clean -------
  await page.goto(base);
  const bare = await page.evaluate(READ_HASH_STATE);
  obs.bare = { hash: bare.hash, matching: bare.matching, pinfo: bare.pinfo };
  checks.equal("(e) bare URL has no hash on the default view", bare.hash, "");
  checks.equal("(e) bare URL shows the default record count", bare.matching, expect.initialMatching);
  checks.add("(e) bare URL is page 1 of the whole archive",
    bare.pinfo === `Showing 1–100 of ${fmt(expect.initialMatching)} · page 1 of ${fmt(expect.pagesAll)}`, bare.pinfo);
  checks.equal("(e) bare URL default sort is date-desc", bare.sort, "date-desc");

  // -- (a) set q + kind + sort through the controls ----------------------------
  const historyBefore = bare.historyLength;
  await setFilters(page, { q: "lta", kind: "contract", sort: "value-desc" });
  const typed = await page.evaluate(READ_HASH_STATE);
  obs.typed = { hash: typed.hash, matching: typed.matching, pinfo: typed.pinfo };
  checks.equal("(a) hash carries q, kind and sort in key order", typed.hash,
    "#q=lta&kind=contract&sort=value-desc");
  checks.add("(a) hash omits the default sort=date-desc",
    !/(^#|&)sort=date-desc(&|$)/.test(typed.hash), typed.hash);
  checks.add("(a) hash omits page=0", !/(^#|&)page=(0|)(&|$)/.test(typed.hash), typed.hash);
  checks.equal("(a) matching count equals the Python expected_filter value", typed.matching, expect.ltaContract);
  checks.add("(a) first row is the top LTA contract by value",
    typed.firstRowText.includes(expect.firstTitle), typed.firstRowText.slice(0, 140));
  checks.add("(a) pager is page 1 of the filtered set",
    typed.pinfo === `Showing 1–100 of ${fmt(expect.ltaContract)} · page 1 of ${fmt(expect.ltaContractPages)}`,
    typed.pinfo);

  // typing keeps rewriting the same history entry (replaceState, no history spam)
  await page.evaluate(`(() => {
    const q = document.getElementById("q");
    q.value = "lta ";
    q.dispatchEvent(new Event("input", { bubbles: true }));
    q.value = " lta";
    q.dispatchEvent(new Event("input", { bubbles: true }));
    return true;
  })()`);
  const afterTyping = await page.evaluate(READ_HASH_STATE);
  checks.equal("(a) filter input rewrites the hash in place (history length unchanged)",
    afterTyping.historyLength, historyBefore);
  checks.equal("(a) whitespace around q is trimmed out of the hash", afterTyping.hash,
    "#q=lta&kind=contract&sort=value-desc");

  // -- (b) reload the same URL: same count, same first row, controls restored --
  await page.reload();
  const reloaded = await page.evaluate(READ_HASH_STATE);
  obs.reloaded = { hash: reloaded.hash, matching: reloaded.matching, pinfo: reloaded.pinfo };
  checks.equal("(b) reload keeps the hash", reloaded.hash, "#q=lta&kind=contract&sort=value-desc");
  checks.equal("(b) reload restores the same result count", reloaded.matching, typed.matching);
  checks.equal("(b) reload restores the same first row", reloaded.firstRowText, typed.firstRowText);
  checks.equal("(b) reload restores the form controls",
    [reloaded.q, reloaded.kind, reloaded.sort, reloaded.agency, reloaded.cat, reloaded.fresh,
     reloaded.dfrom, reloaded.dto, reloaded.vmin, reloaded.vmax],
    ["lta", "contract", "value-desc", "", "", "", "", "", "", ""]);
  checks.equal("(b) reload restores the rendered rows", reloaded.rowCount, typed.rowCount);
  checks.equal("(b) reload restores the pager", reloaded.pinfo, typed.pinfo);

  // -- (c) open the literal URL in a fresh document ---------------------------
  await page.navigate("about:blank");
  await page.goto(hashUrl("q=lta&kind=contract&sort=value-desc"));
  const literal = await page.evaluate(READ_HASH_STATE);
  obs.literal = { hash: literal.hash, matching: literal.matching, pinfo: literal.pinfo };
  checks.equal("(c) literal URL: count equals Python expected_filter()", literal.matching, expect.ltaContract);
  checks.equal("(c) literal URL: controls reflect the hash",
    [literal.q, literal.kind, literal.sort], ["lta", "contract", "value-desc"]);
  checks.equal("(c) literal URL: same first row as the typed view", literal.firstRowText, typed.firstRowText);
  checks.add("(c) literal URL: pager is page 1 of the filtered set",
    literal.pinfo === `Showing 1–100 of ${fmt(expect.ltaContract)} · page 1 of ${fmt(expect.ltaContractPages)}`,
    literal.pinfo);

  // -- (d) Next adds page=1 with pushState; reload returns page 2 --------------
  await page.evaluate(`document.getElementById("next").click()`);
  const page2 = await page.evaluate(READ_HASH_STATE);
  obs.page2 = { hash: page2.hash, pinfo: page2.pinfo };
  checks.equal("(d) Next adds page=1 to the hash", page2.hash,
    "#q=lta&kind=contract&sort=value-desc&page=1");
  checks.add("(d) page 2 shows rows 101–200 of the same set",
    page2.pinfo === `Showing 101–200 of ${fmt(expect.ltaContract)} · page 2 of ${fmt(expect.ltaContractPages)}`,
    page2.pinfo);
  checks.equal("(d) page 2 renders 100 rows", page2.rowCount, 100);
  checks.add("(d) page 2 first row is row 101 of the sorted set", page2.firstRowText.includes(expect.page2FirstTitle),
    page2.firstRowText.slice(0, 140));
  checks.add("(d) page 2 first row differs from page 1", page2.firstRowText !== literal.firstRowText);
  checks.equal("(d) Next adds exactly one history entry (pushState)",
    page2.historyLength, literal.historyLength + 1);

  await page.reload();
  const page2Reloaded = await page.evaluate(READ_HASH_STATE);
  obs.page2Reloaded = { hash: page2Reloaded.hash, pinfo: page2Reloaded.pinfo };
  checks.equal("(d) reload keeps page=1 in the hash", page2Reloaded.hash,
    "#q=lta&kind=contract&sort=value-desc&page=1");
  checks.equal("(d) reload returns page 2 with the same pager text", page2Reloaded.pinfo, page2.pinfo);
  checks.equal("(d) reload returns page 2 with the same row count", page2Reloaded.rowCount, 100);
  checks.equal("(d) reload returns page 2 with the same rows", page2Reloaded.firstRowText, page2.firstRowText);
  checks.add("(d) reload is on page 2 (prev and next enabled)",
    page2Reloaded.prevDisabled === false && page2Reloaded.nextDisabled === false,
    "prev=" + page2Reloaded.prevDisabled + " next=" + page2Reloaded.nextDisabled);
  checks.equal("(d) reload does not add a history entry",
    page2Reloaded.historyLength, page2.historyLength);

  // -- Back/Forward walk the pushed page entries ------------------------------
  await page.evaluate(`history.back(); true`);
  await waitFor(page, `location.hash === "#q=lta&kind=contract&sort=value-desc" &&
    document.getElementById("pinfo").textContent.indexOf("page 1 of") !== -1`, 8000, "Back to page 1");
  const back1 = await page.evaluate(READ_HASH_STATE);
  checks.equal("(d) Back returns to the page-1 hash", back1.hash, "#q=lta&kind=contract&sort=value-desc");
  checks.equal("(d) Back restores page 1's first row", back1.firstRowText, literal.firstRowText);
  checks.add("(d) Back shows page 1 of the filtered set",
    back1.pinfo === `Showing 1–100 of ${fmt(expect.ltaContract)} · page 1 of ${fmt(expect.ltaContractPages)}`,
    back1.pinfo);
  await page.evaluate(`history.forward(); true`);
  await waitFor(page, `location.hash.indexOf("page=1") !== -1 &&
    document.getElementById("pinfo").textContent.indexOf("page 2 of") !== -1`, 8000, "Forward to page 2");
  const fwd = await page.evaluate(READ_HASH_STATE);
  checks.equal("(d) Forward returns to the page-2 hash", fwd.hash,
    "#q=lta&kind=contract&sort=value-desc&page=1");
  checks.equal("(d) Forward restores page 2's first row", fwd.firstRowText, page2.firstRowText);

  // -- a filter change on page 2 resets to page 1 and replaces the entry -------
  await page.evaluate(`(() => {
    const q = document.getElementById("q");
    q.value = "lta";
    q.dispatchEvent(new Event("input", { bubbles: true }));
    return true;
  })()`);
  const reset = await page.evaluate(READ_HASH_STATE);
  checks.equal("(a) changing a filter on page 2 drops page=1 from the hash", reset.hash,
    "#q=lta&kind=contract&sort=value-desc");
  checks.add("(a) changing a filter on page 2 returns to page 1",
    reset.pinfo === `Showing 1–100 of ${fmt(expect.ltaContract)} · page 1 of ${fmt(expect.ltaContractPages)}`,
    reset.pinfo);
  checks.equal("(a) filter change replaces the history entry (no new entry)", reset.historyLength, fwd.historyLength);

  // -- URL encoding round trip: an agency name with spaces ---------------------
  await setFilters(page, { q: "lta", kind: "contract", sort: "value-desc", agency: "Land Transport Authority" });
  const encoded = await page.evaluate(READ_HASH_STATE);
  checks.equal("hash URL-encodes values with spaces", encoded.hash,
    "#q=lta&kind=contract&agency=Land%20Transport%20Authority&sort=value-desc");
  checks.equal("agency-filtered hash count equals Python expected_filter()", encoded.matching, expect.ltaAgency);
  await page.reload();
  const encodedReloaded = await page.evaluate(READ_HASH_STATE);
  checks.equal("reload restores the URL-encoded agency control", encodedReloaded.agency, "Land Transport Authority");
  checks.equal("reload restores the URL-encoded agency count", encodedReloaded.matching, expect.ltaAgency);

  // -- clearing every filter returns to the bare URL (no hash) ----------------
  await setFilters(page, {});
  const cleared = await page.evaluate(READ_HASH_STATE);
  checks.equal("clearing every filter removes the hash", cleared.hash, "");
  checks.equal("clearing every filter restores the default count", cleared.matching, expect.initialMatching);

  // -- the remaining hash keys: value range, date range, freshness, category ---
  await page.navigate("about:blank");
  await page.goto(hashUrl("kind=contract&vmin=100000000&vmax=200000000"));
  const vrange = await page.evaluate(READ_HASH_STATE);
  obs.vrange = { hash: vrange.hash, matching: vrange.matching };
  checks.equal("hash vmin/vmax: count equals Python expected_filter()", vrange.matching, expect.vrange);
  checks.equal("hash vmin/vmax: numeric controls restored", [vrange.vmin, vrange.vmax],
    ["100000000", "200000000"]);

  await page.navigate("about:blank");
  await page.goto(hashUrl("kind=contract&dfrom=2025-01-01&dto=2025-12-31"));
  const drange = await page.evaluate(READ_HASH_STATE);
  obs.drange = { hash: drange.hash, matching: drange.matching };
  checks.equal("hash dfrom/dto: count equals Python expected_filter()", drange.matching, expect.drange);
  checks.equal("hash dfrom/dto: date controls restored", [drange.dfrom, drange.dto],
    ["2025-01-01", "2025-12-31"]);

  await page.navigate("about:blank");
  await page.goto(hashUrl("kind=dataset&fresh=stale"));
  const fresh = await page.evaluate(READ_HASH_STATE);
  obs.fresh = { hash: fresh.hash, matching: fresh.matching };
  checks.equal("hash fresh: count equals Python expected_filter()", fresh.matching, expect.stale);
  checks.equal("hash fresh: freshness control restored", fresh.fresh, "stale");

  await page.navigate("about:blank");
  await page.goto(hashUrl("kind=contract&cat=Construction%20%26%20works"));
  const cat = await page.evaluate(READ_HASH_STATE);
  obs.cat = { hash: cat.hash, matching: cat.matching };
  checks.equal("hash cat: URL-encoded '&' and spaces decode to the category option", cat.cat, expect.cat);
  checks.equal("hash cat: count equals Python expected_filter()", cat.matching, expect.catContracts);
  await page.evaluate(`(() => {
    const q = document.getElementById("q");
    q.value = "lta";
    q.dispatchEvent(new Event("input", { bubbles: true }));
    return true;
  })()`);
  const catEdited = await page.evaluate(READ_HASH_STATE);
  checks.equal("hash cat: '&' in a category re-encodes on the next edit", catEdited.hash,
    "#q=lta&kind=contract&cat=Construction%20%26%20works");

  // -- validation: unknown keys, unknown sort, garbage numbers ----------------
  await page.navigate("about:blank");
  await page.goto(hashUrl("q=lta&kind=contract&sort=bogus&page=abc&vmin=xyz&vmax=-5&evil=1&dfrom=notadate"));
  const junk = await page.evaluate(READ_HASH_STATE);
  obs.junk = { hash: junk.hash, sort: junk.sort, matching: junk.matching, pinfo: junk.pinfo };
  checks.equal("validation: unknown sort falls back to date-desc", junk.sort, "date-desc");
  checks.equal("validation: non-numeric vmin is treated as unset", junk.vmin, "");
  checks.equal("validation: negative vmax is treated as unset", junk.vmax, "");
  checks.equal("validation: malformed dfrom is treated as unset", junk.dfrom, "");
  checks.add("validation: non-numeric page is treated as unset (page 1)",
    junk.pinfo.indexOf("page 1 of") !== -1, junk.pinfo);
  checks.equal("validation: unknown keys are ignored, count still matches the valid filters",
    junk.matching, expect.ltaContract);
  checks.add("validation: no NaN or undefined in the stats or pager",
    !/NaN|undefined/.test(junk.statsText + junk.pinfo), junk.statsText + " | " + junk.pinfo);

  await page.navigate("about:blank");
  await page.goto(hashUrl("kind=nonsense&agency=Nope&cat=Nope&fresh=zzz"));
  const badEnums = await page.evaluate(READ_HASH_STATE);
  checks.equal("validation: unknown kind/agency/cat/fresh are ignored",
    [badEnums.kind, badEnums.agency, badEnums.cat, badEnums.fresh], ["", "", "", ""]);
  checks.equal("validation: unknown enum values leave the default count", badEnums.matching, expect.initialMatching);

  // -- a page past the last page clamps to the last page -----------------------
  await page.navigate("about:blank");
  await page.goto(hashUrl("page=99999"));
  const clamped = await page.evaluate(READ_HASH_STATE);
  obs.clamped = { hash: clamped.hash, pinfo: clamped.pinfo, rows: clamped.rowCount };
  checks.add("validation: page=99999 clamps to the last page",
    clamped.pinfo === `Showing ${fmt((expect.pagesAll - 1) * 100 + 1)}–${fmt(expect.initialMatching)} of ` +
      `${fmt(expect.initialMatching)} · page ${fmt(expect.pagesAll)} of ${fmt(expect.pagesAll)}`,
    clamped.pinfo);
  checks.equal("validation: clamped last page renders the remaining rows", clamped.rowCount, expect.lastPageRows);
  checks.add("validation: clamped last page disables Next and enables Prev",
    clamped.nextDisabled === true && clamped.prevDisabled === false,
    "prev=" + clamped.prevDisabled + " next=" + clamped.nextDisabled);

  // -- fractional and negative pages are treated as unset ----------------------
  for (const bad of ["page=2.5", "page=-3", "page=NaN"]) {
    await page.navigate("about:blank");
    await page.goto(hashUrl(bad));
    const st = await page.evaluate(READ_HASH_STATE);
    checks.add(`validation: ${bad} is treated as unset (page 1)`, st.pinfo.indexOf("page 1 of") !== -1, st.pinfo);
    checks.add(`validation: ${bad} keeps the default count`, st.matching === expect.initialMatching, String(st.matching));
  }

  checks.add("no console errors or uncaught exceptions (hash mode)", page.consoleErrors.length === 0,
    page.consoleErrors.join(" || "));
}

// ---------------------------------------------------------------------------
// mode "empty": zero-result recovery — active-filter summary + Clear all filters
// ---------------------------------------------------------------------------

const READ_EMPTY_STATE = `(() => {
  const val = (id) => { const el = document.getElementById(id); return el ? el.value : null; };
  const btn = document.getElementById("clearfilters");
  const stats = document.getElementById("stats");
  const td = document.querySelector("#rows td.empty");
  const msg = document.querySelector("#rows td.empty .sgd-empty__msg");
  const active = document.querySelector("#rows td.empty .sgd-empty__active");
  const btnStyle = btn ? getComputedStyle(btn) : null;
  return {
    hash: location.hash,
    matching: Number(document.querySelector("#stats .stat").textContent.replace(/[^0-9]/g, "")),
    statsText: stats.textContent,
    statsLive: stats.getAttribute("aria-live"),
    statsRole: stats.getAttribute("role"),
    statTiles: stats.querySelectorAll(".stat").length,
    rowCount: document.querySelectorAll("#rows tr").length,
    rowsButtons: document.querySelectorAll("#rows button").length,
    emptyCells: document.querySelectorAll("#rows td.empty").length,
    msgText: msg ? msg.textContent.trim() : "",
    activeText: active ? active.textContent.trim() : "",
    tdText: td ? td.textContent.trim() : "",
    pinfo: document.getElementById("pinfo").textContent,
    activeElementId: (document.activeElement && document.activeElement.id) || "",
    historyLength: history.length,
    button: btn ? {
      tag: btn.tagName,
      text: btn.textContent.trim(),
      type: btn.getAttribute("type"),
      className: btn.className,
      disabled: btn.disabled,
      tabIndex: btn.tabIndex,
      rects: btn.getClientRects().length,
      width: Math.round(btn.getBoundingClientRect().width),
      height: Math.round(btn.getBoundingClientRect().height),
      focusVisible: btn.matches(":focus-visible"),
      outline: btnStyle.outlineStyle + " " + btnStyle.outlineWidth,
      outlineColor: btnStyle.outlineColor,
    } : null,
    controls: {
      q: val("q"), kind: val("kind"), agency: val("agency"), cat: val("cat"), fresh: val("fresh"),
      dfrom: val("dfrom"), dto: val("dto"), vmin: val("vmin"), vmax: val("vmax"), sort: val("sort"),
    },
  };
})()`;

async function keyTab(page) {
  const key = { key: "Tab", code: "Tab", windowsVirtualKeyCode: 9, nativeVirtualKeyCode: 9 };
  await page.send("Input.dispatchKeyEvent", Object.assign({ type: "rawKeyDown" }, key), page.sessionId);
  await page.send("Input.dispatchKeyEvent", Object.assign({ type: "keyUp" }, key), page.sessionId);
}

// A real mouse click at the centre of the element (proves the control is hit-
// testable where it is drawn, not just a JS .click() on a hidden node).
async function clickCentre(page, elementId) {
  const pt = await page.evaluate(`(() => {
    const el = document.getElementById(${JSON.stringify(elementId)});
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const x = Math.round(r.left + r.width / 2), y = Math.round(r.top + r.height / 2);
    const hit = document.elementFromPoint(x, y);
    return { x, y, isSelf: hit === el, hit: hit ? (hit.id || hit.tagName) : null };
  })()`);
  if (!pt) throw new Error("click target #" + elementId + " not found");
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: pt.x, y: pt.y }, page.sessionId);
  await page.send("Input.dispatchMouseEvent",
    { type: "mousePressed", x: pt.x, y: pt.y, button: "left", clickCount: 1 }, page.sessionId);
  await page.send("Input.dispatchMouseEvent",
    { type: "mouseReleased", x: pt.x, y: pt.y, button: "left", clickCount: 1 }, page.sessionId);
  return pt;
}

async function runEmpty(page, expect, checks, obs) {
  const base = pageUrl(process.argv[3]);
  // A fixed, desktop-sized viewport so the recovery row sits below the sticky
  // header and the real mouse click lands on the button.
  await page.send("Emulation.setDeviceMetricsOverride",
    { width: 1280, height: 1000, deviceScaleFactor: 1, mobile: false }, page.sessionId);

  // -- (1) the default view has no reset control -------------------------------
  await page.goto(base);
  const bare = await page.evaluate(READ_EMPTY_STATE);
  obs.bare = { matching: bare.matching, button: bare.button, emptyCells: bare.emptyCells };
  checks.equal("(1) default view shows the full archive", bare.matching, expect.initialMatching);
  checks.add("(1) default view has no empty-state cell", bare.emptyCells === 0, String(bare.emptyCells));
  checks.add("(1) default view has no Clear all filters button",
    bare.button === null && bare.rowsButtons === 0, JSON.stringify(bare.button));
  checks.add("(1) default view shows no active-filter summary", bare.activeText === "", bare.activeText);

  // -- (2) a shared deep link that matches nothing -----------------------------
  await page.goto(base + expect.zeroHash);
  const zero = await page.evaluate(READ_EMPTY_STATE);
  obs.zero = { hash: zero.hash, matching: zero.matching, activeText: zero.activeText, pinfo: zero.pinfo };
  checks.equal("(2) zero-result deep link shows 0 matching rows", zero.matching, 0);
  checks.equal("(2) zero-result view renders one empty row", zero.rowCount, 1);
  checks.equal("(2) zero-result view has one empty-state cell", zero.emptyCells, 1);
  checks.equal("(2) empty state keeps its message", zero.msgText, expect.emptyMessage);
  checks.equal("(2) pager reads No results", zero.pinfo, "No results");
  checks.add("(2) the deep link keeps its hash", zero.hash === expect.zeroHash, zero.hash);
  checks.equal("(2) active-filter summary names the filters that are set", zero.activeText, expect.zeroActive);
  checks.add("(2) the button is rendered",
    zero.button !== null && zero.button.text === expect.buttonText && zero.button.type === "button",
    JSON.stringify(zero.button));
  checks.equal("(2) the button carries the secondary small button classes", zero.button.className, expect.buttonClass);
  checks.add("(2) the button is visible and large enough to hit",
    zero.button.rects >= 1 && zero.button.width >= 60 && zero.button.height >= 24,
    zero.button.width + "x" + zero.button.height);
  checks.add("(2) the button is enabled and in the tab order",
    zero.button.disabled === false && zero.button.tabIndex === 0, "tabIndex=" + zero.button.tabIndex);

  // -- (3) keyboard reachable with a visible focus ring ------------------------
  await page.evaluate(`document.getElementById("vmax").focus(); true`);
  await keyTab(page);
  const tabbed = await page.evaluate(READ_EMPTY_STATE);
  obs.tabbed = { activeElementId: tabbed.activeElementId, outline: tabbed.button && tabbed.button.outline };
  checks.equal("(3) Tab from the last filter control reaches the reset button", tabbed.activeElementId, "clearfilters");
  checks.add("(3) the focused button matches :focus-visible", tabbed.button.focusVisible === true, String(tabbed.button.focusVisible));
  checks.equal("(3) the focus ring is a 2px solid outline", tabbed.button.outline, "solid 2px");
  checks.add("(3) the focus ring is not transparent",
    !/rgba\(0, 0, 0, 0\)|transparent/.test(tabbed.button.outlineColor), tabbed.button.outlineColor);

  // -- (4) one real click restores the full archive ----------------------------
  const historyBefore = zero.historyLength;
  const clickPoint = await clickCentre(page, "clearfilters");
  obs.clickPoint = clickPoint;
  checks.add("(4) the button is hit-testable at its centre", clickPoint.isSelf === true, JSON.stringify(clickPoint));
  await sleep(120);
  const cleared = await page.evaluate(READ_EMPTY_STATE);
  obs.cleared = { hash: cleared.hash, matching: cleared.matching, pinfo: cleared.pinfo, active: cleared.activeElementId };
  checks.equal("(4) the click restores the full archive count", cleared.matching, expect.initialMatching);
  checks.equal("(4) the click renders the first page of rows", cleared.rowCount, 100);
  checks.add("(4) the pager returns to page 1 of the whole archive",
    cleared.pinfo === `Showing 1–100 of ${fmt(expect.initialMatching)} · page 1 of ${fmt(expect.pagesAll)}`, cleared.pinfo);
  checks.equal("(4) the URL hash is cleared", cleared.hash, "");
  checks.equal("(4) clearing replaces the history entry (no new entry)", cleared.historyLength, historyBefore);
  checks.equal("(4) every filter and the sort go back to their defaults", cleared.controls, {
    q: "", kind: "", agency: "", cat: "", fresh: "", dfrom: "", dto: "", vmin: "", vmax: "", sort: "date-desc",
  });
  checks.add("(4) focus moves to the search box", cleared.activeElementId === "q", cleared.activeElementId);
  checks.add("(4) the aria-live #stats announces the reset",
    cleared.statsText.includes(expect.clearedAnnouncement) &&
    cleared.statsLive === "polite" && cleared.statsRole === "status",
    cleared.statsText.slice(0, 120));
  checks.equal("(4) the stat tiles are unchanged (7 tiles, note is sr-only)", cleared.statTiles, 7);
  checks.add("(4) the empty state and its button are gone",
    cleared.emptyCells === 0 && cleared.button === null && cleared.rowsButtons === 0,
    "emptyCells=" + cleared.emptyCells);

  // -- (5) the announcement is one-shot: the next render drops it -------------
  await setFilters(page, { q: "lta" });
  const afterTyping = await page.evaluate(READ_EMPTY_STATE);
  obs.afterTyping = { matching: afterTyping.matching, statsText: afterTyping.statsText.slice(0, 80) };
  checks.add("(5) the reset announcement is not repeated on the next render",
    !afterTyping.statsText.includes("Filters cleared"), afterTyping.statsText.slice(0, 120));

  // -- (6) other zero-result views name their own filters ----------------------
  await page.navigate("about:blank");
  await page.goto(base + expect.multiHash);
  const multi = await page.evaluate(READ_EMPTY_STATE);
  obs.multi = { matching: multi.matching, activeText: multi.activeText };
  checks.equal("(6) contradictory search + category + date range matches nothing", multi.matching, 0);
  checks.equal("(6) the summary names search, category and the date range", multi.activeText, expect.multiActive);
  checks.add("(6) the reset button is offered there too", multi.button !== null && multi.button.text === expect.buttonText,
    JSON.stringify(multi.button));

  await page.navigate("about:blank");
  await page.goto(base + expect.sortedHash);
  const sorted = await page.evaluate(READ_EMPTY_STATE);
  obs.sorted = { matching: sorted.matching, activeText: sorted.activeText };
  checks.equal("(6) a zero-result view with a non-default sort names the sort too",
    sorted.activeText, expect.sortedActive);

  checks.add("no console errors or uncaught exceptions (empty mode)", page.consoleErrors.length === 0,
    page.consoleErrors.join(" || "));
}

async function main() {
  const mode = process.argv[2];
  if (!["full", "fixture", "hash", "empty"].includes(mode)) {
    console.error("usage: ui_browser_check.mjs <full|fixture|hash|empty> <html-path|url> --expect <json>");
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
    } else if (mode === "hash") {
      await runHash(page, expect, checks, observations);
    } else if (mode === "empty") {
      await runEmpty(page, expect, checks, observations);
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

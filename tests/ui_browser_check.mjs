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
    q: "", kind: "", agency: "", cat: "", dfrom: "", dto: "", vmin: "", vmax: "", sort: "date-desc",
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

  // -- dataset row rendering: link, coverage, deprecated badge ---------------
  await setFilters(page, { q: expect.dataset.id, kind: "dataset" });
  const datasetRow = await page.evaluate(`(() => {
    const row = document.querySelector("#rows tr");
    if (!row) return null;
    const a = row.querySelector("td.name a");
    const sub = row.querySelector("td.name .sub2");
    return {
      anchor: a ? { href: a.getAttribute("href"), target: a.getAttribute("target"), rel: a.getAttribute("rel"), text: a.textContent } : null,
      sub2: sub ? sub.textContent : "",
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
  }

  await setFilters(page, { q: expect.deprecated.id, kind: "dataset" });
  const dep = await page.evaluate(`(() => {
    const badges = Array.from(document.querySelectorAll("#rows .tag.k-deprecated")).map((el) => el.textContent.trim());
    return { badges, rows: document.querySelectorAll("#rows tr").length };
  })()`);
  obs.deprecated = dep;
  checks.add("deprecated badge rendered", dep.badges.length >= 1 && dep.badges.includes("deprecated"),
    JSON.stringify(dep));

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

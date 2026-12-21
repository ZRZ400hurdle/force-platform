const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const assert = require("node:assert/strict");
const { test } = require("node:test");

test("visual and lab show available results from the same session", async () => {
  const read = name => fs.readFileSync(path.join(__dirname, "..", name), "utf8");
  const html = read("力台教练详解-演示版.html");
  const source = read("app/frontend/index.html");
  assert.doesNotMatch(source, /id="(?:btn-role-coach|view-coach)"|data-filter="review"/);
  assert.doesNotMatch(html, /id="(?:btn-role-coach|view-coach)"|数据待导入/);
  const scripts = [...html.matchAll(/<script([^>]*)>(.*?)<\/script>/gs)].map(m => m[2]);
  assert.equal(scripts[4].trim(), read("app/frontend/js/app.js").replaceAll("ATH_XIONG", "ATH_D").trim());
  const snapshot = JSON.parse(scripts[0]);
  assert.deepEqual(snapshot.records.map(r => r.athlete.id).sort(), ["ATH_A", "ATH_B", "ATH_C", "ATH_D", "ATH_E", "ATH_F"]);

  const nodes = new Map();
  const make = () => {
    const classes = new Set();
    const containers = new Map();
    return {
      listeners: {}, value: "", style: {}, dataset: {}, elements: {test_date: {}, namedItem() {return null;}},
      classList: { add: k => classes.add(k), remove: k => classes.delete(k), contains: k => classes.has(k),
        toggle(k, on) { if (on) classes.add(k); else classes.delete(k); } },
      closest(selector) {
        if (!containers.has(selector)) containers.set(selector, {hidden: true});
        return containers.get(selector);
      },
      setAttribute(key, v) { this[key] = v; }, querySelectorAll: () => [], querySelector: () => ({}),
      addEventListener(k, cb) { this.listeners[k] = cb; }, replaceChildren() {}, insertAdjacentHTML() {},
      click(event) { return this.listeners.click(event); },
    };
  };
  for (const [, id] of source.matchAll(/\sid="([^"]+)"/g)) {
    assert(!nodes.has(id), "duplicate id " + id);
    nodes.set(id, make());
  }
  const get = id => nodes.get(id);
  const roster = get("coach-roster");
  roster.querySelector = () => /<button[^>]+aria-pressed="true"/.test(roster.innerHTML) ? make() : null;
  const tabs = [...source.matchAll(/data-tab="([^"]+)"/g)].map(([, tab]) => ({...make(), dataset: {tab}}));
  nodes.set("snapshot-data", make());
  get("snapshot-data").textContent = scripts[0];
  let ready;
  const draws = [], images = [];
  const document = { documentElement: make(), getElementById: get, querySelector: () => make(),
    querySelectorAll: selector => selector === ".tab-btn[data-tab]" ? tabs : [],
    addEventListener(name, fn) { if (name === "DOMContentLoaded") ready = fn; } };
  const window = { addEventListener() {} };
  const ctx = vm.createContext({window, document, clearTimeout, setTimeout, URLSearchParams,
    requestAnimationFrame: fn => fn(), location: {search: "?view=coach"}});
  vm.runInContext(scripts[1], ctx);
  vm.runInContext(scripts[2], ctx);
  assert.equal(window.WorkbenchCharts.hasVisualData({
    visual: { chart_type: "asymmetry_balance", active_limit_pct: 10, bars: [] },
  }), false);
  assert.equal(window.WorkbenchCharts.hasVisualData({
    visual: { jump_compare: { cmj: 49, sj: 45 }, meters: [] },
  }), true);
  window.WorkbenchCharts = new Proxy(window.WorkbenchCharts, { get(charts, key) {
    if (key === "exportVisualPng") return record => images.push(record.athlete.id);
    if (key.startsWith("draw")) return id => draws.push(id);
    return charts[key];
  } });
  vm.runInContext(scripts[3], ctx);
  vm.runInContext(scripts[4], ctx);
  await ready();

  const choose = id => {
    assert(roster.innerHTML.includes(`data-coach-ath="${id}"`));
    return roster.click({target: {closest: () => ({dataset: {coachAth: id}})}});
  };
  await choose("ATH_A"); // a previously review-marked record with an actual safety veto
  assert.match(get("coach-name").textContent, /模拟队员 A/);
  assert.doesNotMatch(roster.innerHTML, /待复核|先复核|待补测/);
  assert(draws.includes("chart-coach-asym"));
  get("btn-visual-image").click();
  assert.deepEqual(images, ["ATH_A"]);

  get("btn-role-lab").click();
  assert(get("team-workspace").classList.contains("hidden"));
  assert(draws.includes("chart-dsi"));
  assert.match(get("safety-lock-text").textContent, /暂缓高负荷/);
  assert(get("chart-waveform").closest("[data-chart-panel]").hidden);
  assert(!draws.includes("chart-waveform"));
  tabs.find(tab => tab.dataset.tab === "norms").click();
  assert.match(get("tier-benchmarks-tbody").innerHTML, /class="measured"/);
  assert.doesNotMatch(get("tier-benchmarks-tbody").innerHTML, /未测|待导入/);
  tabs.find(tab => tab.dataset.tab === "labpro").click();
  assert(get("chart-dualplate").closest("[data-chart-panel]").hidden);

  get("btn-role-visual").click();
  assert(!get("team-workspace").classList.contains("hidden"));
  assert.match(get("coach-name").textContent, /模拟队员 A/);

  // Verify partial failure during batch accept (#btn-accept-all-diff) reports failed rule IDs honestly
  window.WorkbenchAPI.offline = false;
  let callIdx = 0;
  window.WorkbenchAPI.saveDecision = async ({ rule_id }) => {
    callIdx += 1;
    if (callIdx === 1) return { ok: false, status: 500, data: { error: "数据库锁冲突" } };
    return { ok: true, status: 200, data: { ok: true, rule_id } };
  };
  await choose("ATH_B"); // ATH_B has >= 2 pending actionable prescription diff rules
  await get("btn-accept-all-diff").click({});
  assert.ok(callIdx >= 2, `expected >=2 pending actionable rules on ATH_B, got ${callIdx}`);
  assert.match(get("toast").textContent, /已采纳 [1-9]\d* 项，以下规则未保存成功：/);
  assert.match(get("toast").className, /is-error/);
});

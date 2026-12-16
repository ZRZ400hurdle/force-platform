// Exercise the actual controller with a simulated DOM and the bundled offline records.
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const assert = require("node:assert/strict");
const { test } = require("node:test");

test("coach, visualization and lab use one session and separate outputs", async () => {
  const read = name => fs.readFileSync(path.join(__dirname, "..", name), "utf8");
  const html = read("力台教练详解-演示版.html");
  const source = read("app/frontend/index.html");
  const coach = source.slice(source.indexOf('id="view-coach"'), source.indexOf('id="view-visual"'));
  const visual = source.slice(source.indexOf('id="view-visual"'), source.indexOf('id="view-lab"'));
  assert(!coach.includes("<canvas") && !coach.includes("coach-facts"));
  assert(coach.includes("coach-action") && coach.includes("coach-conversion"));
  assert(coach.includes('id="coach-metrics"'));
  assert.equal(visual.match(/<canvas /g).length, 3);
  assert(!visual.includes("coach-schedule"));
  assert(!html.includes("ATH_XIONG"));
  const scripts = [...html.matchAll(/<script([^>]*)>(.*?)<\/script>/gs)].map(m => m[2]);
  assert.equal(scripts[3].trim(), read("app/frontend/js/app.js").replaceAll("ATH_XIONG","ATH_D").trim());
  const nodes = new Map();
  const make = () => {
    const classes = new Set();
    return {
      listeners:{}, value:"", style:{}, dataset:{}, elements:{test_date:{}, namedItem() {return null;}},
      classList: { add:k=>classes.add(k), remove:k=>classes.delete(k), contains:k=>classes.has(k),
        toggle(k,on) {if (on) classes.add(k); else classes.delete(k);} },
      setAttribute(key,v) { this[key]=v; }, querySelectorAll:()=>[], querySelector:()=>({}),
      addEventListener(k,cb) {this.listeners[k]=cb;}, replaceChildren(){}, insertAdjacentHTML(){},
      click(event) {return this.listeners.click(event);},
    };
  };
  for (const [,id] of source.matchAll(/\sid="([^"]+)"/g)) {
    assert(!nodes.has(id), "duplicate id " + id);
    nodes.set(id, make());
  }
  const get = id => nodes.get(id);
  const filters = [...source.matchAll(/data-filter="([^"]+)"/g)].map(([, filter]) => ({ ...make(), dataset: { filter } }));
  const roster = get("coach-roster");
  roster.querySelector = () => /<button[^>]+aria-pressed="true"/.test(roster.innerHTML) ? make() : null;
  const cards = get("coach-dim-cards");
  cards.querySelectorAll = () => [...cards.innerHTML.matchAll(/<button[^>]+data-coach-domain="([^"]+)"/g)]
    .map(([, coachDomain]) => ({ ...make(), dataset: { coachDomain } }));
  get("snapshot-data") || nodes.set("snapshot-data",make());
  get("snapshot-data").textContent=scripts[0];
  let ready;
  const draws = [], images = [];
  const document = { documentElement:make(), getElementById:get, querySelector:()=>make(),
    querySelectorAll:selector=>selector === ".coach-filters button" ? filters : [],
    addEventListener(name,fn) {if(name==="DOMContentLoaded") ready=fn;} };
  const window = {addEventListener(){}, WorkbenchCharts:new Proxy({}, {get(_,key){
    return (...args) => key==="exportCoachPng" ? images.push(args[3]) : draws.push(key);
  }})};
  const ctx = vm.createContext({window, document, clearTimeout, setTimeout, URLSearchParams,
      requestAnimationFrame:fn=>fn(), location:{search:""}});
  vm.runInContext(scripts[1],ctx);
  vm.runInContext(scripts[3],ctx);
  await ready();
  assert.equal(get("coach-name").textContent.includes("模拟队员 D"),true);
  assert.equal(get("conversion-grade").textContent,"力量转化一般");
  assert.match(get("coach-guidance-grid").innerHTML, /为什么这么判/);
  assert.match(get("coach-guidance-grid").innerHTML, /今天怎么安排/);
  assert.match(get("coach-guidance-grid").innerHTML, /下次复测/);
  assert.equal(draws.length,0);
  get("btn-coach-image").click();
  get("coach-search").value="模拟队员 D";
  get("btn-role-visual").click();
  assert(get("view-coach").hidden && !get("view-visual").hidden);
  assert.equal(new Set(draws).size, 3);
  assert.equal(get("coach-search").value,"模拟队员 D");
  get("btn-visual-image").click();
  assert.deepEqual(images,["coach","visual"]);
  get("btn-role-lab").click();
  assert(get("team-workspace").classList.contains("hidden"));
  assert(draws.includes("drawDsiQuadrantChart"));
  get("btn-role-coach").click();
  assert(!get("view-coach").hidden && get("view-visual").hidden);
  assert.equal(get("coach-search").value,"");
  assert(get("coach-name").textContent.includes("模拟队员 D"));

  const snapshot = JSON.parse(scripts[0]);
  const filter = key => filters.find(button => button.dataset.filter === key).click();
  const chooseAthlete = id => {
    assert(roster.innerHTML.includes(`data-coach-ath="${id}"`));
    return roster.click({ target: { closest: () => ({ dataset: { coachAth: id } }) } });
  };
  const checkMetrics = (id, domain) => {
    const card = cards.querySelectorAll().find(button => button.dataset.coachDomain === domain);
    assert(card, `${id}: missing ${domain} analysis button`);
    const click = () => cards.click({ target: { closest: () => card } });
    click();
    assert.equal(get("coach-metrics").hidden, false);
    const rec = snapshot.records.find(record => record.athlete.id === id);
    const standards = rec.diagnosis.standards.tier_benchmarks.filter(row => row.domain === domain);
    const display = get("coach-metrics-rows").innerHTML;
    assert.equal(display.match(/<tr /g).length, standards.length);
    for (const row of standards.filter(r => r.value != null)) {
      const evidence = display.split("</tr>").find(line => line.includes(row.label));
      assert(evidence?.includes(row.regular_range) && evidence.includes(row.elite_range));
      assert(evidence.includes(row.grade_label));
      assert(get("tier-benchmarks-tbody").innerHTML.includes(row.label));
    }
    if (standards.some(row => row.value == null)) assert(display.includes("未测"));
    click();
    assert(get("coach-metrics").hidden);
  };

  await filter("balanced");
  await chooseAthlete("ATH_F");
  assert.match(get("coach-name").textContent, /模拟队员 F/);
  assert.match(get("coach-headline").textContent, /达标/);
  for (const domain of ["asymmetry", "strength", "elasticity"]) checkMetrics("ATH_F", domain);

  await filter("review");
  await chooseAthlete("ATH_A");
  assert.match(get("coach-name").textContent, /模拟队员 A/);
  assert.match(roster.innerHTML, /待复核/);
  assert.equal(get("coach-detail").dataset.review, "stop");
  for (const domain of ["asymmetry", "strength", "elasticity"]) checkMetrics("ATH_A", domain);
  assert(get("coach-choice-wrap").hidden && get("coach-plan-panel").hidden);
});

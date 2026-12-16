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
      click() {this.listeners.click();},
    };
  };
  for (const [,id] of source.matchAll(/\sid="([^"]+)"/g)) {
    assert(!nodes.has(id), "duplicate id " + id);
    nodes.set(id, make());
  }
  const get = id => nodes.get(id);
  get("snapshot-data") || nodes.set("snapshot-data",make());
  get("snapshot-data").textContent=scripts[0];
  let ready;
  const draws = [], images = [];
  const document = { documentElement:make(), getElementById:get, querySelector:()=>make(),
    querySelectorAll:()=>[], addEventListener(name,fn) {if(name==="DOMContentLoaded") ready=fn;} };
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
});

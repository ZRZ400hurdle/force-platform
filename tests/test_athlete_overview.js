const {test} = require("node:test");
const assert = require("node:assert/strict");
const {model, radar, valid, findings} = require("../app/frontend/js/athlete-overview.js");
const fs = require("node:fs");
const path = require("node:path");

function row(key, value, limits, unit = "") {
  return {key, value, limits, unit, basis:"实测", source:"队内"};
}

test("empty readings stay null in data, appear at origin, never become weaknesses", () => {
  const ability = ["imtp","rsi","eur","hip","sj","single","ankle","press"].map(k=>row(k,null,[1,2]));
  const data = model({ability, warning:[]});
  const svg = radar(data.ability,"运动能力");
  assert.equal((svg.match(/cx="220" cy="176"/g)||[]).length,8);
  for (const cl of ["regular","elite","athlete"]) assert.ok(svg.includes('class="ov-'+cl+'"'));
  assert.doesNotMatch(svg,/undefined|NaN|Infinity|DSI/);
  assert.deepEqual(findings(data.ability,"regular",{}),{good:[],weak:[],neutral:[]});
  assert.ok(ability.every(item=>item.value===null));
});

test("lower times, stronger symmetry and balanced ratios face outward", () => {
  const testRow = (key,x,b) => model({ability:[row(key,x,b)],warning:[]}).ability[0];
  assert.ok(testRow("tts",905,[1200,950]).radius > testRow("tts",1600,[1200,950]).radius);
  assert.equal(testRow("pull",95,[90,95]).grade,"elite");
  assert.equal(testRow("pull",90,[90,95]).radius,.6);
  const eur = v => testRow("eur",v,[[1.08,1.28],[1.10,1.24]]);
  assert.equal(eur(1.17).grade,"elite");
  assert.equal(eur(1.28).grade,"regular");
  assert.equal(eur(1.5).grade,"below");
  assert.ok(eur(1.5).radius<eur(1.17).radius);
  assert.ok(eur(.92).radius<eur(1.08).radius);
  assert.ok(!valid({key:"eur"},[[1,1.1],[.9,1.4]]));
  assert.ok(!valid({key:"tts"},[900,1200]));
});

test("benchmarks are scoped by protocol and sex, examples require calibration", () => {
  const raw = {sex:"male",ability:[{...row("press",140,[100,150],"N"),provisional:true}],warning:[]};
  const user = {"male/press/N":[115,138]};
  assert.equal(model(raw).ability[0].grade,"observation");
  const scored = model(raw,user).ability;
  assert.equal(scored[0].grade,"elite");
  assert.equal(findings(scored,"elite").good.length,1);
  assert.equal(model({...raw,sex:"female"},user).ability[0].grade,"observation");
  assert.equal(model({...raw,ability:[{...raw.ability[0],protocol:"Y"}]},user).ability[0].grade,"observation");
});

test("offline demo has five tabs and twelve axes from one simulated session", () => {
  const html=fs.readFileSync(path.join(__dirname,"..","力台教练详解-演示版.html"),"utf8");
  assert.deepEqual([...html.matchAll(/id="btn-role-(\w+)"/g)].map(x=>x[1]),["overview","visual","radar","advisor","lab"]);
  const records=JSON.parse(html.match(/id="snapshot-data" type="application\/json">([\s\S]*?)<\/script>/)[1]).records;
  const full=records.find(r=>r.athlete.id==="ATH_D").diagnosis;
  const {ability,warning}=model(full.overview);
  assert.equal(ability.length,8);
  assert.equal(warning.length,4);
  const axes=[...ability,...warning];
  assert.ok(axes.every(x=>x.present));
  assert.ok(!axes.some(x=>x.key==="dsi"));
  const details=findings(axes,"regular",full);
  assert.ok(details.weak.length&&details.good.length);
});

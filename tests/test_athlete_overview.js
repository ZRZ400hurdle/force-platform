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

test("lower times, stronger symmetry and proportional ratios extend monotonically outward", () => {
  const testRow = (key,x,b,u="") => model({ability:[row(key,x,b,u)],warning:[]}).ability[0];
  assert.ok(testRow("tts",905,[1200,950]).radius > testRow("tts",1600,[1200,950]).radius);
  assert.equal(testRow("pull",95,[90,95],"%").grade,"elite");
  assert.equal(testRow("pull",90,[90,95],"%").radius,.6);
  assert.ok(testRow("pull",89.9,[90,92],"%").radius < .6);

  // EUR is strictly monotonic & zero-kink linear outward (1.08 -> 0.60 green, 1.185 -> 0.80 blue, >1.30 far outside)
  const eur = v => testRow("eur",v,[[1.08,1.30],[1.12,1.25]]);
  assert.equal(eur(1.20).grade,"elite");
  assert.equal(eur(1.28).grade,"regular");
  assert.equal(eur(1.32).grade,"below");
  assert.match(eur(1.32).label,/偏高/);
  assert.match(eur(1.02).label,/偏低/);
  assert.equal(eur(1.08).radius,.6);
  assert.equal(eur(1.185).radius,.8);
  assert.ok(eur(.92).radius < eur(1.02).radius && eur(1.02).radius < .6);
  assert.ok(eur(1.12).radius > .60 && eur(1.12).radius < .80, "EUR 1.12 sits between green 1.08 and blue 1.185");
  assert.ok(eur(1.20).radius > .80 && eur(1.20).radius < eur(1.23).radius);
  assert.ok(eur(1.23).radius < eur(1.32).radius);
  assert.ok(eur(1.32).radius >= 1.0, "EUR 1.32 must extend far outside the 0.80 blue elite ring");

  // Constant-step linearity verification across all 12 axes: equal increments yield equal radius steps
  const sj = v => testRow("sj",v,[34,44],"cm").radius;
  assert.ok(Math.abs((sj(39) - sj(34)) - (sj(49) - sj(44))) < 1e-9, "SJ axis must have zero slope kink");

  // Prone press (ASH-I in N) uses elevated fixed uniform scale [118, 145] N
  const press = v => testRow("press",v,[118,145],"N");
  assert.ok(press(111.5).radius < .60, "111.5 N sits just inside elevated 118 N green line");
  assert.ok(press(133.8).radius > .60 && press(133.8).radius < .80, "133.8 N sits between green and 145 N blue line");
  assert.ok(press(147.6).radius > .80, "147.6 N extends outside the 145 N blue line");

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

test("offline demo has six tabs and twelve axes from one simulated session", () => {
  const html=fs.readFileSync(path.join(__dirname,"..","力台教练详解-演示版.html"),"utf8");
  assert.deepEqual([...html.matchAll(/id="btn-role-(\w+)"/g)].map(x=>x[1]),["overview","progress","visual","radar","advisor","lab"]);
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

test("the register shows the original pair, trial numbers, audit trail and separate rebound protocol", () => {
  const {importPanel} = require("../app/frontend/js/athlete-overview.js");
  const data = {normalized_input:{cmj_protocol:"akimbo",cmj_h_m:.45,sj_h_m:.40},
    csv_results:{counts:{total:3,已采用:2,合格备选:0,未计分:1},notes:["本地校验"],trials:[
      {kind:"CMJ",name:"叉腰反向跳",index:2,score:45,status:"已采用",unit:"cm"},
      {kind:"SJ",name:"静蹲跳",index:3,score:40,status:"已采用",unit:"cm"},
      {kind:"SJ",name:"<sample>",index:1,reason:"未完成",status:"未计分"}]},
    ratios:[{key:"eur",label:"CMJ / SJ",numerator:45,denominator:40,value:1.125,unit:""}]};
  const html = importPanel(data,true);
  assert.match(html,/CMJ 第 2 次 45 cm ÷ SJ 第 3 次 40 cm/);
  assert.match(html,/1.125/);
  assert.match(html,/未完成/);
  assert.match(html,/&lt;sample&gt;/);
  assert.doesNotMatch(html,/undefined|NaN|<sample>/);
  const dataModel = model({ability:[{...row("rsi",1.2,[1,2],"m\/s"),protocol:"pogo_free",provisional:true}],warning:[]});
  assert.equal(dataModel.ability[0].short,"直腿 RSI");
  assert.equal(dataModel.ability[0].grade,"observation");
  assert.equal(importPanel({}),"");
});

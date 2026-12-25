const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {viewModel, median, toCsv} = require("../app/frontend/js/team-monitor");
const {build} = require("../app/frontend/js/offline");

function row(id, value, prev, protocol = "腾空法", sex = "male") {
  return {athlete:{id, name:id, sex, team:"甲队"}, session_id:3, data_origin:"production", source_org:"org_x",
    test_date:"2026-10-03", session_time:"10:00", review_items:[],
    monitor_metrics: {x:{value, protocol, previous:prev == null ? [] : [{date:"2026-10-01",value:prev}]}}};
}
const squad = roster => ({roster, squad_dsi_points:[], monitor_catalog:[{key:"x", label:"高度",unit:"cm",lower:false}]});

test("group median is computed on visible measurements only, never across methods or cohorts", () => {
  const data = squad([row("a",42,40), row("b",46,43), row("c",60,null,"冲量法"),
    row("d",33,null,"腾空法","female"), {...row("e",32),data_origin:"demo"},
    {...row("f",31),source_org:"org_y"}, row("g",null), row("h",27,null,null), row("i",51,null,"腾空法","unknown")]);
  const vm = viewModel(data);
  assert.equal(vm.incomplete,3);
  const groups = vm.panels.filter(p=>p.comparable);
  assert.equal(groups.length,5);
  assert.equal(groups[0].mid,44);
  assert.deepEqual(groups[0].items.map(i=>i.row.athlete.id),["b","a"]);
  assert.equal(vm.panels.at(-1).mid,undefined);
  assert.equal(viewModel(data, {search:" B "}).panels[0].mid,46);
  assert.equal(viewModel(data, {status:"incomplete"}).shown,3);
  assert.equal(viewModel(data, {status:"paired"}).shown,2);
  assert.equal(median([]),null);
  assert.equal(median([3,1,2]),2);
});

test("reverse axes keep the sign of the measured change and sort shortest time first", () => {
  const data = squad([row("a",905,900),row("b",710,799)]);
  Object.assign(data.monitor_catalog[0], {label:"站稳时间",unit:"ms",lower:true});
  const vm = viewModel(data);
  assert.deepEqual(vm.panels[0].items.map(i=>i.change),[-89,5]);
  assert.equal(vm.panels[0].lo,710);
  assert.equal(vm.panels[0].hi,905);
  assert.ok(toCsv(vm).includes('"-89"'));
});

test("review and date filters apply to export, including quotes and spreadsheet formula protection", () => {
  const a = row("001",42,41);
  a.athlete.name = ' =SUM(1,2)"';
  a.review_items = [{}, {resolution:{status:"resolved"}}];
  const data = squad([a, row("omitted",47,41)]);
  const vm = viewModel(data,{status:"pending",date:"2026-10-03",team:"甲队"});
  const csv = toCsv(vm);
  assert.equal(vm.pending,1);
  assert.equal(vm.panels[0].items[0].outstanding,1);
  assert.equal(csv.charCodeAt(0),0xfeff);
  assert.ok(csv.includes("' =SUM(1,2)\"\""));
  assert.doesNotMatch(csv,/omitted/);
  assert.equal(viewModel(data,{date:"2026-09-03"}).shown,0);
});

test("personal historical HTML keeps the selected session's origin, time and rule badge only", async () => {
  const a = row("a",52,50), data = squad([a,row("other-athlete",60)]);
  const api = {getSquad:async()=>({ok:true,data}),getAthleteAnalysis:async(id,norm,sid)=>({
    ok:true, data:{athlete:a.athlete,session_id:sid,session_time:"09:45",test_date:"2026-10-01",
      data_origin:"demo",coach_brief:{},diagnosis:{},snapshot_meta:{mode:"snapshot",version_badge:"v-test",
        snapshot:{internal:"raw_snapshot_secret"}}}
  })};
  const html = await build(api, "a", name=>name.endsWith(".ico") ? "" :
    fs.readFileSync(path.join(__dirname,"..","app","frontend",name),"utf8"), ()=>{}, 1);
  const snapshot = JSON.parse(html.match(/id="snapshot-data" type="application\/json">([\s\S]*?)<\/script>/)[1]);
  assert.deepEqual(snapshot.squad.monitor_catalog,[]);
  assert.equal(snapshot.records[0].historical,true);
  assert.equal(snapshot.records[0].session_time,"09:45");
  assert.equal(snapshot.records[0].snapshot_meta.version_badge,"v-test");
  assert.equal(snapshot.records[0].data_origin,"demo");
  assert.doesNotMatch(JSON.stringify(snapshot),/org_x|raw_snapshot_secret|other-athlete|monitor_metrics/);
  assert.equal(snapshot.squad.roster[0].session_id,1);
});

test("shipped offline dashboard uses actual simulated sessions and excludes nested snapshots", () => {
  const html = fs.readFileSync(path.join(__dirname,"..","力台教练详解-演示版.html"),"utf8");
  const snapshot = JSON.parse(html.match(/id="snapshot-data" type="application\/json">([\s\S]*?)<\/script>/)[1]);
  assert.equal(snapshot.squad.monitor_catalog.length,9);
  for (const {key} of snapshot.squad.monitor_catalog) {
    const vm = viewModel(snapshot.squad,{metric:key});
    assert.equal(vm.shown,snapshot.records.length);
    assert.doesNotMatch(toCsv(vm),/NaN|undefined|Infinity/);
  }
  for(const rec of snapshot.records) {
    assert.equal(rec.data_origin,"demo");
    assert.ok(rec.snapshot_meta.version_badge);
    assert.equal(rec.snapshot_meta.snapshot,undefined);
  }
});

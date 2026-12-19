/* Run with node --test tests/test_offline.js. No server or user database required. */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const vm = require("node:vm");
const { build } = require("../app/frontend/js/offline.js");

const asset = name => fs.readFile(path.join(__dirname, "../app/frontend", name),
                                  name.endsWith("ico") ? "base64" : "utf8");

function fakeService() {
  const roster = ["one", "two"].map((id, i) => ({
    session_id: i + 1, athlete: {
      id, name: i ? "Other athlete" : "测试 </script><script>unexpected()</script>",
      notes: "unrequested notes",
    },
  }));
  const squad = { roster, squad_dsi_points: roster.map(r => ({ athlete_id:r.athlete.id })),
                  squad_confidence_ellipse: { cx: 4 } };
  return {
    getSquad: async () => ({ ok:true, data:squad }),
    getAthleteAnalysis: async id => ({ ok:true, data:{
      ...roster.find(r => r.athlete.id === id),
      coach_brief:{ headline:"本周安排" }, diagnosis:{}, prescription:{}, waveforms:{},
    } }),
  };
}

test("personal copy is self-contained, read-only and omits unrelated data", async () => {
  const html = await build(fakeService(), "one", asset);
  assert.doesNotMatch(html, /Other athlete|unrequested notes|<script>unexpected/);
  assert.doesNotMatch(html, /<script[^>]* src=|<link[^>]* href="(?!data:)/);
  assert.match(html, /connect-src 'none'/);
  assert.match(html, /<html data-offline/);
  const scripts = [...html.matchAll(/<script([^>]*)>([\s\S]*?)<\/script>/g)];
  assert.equal(scripts.length, 5);
  const apiContext = {
    window: {},
    document: {
      querySelector: () => ({}),
      getElementById: key => key === "snapshot-data" ? { textContent:scripts[0][2] } : {},
    },
  };
  vm.runInNewContext(scripts[1][2], apiContext);
  const api = apiContext.window.WorkbenchAPI;
  assert.equal(api.offline, true);
  const squad = (await api.getSquad()).data;
  assert.equal(squad.roster.length, 1);
  assert.equal(squad.squad_dsi_points.length, 1);
  assert.equal(squad.squad_confidence_ellipse, null);
  assert.equal((await api.getAthleteAnalysis("two")).ok, false);
  assert.equal((await api.getAthleteAnalysis("one")).data.coach_brief.headline, "本周安排");
  assert.equal(api.syncPlan, undefined);
  for (const [, , js] of scripts.slice(2)) new vm.Script(js);
});

test("team copy includes all saved analyses and cohort references", async () => {
  const html = await build(fakeService(), null, asset);
  const data = JSON.parse(html.match(/type="application\/json">([\s\S]*?)<\/script>/)[1]);
  assert.deepEqual(data.records.map(r => r.athlete.id), ["one", "two"]);
  assert.equal(data.squad.squad_confidence_ellipse.cx, 4);
});

test("a missing or changed session aborts export instead of silently mixing records", async () => {
  const api = fakeService();
  await assert.rejects(build(api, "no-such-athlete", asset), /没有可导出/);
  api.getAthleteAnalysis = async () => ({ ok: true, data: {
    session_id: 99, athlete: { id:"one" }, coach_brief: {},
  } });
  await assert.rejects(build(api, null, asset), /记录有变化/);
  api.getAthleteAnalysis = async () => ({ok:false});
  await assert.rejects(build(api, null, asset), /未生成文件/);
});

test("a selected earlier session stays separate from the current roster and browser request uses session_id", async () => {
  const api = fakeService();
  api.getAthleteAnalysis = async (id, norm, session) => {
    assert.equal(session, 7);
    return {ok:true, data:{athlete:{id},session_id:7,test_date:"2026-01-01",diagnosis:{},coach_brief:{}}};
  };
  const html = await build(api, "one", asset, () => {}, 7);
  const data = JSON.parse(html.match(/type="application\/json">([\s\S]*?)<\/script>/)[1]);
  assert.equal(data.squad.roster[0].session_id,7);
  assert.equal(data.records[0].session_id,7);
  assert.equal(data.squad.squad_dsi_points.length,0);
  let endpoint;
  const window = {};
  vm.runInNewContext(await asset("js/api.js"), {window,URLSearchParams,performance,
    fetch: async url => { endpoint = url; return {ok:true,status:200,text:async()=>"{}"}; }});
  await window.WorkbenchAPI.getAthleteAnalysis("one", null, 7);
  assert.equal(endpoint,"/api/v1/athletes/one/analysis?session_id=7");
});

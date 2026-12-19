const assert = require("node:assert/strict");
const { test } = require("node:test");
const { statusFor, recoveryRows, teamRows, matrixSVG, waveformSVG } = require("../app/frontend/js/coach-tools.js");

test("fatigue flags need measured evidence and a mechanical veto wins", () => {
  const normal = {trend: { n: 5, height_pct: 1, time_pct: 2, rsi_pct: -1 }};
  const decoupled = {trend: { n: 5, height_pct: -1, time_pct: 14, rsi_pct: -13 }};
  assert.equal(statusFor(normal).light, "green");
  assert.equal(statusFor(decoupled).light, "amber");
  assert.match(statusFor(decoupled).headline, /延长发力/);
  assert.equal(statusFor({trend: {n: 2}}).light, "unknown");
  assert.equal(statusFor({...normal, qc: {mass_drift: true}}).light, "unknown");
  assert.equal(statusFor({...normal, qc: {mass_drift: true}, safety: {veto: true}}).light, "red");
});

test("recovery uses the named injured side and same test or protocol", () => {
  const record = {
    protocol: ["akimbo", "ft", "A"],
    rtp: { sl_cmj: {label:"单脚跳", left:17, right:19}, hip_iso: {label:"髋等长", left:17.6, right:20} },
  };
  const baseline = [{ id: 8, protocol: ["akimbo", "impulse", "A"],
    metrics: { sl_cmj: {left:20}, hip_iso: {left:20} } }];
  const rows = recoveryRows(record, baseline, {side:"left", baseline:"8"}, 95);
  assert.deepEqual(rows[0], {label:"单脚跳", lsi:89.5, baseline:null, gap:null});
  assert.deepEqual(rows[1], {label:"髋等长", lsi:88, baseline:88, gap:7});
  assert.deepEqual(recoveryRows(record, baseline, {}, 95), []);
});

test("the team matrix keeps five columns, sorts risks and escapes athlete data", () => {
  const roster = [
    {athlete:{id:"a",name:"正常队员"}, risk_radar:{trend:{n:4, height_pct:0,time_pct:0,rsi_pct:0}}},
    {athlete:{id:"b",name:"<unsafe>"}, risk_radar:{safety:{veto:true}},
      coach_tags:{regular:{keys:["elasticity","asymmetry"]}}},
  ];
  const rows = teamRows(roster, "regular", {}, {});
  assert.deepEqual(rows.map(row => row.id), ["b", "a"]);
  assert.equal(rows[0].focus, "左右出力不均");
  const svg = matrixSVG(rows, "regular");
  assert.match(svg, /&lt;unsafe&gt;/);
  assert.doesNotMatch(svg, /<unsafe>/);
  assert.match(svg, /全队训练单页看板/);
  const chart = waveformSVG({t_ms:[0,1000,1200],fz_l_bw:[0,1,2],fz_r_bw:[0,1,1]}, {start:1000,end:1200,peak_ms:1100,pct:17});
  assert.match(chart, /落地 200 毫秒内/);
  assert.doesNotMatch(chart, /NaN|Infinity/);
});

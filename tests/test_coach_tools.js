const assert = require("node:assert/strict");
const { test } = require("node:test");
const { statusFor, recoveryRows, teamRows, reviewChecklistPanel, matrixSVG, waveformSVG } = require("../app/frontend/js/coach-tools.js");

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

test("on-site review checklist renders 5 columns, separates priority from ability tier, and disables writes offline", () => {
  const checklist = {
    total_items: 1,
    pending_count: 1,
    resolved_count: 0,
    items: [
      {
        item_key: "SJ",
        review_priority: "high",
        review_priority_label: "优先现场核对",
        ability_tier: { regular: "已达普通训练组", elite: "转化偏弱" },
        target: {
          athlete_id: "ATH_P",
          athlete_name: "<模拟队员>",
          session_id: 12,
          test_date: "2026-01-01",
          movement: "SJ",
          movement_label: "叉腰静蹲跳 (SJ)",
          side: "双侧/未分侧",
          trial_indices: [1, 2],
          original_status: "已采用 / 预下蹲排除",
        },
        why_review: {
          reason_count: 2,
          merged_summary: "静蹲跳预下蹲；测高法不一致",
          reasons: [
            { code: "TRIAL_QC_SJ_PRE_DIP", text: "静蹲跳起跳前出现预下沉卸载", trial_index: 2 },
            { code: "EUR_HEIGHT_METHOD_MISMATCH", text: "CMJ 与 SJ 测高方法不一致（冲量法 vs 腾空法）", trial_index: 1 },
          ],
        },
        evidence: {
          original_score: 40.0,
          recomputed_value: 38.0,
          unit: "cm",
          method: "腾空法",
          source: "summary",
          has_waveform_curve: false,
          curve_note: "无原始力曲线，仅可核对汇总成绩与试次索引",
        },
        action_now: "回看起跳前静蹲段；按冲量法同协议补测",
        resolution: { status: "pending", reviewer: null, action_taken: null, reason: null, retested: false, linked_trial_index: null, resolved_at: null },
      },
    ],
  };
  const onlineHtml = reviewChecklistPanel(checklist, false, "regular");
  assert.match(onlineHtml, /&lt;模拟队员&gt;/);
  assert.doesNotMatch(onlineHtml, /<模拟队员>/);
  assert.match(onlineHtml, /优先现场核对/);
  assert.match(onlineHtml, /能力档：已达普通训练组/);
  assert.match(onlineHtml, /试次 #1, #2/);
  assert.match(onlineHtml, /静蹲跳起跳前出现预下沉卸载/);
  assert.match(onlineHtml, /测高方法不一致/);
  assert.match(onlineHtml, /无原始力曲线，仅可核对汇总成绩与试次索引/);
  assert.match(onlineHtml, /data-review-form/);

  const offlineHtml = reviewChecklistPanel(checklist, true, "regular");
  assert.doesNotMatch(offlineHtml, /data-review-form/);
  assert.match(offlineHtml, /只读副本仅供核对/);
});

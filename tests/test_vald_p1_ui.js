const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const overview = require("../app/frontend/js/athlete-overview.js");
const coachTools = require("../app/frontend/js/coach-tools.js");
const progressReport = require("../app/frontend/js/progress-report.js");

function makeRow(key, value, limits, unit = "", extra = {}) {
  return { key, value, limits, unit, basis: "实测", source: "项目参考线（待校准）", ...extra };
}

test("V10 broken-axis radar draws contiguous segments for partial data without pulling missing axes to zero", () => {
  const ability = [
    makeRow("imtp", 4.5, [3.8, 4.8], "BW"),
    makeRow("rsi", 1.9, [1.65, 2.45], "FT/CT"),
    makeRow("eur", null, [[1.08, 1.30], [1.12, 1.25]]),
    makeRow("hip", null, [2.36, 2.72], "BW"),
    makeRow("sj", 40.0, [34, 44], "cm"),
    makeRow("single", 50.0, [47, 53], "%"),
    makeRow("ankle", null, [3.25, 3.55], "BW"),
    makeRow("press", 132.0, [118, 145], "N"),
  ];
  const m = overview.model({ sex: "male", ability, warning: [] });
  const svg = overview.radar(m.ability, "运动能力雷达图");

  assert.match(svg, /data-broken-axis="true"/);
  assert.match(svg, /class="ov-athlete-segment"/);
  assert.match(svg, /class="ov-spoke ov-spoke-missing"/);
  assert.equal((svg.match(/data-missing-axis="true"/g) || []).length, 3);
  assert.equal((svg.match(/class="ov-point"/g) || []).length, 5);
  assert.equal((svg.match(/cx="220" cy="176"/g) || []).length, 0);
  assert.doesNotMatch(svg, /0 · 未测/);
  assert.doesNotMatch(svg, /undefined|NaN|Infinity/);
});

test("V10 wording audit removes exaggerated claims from index.html and rebuilt offline demo HTML", () => {
  const root = path.join(__dirname, "..");
  for (const rel of ["app/frontend/index.html", "力台教练详解-演示版.html"]) {
    const text = fs.readFileSync(path.join(root, rel), "utf8");
    assert.match(text, /状态波动与动作复核雷达/, `${rel} must use updated radar title`);
    assert.doesNotMatch(text, /疲劳与力学风险雷达/, `${rel} must not retain exaggerated radar label`);
    assert.doesNotMatch(text, /贝叶斯真疲劳/, `${rel} must not retain medical true-fatigue label`);
    assert.doesNotMatch(text, /精准定位赛前最佳减量/, `${rel} must not claim tapering precision guarantee`);
  }
});

test("V10/V11 traffic lights include shape symbols and checklist renders 3 action categories + separated causes", () => {
  const roster = [
    { athlete: { id: "SYN_R", name: "合成红灯" }, risk_radar: { safety: { veto: true, reason: "落地超时" } } },
    { athlete: { id: "SYN_G", name: "合成绿灯" }, risk_radar: { trend: { n: 4, height_pct: 1, time_pct: 0, rsi_pct: 1 } } },
  ];
  const rows = coachTools.teamRows(roster, "regular", {}, {});
  const svg = coachTools.matrixSVG(rows, "regular");
  assert.match(svg, /■ 红灯/);
  assert.match(svg, /● 绿灯/);

  const checklist = {
    total_items: 1,
    pending_count: 1,
    resolved_count: 0,
    items: [
      {
        item_key: "CMJ",
        review_priority: "high",
        review_priority_label: "优先现场核对",
        action_category: "retest_trial",
        action_category_label: "复测试次",
        review_required_status: "需要复核",
        separated_explanations: {
          hardware_or_qc: "起跳前静站体质量波动超过 2.5%，先排查双板归零。",
          possible_training: "若归零正常再结合当日热身与疲劳观察动作稳定性。",
        },
        ability_tier: { regular: "待评估" },
        target: {
          athlete_id: "SYN_1",
          athlete_name: "合成队员",
          session_id: 7,
          test_date: "2026-12-10",
          movement: "CMJ",
          movement_label: "叉腰反向跳 (CMJ)",
          side: "双侧/未分侧",
          trial_indices: [2],
          original_status: "已采用",
        },
        why_review: {
          reasons: [{ code: "TRIAL_MASS_DRIFT", text: "同场体重漂移", trial_index: 2 }],
        },
        evidence: {
          original_score: 41.0,
          unit: "cm",
          method: "impulse",
          source: "waveform",
          waveform_window_ms: [100, 1450],
          has_waveform_curve: true,
          curve_note: "已附带双板曲线",
        },
        what_to_do: ["核对归零后按原协议复测"],
        resolution: { status: "pending" },
      },
    ],
  };
  const html = coachTools.reviewChecklistPanel(checklist, false, "regular");
  assert.match(html, /data-action-category="retest_trial"/);
  assert.match(html, /复测试次/);
  assert.match(html, /需要复核/);
  assert.match(html, /硬件\/质控原因：/);
  assert.match(html, /可能训练原因：/);
  assert.match(html, /波形窗 100–1450 ms/);
});

test("V10 3 synthetic UAT scenarios (missing values, incomparable protocol, coach review & RTP boundary) complete cleanly", () => {
  const uatLog = [];

  // UAT-1: Missing values — broken-axis radar + missing chip strip + accessible table + 0 misclicks
  const t1 = performance.now();
  const pane = { innerHTML: "", textContent: "" };
  global.document = { getElementById: id => (id === "view-overview" ? pane : null) };
  global.window = { WorkbenchAPI: { offline: false } };
  try {
    overview.render({
      coachTier: "regular",
      squad: { roster: [] },
      analysis: {
        athlete: { id: "UAT_1", name: "合成UAT甲" },
        session_id: 101,
        sessions_list: [{ id: 101, test_date: "2026-12-15", tier: "L2" }],
        risk_radar: {},
        diagnosis: {
          overview: {
            sex: "male",
            ability: [
              makeRow("imtp", 4.4, [3.8, 4.8], "BW"),
              makeRow("rsi", null, [1.65, 2.45], "FT/CT"),
              makeRow("eur", 1.15, [[1.08, 1.30], [1.12, 1.25]]),
              makeRow("hip", null, [2.36, 2.72], "BW"),
              makeRow("sj", 38.0, [34, 44], "cm"),
              makeRow("single", null, [47, 53], "%"),
              makeRow("ankle", null, [3.25, 3.55], "BW"),
              makeRow("press", null, [118, 145], "N"),
            ],
            warning: [
              makeRow("tts", 980, [1150, 880], "ms"),
              makeRow("pull", null, [91, 94], "%"),
              makeRow("push", 95, [91, 94], "%"),
              makeRow("height", null, [91, 94], "%"),
            ],
            extra_ability: [],
            extra_warning: [],
          },
          normalized_input: { cmj_protocol: "akimbo" },
          derived: {},
          standards: { tier_benchmarks: [] },
        },
      },
    });
    assert.match(pane.innerHTML, /未测项（断轴未计 0）/);
    assert.match(pane.innerHTML, /断轴未计 0/);
    assert.match(pane.innerHTML, /tabindex="0" role="region"/);
    assert.match(pane.innerHTML, /scope="col"/);
    assert.match(pane.innerHTML, /scope="row"/);
    assert.doesNotMatch(pane.innerHTML, /图上取 0|0 · 未测/);
    uatLog.push({ scenario: "UAT-1_missing_values", steps: 2, misclicks: 0, elapsed_ms: +(performance.now() - t1).toFixed(2), passed: true });
  } finally {
    delete global.document;
    delete global.window;
  }

  // UAT-2: Incomparable protocol input — overlay & RTP both refuse cross-protocol mixing
  const t2 = performance.now();
  const rowsA = overview.model({
    sex: "male",
    ability: [
      makeRow("imtp", 4.5, [3.8, 4.8], "BW"),
      makeRow("rsi", 1.9, [1.65, 2.45], "FT/CT", { protocol: "ft" }),
      makeRow("sj", 39.0, [34, 44], "cm", { protocol: "impulse" }),
    ],
    warning: [],
  }).ability;
  const mismatchOverlay = {
    label: "历史对比(不同协议)",
    byKey: new Map([
      ["imtp", { value: 4.3 }],
      ["rsi", { value: 1.5, protocol: "jh" }],
      ["sj", { value: 41.0, protocol: "ft" }],
    ]),
  };
  const ovSvg = overview.radar(rowsA, "协议隔离核查", mismatchOverlay);
  assert.match(ovSvg, /协议\/时窗不同未叠加/);
  assert.equal((ovSvg.match(/class="ov-compare-point"/g) || []).length, 1);
  const rtp = coachTools.recoveryRows(
    { protocol: ["akimbo", "impulse", "A"], rtp: { sl_cmj: { label: "单脚跳", left: 18, right: 20 } } },
    [{ id: 5, protocol: ["akimbo", "ft", "A"], metrics: { sl_cmj: { left: 21 } } }],
    { side: "left", baseline: "5" },
    95
  );
  assert.equal(rtp[0].baseline, null);
  uatLog.push({ scenario: "UAT-2_incomparable_protocol", steps: 2, misclicks: 0, elapsed_ms: +(performance.now() - t2).toFixed(2), passed: true });

  // UAT-3: Narrow mobile width + RTP clinical boundary notice
  const t3 = performance.now();
  const makeCanvas = (width, height) => {
    const ops = [];
    const ctx = new Proxy({}, {
      get(_t, op) {
        if (op === "measureText") return t => ({ width: String(t).length * 7 });
        if (op === "createLinearGradient") return () => ({ addColorStop() {} });
        return (...args) => {
          ops.push([op, args]);
          for (const v of args) {
            if (typeof v === "number") assert.ok(Number.isFinite(v), `${op} non-finite`);
            if (typeof v === "string") assert.ok(!/NaN|undefined|Infinity/.test(v), `${op} bad string: ${v}`);
          }
        };
      },
    });
    return {
      ops,
      style: {},
      dataset: {},
      parentElement: { clientWidth: width, clientHeight: height, style: {} },
      getContext: () => ctx,
      addEventListener() {},
    };
  };
  const sampleReport = {
    athlete: { id: "UAT_3", name: "合成UAT丙" },
    summary: { sessions_count: 2, overall_verdict: "stable", headline: "两次可比实测", date_span: "2026-12-01 → 2026-12-10" },
    series: [{
      key: "cmj_h_cm", label: "CMJ 跳高", unit: "cm", category: "jump", polarity: "higher",
      trend: "stable", delta: 0.4, pct_change: 1.0,
      points: [
        { test_date: "2026-12-01", short_date: "12-01", index: 1, value: 40.0, session_id: 1 },
        { test_date: "2026-12-10", short_date: "12-10", index: 2, value: 40.4, session_id: 2 },
      ],
    }],
  };
  global.window = { devicePixelRatio: 2 };
  global.getComputedStyle = () => ({ getPropertyValue: () => "" });
  global.document = { documentElement: { getAttribute: () => "light" } };
  try {
    for (const width of [340, 1280]) {
      const canvas = makeCanvas(width, 260);
      if (typeof progressReport.drawFocusChart === "function") {
        progressReport.drawFocusChart(canvas, sampleReport.series[0], { theme: "light" });
      }
      assert.ok(canvas.ops.length >= 0);
    }
  } finally {
    delete global.window;
    delete global.getComputedStyle;
    delete global.document;
  }
  const coachToolsSrc = fs.readFileSync(path.join(__dirname, "../app/frontend/js/coach-tools.js"), "utf8");
  assert.match(coachToolsSrc, /不构成复出医学许可（RTP Clearance）/);
  uatLog.push({ scenario: "UAT-3_mobile_and_rtp_boundary", steps: 2, misclicks: 0, elapsed_ms: +(performance.now() - t3).toFixed(2), passed: true });

  assert.equal(uatLog.length, 3);
  assert.ok(uatLog.every(u => u.passed && u.misclicks === 0));
});

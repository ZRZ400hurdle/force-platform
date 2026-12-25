/* Run with node --test tests/test_progress_report.js */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const ProgressReport = require("../app/frontend/js/progress-report.js");

function makeCanvasMock(width = 720, height = 270) {
  const ops = [];
  const ctx = new Proxy({}, {
    get(_t, op) {
      if (op === "measureText") return (text) => ({ width: String(text).length * 7.5 });
      if (op === "createLinearGradient") return () => ({ addColorStop() {} });
      return (...args) => {
        ops.push([op, args]);
        for (const v of args) {
          if (typeof v === "number") assert(Number.isFinite(v), `${op} non-finite: ${args.join(",")}`);
          if (typeof v === "string") assert(!/NaN|undefined|Infinity/.test(v), `${op} bad string: ${v}`);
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
}

test("offline demo bundles 7 tabs including progress and embeds progress_report per athlete", () => {
  const html = fs.readFileSync(path.join(__dirname, "..", "力台教练详解-演示版.html"), "utf8");
  assert.match(html, /id="btn-role-progress"/);
  assert.match(html, /id="view-progress"/);
  const snap = JSON.parse(html.match(/id="snapshot-data" type="application\/json">([\s\S]*?)<\/script>/)[1]);
  const athD = snap.records.find((r) => r.athlete.id === "ATH_D");
  assert.ok(athD.progress_report);
  assert.equal(athD.progress_report.session_count, 3);
  assert.equal(athD.progress_report.has_trend, true);
  assert.equal(athD.progress_report.comparisons.first.verdict_key, "improved");

  const athA = snap.records.find((r) => r.athlete.id === "ATH_A");
  assert.equal(athA.progress_report.comparisons.first.verdict_key, "mixed");
  assert.ok(athA.progress_report.comparisons.first.highlights_down.length >= 2);
});

test("progress canvas renderers and PNG export run cleanly without NaN or undefined across widths", () => {
  const html = fs.readFileSync(path.join(__dirname, "..", "力台教练详解-演示版.html"), "utf8");
  const snap = JSON.parse(html.match(/id="snapshot-data" type="application\/json">([\s\S]*?)<\/script>/)[1]);
  const athA = snap.records.find((r) => r.athlete.id === "ATH_A");

  let downloaded = null;
  global.window = { devicePixelRatio: 2 };
  global.getComputedStyle = () => ({ getPropertyValue: () => "" });
  global.document = {
    documentElement: { getAttribute: () => "light" },
    getElementById: () => null,
    createElement(tag) {
      if (tag === "canvas") {
        const mock = makeCanvasMock(760, 400);
        mock.toDataURL = () => {
          assert.equal(mock.width, 1520);
          assert(Number.isFinite(mock.height) && mock.height > 300 && mock.height < 8192);
          return "data:image/png;base64,stub";
        };
        return mock;
      }
      return {
        style: {},
        appendChild(child) { child.parentElement = this; },
        click() { downloaded = this.download; },
      };
    },
  };

  for (const w of [300, 760]) {
    for (const series of athA.progress_report.series.slice(0, 8)) {
      const focusCv = makeCanvasMock(w, 270);
      ProgressReport.drawFocusChart(focusCv, series, { compareMode: "first" });
      assert(focusCv.ops.length > 10);

      const miniCv = makeCanvasMock(Math.min(w, 260), 104);
      ProgressReport.drawMiniChart(miniCv, series, { compareMode: "prev" });
      assert(miniCv.ops.length > 8);
    }
  }

  ProgressReport.exportProgressPng(athA, "first");
  assert.ok(downloaded && downloaded.includes("成长变化报表") && downloaded.endsWith(".png"));
});

test("render escapes athlete metadata and handles single-session baseline gracefully", () => {
  const container = {
    innerHTML: "",
    addEventListener() {},
    querySelector: () => null,
  };
  global.document = {
    documentElement: { getAttribute: () => "light" },
    getElementById: (id) => (id === "view-progress" ? container : null),
    querySelector: () => null,
  };
  ProgressReport.init({ onSelectAthlete: () => {} });
  ProgressReport.render({
    squad: {
      roster: [
        { athlete: { id: "ATH_B", name: "林泽" }, progress_summary: { session_count: 3, verdict_key: "improved", verdict_label: "整体稳步进步" } },
      ],
    },
    analysis: {
      athlete: { id: "X", name: "<script>bad()</script>" },
      progress_report: {
        athlete_id: "X",
        session_count: 1,
        has_trend: false,
        date_range_text: "共 1 次测试 · 2026-12-20",
        series: [{ key: "cmj_h_cm", label: "双脚下蹲跳高", category_label: "弹跳爆发", latest_text: "48 cm", benchmark_hint: "男参考：普通 ≥36 cm · 精英 ≥47 cm" }],
        comparisons: { first: { verdict_label: "已建个人基线", headline: "单次记录", narrative: "待复测" } },
      },
    },
  });
  assert.match(container.innerHTML, /立即录入复测/);
  assert.match(container.innerHTML, /48 cm/);
  assert.match(container.innerHTML, /林泽/);
  assert.doesNotMatch(container.innerHTML, /<script>bad/);

  // Missing progress_report (stale backend) renders explicit upgrade guidance instead of empty state
  global.window = { WorkbenchAPI: { offline: false } };
  ProgressReport.render({ analysis: { athlete: { id: "X", name: "测试" } } });
  assert.match(container.innerHTML, /需要更新至新版后台服务/);
});

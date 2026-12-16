// Feed real service responses through all chart renderers, including narrow screens.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const records = JSON.parse(fs.readFileSync(0, "utf8"));
const context = new Proxy({}, {
  get(target, op) {
    if (op === "measureText") return text => ({ width: String(text).length * 8 });
    if (op === "createLinearGradient") return () => ({ addColorStop() {} });
    return (...args) => {
      for (const v of args) {
        if (typeof v === "number") assert(Number.isFinite(v), op + " " + args.join(" "));
        if (typeof v === "string") assert(!/NaN|undefined|Infinity|null/.test(v), v);
      }
      if (op === "arc") assert(args[2] >= 0);
    };
  },
});
const cv = { getContext: () => context, style: {}, dataset: {}, addEventListener() {},
  parentElement: { clientWidth: 750, clientHeight: 320, style: {} } };
global.window = { devicePixelRatio: 2 };
global.document = { getElementById: () => cv, documentElement: {getAttribute: () => "light"} };
let lastDownload;
global.document.createElement = tag => ({
  style:{}, dataset:{}, getContext:() => context, addEventListener(){},
  appendChild(child) { child.parentElement = this; },
  toDataURL() {
    assert.equal(tag, "canvas");
    assert.equal(this.width, 1520);
    assert(Number.isFinite(this.height) && this.height > 250 && this.height < 8192);
    return "data:image/png;base64,stub";
  },
  click() { lastDownload = this.download; },
});
global.getComputedStyle = () => ({getPropertyValue: () => ""});
require("../app/frontend/js/charts.js");
const charts = window.WorkbenchCharts;
const failures = new Set();
for (const width of [320, 850]) {
  cv.parentElement.clientWidth = width;
  for (const rec of records) {
    const { diagnosis, waveforms, trajectory_3, coach_brief, athlete } = rec;
    for (const info of Object.values(coach_brief.tiers)) {
      for (const choice of info.choices) {
        lastDownload = null;
        charts.exportCoachPng(rec, info, choice, "coach");
        assert(lastDownload.includes("教练决策"));
        charts.exportCoachPng(rec, info, choice, "visual");
        assert(lastDownload.includes("数据可视化"));
        assert(lastDownload.endsWith(".png") && lastDownload.includes(rec.test_date));
      }
    }
    const opts = { diagnosis, trajectory: trajectory_3, squadPoints: rec.points, ellipse: null,
      activeAthleteId: athlete.id, waveforms, wf: waveforms.current, mf: waveforms.current?.multifractal,
      ode: diagnosis.ode_tapering };
    for (const [name, draw] of Object.entries(charts)) {
      if (!name.startsWith("draw")) continue;
      try {
        if (!name.startsWith("drawCoach")) draw("canvas", opts);
        else for (const [tierMode, info] of Object.entries(coach_brief.tiers)) {
          const dim = info.dimensions.find(d => name.toLowerCase().includes(d.key));
          draw("canvas", {tierMode, visual: dim.visual});
        }
      } catch (e) {
        failures.add(name + " " + e.message + " " + e.stack.split("\n").find(l => l.includes("charts.js")));
      }
    }
  }
}
assert.equal(failures.size, 0, [...failures].slice(0, 20).join("\n"));

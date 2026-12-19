const { test } = require("node:test");
const assert = require("node:assert/strict");
const { analyze, interpretation } = require("../app/frontend/js/coach-guidance.js");
const { statusFor, injuryPanel, planPanel, priorityPanel, teamRows } = require("../app/frontend/js/coach-tools.js");

const athlete = {id:"t", name:"示例"};
const height = {key:"cmj_h_cm", track:"jump", label:"叉腰下蹲跳", unit:"cm", value:31, bounds:["higher",[36,47],[47,62]]};
const landing = {key:"cmj_asym_ecc_abs", track:"landing", label:"制动左右差", unit:"%", value:12, higher:"右", bounds:["lower",[0,10],[0,8]]};
const time = {key:"tts_30_ms", track:"landing", label:"落地站稳", unit:"ms", value:1510, bounds:["lower",[0,1200],[0,950]]};

test("one height produces a real plan without a missing-history or strength card", () => {
  const risk = {measures:[height], trend:{n:0}};
  const data = analyze(risk);
  const state = statusFor(risk);
  assert.equal(state.light,"observed");
  assert.equal(data.concerns.length,0);
  const result = planPanel({athlete},data,state) + priorityPanel({athlete},data,state);
  assert.match(result,/31 cm/);
  assert.match(result,/未达普通组/);
  assert.match(result,/3 组 × 3 次/);
  assert.match(result,/90 秒/);
  assert.doesNotMatch(result,/基线不足|待补测|待导入|data-cycle-focus="strength"|undefined|NaN/);
  assert.match(injuryPanel(risk, data), /按测试动作询问症状/);
  assert.equal(statusFor({measures:[{...height,value:52}]}).light,"green");
});

test("injury questions are deduplicated, tied to evidence, and obey the load restriction", () => {
  const risk = {measures:[height,landing,time], safety:{veto:true,reason:"落地后站稳偏慢"}};
  const data = analyze(risk);
  const state = statusFor(risk);
  assert.equal(state.light,"red");
  const acl = data.concerns.filter(c => c.key === "acl");
  assert.equal(acl.length,1);
  assert.equal(acl[0].triggers.length,2);
  assert.ok(!data.concerns.some(c => c.key === "hamstring"));
  const panel = injuryPanel(risk,data);
  assert.match(panel,/右侧较高/);
  assert.match(panel,/前交叉韧带/);
  assert.match(panel,/踝扭伤/);
  assert.match(panel,/有症状时/);
  const plan = planPanel({athlete},data,state);
  assert.match(plan,/先撤下肢高负荷/);
  assert.match(plan,/上肢/);
  assert.match(plan,/本课不执行/);
  assert.doesNotMatch(plan,/主练示例|听口令快速|undefined/);
  assert.equal(teamRows([{athlete,risk_radar:risk}],"regular",{},{} )[0].light,state.light);
});

test("one-sided isometric observation does not become a left-right deficit", () => {
  const single = {key:"posterior_iso",track:"posterior",value:16,label:"左后链",unit:"N/kg"};
  assert.equal(analyze({measures:[single]}).concerns.length,0);
  const pair = {...landing,key:"posterior_iso",track:"posterior",label:"后链左右差"};
  const risk = {measures:[pair]};
  assert.deepEqual(analyze(risk).concerns.map(c=>c.key),["hamstring"]);
  assert.equal(statusFor(risk).light,"amber");
  assert.equal(statusFor(risk,{asymRegular:14}).light,"green");
  assert.match(planPanel({athlete},analyze(risk),statusFor(risk)),/臀桥/);
});

test("opposite ends of the jump ratio select different drills and don't flag specific injuries", () => {
  const ratio = {key:"eur",track:"transition",label:"借力比",value:1.01,unit:"",bounds:["window",[1.08,1.28],[1.1,1.24]]};
  const low = analyze({measures:[ratio,height]});
  const high = analyze({measures:[{...ratio,value:1.42},height]});
  assert.match(interpretation(low.rows[0], low.rows),/下蹲带来的增高有限/);
  assert.match(interpretation(high.rows[0], high.rows),/静止启动/);
  assert.equal(high.concerns.length,0);
});

test("single rebound set selects calf checks and uses the actual onset repetition", () => {
  const risk = {rebound:[{kind:"contact",name:"六次直膝跳",first:5,warning:true}]};
  const data = analyze(risk);
  assert.deepEqual(data.concerns.map(c=>c.key),["achilles","calf"]);
  assert.match(planPanel({athlete},data,statusFor(risk)),/第 5 跳/);
  assert.equal(statusFor(risk).light,"amber");
});

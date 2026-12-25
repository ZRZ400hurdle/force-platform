(function () {
  "use strict";

  const guidance = typeof module === "object" && module.exports ? require("./coach-guidance.js") : window.WorkbenchGuidance;
  const domains = [
    ["asymmetry", "左右出力不均"],
    ["strength", "下肢绝对力量"],
    ["elasticity", "借力与快速反弹"],
  ];
  const labels = { red: "■ 红灯", amber: "▲ 黄灯", green: "● 绿灯", observed: "◆ 实测", unknown: "○ 核对数据" };
  const colors = { red: "#b0352a", amber: "#a85c14", green: "#1f6f54", observed: "#234e70", unknown: "#6f6a60" };
  const levers = {
    red: "暂停下肢高负荷，改做技术练习、上肢训练或主动恢复。",
    amber: "若动作稳定且无不适，保留主要动作强度，总量下调 20%–30%，少做跳深和急停。",
    green: "无不适且热身动作稳定时，按原计划训练。不要单凭绿灯增加强度。",
    observed: "维持熟悉的负荷，用本场数据调整动作，不额外加量。",
    unknown: "核对测试动作和有效读数后再安排负荷。",
  };
  const matrixLevers = { red: "暂停下肢高负荷", amber: "酌情保强度、减量 20%–30%", green: "按原计划", observed: "维持负荷，调整动作", unknown: "核对测试数据" };
  const settingsKey = "force-platform.coach-settings.v1";
  const profilesKey = "force-platform.coach-cycle.v1";
  const $ = id => document.getElementById(id);
  const escape = value => String(value ?? "").replace(/[&<>"']/g, char =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
  const finite = Number.isFinite;
  const round = value => Math.round(value * 10) / 10;
  const cap = (value, max = 100) => Math.max(0, Math.min(value, max));

  const readStorage = key => {
    try { return JSON.parse(localStorage.getItem(key)) || {}; } catch { return {}; }
  };
  const sanitizeSettings = raw => {
    const clean = {};
    if (!raw || typeof raw !== "object") return clean;
    for (const [k, v] of Object.entries(raw)) {
      const n = Number(v);
      if (v !== "" && v != null && typeof v !== "boolean" && finite(n) && n >= 0 && n <= 10000) {
        clean[k] = n;
      }
    }
    return clean;
  };
  const today = () => {
    const now = new Date();
    return new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  };
  let settings = {};
  let profiles = Object.create(null);
  let showToast;
  let apiClient = null;
  let refreshSquadFn = null;
  let loadAthleteFn = null;
  let offline = false;
  function persist(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); return true; }
    catch { showToast?.("浏览器无法保存本机设置，本次打开期间仍可使用。", true); return false; }
  }

  function cutoffs(row, config = {}) {
    const standard = row.lane === "推进" ? [9, 5] : row.label.includes("峰值") && row.label.includes("落地") ? [14, 9] : [9, 6];
    const regCfg = finite(config.asymRegular) ? config.asymRegular : standard[0];
    const eliCfg = finite(config.asymElite) ? config.asymElite : standard[1];
    const regular = Math.max(0, regCfg);
    const elite = Math.max(0, Math.min(eliCfg, regular));
    return { regular, elite };
  }

  function statusFor(radar, config = {}, analysis = guidance.analyze(radar || {}, "regular", config)) {
    const risk = radar || {};
    const t = risk.trend || {};
    const sides = (risk.sides || []).filter(row => finite(row.pct))
      .sort((a, b) => Math.abs(b.pct) - Math.abs(a.pct));
    const over = sides.find(row => Math.abs(row.pct) > cutoffs(row, config).regular);
    const sideNote = over ? `${over.label}左右差 ${Math.abs(over.pct)}%` : "";
    const rebound = risk.rebound?.find(row => row.warning);
    const trendMeasured = [t.height_pct, t.time_pct, t.rsi_pct].every(finite);
    const compensation = trendMeasured && Math.abs(t.height_pct) <= 5 && t.time_pct >= 8 && t.rsi_pct <= -8;
    const trendNote = trendMeasured ? [
      `跳高${t.height_pct < 0 ? "降" : "升"} ${Math.abs(t.height_pct)}%`,
      `发力用时${t.time_pct < 0 ? "缩短" : "延长"} ${Math.abs(t.time_pct)}%`,
      `起跳效率${t.rsi_pct < 0 ? "降" : "升"} ${Math.abs(t.rsi_pct)}%`,
    ].join("、") : "";
    const largeDrop = trendMeasured && (t.height_pct <= -10 && (t.time_pct >= 10 || t.rsi_pct <= -15));
    const severeSide = over && Math.abs(over.pct) > Math.max(20, cutoffs(over, config).regular);
    const common = { n: t.n || 0, trendNote };
    if (risk.safety?.veto) return { ...common, light: "red", headline: "实测触发高负荷限制", evidence: risk.safety.reason || sideNote };
    if (risk.qc?.mass_drift) {
      return { ...common, light: "unknown", headline: "体重信号波动，先复测", evidence: "同日试次体重波动，先核对静站和归零，再用本场推定疲劳。", override: "先暂停追加下肢负荷，核对设备和实测体重后复测。" };
    }
    if (risk.monitor === "RED" && !largeDrop) return { ...common, light: "red", headline: "起跳效率较个人记录明显下滑", evidence: trendNote || "同协议起跳效率达到个人下降警戒线。" };
    if (largeDrop || severeSide) return { ...common, light: "red", headline: largeDrop ? "跳跃表现明显低于个人基线" : "左右受力差明显", evidence: largeDrop ? trendNote : sideNote };
    if (compensation) return { ...common, light: "amber", headline: "跳高接近基线，可能靠延长发力维持表现", evidence: trendNote };
    if (trendMeasured && (t.rsi_pct <= -8 || t.height_pct <= -5 || t.time_pct >= 10)) {
      return { ...common, light: "amber", headline: "今天的起跳表现偏离个人基线", evidence: trendNote };
    }
    const alert = analysis.rows.find(r => r.caution);
    if (alert) return { ...common, light: "amber", headline: guidance.tracks[alert.track].cue, evidence: alert.evidence };
    if (["YELLOW", "ORANGE", "REVIEW"].includes(risk.monitor)) {
      return { ...common, light: "amber", headline: "起跳效率较个人记录下降", evidence: trendNote || "同协议起跳效率出现下降，复测前控制训练量。" };
    }
    if (over || rebound || risk.safety?.warning) return { ...common, light: "amber",
      headline: over ? "左右受力偏差，热身时复查" : rebound ? "连续反弹后段效率下降" : "落地或侧差值得复查",
      evidence: sideNote || (rebound?.first ? `第 ${rebound.first} 跳起出现触地偏长或刚度下降` : "") };
    if (trendMeasured) return { ...common, light: "green", headline: "起跳表现在个人常态范围内", evidence: trendNote };
    const lead = analysis.rows[0];
    if (lead) return { ...common, light: lead.gap || !lead.grade ? "observed" : "green",
      headline: lead.gap || !lead.grade ? guidance.tracks[lead.track].cue : "本场已测项未触发减量",
      evidence: [lead.evidence, lead.grade].filter(Boolean).join(" · ") };
    if (sides.length) return { ...common, light: "green", headline: "本场左右差未超线",
      evidence: sides[0].label + "左右差 " + Math.abs(sides[0].pct) + "%" };
    return { ...common, light: "unknown", headline: "本场没有可用的动作或力量读数", evidence: "仅凭体重无法判断训练负荷。" };
  }

  function qcBadge(qc) {
    if (!qc) return '<span class="insight-badge">按汇总成绩解读</span>';
    if (qc.device) return `<span class="insight-badge">设备采用 ${Number(qc.device["已采用"])} 次 · 合格备选 ${Number(qc.device["合格备选"])} 次${qc.mass_drift ? " · 体重波动" : ""}</span>`;
    if (qc.mass_drift) return '<span class="insight-badge">体重波动 · 建议复测</span>';
    if (qc.single_waveform) return `<span class="insight-badge">${qc.zero_corrected ? "波形归零已校正" : "已通过单条波形校验"}</span>`;
    const reasons = [
      qc.sj_predip ? `${qc.sj_predip} 次静蹲跳预下蹲` : "",
      qc.opposite_touch ? `${qc.opposite_touch} 次对侧板触碰` : "",
      qc.zero_corrected ? "已校正零偏" : "",
    ].filter(Boolean);
    const count = qc.excluded ? ` · ${qc.excluded} 次未计分` : " · 质控通过";
    return `<span class="insight-badge ${qc.valid && !qc.excluded ? "qc-pass" : ""}" title="${escape([...reasons, "缺项保留为空"].join("；"))}">${escape(qc.valid)} 次有效${count}${reasons.length ? " · " + escape(reasons[0]) : ""}</span>`;
  }

  function head(record, risk, showQuality, analysis) {
    const original = record.test_date === today();
    const state = statusFor(risk, settings, analysis);
    const lead = analysis.rows.find(row => row.caution);
    const adjust = lead && state.light === "amber"
      ? "无痛且动作稳定时，总量下调 20%–30%。" + guidance.tracks[lead.track].avoid + "。" : "";
    return `<section class="insight-panel insight-hero" data-light="${state.light}">
      <div class="insight-header"><h3>${original ? "今日" : "本场"}负荷判断 · ${state.trendNote ? "个人趋势与实测" : "本次实测"}</h3>${showQuality ? qcBadge(risk?.qc) : ""}</div>
      <div class="insight-verdict"><span class="insight-light">${labels[state.light]}</span><strong>${escape(state.headline)}</strong></div>
      ${state.evidence ? `<p>${escape(state.evidence)}${state.trendNote && state.evidence === state.trendNote ? ` · ${state.n} 场滚动中位基线` : ""}</p>` : ""}
      ${state.trendNote && state.evidence !== state.trendNote && showQuality ? `<small>${escape(state.trendNote)} · ${state.n} 场滚动基线</small>` : ""}
      <div class="insight-action"><b>${original ? "今日" : "本场回看"}负荷建议</b><span>${escape(state.override || adjust || levers[state.light])}</span></div>
    </section>`;
  }

  function reboundCards(series = []) {
    if (!series.length) return "";
    return `<section class="insight-panel"><h3>连续弹跳衰减</h3>${series.map(row => {
      const text = row.kind === "stiffness" ? "后段刚度" : "后段触地时间";
      const change = finite(row.change) ? `${text}${row.change < 0
        ? row.kind === "stiffness" ? "上升" : "缩短"
        : row.kind === "stiffness" ? "衰减" : "延长"} ${Math.abs(row.change)}%` : "";
      const signal = row.first ? `第 ${row.first} 跳起${row.kind === "contact" ? "触地时间拉长" : "触地偏长或刚度下降"}` : "";
      return `<div class="insight-rebound"><b>${escape(row.name)}</b>
        ${row.kind === "ratio" ? `<p>反弹腾空 / 触地 ${escape(row.change)}（只有汇总值）</p>`
        : `<p>${escape([change, signal].filter(Boolean).join(" · "))}</p>
          ${row.kind === "stiffness" && finite(row.change) ? `<progress class="insight-stiffness" max="100" value="${cap(row.change)}" aria-label="刚度衰减 ${cap(row.change)}%"></progress>` : ""}
          ${row.first && row.count ? `<div class="insight-hop" role="img" aria-label="${escape(signal)}">${Array.from({length: row.count}, (_, i) =>
            `<span data-flag="${i + 1 >= row.first}">${i + 1}</span>`).join("")}</div>` : ""}
          ${row.warning ? "<small>减少连续快速弹跳，先复查小腿和足踝状态。</small>" : ""}`}</div>`;
    }).join("")}</section>`;
  }

  function tierLabel(regular, elite) {
    return elite ? "已达精英组" : regular ? "已达普通组 · 未达精英组" : "未达普通组";
  }

  function sidePanel(rows = []) {
    if (!rows.length) return "";
    const scale = 2; // the full track is ±25 percentage points
    return `<section class="insight-panel"><h3>左右双板风险拆解</h3>
      ${["推进", "制动与落地"].map(lane => {
        const items = rows.filter(row => row.lane === lane);
        if (!items.length) return "";
        return `<h4>${lane}</h4>${items.map(row => {
          const {regular, elite} = cutoffs(row, settings);
          const abs = Math.abs(row.pct);
          const width = cap(abs * scale, 50);
          const left = row.pct >= 0 ? 50 - width : 50;
          const marks = [regular, elite].flatMap((limit, index) => [1, -1].map(sign =>
            `<i class="insight-mark m${index}" style="left:${cap(50 + sign * limit * scale)}%"></i>`)).join("");
          return `<div class="insight-side"><div><b>${escape(row.label)}</b>
            <span>${row.pct === 0 ? "左右相等" : `${row.pct > 0 ? "左侧" : "右侧"}较高 · 差 ${abs}%`} · ${tierLabel(abs <= regular, abs <= elite)}</span></div>
            <div class="insight-balance" aria-hidden="true"><i class="insight-mid"></i>${marks}
              <i class="insight-fill" data-over="${abs > regular}" style="left:${left}%;width:${width}%"></i></div>
            <small>左侧　|　右侧 · 普通线 ${regular}% / 精英线 ${elite}%</small></div>`;
        }).join("")}`;
      }).join("")}</section>`;
  }

  function recoveryRows(risk, historical, profile, target) {
    if (!["left", "right"].includes(profile.side)) return [];
    const side = profile.side;
    const other = side === "left" ? "right" : "left";
    const base = historical.find(row => String(row.id) === profile.baseline);
    return Object.entries(risk.rtp || {}).flatMap(([key, now]) => {
      if (!finite(now[side])) return [];
      const protocolMatches = key !== "sl_cmj" || JSON.stringify(base?.protocol) === JSON.stringify(risk.protocol);
      const then = protocolMatches ? base?.metrics[key]?.[side] : null;
      const lsi = finite(now[other]) && now[other] > 0 ? round(now[side] / now[other] * 100) : null;
      const baseline = finite(then) && then > 0 ? round(now[side] / then * 100) : null;
      return [{ label: now.label, lsi, baseline, gap: baseline == null ? null : round(Math.max(0, target - baseline)) }];
    });
  }

  function recoveryPanel(record, risk) {
    const historical = record.rtp_history || [];
    if (!Object.keys(risk?.rtp || {}).length && !historical.length) return "";
    const profile = profiles[record.athlete.id] || {};
    const target = finite(settings.rtpTarget) && settings.rtpTarget > 0 ? settings.rtpTarget : 95;
    const rows = recoveryRows(risk, historical, profile, target);
    const bar = (label, pct, goal) => finite(pct) ? `<div class="insight-rtp-bar">
      <span>${label} · <b>${pct}%</b></span><progress max="100" value="${cap(pct)}"></progress>
      ${finite(goal) ? `<small>${goal > 0 ? `离队内跟踪目标 ${target}% 差 ${goal} 个百分点` : `已达队内跟踪目标 ${target}%`}</small>` : ""}
      </div>` : "";
    return `<section class="insight-panel"><h3>伤后复出进度</h3>
      <div class="insight-rtp-controls">
        <label>患侧 <select data-rtp="side" ${offline ? "disabled" : ""}><option value="">选择侧别</option>
          <option value="left" ${profile.side === "left" ? "selected" : ""}>左侧</option>
          <option value="right" ${profile.side === "right" ? "selected" : ""}>右侧</option></select></label>
        <label>伤前同协议场次 <select data-rtp="baseline" ${offline ? "disabled" : ""}><option value="">选择伤前记录</option>
          ${historical.map(row => `<option value="${Number(row.id)}" ${profile.baseline === String(row.id) ? "selected" : ""}>${escape(row.date)} · #${Number(row.id)}</option>`).join("")}
        </select></label>
      </div>
      ${rows.map(row => row.lsi != null || row.baseline != null ? `<div class="insight-rtp-row"><b>${escape(row.label)}</b>
      ${bar("患侧 / 健侧", row.lsi)}${bar("患侧 / 伤前", row.baseline, row.gap)}</div>` : "").join("")}
      <small class="rtp-boundary-note">只显示有效的同项对照。本进度仅作训练恢复辅助参考，不构成复出医学许可（RTP Clearance），最终复出决策须由队医/临床康复团队结合症状、临床体征与专项功能评估确定。</small>
    </section>`;
  }

  function waveformSVG(series, mark) {
    const pts = (series?.t_ms || []).map((t, i) => [t, series.fz_l_bw?.[i], series.fz_r_bw?.[i]])
      .filter(row => row.every(finite));
    if (pts.length < 2 || pts[0][0] >= pts.at(-1)[0]) return "";
    const min = pts[0][0], max = pts.at(-1)[0];
    const x = t => 60 + 650 * (t - min) / (max - min);
    const peak = pts.reduce((p, [, l, r]) => Math.max(p, l, r), 1);
    const y = value => 194 - 142 * Math.max(0, value) / peak;
    const poly = i => pts.map(row => `${x(row[0]).toFixed(1)},${y(row[i]).toFixed(1)}`).join(" ");
    const label = mark?.label || (mark ? `落地 200 毫秒内 · ${mark.pct > 0 ? "左板" : "右板"}峰值较高，左右差 ${Math.abs(mark.pct)}%` : "");
    const data = mark && [mark.start, mark.end, mark.peak_ms, mark.pct].every(finite);
    const annotationX = data ? Math.min(675, Math.max(70, x(mark.peak_ms))) : 0;
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 740 234" role="img" aria-label="左右双板实测力时曲线">
      <rect width="740" height="234" rx="8" fill="#fff"/>
      <g font-family="Microsoft YaHei,sans-serif" font-size="13" fill="#23364a">
        <text x="60" y="24">左板</text><path d="M91 20h24" stroke="#1d5ca8" stroke-width="3"/>
        <text x="135" y="24">右板</text><path d="M166 20h24" stroke="#16816f" stroke-width="3"/>
        <text x="14" y="52">体重倍数</text><text x="692" y="218">ms</text>
        <path d="M60 51v143h650" fill="none" stroke="#c1ccda"/>
        ${data ? `<rect x="${x(mark.start)}" y="47" width="${x(mark.end) - x(mark.start)}" height="147" fill="#d5334c" opacity=".17"/>` : ""}
        <polyline points="${poly(1)}" fill="none" stroke="#1d5ca8" stroke-width="2"/>
        <polyline points="${poly(2)}" fill="none" stroke="#16816f" stroke-width="2"/>
        <text x="60" y="217">${Math.round(min)}</text><text x="650" y="217">${Math.round(max)}</text>
        ${data ? `<path d="M${x(mark.peak_ms)} 73 L${annotationX} 32 H251" fill="none" stroke="#a52537"/>
          <text x="253" y="23" fill="#a52537">${escape(label)}</text>` : ""}
      </g></svg>`;
  }

  function curvePanel(record, risk) {
    const landing = risk?.landing;
    const limit = cutoffs({ lane: "制动与落地", label: "落地峰值" }, settings).regular;
    const candidate = (risk?.sides || []).filter(row => risk.phase_windows?.[row.phase] &&
      Math.abs(row.pct) > cutoffs(row, settings).regular).sort((a, b) => Math.abs(b.pct) - Math.abs(a.pct))[0];
    const highlightLanding = landing && Math.abs(landing.pct) > limit;
    const mark = highlightLanding ? landing : candidate ? {
      ...risk.phase_windows[candidate.phase], pct: candidate.pct,
      label: `${candidate.label}左右差 ${Math.abs(candidate.pct)}%，${candidate.pct > 0 ? "左板" : "右板"}出力较高`,
    } : null;
    const svg = risk?.has_wave ? waveformSVG(record.waveforms?.current?.series, mark) : "";
    return svg ? `<section class="insight-panel"><div class="insight-header"><h3>左右双板力时曲线</h3>
      <button class="btn" type="button" data-radar-curve>导出曲线 SVG</button></div>${svg}
       ${highlightLanding ? "<small>红框为落地后 200 毫秒。两侧按曲线采样峰值比较。</small>"
        : mark ? "<small>红框标出该阶段两板差值最大的采样点附近 200 毫秒。</small>" : ""}</section>` : "";
  }

  function evidenceList(rows, all) {
    return rows.map(row => `<div class="insight-reading">
      <div><b>${escape(row.evidence)}</b> <small>${escape([row.grade, row.limit].filter(Boolean).join(" · "))}</small></div>
      <p>${escape(guidance.interpretation(row, all))}</p>
    </div>`).join("");
  }

  function injuryPanel(risk, analysis) {
    const {rows, concerns} = analysis;
    if (!rows.length) return "";
    const caution = rows.filter(r => r.caution);
    const other = rows.filter(r => !r.caution);
    const show = caution.length ? caution : other.slice(0, 2);
    const rest = caution.length ? other : other.slice(2);
    const link = (url, title) => `<a target="_blank" rel="noopener noreferrer" href="${escape(url)}">${escape(title)}</a>`;
    const topics = concerns.map(({item: [name, ask, action, url], reason, triggers}, i) =>
      `<article class="insight-injury">
        <div class="insight-header"><h4>${i + 1}. ${escape(name)}</h4>${link(url, "症状依据 ↗")}</div>
        <small>${escape(triggers.map(t => t.evidence).join(" · "))}</small>
        <p><b>为什么查</b>${escape(reason)}</p>
        <p><b>问队员</b>${escape(ask)}</p><p><b>有症状时</b>${escape(action)}</p>
      </article>`).join("");
    return `<section class="insight-panel" data-injury-screen>
      <div class="insight-header"><h3>伤病风险排查</h3><span class="insight-badge">${rows.length} 条本场记录与计算结果</span></div>
      ${risk.qc?.mass_drift ? "<p>同日体重信号波动，先核对静站和归零。以下只供现场询问。</p>" : ""}
      ${evidenceList(show, rows)}
      ${topics ? `<h4>逐项询问 · ${concerns.length} 个伤病方向</h4>
        <p>下列名称用于核对相关动作中的症状。力台无法给出个人受伤概率，也不能确定哪侧有伤。</p>
        <div class="insight-injuries">${topics}</div>` : `<h4>按测试动作询问症状</h4>
        <p>本场没有指向特定伤病的力学警示。下面按动作列出可询问的问题，不代表队员患病或风险升高。</p>
        <div class="insight-injuries">${analysis.prompts.map(([name, ask, action, url]) =>
          `<article class="insight-injury"><div class="insight-header"><h4>${escape(name)}</h4>${link(url, "症状依据 ↗")}</div>
          <p><b>问队员</b>${escape(ask)}</p><p><b>有症状时</b>${escape(action)}</p></article>`).join("")}</div>`}
      ${rest.length ? `<details class="insight-more"><summary>展开其余 ${rest.length} 项实测解读</summary>${evidenceList(rest, rows)}</details>` : ""}
      <details class="insight-more"><summary>指标定义与判断依据</summary>
        <p>动作与指标名称参考 VALD ForceDecks。分组、观察线和减量幅度来自工作台或队内设置。单次数据用于调整训练，连续同协议记录才用于判断个人变化。侧差大不等于高值侧受伤。</p>
        <p>站稳用时超过 1150 毫秒、制动左右差超过 9% 即提示观察。动作定义参考设备说明，训练保护线和分组区间为工作台项目参考线（待本队校准）。</p>
        <div class="insight-links">${Object.values(guidance.sources).map(([title, url]) => link(url, title)).join("")}</div>
      </details></section>`;
  }

  function earlierScreen(risk, tier) {
    const past = risk.prior_mechanics;
    if (!past) return "";
    const previous = guidance.analyze(past, tier, settings);
    const caution = previous.rows.filter(r => r.caution);
    const observations = caution.length ? caution : previous.rows.slice(0, 2);
    return `<section class="insight-panel insight-earlier">
      <h3>上次力台记录 · ${escape(past.date)}</h3>
      <small>下列数据只供回看，不计入本场灯色和课表。训练前询问上次的表现是否仍存在。</small>
      ${evidenceList(observations, previous.rows)}
      ${previous.concerns.map(({item: [name, ask]}) => `<p><b>${escape(name)}</b>　${escape(ask)}</p>`).join("")}
    </section>`;
  }

  function planPanel(record, analysis, status) {
    const {rows, cards} = analysis;
    if (!rows.length) return "";
    const focus = profiles[record.athlete.id]?.focus;
    const chosen = cards.find(c => c.domain === focus)?.lead;
    const fatigue = status.light === "amber" && status.evidence === status.trendNote;
    const first = rows.find(r => r.caution) || (fatigue && rows.find(r => r.key === "rsi_mod")) || chosen || rows[0];
    const plan = guidance.tracks[first.track];
    const hold = status.light === "red" || status.light === "unknown";
    const early = rows.find(r => r.first)?.first;
    let drill = plan.drill, cueing = plan.cueing;
    if (first.key === "dl_rel") {
      drill = "持轻哑铃做髋铰链，2 组 × 6 次，下放 3 秒，组间休息 90 秒，每组保留约 3 次余力。";
      cueing = "臀部向后移，重物贴腿，脊柱保持自然位置。背部开始弓起就减重或缩小幅度。";
    }
    if (first.key === "seated_ankle_iso") {
      drill = "坐姿双脚提踵，膝盖保持约直角，顶端停 1 秒，慢放 3 秒。做 2 组 × 6 次，组间休息 60 秒。";
    }
    const avoid = [...new Set(rows.filter(r => r.caution).map(r => guidance.tracks[r.track].avoid))];
    const reason = guidance.interpretation(first, rows);
    const sideCue = first.higher && first.gap
      ? first.unit === "ms" ? "先看" + first.higher + "脚接地时的缓冲。" :
        first.track === "landing" ? "留意" + first.higher + "侧承重和对侧是否提前卸力。" :
        "先看" + (first.higher === "左" ? "右" : "左") + "侧控制，再比较对侧。" : "";
    cueing = sideCue + cueing;
    if (fatigue && !first.caution) {
      drill = "把原定爆发练习总量下调 20%–30%。改做徒手半蹲起身，2 组 × 4 次，组间休息 90 秒，脚掌不离地。";
      cueing = "保持相同下蹲深度。若需要更深下蹲、更长时间才能蹬起，结束本组。";
    }
    const title = hold ? "先撤下肢高负荷" : fatigue && !first.caution ? "减少总量，保留动作节奏" : plan.cue;
    const note = hold ? "今天不做下肢冲击或大重量练习。若有新伤、肿痛或失稳，停训交队医评估，不做试跳。" :
      "以下为无痛、热身动作稳定时的示例，用来替换原课表的一部分。只执行一个主练项。";
    const lines = hold ? [
      ["本课替代", "无不适时，改做坐姿上肢传接球或上肢技术练习，2 组 × 5 次，组间休息 60 秒。全程不蹬腿，不追速度。"],
      ["针对本场", (avoid.length ? avoid.join("。") : plan.avoid) + "。" + sideCue],
      ["现场记录", "询问疼痛与既往伤病，记录哪一侧、哪个动作最先出现不适。若有症状，暂停训练并交队医。"],
      ["重新评估", "先核对设备和动作。无症状且获准训练后，同协议复查 " + (first.label || first.evidence) + "。限制解除前不安排跳深、全速跑或大重量下肢练习。"],
    ] : [
      ["课表调整", (avoid.length ? avoid.join("。") : plan.avoid) + "。"],
      ["主练示例", drill],
      ["教练盯点", cueing],
      ["复测与进阶", plan.check + (early ? "恢复连跳时，在第 " + early + " 跳出现变化前收组，动作先变就提前停。" : "")],
    ];
    return `<section class="insight-panel insight-training">
      <div class="insight-header"><h3>本课怎么练 · ${escape(title)}</h3><span class="insight-badge">${hold || first.caution ? "优先控制负荷" : chosen ? "按教练选择" : "按本场表现"}</span></div>
      <p class="insight-lead">${escape(first.evidence)}${first.grade ? " · " + escape(first.grade) : ""}</p>
      <p>${escape(reason)}</p><p class="insight-note">${escape(note)}</p>
      <dl class="insight-steps">${lines.map(([label, value]) => `<div><dt>${label}</dt><dd>${escape(value)}</dd></div>`).join("")}</dl>
      <small>出现疼痛、肿胀、打软腿或不能正常负重，立即停训并就医。伤后训练按队医安排执行。</small>
      ${status.light === "red" && first.caution && !record.risk_radar?.qc?.mass_drift ?
        `<details class="insight-more"><summary>解除限制后的训练思路 · ${escape(plan.title)}</summary>
          <p>本课不执行。复测解除限制且队医同意后，教练可按下列示例安排恢复训练。</p>
          <p>${escape(drill)}</p><p>${escape(cueing)}</p><p>${escape(plan.check)}</p>
        </details>` : ""}
    </section>`;
  }

  function priorityPanel(record, analysis, status) {
    const {cards, rows} = analysis;
    if (!cards.length) return "";
    const selected = profiles[record.athlete.id]?.focus;
    return `<section class="insight-panel"><h3>本周期主攻方向</h3>
      <small>只列本场有依据的方向。勾选一项更新主练示例，伤病和负荷限制优先。</small>
      <div class="insight-priorities">${cards.map(({domain, lead, group, title, cue, check}) => {
        const extras = group.slice(1).filter(r => r.gap);
        const maintain = lead.gap ? "优先改善" : lead.grade ? "保持" : "动作观察";
        const instruction = status.light === "red" || status.light === "unknown" ? "解除负荷限制后再安排。" + check :
          lead.gap ? cue + "。" + check : check;
        return `<div class="insight-priority" data-shortcoming="${lead.gap}">
          <div><b>${escape(title)} · ${maintain}</b>
            <p>${escape([lead.evidence, lead.grade].filter(Boolean).join(" · "))}</p>
            <p>${escape(instruction)}</p>
            ${extras.length ? `<details><summary>同方向另有 ${extras.length} 项</summary>${evidenceList(extras, rows)}</details>` : ""}
          </div>
          <label><input type="checkbox" data-cycle-focus="${domain}" ${selected === domain ? "checked" : ""}
            ${offline ? "disabled" : ""}>设为本周期主攻方向</label>
        </div>`;
      }).join("")}</div></section>`;
  }

  function teamRows(roster, tier, config, focusById) {
    const order = { red: 0, amber: 1, unknown: 2, observed: 3, green: 4 };
    return (roster || []).map(row => {
      const analysis = guidance.analyze(row.risk_radar, tier, config);
      const risk = statusFor(row.risk_radar, config, analysis);
      const selected = focusById[row.athlete.id]?.focus;
      if (analysis.rows.length) {
        const primary = analysis.cards.find(c => c.domain === selected) || analysis.cards.find(c => c.lead.caution) || analysis.cards.find(c => c.lead.gap);
        const alert = analysis.rows.find(r => r.caution);
        const lead = alert || primary?.lead || analysis.rows[0];
        const action = risk.light === "observed" ? guidance.tracks[lead.track].cue :
          risk.light === "amber" && alert ? "减量 · " + guidance.tracks[alert.track].title : matrixLevers[risk.light];
        return { id: row.athlete.id, name: row.athlete.name, date: row.test_date, light: risk.light,
          evidence: risk.evidence || risk.headline, focus: primary?.title || "维持已测项", action };
      }
      const tags = row.coach_tags?.[tier] || {};
      const keys = Array.isArray(tags.keys) ? tags.keys : [];
      const asym = row.risk_radar?.sides?.some(m => Math.abs(m.pct) > cutoffs(m, config)[tier]);
      const byMetric = (name, value) => config[name] != null && finite(value) && value < config[name];
      const derived = row.key_metrics || {};
      const focus = focusById[row.athlete.id]?.focus
        || domains.find(([key]) => keys.includes(key) || key === "asymmetry" && asym ||
          tier === "elite" && (key === "strength" && !derived.imtp_is_proxy && byMetric("imtpElite", derived.imtp_rel) ||
            key === "elasticity" && byMetric("reboundElite", derived.dj30_rsi_ft)))?.[0];
      const dominant = domains.find(([key]) => key === focus)?.[1] || "—";
      const evidence = risk.light === "unknown" || risk.evidence === risk.trendNote
        ? risk.headline : risk.evidence || risk.headline;
      return { id: row.athlete.id, name: row.athlete.name, date: row.test_date,
        light: risk.light, evidence, focus: dominant, action: risk.override ? "核对体重后复测" : matrixLevers[risk.light] };
    }).sort((a, b) => order[a.light] - order[b.light] || a.name.localeCompare(b.name, "zh-CN"));
  }

  const reviewHeadings = ["谁 · 哪次 · 哪个动作", "为什么复核", "依据与曲线", "现在做什么", "处理后留痕"];

  function reviewChecklistPanel(checklist, isOffline = offline, tier = "regular") {
    const items = Array.isArray(checklist?.items) ? checklist.items : [];
    const isResolved = it => it.resolution?.status === "resolved";
    const pendingCount = Number(checklist?.pending_count ?? items.filter(it => !isResolved(it)).length);
    const resolvedCount = Number(checklist?.resolved_count ?? items.filter(isResolved).length);
    if (!items.length) {
      return `<p class="review-empty">当前全队最近实测无待复核试次或缺项冲突。有效、达标队员可直接点击上方全队看板进入详情。</p>`;
    }
    const rowsHtml = items.map(item => {
      const tgt = item.target || {};
      const aid = tgt.athlete_id || item.athlete_id || "";
      const aname = tgt.athlete_name || item.athlete_name || aid;
      const sid = Number(tgt.session_id ?? item.session_id ?? 0);
      const tdate = tgt.test_date || item.test_date || "—";
      const mvLabel = tgt.movement_label || tgt.movement || item.movement || "测试项";
      const sideLabel = tgt.side || item.side || "双侧/未分侧";
      const trialList = Array.isArray(tgt.trial_indices) ? tgt.trial_indices : (item.trial_numbers || []);
      const trialsTxt = trialList.length ? `试次 #${trialList.join(", #")}` : "汇总记录";
      const origStatus = tgt.original_status || item.raw_adoption_status || "汇总记录";
      const prioCls = item.review_priority === "high" ? "is-high" : "is-medium";
      const prioTxt = item.review_priority_label || (item.review_priority === "high" ? "优先现场核对" : "常规动作/方法核对");
      const actionCat = item.action_category || (item.review_priority === "high" ? "confirm_data" : "observe_change");
      const actionCatLabel = item.action_category_label || ({
        confirm_data: "确认数据",
        retest_trial: "复测试次",
        observe_change: "观察变化",
      }[actionCat] || "观察变化");
      const statusLabel = item.review_required_status || "需要复核";
      const tierTxt = typeof item.ability_tier === "object" && item.ability_tier !== null
        ? (item.ability_tier[tier] || item.ability_tier.regular || "待评估")
        : (item.ability_tier_label || "待评估");

      const reasonsArr = Array.isArray(item.why_review?.reasons)
        ? item.why_review.reasons
        : (Array.isArray(item.why_review) ? item.why_review : []);
      const reasonsHtml = reasonsArr.map(r => {
        const txt = r.text || r.summary || "";
        const tTag = r.trial_index != null ? `（试次 #${Number(r.trial_index)}）` : "";
        return `<li>${escape(txt)}${escape(tTag)}</li>`;
      }).join("");
      const sepExp = item.separated_explanations || null;
      const sepHtml = sepExp
        ? `<div class="review-causes-split">
             ${sepExp.hardware_or_qc ? `<small><b>硬件/质控原因：</b>${escape(sepExp.hardware_or_qc)}</small>` : ""}
             ${sepExp.possible_training ? `<small><b>可能训练原因：</b>${escape(sepExp.possible_training)}</small>` : ""}
           </div>`
        : "";

      const ev = item.evidence || {};
      const unitSuffix = ev.unit ? ` ${ev.unit}` : "";
      const rawLine = ev.original_score != null ? `原始成绩：${ev.original_score}${unitSuffix}` : "";
      const recLine = ev.recomputed_value != null ? `本地复算：${ev.recomputed_value}${unitSuffix}` : "";
      const wfWin = Array.isArray(ev.waveform_window_ms) && ev.waveform_window_ms.length === 2
        ? `波形窗 ${ev.waveform_window_ms[0]}–${ev.waveform_window_ms[1]} ms`
        : "";
      const metaLine = [ev.unit ? `单位 ${ev.unit}` : "", ev.method ? `方法 ${ev.method}` : "", ev.source ? `来源 ${ev.source}` : "", wfWin].filter(Boolean).join(" · ");
      const hasWave = Boolean(ev.has_waveform_curve || ev.waveform_jump_available);
      const waveJumpBtn = hasWave
        ? `<button type="button" class="btn btn-sm" data-review-wave="${escape(aid)}" data-review-session="${sid}">跳转双板曲线</button>`
        : "";
      const actionsArr = Array.isArray(item.what_to_do)
        ? item.what_to_do
        : String(item.action_now || "").split("；").map(s => s.trim()).filter(Boolean);
      const actionsHtml = actionsArr.map(act => `<li>${escape(act)}</li>`).join("");

      const res = item.resolution && item.resolution.status === "resolved" ? item.resolution : null;
      const traceSummary = res
        ? `<div class="review-trace-box is-resolved">
             <strong>${escape(res.action_taken || "已记录处理")}</strong>
             <span>处理人：${escape(res.reviewer || "现场教练")} · ${escape(String(res.resolved_at || "").replace("T", " "))}</span>
             ${res.reason ? `<span>理由：${escape(res.reason)}</span>` : ""}
             <span>${res.retested ? "已安排补测" : "未补测"}${res.linked_trial_index != null ? ` · 关联新试次 #${Number(res.linked_trial_index)}` : ""}</span>
             <small>原始记录已保留，未被静默改写</small>
           </div>`
        : `<div class="review-trace-box"><span>待现场确认（原始记录保留不变）</span></div>`;
      const curAction = res?.action_taken || "确认保留原分";
      const formHtml = isOffline
        ? `<small class="review-readonly-note">只读副本仅供核对，处理留痕请回本机工作台操作。</small>`
        : `<form class="review-resolve-form" data-review-form data-athlete-id="${escape(aid)}" data-session-id="${sid}" data-item-key="${escape(item.item_key)}">
             <select name="action_taken" aria-label="复核处理决定">
               <option value="确认保留原分" ${curAction === "确认保留原分" ? "selected" : ""}>确认保留原分</option>
               <option value="按原协议补测" ${curAction === "按原协议补测" ? "selected" : ""}>按原协议补测</option>
               <option value="核对站位或归零后复测" ${curAction === "核对站位或归零后复测" ? "selected" : ""}>核对站位或归零后复测</option>
               <option value="已补齐测法或性别资料" ${curAction === "已补齐测法或性别资料" ? "selected" : ""}>已补齐测法或性别资料</option>
             </select>
             <input type="text" name="reviewer" placeholder="处理人（如主教练）" value="${escape(res?.reviewer || "")}" aria-label="处理人">
             <input type="text" name="reason" placeholder="处理理由或现场观察" value="${escape(res?.reason || "")}" aria-label="处理理由">
             <div class="review-form-inline">
               <label><input type="checkbox" name="retested" ${res?.retested ? "checked" : ""}> 已补测</label>
               <input type="number" min="1" step="1" name="linked_trial_index" placeholder="新试次号（选填）" value="${res?.linked_trial_index != null ? Number(res.linked_trial_index) : ""}" aria-label="关联新试次号">
               <button type="submit" class="btn btn-sm">${res ? "更新留痕" : "记录处理"}</button>
             </div>
           </form>`;
      return `<tr data-review-priority="${escape(item.review_priority)}" data-resolved="${Boolean(res)}">
        <th scope="row" class="review-col-who">
          <button type="button" data-team-athlete="${escape(aid)}" data-team-session="${sid}">${escape(aname)}</button>
          <small>${escape(tdate)}${sid ? ` · 场次 #${sid}` : ""}</small>
          <div class="review-tags">
            <span class="review-chip is-action-cat" data-action-category="${escape(actionCat)}">${escape(actionCatLabel)}</span>
            <span class="review-chip">${escape(statusLabel)}</span>
            <span class="review-chip">${escape(mvLabel)} · ${escape(sideLabel)}</span>
            <span class="review-chip">${escape(trialsTxt)} · ${escape(origStatus)}</span>
            <span class="review-chip ${prioCls}">${escape(prioTxt)}</span>
            <span class="review-chip is-tier">能力档：${escape(tierTxt)}</span>
          </div>
        </th>
        <td class="review-col-why"><ul class="review-list">${reasonsHtml}</ul>${sepHtml}</td>
        <td class="review-col-evidence">
          ${rawLine ? `<p>${escape(rawLine)}</p>` : ""}
          ${recLine ? `<p>${escape(recLine)}</p>` : ""}
          ${metaLine ? `<small>${escape(metaLine)}</small>` : ""}
          <small class="review-wave-note">${escape(ev.curve_note || ev.waveform_note || "无原始力曲线，仅可核对汇总成绩与试次索引")}</small>
          ${waveJumpBtn}
        </td>
        <td class="review-col-todo"><ol class="review-list">${actionsHtml}</ol></td>
        <td class="review-col-trace">${traceSummary}${formHtml}</td>
      </tr>`;
    }).join("");

    return `<details class="review-checklist-details" ${pendingCount > 0 ? "open" : ""}>
      <summary class="review-checklist-summary">
        <span>待复核 <b>${pendingCount}</b> 项 · 已留痕 <b>${resolvedCount}</b> 项（共 ${items.length} 项，按人+动作合并原因）</span>
        <small>队内复核优先级与运动员能力等级分开统计</small>
      </summary>
      <div class="table-wrap review-table-wrap" tabindex="0" role="region" aria-labelledby="review-checklist-heading">
        <table class="data-table review-table">
          <thead><tr>${reviewHeadings.map(h => `<th scope="col">${h}</th>`).join("")}</tr></thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    </details>`;
  }

  const headings = ["姓名", "状态灯", "风险点", "第一短板", "负荷建议"];
  function teamTable(rows) {
    return `<div class="table-wrap"><table class="data-table insight-table">
      <thead><tr>${headings.map(label => `<th scope="col">${label}</th>`).join("")}</tr></thead>
      <tbody>${rows.map(row => `<tr><th scope="row"><button type="button" data-team-athlete="${escape(row.id)}">${escape(row.name)}</button><small>${escape(row.date)}</small></th>
        <td><span data-light="${row.light}" class="insight-light">${labels[row.light]}</span></td>
        <td>${escape(row.evidence)}</td><td>${escape(row.focus)}</td><td>${escape(row.action)}</td></tr>`).join("")}</tbody>
      </table></div><small>按最近一次实测排序。历史场次的建议供回看。</small>`;
  }

  function matrixSVG(rows, tier) {
    const width = 1200, line = 30, y0 = 104, height = y0 + rows.length * line + 32;
    const pos = [30, 230, 342, 805, 978], maxChars = [15, 6, 32, 12, 15];
    const shorten = (value, limit) => {
      const chars = Array.from(String(value));
      return chars.length > limit ? chars.slice(0, limit - 1).join("") + "…" : chars.join("");
    };
    return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">
      <rect width="${width}" height="${height}" fill="#fff"/>
      <g font-family="Microsoft YaHei, Noto Sans CJK SC,sans-serif" fill="#15283b">
        <text x="30" y="38" font-size="25" font-weight="700">全队训练单页看板</text>
        <text x="30" y="61" font-size="13">按各队员最近一次实测 · ${tier === "elite" ? "精英组" : "普通组"} · ${rows.length} 人</text>
        <rect x="18" y="74" width="1164" height="30" rx="5" fill="#e7eff8"/>
        ${headings.map((label, i) => `<text x="${pos[i]}" y="94" font-size="15" font-weight="700">${label}</text>`).join("")}
        ${rows.map((row, index) => `<g transform="translate(0 ${y0 + index * line})">
          <rect x="18" width="1164" height="${line}" fill="${index % 2 ? "#f2f5f8" : "#fff"}"/>
          ${[row.name, labels[row.light], row.evidence, row.focus, row.action].map((value, i) =>
            `<text x="${pos[i]}" y="20" font-size="14" fill="${i === 1 ? colors[row.light] : "#15283b"}">${escape(shorten(value, maxChars[i]))}</text>`).join("")}
        </g>`).join("")}
        <text x="30" y="${height - 11}" font-size="12" fill="#516271">历史场次供回看 · 负荷建议由教练结合当天热身和身体状态确认</text>
      </g></svg>`;
  }

  function download(blob, name) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  async function exportTeam(format, state) {
    const rows = teamRows(state.squad?.roster, state.coachTier, settings, profiles);
    if (!rows.length) return;
    const svg = matrixSVG(rows, state.coachTier);
    const name = "全队训练单页看板-" + today();
    if (format === "print") {
      $("radar-print-sheet").innerHTML = svg;
      document.body.classList.add("radar-print");
      try { window.print(); }
      finally { document.body.classList.remove("radar-print"); }
      return;
    }
    const vector = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
    if (format === "svg") return download(vector, name + ".svg");
    const url = URL.createObjectURL(vector);
    try {
      const img = new Image();
      img.src = url;
      await img.decode();
      const canvas = document.createElement("canvas");
      const scale = Math.min(2, 8192 / img.height);
      canvas.width = Math.round(img.width * scale);
      canvas.height = Math.round(img.height * scale);
      canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
      if (!blob) throw new Error("PNG");
      download(blob, name + ".png");
    } finally { URL.revokeObjectURL(url); }
  }

  function render(state) {
    const record = state.analysis;
    if (!record) return;
    const risk = record.risk_radar || {};
    const analysis = guidance.analyze(risk, state.coachTier, settings);
    const status = statusFor(risk, settings, analysis);
    if (!risk.measures) {
      const container = state.role === "radar" ? "radar-overview" : "advisor-overview";
      $(container).innerHTML = '<section class="insight-panel">当前窗口连接的是旧版服务。请从桌面重新打开工作台，使用新版实测解读。</section>';
      return;
    }
    if (state.role === "radar") {
      $("radar-overview").innerHTML = head(record, risk, true, analysis);
      $("radar-injuries").innerHTML = injuryPanel(risk, analysis) + earlierScreen(risk, state.coachTier);
      $("radar-rebound").innerHTML = reboundCards(risk.rebound);
      $("radar-sides").innerHTML = sidePanel(risk.sides);
      $("radar-rtp").innerHTML = recoveryPanel(record, risk);
      $("radar-wave").innerHTML = curvePanel(record, risk);
    } else if (state.role === "advisor") {
      $("advisor-overview").innerHTML = head(record, risk, false, analysis);
      $("advisor-plan").innerHTML = planPanel(record, analysis, status);
      $("advisor-priorities").innerHTML = priorityPanel(record, analysis, status);
      $("advisor-team").innerHTML = teamTable(teamRows(state.squad?.roster, state.coachTier, settings, profiles));
      const checklist = state.squad?.review_checklist || { items: Array.isArray(record.review_checklist) ? record.review_checklist : (record.review_checklist?.items || []) };
      if ($("advisor-review-checklist")) {
        $("advisor-review-checklist").innerHTML = reviewChecklistPanel(checklist, offline || state.meta?.readonly, state.coachTier);
      }
      if ($("review-checklist-badge")) {
        const pCnt = Number(checklist.pending_count ?? (checklist.items || []).filter(i => i.resolution?.status !== "resolved").length);
        $("review-checklist-badge").textContent = pCnt > 0 ? `待复核 ${pCnt} 项` : "当前无待复核项";
      }
    }
  }

  function bind(state, deps) {
    settings = deps.offline ? {} : sanitizeSettings(readStorage(settingsKey));
    profiles = Object.assign(Object.create(null), deps.offline ? {} : readStorage(profilesKey));
    showToast = deps.showToast;
    apiClient = deps.api || (typeof window !== "undefined" ? window.WorkbenchAPI : null);
    refreshSquadFn = deps.refreshSquad || null;
    loadAthleteFn = deps.loadAthlete || null;
    offline = Boolean(deps.offline);
    const form = $("advisor-settings-form");
    $("advisor-settings").hidden = offline;
    for (const [key, val] of Object.entries(settings)) {
      const input = form.elements.namedItem(key);
      if (input && finite(val)) input.value = val;
    }
    form.addEventListener("submit", event => {
      event.preventDefault();
      if (offline || !form.reportValidity()) return;
      const next = {};
      for (const [key, val] of new FormData(form)) if (val !== "") next[key] = Number(val);
      if (next.asymRegular != null && next.asymElite != null && next.asymElite > next.asymRegular) {
        showToast("精英组的左右差上限应小于或等于普通组。", true);
        return;
      }
      settings = next;
      if (persist(settingsKey, next)) showToast("已保存本机队内参考线。");
      render(state);
    });
    $("view-radar").addEventListener("change", event => {
      const key = event.target.dataset.rtp;
      if (offline || !state.analysis || !["side", "baseline"].includes(key)) return;
      const id = state.analysis.athlete.id;
      profiles[id] = { ...profiles[id], [key]: event.target.value };
      persist(profilesKey, profiles);
      render(state);
    });
    $("view-advisor").addEventListener("change", event => {
      const key = event.target.dataset.cycleFocus;
      if (offline || !state.analysis || !domains.some(([domain]) => domain === key)) return;
      const id = state.analysis.athlete.id;
      profiles[id] = { ...profiles[id], focus: event.target.checked ? key : "" };
      persist(profilesKey, profiles);
      render(state);
    });
    $("view-radar").addEventListener("click", event => {
      if (!event.target.closest("[data-radar-curve]")) return;
      const svg = $("radar-wave").querySelector("svg");
      if (svg) download(new Blob([svg.outerHTML], { type: "image/svg+xml" }), "左右双板力时曲线.svg");
    });
    $("view-advisor").addEventListener("click", event => {
      const button = event.target.closest("[data-team-export]");
      if (button) exportTeam(button.dataset.teamExport, state).catch(() => showToast("导出失败，请重试或存为 PDF。", true));
      const waveBtn = event.target.closest("[data-review-wave]");
      if (waveBtn) {
        const aid = waveBtn.dataset.reviewWave;
        const sid = Number(waveBtn.dataset.reviewSession) || null;
        state.coachFilter = "all";
        $("coach-search").value = "";
        Promise.resolve(deps.loadAthlete(aid, sid)).then(() => {
          $("btn-role-radar")?.click();
        });
        return;
      }
      const athlete = event.target.closest("[data-team-athlete]");
      if (athlete) {
        state.coachFilter = "all";
        $("coach-search").value = "";
        const sid = Number(athlete.dataset.teamSession) || null;
        deps.loadAthlete(athlete.dataset.teamAthlete, sid);
      }
    });
    $("view-advisor").addEventListener("submit", async event => {
      const reviewForm = event.target.closest("[data-review-form]");
      if (!reviewForm) return;
      event.preventDefault();
      if (offline || !apiClient?.resolveReviewItem) {
        showToast?.("只读模式下不能写入复核记录。", true);
        return;
      }
      const fd = new FormData(reviewForm);
      const sessionId = Number(reviewForm.dataset.sessionId || 0);
      const athleteId = reviewForm.dataset.athleteId || "";
      const itemKey = reviewForm.dataset.itemKey || "";
      if (!sessionId || !itemKey) {
        showToast?.("缺少场次编号，无法保存复核留痕。", true);
        return;
      }
      const submitBtn = reviewForm.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      try {
        const rawLinked = String(fd.get("linked_trial_index") || "").trim();
        const res = await apiClient.resolveReviewItem({
          session_id: sessionId,
          athlete_id: athleteId,
          item_key: itemKey,
          action_taken: String(fd.get("action_taken") || "确认保留原分"),
          reviewer: String(fd.get("reviewer") || "").trim() || "现场教练",
          reason: String(fd.get("reason") || "").trim(),
          retested: fd.get("retested") !== null,
          linked_trial_index: rawLinked ? Number(rawLinked) : null,
        });
        if (!res.ok) {
          showToast?.(res.data?.error || "保存复核处理失败，请检查权限或本机服务。", true);
          return;
        }
        if (refreshSquadFn) await refreshSquadFn();
        if (loadAthleteFn && state.activeAthleteId) await loadAthleteFn(state.activeAthleteId, state.activeSessionId);
        else render(state);
        showToast?.("已记录现场复核处理（原始测试成绩未改写）。");
      } catch {
        showToast?.("网络或本机服务异常，复核留痕未保存。", true);
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });
  }

  const api = { bind, render, statusFor, injuryPanel, planPanel, priorityPanel, recoveryRows, teamRows, reviewChecklistPanel, matrixSVG, waveformSVG };
  if (typeof module === "object" && module.exports) module.exports = api;
  else window.WorkbenchCoachTools = api;
})();

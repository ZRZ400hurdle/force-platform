(function () {
  "use strict";

  const domains = [
    ["asymmetry", "左右出力不均", "先减少高冲击双脚落地，优先练稳定的单侧制动和对称出力。"],
    ["strength", "下肢绝对力量", "将下肢基础力量设为主攻方向，按现场动作质量渐进加量。"],
    ["elasticity", "借力与快速反弹", "把部分慢速力量训练换成低冲击、短触地的反应练习，先稳住落地。"],
  ];
  const labels = { red: "红灯", amber: "黄灯", green: "绿灯", unknown: "基线不足" };
  const colors = { red: "#a52537", amber: "#98600b", green: "#157457", unknown: "#526276" };
  const levers = {
    red: "暂停下肢高负荷，改做技术练习、上肢训练或主动恢复。",
    amber: "若动作稳定且无不适，保留主要动作强度，总量下调 20%–30%，少做跳深和急停。",
    green: "按原计划推进。结合热身和当天反馈，安排原定爆发力或专项速度训练。",
    unknown: "先看热身和当日反馈，维持常规负荷，按同一测法积累基线。",
  };
  const matrixLevers = { red: "暂停下肢高负荷", amber: "酌情保强度、减量 20%–30%", green: "按原计划", unknown: "热身后再定负荷" };
  const settingsKey = "force-platform.coach-settings.v1";
  const profilesKey = "force-platform.coach-cycle.v1";
  const $ = id => document.getElementById(id);
  const escape = value => String(value ?? "").replace(/[&<>"']/g, char =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
  const finite = Number.isFinite;
  const round = value => Math.round(value * 10) / 10;
  const cap = (value, max = 100) => Math.max(0, Math.min(value, max));
  const suffix = unit => unit === "%" || !unit ? unit : " " + unit;
  const readStorage = key => {
    try { return JSON.parse(localStorage.getItem(key)) || {}; } catch { return {}; }
  };
  const today = () => {
    const now = new Date();
    return new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  };
  let settings = {};
  let profiles = Object.create(null);
  let showToast;
  let offline = false;
  function persist(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); return true; }
    catch { showToast?.("浏览器无法保存本机设置，本次打开期间仍可使用。", true); return false; }
  }

  function cutoffs(row, config = {}) {
    const standard = row.lane === "推进" ? [10, 6] : row.label.includes("峰值") && row.label.includes("落地") ? [15, 10] : [10, 8];
    const regular = config.asymRegular ?? standard[0];
    const elite = Math.min(config.asymElite ?? standard[1], regular);
    return { regular, elite };
  }

  function statusFor(radar, config = {}) {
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
    if (largeDrop || severeSide) return { ...common, light: "red", headline: largeDrop ? "跳跃表现明显低于个人基线" : "左右受力差明显", evidence: largeDrop ? trendNote : sideNote };
    if (compensation) return { ...common, light: "amber", headline: "跳高接近基线，可能靠延长发力维持表现", evidence: trendNote };
    if (trendMeasured && (t.rsi_pct <= -8 || t.height_pct <= -5 || t.time_pct >= 10)) {
      return { ...common, light: "amber", headline: "今天的起跳表现偏离个人基线", evidence: trendNote };
    }
    if (over || rebound || risk.safety?.warning) return { ...common, light: "amber",
      headline: over ? "左右受力偏差，热身时复查" : rebound ? "连续反弹后段效率下降" : "落地或侧差值得复查",
      evidence: sideNote || (rebound?.first ? `第 ${rebound.first} 跳起出现触地偏长或刚度下降` : "") };
    return trendMeasured
      ? { ...common, light: "green", headline: "在个人常态范围内", evidence: trendNote }
      : { ...common, light: "unknown", headline: "先观察今天动作，再定负荷",
          evidence: `已找到 ${t.n || 0} 次可比历史。疲劳灯需要至少 4 次同动作、同测法的有效历史及本场起跳数据。` };
  }

  function qcBadge(qc) {
    if (!qc) return '<span class="insight-badge">无逐跳质控记录</span>';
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

  function head(record, risk, showQuality) {
    const original = record.test_date === today();
    const state = statusFor(risk, settings);
    return `<section class="insight-panel insight-hero" data-light="${state.light}">
      <div class="insight-header"><h3>${original ? "今日" : "本场"}神经肌肉状态</h3>${showQuality ? qcBadge(risk?.qc) : ""}</div>
      <div class="insight-verdict"><span class="insight-light">${labels[state.light]}</span><strong>${escape(state.headline)}</strong></div>
      ${state.evidence ? `<p>${escape(state.evidence)}${state.trendNote && state.evidence === state.trendNote ? ` · ${state.n} 场滚动中位基线` : ""}</p>` : ""}
      ${state.trendNote && state.evidence !== state.trendNote && showQuality ? `<small>${escape(state.trendNote)} · ${state.n} 场滚动基线</small>` : ""}
      <div class="insight-action"><b>${original ? "今日" : "本场回看"}负荷建议</b><span>${escape(state.override || levers[state.light])}</span></div>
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
    const target = settings.rtpTarget || 95;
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
      <small>只显示有效的同项对照。进度供队医结合症状、功能与专项表现判断复出。</small>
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

  function evidenceRows(record, domain) {
    const rows = (record.diagnosis?.standards?.tier_benchmarks || []).filter(row => row.domain === domain && finite(row.value));
    return rows.map(row => {
      const custom = row.key === "imtp_rel_measured" ? settings.imtpElite : row.key === "dj30_rsi_ft" ? settings.reboundElite : null;
      const reg = row.meets_regular;
      const elite = finite(custom) && row.polarity === "higher" ? row.value >= Math.max(custom, row.regular_bounds[0]) : row.meets_elite;
      return { ...row, meets_regular: reg, meets_elite: elite };
    });
  }

  function priorityPanel(record, tier) {
    const bundle = record.coach_brief?.tiers?.[tier];
    const selected = profiles[record.athlete.id]?.focus;
    const focusWarning = statusFor(record.risk_radar, settings).light;
    return `<section class="insight-panel"><h3>本周期三项主攻方向</h3><div class="insight-priorities">${domains.map(([key, title, action]) => {
      const dim = bundle?.dimensions.find(d => d.key === key);
      const allMarkers = evidenceRows(record, key);
      const markers = key === "strength" ? allMarkers.filter(row => ["sq_rel", "dl_rel", "pc_rel", "floor_clean_rel", "imtp_rel_measured"].includes(row.key)) : allMarkers;
      const side = key === "asymmetry" ? (record.risk_radar?.sides || []).filter(row => finite(row.pct))
        .sort((a, b) => Math.abs(b.pct) - Math.abs(a.pct))[0] : null;
      const pick = markers.find(row => !row.meets_regular) || markers.find(row => !row.meets_elite) || markers[0];
      const noBarbell = key === "strength" && ["sq_rel", "dl_rel", "pc_rel"].every(k => !finite(record.diagnosis?.derived?.[k]));
      const failedSJ = key === "elasticity" && ["all_pre_dip", "insufficient_quiet"].includes(record.diagnosis?.normalized_input?.sj_qc_status);
      const enough = Boolean(pick || side);
      let marker = side ? `${side.label}左右差 ${Math.abs(side.pct)}% · ${tierLabel(Math.abs(side.pct) <= cutoffs(side, settings).regular, Math.abs(side.pct) <= cutoffs(side, settings).elite)}`
        : pick ? `${pick.plain_label} ${round(pick.value)}${suffix(pick.unit)} · ${tierLabel(pick.meets_regular, pick.meets_elite)}` : "";
      const d = record.diagnosis?.derived || {};
      const powerReserve = evidenceRows(record, "strength").some(row =>
        ["sq_rel", "pc_rel", "imtp_rel_measured"].includes(row.key) && row.meets_elite);
      if (key === "elasticity" && powerReserve && finite(d.eur) && d.eur < 1.1) {
        marker = `力量已有指标达精英线，但借力跳只比静蹲跳高 ${round((d.eur - 1) * 100)}%`;
      }
      const missing = noBarbell && !dim?.measurable ? "杠铃力量待补测 · 暂按无杠铃模式观察"
        : failedSJ ? "静蹲跳质控未通过 · 不计借力比" : !enough ? "该项目待补测" : "";
      const flagged = Boolean(dim?.is_shortcoming || (pick && !(tier === "elite" ? pick.meets_elite : pick.meets_regular)) ||
        (side && Math.abs(side.pct) > cutoffs(side, settings)[tier]));
      const next = flagged && focusWarning === "red" ? "先执行本场高负荷限制，复测后安排周期训练。"
        : flagged ? action : enough ? "保持当前训练方向，同协议复测。" : "补齐同协议实测，再决定是否主攻。";
      return `<div class="insight-priority" data-shortcoming="${flagged}" data-partial="${Boolean(missing)}">
        <div><b>${escape(title)}${flagged ? " · 优先关注" : ""}</b><p>${escape([marker, missing].filter(Boolean).join("。"))}</p><p>${escape(next)}</p></div>
        <label><input type="checkbox" data-cycle-focus="${key}" ${selected === key ? "checked" : ""}
          ${offline || !enough ? "disabled" : ""}>设为本周期主攻方向</label>
      </div>`;
    }).join("")}</div></section>`;
  }

  function teamRows(roster, tier, config, focusById) {
    const order = { red: 0, amber: 1, unknown: 2, green: 3 };
    return (roster || []).map(row => {
      const risk = statusFor(row.risk_radar, config);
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
    if (state.role === "radar") {
      $("radar-overview").innerHTML = head(record, risk, true);
      $("radar-rebound").innerHTML = reboundCards(risk.rebound);
      $("radar-sides").innerHTML = sidePanel(risk.sides);
      $("radar-rtp").innerHTML = recoveryPanel(record, risk);
      $("radar-wave").innerHTML = curvePanel(record, risk);
    } else if (state.role === "advisor") {
      $("advisor-overview").innerHTML = head(record, risk, false);
      $("advisor-priorities").innerHTML = priorityPanel(record, state.coachTier);
      $("advisor-team").innerHTML = teamTable(teamRows(state.squad?.roster, state.coachTier, settings, profiles));
    }
  }

  function bind(state, deps) {
    settings = deps.offline ? {} : readStorage(settingsKey);
    profiles = Object.assign(Object.create(null), deps.offline ? {} : readStorage(profilesKey));
    showToast = deps.showToast;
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
      const athlete = event.target.closest("[data-team-athlete]");
      if (athlete) {
        state.coachFilter = "all";
        $("coach-search").value = "";
        deps.loadAthlete(athlete.dataset.teamAthlete);
      }
    });
  }

  const api = { bind, render, statusFor, recoveryRows, teamRows, matrixSVG, waveformSVG };
  if (typeof module === "object" && module.exports) module.exports = api;
  else window.WorkbenchCoachTools = api;
})();

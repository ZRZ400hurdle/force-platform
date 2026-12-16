/**
 * Force Plate Biomechanics Workbench — Main Application Controller.
 * Orchestrates:
 *   - Coach decisions, visual comparisons and professional analysis
 *   - Live Interactive Parameter Sandbox hitting Black-Box /api/v1/diagnose
 *   - All 6+ Decision-Grade Charts + Normative Bullet Chart + Lab Pro MF-DXA & ODE Charts
 *   - Channel A Manual 11-Metric Entry, Batch CSV Import, and Dirty Data Gate Alerting
 *   - Channel B 1000Hz Dual-Plate Waveform Processing & RB-YMFDXA Live Analysis
 *   - Coach Accept/Reject Override Persistence + Head Coach One-Click Plan Sync
 *   - Commercial Black-Box API Vendor Adapter Sandbox (VALD / Hawkin / Domestic / Dirty)
 */
(function () {
  const API = window.WorkbenchAPI;
  const Charts = window.WorkbenchCharts;

  const state = {
    role: "coach",
    coachTier: "regular",
    coachChoices: {},
    coachFilter: "all",
    coachMetricDomain: null,
    loading: 0,
    simulation: 0,
    activeTab: "charts",
    meta: null,
    squad: null,
    activeAthleteId: "ATH_XIONG",
    activeSessionId: null,
    normOverride: null,
    analysis: null,       // Full response from /api/v1/athletes/<id>/analysis
    liveDiag: null,       // Current diagnosis (either measured or sandbox-overridden)
    livePresc: null,      // Current prescription diff
    sandboxDirty: false,
    sandboxTimer: null,
    waveRequest: 0,
    activeWf: null,       // Active Lab Pro waveform analysis
    ingestMode: "manual", // 'manual' | 'csv'
    batchCsvFilename: "",
    pendingRejectRule: null,
  };

  // Vendor JSON Presets for Black-Box API Negotiation Demo
  const API_PRESETS = {
    vald_net: {
      vendor: "vald_net",
      athlete_id: "DEMO_VALD",
      bw_kg: 82.0,
      sq_1rm: 155,
      dl_1rm: 192,
      pc_1rm: 98,
      imtp_pf_n: 3320,
      imtp_is_net_force: true,
      imtp_250_pct: 74,
      imtp_rfd: 10800,
      cmj_h_cm: 49.0,
      cmj_pf_bw: 3.15,
      cmj_ttt_ms: 790,
      cmj_asym_ecc: 9.2,
      sj_h_cm: 42.8,
      dj30_rsi_ft: 2.32,
      dj30_ct_ms: 185,
      dj45_rsi_ft: 2.02,
      sldj_l_h_cm: 24.5,
      sldj_l_ct_ms: 215,
      sldj_r_h_cm: 21.8,
      sldj_r_ct_ms: 244,
      sdi_10_pct: 19.5,
      tts_30_ms: 1180,
      land_pf_bw: 4.10,
    },
    hawkin_jh: {
      vendor: "hawkin",
      athlete_id: "DEMO_HAWKIN",
      bw_kg: 76.0,
      sq_1rm: 144,
      dl_1rm: 175,
      pc_1rm: 96,
      imtp_pf_bw: 5.05,
      imtp_250_pct: 84,
      imtp_rfd: 13200,
      cmj_h_cm: 52.0,
      cmj_pf_bw: 3.55,
      cmj_ttt_ms: 740,
      sj_h_cm: 45.5,
      dj30_rsi_jh: 2.15,
      dj30_ct_ms: 176,
      dj45_rsi_ft: 2.55,
      sldj_l_h_cm: 27.0,
      sldj_l_ct_ms: 206,
      sldj_r_h_cm: 26.2,
      sldj_r_ct_ms: 211,
      sdi_10_pct: 11.2,
      tts_30_ms: 920,
      land_pf_bw: 3.45,
    },
    l2_field: {
      vendor: "domestic_field",
      athlete_id: "DEMO_L2",
      bw_kg: 75.0,
      sq_1rm: 132,
      dl_1rm: 160,
      pc_1rm: 80,
      cmj_h_cm: 46.5,
      cmj_pf_bw: 3.10,
      cmj_ttt_ms: 785,
      sj_h_cm: 40.8,
      dj30_rsi_ft: 2.22,
      dj30_ct_ms: 194,
      tts_30_ms: 1050,
    },
    l3_season: {
      vendor: "domestic_monitor",
      athlete_id: "ATH_D",
      bw_kg: 80.0,
      cmj_h_cm: 48.2,
      cmj_pf_bw: 3.35,
      cmj_ttt_ms: 825,
    },
    dirty_cheat: {
      vendor: "domestic_raw",
      athlete_id: "DEMO_DIRTY",
      bw_kg: 80.0,
      sq_1rm: 180,
      dl_1rm: 210,
      pc_1rm: 105,
      imtp_pf_n: 2100,
      cmj_h_cm: 46.0,
      cmj_pf_bw: 3.10,
      cmj_ttt_ms: 760,
      sj_h_cm: 50.5,
      sj_pre_dip_pct: 8.4,
      dj30_rsi_ft: 2.20,
      dj30_ct_ms: 185,
      tts_30_ms: 1050,
      tts_stable_end: false,
    },
  };

  const DEFAULT_BATCH_CSV = `athlete_id,athlete_name,sport_position,bw_kg,sq_1rm,dl_1rm,pc_1rm,imtp_pf_bw,imtp_250_pct,imtp_rfd,cmj_h_cm,cmj_pf_bw,cmj_ttt_ms,cmj_asym_ecc,sj_h_cm,dj30_rsi_ft,dj30_ct_ms,dj45_rsi_ft,sldj_l_h_cm,sldj_l_ct_ms,sldj_r_h_cm,sldj_r_ct_ms,sdi_10_pct,tts_30_ms,land_pf_bw,tts_stable_end
ATH_CSV_1,李晨阳·批量L1,basketball_guard,76.5,148,180,96,5.10,83,13100,52.0,3.58,735,4.2,45.8,2.52,174,2.48,27.0,204,25.9,210,11.5,930,3.50,true
ATH_CSV_2,周楷·批量L2缺IMTP,basketball_forward,83.0,142,174,84,,,,47.5,3.22,795,7.5,41.6,2.24,196,,23.5,222,22.0,235,,1060,3.85,true
ATH_CSV_BAD,作弊拦截测试员,basketball_guard,78.0,175,205,98,2.40,70,8800,45.0,3.05,770,5.0,49.8,2.15,188,2.00,22.0,220,21.0,228,14.0,1040,3.80,false`;

  function $(id) {
    return document.getElementById(id);
  }

  async function readTextFile(file) {
    if (typeof file.arrayBuffer !== "function") return file.text();
    const buf = await file.arrayBuffer();
    const bytes = new Uint8Array(buf);
    if (bytes.length >= 2 && bytes[0] === 0xff && bytes[1] === 0xfe) {
      return new TextDecoder("utf-16le").decode(buf);
    }
    if (bytes.length >= 2 && bytes[0] === 0xfe && bytes[1] === 0xff) {
      return new TextDecoder("utf-16be").decode(buf);
    }
    try {
      return new TextDecoder("utf-8", { fatal: true }).decode(buf);
    } catch {
      return new TextDecoder("gb18030").decode(buf);
    }
  }

  function esc(s) {
    return String(s == null ? "-" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  let toastTimer = null;
  function showToast(msg, isError = false) {
    const el = $("toast");
    if (!el) return;
    el.textContent = msg;
    el.className = "toast" + (isError ? " is-error" : "");
    el.style.display = "block";
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.style.display = "none"; }, 3600);
  }

  // =========================================================================
  // Initialization
  // =========================================================================
  async function init() {
    bindEvents();
    if (window.WorkbenchOffline) {
      window.WorkbenchOffline.bind(() => ({
        athlete: state.analysis?.athlete, teamSize: state.squad?.roster.length,
      }), showToast);
    }
    const initialView = new URLSearchParams(location.search).get("view");
    if (initialView === "lab" || initialView === "visual") setRole(initialView);
    const [metaRes, squadRes] = await Promise.all([API.getMeta(), API.getSquad()]).catch(() => []);
    if (!metaRes || !squadRes?.ok) {
      coachMessage("读取失败，请检查本地工作台是否已启动，然后刷新。");
      return;
    }
    if (metaRes.ok) {
      state.meta = metaRes.data;
      $("standards-fields").insertAdjacentHTML("beforeend", Object.entries(state.meta.standard_fields || {}).map(([name, label]) =>
        `<label class="field"><span>${esc(label)}</span><input type="number" step="any" name="${esc(name)}"></label>`).join(""));
      const dt = new Date();
      $("form-manual-ingest").elements.test_date.defaultValue = new Date(dt - dt.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
      prepareEntry();
      renderApiContract();
    }
    if (squadRes.ok) {
      state.squad = squadRes.data;
      renderCoachSquad();
      renderLabRoster();
      if (state.squad.roster.length && !state.squad.roster.some((r) => r.athlete.id === state.activeAthleteId)) {
        state.activeAthleteId = state.squad.roster[0].athlete.id;
      }
    }
    $("api-req-json").value = JSON.stringify(API_PRESETS.vald_net, null, 2);
    if (!state.squad.roster.length) {
      coachMessage("尚无测试记录，请点击右上方的“录入测试”。");
      return;
    }
    await loadAthlete(state.activeAthleteId);
    await refreshOverrideAudit();
  }
  async function refreshSquad() {
    const res = await API.getSquad();
    if (!res.ok) throw new Error("队伍列表更新失败。");
    state.squad = res.data;
    renderCoachSquad();
    renderLabRoster();
  }

  async function loadAthlete(athleteId, sessionId = null) {
    const request = ++state.loading;
    ++state.simulation;
    clearTimeout(state.sandboxTimer);
    if (athleteId !== state.activeAthleteId) {
      state.normOverride = null;
      state.activeSessionId = null;
    }
    if (sessionId !== null) state.activeSessionId = sessionId;
    state.activeAthleteId = athleteId;
    state.analysis = state.liveDiag = state.livePresc = state.activeWf = state.waveDecision = null;
    state.coachMetricDomain = null;
    $("view-lab").dataset.wait = "正在读取测试…";
    $("coach-program").open = false;
    $("btn-export-html").disabled = $("btn-export-latex").disabled = true;
    state.sandboxDirty = false;
    $("coach-sync-receipt").textContent = "";
    coachMessage("正在读取该队员的测试…");
    renderCoachSquad();
    renderLabRoster();
    const res = await (state.activeSessionId != null ? API.getAthleteAnalysis(athleteId, state.normOverride, state.activeSessionId) : API.getAthleteAnalysis(athleteId, state.normOverride)).catch(() => null);
    if (request !== state.loading) return;
    if (!res?.ok || res.data?.athlete?.id !== athleteId) {
      $("view-lab").dataset.wait = "读取失败，重新选择队员后再导出。";
      coachMessage("读取失败，请重新选择队员或刷新页面。");
      showToast("无法读取该队员的测试，请重试。", true);
      return;
    }
    if (!state.normOverride) {
      const row = state.squad?.roster.find(r => r.athlete.id === athleteId);
      if (row && res.data.coach_brief) row.coach_status = res.data.coach_brief.status;
      renderCoachSquad();
    }
    delete $("view-lab").dataset.wait;
    $("btn-export-html").disabled = $("btn-export-latex").disabled = false;
    state.analysis = res.data;
    const sList = (!API.offline && Array.isArray(res.data.sessions_list)) ? res.data.sessions_list : [];
    if ($("coach-session-select")) {
      $("coach-session-select").hidden = sList.length < 2;
      $("coach-session-select").innerHTML = sList.map((s, idx) =>
        `<option value="${esc(s.id)}">${esc(s.test_date)} · ${esc(s.tier)}${idx === sList.length - 1 ? "（最新）" : ""}</option>`
      ).join("");
      $("coach-session-select").value = String(res.data.session_id);
    }
    if ($("btn-delete-session")) {
      $("btn-delete-session").hidden = Boolean(API.offline || !res.data.session_id);
    }
    state.liveDiag = res.data.diagnosis;
    state.livePresc = res.data.prescription;
    state.activeWf = res.data.waveforms.current;

    state.waveDecision = null;
    $("norm-select").value = state.liveDiag.norm_library.key;

    syncSandboxSlidersFromDiag(state.liveDiag);
    renderAllViews();
  }

  function syncSandboxSlidersFromDiag(diag) {
    const d = diag.derived;
    const imtp = d.imtp_rel != null ? d.imtp_rel : 4.80;
    const asym = d.ila_rsi_pct != null ? d.ila_rsi_pct : 6.0;
    const tts = d.tts_30_ms != null ? d.tts_30_ms : 980;
    const sdi = d.sdi_10_pct != null ? d.sdi_10_pct : 13.0;

    $("sb-imtp").value = Math.max(3.1, Math.min(6.4, imtp)).toFixed(2);
    $("sb-imtp-val").textContent = d.imtp_rel == null ? "待测" : `${imtp.toFixed(2)} BW${d.imtp_is_proxy ? "（估算）" : ""}`;

    const riskPct = Math.round(Math.max(0, Math.min(100, Math.max((asym / 25) * 100, ((tts - 800) / 1100) * 100))));
    $("sb-risk").value = String(riskPct);
    $("sb-risk-val").textContent = `${fmt(d.ila_rsi_pct,1)}% · ${fmt(d.tts_30_ms,0)}ms`;

    $("sb-sdi").value = Math.max(4, Math.min(32, sdi)).toFixed(1);
    $("sb-sdi-val").textContent = d.sdi_10_pct == null ? "待测" : `${sdi.toFixed(1)}%`;

    $("sandbox-status").textContent = state.sandboxDirty ? "沙盘推演中（未改原库）" : "原始记录 · 缺项滑块为试算起点";
    $("sandbox-status").className = "code-chip mono" + (state.sandboxDirty ? " is-amber" : "");
  }

  function triggerSandboxDiagnose() {
    if (!state.analysis) return;
    const simulation = ++state.simulation;
    clearTimeout(state.sandboxTimer);
    state.sandboxTimer = setTimeout(async () => {
      const base = Object.assign({}, state.analysis.diagnosis.normalized_input);
      const imtpVal = parseFloat($("sb-imtp").value);
      const riskPct = parseFloat($("sb-risk").value);
      const sdiVal = parseFloat($("sb-sdi").value);
      const asymVal = Number(((riskPct / 100) * 25.0).toFixed(1));
      const ttsVal = Math.round(800 + (riskPct / 100) * 1100);

      $("sb-imtp-val").textContent = `${imtpVal.toFixed(2)} BW`;
      $("sb-risk-val").textContent = `${asymVal.toFixed(1)}% · ${ttsVal}ms`;
      $("sb-sdi-val").textContent = `${sdiVal.toFixed(1)}%`;

      // Construct clean stateless payload for Black-Box /api/v1/diagnose
      const payload = {
        ...base, sandbox: true, vendor: "canonical", imtp_pf_n: null, imtp_f250_n: null,
        land_pf_n: null, hop10_hops: null, tts_stable_end: true,
        athlete_id: state.activeAthleteId,
        sport_position: $("norm-select").value,
        bw_kg: base.bw_kg,
        sq_1rm: base.sq_1rm,
        dl_1rm: base.dl_1rm,
        pc_1rm: base.pc_1rm,
        imtp_pf_bw: imtpVal,
        imtp_250_pct: base.imtp_250_pct,
        imtp_rfd: base.imtp_rfd,
        cmj_h_cm: base.cmj_h_m ? base.cmj_h_m * 100 : null,
        cmj_pf_bw: base.cmj_pf_bw,
        cmj_ttt_ms: base.cmj_ttt_s ? base.cmj_ttt_s * 1000 : null,
        cmj_asym_con: base.cmj_asym_con,
        cmj_asym_ecc: Number((asymVal * 0.85).toFixed(1)),
        sj_h_cm: base.sj_h_m ? base.sj_h_m * 100 : null,
        dj30_ct_ms: base.dj30_ct_s ? base.dj30_ct_s * 1000 : null,
        dj30_ft_ms: base.dj30_ft_s ? base.dj30_ft_s * 1000 : null,
        dj45_ct_ms: base.dj45_ct_s ? base.dj45_ct_s * 1000 : null,
        dj45_ft_ms: base.dj45_ft_s ? base.dj45_ft_s * 1000 : null,
        sldj_l_h_cm: base.sldj_l_h_m ? base.sldj_l_h_m * 100 : 24.5,
        sldj_l_ct_ms: base.sldj_l_ct_s ? base.sldj_l_ct_s * 1000 : 215,
        sldj_r_h_cm: base.sldj_r_h_m ? base.sldj_r_h_m * 100 : 22.0,
        sldj_r_ct_ms: base.sldj_r_ct_s ? base.sldj_r_ct_s * 1000 : 230,
        sl_asym_override: asymVal,
        sdi_10_pct: sdiVal,
        tts_30_ms: ttsVal,
        land_pf_bw: Number((3.2 + (riskPct / 100) * 1.9).toFixed(2)),
        tts_asym: Number((asymVal * 0.92).toFixed(1)),
      };

      const res = await API.diagnose(payload);
      if (simulation !== state.simulation || state.role !== "lab") return;
      if (res.ok) {
        state.sandboxDirty = true;
        state.liveDiag = res.data.diagnosis;
        state.livePresc = res.data.prescription;
        $("sandbox-status").textContent = `沙盘推演中 (${res.data.compute_ms}ms)`;
        $("sandbox-status").className = "code-chip mono is-amber";
        renderAllViews();
      }
    }, 65);
  }

  // =========================================================================
  // Master Render Dispatch
  // =========================================================================
  function fmt(value, digits = 3) {
    return value == null ? "—" : String(Number(Number(value).toFixed(digits)));
  }

  function tierBenchmarkRows(rows, showDomain = false) {
    const pillClasses = { elite: "is-elite", regular: "is-regular", severe: "is-severe", unmeasured: "" };
    return rows.map(row => {
      const value = row.value == null ? "—" : `${fmt(row.value, 2)} ${esc(row.unit)}`;
      return `<tr class="${row.value == null ? "missing" : "measured"}">
        ${showDomain ? `<td>${esc(row.domain_label)}</td><td><b>${esc(row.label)}</b></td><td>${esc(row.plain_label)}</td>`
          : `<td><b>${esc(row.label)}</b></td>`}
        <td class="mono">${value}</td>
        <td class="mono">${esc(row.regular_range)}</td>
        <td class="mono">${esc(row.elite_range)}</td>
        <td><span class="tier-pill ${pillClasses[row.grade] ?? "is-below"}">${esc(row.grade_label)}</span></td>
      </tr>`;
    }).join("");
  }

  function renderStandards() {
    const diag = state.liveDiag, f = diag.standards;
    if (!f) return;
    const m = f.monitoring, p = f.phase;
    const flag = { RED: "红色预警", ORANGE: "橙色预警", YELLOW: "黄色预警", NORMAL: "未触发预警", REVIEW: "需复核", INSUFFICIENT: "待建基线" };
    const tiles = [
      ["正式分组 / 当日", f.label + " / " + f.today_label, diag.norm_library.label, f.today],
      ["mRSI · m/s", fmt(diag.derived.rsi_mod), "个人基线 " + fmt(m.baseline)],
      ["制动冲量侧差", fmt(diag.derived.cmj_asym_ecc, 2) + "%", f.screen + " · 正左负右"],
      ["个人趋势", flag[m.flag], m.drop_pct == null ? "同协议测试" : "较基线下降 " + fmt(m.drop_pct, 2) + "%"],
      ["向心分段 · N·s", fmt(p.p1, 1) + " / " + fmt(p.p2, 1), [p.quartile, p.quadrant || "P1 / P2"].filter(Boolean).join(" · ")],
    ];
    const actions = [m.note, ...f.actions];
    if (diag.gates.safety_mahalanobis.veto) {
      actions.unshift("当前暂停高负荷与冲击训练，先核对异常项目。");
    }
    $("decision-snapshot").innerHTML = `<div class="ref-metrics">${tiles.map(([name,value,info,cls]) =>
      `<div class="${esc(cls || "")}"><span>${esc(name)}</span><strong>${esc(value)}</strong><small>${esc(info)}</small></div>`).join("")}</div>
      <ul class="ref-actions">${actions.map(v => `<li>${esc(v)}</li>`).join("")}</ul>`;
    $("standards-details").innerHTML = `<div class="decision-caption">${esc(f.trace.join(" → "))}</div>
      <p class="panel-subtitle">总净冲量 ${fmt(p.total)} N·s · ${esc(p.quartile || "未分档")} · P1/P2 = ${fmt(p.ratio)} · ${esc(p.quadrant || "")} ${esc(p.note)}<br>
      上次 mRSI ${fmt(m.last)} · 相邻下降 ${fmt(m.acute_drop_pct,2)}% · 制动侧差变化 ${fmt(m.asym_change_pp,2)} 个百分点 · 标准版本 ${esc(f.version)}</p>`;
    $("standards-rows").innerHTML = f.rows.filter(r => !$("only-measured").checked || r.value != null).map(r =>
      `<tr class="${r.value == null ? "missing" : "measured"}"><td>${esc(r.label)} ${esc(r.unit)}</td>
       <td>${fmt(r.value, 4)}</td><td>${esc(r.reference)}</td><td>${esc(r.result)}</td><td>${esc(r.source)}</td></tr>`).join("");

    const onlyMeasured = $("only-measured-tiers").checked;
    $("tier-benchmarks-tbody").innerHTML = tierBenchmarkRows(
      (f.tier_benchmarks || []).filter(row => !onlyMeasured || row.value != null), true);
  }

  function renderAllViews() {
    if (!state.liveDiag || !state.livePresc) return;
    renderHeaderBanner();
    renderStandards();
    renderCoachSelectedDetail();
    renderMetricsLedgerAndSubtypes();
    renderPrescriptionTab();
    renderLabProTab();
    renderVisibleCharts();
  }

  function renderVisibleCharts() {
    if (!state.liveDiag || !state.analysis) return;
    if (state.role === "visual") {
      drawCoachCanvases();
      return;
    }
    if (state.role !== "lab") return;

    if (state.activeTab === "charts") {
      const sqPts = state.squad ? state.squad.squad_dsi_points : [];
      Charts.drawDsiQuadrantChart("chart-dsi", {
        diagnosis: state.liveDiag,
        squadPoints: sqPts,
        ellipse: state.squad ? state.squad.squad_confidence_ellipse : null,
        trajectory: state.analysis.trajectory_3,
        activeAthleteId: state.activeAthleteId,
      });
      Charts.drawImtpIgnitionChart("chart-imtp", { diagnosis: state.liveDiag });
      Charts.drawPhaseWaveformChart("chart-waveform", { waveforms: state.analysis.waveforms });
      Charts.drawAsymmetryButterflyChart("chart-butterfly", { diagnosis: state.liveDiag });
      Charts.drawDjBoxCurveChart("chart-dj-box", { diagnosis: state.liveDiag });
      Charts.drawTriStatePhaseChart("chart-tristate", { diagnosis: state.liveDiag });
      Charts.drawHop10PhaseDriftChart("chart-hop10-phase", { diagnosis: state.liveDiag });
      Charts.drawHop10DecayChart("chart-hop10-decay", { diagnosis: state.liveDiag });
      Charts.drawSlowSscMatrixChart("chart-ssc-matrix", {
        diagnosis: state.liveDiag,
        squadPoints: sqPts,
        activeAthleteId: state.activeAthleteId,
      });
      Charts.drawChainBilateralChart("chart-chain-bilateral", { diagnosis: state.liveDiag });
      updateChartCaptions();
    } else if (state.activeTab === "norms") {
      Charts.drawBulletZChart("chart-bullet", { diagnosis: state.liveDiag });
      Charts.drawSensitivityChart("chart-sensitivity", { diagnosis: state.liveDiag });
    } else if (state.activeTab === "prescription") {
      Charts.drawBayesianFatigueChart("chart-bayesian", { diagnosis: state.liveDiag });
      const gb = state.liveDiag.gates.bayesian_fatigue;
      $("cap-bayesian").className = "decision-caption" + (gb.triggered ? " is-alert" : "");
      const rd = state.liveDiag.readiness;
      $("cap-bayesian").textContent = `模型参考 P=${gb.posterior_prob_pct}% · 当日容量 ×${rd.volume_coeff.toFixed(2)} · 强度 ×${rd.intensity_coeff.toFixed(2)}。已设置个人基线时，优先使用个人监测规则。`;
    } else if (state.activeTab === "labpro") {
      Charts.drawDualPlateWaveformChart("chart-dualplate", { wf: state.activeWf });
      Charts.drawMfdxaRhoChart("chart-mfdxa-rho", { mf: state.activeWf && state.activeWf.multifractal });
      Charts.drawMfdxaHurstChart("chart-mfdxa-hurst", { mf: state.activeWf && state.activeWf.multifractal });
      Charts.drawOdeTaperingChart("chart-ode", { ode: state.liveDiag.ode_tapering });
    }
  }

  // =========================================================================
  // Render: Reshaped Three-Shortcoming Visual & Selectable Coach Dashboard
  // =========================================================================
  function athleteTierInfo(row) {
    const tags = row.coach_tags;
    if (tags && tags[state.coachTier]) return tags[state.coachTier];
    const st = row.coach_status || "balanced";
    const fallbackMap = {
      asymmetry: "左右不均衡",
      strength: "绝对力量弱",
      elasticity: "弹性利用低",
      balanced: "全面达标",
      hold: "待核对",
    };
    return {
      primary: st,
      keys: st === "balanced" || st === "hold" ? [] : [st],
      count: st === "balanced" || st === "hold" ? 0 : 1,
      badge: fallbackMap[st] || "全面达标",
    };
  }

  function matchesCoachFilter(row, filterKey) {
    if (filterKey === "all") return true;
    const info = athleteTierInfo(row);
    if (filterKey === "review") return needsCoachReview(row, info);
    if (filterKey === "partial") return ["hold", "partial"].includes(info.primary);
    if (filterKey === "balanced") return info.primary === "balanced" && info.review !== "stop";
    return (info.keys || []).includes(filterKey) || info.primary === filterKey;
  }

  function needsCoachReview(row, info) {
    return info.review === "stop" || info.review === "check" || row.cmj_group === "待复核";
  }

  function coachMessage(message) {
    $("coach-detail").classList.toggle("hidden", !!message);
    $("coach-wait").classList.toggle("hidden", !message);
    $("coach-wait").textContent = message;
  }

  function renderCoachSquad() {
    if (!state.squad) return [];
    const all = state.squad.roster;
    const term = $("coach-search").value.trim().toLowerCase();

    document.querySelectorAll(".coach-tier-btn").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.coachTier === state.coachTier));
    });

    document.querySelectorAll(".coach-filters button").forEach((button) => {
      const key = button.dataset.filter;
      button.setAttribute("aria-pressed", String(key === state.coachFilter));
      const cntEl = $("count-" + key);
      if (cntEl) {
        cntEl.textContent = key === "all" ? all.length : all.filter((r) => matchesCoachFilter(r, key)).length;
      }
    });

    const rows = all.filter((row) => {
      const a = row.athlete;
      return matchesCoachFilter(row, state.coachFilter) &&
        [a.name, a.jersey, a.id].some((str) => String(str || "").toLowerCase().includes(term));
    });

    $("coach-roster").innerHTML = rows.map((row) => {
      const a = row.athlete;
      const info = athleteTierInfo(row);
      return `<button type="button" data-coach-ath="${esc(a.id)}" data-status="${esc(info.primary)}" aria-pressed="${a.id === state.activeAthleteId}">
        <span><strong>${esc(a.name)}</strong><small>${esc(a.jersey || a.id)} · ${esc(row.test_date)}</small></span>
        <span class="coach-badge">${esc(needsCoachReview(row, info) ? "待复核" : info.badge)}</span>
      </button>`;
    }).join("");
    return rows;
  }

  function filterCoach(key) {
    state.coachFilter = key;
    const rows = renderCoachSquad();
    if (!rows.length) {
      coachMessage("当前筛选下没有匹配的运动员，可切换上方其他短板标签或清空搜索。");
    } else if (!rows.some((row) => row.athlete.id === state.activeAthleteId) || !state.analysis) {
      return loadAthlete(rows[0].athlete.id);
    } else {
      renderCoachSelectedDetail();
    }
  }

  function activeCoachBundle() {
    const brief = state.analysis?.coach_brief;
    if (!brief || !brief.valid || !brief.tiers) return null;
    return brief.tiers[state.coachTier] || brief.tiers.regular || null;
  }

  function activeCoachChoice(bundle) {
    if (!bundle) return null;
    const memKey = `${state.activeAthleteId}::${state.analysis?.session_id}::${state.coachTier}`;
    const savedId = state.coachChoices[memKey];
    return bundle.choices.find((c) => c.choice_id === savedId) || bundle.choices[0] || null;
  }

  function selectCoachChoice(choiceId) {
    const memKey = `${state.activeAthleteId}::${state.analysis?.session_id}::${state.coachTier}`;
    state.coachChoices[memKey] = choiceId;
    renderCoachSelectedDetail();
  }

  function drawCoachCanvases() {
    if (state.role !== "visual" || $("coach-detail").classList.contains("hidden")) return;
    const bundle = activeCoachBundle();
    if (!bundle) return;
    const byKey = Object.fromEntries(bundle.dimensions.map((d) => [d.key, d]));
    if (byKey.asymmetry) {
      Charts.drawCoachAsymmetryChart("chart-coach-asym", {
        visual: byKey.asymmetry.visual,
        tierMode: state.coachTier,
      });
    }
    if (byKey.strength) {
      Charts.drawCoachStrengthChart("chart-coach-str", {
        visual: byKey.strength.visual,
        tierMode: state.coachTier,
      });
    }
    if (byKey.elasticity) {
      Charts.drawCoachElasticityChart("chart-coach-elas", {
        visual: byKey.elasticity.visual,
        tierMode: state.coachTier,
      });
    }
  }


  function renderDecision(sections) {
    const guide = $("coach-guidance-grid");
    guide.hidden = !sections.length;
    guide.innerHTML = sections.map(({title, lines}) =>
      `<div class="coach-guide-box"><h3>${esc(title)}</h3>
        <ul class="coach-guide-list">${lines.map(line => `<li>${esc(line)}</li>`).join("")}</ul></div>`
    ).join("");
  }

  function rankPillClass(dim) {
    if (!dim.measurable) return "is-missing";
    if (dim.level === "severe") return "is-severe";
    return dim.is_shortcoming ? "is-moderate" : "is-ok";
  }

  const coachMetricDomains = {
    asymmetry: "左右均衡",
    strength: "绝对力量",
    elasticity: "力量转化与弹性",
  };

  function renderCoachMetrics() {
    const domain = state.coachMetricDomain;
    $("coach-metrics").hidden = !domain;
    $("coach-dim-cards").querySelectorAll("[data-coach-domain]").forEach(button => {
      const expanded = button.dataset.coachDomain === domain;
      button.setAttribute("aria-expanded", String(expanded));
      button.querySelector(".coach-dim-link").textContent = expanded ? "收起指标与建议" : "查看指标与建议";
    });
    const adviceBox = $("coach-domain-advice");
    if (!domain) {
      if (adviceBox) adviceBox.hidden = true;
      return;
    }

    const diag = state.analysis.diagnosis;
    const rows = diag.dirty_data_gate?.passed === false ? []
      : (diag.standards?.tier_benchmarks || []).filter(row => row.domain === domain);
    $("coach-metrics-title").textContent = coachMetricDomains[domain] + " · 指标分析与专项训练建议";
    const note = diag.dirty_data_gate?.passed === false ? "本次记录需先核对，核对后重新分析。"
      : rows.some(row => row.value != null) ? "" : "本次暂无该维度的可评估成绩。";
    $("coach-metrics-note").hidden = !note;
    $("coach-metrics-note").textContent = note;
    $("coach-metrics-table").hidden = !rows.length;
    $("coach-metrics-rows").innerHTML = tierBenchmarkRows(rows);

    if (adviceBox) {
      const bundle = activeCoachBundle();
      const dim = bundle?.dimensions?.find(item => item.key === domain);
      const adv = diag.dirty_data_gate?.passed === false ? null : dim?.coach_advice;
      if (adv) {
        adviceBox.hidden = false;
        adviceBox.dataset.mode = adv.mode || "maintain";
        const drills = (adv.drills || []).map(line => `<li>${esc(line)}</li>`).join("");
        const cues = (adv.cues || []).map(line => `<li>${esc(line)}</li>`).join("");
        adviceBox.innerHTML = `
          <div class="coach-domain-advice-head">
            <span class="coach-advice-pill">${esc(adv.mode_tag || "专项训练建议")}</span>
            <strong>${esc(adv.headline || "")}</strong>
          </div>
          <div class="coach-domain-advice-grid">
            <div class="coach-domain-advice-col">
              <h4>针对性练习建议</h4>
              <ul>${drills}</ul>
            </div>
            <div class="coach-domain-advice-col">
              <h4>现场观察与动作要点</h4>
              <ul>${cues}</ul>
            </div>
          </div>
          ${adv.next_step ? `<div class="coach-domain-advice-next"><b>复测与进阶门槛　</b>${esc(adv.next_step)}</div>` : ""}
        `;
      } else {
        adviceBox.hidden = true;
        adviceBox.innerHTML = "";
      }
    }
  }

  function renderCoachDimensions(dimensions = []) {
    $("coach-dim-cards").innerHTML = Object.entries(coachMetricDomains).map(([key, title]) => {
      const dim = dimensions.find(item => item.key === key);
      const level = dim?.level_label || "待补测";
      const badge = dim?.priority_rank ? `第 ${dim.priority_rank} 优先 · ${level.split(" · ")[0]}` : level;
      return `<button type="button" class="coach-dim-card" data-coach-domain="${key}" aria-expanded="false" aria-controls="coach-metrics">
        <span class="coach-dim-top">
          <span class="coach-dim-title">${esc(dim?.title || title)}</span>
          <span class="coach-rank-pill ${rankPillClass(dim || {})}">${esc(badge)}</span>
        </span>
        ${dim?.summary ? `<span class="coach-dim-summary">${esc(dim.summary)}</span>` : ""}
        <span class="coach-dim-link">查看指标与建议</span>
      </button>`;
    }).join("");
    renderCoachMetrics();
  }

  function renderCoachSelectedDetail() {
    if (!state.analysis || state.role === "lab" || state.normOverride) return;
    const { athlete: a, coach_brief: brief, test_date: date } = state.analysis;
    if (!$("coach-roster").querySelector('[aria-pressed="true"]')) {
      coachMessage("当前筛选下没有匹配的运动员，可点击“全部队员”查看全队。");
      return;
    }
    if (!brief) {
      coachMessage("此服务版本过旧，请重启工作台后再试。");
      return;
    }
    coachMessage("");
    $("coach-name").textContent = [a.name, a.jersey].filter(Boolean).join("  ");
    const dt = new Date();
    const today = new Date(dt - dt.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    $("coach-meta").textContent = [
      a.team,
      "最近测试 " + date,
      date === today ? "今日实测" : "历史测试记录，训练前请核对当日身体状态",
      state.analysis.skipped_sessions ? "有 " + state.analysis.skipped_sessions + " 条历史记录未通过校验，已排除" : "",
    ].filter(Boolean).join("  ·  ");

    $("coach-comparison").hidden = $("coach-next").hidden = true;
    $("coach-detail").dataset.review = "";
    $("visual-tier").textContent = "本次成绩";
    $("visual-empty").hidden = false;
    $("coach-conversion").hidden = true;
    $("btn-visual-image").disabled = $("btn-coach-image").disabled = $("btn-coach-sync").disabled = !brief.valid;
    const facts = brief.facts || [];
    const factHtml = ([key, value]) => `<div><dt>${esc(key)}</dt><dd>${esc(value)}</dd></div>`;
    $("coach-facts").innerHTML = facts.map(factHtml).join("");

    // Handle invalid / dirty / empty record gracefully
    if (!brief.valid || !brief.tiers || !brief.tiers[state.coachTier]) {
      $("coach-detail").dataset.status = "hold";
      $("coach-tier-tag").textContent = "数据复核提醒";
      $("coach-headline").textContent = brief.headline || "请先核对或补充测试数据";
      $("coach-action").textContent = brief.action || "";
      renderCoachDimensions();
      $("coach-choice-wrap").hidden = true;
      $("coach-vis-section").hidden = true;
      renderDecision(brief.decision || []);
      $("coach-plan-panel").hidden = true;
      return;
    }

    $("coach-choice-wrap").hidden = false;
    $("coach-vis-section").hidden = false;
    $("coach-plan-panel").hidden = false;

    const bundle = activeCoachBundle();
    const choice = activeCoachChoice(bundle);
    const focusStatus = choice.choice_id === "combo" ? bundle.primary_status : choice.choice_id;
    $("coach-detail").dataset.status = bundle.review === "stop" ? "hold" : focusStatus;

    $("coach-detail").dataset.review = bundle.review;
    $("visual-tier").textContent = bundle.tier_label + " · 本次实测";
    if (bundle.conversion) {
      $("coach-conversion").hidden = false;
      $("conversion-grade").textContent = bundle.conversion.grade;
      $("conversion-note").textContent = bundle.conversion.note;
    }
    const stop = bundle.review === "stop";
    const count = bundle.measured_count ?? bundle.dimensions.filter(d => d.measurable).length;
    $("coach-tier-tag").textContent = [bundle.tier_label, "已评估 " + count + " / 3 项",
      stop ? "暂停加量" : bundle.review === "check" ? "先复测" : ""].filter(Boolean).join(" · ");
    $("coach-headline").textContent = choice.recommended || stop ? bundle.headline : "本阶段选择 · " + choice.title;
    $("coach-action").textContent = choice.action || bundle.priority_advice;
    $("coach-next").hidden = !bundle.supplement;
    $("coach-next").textContent = bundle.supplement ? "下一项建议　" + bundle.supplement : "";
    const comparison = brief.comparison;
    if (comparison?.pairs?.length) {
      $("coach-comparison").hidden = false;
      $("coach-comparison").innerHTML = `同一测法 · 对比 ${esc(comparison.date)}` +
        comparison.pairs.map(p => `<span>${esc(p.label)}　${esc(p.before)} → <b>${esc(p.now)}</b>（${esc(p.change)}）</span>`).join("");
    }
    $("coach-choice-wrap").hidden = stop || bundle.choices.length < 2;
    renderDecision(choice.decision || [
      { title: "为什么这么判", lines: choice.why_lines || [] },
      { title: "现场观察", lines: choice.coaching_tips || [] },
      { title: "下次复测", lines: [choice.plan.retest_goal] },
    ]);
    $("coach-plan-panel").hidden = !choice.plan.days?.length;
    $("coach-retest-preview").hidden = Boolean(choice.decision);
    $("coach-program").hidden = !choice.plan.days?.length;
    $("coach-vis-section").hidden = !bundle.dimensions.some(d => Object.values(d.visual).some(v => Array.isArray(v) && v.length));

    $("visual-empty").hidden = !$("coach-vis-section").hidden;

    renderCoachDimensions(bundle.dimensions);

    // 2. Render Explicit Coach Focus Choice Buttons
    $("coach-active-choice-badge").textContent = "已选 · " + choice.title;
    $("coach-choice-buttons").innerHTML = bundle.choices.map((c) => `
      <button type="button" class="coach-choice-btn" data-choice-id="${esc(c.choice_id)}" aria-pressed="${c.choice_id === choice.choice_id}">
        <span>${esc(c.choice_id === "combo" ? "兼顾前两项" : c.title)}</span>
        ${c.recommended ? "<small>首选</small>" : ""}
      </button>`).join("");

    $("coach-choice-buttons").querySelectorAll("[data-choice-id]").forEach((btn) => {
      btn.addEventListener("click", () => selectCoachChoice(btn.dataset.choiceId));
    });

    // 3. Update Visual Card Badges & Highlight Active Visual Card
    bundle.dimensions.forEach((dim) => {
      const badgeEl = $("vis-badge-" + dim.key);
      const cardEl = $("coach-vis-card-" + dim.key);
      if (badgeEl) {
        badgeEl.className = "coach-rank-pill " + rankPillClass(dim);
        badgeEl.textContent = dim.priority_rank ? `短板顺位 #${dim.priority_rank} · ${dim.level_label}` : dim.level_label;
      }
      if (cardEl) {
        cardEl.hidden = !Object.values(dim.visual).some(v => Array.isArray(v) && v.length);
        const isFocus = choice.choice_id === dim.key || (choice.choice_id === "combo" && dim.priority_rank && dim.priority_rank <= 2);
        cardEl.classList.toggle("is-focus-chart", Boolean(isFocus));
      }
    });

    // 5. Render Actionable Weekly Training Plan for Selected Choice
    $("coach-plan-title").textContent = choice.plan.days?.length ? choice.plan.focus_title : "复测安排";
    $("coach-retest").textContent = choice.plan.retest_goal;
    $("coach-schedule").innerHTML = (choice.plan.days || []).map((dItem) => `
      <div class="coach-exercise">
        <span class="coach-day-tag">${esc(dItem.day)}</span>
        <div>
          <strong>${esc(dItem.name)}</strong>
          <div class="coach-ex-purpose">训练目的：${esc(dItem.purpose)}</div>
          <p class="coach-ex-cue">${esc(dItem.cue)}</p>
          ${dItem.auto_kg ? `<div class="coach-ex-autokg">${esc(dItem.auto_kg)}</div>` : ""}
          ${dItem.percentages?.length ? `<details class="coach-convert">
            <summary>手动换算其他最大重量公斤数</summary>
            <label>输入该动作实测的单次最大重量 <input type="number" min="0" step="any" inputmode="decimal" data-pct="${esc(dItem.percentages.join(","))}"> 公斤</label>
            <output aria-live="polite"></output>
            <small>按本动作要求的 ${esc(dItem.percentages.join("%–"))}% 自动折算挂片重量，仅供现场查看。</small>
          </details>` : ""}
        </div>
      </div>`).join("");

    if (state.role === "visual") requestAnimationFrame(drawCoachCanvases);
  }

  function prepareEntry() {
    const form = $("form-manual-ingest");
    const quick = ["cmj_protocol", "cmj_height_method", "baseline_session", "cmj_h_cm", "cmj_ttt_ms",
      "sl_cmj_l_h_cm", "sl_cmj_r_h_cm",
      "cmj_asym_ecc", "cmj_epf_bw", "cmj_peak_power_w_kg", "cmj_depth_cm"];
    const labels = {
      cmj_epf_bw: "下蹲时最大受力（体重倍数）",
      cmj_peak_power_w_kg: "起跳峰值功率（瓦/公斤）",
      cmj_depth_cm: "下蹲深度（厘米）"
    };
    for (const key of quick) {
      const input = form.elements.namedItem(key);
      if (!input) continue;
      const field = input.closest(".field");
      if (labels[key]) {
        const label = field.querySelector("span");
        label.title = label.textContent;
        label.textContent = labels[key];
      }
      $("quick-fields").appendChild(field);
    }
    form.querySelectorAll(".field > label").forEach(label => {
      const control = label.parentElement.querySelector("input,select");
      if (control) label.htmlFor = control.id = "entry-" + control.name;
    });
  }

  // =========================================================================
  // Render: Left Lab Roster & Top Safety Gate Banner
  // =========================================================================
  function renderLabRoster() {
    if (!state.squad) return;
    $("rail-count").textContent = state.squad.roster.length;
    const list = $("lab-roster-list");
    list.innerHTML = state.squad.roster.map((r) => {
      const active = r.athlete.id === state.activeAthleteId ? " is-active" : "";
      const dsiStr = r.key_metrics.dsi != null ? `DSI ${r.key_metrics.dsi.toFixed(2)}` : "L3监控";
      const vetoTag = r.gates.p0_any_veto ? `<span style="color:var(--crimson);font-weight:700;">P0锁</span>` : `<span style="color:var(--teal);">PASS</span>`;
      return `
        <button type="button" class="roster-item${active}" data-lab-ath="${esc(r.athlete.id)}">
          <div class="roster-row-top">
            <span class="roster-name">
              <span class="traffic-dot ${esc(r.readiness.light)}"></span>
              <span>${esc(r.athlete.name)}</span>
            </span>
            <span class="code-chip">${esc(r.tier.tier)}</span>
          </div>
          <div class="roster-meta">
            <span>${esc(dsiStr)} · ${esc(r.key_metrics.bw_kg)}kg</span>
            ${vetoTag}
          </div>
        </button>`;
    }).join("");

    list.querySelectorAll("button[data-lab-ath]").forEach((btn) => {
      btn.addEventListener("click", () => loadAthlete(btn.dataset.labAth));
    });
  }

  function renderHeaderBanner() {
    const diag = state.liveDiag;
    const d = diag.derived;
    const gateA = diag.gates.safety_mahalanobis;
    const gateB = diag.gates.bayesian_fatigue;
    const arch = diag.archetype;

    const bar = $("safety-lock-bar");
    const rd = diag.readiness;
    bar.className = "safety-lock-bar " + (rd.light === "RED" ? "is-veto" : rd.light === "AMBER" ? "is-warn" : "is-pass");
    $("safety-lock-text").textContent = rd.light_label + " · " + (gateA.reasons[0] || rd.coach_redlines[0]);
    $("safety-lock-metrics").textContent = (gateA.complete ? "D² = " + gateA.d_m2 : "四维数据待补") +
      " | CMJ " + (diag.standards?.today_label ?? "—") + " | 模型参考 " + gateB.posterior_prob_pct + "%";

    $("diag-arch-code").textContent = arch.code;
    $("diag-arch-name").textContent = arch.name + (arch.frozen_l3 ? " [L3 冻结继承]" : "");
    $("diag-tier-badge").textContent = diag.tier.label;
    $("diag-tier-badge").className = "code-chip " + (diag.tier.tier === "L1" ? "is-teal" : "is-amber");
    $("diag-l2-code").textContent = diag.l2_5d24_code.code;
    $("diag-l2-code").title = diag.l2_5d24_code.desc;
    $("diag-dsi-readout").textContent = `DSI ${fmt(d.dsi)} · BCR ${d.bcr ?? "-"} · IMTP ${d.imtp_rel ?? "-"}BW${d.imtp_is_proxy ? "(代理)" : ""}`;
    $("diag-bw-date").textContent = `BW ${d.bw_kg} kg (${d.bw_n} N) · ${diag.normalized_input.test_date}`;
    $("diag-bottleneck").textContent = `核心生理瓶颈：${arch.bottleneck}（${arch.note}）`;

    // Gate & Triggered Subtypes Pills
    const pills = [
      {
        txt: `250ms 兑现率 ${d.eta_250 ?? "-"}% ${d.eta_250 == null ? "未测" : "· 参考 80%"}`,
        cls: d.eta_250 != null && d.eta_250 < 80 ? "is-fail" : "is-ok",
      },
      {
        txt: `峰值 RFD ${d.rfd_peak ?? "-"} N/s ${d.rfd_peak == null ? "未测" : "· 项目参考"}`,
        cls: d.rfd_peak != null && d.rfd_peak < 12000 ? "is-warn" : "is-ok",
      },
      {
        txt: `单腿叉腰失衡 ${d.ila_rsi_pct ?? "-"}% / 30cm TTS ${d.tts_30_ms ?? "-"}ms`,
        cls: gateA.veto ? "is-fail" : (gateA.warning ? "is-warn" : "is-ok"),
      },
      {
        txt: `十连跳衰减 SDI₁₀ ${d.sdi_10_pct ?? "-"}%`,
        cls: (d.sdi_10_pct || 0) > 18 ? "is-warn" : "is-ok",
      },
    ];
    diag.subtypes.triggered.forEach((st) => {
      pills.push({
        txt: `${st.code} · ${st.short} [${st.priority}]`,
        cls: st.priority === "P0" ? "is-fail" : "is-warn",
      });
    });
    $("gate-telemetry-strip").innerHTML = pills
      .map((p) => `<span class="gate-pill ${p.cls}">${esc(p.txt)}</span>`)
      .join("");
  }

  function updateChartCaptions() {
    const diag = state.liveDiag;
    const d = diag.derived;
    const gateA = diag.gates.safety_mahalanobis;
    const wf = state.analysis.waveforms;
    const bc = diag.box_curve;
    const h10 = diag.hop10_detail;

    // Cap 1: DSI
    const dsiLabel = d.imtp_is_proxy ? "IMTP 为代理值，暂不按 DSI 分档。" : d.dsi == null ? "待补实测峰值力。"
      : d.dsi < .6 ? "侧重快速与弹道发力。" : d.dsi > .8 ? "侧重最大力量。" : "0.60–0.80，维持当前方向。";
    $("cap-dsi").textContent = `DSI ${fmt(d.dsi)} · ${dsiLabel} 当日安排以保护条件为先。`;
    $("cap-imtp").textContent = `100 ms 力 ${fmt(d.imtp_f100_n,1)} N · 250 ms 力 ${fmt(d.imtp_f250_n,1)} N · 0–100 ms RFD ${fmt(d.imtp_rfd_100,1)} N/s。峰值 RFD 另计。`;

    // Cap 3: Phase Waveform
    const tttDiff = wf.ttt_delta_ms;
    const brkDiff = wf.braking_impulse_delta_ns;
    $("cap-waveform").className = "decision-caption" + (tttDiff > 45 ? " is-alert" : "");
    $("cap-waveform").textContent = !wf.current ? "仅有汇总成绩。上传双板原始数据后可看实测曲线。"
      : !wf.pb_baseline ? "本次为实测曲线。暂无同测法的历史实测曲线可对比。"
      : `与 ${wf.pb_date} 的实测最佳跳高场次相比，起跳耗时差 ${fmt(tttDiff,1)} ms，制动净冲量差 ${fmt(brkDiff,1)} N·s。`;
    $("cap-butterfly").textContent = gateA.reasons.join(" · ") || (!gateA.complete ? "四项未齐，暂停四维判读。" :
      gateA.warning ? "侧差或落地表现需复核。" : "已测项目未触发复核线。");
    $("cap-dj").textContent = bc.optimal_box_cm == null ? "需至少两个具备 RSI 与触地时间的箱高，且有合格的触地记录。" :
       `实测候选中 FT/CT 最高的合格档为 ${bc.optimal_box_cm} cm（FT/CT ${fmt(bc.optimal_rsi)}，触地 ${fmt(bc.optimal_ct_ms,1)} ms）。`;

    // Cap 6: 30cm Tri-State Phase Space
    const fragile = (d.dj30_rsi_ft || 0) >= 2.35 && (d.tts_30_ms || 0) > 1300;
    $("cap-tristate").className = "decision-caption" + ((fragile || (d.usr != null && d.usr < 0.45)) ? " is-alert" : "");
    $("cap-tristate").textContent = `30 cm DJ FT/CT ${fmt(d.dj30_rsi_ft)} · 单腿弱侧保有率 ${fmt(d.usr)} · 落地 TTS ${fmt(d.tts_30_ms)} ms。`;
    $("cap-hop10").textContent = h10.available ? `刚度衰减 ${fmt(h10.sdi_10_pct)}% · 实测拐点 ${h10.inflection_k ?? "未见"}` : "需十次反跳原始序列，汇总值不生成曲线。";
    $("cap-hop10-decay").textContent = h10.available ?
      `触地 <250 ms 共 ${h10.fast_count} 次（不足 5 次不计分） · FT/CT ${fmt(h10.rsi_10_5)} · H/CT ${fmt(h10.rsi_10_5_jh)} m/s。` : "待补逐跳记录。";
    $("cap-ssc").className = "decision-caption" + (d.eur != null && (d.eur < 1.10 || d.eur > 1.30) ? " is-alert" : "");
    $("cap-ssc").textContent = d.eur == null ? "待补 CMJ 和 SJ。" : `EUR ${fmt(d.eur)} · ${d.eur > 1.3 ? "侧重静止起动与最大力量" : d.eur < 1.1 ? "侧重快速及反应力量" : "区间内，维持当前方向"} · 起跳耗时 ${fmt(d.cmj_ttt_ms)} ms。`;

    // Cap 10: Anterior-Posterior & Bilateral Deficit
    const chainWarn = (d.apr != null && (d.apr > 0.93 || d.apr < 0.74)) || (d.usr != null && d.usr < 0.45);
    $("cap-chain").className = "decision-caption" + (chainWarn ? " is-alert" : "");
    $("cap-chain").textContent = `深蹲/硬拉 APR ${fmt(d.apr)} · 双侧差 BLD ${fmt(d.bld_h_pct)}% · 单双腿比 UBR ${fmt(d.ubr_rsi)}。项目经验指标，需结合动作视频复核。`;
  }

  // =========================================================================
  // Render: Tab 2 (Normative Bullet, Mass Exchange, 11-Metric Ledger, 14-Subtype Audit)
  // =========================================================================
  function renderMetricsLedgerAndSubtypes() {
    const diag = state.liveDiag;
    const d = diag.derived;
    const ft = diag.formula_traces;
    $("bullet-norm-subtitle").textContent =
      "不含本次 · 至少 3 次同协议有效历史，MAD 为零时留空 · 不对称、衰减、TTS 反向计分";

    // Mass-Strength Exchange Rate table
    const sens = diag.sensitivity;
    const labels = ["减重 -2.0 kg", "当前实测体重", "增肌 +2.0 kg"];
    $("mass-exchange-tbody").innerHTML = sens.mass_scenarios.map((sc, i) => `
      <tr ${i === 1 ? 'style="background:var(--cobalt-soft);font-weight:700;"' : ""}>
        <td>${labels[i]}</td>
        <td class="mono">${sc.mass_kg} kg</td>
        <td class="mono">${fmt(sc.imtp_rel,2)} BW</td>
        <td class="mono">${fmt(sc.sq_rel,2)} BW</td>
        <td class="mono">${fmt(sc.k_rel,2)} BW/m</td>
      </tr>`).join("");
    $("mass-breakeven-note").textContent =
      `体重增加 2 kg，维持相对力量所需的增量为深蹲 ${fmt(sens.breakeven_sq_gain_kg,1)} kg、IMTP ${fmt(sens.breakeven_imtp_gain_n,0)} N。空缺项未测。`;

    $("top3-roi-list").innerHTML = sens.top3_roi.map((r, i) => `
      <div class="chain-cell" style="display:flex;justify-content:space-between;align-items:center;gap:10px;">
        <div>
          <div><b>#${i + 1} ${esc(r.target)}</b> <span class="code-chip is-cobalt">${esc(r.leverage_type)}</span></div>
          <div class="panel-subtitle">${esc(r.metric)} — ${esc(r.why)}</div>
        </div>
        <div class="mono" style="font-size:15px;font-weight:700;color:var(--cobalt);white-space:nowrap;">ROI ${r.roi_score}</div>
      </div>`).join("");

    // 11-Metric + Derived White-Box Ledger
    const tiles = [
      { k: "1. 深蹲 1RM / SQ_rel", v: `${diag.normalized_input.sq_1rm ?? "-"} kg`, tag: `${d.sq_rel ?? "-"} BW`, f: "SQ_1RM / BW_kg", warn: (d.sq_rel || 9) < 1.6 },
      { k: "2. 硬拉 1RM / APR", v: `${diag.normalized_input.dl_1rm ?? "-"} kg`, tag: `APR ${d.apr ?? "-"}`, f: ft.apr || "SQ / DL", warn: d.apr != null && (d.apr > 0.93 || d.apr < 0.74) },
      { k: "3. 悬挂高翻 / BCR", v: `${diag.normalized_input.pc_1rm ?? "-"} kg`, tag: `BCR ${d.bcr ?? "-"}`, f: ft.bcr || "PC / SQ", warn: d.bcr != null && d.bcr < 0.60 },
      { k: "4. IMTP 峰值力", v: `${d.imtp_rel ?? "-"} BW`, tag: d.imtp_is_proxy ? "L2回归代理" : `η250 ${d.eta_250 ?? "-"}%`, f: ft.imtp_rel || "PF_IMTP / BW_N", alert: false },
      { k: "5. CMJ / DSI", v: `${d.cmj_h_cm ?? "-"} cm · ${d.cmj_pf_bw ?? "-"}BW`, tag: `DSI ${fmt(d.dsi)}`, f: ft.dsi || "PF_CMJ / PF_IMTP", warn: d.dsi != null && (d.dsi < 0.60 || d.dsi > 0.80) },
      { k: "6. SJ / 离心利用 EUR", v: `${d.sj_h_cm ?? "-"} cm`, tag: `EUR ${fmt(d.eur)}`, f: ft.eur || "H_CMJ / H_SJ", warn: d.eur != null && (d.eur > 1.30 || d.eur < 1.10) },
      { k: "CMJ-RSImod / TTT", v: `${fmt(d.rsi_mod)} m/s`, tag: `TTT ${d.cmj_ttt_ms ?? "-"}ms`, f: ft.rsi_mod || "H_CMJ / TTT", warn: diag.standards?.group === "WHITE" },
      { k: "7. 30cm 跌落跳", v: `RSI ${d.dj30_rsi_ft ?? "-"}`, tag: `CT ${d.dj30_ct_ms ?? "-"}ms`, f: ft.dj30_rsi_ft || "FT / CT", warn: (d.dj30_ct_ms || 0) > 220 },
      { k: "8. 45cm 高箱 DJ / Γ", v: `RSI ${d.dj45_rsi_ft ?? "-"}`, tag: `Γ ${d.gamma_dj ?? "-"}`, f: ft.gamma_dj || "RSI_45 / RSI_30", warn: d.gamma_dj != null && d.gamma_dj < 0.88 },
      { k: "9. 叉腰单腿跌落跳", v: `失衡 ${d.ila_rsi_pct ?? "-"}%`, tag: `USR ${d.usr ?? "-"}`, f: ft.ila_rsi || "|L-R|/max", alert: (d.ila_rsi_pct || 0) > 15 },
      { k: "10. 十连跳叉腰刚度", v: `K_rel ${d.k_rel ?? "-"} BW/m`, tag: `SDI₁₀ ${d.sdi_10_pct ?? "-"}%`, f: ft.sdi_10 || "Morin 弹簧刚度模型", warn: (d.sdi_10_pct || 0) > 18 },
      { k: "11. 30cm 落地 TTS", v: `${d.tts_30_ms ?? "-"} ms`, tag: `冲击 ${d.land_pf_bw ?? "-"}BW`, f: ft.tts_30 || "连续500ms稳态通道", alert: (d.tts_30_ms || 0) > 1300 },
    ];
    $("metrics-ledger-grid").innerHTML = tiles.map((m) => `
      <div class="metric-card ${m.alert ? "is-alert" : (m.warn ? "is-warn" : "")}" title="${esc(m.f)}">
        <div class="metric-card-top">
          <span>${esc(m.k)}</span>
          <span class="code-chip ${m.alert ? "is-crimson" : (m.warn ? "is-amber" : "")}">${esc(m.tag)}</span>
        </div>
        <div class="metric-card-val">${esc(m.v)}</div>
        <div class="metric-card-formula">${esc(m.f)}</div>
      </div>`).join("");

    const alog = diag.alignment_log || [];
    $("alignment-count-chip").textContent = `口径对齐日志: ${alog.length} 条`;
    $("alignment-log-box").textContent = alog.length ? "口径自动清洗记录：" + alog.join(" ｜ ") : "口径检查：所有输入字段均已对齐标准 SI 总力 / RSI_FT 口径。";

    // 14-Subtype Boolean Truth Table
    $("subtypes-audit-tbody").innerHTML = diag.subtypes.all_14.map((s) => `
      <tr class="${s.triggered ? "is-row-hit" : ""}">
        <td><span class="code-chip ${s.triggered ? "is-crimson" : ""}">${s.triggered ? "TRUE · 命中" : "FALSE"}</span></td>
        <td class="mono"><b>${esc(s.code)}</b></td>
        <td><span class="code-chip ${s.priority === "P0" ? "is-crimson" : "is-cobalt"}">${esc(s.priority)}</span></td>
        <td><b>${esc(s.name)}</b><br><span class="panel-subtitle">${esc(s.dimension)}</span></td>
        <td class="mono" style="font-size:11px;">${esc(s.formula_doc)}</td>
        <td class="mono" style="font-size:11px;">${esc(s.observed)}</td>
      </tr>`).join("");
  }

  // =========================================================================
  // Render: Tab 3 (Deterministic Prescription Diff & White-Box Attribution)
  // =========================================================================
  function renderPrescriptionTab() {
    const p = state.livePresc;
    const base = p.baseline_ratios;
    const adj = p.adjusted_ratios;

    $("ratio-compare-grid").innerHTML = `
      <div class="ratio-box">
        <div class="panel-subtitle">双侧 : 单侧 配比重构</div>
        <div class="mono" style="font-size:15px;font-weight:700;margin-top:3px;">
          ${base.bilateral}:${base.unilateral} <span style="color:var(--cobalt)">→ ${adj.bilateral}:${adj.unilateral}</span>
        </div>
        <div class="stacked-bar">
          <div style="width:${adj.bilateral}%;background:var(--cobalt)" title="双侧 ${adj.bilateral}%"></div>
          <div style="width:${adj.unilateral}%;background:var(--amber)" title="单侧 ${adj.unilateral}%"></div>
        </div>
      </div>
      <div class="ratio-box">
        <div class="panel-subtitle">蹲类(前链) : 拉类(后链) 配比重构</div>
        <div class="mono" style="font-size:15px;font-weight:700;margin-top:3px;">
          ${base.squat}:${base.hinge} <span style="color:var(--cobalt)">→ ${adj.squat}:${adj.hinge}</span>
        </div>
        <div class="stacked-bar">
          <div style="width:${adj.squat}%;background:var(--teal)" title="蹲类 ${adj.squat}%"></div>
          <div style="width:${adj.hinge}%;background:var(--slate-trace)" title="拉类 ${adj.hinge}%"></div>
        </div>
      </div>
      <div class="ratio-box">
        <div class="panel-subtitle">四大模块权重（最大力 / 弹道 / 增强式 / 稳定）</div>
        <div class="mono" style="font-size:13px;font-weight:700;margin-top:4px;">
          ${adj.weights.max_strength}% / ${adj.weights.ballistic_olympic}% / ${adj.weights.plyometric}% / ${adj.weights.stability_aux}%
        </div>
        <div class="stacked-bar">
          <div style="width:${adj.weights.max_strength}%;background:var(--cobalt)" title="最大力量"></div>
          <div style="width:${adj.weights.ballistic_olympic}%;background:var(--teal)" title="快速/奥举"></div>
          <div style="width:${adj.weights.plyometric}%;background:var(--amber)" title="增强式"></div>
          <div style="width:${adj.weights.stability_aux}%;background:var(--crimson)" title="制动稳定"></div>
        </div>
      </div>`;

    // White-Box Attribution Trace Cards
    $("diff-cards-container").innerHTML = p.diff_cards.map((c) => {
      const rejected = c.coach_decision === "rejected";
      const patchCls = c.severity === "veto" ? "patch-veto" : "patch-add";
      return `
        <div class="diff-card sev-${esc(c.severity)} ${rejected ? "is-rejected" : ""}">
          <div class="diff-head">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span class="code-chip ${c.level === "P0" ? "is-crimson" : "is-cobalt"}">${esc(c.level)}</span>
              <strong>${esc(c.title)}</strong>
              <span class="code-chip mono">${esc(c.status_tag)}</span>
              ${rejected ? `<span class="code-chip is-amber">教练已驳回：${esc(c.coach_reason || "保留原计划")}</span>` : ""}
            </div>
            <div style="display:flex;gap:6px;">
              <button type="button" class="btn btn-sm ${!rejected ? "btn-teal" : ""}" data-diff-accept="${esc(c.rule_id)}">采纳</button>
              <button type="button" class="btn btn-sm ${rejected ? "btn-danger" : ""}" data-diff-reject="${esc(c.rule_id)}" data-diff-title="${esc(c.title)}">驳回</button>
            </div>
          </div>
          <div class="diff-chain">
            <div class="chain-cell">
              <div class="chain-label">1. 触发指标与实测值 → 偏离判据</div>
              <div class="mono" style="font-size:11.5px;"><b>${esc(c.trace.trigger_metric)}</b></div>
              <div class="panel-subtitle">${esc(c.trace.deviation_expr)}</div>
            </div>
            <div class="chain-cell">
              <div class="chain-label">2. 生物力学机制判定</div>
              <div>${esc(c.trace.mechanism)}</div>
            </div>
          </div>
          <div class="diff-patch">
            <div class="patch-del">- 原计划：${esc(c.trace.original_action)}</div>
            <div class="${patchCls}">+ 覆写后：${esc(c.trace.override_action)} 【${esc(c.trace.params_badge)}】</div>
          </div>
        </div>`;
    }).join("");

    // Bind Accept / Reject buttons
    $("diff-cards-container").querySelectorAll("button[data-diff-accept]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const res = await API.saveDecision({
          athlete_id: state.activeAthleteId,
          session_id: state.analysis.session_id,
          rule_id: btn.dataset.diffAccept,
          status: "accepted",
          reason: "教练采纳规则引擎建议",
        });
        if (res.ok) {
          showToast("已采纳该条覆写并刷新周课表");
          await loadAthlete(state.activeAthleteId);
          await refreshOverrideAudit();
        }
      });
    });
    $("diff-cards-container").querySelectorAll("button[data-diff-reject]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.pendingRejectRule = btn.dataset.diffReject;
        $("reject-rule-summary").textContent = `规则节点：${btn.dataset.diffReject} · ${btn.dataset.diffTitle}`;
        $("reject-reason-input").value = "";
        $("dlg-reject").showModal();
      });
    });

    // Final Weekly Plan Table
    $("final-plan-tbody").innerHTML = !p.final_weekly_plan.length
      ? '<tr><td colspan="5">请先核对成绩并补测，暂不安排具体负荷。</td></tr>'
      : p.final_weekly_plan.map((s) => `
      <tr>
        <td class="mono"><b>${esc(s.day)}</b></td>
        <td>${esc(s.slot)}</td>
        <td><b>${esc(s.exercise)}</b></td>
        <td class="mono" style="font-size:11.5px;">${esc(s.prescription)}</td>
        <td>${s.override_note ? `<span class="code-chip is-cobalt">${esc(s.override_note)}</span>` : '<span class="panel-subtitle">基准保留</span>'}</td>
      </tr>`).join("");
  }

  async function refreshOverrideAudit() {
    const res = await API.getOverrideAudit();
    if (!res.ok) return;
    const rows = res.data.items || [];
    $("override-audit-tbody").innerHTML = rows.length
      ? rows.map((r) => `
          <tr>
            <td class="mono" style="font-size:11px;">${esc(r.updated_at.replace("T", " "))}</td>
            <td>${esc(r.athlete_name || r.athlete_id)}</td>
            <td class="mono">${esc(r.rule_id)}</td>
            <td><span class="code-chip ${r.status === "rejected" ? "is-amber" : "is-teal"}">${r.status === "rejected" ? "已驳回" : "已采纳"}</span></td>
            <td>${esc(r.reason || "-")}</td>
          </tr>`).join("")
      : `<tr><td colspan="5" style="text-align:center;color:var(--ink-muted)">暂无教练驳回或手工覆写记录</td></tr>`;
  }

  // =========================================================================
  // Render: Tab 4 (Lab Pro: 1000Hz Channel B, RB-YMFDXA, ODE Tapering)
  // =========================================================================
  function renderLabProTab() {
    const wf = state.activeWf;
    const ode = state.liveDiag.ode_tapering;
    $("cap-ode").textContent = ode.summary;
    if (!wf) {
      $("wf-reference").textContent = "本次只有汇总成绩，未保存双板原始波形。";
      $("wf-summary-grid").replaceChildren();
      $("wf-dirty-alert").classList.add("hidden");
      $("cap-mfdxa").className = "decision-caption";
      $("cap-mfdxa").textContent = "待上传双板实测波形。";
      return;
    }

    const em = wf.extracted_metrics;
    const wd = state.waveDecision;
    $("wf-reference").textContent = wd ? `本次波形 · ${wd.today_label} · ${wd.trace.join(" → ")} · ${wd.monitoring.note}`
      : (state.analysis.waveforms.source === "channel_b_raw" && wf === state.analysis.waveforms.current ? "已保存的实测场次" : "模拟或预览数据，未写入运动员分组");
    const cal = wf.calibration;
    const mf = wf.multifractal || {};

    // Dirty check banner for SJ cheat or unstable TTS
    const alertBox = $("wf-dirty-alert");
    const wfIssues = [];
    if (wf.dirty_data_checks && wf.dirty_data_checks.sj_cheat_flag) {
      wfIssues.push(`SJ 预蹲作弊拦截：起跳前出现 ${wf.dirty_data_checks.sj_pre_dip_pct_bw}% BW 反向卸载波谷 (>5% BW)，判定当次 SJ 无效！`);
    }
    if (wf.dirty_data_checks && !wf.dirty_data_checks.tts_stable_end) {
      wfIssues.push("落地测试末端未连续 500ms 收敛至 [0.95BW, 1.05BW]，当次落地稳定试跳无效。");
    }
    if (wfIssues.length) {
      alertBox.classList.remove("hidden");
      alertBox.innerHTML = `<b>通道 B 原始波形生理学硬校验拦截：</b><ul>${wfIssues.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
    } else {
      alertBox.classList.add("hidden");
    }

    const asymTxt = (v) => (v == null ? "—" : `${fmt(Math.abs(v), 2)}%`);
    const cards = [
      { k: "静立基线校准体重", v: cal.bw_kg == null ? "—" : `${fmt(cal.bw_kg, 2)} kg (${fmt(cal.bw_n, 1)} N)`, tag: cal.sigma_quiet_n == null ? "—" : `σ_quiet ${cal.sigma_quiet_n}N` },
      { k: "腾空法 / 冲量法跳高", v: `${fmt(em.cmj_h_ft_cm, 2)} / ${fmt(em.cmj_h_imp_cm, 2)} cm`, tag: em.cmj_ttt_ms == null ? "TTT —" : `TTT ${fmt(em.cmj_ttt_ms, 0)}ms` },
      { k: "P1 / P2 净冲量", v: `${fmt(em.cmj_p1_ns, 1)} / ${fmt(em.cmj_p2_ns, 1)} N·s`, tag: `前 100 ms ${fmt(em.cmj_con_impulse_100ms_ns, 1)}` },
      { k: "离心 / 向心峰值功率", v: `${fmt(em.cmj_ecc_peak_power_w_kg, 1)} / ${fmt(em.cmj_peak_power_w_kg, 1)} W/kg`, tag: `EPF ${fmt(em.cmj_epf_bw, 2)} BW` },
      { k: "双侧分时相不对称度", v: `推进 ${asymTxt(em.cmj_asym_con_pct)} · 制动 ${asymTxt(em.cmj_asym_ecc_pct)}`, tag: `落地 ${asymTxt(em.land_asym_pct)}` },
      { k: "RB-YMFDXA / MBDI 协同风险", v: mf.available ? `${mf.mbdi_score} / 100` : "—", tag: mf.risk_level || "—", alert: mf.risk_level === "HIGH" },
    ];
    $("wf-summary-grid").innerHTML = cards.map((c) => `
      <div class="metric-card ${c.alert ? "is-alert" : ""}">
        <div class="metric-card-top"><span>${esc(c.k)}</span><span class="code-chip ${c.alert ? "is-crimson" : ""}">${esc(c.tag)}</span></div>
        <div class="metric-card-val">${esc(c.v)}</div>
      </div>`).join("");

    $("cap-mfdxa").className = "decision-caption" + (mf.risk_level === "HIGH" ? " is-alert" : "");
    $("cap-mfdxa").textContent = mf.available
      ? `高阶数学护城河诊断：${mf.summary}` + (Math.abs(em.cmj_asym_con_pct) < 5 && mf.risk_level === "HIGH"
        ? " 【降维打击示例：总推进冲量差 <5% 看似对称，但双腿跨尺度微时序已发生显著神经失步！】" : "")
      : "无多重分形结果。";

    $("cap-ode").textContent = ode.summary + `（最小二乘拟合 RMSE = ${ode.fit_rmse}，模型节点 = ${ode.series.observed_points.length} 次）`;
  }

  // =========================================================================
  // Render: Tab 5 (API Contract Table)
  // =========================================================================
  function renderApiContract() {
    if (!state.meta || !state.meta.api_contract) return;
    $("api-contract-tbody").innerHTML = state.meta.api_contract.endpoints.map((ep) => `
      <tr>
        <td><span class="code-chip is-cobalt">${esc(ep.method)}</span></td>
        <td class="mono"><b>${esc(ep.path)}</b></td>
        <td>${esc(ep.desc)}</td>
      </tr>`).join("");
  }

  // =========================================================================
  // Events Binding
  // =========================================================================
  function bindEvents() {
    $("show-standards").addEventListener("click", () => document.querySelector('[data-tab="norms"]').click());
    $("only-measured").addEventListener("change", renderStandards);
    if ($("only-measured-tiers")) $("only-measured-tiers").addEventListener("change", renderStandards);
    // Three tabs, one active athlete and session.
    $("btn-role-coach").addEventListener("click", () => setRole("coach"));
    $("btn-role-visual").addEventListener("click", () => setRole("visual"));
    $("btn-sibling").addEventListener("click", () => setRole(state.role === "coach" ? "visual" : "coach"));
    $("btn-role-lab").addEventListener("click", () => setRole("lab"));
    $("btn-coach-to-lab").addEventListener("click", () => {
      setRole("lab");
      $("show-standards").click();
    });
    $("coach-dim-cards").addEventListener("click", ({ target }) => {
      const card = target.closest("[data-coach-domain]");
      if (!card || !state.analysis) return;
      const domain = card.dataset.coachDomain;
      state.coachMetricDomain = state.coachMetricDomain === domain ? null : domain;
      renderCoachMetrics();
    });
    document.querySelectorAll(".coach-tier-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextTier = btn.dataset.coachTier;
        if (nextTier === state.coachTier) return;
        state.coachTier = nextTier;
        filterCoach(state.coachFilter);
        showToast(`已切换评判标准：${nextTier === "elite" ? "精英高水平组" : "普通训练组（宽区间）"}`);
      });
    });
    for (const view of ["coach", "visual"]) {
      $("btn-" + view + "-image").addEventListener("click", () => {
        const bundle = activeCoachBundle();
        if (!bundle || !state.analysis || state.sandboxDirty || state.role !== view) return;
        try {
          Charts.exportCoachPng(state.analysis, bundle, activeCoachChoice(bundle), view);
        } catch {
          showToast("图片生成失败，请使用打印功能另存为 PDF。", true);
        }
      });
      $("btn-" + view + "-print").addEventListener("click", () => {
        if (state.role !== view || !state.analysis) return;
        if (view === "visual") drawCoachCanvases();
        window.print();
      });
    }
    $("coach-schedule").addEventListener("input", ({ target }) => {
      if (!target.dataset.pct) return;
      const kg = target.valueAsNumber;
      const output = target.closest("details").querySelector("output");
      const weights = target.dataset.pct.split(",").map(percent => Number((kg * Number(percent) / 100).toFixed(1)));
      output.textContent = kg > 0 && weights.every(Number.isFinite) ? "折合 " + weights.join(" 至 ") + " 公斤" : "";
    });
    $("coach-search").addEventListener("input", () => filterCoach(state.coachFilter));
    document.querySelectorAll(".coach-filters button").forEach(button =>
      button.addEventListener("click", () => filterCoach(button.dataset.filter)));
    $("coach-roster").addEventListener("click", event => {
      const button = event.target.closest("[data-coach-ath]");
      if (button) return loadAthlete(button.dataset.coachAth);
    });

    // Theme Toggle
    $("btn-theme-toggle").addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme") || "light";
      const next = cur === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      $("btn-theme-toggle").textContent = next === "dark" ? "浅色模式" : "深色模式";
      renderVisibleCharts();
    });

    // Sport/Position Norm Switcher
    $("norm-select").addEventListener("change", async (e) => {
      state.normOverride = e.target.value;
      await loadAthlete(state.activeAthleteId);
      showToast(`已切换常模库：${e.target.options[e.target.selectedIndex].text}`);
    });

    // Workspace Tabs
    document.querySelectorAll(".tab-btn[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.activeTab = btn.dataset.tab;
        document.querySelectorAll(".tab-btn[data-tab]").forEach((b) => b.setAttribute("aria-selected", String(b === btn)));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("is-active", p.id === `panel-${state.activeTab}`));
        requestAnimationFrame(() => renderVisibleCharts());
      });
    });

    // Live Sandbox Sliders
    ["sb-imtp", "sb-risk", "sb-sdi"].forEach((id) => {
      $(id).addEventListener("input", triggerSandboxDiagnose);
    });
    $("btn-sandbox-reset").addEventListener("click", () => {
      if (!state.analysis) return;
      ++state.simulation;
      clearTimeout(state.sandboxTimer);
      state.sandboxDirty = false;
      state.liveDiag = state.analysis.diagnosis;
      state.livePresc = state.analysis.prescription;
      syncSandboxSlidersFromDiag(state.liveDiag);
      renderAllViews();
      showToast("已还原为当前运动员实测基线数据");
    });

    // PNG Chart Exporters
    document.querySelectorAll("button[data-export-canvas]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!state.analysis) return;
        Charts.exportCanvasPng(btn.dataset.exportCanvas, [state.activeAthleteId, state.analysis.test_date,
          state.analysis.session_id, state.sandboxDirty ? "试算" : ""].filter(Boolean).join("_"));
        showToast("图表高清 PNG 已导出");
      });
    });

    // Report Exports (Clinical HTML/PDF & LaTeX)
    function reportUrl(format) {
      if (!state.analysis || state.sandboxDirty) {
        showToast("请先返回实测记录，再导出报告。", true);
        return null;
      }
      const params = new URLSearchParams({athlete_id: state.analysis.athlete.id, session: state.analysis.session_id,
        tier: state.coachTier, focus: activeCoachChoice(activeCoachBundle())?.choice_id || ""});
      if (state.normOverride) params.set("norm", state.normOverride);
      return "/api/v1/export/" + format + "?" + params;
    }
    if ($("btn-export-squad")) {
      if (API.offline) $("btn-export-squad").hidden = true;
      $("btn-export-squad").addEventListener("click", () => {
        if (API.offline) return;
        const params = new URLSearchParams({ tier: state.coachTier });
        if (window.open) window.open("/api/v1/export/squad_html?" + params, "_blank", "noopener");
      });
    }
    if ($("coach-session-select")) {
      $("coach-session-select").addEventListener("change", (e) => {
        const sid = Number(e.target.value);
        if (sid) loadAthlete(state.activeAthleteId, sid);
      });
    }
    if ($("btn-delete-session")) {
      $("btn-delete-session").addEventListener("click", async () => {
        if (API.offline || !state.analysis || !API.deleteSession) return;
        const { athlete, session_id, test_date } = state.analysis;
        const ok = typeof window.confirm === "function"
          ? window.confirm(`确定删除 ${athlete.name} 在 ${test_date} 的本场测试记录吗？此操作不可撤销。`)
          : true;
        if (!ok) return;
        const res = await API.deleteSession(athlete.id, session_id);
        if (!res.ok) {
          showToast(res.data?.error || "删除场次失败", true);
          return;
        }
        state.activeSessionId = null;
        await refreshSquad();
        if (!state.squad?.roster.length) {
          coachMessage("尚无测试记录，请点击右上方的“录入测试”。");
          showToast("已删除该场次");
          return;
        }
        const nextId = res.data.remaining_sessions > 0 && state.squad.roster.some(r => r.athlete.id === athlete.id)
          ? athlete.id
          : state.squad.roster[0].athlete.id;
        await loadAthlete(nextId);
        showToast("已删除该场测试记录");
      });
    }
    $("btn-export-html").addEventListener("click", () => {
      const url = reportUrl("html");
      if (url) window.open(url, "_blank", "noopener");
    });
    $("btn-export-latex").addEventListener("click", () => {
      const url = reportUrl("latex");
      if (url) window.location.href = url;
    });

    // Save a snapshot of a real session. Simulations and norm previews stay local.
    const doSync = async (syncedBy) => {
      const analysis = state.analysis;
      if (!analysis || state.sandboxDirty || state.normOverride) {
        showToast("请先回到教练看板，确认实测记录后再保存。", true);
        return;
      }
      const { athlete, session_id, diagnosis, prescription, coach_brief, test_date } = analysis;
      $("btn-coach-sync").disabled = $("btn-sync-from-lab").disabled = true;
      try {
        const res = await API.syncPlan({
          athlete_id: athlete.id, session_id, synced_by: syncedBy,
          summary: {
            test_date,
            coach_tier: state.coachTier,
            selected_focus: activeCoachChoice(activeCoachBundle())?.choice_id || coach_brief?.status,
            selected_plan: activeCoachChoice(activeCoachBundle())?.plan || null,
            coach_brief,
            final_weekly_plan: prescription.final_weekly_plan,
            archetype: diagnosis.archetype.code,
            redlines: diagnosis.readiness.coach_redlines,
            ratios: prescription.adjusted_ratios,
          },
        });
        if (!res.ok) throw new Error("save");
        const msg = `${athlete.name} 的安排已保存在本机 · 记录 #${res.data.sync_id}`;
        if (analysis === state.analysis) $("coach-sync-receipt").textContent = msg;
        showToast(msg);
      } catch {
        showToast("未能保存，请检查本地服务后重试。", true);
      } finally {
        $("btn-coach-sync").disabled = $("btn-sync-from-lab").disabled = false;
      }
    };
    $("btn-coach-sync").addEventListener("click", () => doSync("教练看板"));
    $("btn-sync-from-lab").addEventListener("click", () => doSync("专业分析"));

    // Accept All Diffs
    $("btn-accept-all-diff").addEventListener("click", async () => {
      for (const card of state.livePresc.diff_cards) {
        await API.saveDecision({
          athlete_id: state.activeAthleteId,
          session_id: state.analysis.session_id,
          rule_id: card.rule_id,
          status: "accepted",
          reason: "一键全部采纳",
        });
      }
      await loadAthlete(state.activeAthleteId);
      await refreshOverrideAudit();
      showToast("已一键采纳当前球员全部确定性课表覆写");
    });

    // Reject Dialog
    const closeReject = () => $("dlg-reject").close();
    $("btn-close-reject").addEventListener("click", closeReject);
    $("btn-cancel-reject").addEventListener("click", closeReject);
    $("btn-confirm-reject").addEventListener("click", async () => {
      if (!state.pendingRejectRule) return;
      const reason = $("reject-reason-input").value.trim() || "教练临场判断保留原计划";
      const res = await API.saveDecision({
        athlete_id: state.activeAthleteId,
        session_id: state.analysis.session_id,
        rule_id: state.pendingRejectRule,
        status: "rejected",
        reason,
      });
      closeReject();
      if (res.ok) {
        showToast("已驳回该覆写并记录偏好至规则校准库");
        await loadAthlete(state.activeAthleteId);
        await refreshOverrideAudit();
      }
    });

    // Data Ingest Dialog (Channel A Manual + Batch CSV)
    const openIngest = (mode = "manual") => {
      $("entry-strength").open = $("entry-advanced").open = state.role === "lab";
      $("form-manual-ingest").reset();
      $("batch-csv-text").value = "";
      $("batch-csv-file").value = "";
      state.batchCsvFilename = "";
      state.ingestMode = mode;
      $("ingest-dirty-box").classList.add("hidden");
      $("batch-csv-report").innerHTML = "";
      toggleIngestMode(mode);
      $("dlg-ingest").showModal();
    };
    $("btn-open-ingest").addEventListener("click", () => openIngest("manual"));
    $("btn-coach-retest").addEventListener("click", () => {
      if (!state.analysis) return;
      const a = state.analysis.athlete;
      openIngest("manual");
      const form = $("form-manual-ingest").elements;
      form.athlete_id.value = a.id;
      form.athlete_name.value = a.name;
      form.sport_position.value = state.analysis.diagnosis.norm_library.key;
      if (form.sex) form.sex.value = state.analysis.diagnosis.normalized_input.sex || "male";
      form.cmj_protocol.value = state.analysis.diagnosis.normalized_input.cmj_protocol;
      form.cmj_height_method.value = state.analysis.diagnosis.normalized_input.cmj_height_method;
      form.bw_kg.focus();
    });
    $("btn-rail-new").addEventListener("click", () => openIngest("manual"));
    $("btn-rail-wf").addEventListener("click", () => {
      setRole("lab");
      document.querySelector('.tab-btn[data-tab="labpro"]').click();
    });
    $("btn-mode-manual").addEventListener("click", () => toggleIngestMode("manual"));
    $("btn-mode-csv").addEventListener("click", () => toggleIngestMode("csv"));
    $("btn-close-ingest").addEventListener("click", () => $("dlg-ingest").close());
    $("btn-cancel-ingest").addEventListener("click", () => $("dlg-ingest").close());

    // Quick Fill Buttons inside Manual Form
    const setField = (name, val) => {
      const el = document.querySelector(`#form-manual-ingest [name="${name}"]`);
      if (el) el.value = val;
    };
    $("btn-fill-reference").addEventListener("click", () => {
      $("form-manual-ingest").reset();
      Object.entries({ athlete_id:"REF_G", athlete_name:"后卫示例", sport_position:"basketball_guard", bw_kg:80,
        cmj_height_method:"ft", cmj_h_cm:45, cmj_ttt_ms:600, cmj_epf_bw:2.65, cmj_peak_power_w_kg:69, cmj_depth_cm:31,
        cmj_asym_ecc:8, cmj_edrfd_n_s_kg:120, cmj_ecc_peak_power_w_kg:22, cmj_p1_ns:141, cmj_p2_ns:139,
        quartile_p1_median_ns:150, quartile_p2_median_ns:130, baseline_rsi_mod:0.76, baseline_asym_pct:6
      }).forEach(([key, value]) => setField(key, value));
    });
    $("btn-fill-l2").addEventListener("click", () => {
      $("form-manual-ingest").reset();
      setField("bw_kg","79"); setField("cmj_pf_bw","3.45"); setField("cmj_ttt_ms","760");
      setField("athlete_id", "ATH_L2_NEW");
      setField("athlete_name", "吴俊豪·L2场地级");
      setField("imtp_pf_bw", ""); setField("imtp_250_pct", ""); setField("imtp_rfd", "");
      setField("sdi_10_pct", "");
      setField("sq_1rm", "146"); setField("dl_1rm", "176"); setField("pc_1rm", "86");
      setField("cmj_h_cm", "48.0"); setField("sj_h_cm", "42.0"); setField("tts_stable_end", "true");
      showToast("已填充 L2 场地常规级示例（缺 IMTP 与十连跳）");
    });
    $("btn-fill-l3").addEventListener("click", () => {
      $("form-manual-ingest").reset();
      setField("athlete_id", "ATH_D");
      const demo = state.squad?.roster.find(row => row.athlete.id === "ATH_D");
      setField("athlete_name", demo?.athlete.name || "赛季周测示例");
      ["sq_1rm", "dl_1rm", "pc_1rm", "imtp_pf_bw", "imtp_250_pct", "imtp_rfd", "sj_h_cm", "dj30_rsi_ft", "dj30_ct_ms", "dj45_rsi_ft", "dj45_ct_ms", "sldj_l_h_cm", "sldj_l_ct_ms", "sldj_r_h_cm", "sldj_r_ct_ms", "sdi_10_pct", "tts_30_ms", "land_pf_bw"].forEach((k) => setField(k, ""));
      setField("bw_kg", "80.0");
      setField("cmj_h_cm", "47.5"); setField("cmj_pf_bw", "3.30"); setField("cmj_ttt_ms", "840");
      showToast("已填充 L3 赛季周监控示例（仅 CMJ，模拟显著疲劳跌落）");
    });
    $("btn-fill-dirty").addEventListener("click", () => {
      $("form-manual-ingest").reset();
      setField("athlete_id", "ATH_DIRTY_TEST");
      setField("athlete_name", "脏数据拦截测试");
      setField("bw_kg", "80.0");
      setField("sq_1rm", "185");
      setField("imtp_pf_bw", "2.40");
      setField("cmj_h_cm", "45.0");
      setField("sj_h_cm", "51.0");
      setField("tts_stable_end", "false");
      showToast("已填充违背生理学硬约束的伪数据，点击提交测试拦截弹窗");
    });

    // File picker for Batch CSV (supports UTF-8 / UTF-16 / GBK / GB18030)
    $("batch-csv-file").addEventListener("change", async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      state.batchCsvFilename = f.name || "";
      $("batch-csv-text").value = await readTextFile(f);
    });

    // Submit Ingest
    $("btn-submit-ingest").addEventListener("click", async () => {
      $("ingest-dirty-box").classList.add("hidden");
      const submit = $("btn-submit-ingest");
      if (submit.disabled) return;
      submit.disabled = true;
      let committed = false;
      try {
        if (state.ingestMode === "manual") {
          const form = $("form-manual-ingest");
          form.querySelectorAll(":invalid").forEach(el => {
            const group = el.closest("details");
            if (group) group.open = true;
          });
          if (!form.reportValidity()) return;
          const fd = new FormData($("form-manual-ingest"));
          const payload = {};
          for (const [k, v] of fd.entries()) {
            if (v.trim() !== "") payload[k] = v.trim();
          }
          if (state.role !== "lab" && !Array.from(form.querySelectorAll('input[type="number"]'))
              .some(input => input.name !== "bw_kg" && input.value !== "")) {
            $("ingest-dirty-box").classList.remove("hidden");
            $("ingest-dirty-box").textContent = "目前只有体重。请至少补一项实际测试结果，例如跳高。";
            return;
          }
          const res = await API.ingestSummary(payload);
          if (!res.ok && res.data.blocked_by_dirty_gate) {
            const errs = res.data.dirty_data_gate.errors || [];
            $("ingest-dirty-box").classList.remove("hidden");
            $("ingest-dirty-box").innerHTML =
              `<b>请核对以下项目和单位，本次记录尚未保存。</b><ul>${errs.map((e) => `<li><code>${esc(e.code)}</code>：${esc(e.message)}</li>`).join("")}</ul>`;
            showToast("请先修改提示的项目", true);
            return;
          }
          if (res.ok) {
            committed = true;
            $("dlg-ingest").close();
            state.normOverride = null;
            state.coachFilter = "all";
            $("coach-search").value = "";
            await refreshSquad();
            await loadAthlete(res.data.athlete_id);
            showToast("测试记录已保存，当前显示该队员最近一次测试。");
          } else {
            throw new Error(res.data.error || "请核对数据。");
          }
        } else {
          const csvText = $("batch-csv-text").value.trim();
          const dedup = Boolean($("batch-csv-dedup") && $("batch-csv-dedup").checked);
          const res = await API.ingestCsv(csvText, dedup, state.batchCsvFilename || "");
          if (!res.ok) throw new Error(res.data.error || "请检查文件格式。");
          committed = res.data.imported > 0;
          if (res.ok) {
            const d = res.data;
            $("batch-csv-report").innerHTML = `
              <div class="decision-caption" style="margin-bottom:8px;">
                批量导入完成：共 <b>${d.total_rows}</b> 行，成功入库 <b>${d.imported}</b> 行，跳过重复 <b>${d.skipped_duplicates || 0}</b> 行，未导入 <b>${d.blocked}</b> 行。
              </div>
              <table class="data-table">
                <thead><tr><th>行号</th><th>运动员</th><th>结果</th><th>分级</th><th>校验详情</th></tr></thead>
                <tbody>
                  ${d.rows.map((r) => `
                    <tr class="${r.accepted ? "" : "is-row-hit"}">
                      <td class="mono">${r.row}</td>
                      <td>${esc(r.athlete_name)}</td>
                      <td><span class="code-chip ${r.accepted ? "is-teal" : "is-crimson"}">${r.accepted ? "已入库" : "已拦截"}</span></td>
                      <td class="mono">${esc(r.tier)}</td>
                      <td style="font-size:11px;">${r.accepted ? (esc(r.alignment_notes.join("；")) || "生理学硬校验通过") : esc(r.errors.join("；"))}</td>
                    </tr>`).join("")}
                </tbody>
              </table>`;
            await refreshSquad();
            if (d.imported && state.squad?.roster.length) {
              state.normOverride = null;
              state.coachFilter = "all";
              $("coach-search").value = "";
              const first = d.rows.find(row => row.accepted);
              await loadAthlete(first.athlete_id);
            }
            showToast(`批量 CSV 处理完毕：入库 ${d.imported} 条，拦截 ${d.blocked} 条`);
          }
        }
      } catch (error) {
        const msg = committed ? "已保存，页面更新失败。请刷新，避免重复提交。" :
          error instanceof TypeError ? "连接中断，请先刷新核对记录，再决定是否重试。" : error.message;
        $("ingest-dirty-box").classList.remove("hidden");
        $("ingest-dirty-box").textContent = msg;
        showToast(msg, true);
      } finally {
        submit.disabled = false;
      }
    });

    // Channel B Waveform Demos & CSV Upload
    const runWfRequest = async (payload, label) => {
      const request = ++state.waveRequest;
      const current = state.analysis;
      if (!current) return;
      const res = await API.ingestWaveform({ athlete_id: current.athlete.id, sport_position: $("norm-select").value, ...payload }).catch(() => null);
      if (state.analysis !== current || request !== state.waveRequest) return;
      if (!res) return showToast("未收到波形结果，请检查连接。", true);
      if (!res.ok) {
        showToast("1000Hz 波形解析失败: " + (res.data.error || res.status), true);
        return;
      }
      if (res.data.saved_session_id) {
        await refreshSquad();
        await loadAthlete(state.activeAthleteId);
        showToast("波形已保存，已更新个人状态");
        return;
      }
      state.waveDecision = res.data.standards;
      state.activeWf = res.data.waveform;
      renderLabProTab();
      renderVisibleCharts();
      showToast(
        payload.save_to_session
          ? (res.data.save_skipped_reason || "未通过保存条件，请复核波形与数据质量")
          : `预览完成 · ${label}`,
        !!payload.save_to_session
      );
    };
    $("btn-wf-demo-hidden").addEventListener("click", () => runWfRequest({ demo_mode: "hidden_desync", fs: 1000 }, "隐性微时序失步案例 (MBDI 报警)"));
    $("btn-wf-demo-elite").addEventListener("click", () => runWfRequest({ demo_mode: "healthy_elite", fs: 1000 }, "健康精英同步波形"));
    $("btn-wf-demo-sjcheat").addEventListener("click", () => runWfRequest({ demo_mode: "sj_cheat", fs: 1000 }, "SJ 预蹲作弊波形拦截验证"));
    $("wf-csv-input").addEventListener("change", async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      const text = await readTextFile(f);
      const merge = Boolean($("wf-merge") && $("wf-merge").checked);
      const save = $("wf-save").checked || merge;
      $("wf-save").checked = false;
      if ($("wf-merge")) $("wf-merge").checked = false;
      e.target.value = "";
      await runWfRequest({ csv_text: text, save_to_session: save, merge_latest: merge }, f.name);
    });

    // Tab 5: Cloud Black-Box API Sandbox
    document.querySelectorAll("button[data-api-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const p = API_PRESETS[btn.dataset.apiPreset];
        if (p) $("api-req-json").value = JSON.stringify(p, null, 2);
      });
    });
    const sendApiDemo = async (endpoint) => {
      let body;
      try {
        body = JSON.parse($("api-req-json").value);
      } catch (err) {
        showToast("JSON 格式语法错误: " + err.message, true);
        return;
      }
      const res = endpoint === "diagnose" ? await API.diagnose(body) : await API.ingestSummary(body);
      $("api-res-meta").textContent = `HTTP ${res.status} · 往返耗时 ${res.ms} ms · ${res.ok ? "OK" : "INTERCEPTED / ERROR"}`;
      // Show concise commercial API output slice so reviewers immediately see clean structure
      const displayObj = endpoint === "diagnose" && res.ok
        ? {
            api_version: res.data.api_version,
            compute_ms: res.data.compute_ms,
            tier: res.data.diagnosis.tier,
            alignment_log: res.data.diagnosis.alignment_log,
            dirty_data_gate: res.data.diagnosis.dirty_data_gate,
            gates: res.data.diagnosis.gates,
            standards: res.data.diagnosis.standards,
            archetype: res.data.diagnosis.archetype,
            l2_5d24_code: res.data.diagnosis.l2_5d24_code,
            triggered_subtypes: res.data.diagnosis.subtypes.triggered_codes,
            prescription_diff_summary: res.data.prescription.diff_cards.map((c) => ({
              level: c.level,
              rule_id: c.rule_id,
              override: c.trace.override_action,
            })),
          }
        : res.data;
      $("api-res-json").textContent = JSON.stringify(displayObj, null, 2);
      if (endpoint === "ingest" && res.ok) await refreshSquad();
    };
    $("btn-api-send-diag").addEventListener("click", () => sendApiDemo("diagnose"));
    $("btn-api-send-ingest").addEventListener("click", () => sendApiDemo("ingest"));

    // Window resize redraw
    let resizeTimer = null;
    window.addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => renderVisibleCharts(), 120);
    });
  }

  function setRole(role) {
    if (state.role === role) return;
    const previous = state.role;
    state.role = role;
    document.documentElement.dataset.view = role;
    const names = { coach: "教练看板", visual: "数据可视化", lab: "专业分析" };
    document.title = (API.offline ? "离线副本 · " : "力台数据解读工作台 · ") + names[role];
    for (const key of Object.keys(names)) {
      $("btn-role-" + key).setAttribute("aria-selected", String(key === role));
    }
    $("team-workspace").classList.toggle("hidden", role === "lab");
    $("view-coach").hidden = role !== "coach";
    $("view-visual").hidden = role !== "visual";
    $("view-lab").classList.toggle("hidden", role !== "lab");
    $("team-title").textContent = role === "visual" ? "数据可视化" : "教练决策";
    $("team-subtitle").textContent = role === "visual"
      ? "对照本人上次成绩，查看左右出力、力量和起跳表现。"
      : "先看今天能练什么，再选训练重点和复测目标。";
    $("btn-sibling").textContent = role === "visual" ? "← 返回教练决策" : "查看数据图表 →";
    $("chart-tooltip").style.display = "none";
    if (role === "lab") {
      requestAnimationFrame(renderVisibleCharts);
      return;
    }
    ++state.simulation;
    clearTimeout(state.sandboxTimer);
    if (previous === "lab") {
      state.coachFilter = "all";
      $("coach-search").value = "";
    }
    if (state.normOverride || state.sandboxDirty) {
      state.normOverride = null;
      loadAthlete(state.activeAthleteId);
    } else {
      renderCoachSquad();
      renderCoachSelectedDetail();
    }
  }

  function toggleIngestMode(mode) {
    state.ingestMode = mode;
    $("btn-mode-manual").className = "btn btn-sm" + (mode === "manual" ? " btn-primary" : "");
    $("btn-mode-csv").className = "btn btn-sm" + (mode === "csv" ? " btn-primary" : "");
    $("form-manual-ingest").classList.toggle("hidden", mode !== "manual");
    $("form-csv-ingest").classList.toggle("hidden", mode !== "csv");
    $("btn-submit-ingest").textContent = mode === "manual" ? "检查并保存" : "检查并导入";
  }

  document.addEventListener("DOMContentLoaded", init);
})();

/**
 * Force Plate Biomechanics Workbench — Main Application Controller.
 * Orchestrates:
 *   - Visual comparisons and professional analysis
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
  const CoachTools = window.WorkbenchCoachTools;

  const state = {
    role: "overview",
    coachTier: "regular",
    coachFilter: "all",
    loading: 0,
    simulation: 0,
    squadSeq: 0,
    csvFileSeq: 0,
    activeTab: "charts",
    meta: null,
    squad: null,
    activeAthleteId: "ATH_D",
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
  let monitor;
  async function openFromMonitor(aid, sid, review) {
    state.coachFilter = "all";
    state.normOverride = null;
    $("coach-search").value = "";
    const target = review ? "advisor" : "overview";
    setRole(target);
    await loadAthlete(aid, sid);
    if (state.role !== target || state.analysis?.athlete.id !== aid) return;
    const reviewRow = review && [...$("advisor-review-checklist").querySelectorAll("[data-team-athlete]")]
      .find(el => el.dataset.teamAthlete === aid);
    (reviewRow || $("coach-detail")).scrollIntoView({block:"start"});
    if (reviewRow) reviewRow.focus({preventScroll:true});
  }

  async function init() {
    monitor = window.TeamMonitor.mount($("view-team"), openFromMonitor);
    bindEvents();
    CoachTools?.bind(state, { showToast, loadAthlete, refreshSquad, api: API, offline: API.offline });
    if (window.WorkbenchOffline) {
      window.WorkbenchOffline.bind(() => ({
        athlete: state.analysis?.athlete, teamSize: state.squad?.roster.length,
        selectedSession: state.activeSessionId, testDate: state.analysis?.test_date,
      }), showToast);
    }
    const initialView = new URLSearchParams(location.search).get("view");
    if (initialView === "coach") setRole("visual");
    else if (["team", "progress", "visual", "radar", "advisor", "lab"].includes(initialView)) setRole(initialView);
    window.AthleteOverview.bind(state, showToast, loadAthlete);
    window.ProgressReport?.init({
      onSelectSession: (sid) => {
        if (!API.offline && sid && state.activeAthleteId) loadAthlete(state.activeAthleteId, sid);
      },
      onSelectAthlete: (aid) => {
        if (aid) loadAthlete(aid);
      },
      onRetest: () => $("btn-coach-retest")?.click(),
    });
    const [metaRes, squadRes] = await Promise.all([API.getMeta(), API.getSquad()]).catch(() => []);
    if (!metaRes?.ok || !squadRes?.ok) {
      if (state.role === "team") setRole("overview");
      showWorkspaceMessage("读取失败，请检查本地工作台是否已启动，然后刷新。");
      return;
    }
    if (metaRes.ok) {
      state.meta = metaRes.data;
      if (!API.offline) {
        $("build-label").textContent = state.meta.readonly ? "只读" : "v" + (state.meta.app_version || "4.4");
        document.documentElement.dataset.readonly = String(Boolean(state.meta.readonly));
      }
      $("standards-fields").insertAdjacentHTML("beforeend", Object.entries(state.meta.standard_fields || {}).map(([name, label]) =>
        `<label class="field"><span>${esc(label)}</span><input type="number" step="any" name="${esc(name)}"></label>`).join(""));
      $("overview-fields").insertAdjacentHTML("beforeend", Object.entries(state.meta.overview_fields || {}).map(([name, label]) =>
        `<label class="field"><span>${esc(label)}</span><input type="number" step="any" min="0.00001" name="${esc(name)}"></label>`).join(""));
      for (const k of ["tts_l_ms", "tts_r_ms", "sl_cmj_lsi_pct"]) {
        const input = $("form-manual-ingest").elements.namedItem(k);
        if (input) $("overview-fields").appendChild(input.closest(".field"));
      }
      const dt = new Date();
      $("form-manual-ingest").elements.test_date.defaultValue = new Date(dt - dt.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
      prepareEntry();
      renderApiContract();
    }
    if (squadRes.ok) {
      state.squad = squadRes.data;
      if (state.squad.personal_copy) {
        $("btn-role-team").hidden = true;
        if (state.role === "team") setRole("overview");
      }
      renderCoachSquad();
      renderLabRoster();
      if (state.squad.roster.length && !state.squad.roster.some((r) => r.athlete.id === state.activeAthleteId)) {
        state.activeAthleteId = state.squad.roster[0].athlete.id;
      }
    }
    $("api-req-json").value = JSON.stringify(API_PRESETS.vald_net, null, 2);
    if (!state.squad.roster.length) {
      if (state.role !== "overview") setRole("overview");
      clearAnalysis();
      showWorkspaceMessage(state.meta.readonly ? "当前为只读模式，尚无可查看记录。" : "");
      return;
    }
    await loadAthlete(state.activeAthleteId);
    await refreshOverrideAudit();
  }
  async function refreshSquad() {
    const seq = ++state.squadSeq;
    const res = await API.getSquad();
    if (!res.ok) throw new Error("队伍列表更新失败。");
    if (seq !== state.squadSeq) return;
    state.squad = res.data;
    renderCoachSquad();
    renderLabRoster();
  }

  async function loadAthlete(athleteId, sessionId = null) {
    const request = ++state.loading;
    ++state.simulation;
    clearTimeout(state.sandboxTimer);
    state.pendingRejectTarget = null;
    if ($("dlg-reject")?.open) $("dlg-reject").close();
    if (athleteId !== state.activeAthleteId) {
      state.normOverride = null;
      state.activeSessionId = null;
    }
    if (sessionId !== null) state.activeSessionId = sessionId;
    state.activeAthleteId = athleteId;
    clearAnalysis();
    showWorkspaceMessage("正在读取该队员的测试…");
    renderCoachSquad();
    renderLabRoster();
    const res = await (state.activeSessionId != null ? API.getAthleteAnalysis(athleteId, state.normOverride, state.activeSessionId) : API.getAthleteAnalysis(athleteId, state.normOverride)).catch(() => null);
    if (request !== state.loading) return;
    if (!res?.ok || res.data?.athlete?.id !== athleteId ||
        (state.activeSessionId != null && String(state.activeSessionId) !== String(res.data.session_id))) {
      showWorkspaceMessage("读取失败，请重新选择队员或刷新页面。");
      showToast("无法读取该队员的测试，请重试。", true);
      return;
    }
    if (!state.normOverride) {
      const row = state.squad?.roster.find(r => r.athlete.id === athleteId);
      if (row && res.data.coach_brief && res.data.session_id === row.session_id) {
        row.coach_status = res.data.coach_brief.status;
      }
      renderCoachSquad();
    }
    delete $("view-lab").dataset.wait;
    $("btn-export-html").disabled = $("btn-export-latex").disabled = false;
    state.analysis = res.data;
    const sList = (!API.offline && Array.isArray(res.data.sessions_list)) ? res.data.sessions_list : [];
    if ($("coach-session-select")) {
      $("coach-session-select").hidden = sList.length < 2;
      $("coach-session-select").innerHTML = sList.map((s, idx) =>
        `<option value="${esc(s.id)}">${esc(s.test_date)} ${esc(s.session_time || "")} · #${esc(s.id)} · ${esc(s.tier)}${idx === sList.length - 1 ? "（最新）" : ""}</option>`
      ).join("");
      $("coach-session-select").value = String(res.data.session_id);
    }
    if ($("btn-delete-session")) {
      $("btn-delete-session").hidden = Boolean(API.offline || state.meta?.readonly || !res.data.session_id);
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
    $("sb-imtp-val").textContent = d.imtp_rel == null ? "" : `${imtp.toFixed(2)} BW${d.imtp_is_proxy ? "（估算）" : ""}`;

    const riskPct = Math.round(Math.max(0, Math.min(100, Math.max((asym / 25) * 100, ((tts - 800) / 1100) * 100))));
    $("sb-risk").value = String(riskPct);
    $("sb-risk-val").textContent = readings([["侧差", d.ila_rsi_pct, "%", 1], ["TTS", d.tts_30_ms, " ms", 0]]);

    $("sb-sdi").value = Math.max(4, Math.min(32, sdi)).toFixed(1);
    $("sb-sdi-val").textContent = d.sdi_10_pct == null ? "" : `${sdi.toFixed(1)}%`;

    $("sandbox-status").textContent = state.sandboxDirty ? "沙盘推演中（未改原库）" : "实测基线模式";
    $("sandbox-status").className = "code-chip mono" + (state.sandboxDirty ? " is-amber" : "");
  }

  function triggerSandboxDiagnose() {
    if (!state.analysis) return;
    state.pendingRejectTarget = null;
    if ($("dlg-reject")?.open) $("dlg-reject").close();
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

  function showPanelContent(id, visible) {
    $(id).closest("article").hidden = !visible;
  }

  function readings(items) {
    return items.filter(([, value]) => value != null)
      .map(([label, value, unit = "", digits = 3]) => `${label} ${fmt(value, digits)}${unit}`)
      .join(" · ");
  }

  function renderStandards() {
    const diag = state.liveDiag, f = diag.standards, d = diag.derived;
    if (!f) return;
    const m = f.monitoring, p = f.phase;
    const flag = { RED: "红色预警", ORANGE: "橙色预警", YELLOW: "黄色预警", NORMAL: "未触发预警", REVIEW: "mRSI 下降" };
    const hasGroup = ["GOLD", "PURPLE", "WHITE"].includes(f.group);
    const hasToday = ["GOLD", "PURPLE", "WHITE"].includes(f.today);
    const tiles = [
      [hasGroup && hasToday ? "正式分组 / 当日" : hasGroup ? "正式分组" : "当日调整",
        [hasGroup ? f.label : "", hasToday ? f.today_label : ""].filter(Boolean).join(" / "), diag.norm_library.label, f.today],
      ["mRSI · m/s", d.rsi_mod == null ? "" : fmt(d.rsi_mod), readings([["个人基线", m.baseline]])],
      ["制动冲量侧差", d.cmj_asym_ecc == null ? "" : fmt(d.cmj_asym_ecc, 2) + "%", f.screen + " · 正左负右"],
      ["个人趋势", flag[m.flag], readings([["较基线下降", m.drop_pct, "%", 2]])],
      ["向心分段 · N·s", readings([["P1", p.p1, "", 1], ["P2", p.p2, "", 1]]),
        [p.quartile, p.quadrant].filter(Boolean).join(" · ")],
    ].filter(([, value]) => value);
    const actions = [...(flag[m.flag] ? [m.note] : []), ...f.actions].filter(Boolean);
    if (diag.gates.safety_mahalanobis.veto) {
      actions.unshift("当前暂停高负荷与冲击训练，先核对异常项目。");
    }
    showPanelContent("decision-snapshot", tiles.length || actions.length);
    $("decision-snapshot").innerHTML = `<div class="ref-metrics">${tiles.map(([name,value,info,cls]) =>
      `<div class="${esc(cls || "")}"><span>${esc(name)}</span><strong>${esc(value)}</strong><small>${esc(info)}</small></div>`).join("")}</div>
      <ul class="ref-actions">${actions.map(v => `<li>${esc(v)}</li>`).join("")}</ul>`;

    const phase = readings([["总净冲量", p.total, " N·s"], ["P1/P2", p.ratio]]);
    const trend = readings([["上次 mRSI", m.last], ["相邻下降", m.acute_drop_pct, "%", 2],
      ["制动侧差变化", m.asym_change_pp, " 个百分点", 2]]);
    const trace = hasGroup ? f.trace.filter(step => !step.includes("未测")) : [];
    $("standards-details").innerHTML = `${trace.length ? `<div class="decision-caption">${esc(trace.join(" → "))}</div>` : ""}
      <p class="panel-subtitle">${esc([phase, p.quartile, p.quadrant, trend, "标准版本 " + f.version].filter(Boolean).join(" · "))}</p>`;

    const rows = f.rows.filter(row => row.value != null);
    showPanelContent("standards-rows", rows.length || phase || trend || trace.length);
    $("standards-rows").closest("table").hidden = !rows.length;
    $("standards-rows").innerHTML = rows.map(r =>
      `<tr class="measured"><td>${esc(r.label)} ${esc(r.unit)}</td>
       <td>${fmt(r.value, 4)}</td><td>${esc(r.reference)}</td><td>${esc(r.result)}</td><td>${esc(r.source)}</td></tr>`).join("");

    const benchmarks = (f.tier_benchmarks || []).filter(row => row.value != null);
    const pillClasses = { elite: "is-elite", regular: "is-regular", severe: "is-severe" };
    showPanelContent("tier-benchmarks-tbody", benchmarks.length);
    $("tier-benchmarks-tbody").innerHTML = benchmarks.map(row => `<tr class="measured">
      <td>${esc(row.domain_label)}</td><td><b>${esc(row.label)}</b></td><td>${esc(row.plain_label)}</td>
      <td class="mono">${fmt(row.value, 2)} ${esc(row.unit)}</td>
      <td class="mono">${esc(row.regular_range)}</td><td class="mono">${esc(row.elite_range)}</td>
      <td><span class="tier-pill ${pillClasses[row.grade] ?? "is-below"}">${esc(row.grade_label)}</span></td></tr>`).join("");
  }

  function renderAllViews() {
    if (!state.liveDiag || !state.livePresc) return;
    renderHeaderBanner();
    renderStandards();
    $("lab-import-results").innerHTML = window.AthleteOverview.importPanel(state.analysis.diagnosis, true);
    renderVisualDetail();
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
    if (state.role === "progress") {
      window.ProgressReport?.redraw(state);
      return;
    }
    if (state.role !== "lab") return;

    const diagnosis = state.liveDiag;
    const d = diagnosis.derived;
    const draw = (id, available, render, data = { diagnosis }) => {
      const canvasId = "chart-" + id;
      $(canvasId).closest("[data-chart-panel]").hidden = !available;
      if (available) render(canvasId, data);
    };

    if (state.activeTab === "charts") {
      const waveforms = state.analysis.waveforms;
      const squadPoints = state.squad?.squad_dsi_points || [];
      const hasHopSeries = diagnosis.hop10_detail?.available && diagnosis.hop10_detail.hops.length;
      draw("dsi", d.imtp_rel != null && d.cmj_pf_bw != null, Charts.drawDsiQuadrantChart, {
        diagnosis, squadPoints, ellipse: state.squad?.squad_confidence_ellipse,
        trajectory: state.analysis.trajectory_3, activeAthleteId: state.activeAthleteId,
      });
      draw("imtp", d.imtp_rel != null && !d.imtp_is_proxy, Charts.drawImtpIgnitionChart);
      draw("waveform", waveforms.current?.series, Charts.drawPhaseWaveformChart, { waveforms });
      draw("butterfly", [d.cmj_asym_con, d.cmj_asym_ecc, d.tts_asym, d.ila_rsi_pct].some(v => v != null),
        Charts.drawAsymmetryButterflyChart);
      draw("dj-box", diagnosis.box_curve?.available, Charts.drawDjBoxCurveChart);
      draw("tristate", diagnosis.tri_state?.points?.length, Charts.drawTriStatePhaseChart);
      draw("hop10-phase", hasHopSeries, Charts.drawHop10PhaseDriftChart);
      draw("hop10-decay", hasHopSeries, Charts.drawHop10DecayChart);
      draw("ssc-matrix", d.eur != null && d.cmj_ttt_ms != null, Charts.drawSlowSscMatrixChart,
        { diagnosis, squadPoints, activeAthleteId: state.activeAthleteId });
      draw("chain-bilateral", [d.sq_rel, d.dl_rel, d.pc_rel, d.dj30_rsi_ft, d.sl_l_rsi, d.sl_r_rsi, d.bld_h_pct].some(v => v != null),
        Charts.drawChainBilateralChart);
      updateChartCaptions();
    } else if (state.activeTab === "norms") {
      draw("bullet", diagnosis.z_profile?.items.some(item => item.z_score != null), Charts.drawBulletZChart);
      draw("sensitivity", diagnosis.sensitivity?.mass_curve?.[0]?.imtp_rel != null && !d.imtp_is_proxy, Charts.drawSensitivityChart);
    } else if (state.activeTab === "prescription") {
      const gb = diagnosis.gates.bayesian_fatigue;
      draw("bayesian", gb.rsimod_bayes?.available, Charts.drawBayesianFatigueChart);
      $("cap-bayesian").className = "decision-caption" + (gb.triggered ? " is-alert" : "");
      const rd = diagnosis.readiness;
      $("cap-bayesian").textContent = (gb.available && gb.posterior_prob_pct != null)
        ? `同协议近期波动探索分 ${gb.posterior_prob_pct}%（研究参考，不单独触发自动减量） · 当日容量 ×${rd.volume_coeff.toFixed(2)} · 强度 ×${rd.intensity_coeff.toFixed(2)}。已设个人基线时以实测监测为准。`
        : `同协议历史不足 3 场，暂不计算近期波动探索分 · 当日容量 ×${rd.volume_coeff.toFixed(2)} · 强度 ×${rd.intensity_coeff.toFixed(2)}。`;
    } else if (state.activeTab === "labpro") {
      const wf = state.activeWf;
      const mf = wf?.multifractal;
      const ode = diagnosis.ode_tapering;
      draw("dualplate", wf?.series, Charts.drawDualPlateWaveformChart, { wf });
      draw("mfdxa-rho", mf?.available, Charts.drawMfdxaRhoChart, { mf });
      draw("mfdxa-hurst", mf?.available, Charts.drawMfdxaHurstChart, { mf });
      draw("ode", ode?.series && !ode.illustrative, Charts.drawOdeTaperingChart, { ode });
    }
  }

  // =========================================================================
  // Render: Visual Comparisons
  // =========================================================================
  function athleteTierInfo(row) {
    const tags = row.coach_tags;
    return tags?.[state.coachTier] || { primary: row.coach_status, keys: [], count: 0 };
  }

  const rosterBadges = {
    asymmetry: "左右不均衡",
    strength: "绝对力量弱",
    elasticity: "力量转化与弹性弱",
    balanced: "三项达标",
  };

  function matchesCoachFilter(row, filterKey) {
    if (filterKey === "all") return true;
    const info = athleteTierInfo(row);
    return (info.keys || []).includes(filterKey) || info.primary === filterKey;
  }

  function coachMessage(message) {
    $("coach-detail").classList.toggle("hidden", Boolean(message) || !state.analysis);
    $("coach-wait").classList.toggle("hidden", !message);
    $("coach-wait").textContent = message;
    $("welcome").hidden = Boolean(message || state.analysis || state.squad?.roster.length || state.meta?.readonly || API.offline);
  }

  function showWorkspaceMessage(message) {
    $("view-lab").dataset.wait = message;
    coachMessage(message);
  }

  function clearAnalysis() {
    state.analysis = state.liveDiag = state.livePresc = state.activeWf = state.waveDecision = null;
    state.sandboxDirty = false;
    $("btn-export-html").disabled = $("btn-export-latex").disabled = true;
  }

  function renderCoachSquad() {
    if (!state.squad) return [];
    if (state.role === "team") monitor.render(state.squad);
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

    const shortVerdict = {
      improved: "进步",
      slight_up: "微升",
      stable: "稳定",
      mixed: "有升有降",
      caution: "略回落",
      regressed: "退步",
    };
    $("coach-roster").innerHTML = rows.map((row) => {
      const a = row.athlete;
      const info = athleteTierInfo(row);
      const label = rosterBadges[info.primary];
      const badge = label && info.count >= 2 ? `${label}·${info.count}项` : label;
      const psum = row.progress_summary;
      const pTag = psum && psum.session_count >= 2 && shortVerdict[psum.verdict_key]
        ? ` · ${psum.session_count}次${shortVerdict[psum.verdict_key]}`
        : "";
      return `<button type="button" data-coach-ath="${esc(a.id)}" data-status="${esc(info.primary)}" aria-pressed="${a.id === state.activeAthleteId}">
        <span class="coach-roster-top"><strong>${esc(a.name)}</strong>${badge ? `<span class="coach-badge">${esc(badge)}</span>` : ""}</span>
        <small>${esc(a.jersey || a.id)} · ${esc(row.test_date)}${esc(pTag)}</small>
      </button>`;
    }).join("");
    return rows;
  }

  function filterCoach(key) {
    state.coachFilter = key;
    const rows = renderCoachSquad();
    if (!rows.length) {
      if (state.role === "advisor" && state.analysis) renderVisualDetail();
      else coachMessage(state.squad?.roster.length ? "当前筛选下没有匹配的运动员。" : "");
    } else if (!rows.some((row) => row.athlete.id === state.activeAthleteId) || !state.analysis) {
      return loadAthlete(rows[0].athlete.id);
    } else {
      renderVisualDetail();
      requestAnimationFrame(drawCoachCanvases);
    }
  }

  function activeCoachBundle() {
    const brief = state.analysis?.coach_brief;
    if (!brief || !brief.valid || !brief.tiers) return null;
    return brief.tiers[state.coachTier] || brief.tiers.regular || null;
  }

  function drawCoachCanvases() {
    if (state.role !== "visual" || $("coach-detail").classList.contains("hidden")) return;
    const bundle = activeCoachBundle();
    if (!bundle) return;
    const byKey = Object.fromEntries(bundle.dimensions.map((d) => [d.key, d]));
    if (Charts.hasVisualData(byKey.asymmetry)) {
      Charts.drawCoachAsymmetryChart("chart-coach-asym", {
        visual: byKey.asymmetry.visual,
        tierMode: state.coachTier,
      });
    }
    if (Charts.hasVisualData(byKey.strength)) {
      Charts.drawCoachStrengthChart("chart-coach-str", {
        visual: byKey.strength.visual,
        tierMode: state.coachTier,
      });
    }
    if (Charts.hasVisualData(byKey.elasticity)) {
      Charts.drawCoachElasticityChart("chart-coach-elas", {
        visual: byKey.elasticity.visual,
        tierMode: state.coachTier,
      });
    }
  }


  function rankPillClass(dim) {
    if (dim.level === "severe") return "is-severe";
    return dim.is_shortcoming ? "is-moderate" : "is-ok";
  }

  function renderVisualDetail() {
    if (!state.analysis || state.role === "lab" || state.role === "team" || state.normOverride) return;
    const { athlete: a, coach_brief: brief, test_date: date } = state.analysis;
    if (state.role !== "advisor" && !$("coach-roster").querySelector('[aria-pressed="true"]')) {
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
    const {data_origin, diagnosis, snapshot_meta, channel, waveforms} = state.analysis;
    const n = diagnosis.normalized_input || {};
    const source = ({demo:"模拟数据",production:"正式记录",research:"科研数据",unverified_legacy:"历史记录待核对"})[data_origin] || "来源未记";
    const method = key => ({ft:"腾空法",impulse:"冲量法"})[n[key + "_height_method"]] || "测法未记";
    const protocol = ({akimbo:n.cmj_protocol_explicit ? "叉腰" : "默认叉腰",arms:"摆臂",single:"单脚"})[n.cmj_protocol] || "动作未记";
    const basis = waveforms?.current ? "含原始波形" : channel === "B" ? "波形未附" : "汇总数据";
    const evidence = [
      ["记录来源", source + " · " + basis],
      ["测力设备", n.device_model || "未注明"], ["算法版本", n.algorithm_version || "未注明"],
      ["计算依据", snapshot_meta?.version_badge || state.analysis.rule_version || "版本未记"],
      ["性别常模", ({male:"男子",female:"女子"})[n.sex] || "未注明，不合并比较"],
    ];
    const methods = [];
    if (n.cmj_h_m != null) methods.push("CMJ " + protocol + " · " + method("cmj"));
    if (n.sj_h_m != null) methods.push("SJ " + method("sj"));
    if (methods.length) evidence.push(["跳高口径", methods.join(" / ")]);
    if (methods.some(m => m.includes("测法未记"))) evidence.push(["分组限制", "测法未记的跳高不参与队伍比较"]);
    $("session-basis").textContent = [basis, ...methods].join("　");
    $("session-evidence").innerHTML = evidence.map(([k,v]) =>
      `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("");
    $("coach-meta").textContent = [
      a.team,
      data_origin !== "production" ? source : "",
      "场次 #" + state.analysis.session_id + (state.analysis.session_time ? " · " + state.analysis.session_time : ""),
      (state.analysis.historical || (state.analysis.sessions_list?.length && state.analysis.sessions_list.at(-1).id !== state.analysis.session_id) ? "所选场次 " : "最近测试 ") + date,
      date === today ? "今日记录" : "历史测试记录，训练前请核对当日身体状态",
      state.analysis.skipped_sessions ? "有 " + state.analysis.skipped_sessions + " 条历史记录未通过校验，已排除" : "",
    ].filter(Boolean).join("  ·  ");

    const bundle = activeCoachBundle();
    const dimensions = bundle?.dimensions || [];
    $("visual-tier").textContent = bundle ? bundle.tier_label + " · 本次实测" : "本次成绩";
    const facts = brief.facts || [];
    $("coach-facts").innerHTML = facts.map(([key, value]) =>
      `<div><dt>${esc(key)}</dt><dd>${esc(value)}</dd></div>`).join("");

    const comparison = brief.comparison;
    $("coach-comparison").hidden = !comparison?.pairs?.length;
    if (comparison?.pairs?.length) {
      $("coach-comparison").innerHTML = `同一测法 · 对比 ${esc(comparison.date)}` +
        comparison.pairs.map(p => `<span>${esc(p.label)}　${esc(p.before)} → <b>${esc(p.now)}</b>（${esc(p.change)}）</span>`).join("");
    }
    if (state.role === "overview") window.AthleteOverview.render(state);
    else if (state.role === "progress") window.ProgressReport?.render(state);
    else if (state.role !== "visual") CoachTools?.render(state);
    $("coach-vis-section").hidden = !dimensions.some(Charts.hasVisualData);
    $("btn-visual-image").disabled = !bundle;
    for (const key of ["asymmetry", "strength", "elasticity"]) {
      const dim = dimensions.find(item => item.key === key);
      $("coach-vis-card-" + key).hidden = !Charts.hasVisualData(dim);
      const badge = $("vis-badge-" + key);
      badge.hidden = !dim?.measurable;
      if (!badge.hidden) {
        badge.className = "coach-rank-pill " + rankPillClass(dim);
        badge.textContent = dim.priority_rank ? `短板顺位 #${dim.priority_rank} · ${dim.level_label}` : dim.level_label;
      }
    }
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
      const metrics = readings([["DSI", r.key_metrics.dsi, "", 2], ["体重", r.key_metrics.bw_kg, " kg"]]);
      const vetoTag = r.gates.p0_any_veto ? `<span style="color:var(--crimson);font-weight:700;">P0锁</span>` : "";
      return `
        <button type="button" class="roster-item${active}" data-lab-ath="${esc(r.athlete.id)}">
          <div class="roster-row-top">
            <span class="roster-name">
              ${r.gates.p0_any_veto ? '<span class="traffic-dot RED"></span>' : ""}
              <span>${esc(r.athlete.name)}</span>
            </span>
            <span class="code-chip">${esc(r.tier.tier)}</span>
          </div>
          <div class="roster-meta">
            <span>${esc(metrics)}</span>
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
    const trendFlag = diag.standards?.monitoring.flag;
    const red = rd.light === "RED";
    const observedWarning = gateA.warning || gateB.triggered || ["REVIEW", "YELLOW", "ORANGE", "RED"].includes(trendFlag);
    bar.hidden = !red && !observedWarning && !gateA.complete;
    bar.className = "safety-lock-bar " + (red ? "is-veto" : observedWarning ? "is-warn" : "is-pass");
    const reason = gateA.reasons[0] || (observedWarning || red
      ? rd.coach_redlines.find(line => !/待补|待复核|未齐|补测后再分组/.test(line)) : "");
    $("safety-lock-text").textContent = [
      red ? "暂缓高负荷" : observedWarning ? "实测指标预警" : "已测指标未触发限制",
      reason,
    ].filter(Boolean).join(" · ");
    $("safety-lock-metrics").textContent = [
      gateA.complete ? "D² = " + gateA.d_m2 : "",
      ["GOLD", "PURPLE", "WHITE"].includes(diag.standards?.today) ? "CMJ " + diag.standards.today_label : "",
      (gateB.available && gateB.posterior_prob_pct != null) ? "波动探索分 " + gateB.posterior_prob_pct + "%" : "",
    ].filter(Boolean).join(" | ");

    $("diag-arch-code").textContent = arch.code;
    $("diag-arch-name").textContent = arch.name + (arch.frozen_l3 ? " [L3 冻结继承]" : "");
    $("diag-tier-badge").textContent = diag.tier.label;
    $("diag-tier-badge").className = "code-chip " + (diag.tier.tier === "L1" ? "is-teal" : "is-amber");
    $("diag-l2-code").textContent = diag.l2_5d24_code.code;
    $("diag-l2-code").title = diag.l2_5d24_code.desc;
    $("diag-dsi-readout").textContent = readings([["DSI", d.dsi], ["BCR", d.bcr],
      ["IMTP", d.imtp_rel, " BW" + (d.imtp_is_proxy ? "（代理）" : "")]]);
    $("diag-dsi-readout").hidden = !$("diag-dsi-readout").textContent;
    $("diag-bw-date").textContent = `BW ${d.bw_kg} kg (${d.bw_n} N) · ${diag.normalized_input.test_date}`;
    $("diag-bottleneck").textContent = `核心生理瓶颈：${arch.bottleneck}（${arch.note}）`;

    // Gate & Triggered Subtypes Pills (pulled from unified sex-specific tier_benchmarks)
    const tbMap = Object.fromEntries((diag.standards?.tier_benchmarks || []).map(b => [b.key, b]));
    const rfdiEli = tbMap.rfdi_pct?.elite_bounds?.[0] ?? 82;
    const rfdReg = tbMap.rfd_bw_s?.regular_bounds?.[0] ?? 10;
    const sdiReg = tbMap.sdi_10_pct?.regular_bounds?.[1] ?? 16;
    const pills = [
      {
        txt: d.eta_250 == null ? "" : `250ms 兑现率 ${d.eta_250}% · 目标 ≥${rfdiEli}%`,
        cls: d.eta_250 != null && d.eta_250 < rfdiEli ? "is-fail" : "is-ok",
      },
      {
        txt: d.rfd_bw_s == null ? "" : `相对 RFD ${d.rfd_bw_s} BW/s · 参考 ≥${rfdReg}`,
        cls: d.rfd_bw_s != null && d.rfd_bw_s < rfdReg ? "is-warn" : "is-ok",
      },
      {
        txt: readings([["单腿叉腰失衡", d.ila_rsi_pct, "%"], ["30cm TTS", d.tts_30_ms, " ms"]]),
        cls: gateA.veto ? "is-fail" : (gateA.warning ? "is-warn" : "is-ok"),
      },
      {
        txt: readings([["十连跳衰减 SDI₁₀", d.sdi_10_pct, "%"]]),
        cls: (d.sdi_10_pct || 0) > sdiReg ? "is-warn" : "is-ok",
      },
    ];
    diag.subtypes.triggered.forEach((st) => {
      pills.push({
        txt: `${st.code} · ${st.short} [${st.priority}]`,
        cls: st.priority === "P0" ? "is-fail" : "is-warn",
      });
    });
    $("gate-telemetry-strip").innerHTML = pills.filter(p => p.txt)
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
    const dsiLabel = d.imtp_is_proxy ? "IMTP 为代理值，暂不按 DSI 分档。" : d.dsi < .6 ? "侧重快速与弹道发力。" : d.dsi > .8 ? "侧重最大力量。" : "0.60–0.80，维持当前方向。";
    $("cap-dsi").textContent = d.dsi == null ? "" : `DSI ${fmt(d.dsi)} · ${dsiLabel} 当日安排以保护条件为先。`;
    $("cap-imtp").textContent = readings([["100 ms 力", d.imtp_f100_n, " N", 1],
      ["250 ms 力", d.imtp_f250_n, " N", 1], ["0–100 ms RFD", d.imtp_rfd_100, " N/s", 1]]);

    // Cap 3: Phase Waveform
    const tttDiff = wf.ttt_delta_ms;
    const brkDiff = wf.braking_impulse_delta_ns;
    $("cap-waveform").className = "decision-caption" + (tttDiff > 45 ? " is-alert" : "");
    $("cap-waveform").textContent = !wf.current ? "" : !wf.pb_baseline ? "本次为实测曲线。暂无同测法的历史实测曲线可对比。"
      : `与 ${wf.pb_date} 的实测最佳跳高场次相比，起跳耗时差 ${fmt(tttDiff,1)} ms，制动净冲量差 ${fmt(brkDiff,1)} N·s。`;
    $("cap-butterfly").textContent = gateA.reasons.join(" · ") || (gateA.warning ? "侧差或落地表现出现异常。" : gateA.complete ? "已测项目未触发预警线。" : "");
    $("cap-dj").textContent = bc.optimal_box_cm == null ? "" :
       `实测候选中 FT/CT 最高的合格档为 ${bc.optimal_box_cm} cm（FT/CT ${fmt(bc.optimal_rsi)}，触地 ${fmt(bc.optimal_ct_ms,1)} ms）。`;

    // Cap 6: 30cm Tri-State Phase Space
    const tbMapC = Object.fromEntries((diag.standards?.tier_benchmarks || []).map(b => [b.key, b]));
    const djEliC = tbMapC.dj30_rsi_ft?.elite_bounds?.[0] ?? 2.45;
    const eurLoC = tbMapC.eur?.regular_bounds?.[0] ?? 1.06;
    const eurHiC = tbMapC.eur?.regular_bounds?.[1] ?? 1.28;
    const usrRegC = tbMapC.usr?.regular_bounds?.[0] ?? 0.48;
    const fragile = (d.dj30_rsi_ft || 0) >= djEliC && (d.tts_30_ms || 0) > 1300;
    $("cap-tristate").className = "decision-caption" + ((fragile || (d.usr != null && d.usr < usrRegC)) ? " is-alert" : "");
    $("cap-tristate").textContent = readings([["30 cm DJ FT/CT", d.dj30_rsi_ft], ["单腿弱侧保有率", d.usr], ["落地 TTS", d.tts_30_ms, " ms"]]);
    $("cap-hop10").textContent = h10.available ? `刚度衰减 ${fmt(h10.sdi_10_pct)}% · 实测拐点 ${h10.inflection_k ?? "未见"}` : "";
    $("cap-hop10-decay").textContent = h10.available ?
      `触地 <250 ms 共 ${h10.fast_count} 次（不足 5 次不计分） · FT/CT ${fmt(h10.rsi_10_5)} · H/CT ${fmt(h10.rsi_10_5_jh)} m/s。` : "";
    $("cap-ssc").className = "decision-caption" + (d.eur != null && (d.eur < eurLoC || d.eur > eurHiC) ? " is-alert" : "");
    $("cap-ssc").textContent = d.eur == null ? "" : `EUR ${fmt(d.eur)} · ${d.eur > eurHiC ? "偏高（超平衡区，复核静蹲起动）" : d.eur < eurLoC ? "偏低（侧重快速及反应力量）" : "平衡区间内，维持当前方向"} · 起跳耗时 ${fmt(d.cmj_ttt_ms)} ms。`;

    // Cap 10: Anterior-Posterior & Bilateral Deficit
    const chainWarn = (d.apr != null && (d.apr > 0.93 || d.apr < 0.74)) || (d.usr != null && d.usr < usrRegC);
    $("cap-chain").className = "decision-caption" + (chainWarn ? " is-alert" : "");
    $("cap-chain").textContent = readings([["深蹲/硬拉 APR", d.apr], ["双侧差 BLD", d.bld_h_pct, "%"], ["单双腿比 UBR", d.ubr_rsi]]);
  }

  // =========================================================================
  // Render: Tab 2 (Normative Bullet, Mass Exchange, 11-Metric Ledger, 14-Subtype Audit)
  // =========================================================================
  function renderMetricsLedgerAndSubtypes() {
    const diag = state.liveDiag;
    const d = diag.derived;
    const ft = diag.formula_traces;
    $("bullet-norm-subtitle").textContent = "同协议历史基线不含本次 · 不对称、衰减、TTS 反向计分";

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

    // 11-Metric + Derived White-Box Ledger (sex-stratified via tier_benchmarks)
    const n = diag.normalized_input;
    const tbL = Object.fromEntries((diag.standards?.tier_benchmarks || []).map(b => [b.key, b]));
    const sqRegL = tbL.sq_rel?.regular_bounds?.[0] ?? 1.50;
    const eurLoL = tbL.eur?.regular_bounds?.[0] ?? 1.06;
    const eurHiL = tbL.eur?.regular_bounds?.[1] ?? 1.28;
    const djCtRegL = tbL.dj30_ct_ms?.regular_bounds?.[1] ?? 235;
    const sdiRegL = tbL.sdi_10_pct?.regular_bounds?.[1] ?? 16;
    const tiles = [
      { k: "1. 深蹲 1RM / SQ_rel", values: [["1RM", n.sq_1rm, " kg"], ["SQ_rel", d.sq_rel, " BW"]], f: "SQ_1RM / BW_kg", warn: d.sq_rel != null && d.sq_rel < sqRegL },
      { k: "2. 硬拉 1RM / APR", values: [["1RM", n.dl_1rm, " kg"], ["APR", d.apr]], f: ft.apr || "SQ / DL", warn: d.apr != null && (d.apr > 0.93 || d.apr < 0.74) },
      { k: "3. 悬挂高翻 / BCR", values: [["高翻", n.pc_1rm, " kg"], ["BCR", d.bcr]], f: ft.bcr || "PC / SQ", warn: d.bcr != null && d.bcr < 0.60 },
      { k: "4. IMTP 峰值力", values: [[d.imtp_is_proxy ? "IMTP（L2 回归代理）" : "IMTP", d.imtp_rel, " BW"], ["η250", d.eta_250, "%"]], f: ft.imtp_rel || "PF_IMTP / BW_N" },
      { k: "5. CMJ / DSI 组成", values: [["CMJ跳高", d.cmj_h_cm, " cm"], ["CMJ峰值力", d.cmj_pf_bw, " BW"], [d.imtp_is_proxy ? "DSI（代理估算）" : "DSI（实测比）", d.dsi]], f: ft.dsi || "PF_CMJ / PF_IMTP（中性画像，需结合绝对表现）", warn: !d.imtp_is_proxy && d.dsi != null && (d.dsi < 0.60 || d.dsi > 0.80) },
      { k: "6. SJ / EUR 组成", values: [["CMJ", d.cmj_h_cm, " cm"], ["SJ", d.sj_h_cm, " cm"], ["EUR", d.eur]], f: ft.eur || "H_CMJ / H_SJ（中性区间，非越大越好）", warn: d.eur != null && (d.eur > eurHiL || d.eur < eurLoL) },
      { k: "CMJ-RSImod / TTT", values: [["mRSI", d.rsi_mod, " m/s"], ["TTT", d.cmj_ttt_ms, " ms"]], f: ft.rsi_mod || "H_CMJ / TTT", warn: diag.standards?.group === "WHITE" },
      { k: "7. 30cm 跌落跳", values: [["RSI", d.dj30_rsi_ft], ["CT", d.dj30_ct_ms, " ms"]], f: ft.dj30_rsi_ft || "FT / CT", warn: d.dj30_ct_ms != null && d.dj30_ct_ms > djCtRegL },
      { k: "8. 45cm 高箱 DJ / Γ", values: [["RSI", d.dj45_rsi_ft], ["Γ", d.gamma_dj]], f: ft.gamma_dj || "RSI_45 / RSI_30", warn: d.gamma_dj != null && d.gamma_dj < 0.88 },
      { k: "9. 叉腰单腿跌落跳", values: [["失衡", d.ila_rsi_pct, "%"], ["USR", d.usr]], f: ft.ila_rsi || "|L-R|/max", alert: d.ila_rsi_pct != null && d.ila_rsi_pct > 15 },
      { k: "10. 十连跳叉腰刚度", values: [["K_rel", d.k_rel, " BW/m"], ["SDI₁₀", d.sdi_10_pct, "%"]], f: ft.sdi_10 || "Morin 弹簧刚度模型", warn: d.sdi_10_pct != null && d.sdi_10_pct > sdiRegL },
      { k: "11. 30cm 落地 TTS", values: [["TTS", d.tts_30_ms, " ms"], ["冲击", d.land_pf_bw, " BW"]], f: ft.tts_30 || "连续500ms稳态通道", alert: d.tts_30_ms != null && d.tts_30_ms > 1300 },
    ];
    const measured = tiles.filter(m => m.values.some(([, value]) => value != null));
    showPanelContent("metrics-ledger-grid", measured.length || diag.alignment_log?.length);
    $("metrics-ledger-grid").innerHTML = measured.map(m => `
      <div class="metric-card ${m.alert ? "is-alert" : (m.warn ? "is-warn" : "")}" title="${esc(m.f)}">
        <div class="metric-card-top"><span>${esc(m.k)}</span></div>
        <div class="metric-card-val">${esc(readings(m.values))}</div>
        <div class="metric-card-formula">${esc(m.f)}</div>
      </div>`).join("");

    const alog = diag.alignment_log || [];
    $("alignment-count-chip").textContent = `口径对齐日志: ${alog.length} 条`;
    $("alignment-log-box").textContent = alog.length ? "口径自动清洗记录：" + alog.join(" ｜ ") : "口径检查：所有输入字段均已对齐标准 SI 总力 / RSI_FT 口径。";

    // 14-Subtype Boolean Truth Table
    const subtypes = diag.subtypes.all_14.filter(row => row.triggered || !/未测|—/.test(row.observed));
    showPanelContent("subtypes-audit-tbody", subtypes.length);
    $("subtypes-audit-tbody").innerHTML = subtypes.map((s) => `
      <tr class="${s.triggered ? "is-row-hit" : ""}">
        <td><span class="code-chip ${s.triggered ? "is-crimson" : ""}">${s.triggered ? "TRUE · 命中" : "FALSE"}</span></td>
        <td class="mono"><b>${esc(s.code)}</b></td>
        <td><span class="code-chip ${s.priority === "P0" ? "is-crimson" : "is-cobalt"}">${esc(s.priority)}</span></td>
        <td><b>${esc(s.name)}</b><br><span class="panel-subtitle">${esc(s.dimension)}</span></td>
        <td class="mono" style="font-size:11px;">${esc(s.formula_doc)}</td>
        <td class="mono" style="font-size:11px;">${esc(s.observed.split(", ").filter(value => !/未测|—/.test(value)).join(", "))}</td>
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

    const sc = p.summary_counts || {};
    const DECISION_META = {
      pending: { label: "待确认", chip: "" },
      accepted: { label: "已采纳", chip: "is-teal" },
      modified: { label: "修改后采用", chip: "is-cobalt" },
      rejected: { label: "已驳回", chip: "is-amber" },
    };
    const countsBanner = `<div class="decision-caption" style="margin-bottom:8px;">` +
      `可确认建议 ${sc.actionable_rules ?? 0} 条 · 待确认 ${sc.pending ?? 0} · 已采纳 ${sc.accepted ?? 0} · 已驳回 ${sc.rejected ?? 0} · ` +
      `已处理率 ${esc(sc.handled_rate_display || "暂无数据")} · 原样采纳率 ${esc(sc.acceptance_rate_display || "暂无数据")} ` +
      `（下方课表仅写入已采纳项与强制安全保护）</div>`;

    // White-Box Attribution Trace Cards
    $("diff-cards-container").innerHTML = countsBanner + p.diff_cards.map((c) => {
      const decStatus = c.coach_decision || "pending";
      const accepted = decStatus === "accepted";
      const rejected = decStatus === "rejected";
      const dMeta = DECISION_META[decStatus] || DECISION_META.pending;
      const patchCls = c.severity === "veto" ? "patch-veto" : "patch-add";
      const kind = c.card_kind || (c.actionable === false ? "informational" : "actionable");
      let statusChipHtml = "";
      if (kind === "mandatory_hold") {
        statusChipHtml = `<span class="code-chip is-crimson">强制保护 · 复测解除后恢复</span>`;
      } else if (kind === "informational") {
        statusChipHtml = `<span class="code-chip">状态告知 · 不计入采纳分母</span>`;
      } else if (c.stale_prior_decision) {
        statusChipHtml = `<span class="code-chip is-amber">输入已变更 · 旧决定过期需重新确认</span>`;
      } else if (rejected) {
        statusChipHtml = `<span class="code-chip is-amber">已驳回：${esc(c.coach_reason || "保留原计划")}</span>`;
      } else {
        statusChipHtml = `<span class="code-chip ${dMeta.chip}">${esc(dMeta.label)}</span>`;
      }
      const actionBtnsHtml = kind === "actionable"
        ? `<div style="display:flex;gap:6px;">
             <button type="button" class="btn btn-sm ${accepted ? "btn-teal" : ""}" data-diff-accept="${esc(c.rule_id)}">${accepted ? "已采纳" : "采纳"}</button>
             <button type="button" class="btn btn-sm ${rejected ? "btn-danger" : ""}" data-diff-reject="${esc(c.rule_id)}" data-diff-title="${esc(c.title)}">${rejected ? "已驳回" : "驳回"}</button>
           </div>`
        : "";
      return `
        <div class="diff-card sev-${esc(c.severity)} ${rejected ? "is-rejected" : ""}">
          <div class="diff-head">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span class="code-chip ${c.level === "P0" ? "is-crimson" : "is-cobalt"}">${esc(c.level)}</span>
              <strong>${esc(c.title)}</strong>
              <span class="code-chip mono">${esc(c.status_tag)}</span>
              ${statusChipHtml}
            </div>
            ${actionBtnsHtml}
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
            <div class="${patchCls}">+ 推荐调整预览：${esc(c.trace.override_action)} 【${esc(c.trace.params_badge)}】</div>
          </div>
        </div>`;
    }).join("");

    // Bind Accept / Reject buttons
    $("diff-cards-container").querySelectorAll("button[data-diff-accept]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (API.offline || state.sandboxDirty || !state.analysis) {
          showToast("沙盘推演或只读模式下不可修改实测处方，请先还原实测基线数据。", true);
          return;
        }
        const targetAid = state.analysis.athlete.id;
        const targetSid = state.analysis.session_id;
        const res = await API.saveDecision({
          athlete_id: targetAid,
          session_id: targetSid,
          rule_id: btn.dataset.diffAccept,
          status: "accepted",
          reason: "教练确认采纳建议",
        });
        if (res.ok) {
          showToast("已确认采纳该条建议并更新已确认课表");
          await loadAthlete(targetAid, targetSid);
          await refreshOverrideAudit();
        } else {
          showToast(res.data?.error || "保存采纳状态失败", true);
        }
      });
    });
    $("diff-cards-container").querySelectorAll("button[data-diff-reject]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (API.offline || state.sandboxDirty || !state.analysis) {
          showToast("沙盘推演或只读模式下不可修改实测处方，请先还原实测基线数据。", true);
          return;
        }
        state.pendingRejectTarget = {
          athlete_id: state.analysis.athlete.id,
          session_id: state.analysis.session_id,
          rule_id: btn.dataset.diffReject,
          title: btn.dataset.diffTitle,
        };
        $("reject-rule-summary").textContent = `规则节点：${btn.dataset.diffReject} · ${btn.dataset.diffTitle}`;
        $("reject-reason-input").value = "";
        $("dlg-reject").showModal();
      });
    });

    // Final Weekly Plan Table
    const haveResults = state.analysis.coach_brief?.valid || state.sandboxDirty;
    showPanelContent("ratio-compare-grid", haveResults);
    showPanelContent("diff-cards-container", haveResults && p.diff_cards.length);
    showPanelContent("final-plan-tbody", haveResults && p.final_weekly_plan.length);
    $("final-plan-tbody").innerHTML = p.final_weekly_plan.map((s) => `
      <tr>
        <td class="mono"><b>${esc(s.day)}</b></td>
        <td>${esc(s.slot)}</td>
        <td><b>${esc(s.exercise === "待复核" ? "暂缓高冲击训练" : s.exercise)}</b></td>
        <td class="mono" style="font-size:11.5px;">${esc(s.prescription)}</td>
        <td>${s.override_note ? `<span class="code-chip is-cobalt">${esc(s.override_note)}</span>` : '<span class="panel-subtitle">基准保留</span>'}</td>
      </tr>`).join("");
  }

  async function refreshOverrideAudit() {
    const res = await API.getOverrideAudit();
    if (!res.ok) return;
    const rows = res.data.items || [];
    const AUDIT_STATUS = {
      pending: { label: "待确认", cls: "" },
      accepted: { label: "已采纳", cls: "is-teal" },
      modified: { label: "修改后采用", cls: "is-cobalt" },
      rejected: { label: "已驳回", cls: "is-amber" },
    };
    $("override-audit-tbody").innerHTML = rows.length
      ? rows.map((r) => {
          const st = AUDIT_STATUS[r.status] || { label: r.status || "未知", cls: "" };
          const sessTag = r.legacy_null_session ? "（旧无场次记录）" : (r.session_id ? ` #${r.session_id}` : "");
          return `
          <tr>
            <td class="mono" style="font-size:11px;">${esc((r.updated_at || "").replace("T", " "))}</td>
            <td>${esc(r.athlete_name || r.athlete_id)}${esc(sessTag)}</td>
            <td class="mono">${esc(r.rule_id)}</td>
            <td><span class="code-chip ${st.cls}">${esc(st.label)}</span></td>
            <td>${esc(r.reason || "-")}</td>
          </tr>`;
        }).join("")
      : `<tr><td colspan="5" style="text-align:center;color:var(--ink-muted)">暂无教练确认或驳回审计记录</td></tr>`;
  }

  // =========================================================================
  // Render: Tab 4 (Lab Pro: 1000Hz Channel B, RB-YMFDXA, ODE Tapering)
  // =========================================================================
  function renderLabProTab() {
    const wf = state.activeWf;
    const ode = state.liveDiag.ode_tapering;
    $("cap-ode").textContent = ode.summary + (ode.series && !ode.illustrative
      ? `（最小二乘拟合 RMSE = ${ode.fit_rmse}，模型节点 = ${ode.series.observed_points.length} 次）`
      : "");
    if (!wf) {
      $("wf-reference").textContent = "";
      $("wf-summary-grid").replaceChildren();
      $("wf-dirty-alert").classList.add("hidden");
      $("cap-mfdxa").className = "decision-caption";
      $("cap-mfdxa").textContent = "";
      return;
    }

    const em = wf.extracted_metrics;
    const wd = state.waveDecision;
    $("wf-reference").textContent = wd ? [ "本次波形", ...(["GOLD", "PURPLE", "WHITE"].includes(wd.today) ? [wd.today_label, wd.trace.join(" → ")] : []), wd.monitoring.flag === "INSUFFICIENT" ? "" : wd.monitoring.note ].filter(Boolean).join(" · ")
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
      ? `双侧跨尺度时序观察：${mf.summary}` + (!mf.clock_sync_verified
        ? "（采集时钟同步尚未独立核实，微时差来源待核对，不推断神经肌肉病因。）" : "")
      : "";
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
    for (const role of ["team", "overview", "progress", "visual", "radar", "advisor"]) {
      $("btn-role-" + role).addEventListener("click", () => setRole(role));
    }
    $("btn-role-lab").addEventListener("click", () => setRole("lab"));
    document.querySelector(".role-switch").addEventListener("keydown", event => {
      if (!["ArrowLeft","ArrowRight","Home","End"].includes(event.key)) return;
      const tabs = [...document.querySelectorAll(".role-btn")].filter(el => !el.hidden);
      const index = tabs.indexOf(event.target);
      if (index === -1) return;
      event.preventDefault();
      const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 :
        (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
      tabs[next].focus();
      tabs[next].click();
    });
    $("btn-coach-to-lab").addEventListener("click", () => {
      setRole("lab");
      $("show-standards").click();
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
    $("btn-visual-image").addEventListener("click", () => {
      const bundle = activeCoachBundle();
      if (!bundle || state.role !== "visual") return;
      try {
        Charts.exportVisualPng(state.analysis, bundle);
      } catch {
        showToast("图片生成失败，请使用打印功能另存为 PDF。", true);
      }
    });
    $("btn-visual-print").addEventListener("click", () => {
      if (state.role !== "visual" || !state.analysis) return;
      drawCoachCanvases();
      window.print();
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
      const latestSid = state.squad?.roster.find(r => r.athlete.id === state.analysis.athlete.id)?.session_id;
      const isHistorical = latestSid != null && state.analysis.session_id !== latestSid;
      const params = new URLSearchParams({
        athlete_id: state.analysis.athlete.id,
        tier: state.coachTier,
        focus: activeCoachBundle()?.choices[0]?.choice_id || "",
      });
      if (isHistorical) params.set("session_id", state.analysis.session_id);
      else params.set("session", state.analysis.session_id);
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
          clearAnalysis();
          showWorkspaceMessage("");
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

    // Save a local snapshot of confirmed session plan. Simulations and norm previews stay local.
    $("btn-sync-from-lab").addEventListener("click", async () => {
      const analysis = state.analysis;
      if (!analysis || state.sandboxDirty || state.normOverride) {
        showToast("请先还原实测记录，再保存。", true);
        return;
      }
      const { athlete, session_id, prescription, coach_brief, test_date } = analysis;
      $("btn-sync-from-lab").disabled = true;
      try {
        const res = await API.syncPlan({
          athlete_id: athlete.id, session_id, synced_by: "本机教练操作",
          summary: {
            test_date,
            coach_tier: state.coachTier,
            selected_focus: activeCoachBundle()?.choices[0]?.choice_id || coach_brief?.status,
            selected_plan: activeCoachBundle()?.choices[0]?.plan || null,
            confirmed_weekly_plan: prescription.confirmed_weekly_plan || prescription.final_weekly_plan,
          },
        });
        if (!res.ok) throw new Error(res.data?.error || "save");
        const msg = `${athlete.name} 的已确认安排已写入本机记录 #${res.data.sync_id}（未下发外部训练平台）`;
        showToast(msg);
      } catch (err) {
        showToast(err?.message || "未能保存本机记录，请检查本地服务后重试。", true);
      } finally {
        $("btn-sync-from-lab").disabled = false;
      }
    });

    // Accept All Pending Actionable Diffs (never overwrites rejected / modified / non-actionable items)
    $("btn-accept-all-diff").addEventListener("click", async () => {
      if (API.offline || state.sandboxDirty || !state.analysis || !state.livePresc) {
        showToast("沙盘推演或只读模式下不可修改实测处方，请先还原实测基线数据。", true);
        return;
      }
      const targetAid = state.analysis.athlete.id;
      const targetSid = state.analysis.session_id;
      const pendingCards = state.livePresc.diff_cards.filter(
        (c) => c.actionable !== false && c.card_kind === "actionable" && (c.coach_decision || "pending") === "pending"
      );
      if (!pendingCards.length) {
        showToast("当前没有待确认的建议项（已驳回或已采纳项不会被覆盖）");
        return;
      }
      const failedRules = [];
      let savedCount = 0;
      for (const card of pendingCards) {
        const res = await API.saveDecision({
          athlete_id: targetAid,
          session_id: targetSid,
          rule_id: card.rule_id,
          status: "accepted",
          reason: "一键采纳待确认项",
        });
        if (res.ok) savedCount += 1;
        else failedRules.push(card.rule_id);
      }
      await loadAthlete(targetAid, targetSid);
      await refreshOverrideAudit();
      if (failedRules.length) {
        showToast(`已采纳 ${savedCount} 项，以下规则未保存成功：${failedRules.join("、")}`, true);
      } else {
        showToast(`已采纳 ${savedCount} 项待确认建议（未覆盖已驳回项）`);
      }
    });

    // Reject Dialog (locked to exact {athlete_id, session_id} captured when dialog opened)
    const closeReject = () => {
      state.pendingRejectTarget = null;
      $("dlg-reject").close();
    };
    $("btn-close-reject").addEventListener("click", closeReject);
    $("btn-cancel-reject").addEventListener("click", closeReject);
    $("btn-confirm-reject").addEventListener("click", async () => {
      const target = state.pendingRejectTarget;
      if (!target || API.offline || state.sandboxDirty || !state.analysis) {
        closeReject();
        return;
      }
      if (state.analysis.athlete.id !== target.athlete_id || state.analysis.session_id !== target.session_id) {
        closeReject();
        showToast("当前查看的运动员或场次已切换，旧对话框决定未保存，请在目标场次重新操作。", true);
        return;
      }
      const reason = $("reject-reason-input").value.trim() || "教练临场判断保留原计划";
      const res = await API.saveDecision({
        athlete_id: target.athlete_id,
        session_id: target.session_id,
        rule_id: target.rule_id,
        status: "rejected",
        reason,
      });
      closeReject();
      if (res.ok) {
        showToast("已驳回该建议并记录至本机审计日志");
        await loadAthlete(target.athlete_id, target.session_id);
        await refreshOverrideAudit();
      } else {
        showToast(res.data?.error || "保存驳回状态失败", true);
      }
    });

    // Data Ingest Dialog (Channel A Manual + Batch CSV)
    const openIngest = (mode = "manual") => {
      $("entry-overview").open = state.role === "overview";
      $("form-manual-ingest").elements.team.readOnly = false;
      $("demo-entry-note").hidden = true;
      $("entry-strength").open = $("entry-advanced").open = state.role === "lab";
      ++state.csvFileSeq;
      state.importReceipt = null;
      $("btn-submit-ingest").disabled = false;
      $("form-manual-ingest").reset();
      $("batch-csv-text").value = "";
      $("batch-csv-file").value = "";
      state.batchCsvFilename = "";
      state.groupFiles = null;
      $("batch-csv-text").readOnly = false;
      state.ingestMode = mode;
      $("ingest-dirty-box").classList.add("hidden");
      $("batch-csv-report").innerHTML = "";
      toggleIngestMode(mode);
      $("dlg-ingest").showModal();
    };
    $("welcome-manual").addEventListener("click", () => openIngest("manual"));
    $("welcome-batch").addEventListener("click", () => openIngest("csv"));
    $("btn-open-ingest").addEventListener("click", () => openIngest("manual"));
    $("btn-coach-retest").addEventListener("click", () => {
      if (!state.analysis) return;
      const a = state.analysis.athlete;
      openIngest("manual");
      const form = $("form-manual-ingest").elements;
      form.athlete_id.value = a.id;
      form.athlete_name.value = a.name;
      form.sport_position.value = state.analysis.diagnosis.norm_library.key;
      if (form.sex) form.sex.value = state.analysis.diagnosis.normalized_input.sex || "unknown";
      form.cmj_protocol.value = state.analysis.diagnosis.normalized_input.cmj_protocol;
      form.cmj_height_method.value = state.analysis.diagnosis.normalized_input.cmj_height_method;
      const normalized = state.analysis.diagnosis.normalized_input;
      form.sj_height_method.value = normalized.sj_height_method || "unspecified";
      form.team.value = a.team || "";
      form.team.readOnly = true;
      form.device_model.value = normalized.device_model || "";
      form.algorithm_version.value = normalized.algorithm_version || "";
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
    function startExample() {
      const form = $("form-manual-ingest");
      form.reset();
      form.elements.team.readOnly = false;
      form.elements.team.value = "模拟测试队";
      form.elements.data_origin.value = "demo";
      $("demo-entry-note").hidden = false;
    }
    $("btn-fill-reference").addEventListener("click", () => {
      startExample();
      Object.entries({ athlete_id:"DEMO_REF_G", athlete_name:"后卫示例", sport_position:"basketball_guard", bw_kg:80,
        cmj_height_method:"ft", cmj_h_cm:45, cmj_ttt_ms:600, cmj_epf_bw:2.65, cmj_peak_power_w_kg:69, cmj_depth_cm:31,
        cmj_asym_ecc:8, cmj_edrfd_n_s_kg:120, cmj_ecc_peak_power_w_kg:22, cmj_p1_ns:141, cmj_p2_ns:139,
        quartile_p1_median_ns:150, quartile_p2_median_ns:130, baseline_rsi_mod:0.76, baseline_asym_pct:6
      }).forEach(([key, value]) => setField(key, value));
    });
    $("btn-fill-l2").addEventListener("click", () => {
      startExample();
      setField("bw_kg","79"); setField("cmj_pf_bw","3.45"); setField("cmj_ttt_ms","760");
      setField("athlete_id", "DEMO_L2");
      setField("athlete_name", "模拟队员·L2场地级");
      setField("imtp_pf_bw", ""); setField("imtp_250_pct", ""); setField("imtp_rfd", "");
      setField("sdi_10_pct", "");
      setField("sq_1rm", "146"); setField("dl_1rm", "176"); setField("pc_1rm", "86");
      setField("cmj_h_cm", "48.0"); setField("sj_h_cm", "42.0"); setField("tts_stable_end", "true");
      showToast("已填充 L2 场地常规级示例（缺 IMTP 与十连跳）");
    });
    $("btn-fill-l3").addEventListener("click", () => {
      startExample();
      setField("athlete_id", "DEMO_L3");
      setField("athlete_name", "赛季周测示例");
      ["sq_1rm", "dl_1rm", "pc_1rm", "imtp_pf_bw", "imtp_250_pct", "imtp_rfd", "sj_h_cm", "dj30_rsi_ft", "dj30_ct_ms", "dj45_rsi_ft", "dj45_ct_ms", "sldj_l_h_cm", "sldj_l_ct_ms", "sldj_r_h_cm", "sldj_r_ct_ms", "sdi_10_pct", "tts_30_ms", "land_pf_bw"].forEach((k) => setField(k, ""));
      setField("bw_kg", "80.0");
      setField("cmj_h_cm", "47.5"); setField("cmj_pf_bw", "3.30"); setField("cmj_ttt_ms", "840");
      showToast("已填充 L3 赛季周监控示例（仅 CMJ）");
    });
    $("btn-fill-dirty").addEventListener("click", () => {
      startExample();
      setField("athlete_id", "DEMO_DIRTY_TEST");
      setField("athlete_name", "脏数据拦截测试");
      setField("bw_kg", "80.0");
      setField("sq_1rm", "185");
      setField("imtp_pf_bw", "2.40");
      setField("cmj_h_cm", "45.0");
      setField("sj_h_cm", "51.0");
      setField("tts_stable_end", "false");
      showToast("已填充违背生理学硬约束的伪数据，点击提交测试拦截弹窗");
    });

    // Auto-prefill existing athlete profile when entering an already-registered athlete_id
    const manualIdInput = document.querySelector('#form-manual-ingest [name="athlete_id"]');
    if (manualIdInput) {
      manualIdInput.addEventListener("change", () => {
        const typedId = manualIdInput.value.trim();
        const form = $("form-manual-ingest").elements;
        if (form.team.readOnly) {
          form.team.value = "";
          form.team.readOnly = false;
          form.athlete_name.value = form.sex.value = "";
        }
        if (!typedId) return;
        const hit = state.squad?.roster.find(r => r.athlete.id === typedId);
        if (!hit) return;
        form.team.value = hit.athlete.team || "";
        form.team.readOnly = true;
        if (!form.athlete_name.value.trim()) form.athlete_name.value = hit.athlete.name;
        if (hit.athlete.sport_position && form.sport_position) form.sport_position.value = hit.athlete.sport_position;
        if (hit.athlete.sex && form.sex && !form.sex.value) form.sex.value = hit.athlete.sex;
      });
    }

    const template = ["athlete_id","athlete_name","team","sex","test_date","session_time","bw_kg",
      "cmj_protocol","cmj_height_method","cmj_h_cm","cmj_ttt_ms","cmj_pf_bw","sj_height_method","sj_h_cm",
      "imtp_pf_n","sq_1rm","dj30_rsi_ft","tts_l_ms","tts_r_ms","sdi_10_pct","device_model","algorithm_version"];
    $("batch-template").href = "data:text/csv;charset=utf-8," + encodeURIComponent("\ufeff" + template.join(",") + "\r\n");
    $("batch-csv-text").addEventListener("input", invalidateReceipt);
    $("batch-csv-dedup").addEventListener("change", invalidateReceipt);
    // File picker for Batch CSV (supports UTF-8 / UTF-16 / GBK / GB18030)
    $("batch-csv-file").addEventListener("change", async (e) => {
      const files = Array.from(e.target.files);
      if (!files.length) return;
      invalidateReceipt();
      const fileSeq = ++state.csvFileSeq;
      const f = files[0];
      state.batchCsvFilename = f.name || "";
      const grouped = files.length > 1 || /\.zip$/i.test(f.name);
      state.groupFiles = grouped ? files : null;
      const box = $("batch-csv-text");
      const submit = $("btn-submit-ingest");
      box.readOnly = grouped;
      if (grouped) {
        submit.disabled = false;
        box.value = files.map(item => item.name).join("\n");
        return;
      }
      box.value = "";
      submit.disabled = true;
      try {
        const decoded = await readTextFile(f);
        if (fileSeq === state.csvFileSeq) box.value = decoded;
      } catch {
        if (fileSeq === state.csvFileSeq) showToast("文件读取失败，请重新选择。", true);
      } finally {
        if (fileSeq === state.csvFileSeq) submit.disabled = false;
      }
    });

    // Submit Ingest
    $("btn-submit-ingest").addEventListener("click", async () => {
      $("ingest-dirty-box").classList.add("hidden");
      const submit = $("btn-submit-ingest");
      if (submit.disabled) return;
      submit.disabled = true;
      let committed = false;
      const batch = state.ingestMode === "csv";
      const controls = ["batch-csv-file", "batch-csv-text", "batch-csv-dedup", "btn-mode-manual",
        "btn-mode-csv", "btn-close-ingest", "btn-cancel-ingest"].map($);
      controls.forEach(el => el.disabled = true);
      const hold = e => e.preventDefault();
      $("dlg-ingest").addEventListener("cancel", hold);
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
          if (!Array.from(form.querySelectorAll('input[type="number"]'))
              .some(input => input.name !== "bw_kg" && input.value !== "")) {
            $("ingest-dirty-box").classList.remove("hidden");
            $("ingest-dirty-box").textContent = "目前只有体重。请至少补一项实际测试结果，例如跳高。";
            return;
          }
          const res = await API.ingestSummary({...payload, require_measurement:true});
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
            state.activeSessionId = null;
            $("dlg-ingest").close();
            state.normOverride = null;
            state.coachFilter = "all";
            $("coach-search").value = "";
            await refreshSquad();
            if (state.role === "team") setRole("overview");
            await loadAthlete(res.data.athlete_id, res.data.session_id);
            showToast("已保存，当前显示本次录入的场次。");
          } else {
            throw new Error(res.data.error || res.data.dirty_data_gate?.errors?.[0]?.message || "请核对数据。");
          }
        } else {
          const csvText = $("batch-csv-text").value.trim();
          const dedup = Boolean($("batch-csv-dedup") && $("batch-csv-dedup").checked);
          const request = { deduplicate: dedup, action: state.importReceipt ? "commit" : "preview",
            receipt: state.importReceipt || undefined };
          $("batch-csv-report").textContent = request.receipt ? "正在复核并保存…" : "正在预检，暂不保存…";
          if (state.groupFiles) {
            const files = state.groupFiles;
            $("batch-csv-report").textContent = "正在核对试次索引、对齐左右板并计算指标…";
            const archives = files.filter(f=>/\.zip$/i.test(f.name));
            if (archives.length) {
              if (files.length !== 1) throw new Error("请单独选择一个组测 ZIP，或改选解压后的 CSV 文件。");
              const archive = await new Promise((resolve,reject)=>{
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result.split(",")[1]);
                reader.onerror = () => reject(new Error("读取 ZIP 失败。"));
                reader.readAsDataURL(files[0]);
              });
              request.archive = archive;
            } else {
              const bundle = await Promise.all(files.map(async f=>({name:f.name,text:await readTextFile(f)})));
              request.files = bundle;
            }
          } else {
            request.csv_text = csvText;
            request.filename = state.batchCsvFilename || "";
          }
          const res = await API.reviewedImport(request);
          if (!res.ok) throw new Error(res.data.error || "请检查文件格式。");
          committed = res.data.imported > 0;
          if (res.ok) {
            const d = res.data;
            $("batch-csv-report").innerHTML = `
              <div class="decision-caption" style="margin-bottom:8px;">
                ${d.preview ? "预检完成 · 尚未写入" : "导入完成"}　${d.total_trials ? "共 " + Number(d.total_trials) + " 次测试，" : ""}${d.total_rows} 条记录
                · <b>${d.preview ? "可导入 " + d.eligible : "已保存 " + d.imported}</b>
                · 跳过重复 ${d.skipped_duplicates || 0} · 需修正 ${d.blocked}
              </div>
              <table class="data-table">
                <thead><tr><th>行号</th><th>运动员 / 编号</th><th>测试日期</th><th>结果</th><th>分级</th><th>校验详情</th></tr></thead>
                <tbody>
                  ${d.rows.map((r) => `
                    <tr class="${r.accepted ? "" : "is-row-hit"}">
                      <td class="mono">${r.row}</td>
                      <td>${esc(r.athlete_name || r.athlete_id)}${r.athlete_name && r.athlete_name !== r.athlete_id ? "<br>" + esc(r.athlete_id) : ""}</td>
                      <td>${esc(r.test_date || "—")}${r.session_time ? "<br>" + esc(r.session_time) : ""}</td>
                      <td><span class="code-chip ${r.accepted ? "is-teal" : "is-crimson"}">${r.duplicate ? "重复已跳过" : r.accepted ? (d.preview ? "可导入" : "已入库") : "已拦截"}</span></td>
                      <td class="mono">${esc(r.tier)}</td>
                      <td style="font-size:11px;">${r.accepted ? (esc((r.alignment_notes || []).join("，")) || "校验通过") : esc(r.errors.join("；"))}</td>
                    </tr>`).join("")}
                </tbody>
              </table>`;
            state.importReceipt = d.preview && d.eligible > 0 ? d.receipt : null;
            submit.textContent = state.importReceipt ? `确认导入 ${d.eligible} 条` : "重新预检";
            if (d.preview) {
              showToast(d.eligible ? "预检完成，请核对后确认导入。" : "没有可新增记录。");
              $("batch-csv-report").scrollIntoView({block:"nearest"});
              return;
            }
            await refreshSquad();
            if (d.imported && state.squad?.roster.length) {
              state.normOverride = null;
              state.coachFilter = "all";
              $("coach-search").value = "";
              const first = d.rows.find(row => row.accepted && !row.duplicate) || d.rows.find(row => row.accepted);
              state.activeSessionId = null;
              await loadAthlete(first.athlete_id,first.session_id ?? null);
            }
            showToast(`批量 CSV 处理完毕：入库 ${d.imported} 条，拦截 ${d.blocked} 条`);
          }
        }
      } catch (error) {
        if (batch && !committed) invalidateReceipt();
        const msg = committed ? "已保存，页面更新失败。请刷新，避免重复提交。" :
          error instanceof TypeError ? "连接中断，请先刷新核对记录，再决定是否重试。" : error.message;
        $("ingest-dirty-box").classList.remove("hidden");
        $("ingest-dirty-box").textContent = msg;
        showToast(msg, true);
      } finally {
        submit.disabled = false;
        controls.forEach(el => el.disabled = false);
        $("dlg-ingest").removeEventListener("cancel", hold);
      }
    });

    // Channel B Waveform Demos & CSV Upload
    const runWfRequest = async (payload, label, targetAnalysis = state.analysis, targetNorm = $("norm-select").value) => {
      const request = ++state.waveRequest;
      const current = targetAnalysis;
      if (!current) return;
      const res = await API.ingestWaveform({ athlete_id: current.athlete.id, sport_position: targetNorm, ...payload }).catch(() => null);
      if (state.analysis !== current || request !== state.waveRequest) return;
      if (!res) return showToast("未收到波形结果，请检查连接。", true);
      if (!res.ok) {
        showToast("1000Hz 波形解析失败: " + (res.data.error || res.status), true);
        return;
      }
      if (res.data.saved_session_id) {
        await refreshSquad();
        await loadAthlete(current.athlete.id);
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
      const targetAnalysis = state.analysis;
      const targetNorm = $("norm-select").value;
      const merge = Boolean($("wf-merge") && $("wf-merge").checked);
      const save = $("wf-save").checked || merge;
      $("wf-save").checked = false;
      if ($("wf-merge")) $("wf-merge").checked = false;
      e.target.value = "";
      const text = await readTextFile(f);
      await runWfRequest({ csv_text: text, save_to_session: save, merge_latest: merge }, f.name, targetAnalysis, targetNorm);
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
            overview: res.data.diagnosis.overview,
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
    const wasLab = state.role === "lab";
    state.role = role;
    document.documentElement.dataset.view = role;
    const names = { team: "队伍看板", overview: "运动员整体分析", progress: "成长变化", visual: "数据可视化", radar: "状态波动与动作复核雷达", advisor: "负荷与短板决策参谋", lab: "专业分析" };
    document.title = (API.offline ? "离线副本 · 跃力维度 · " : "跃力维度 · 力台数据工作台 · ") + names[role];
    for (const key of Object.keys(names)) {
      $("btn-role-" + key).setAttribute("aria-selected", String(key === role));
    }
    $("view-team").hidden = role !== "team";
    $("team-workspace").classList.toggle("hidden", role === "lab" || role === "team");
    for (const key of ["overview", "progress", "visual", "radar", "advisor"]) $("view-" + key).hidden = key !== role;
    $("team-title").textContent = names[role];
    if (role === "progress") {
      $("team-subtitle").textContent = "追踪多次导入后的各项数据走势，一眼看清进步、稳定与退步项。";
      $("team-subtitle").hidden = false;
    } else if (role === "visual") {
      $("team-subtitle").textContent = "对照本人上次成绩，查看左右出力、力量和起跳表现。";
      $("team-subtitle").hidden = false;
    } else {
      $("team-subtitle").hidden = true;
    }
    $("view-lab").classList.toggle("hidden", role !== "lab");
    $("chart-tooltip").style.display = "none";
    if (role === "lab") {
      requestAnimationFrame(renderVisibleCharts);
      return;
    }
    ++state.simulation;
    clearTimeout(state.sandboxTimer);
    if (wasLab) {
      state.coachFilter = "all";
      $("coach-search").value = "";
    }
    if (role === "team" && state.squad) monitor.render(state.squad);
    if (state.normOverride || state.sandboxDirty) {
      state.normOverride = null;
      loadAthlete(state.activeAthleteId);
    } else {
      renderCoachSquad();
      renderVisualDetail();
      requestAnimationFrame(() => {
        if (state.role === "visual") drawCoachCanvases();
        else if (state.role === "progress") window.ProgressReport?.redraw(state);
      });
    }
  }

  function invalidateReceipt() {
    state.importReceipt = null;
    $("batch-csv-report").textContent = "";
    if (state.ingestMode === "csv") $("btn-submit-ingest").textContent = "预检文件";
  }

  function toggleIngestMode(mode) {
    invalidateReceipt();
    state.ingestMode = mode;
    $("btn-mode-manual").className = "btn btn-sm" + (mode === "manual" ? " btn-primary" : "");
    $("btn-mode-csv").className = "btn btn-sm" + (mode === "csv" ? " btn-primary" : "");
    $("form-manual-ingest").classList.toggle("hidden", mode !== "manual");
    $("form-csv-ingest").classList.toggle("hidden", mode !== "csv");
    $("btn-submit-ingest").textContent = mode === "manual" ? "检查并保存" : "预检文件";
  }

  document.addEventListener("DOMContentLoaded", init);
})();

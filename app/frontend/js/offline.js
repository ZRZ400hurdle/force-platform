/* Package saved results with the same view code as the live workbench.
 * The downloaded HTML has no API client or external resources. */
(function () {
  "use strict";

  // This function runs inside the downloaded document. Keep it closure-free.
  function openSnapshot() {
    const data = JSON.parse(document.getElementById("snapshot-data").textContent);
    const byId = new Map(data.records.map(r => [r.athlete.id, r]));
    const reply = async data => ({ ok: true, status: 200, data });
    window.WorkbenchAPI = {
      offline: true,
      getMeta: () => reply({}),
      getSquad: () => reply(data.squad),
      getAthleteAnalysis: id => byId.has(id) ? reply(byId.get(id)) : Promise.resolve({ ok: false }),
      getAthleteProgress: id => (byId.has(id) && byId.get(id).progress_report) ? reply(byId.get(id).progress_report) : Promise.resolve({ ok: false }),
      getOverrideAudit: () => reply({ items: [] }),
    };
    document.title = "离线副本 · 跃力维度 · 力台数据工作台";
    document.getElementById("build-label").textContent = "只读";
    document.getElementById("snapshot-info").hidden = false;
    document.getElementById("snapshot-stamp").textContent =
      data.records.length + " 人 · 保存于 " + new Date(data.created).toLocaleString("zh-CN", { hour12: false });
  }

  // Do not copy the athlete dossier or team audit log into a portable report.
  function identity({ id, name, jersey, team, sport_position, sex }) {
    return { id, name, jersey, team, sport_position, sex };
  }

  async function collect(api, selectedId, progress, selectedSession) {
    const source = await api.getSquad();
    if (!source.ok) throw new Error("读取队员列表失败，请检查本机服务。");
    const single = selectedId != null;
    const roster = source.data.roster.filter(row => !single || row.athlete.id === selectedId)
      .map(row => ({ ...row, athlete: identity(row.athlete) }));
    if (!roster.length) throw new Error("没有可导出的测试记录，请刷新工作台。");
    // Preserve grouping without exporting internal institution identifiers.
    const orgs = new Map();
    for (const row of roster) {
      const org = row.source_org;
      if (!org || single) delete row.source_org;
      else {
        if (!orgs.has(org)) orgs.set(org, "机构 " + (orgs.size + 1));
        row.source_org = orgs.get(org);
      }
    }
    if (single) {
      delete roster[0].monitor_metrics;
      delete roster[0].review_items;
    }
    const records = [];
    const selected = single ? selectedSession : null;
    let historical = false;
    for (const row of roster) {
      progress(`正在整理测试结果 ${records.length + 1} / ${roster.length}`);
      const response = await api.getAthleteAnalysis(row.athlete.id, null, selected);
      if (!response.ok || !response.data?.coach_brief) {
        throw new Error(`无法读取 ${row.athlete.name} 的分析，未生成文件。`);
      }
      const record = response.data;
      if (record.athlete.id !== row.athlete.id || record.session_id !== (selected ?? row.session_id)) {
        throw new Error("导出期间测试记录有变化，请刷新后重试。");
      }
      const {
        session_id, test_date, trajectory_3, diagnosis, prescription, waveforms,
        coach_brief, risk_radar, rtp_history, progress_report,
        rule_version, rule_snapshot, review_checklist, session_metadata, view_mode,
        session_time, data_origin, channel, skipped_sessions, snapshot_meta,
      } = record;
      if (single && record.session_id !== row.session_id) {
        historical = true;
        // Do not include a future session's scores or team classification in a historical copy.
        roster[0] = { athlete:row.athlete, session_id, test_date, risk_radar, key_metrics:diagnosis.derived || {}, tier:diagnosis.tier || {},
          readiness:diagnosis.readiness, gates:diagnosis.gates, review_checklist };
      }
      if (diagnosis?.overview && typeof window !== "undefined" && window.AthleteOverview) {
        diagnosis.overview.overrides = window.AthleteOverview.snapshot(diagnosis.overview);
        if (typeof window.AthleteOverview.getSelection === "function") {
          diagnosis.overview.selected_axes = window.AthleteOverview.getSelection();
        }
      }
      const effectiveRules = rule_snapshot || diagnosis?.rule_snapshot;
      records.push({
        athlete: row.athlete, session_id, test_date, trajectory_3, diagnosis,
        prescription, waveforms, coach_brief, risk_radar, rtp_history, progress_report,
        rule_version: rule_version || effectiveRules?.registry_version,
        rule_snapshot: effectiveRules, review_checklist, session_metadata, view_mode,
        session_time, data_origin, channel, skipped_sessions, historical: single && historical,
        snapshot_meta: snapshot_meta && {
          mode:snapshot_meta.mode, has_snapshot:snapshot_meta.has_snapshot,
          stored_rule_version:snapshot_meta.stored_rule_version, current_rule_version:snapshot_meta.current_rule_version,
          version_badge:snapshot_meta.version_badge,
        },
      });
    }
    const singleItems = single
      ? (Array.isArray(records[0]?.review_checklist) ? records[0].review_checklist : (records[0]?.review_checklist?.items || []))
      : [];
    const singleReview = single ? {
      total_items: singleItems.length,
      pending_count: singleItems.filter(it => it.resolution?.status !== "resolved").length,
      resolved_count: singleItems.filter(it => it.resolution?.status === "resolved").length,
      items: singleItems,
    } : null;
    return {
      created: new Date().toISOString(),
      rule_version: source.data.rule_version || records[0]?.rule_version || null,
      rule_snapshot: source.data.rule_snapshot || records[0]?.rule_snapshot || null,
      records,
      squad: {
        roster, monitor_catalog: single ? [] : (source.data.monitor_catalog || []),
        personal_copy: single,
        rule_version: source.data.rule_version || records[0]?.rule_version || null,
        review_checklist: single ? singleReview : (source.data.review_checklist || null),
        squad_dsi_points: historical ? [] : source.data.squad_dsi_points.filter(p => !single || p.athlete_id === selectedId),
        squad_confidence_ellipse: single ? null : source.data.squad_confidence_ellipse,
      },
    };
  }

  async function build(api, selectedId, readAsset, progress = () => {}, selectedSession = null) {
    // Bound the request burst to fit the local server's small listen queue.
    const [html, base, coach] = await Promise.all([
      readAsset("index.html"), readAsset("styles.css"), readAsset("coach.css"),
    ]);
    const [overview, progressJs, guidance, charts, controller, coachTools, teamMonitor, icon, snapshot] = await Promise.all([
      readAsset("js/athlete-overview.js"), readAsset("js/progress-report.js"), readAsset("js/coach-guidance.js"), readAsset("js/charts.js"), readAsset("js/app.js"), readAsset("js/coach-tools.js"), readAsset("js/team-monitor.js"), readAsset("coach.ico"),
      collect(api, selectedId, progress, selectedSession),
    ]);
    const json = JSON.stringify(snapshot).replaceAll("<", "\\u003c");
    const scripts = [
      `<script id="snapshot-data" type="application/json">${json}</script>`,
      `<script>(${openSnapshot.toString()})();</script>`,
      `<script>${charts}</script>`,
      `<script>${guidance}\n${coachTools}\n${teamMonitor}\n${overview}\n${progressJs}</script>`,
      `<script>${controller}</script>`,
    ].join("\n");
    const policy = "default-src 'none'; connect-src 'none'; img-src data: blob:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'";
    const page = html
      .replace('<html lang="zh-CN"', '<html data-offline lang="zh-CN"')
      .replace('<meta charset="UTF-8">', `<meta charset="UTF-8"><meta http-equiv="Content-Security-Policy" content="${policy}">`)
      .replace('<link rel="icon" href="/coach.ico">', () => `<link rel="icon" href="data:image/x-icon;base64,${icon}">`)
      .replace('<link rel="stylesheet" href="/styles.css">', () => `<style>${base}</style>`)
      .replace('<link rel="stylesheet" href="/coach.css">', () => `<style>${coach}</style>`)
      .replace(/<script src="\/js\/api\.js"><\/script>[\s\S]*?<script src="\/js\/app\.js"><\/script>/, () => scripts);
    if (!page.includes('<html data-offline') || !page.includes('id="snapshot-data"') ||
        /<(?:script|link)\b[^>]*(?:src|href)="\//i.test(page)) {
      throw new Error("页面资源不完整，请刷新工作台后重试。");
    }
    return page;
  }

  async function readAsset(name) {
    const response = await fetch("/" + name, { cache: "no-store", mode: "same-origin" });
    if (!response.ok) throw new Error("无法读取本机网页资源。");
    if (name !== "coach.ico") return response.text();
    const bytes = new Uint8Array(await response.arrayBuffer());
    return btoa(Array.from(bytes, v => String.fromCharCode(v)).join(""));
  }

  function bind(selection, toast) {
    const el = id => document.getElementById(id);
    const dialog = el("dlg-offline");
    const submit = el("offline-save");
    const status = message => { el("offline-progress").textContent = message; };
    let current, session;
    el("btn-offline").addEventListener("click", () => {
      const { athlete, teamSize, selectedSession, testDate } = selection();
      if (!athlete || el("coach-detail").classList.contains("hidden")) {
        return toast("请先选择一名有测试结果的队员。", true);
      }
      current = athlete.id;
      session = selectedSession;
      el("offline-one").textContent = "只保存 " + athlete.name + " · " + testDate;
      el("offline-team").textContent = `全队 ${teamSize} 人（包含未显示的队员）`;
      dialog.querySelector('[value="one"]').checked = true;
      status("");
      dialog.showModal();
    });
    el("offline-close").addEventListener("click", () => dialog.close());
    dialog.addEventListener("cancel", event => { if (submit.disabled) event.preventDefault(); });
    submit.addEventListener("click", async () => {
      const team = dialog.querySelector('[value="team"]').checked;
      const controls = dialog.querySelectorAll("button,input");
      controls.forEach(x => { x.disabled = true; });
      try {
        status("正在整理网页…");
        const page = await build(window.WorkbenchAPI, team ? null : current, readAsset, status, session);
        const url = URL.createObjectURL(new Blob([page], { type: "text/html;charset=utf-8" }));
        const link = document.createElement("a");
        link.href = url;
        link.download = "力台离线分析-" + (team ? "全队" : "个人") + ".html";
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
        dialog.close();
        toast("离线网页已生成，请在浏览器下载记录中查看。");
      } catch (error) {
        status(error.message || "导出失败，请确认本机服务仍在运行。");
      } finally {
        controls.forEach(x => { x.disabled = false; });
      }
    });
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { build };
  else window.WorkbenchOffline = { bind };
})();

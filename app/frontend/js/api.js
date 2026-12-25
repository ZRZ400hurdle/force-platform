/**
 * Client wrapper for the local Black-Box Biomechanics REST API (/api/v1/*).
 */
window.WorkbenchAPI = (function () {
  const telemetry = [];

  async function request(method, path, body = null) {
    const t0 = performance.now();
    const headers = { "Content-Type": "application/json" };
    try {
      const tok = sessionStorage.getItem("fp_access_token");
      if (tok) headers["Authorization"] = `Bearer ${tok}`;
    } catch {}
    const opts = { method, headers };
    if (body !== null) {
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(path, opts);
    const elapsed = +(performance.now() - t0).toFixed(1);
    let data = null;
    const text = await resp.text();
    try {
      data = JSON.parse(text);
    } catch {
      data = { raw: text };
    }
    telemetry.unshift({
      time: new Date().toLocaleTimeString("zh-CN", { hour12: false }),
      method,
      path,
      status: resp.status,
      ms: elapsed,
    });
    if (telemetry.length > 30) telemetry.pop();
    return { ok: resp.ok, status: resp.status, data, ms: elapsed };
  }

  return {
    getHealth: () => request("GET", "/api/v1/health"),
    getMeta: () => request("GET", "/api/v1/meta"),
    getSquad: () => request("GET", "/api/v1/squad"),
    getAthleteAnalysis: (id, norm, sessionId) => {
      const params = new URLSearchParams();
      if (norm) params.set("norm", norm);
      if (sessionId != null && sessionId !== "") params.set("session_id", String(sessionId));
      const qs = params.toString();
      return request("GET", `/api/v1/athletes/${encodeURIComponent(id)}/analysis${qs ? "?" + qs : ""}`);
    },
    getAthleteProgress: (id, sessionId) => {
      const params = new URLSearchParams();
      if (sessionId != null && sessionId !== "") params.set("session_id", String(sessionId));
      const qs = params.toString();
      return request("GET", `/api/v1/athletes/${encodeURIComponent(id)}/progress${qs ? "?" + qs : ""}`);
    },
    diagnose: (payload) => request("POST", "/api/v1/diagnose", payload),
    reviewedImport: (payload) => request("POST", "/api/v1/ingest/reviewed", payload),
    ingestSummary: (payload) => request("POST", "/api/v1/ingest/summary", payload),
    ingestCsv: (csvText, deduplicate = false, filename = "") => request("POST", "/api/v1/ingest/csv", { csv_text: csvText, deduplicate, filename }),
    ingestGroup: (payload) => request("POST", "/api/v1/ingest/group", payload),
    ingestPartnerCsv: (payload) => request("POST", "/api/v1/ingest/partner_csv", payload),
    ingestWaveform: (payload) => request("POST", "/api/v1/ingest/waveform", payload),
    deleteSession: (athleteId, sessionId) => request("POST", "/api/v1/sessions/delete", { athlete_id: athleteId, session_id: sessionId }),
    saveDecision: (payload) => request("POST", "/api/v1/prescription/decision", payload),
    resolveReviewItem: (payload) => request("POST", "/api/v1/review/resolve", payload),
    syncPlan: (payload) => request("POST", "/api/v1/prescription/sync", payload),
    getOverrideAudit: () => request("GET", "/api/v1/audit/overrides"),
    getTelemetry: () => telemetry,
  };
})();

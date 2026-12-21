/**
 * 100% Offline High-DPI Retina Scientific Plotting Suite — 17 Dedicated Charts.
 * Zero CDN dependencies. Zero radar charts. Every chart directly answers a coaching or biomechanics decision.
 * Supports interactive hit-tested hover tooltips, dark/light laboratory tokens, and crisp PNG export.
 */
window.WorkbenchCharts = (function () {
  const hitRegistries = new WeakMap();
  const tooltipEl = () => document.getElementById("chart-tooltip");
  const tooltipText = value => String(value ?? "").replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;").replaceAll(">", "&gt;");

  function tokens() {
    const cs = getComputedStyle(document.documentElement);
    const get = (k, fb) => cs.getPropertyValue(k).trim() || fb;
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    return {
      isDark,
      bg: get("--bg-panel", isDark ? "#161c24" : "#ffffff"),
      subtle: get("--bg-subtle", isDark ? "#1d2530" : "#f4f6f9"),
      ink: get("--ink-primary", isDark ? "#f1f5f9" : "#111827"),
      ink2: get("--ink-secondary", isDark ? "#cbd5e1" : "#475569"),
      muted: get("--ink-muted", isDark ? "#94a3b8" : "#64748b"),
      grid: isDark ? "rgba(241,245,249,0.10)" : "rgba(17,24,39,0.08)",
      axis: isDark ? "rgba(241,245,249,0.34)" : "rgba(17,24,39,0.28)",
      cobalt: get("--cobalt", isDark ? "#5ca0f2" : "#1d63c6"),
      teal: get("--teal", isDark ? "#34c49c" : "#0d8a6a"),
      amber: get("--amber", isDark ? "#f09446" : "#d96b16"),
      crimson: get("--crimson", isDark ? "#f06a76" : "#c82333"),
      slate: get("--slate-trace", isDark ? "#94a3b8" : "#64748b"),
      sky: isDark ? "#67b3f5" : "#2563eb",
      violet: get("--violet", isDark ? "#a982e3" : "#7b4bb8"),
      sans: get("--font-sans", "sans-serif"),
      mono: get("--font-mono", "monospace"),
    };
  }

  function alpha(hex, a) {
    if (!hex || !hex.startsWith("#")) return `rgba(29,78,216,${a})`;
    let h = hex.slice(1);
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    const r = parseInt(h.slice(0, 2), 16);
    const g = parseInt(h.slice(2, 4), 16);
    const b = parseInt(h.slice(4, 6), 16);
    return `rgba(${r},${g},${b},${a})`;
  }

  function setupCanvas(canvasId) {
    const cv = typeof canvasId === "string" ? document.getElementById(canvasId) : canvasId;
    if (!cv) return null;
    const parent = cv.parentElement;
    const exporting = typeof canvasId !== "string";
    const w = exporting ? 704 : Math.max(280, parent.clientWidth || 520);
    const h = exporting ? parseFloat(parent.style.height) : Math.max(210, parent.clientHeight || 310);
    const dpr = exporting ? 2 : Math.min(window.devicePixelRatio || 1, 2);
    cv.width = Math.round(w * dpr);
    cv.height = Math.round(h * dpr);
    cv.style.width = w + "px";
    cv.style.height = h + "px";
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const t = tokens();
    ctx.fillStyle = t.bg;
    ctx.fillRect(0, 0, w, h);

    const hits = [];
    hitRegistries.set(cv, hits);
    bindHover(cv);
    return { cv, ctx, w, h, t, hits };
  }

  function bindHover(cv) {
    if (cv.dataset.hoverBound) return;
    cv.dataset.hoverBound = "1";
    cv.addEventListener("mousemove", (e) => {
      const hits = hitRegistries.get(cv) || [];
      if (!hits.length) return;
      const rect = cv.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      let best = null;
      let bestDist = Infinity;
      for (const item of hits) {
        if (item.type === "rect") {
          if (mx >= item.x && mx <= item.x + item.w && my >= item.y && my <= item.y + item.h) {
            best = item;
            bestDist = 0;
            break;
          }
        } else {
          const dist = Math.hypot(mx - item.x, my - item.y);
          if (dist <= (item.r || 12) + 5 && dist < bestDist) {
            best = item;
            bestDist = dist;
          }
        }
      }
      const tt = tooltipEl();
      if (!tt) return;
      if (best) {
        tt.innerHTML = best.html;
        tt.style.display = "block";
        const tw = tt.offsetWidth || 220;
        const th = tt.offsetHeight || 80;
        const left = e.clientX + 14 + tw > window.innerWidth ? e.clientX - tw - 14 : e.clientX + 14;
        const top = e.clientY + 14 + th > window.innerHeight ? e.clientY - th - 14 : e.clientY + 14;
        tt.style.left = Math.max(8, left) + "px";
        tt.style.top = Math.max(8, top) + "px";
        cv.style.cursor = "crosshair";
      } else {
        tt.style.display = "none";
        cv.style.cursor = "default";
      }
    });
    cv.addEventListener("mouseleave", () => {
      const tt = tooltipEl();
      if (tt) tt.style.display = "none";
    });
  }

  function drawArrow(ctx, x1, y1, x2, y2, color, width = 2) {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const len = Math.hypot(dx, dy);
    if (len < 3) return;
    const ang = Math.atan2(dy, dx);
    ctx.save();
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = width;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
    const head = Math.min(8, len * 0.45);
    ctx.beginPath();
    ctx.moveTo(x2, y2);
    ctx.lineTo(x2 - head * Math.cos(ang - 0.42), y2 - head * Math.sin(ang - 0.42));
    ctx.lineTo(x2 - head * Math.cos(ang + 0.42), y2 - head * Math.sin(ang + 0.42));
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  function drawEmptyNotice(ctx, w, h, t, text) {
    ctx.save();
    ctx.fillStyle = t.muted;
    ctx.font = `12px ${t.sans}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, w / 2, h / 2, w - 24);
    ctx.restore();
  }

  // =========================================================================
  // CHART 1: DSI × IMTP × BCR Quadrant Bubble + Squad Ellipse + 3-Session Trail
  // =========================================================================
  function drawDsiQuadrantChart(canvasId, { diagnosis, squadPoints, ellipse, trajectory, activeAthleteId }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const d = diagnosis.derived;
    if (d.imtp_rel == null || d.cmj_pf_bw == null) {
      drawEmptyNotice(ctx, w, h, t, "待补上拉峰值力和下蹲跳峰值力");
      return;
    }

    const pad = { l: 52, r: 20, t: 24, b: 42 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const xMin = Math.min(3, Math.floor((d.imtp_rel - .4) * 2) / 2);
    const xMax = Math.max(6.5, Math.ceil((d.imtp_rel + .4) * 2) / 2);
    const yMin = Math.min(1.8, d.cmj_pf_bw - .4), yMax = Math.max(4.6, d.cmj_pf_bw + .4);
    const xStep = Math.max(.5, Math.ceil((xMax - xMin) / 4) / 2);
    const yStep = Math.max(.5, Math.ceil((yMax - yMin) / 3) / 2);
    const sx = (v) => pad.l + ((v - xMin) / (xMax - xMin)) * pw;
    const sy = (v) => pad.t + ph - ((v - yMin) / (yMax - yMin)) * ph;

    ctx.strokeStyle = t.grid;
    ctx.lineWidth = 1;
    for (let xv = xMin; xv <= xMax; xv += xStep) {
      ctx.beginPath(); ctx.moveTo(sx(xv), pad.t); ctx.lineTo(sx(xv), pad.t + ph); ctx.stroke();
    }
    for (let yv = Math.ceil(yMin * 2) / 2; yv <= yMax; yv += yStep) {
      ctx.beginPath(); ctx.moveTo(pad.l, sy(yv)); ctx.lineTo(pad.l + pw, sy(yv)); ctx.stroke();
    }

    ctx.save();
    ctx.beginPath(); ctx.rect(pad.l, pad.t, pw, ph); ctx.clip();

    const imtpSpec = (diagnosis.standards?.tier_benchmarks || []).find(b => b.key === "imtp_rel_measured");
    const imtpEliLo = imtpSpec?.elite_bounds?.[0] ?? 4.6;
    const imtpEliHi = imtpSpec?.elite_bounds?.[1] ?? 6.0;
    const x45 = sx(imtpEliLo), x60 = sx(imtpEliHi);
    ctx.fillStyle = alpha(t.teal, 0.08);
    ctx.fillRect(x45, pad.t, x60 - x45, ph);
    ctx.strokeStyle = alpha(t.teal, 0.45);
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(x45, pad.t); ctx.lineTo(x45, pad.t + ph);
    ctx.moveTo(x60, pad.t); ctx.lineTo(x60, pad.t + ph);
    ctx.stroke();

    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.moveTo(sx(xMin), sy(.8 * xMin));
    ctx.lineTo(sx(xMax), sy(.8 * xMax));
    ctx.lineTo(sx(xMax), sy(.6 * xMax));
    ctx.lineTo(sx(xMin), sy(.6 * xMin));
    ctx.closePath();
    ctx.fillStyle = alpha(t.cobalt, 0.075);
    ctx.fill();

    ctx.setLineDash([6, 4]); ctx.lineWidth = 1.6;
    ctx.strokeStyle = t.amber;
    ctx.beginPath(); ctx.moveTo(sx(xMin), sy(.8 * xMin)); ctx.lineTo(sx(xMax), sy(.8 * xMax)); ctx.stroke();
    ctx.strokeStyle = t.cobalt;
    ctx.beginPath(); ctx.moveTo(sx(xMin), sy(.6 * xMin)); ctx.lineTo(sx(xMax), sy(.6 * xMax)); ctx.stroke();
    ctx.setLineDash([]);

    if (ellipse) {
      ctx.save();
      ctx.strokeStyle = alpha(t.slate, 0.55);
      ctx.fillStyle = alpha(t.slate, 0.05);
      ctx.lineWidth = 1.2;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      for (let i = 0; i <= 64; i++) {
        const th = (i / 64) * Math.PI * 2;
        const lx = ellipse.rx * Math.cos(th);
        const ly = ellipse.ry * Math.sin(th);
        const rx = ellipse.cx + lx * Math.cos(ellipse.angle_rad) - ly * Math.sin(ellipse.angle_rad);
        const ry = ellipse.cy + lx * Math.sin(ellipse.angle_rad) + ly * Math.cos(ellipse.angle_rad);
        if (i === 0) ctx.moveTo(sx(rx), sy(ry));
        else ctx.lineTo(sx(rx), sy(ry));
      }
      ctx.closePath(); ctx.fill(); ctx.stroke();
      ctx.restore();
    }

    ctx.font = `600 10.5px ${t.sans}`;
    ctx.fillStyle = t.amber; ctx.textAlign = "left";
    ctx.fillText("DSI > 0.80 · 补绝对最大力量", pad.l + 8, pad.t + 16);
    ctx.fillStyle = t.teal;
    ctx.fillText(`精英产力带 ${imtpEliLo}–${imtpEliHi} BW`, x45 + 6, pad.t + 16);
    ctx.fillStyle = t.cobalt; ctx.textAlign = "right";
    ctx.fillText("DSI < 0.60 · 练 250ms 点火与弹道", pad.l + pw - 8, pad.t + ph - 10);

    (squadPoints || []).forEach((pt) => {
      if (pt.athlete_id === activeAthleteId || pt.x == null || pt.y == null) return;
      const px = sx(pt.x), py = sy(pt.y);
      const r = Math.max(6, Math.min(14, 5 + ((pt.bcr || 0.62) - 0.45) * 34));
      ctx.beginPath(); ctx.arc(px, py, r, 0, Math.PI * 2);
      ctx.fillStyle = alpha(t.slate, 0.28); ctx.fill();
      ctx.strokeStyle = alpha(t.slate, 0.72); ctx.lineWidth = 1.2; ctx.stroke();
      ctx.fillStyle = t.ink2; ctx.font = `10px ${t.mono}`; ctx.textAlign = "center";
      ctx.fillText(pt.jersey || (pt.name || "").slice(0, 2), px, py - r - 3);
      hits.push({
        x: px, y: py, r,
        html: `<b>${tooltipText(pt.name)}</b> (${tooltipText(pt.jersey)})<br>IMTP: ${pt.x} BW · CMJ PF: ${pt.y} BW<br>DSI: ${pt.dsi ?? "-"} · BCR: ${pt.bcr ?? "-"}`,
      });
    });

    if (trajectory && trajectory.length >= 2) {
      const pts = trajectory.map((p, idx) => ({
        ...p,
        x: idx === trajectory.length - 1 ? d.imtp_rel : p.x,
        y: idx === trajectory.length - 1 ? d.cmj_pf_bw : p.y,
      })).filter((p) => p.x != null && p.y != null);
      for (let i = 0; i < pts.length - 1; i++) {
        const a = pts[i], b = pts[i + 1];
        drawArrow(ctx, sx(a.x), sy(a.y), sx(b.x), sy(b.y), alpha(t.cobalt, 0.45 + i * 0.25), 2);
        ctx.beginPath(); ctx.arc(sx(a.x), sy(a.y), 4, 0, Math.PI * 2);
        ctx.fillStyle = alpha(t.cobalt, 0.55); ctx.fill();
        hits.push({
          x: sx(a.x), y: sy(a.y), r: 6,
          html: `<b>历史追踪 · ${tooltipText(a.date)}</b><br>IMTP: ${a.x} BW · CMJ PF: ${a.y} BW<br>RSImod: ${a.rsi_mod ?? "-"}`,
        });
      }
    }

    const rfdiSpec = (diagnosis.standards?.tier_benchmarks || []).find(b => b.key === "rfdi_pct");
    const rfdiEli = rfdiSpec?.elite_bounds?.[0] ?? 82;
    const ax = sx(d.imtp_rel), ay = sy(d.cmj_pf_bw);
    const ar = Math.max(9, Math.min(18, 7 + ((d.bcr || 0.62) - 0.45) * 38));
    const etaPass = d.eta_250 == null || d.eta_250 >= rfdiEli;
    ctx.beginPath(); ctx.arc(ax, ay, ar + 4, 0, Math.PI * 2);
    ctx.strokeStyle = d.eta_250 == null ? t.slate : etaPass ? t.teal : t.crimson; ctx.lineWidth = 2.5; ctx.stroke();
    ctx.beginPath(); ctx.arc(ax, ay, ar, 0, Math.PI * 2);
    ctx.fillStyle = alpha(t.cobalt, 0.85); ctx.fill();
    ctx.fillStyle = "#ffffff"; ctx.font = `700 10px ${t.mono}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(d.dsi ? d.dsi.toFixed(2) : "-", ax, ay);

    hits.push({
      x: ax, y: ay, r: ar + 4,
      html: `<b>当前聚焦运动员</b>${d.imtp_is_proxy ? " (L2 深蹲代理)" : ""}<br>IMTP: <b>${d.imtp_rel} BW</b> · CMJ PF: <b>${d.cmj_pf_bw} BW</b><br>DSI: <b>${d.dsi}</b> · BCR(半径): <b>${d.bcr ?? "-"}</b><br>250ms 兑现率(外环): <b>${d.eta_250 ?? "-"}%</b>`,
    });
    ctx.restore();

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph); ctx.stroke();

    ctx.fillStyle = t.muted; ctx.font = `11px ${t.mono}`;
    ctx.textAlign = "center"; ctx.textBaseline = "top";
    for (let xv = xMin; xv <= xMax; xv += xStep) ctx.fillText(xv.toFixed(1), sx(xv), pad.t + ph + 6);
    ctx.textAlign = "right"; ctx.textBaseline = "middle";
    for (let yv = Math.ceil(yMin * 2) / 2; yv <= yMax; yv += yStep) ctx.fillText(yv.toFixed(1), pad.l - 7, sy(yv));

    ctx.fillStyle = t.ink2; ctx.font = `600 11px ${t.sans}`; ctx.textAlign = "center";
    ctx.fillText(d.imtp_is_proxy ? "最大产力轴 · IMTP 回归代理 (BW)" : "IMTP 相对峰值力 (BW)", pad.l + pw / 2, h - 10);
    ctx.save(); ctx.translate(14, pad.t + ph / 2); ctx.rotate(-Math.PI / 2);
    ctx.fillText("CMJ 相对峰值力 (BW)", 0, 0); ctx.restore();
  }

  // =========================================================================
  // CHART 2: IMTP Ignition Ladder & 12,000 N/s Slope Envelope
  // =========================================================================
  function drawImtpIgnitionChart(canvasId, { diagnosis }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const d = diagnosis.derived;
    const entries = [
      ["静立", 1], ["100 ms", d.imtp_f100_n == null ? null : d.imtp_f100_n / d.bw_n],
      ["250 ms", d.imtp_f250_n == null ? null : d.imtp_f250_n / d.bw_n], ["峰值", d.imtp_rel],
    ].filter(([, value]) => value != null);
    if (d.imtp_rel == null || d.imtp_is_proxy) {
      drawEmptyNotice(ctx, w, h, t, "待补 IMTP 实测峰值力");
      return;
    }
    const maxY = Math.ceil(Math.max(...entries.map(([, v]) => v || 0), 4)) + 1;
    const sy = val => h - 36 - (h - 60) * val / maxY;
    const col = (w - 54) / entries.length;
    ctx.font = "11px " + t.mono;
    for (let i = 0; i <= maxY; i += Math.max(1, Math.ceil(maxY / 8))) {
      ctx.strokeStyle = t.grid;
      ctx.beginPath(); ctx.moveTo(44, sy(i)); ctx.lineTo(w - 10, sy(i)); ctx.stroke();
      ctx.fillStyle = t.muted; ctx.textAlign = "right"; ctx.fillText(i + " BW", 38, sy(i) + 4);
    }
    entries.forEach(([label, val], i) => {
      const x = 44 + col * (i + .5);
      ctx.textAlign = "center"; ctx.fillStyle = t.muted;
      ctx.fillText(label, x, h - 15);
      ctx.fillStyle = label === "峰值" ? t.teal : t.cobalt;
      ctx.fillRect(x - col * .23, sy(val), col * .46, sy(0) - sy(val));
      ctx.fillText(val.toFixed(2), x, sy(val) - 8);
    });
  }

  // =========================================================================
  // CHART 3: Phase-Aligned Dual Waveform Overlay (F-t & v-t: Current vs PB)
  // =========================================================================
  function drawPhaseWaveformChart(canvasId, { waveforms }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    if (!waveforms || !waveforms.current || !waveforms.current.series) {
      drawEmptyNotice(ctx, w, h, t, "无时相波形数据");
      return;
    }

    const cur = waveforms.current;
    const pb = waveforms.pb_baseline;
    const pad = { l: 48, r: 48, t: 24, b: 36 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;

    const curTo = cur.phases_ms?.takeoff;
    const seriesLastT = cur.series.t_ms?.length ? cur.series.t_ms[cur.series.t_ms.length - 1] : 900;
    const maxTo = Math.max(curTo ?? seriesLastT, pb?.phases_ms?.takeoff || 0) + 120;
    const xMin = Math.min(-80, cur.series.t_ms?.length ? cur.series.t_ms[0] : -80), xMax = Math.max(900, maxTo);
    const curForces = [...(cur.series.fz_bw || []), ...(pb?.series?.fz_bw || [])].filter(Number.isFinite);
    const curVels = [...(cur.series.vel_ms || []), ...(pb?.series?.vel_ms || [])].filter(Number.isFinite);
    const fMin = 0, fMax = Math.max(4.2, ...(curForces.length ? [Math.max(...curForces) * 1.06] : [4.2]));
    const vMin = Math.min(-2.2, ...(curVels.length ? [Math.min(...curVels) * 1.06] : [-2.2]));
    const vMax = Math.max(3.8, ...(curVels.length ? [Math.max(...curVels) * 1.06] : [3.8]));

    const sx = (ms) => pad.l + ((ms - xMin) / (xMax - xMin)) * pw;
    const syF = (bw) => pad.t + ph - ((bw - fMin) / (fMax - fMin)) * ph;
    const syV = (v) => pad.t + ph - ((v - vMin) / (vMax - vMin)) * ph;

    ctx.save();
    ctx.beginPath(); ctx.rect(pad.l, pad.t, pw, ph); ctx.clip();

    const phm = cur.phases_ms;
    const drawBand = (a, b, col, lbl) => {
      const x1 = sx(a), x2 = sx(b);
      ctx.fillStyle = col;
      ctx.fillRect(x1, pad.t, x2 - x1, ph);
      if (x2 - x1 > 44) {
        ctx.fillStyle = t.muted; ctx.font = `600 10px ${t.sans}`; ctx.textAlign = "center";
        ctx.fillText(lbl, (x1 + x2) / 2, pad.t + 12);
      }
    };
    if (phm.unweighting_end != null && phm.unweighting_end > 0) drawBand(0, phm.unweighting_end, alpha(t.slate, 0.08), "卸载期");
    if (phm.unweighting_end != null && phm.braking_end != null && phm.braking_end > phm.unweighting_end) drawBand(phm.unweighting_end, phm.braking_end, alpha(t.amber, 0.11), "离心制动");
    if (phm.braking_end != null && phm.takeoff != null && phm.takeoff > phm.braking_end) drawBand(phm.braking_end, phm.takeoff, alpha(t.teal, 0.10), "向心推进");

    ctx.strokeStyle = t.grid; ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(pad.l, syF(1.0)); ctx.lineTo(pad.l + pw, syF(1.0)); ctx.stroke();
    ctx.setLineDash([]);

    const plotLine = (xs, ys, yMap, color, width, dash = []) => {
      ctx.strokeStyle = color; ctx.lineWidth = width; ctx.setLineDash(dash);
      ctx.beginPath();
      let started = false;
      for (let i = 0; i < xs.length; i++) {
        if (xs[i] < xMin || xs[i] > xMax) continue;
        const px = sx(xs[i]), py = yMap(ys[i]);
        if (!started) { ctx.moveTo(px, py); started = true; } else ctx.lineTo(px, py);
      }
      ctx.stroke(); ctx.setLineDash([]);
    };

    if (pb) {
      plotLine(pb.series.t_ms, pb.series.fz_bw, syF, alpha(t.slate, 0.8), 1.6, [5, 4]);
      plotLine(pb.series.t_ms, pb.series.vel_ms, syV, alpha(t.teal, 0.55), 1.3, [3, 3]);
    }
    plotLine(cur.series.t_ms, cur.series.fz_bw, syF, t.cobalt, 2.3);
    plotLine(cur.series.t_ms, cur.series.vel_ms, syV, t.teal, 1.8);

    for (let i = 0; i < cur.series.t_ms.length; i += 4) {
      const tm = cur.series.t_ms[i];
      if (tm < xMin || tm > xMax) continue;
      hits.push({
        x: sx(tm), y: syF(cur.series.fz_bw[i]), r: 7,
        html: `<b>t = ${tm.toFixed(0)} ms (启动点对齐)</b><br>垂直力 Fz: <b>${cur.series.fz_bw[i]} BW</b><br>质心速度 v: <b>${cur.series.vel_ms[i]} m/s</b>`,
      });
    }

    if (phm.takeoff != null) {
      ctx.strokeStyle = t.crimson; ctx.lineWidth = 1.2; ctx.setLineDash([2, 2]);
      ctx.beginPath(); ctx.moveTo(sx(phm.takeoff), pad.t); ctx.lineTo(sx(phm.takeoff), pad.t + ph); ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = t.crimson; ctx.font = `600 10px ${t.mono}`; ctx.textAlign = "left";
      ctx.fillText(`TO ${phm.takeoff.toFixed(0)}ms`, sx(phm.takeoff) + 4, pad.t + 26);
    }
    ctx.restore();

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph);
    ctx.moveTo(pad.l + pw, pad.t); ctx.lineTo(pad.l + pw, pad.t + ph);
    ctx.stroke();

    ctx.fillStyle = t.muted; ctx.font = `10.5px ${t.mono}`;
    ctx.textAlign = "center"; ctx.textBaseline = "top";
    for (let ms = 0; ms <= xMax; ms += 200) ctx.fillText(`${ms}ms`, sx(ms), pad.t + ph + 5);
    ctx.textAlign = "right"; ctx.textBaseline = "middle";
    [0, 1, 2, 3, 4].forEach((v) => ctx.fillText(`${v}BW`, pad.l - 5, syF(v)));
    ctx.textAlign = "left"; ctx.fillStyle = t.teal;
    [-2, -1, 0, 1, 2, 3].forEach((v) => ctx.fillText(`${v}m/s`, pad.l + pw + 5, syV(v)));

    ctx.font = `10px ${t.sans}`; ctx.textAlign = "right";
    ctx.fillStyle = t.cobalt; ctx.fillText("— 本次 F(t)", pad.l + pw - 8, pad.t + ph - 26);
    if (pb) {
      ctx.fillStyle = t.slate;
      ctx.fillText("-- 历史实测 F(t)", pad.l + pw - 8, pad.t + ph - 14);
    }
    ctx.fillStyle = t.teal; ctx.fillText("— 质心速度 v(t)", pad.l + pw - 96, pad.t + ph - 14);
  }

  // =========================================================================
  // CHART 4: 4-Layer Inter-Limb Asymmetry Butterfly + Mahalanobis D_M^2 Gauge
  // =========================================================================
  function drawAsymmetryButterflyChart(canvasId, { diagnosis }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const d = diagnosis.derived;
    const gateA = diagnosis.gates.safety_mahalanobis;

    const splitX = gateA.complete ? Math.round(w * 0.68) : w;
    const pad = { l: 112, r: 16, t: 28, b: 32 };
    const bwArea = splitX - pad.l - 12;
    const midX = pad.l + bwArea / 2;
    const maxPct = 25;
    const pxPerPct = (bwArea / 2) / maxPct;

    const rows = [
      { label: "1. CMJ 向心推进", val: d.cmj_asym_con, desc: "双腿向上推离阶段左右冲量差" },
      { label: "2. CMJ 离心制动", val: d.cmj_asym_ecc, desc: "双腿下蹲急停阶段左右冲量差（易藏伤后代偿）" },
      { label: "3. 30cm 落地缓冲", val: d.tts_asym, desc: "30cm 跳箱着地峰值/冲量左右偏载" },
      { label: "4. 单腿叉腰 DJ", val: d.ila_rsi_signed ?? d.ila_rsi_pct, desc: "去摆臂单腿跌落跳 RSI 左右真实失衡" },
    ].filter(row => row.val != null);
    if (!rows.length) return;

    const plotTop = pad.t;
    const plotH = h - pad.t - pad.b;
    const rowH = plotH / rows.length;

    const fillZone = (p1, p2, col) => {
      ctx.fillStyle = col;
      ctx.fillRect(midX + p1 * pxPerPct, plotTop, (p2 - p1) * pxPerPct, plotH);
      ctx.fillRect(midX - p2 * pxPerPct, plotTop, (p2 - p1) * pxPerPct, plotH);
    };
    const asymSpecB = (diagnosis.standards?.tier_benchmarks || []).find(b => b.key === "cmj_asym_ecc_abs");
    const asymRegB = asymSpecB?.regular_bounds?.[1] ?? 9;
    fillZone(asymRegB, 15, alpha(t.amber, 0.11));
    fillZone(15, maxPct, alpha(t.crimson, 0.12));

    [-15, -asymRegB, 0, asymRegB, 15].forEach((p) => {
      ctx.strokeStyle = Math.abs(p) === 15 ? t.crimson : (Math.abs(p) === asymRegB ? t.amber : t.axis);
      ctx.lineWidth = p === 0 ? 1.4 : 1;
      ctx.setLineDash(p === 0 ? [] : [3, 3]);
      ctx.beginPath(); ctx.moveTo(midX + p * pxPerPct, plotTop); ctx.lineTo(midX + p * pxPerPct, plotTop + plotH); ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = t.muted; ctx.font = `10px ${t.mono}`; ctx.textAlign = "center";
      ctx.fillText(p === 0 ? "0%" : `${p > 0 ? "+" : ""}${p}%`, midX + p * pxPerPct, plotTop + plotH + 12);
    });

    ctx.font = `600 10px ${t.sans}`; ctx.fillStyle = t.muted;
    ctx.textAlign = "left"; ctx.fillText("← 右侧偏高 (R)", pad.l, plotTop - 10);
    ctx.textAlign = "right"; ctx.fillText("左侧偏高 (L) →", pad.l + bwArea, plotTop - 10);

    rows.forEach((row, idx) => {
      const cy = plotTop + idx * rowH + rowH / 2;
      const barH = Math.min(22, rowH * 0.46);
      const clamped = Math.max(-maxPct, Math.min(maxPct, row.val));
      const absV = Math.abs(row.val);
      const col = absV > 15 ? t.crimson : (absV > asymRegB ? t.amber : t.teal);

      ctx.fillStyle = t.ink; ctx.font = `600 11px ${t.sans}`; ctx.textAlign = "right"; ctx.textBaseline = "middle";
      ctx.fillText(row.label, pad.l - 10, cy);

      const bw = Math.max(2, Math.abs(clamped) * pxPerPct);
      const bx = absV < 0.05 ? (midX - 1) : (clamped > 0 ? midX : midX + clamped * pxPerPct);
      ctx.fillStyle = alpha(col, 0.85);
      ctx.fillRect(bx, cy - barH / 2, bw, barH);

      ctx.fillStyle = col; ctx.font = `700 10.5px ${t.mono}`;
      ctx.textAlign = clamped >= 0 ? "left" : "right";
      ctx.fillText(`${absV.toFixed(1)}%`, clamped >= 0 ? bx + bw + 4 : bx - 4, cy);

      const sideTxt = absV < 0.05 ? "左右均衡" : (row.val > 0 ? "左偏强" : "右偏强");
      hits.push({
        type: "rect", x: pad.l, y: cy - rowH / 2, w: bwArea, h: rowH,
        html: `<b>${tooltipText(row.label)}</b><br>实测不对称度: <b>${absV.toFixed(1)}%</b> (${sideTxt})<br>${tooltipText(row.desc)}`,
      });
    });

    // Right Panel: Mahalanobis D_M^2 Chi-Square Gauge
    if (!gateA.complete) return;
    const gx = splitX + 10;
    const gw = w - gx - 12;
    ctx.strokeStyle = t.grid;
    ctx.beginPath(); ctx.moveTo(splitX, 16); ctx.lineTo(splitX, h - 16); ctx.stroke();

    ctx.fillStyle = t.ink; ctx.font = `700 11.5px ${t.sans}`; ctx.textAlign = "center";
    ctx.fillText("单侧马氏偏离探索仪", gx + gw / 2, 24);
    ctx.fillStyle = t.muted; ctx.font = `10px ${t.mono}`;
    ctx.fillText("4D 单侧联合偏离分数", gx + gw / 2, 39);

    const cx = gx + gw / 2;
    const cyGauge = h * 0.56;
    const rad = Math.min(gw * 0.42, h * 0.28);
    const maxDm2 = 24.0;
    const valDm2 = Math.min(maxDm2, gateA.d_m2);
    const ang = (v) => Math.PI + (v / maxDm2) * Math.PI;
    const drawArc = (a1, a2, col) => {
      ctx.beginPath(); ctx.arc(cx, cyGauge, rad, a1, a2);
      ctx.strokeStyle = col; ctx.lineWidth = 11; ctx.stroke();
    };
    drawArc(ang(0), ang(9.49), alpha(t.teal, 0.35));
    drawArc(ang(9.49), ang(13.28), alpha(t.amber, 0.45));
    drawArc(ang(13.28), ang(maxDm2), alpha(t.crimson, 0.45));

    const nAng = ang(valDm2);
    const needleCol = gateA.veto ? t.crimson : (gateA.d_m2 > 9.49 ? t.amber : t.teal);
    ctx.beginPath(); ctx.moveTo(cx, cyGauge);
    ctx.lineTo(cx + (rad - 2) * Math.cos(nAng), cyGauge + (rad - 2) * Math.sin(nAng));
    ctx.strokeStyle = needleCol; ctx.lineWidth = 2.5; ctx.stroke();
    ctx.beginPath(); ctx.arc(cx, cyGauge, 4.5, 0, Math.PI * 2); ctx.fillStyle = needleCol; ctx.fill();

    ctx.fillStyle = needleCol; ctx.font = `700 18px ${t.mono}`; ctx.textAlign = "center";
    ctx.fillText(`D²=${gateA.d_m2.toFixed(1)}`, cx, cyGauge + 26);
    ctx.fillStyle = t.muted; ctx.font = `10.5px ${t.mono}`;
    ctx.fillText(gateA.p_value == null ? "参考线 13.28 · 未校准 p 值" : `参考线 13.28 | p=${gateA.p_value}`, cx, cyGauge + 44);
    ctx.fillStyle = gateA.veto ? t.crimson : (gateA.warning ? t.amber : t.teal); ctx.font = `700 11px ${t.sans}`;
    ctx.fillText(
      gateA.veto ? "单项红线保护已启用" : (gateA.mahalanobis_only_hidden ? "多指标偏离 · 建议复核" : "已测项未超联合参考线"),
      cx, cyGauge + 62
    );
  }

  // =========================================================================
  // CHART 5 (DEDICATED): Multi-Box Height DJ Optimal Curve (20/30/45/60cm)
  // =========================================================================
  function drawDjBoxCurveChart(canvasId, { diagnosis }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const bc = diagnosis.box_curve;
    if (!bc || !bc.available) {
      drawEmptyNotice(ctx, w, h, t, "待补同箱高 RSI 与触地时间");
      return;
    }

    const pad = { l: 50, r: 52, t: 28, b: 40 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const pts = bc.points;
    const sx = (i) => pad.l + ((i + 0.5) / pts.length) * pw;
    const syRsi = (v) => pad.t + ph - ((Math.max(0.8, Math.min(3.5, v)) - 0.8) / 2.7) * ph;
    const syCt = (ms) => pad.t + ph - ((Math.max(110, Math.min(320, ms)) - 110) / 210) * ph;

    // Grid
    ctx.strokeStyle = t.grid; ctx.lineWidth = 1;
    [1.2, 1.8, 2.4, 3.0].forEach((v) => {
      ctx.beginPath(); ctx.moveTo(pad.l, syRsi(v)); ctx.lineTo(pad.l + pw, syRsi(v)); ctx.stroke();
    });

    // CT > 250ms Overload Shading
    const y250 = syCt(250);
    ctx.fillStyle = alpha(t.crimson, 0.08);
    ctx.fillRect(pad.l, pad.t, pw, Math.max(0, y250 - pad.t));
    ctx.strokeStyle = t.crimson; ctx.lineWidth = 1.4; ctx.setLineDash([5, 4]);
    ctx.beginPath(); ctx.moveTo(pad.l, y250); ctx.lineTo(pad.l + pw, y250); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = t.crimson; ctx.font = `600 10px ${t.mono}`; ctx.textAlign = "right";
    ctx.fillText("CT = 250ms 快速SSC红线", pad.l + pw - 6, y250 - 5);

    // RSI Vertical Bars (background)
    const barW = Math.min(44, (pw / pts.length) * 0.42);
    pts.forEach((p, i) => {
      const x = sx(i);
      const yr = syRsi(p.rsi);
      const isOpt = p.box_cm === bc.optimal_box_cm;
      ctx.fillStyle = isOpt ? alpha(t.teal, 0.24) : alpha(t.cobalt, 0.14);
      ctx.fillRect(x - barW / 2, yr, barW, pad.t + ph - yr);
      if (isOpt) {
        ctx.strokeStyle = t.teal; ctx.lineWidth = 1.5;
        ctx.strokeRect(x - barW / 2, yr, barW, pad.t + ph - yr);
      }
    });

    // RSI Curve (cobalt) & CT Curve (amber dashed)
    ctx.strokeStyle = t.cobalt; ctx.lineWidth = 2.4;
    ctx.beginPath();
    pts.forEach((p, i) => (i === 0 ? ctx.moveTo(sx(i), syRsi(p.rsi)) : ctx.lineTo(sx(i), syRsi(p.rsi))));
    ctx.stroke();

    ctx.strokeStyle = t.amber; ctx.lineWidth = 2.0; ctx.setLineDash([5, 3]);
    ctx.beginPath();
    pts.forEach((p, i) => (i === 0 ? ctx.moveTo(sx(i), syCt(p.ct_ms)) : ctx.lineTo(sx(i), syCt(p.ct_ms))));
    ctx.stroke();
    ctx.setLineDash([]);

    pts.forEach((p, i) => {
      const x = sx(i), yr = syRsi(p.rsi), yc = syCt(p.ct_ms);
      const isOpt = p.box_cm === bc.optimal_box_cm;
      ctx.beginPath(); ctx.arc(x, yr, isOpt ? 7 : 5, 0, Math.PI * 2);
      ctx.fillStyle = isOpt ? t.teal : t.cobalt; ctx.fill();
      ctx.strokeStyle = t.bg; ctx.lineWidth = 1.5; ctx.stroke();

      ctx.beginPath(); ctx.arc(x, yc, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = p.ct_ms > 250 ? t.crimson : t.amber; ctx.fill();

      // Data labels
      ctx.fillStyle = isOpt ? t.teal : t.cobalt; ctx.font = `700 10.5px ${t.mono}`; ctx.textAlign = "center";
      ctx.fillText(isOpt ? `★ ${p.rsi}` : `${p.rsi}`, x, yr - 12);
      ctx.fillStyle = p.ct_ms > 250 ? t.crimson : t.amber; ctx.font = `10px ${t.mono}`;
      ctx.fillText(`${p.ct_ms}ms`, x, yc + 14);

      ctx.fillStyle = t.ink; ctx.font = `600 11px ${t.mono}`;
      ctx.fillText(`${p.box_cm} cm`, x, pad.t + ph + 14);

      hits.push({
        type: "rect", x: x - barW, y: pad.t, w: barW * 2, h: ph,
        html: `<b>${p.box_cm} cm 跌落跳${isOpt ? " ★ 最优锁定箱高" : ""}</b><br>RSI_FT: <b>${p.rsi}</b> · 触地 CT: <b>${p.ct_ms} ms</b><br>${p.ct_ms > 250 ? "⚠ 触地超 250ms，已退化为慢速 SSC" : "✓ 处于快速 SSC 窗口"}${p.estimated ? "<br><i>(基于 30/45cm 实测力学外推)</i>" : ""}`,
      });
    });

    // Dual Axes
    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph);
    ctx.moveTo(pad.l + pw, pad.t); ctx.lineTo(pad.l + pw, pad.t + ph);
    ctx.stroke();

    ctx.fillStyle = t.cobalt; ctx.font = `10.5px ${t.mono}`; ctx.textAlign = "right";
    [1.2, 1.8, 2.4, 3.0].forEach((v) => ctx.fillText(v.toFixed(1), pad.l - 6, syRsi(v) + 3));
    ctx.fillStyle = t.amber; ctx.textAlign = "left";
    [140, 190, 250, 300].forEach((v) => ctx.fillText(`${v}ms`, pad.l + pw + 5, syCt(v) + 3));

    ctx.font = `600 10.5px ${t.sans}`; ctx.textAlign = "left";
    ctx.fillStyle = t.cobalt; ctx.fillText("■/— RSI_FT (左轴)", pad.l + 6, 15);
    ctx.fillStyle = t.amber; ctx.fillText("-- 触地时间 CT (右轴)", pad.l + 125, 15);
    if (bc.optimal_box_cm != null) {
      ctx.fillStyle = t.teal; ctx.fillText(`候选 ${bc.optimal_box_cm}cm`, pad.l + 265, 15);
    }
  }

  // =========================================================================
  // CHART 6 (DEDICATED): 30cm Tri-State Phase Space (TTS <-> DJ30 <-> DJ45 <-> SL-DJ)
  // =========================================================================
  function drawTriStatePhaseChart(canvasId, { diagnosis }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const ts = diagnosis.tri_state;
    if (!ts || !ts.points || !ts.points.length) {
      drawEmptyNotice(ctx, w, h, t, "无 30cm 同高三态数据");
      return;
    }

    const pad = { l: 54, r: 22, t: 26, b: 40 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const ctMin = 130, ctMax = 350;
    const kMin = 0.05, kMax = 0.95;
    const sx = (ct) => pad.l + ((Math.min(ctMax, Math.max(ctMin, ct)) - ctMin) / (ctMax - ctMin)) * pw;
    const sy = (k) => pad.t + ph - ((Math.min(kMax, Math.max(kMin, k)) - kMin) / (kMax - kMin)) * ph;

    // Grid
    ctx.strokeStyle = t.grid; ctx.lineWidth = 1;
    [150, 200, 250, 300].forEach((v) => {
      ctx.beginPath(); ctx.moveTo(sx(v), pad.t); ctx.lineTo(sx(v), pad.t + ph); ctx.stroke();
    });
    [0.2, 0.4, 0.6, 0.8].forEach((v) => {
      ctx.beginPath(); ctx.moveTo(pad.l, sy(v)); ctx.lineTo(pad.l + pw, sy(v)); ctx.stroke();
    });

    // Quadrant Zones
    ctx.fillStyle = alpha(t.teal, 0.08);
    ctx.fillRect(pad.l, pad.t, sx(210) - pad.l, sy(0.45) - pad.t);
    ctx.fillStyle = alpha(t.crimson, 0.07);
    ctx.fillRect(sx(250), sy(0.45), pad.l + pw - sx(250), pad.t + ph - sy(0.45));

    ctx.strokeStyle = alpha(t.crimson, 0.45); ctx.setLineDash([4, 3]);
    ctx.beginPath(); ctx.moveTo(sx(250), pad.t); ctx.lineTo(sx(250), pad.t + ph); ctx.stroke();
    ctx.setLineDash([]);

    ctx.font = `600 10px ${t.sans}`;
    ctx.fillStyle = t.teal; ctx.textAlign = "left";
    ctx.fillText("精英快速刚度区 (CT<210ms · 高刚度)", pad.l + 8, pad.t + 14);
    ctx.fillStyle = t.crimson; ctx.textAlign = "right";
    ctx.fillText("触地膨胀 / 刚度坍塌区 (CT>250ms)", pad.l + pw - 8, pad.t + ph - 8);

    const pMap = {};
    ts.points.forEach((p) => { pMap[p.id] = p; });

    // Directional transition vectors: DJ30 -> DJ45 (Impact Yield/Gain) & DJ30 -> SL_L / SL_R (Unilateral Drop)
    if (pMap.DJ30 && pMap.DJ45) {
      const col = (diagnosis.derived.gamma_dj || 1) < 0.88 ? t.crimson : t.teal;
      drawArrow(ctx, sx(pMap.DJ30.ct_ms), sy(pMap.DJ30.stiffness_kn_kg), sx(pMap.DJ45.ct_ms), sy(pMap.DJ45.stiffness_kn_kg), col, 2.2);
    }
    if (pMap.DJ30 && pMap.SL_L) {
      drawArrow(ctx, sx(pMap.DJ30.ct_ms), sy(pMap.DJ30.stiffness_kn_kg), sx(pMap.SL_L.ct_ms), sy(pMap.SL_L.stiffness_kn_kg), alpha(t.sky, 0.65), 1.5);
    }
    if (pMap.DJ30 && pMap.SL_R) {
      drawArrow(ctx, sx(pMap.DJ30.ct_ms), sy(pMap.DJ30.stiffness_kn_kg), sx(pMap.SL_R.ct_ms), sy(pMap.SL_R.stiffness_kn_kg), alpha(t.crimson, 0.65), 1.5);
    }

    const styleMap = {
      DJ30: { col: t.cobalt, tag: "30cm 双腿DJ" },
      DJ45: { col: t.teal, tag: "45cm 高箱DJ" },
      SL_L: { col: t.sky, tag: "左腿叉腰DJ" },
      SL_R: { col: t.crimson, tag: "右腿叉腰DJ" },
      TTS30: { col: t.amber, tag: "30cm 刹停TTS" },
    };
    ts.points.forEach((p) => {
      if (p.stiffness_kn_kg == null) return;
      const x = sx(p.ct_ms), y = sy(p.stiffness_kn_kg);
      const st = styleMap[p.id] || { col: t.slate, tag: p.id };
      ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2);
      ctx.fillStyle = st.col; ctx.fill();
      ctx.strokeStyle = t.bg; ctx.lineWidth = 1.8; ctx.stroke();

      ctx.fillStyle = t.ink; ctx.font = `600 10.5px ${t.sans}`; ctx.textAlign = "left";
      ctx.fillText(st.tag, x + 10, y + 3);
      hits.push({
        x, y, r: 10,
        html: `<b>${p.label}</b><br>${p.raw_tts_ms ? `30cm 落地稳定 TTS: <b>${p.raw_tts_ms} ms</b>` : `触地时间 CT: <b>${p.ct_ms} ms</b> · RSI: <b>${p.rsi}</b>`}<br>归一化有效刚度/缓冲指数: <b>${p.stiffness_kn_kg} kN/m/kg</b>`,
      });
    });

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph); ctx.stroke();
    ctx.fillStyle = t.muted; ctx.font = `10.5px ${t.mono}`; ctx.textAlign = "center";
    [150, 200, 250, 300, 350].forEach((v) => ctx.fillText(`${v}ms`, sx(v), pad.t + ph + 14));
    ctx.textAlign = "right";
    [0.2, 0.4, 0.6, 0.8].forEach((v) => ctx.fillText(v.toFixed(1), pad.l - 6, sy(v) + 3));

    ctx.fillStyle = t.ink2; ctx.font = `600 11px ${t.sans}`; ctx.textAlign = "center";
    ctx.fillText("触地耗时 CT / 等效缓冲时窗 (ms)", pad.l + pw / 2, h - 10);
    ctx.save(); ctx.translate(14, pad.t + ph / 2); ctx.rotate(-Math.PI / 2);
    ctx.fillText("归一化垂直刚度 (kN/m/kg)", 0, 0); ctx.restore();
  }

  // =========================================================================
  // CHART 7 (DEDICATED): 10-Hop Akimbo Stiffness-CT Phase Drift Trajectory
  // =========================================================================
  function drawHop10PhaseDriftChart(canvasId, { diagnosis }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const h10 = diagnosis.hop10_detail;
    if (!h10 || !h10.available || !h10.hops.length) {
      drawEmptyNotice(ctx, w, h, t, "L2 降级模式未录入十连跳（叉腰）序列");
      return;
    }

    const valid = h10.hops.filter((x) => !x.excluded_hop1);
    const pad = { l: 54, r: 22, t: 26, b: 40 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;

    const cts = valid.map((p) => p.ct_ms);
    const ks = valid.map((p) => p.k_kn_m_kg);
    const ctMin = Math.min(140, Math.floor((Math.min(...cts) - 12) / 10) * 10);
    const ctMax = Math.max(255, Math.ceil((Math.max(...cts) + 18) / 10) * 10);
    const kMin = Math.max(0.15, Math.min(...ks) - 0.08);
    const kMax = Math.max(0.85, Math.max(...ks) + 0.08);
    const sx = (v) => pad.l + ((v - ctMin) / (ctMax - ctMin)) * pw;
    const sy = (v) => pad.t + ph - ((v - kMin) / (kMax - kMin)) * ph;

    // Grid
    ctx.strokeStyle = t.grid; ctx.lineWidth = 1;
    for (let c = ctMin; c <= ctMax; c += Math.max(25, Math.ceil((ctMax - ctMin) / 8))) {
      ctx.beginPath(); ctx.moveTo(sx(c), pad.t); ctx.lineTo(sx(c), pad.t + ph); ctx.stroke();
    }
    for (let i = 0; i <= 4; i++) {
      const kv = kMin + (i / 4) * (kMax - kMin);
      ctx.beginPath(); ctx.moveTo(pad.l, sy(kv)); ctx.lineTo(pad.l + pw, sy(kv)); ctx.stroke();
    }

    // Optimal Top-Left Tight Cluster Zone
    ctx.fillStyle = alpha(t.teal, 0.09);
    ctx.fillRect(pad.l, pad.t, pw * 0.44, ph * 0.44);
    ctx.fillStyle = t.teal; ctx.font = `600 10px ${t.sans}`; ctx.textAlign = "left";
    ctx.fillText("理想高刚度团聚区（短触地·稳刚度）", pad.l + 8, pad.t + 14);

    const sdiSpec = (diagnosis.standards?.tier_benchmarks || []).find((b) => b.key === "sdi_10_pct");
    const sdiReg = sdiSpec?.regular_bounds?.[1] ?? 16;

    // Drift arrows hop 2 -> 10
    for (let i = 0; i < valid.length - 1; i++) {
      const a = valid[i], b = valid[i + 1];
      const frac = i / (valid.length - 1);
      const col = frac > 0.6 && h10.sdi_10_pct > sdiReg ? t.crimson : (frac > 0.45 ? t.amber : t.cobalt);
      drawArrow(ctx, sx(a.ct_ms), sy(a.k_kn_m_kg), sx(b.ct_ms), sy(b.k_kn_m_kg), col, 2.2);
    }

    valid.forEach((p) => {
      const x = sx(p.ct_ms), y = sy(p.k_kn_m_kg);
      const isK = p.hop === h10.inflection_k;
      if (isK) {
        ctx.beginPath(); ctx.arc(x, y, 12, 0, Math.PI * 2);
        ctx.strokeStyle = t.crimson; ctx.lineWidth = 2; ctx.setLineDash([3, 2]); ctx.stroke();
        ctx.setLineDash([]);
      }
      ctx.beginPath(); ctx.arc(x, y, isK ? 7 : 5.5, 0, Math.PI * 2);
      ctx.fillStyle = isK ? t.crimson : (p.hop <= 4 ? t.cobalt : (h10.sdi_10_pct > sdiReg ? t.amber : t.teal));
      ctx.fill();
      ctx.fillStyle = "#ffffff"; ctx.font = `700 9px ${t.mono}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText(String(p.hop), x, y);

      if (isK) {
        ctx.fillStyle = t.crimson; ctx.font = `700 10.5px ${t.sans}`; ctx.textAlign = "left";
        ctx.fillText(`崩盘拐点 k=${p.hop} (截断→${Math.max(4, p.hop - 1)}次簇)`, x + 14, y - 8);
      }
      hits.push({
        x, y, r: 10,
        html: `<b>第 ${p.hop} 跳（叉腰去摆臂）</b>${isK ? " ⚠ 刚度崩盘拐点" : ""}<br>触地 CT: <b>${p.ct_ms} ms</b> · 腾空 FT: ${p.ft_ms} ms<br>垂直刚度: <b>${p.k_kn_m_kg} kN/m/kg</b> (${p.k_rel} BW/m)`,
      });
    });

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph); ctx.stroke();
    ctx.fillStyle = t.muted; ctx.font = `10.5px ${t.mono}`; ctx.textAlign = "center"; ctx.textBaseline = "top";
    for (let c = ctMin; c <= ctMax; c += Math.max(25, Math.ceil((ctMax - ctMin) / 8))) ctx.fillText(`${c}`, sx(c), pad.t + ph + 6);
    ctx.textAlign = "right"; ctx.textBaseline = "middle";
    for (let i = 0; i <= 4; i++) {
      const kv = kMin + (i / 4) * (kMax - kMin);
      ctx.fillText(kv.toFixed(2), pad.l - 6, sy(kv));
    }

    ctx.fillStyle = t.ink2; ctx.font = `600 11px ${t.sans}`; ctx.textAlign = "center";
    ctx.fillText("单跳触地时间 Tc (ms) — 向右下方漂移=刚度雪崩", pad.l + pw / 2, h - 10);
    ctx.save(); ctx.translate(14, pad.t + ph / 2); ctx.rotate(-Math.PI / 2);
    ctx.fillText("垂直下肢刚度 K (kN/m/kg)", 0, 0); ctx.restore();
  }

  // =========================================================================
  // CHART 8 (DEDICATED): 10-Hop RSI Envelope, Early vs Late Bands & Decay Slope
  // =========================================================================
  function drawHop10DecayChart(canvasId, { diagnosis }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const h10 = diagnosis.hop10_detail;
    if (!h10 || !h10.available || !h10.hops.length) {
      drawEmptyNotice(ctx, w, h, t, "L2 降级模式未录入十连跳（叉腰）序列");
      return;
    }

    const pad = { l: 48, r: 48, t: 28, b: 38 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const hops = h10.hops;
    const rsis = hops.map((p) => p.rsi);
    const rMin = Math.max(0.8, Math.floor((Math.min(...rsis) - 0.3) * 2) / 2);
    const rMax = Math.max(3.2, Math.ceil((Math.max(...rsis) + 0.3) * 2) / 2);
    const sx = (hop) => pad.l + ((hop - 0.5) / 10) * pw;
    const syR = (v) => pad.t + ph - ((v - rMin) / (rMax - rMin)) * ph;
    const syC = (ms) => pad.t + ph - ((Math.max(130, Math.min(280, ms)) - 130) / 150) * ph;

    const sdiSpec = (diagnosis.standards?.tier_benchmarks || []).find((b) => b.key === "sdi_10_pct");
    const sdiReg = sdiSpec?.regular_bounds?.[1] ?? 16;

    // Early (Hops 2-4) & Late (Hops 8-10) comparison shading
    ctx.fillStyle = alpha(t.cobalt, 0.06);
    ctx.fillRect(sx(1.5), pad.t, sx(4.5) - sx(1.5), ph);
    ctx.fillStyle = alpha(h10.sdi_10_pct > sdiReg ? t.crimson : t.teal, 0.07);
    ctx.fillRect(sx(7.5), pad.t, sx(10.5) - sx(7.5), ph);

    ctx.font = `600 10px ${t.sans}`; ctx.textAlign = "center";
    ctx.fillStyle = t.cobalt; ctx.fillText("前3跳均值窗 (2-4)", (sx(2) + sx(4)) / 2, pad.t + 12);
    ctx.fillStyle = h10.sdi_10_pct > sdiReg ? t.crimson : t.teal;
    ctx.fillText("末3跳维持窗 (8-10)", (sx(8) + sx(10)) / 2, pad.t + 12);

    const barW = Math.min(26, (pw / 10) * 0.56);
    hops.forEach((p) => {
      const x = sx(p.hop), y = syR(p.rsi);
      const col = p.excluded_hop1
        ? alpha(t.slate, 0.35)
        : (p.hop === h10.inflection_k ? t.crimson : alpha(t.cobalt, 0.72));
      ctx.fillStyle = col;
      ctx.fillRect(x - barW / 2, y, barW, pad.t + ph - y);

      ctx.fillStyle = t.ink2; ctx.font = `9.5px ${t.mono}`; ctx.textAlign = "center";
      ctx.fillText(p.rsi.toFixed(2), x, y - 5);
      ctx.fillStyle = t.muted;
      ctx.fillText(p.excluded_hop1 ? "1*" : String(p.hop), x, pad.t + ph + 13);

      hits.push({
        type: "rect", x: x - barW / 2 - 4, y: pad.t, w: barW + 8, h: ph,
        html: `<b>第 ${p.hop} 跳${p.excluded_hop1 ? "（启动跳·剔除）" : ""}</b><br>RSI: <b>${p.rsi}</b> · CT: <b>${p.ct_ms} ms</b><br>跳高: ${p.h_cm} cm · 刚度: ${p.k_rel} BW/m`,
      });
    });

    // Regression slope line (hops 2..10)
    const regStart = hops.length >= 4 ? 2 : hops[0].hop;
    const regEnd = hops[hops.length - 1].hop;
    const yStart = h10.intercept_rsi + h10.slope_rsi * regStart;
    const yEnd = h10.intercept_rsi + h10.slope_rsi * regEnd;
    ctx.strokeStyle = h10.sdi_10_pct > sdiReg ? t.crimson : t.teal;
    ctx.lineWidth = 2.2; ctx.setLineDash([6, 3]);
    ctx.beginPath(); ctx.moveTo(sx(regStart), syR(yStart)); ctx.lineTo(sx(regEnd), syR(yEnd)); ctx.stroke();
    ctx.setLineDash([]);

    // CT drift curve on right axis
    ctx.strokeStyle = t.amber; ctx.lineWidth = 1.8;
    ctx.beginPath();
    hops.filter((p) => !p.excluded_hop1).forEach((p, idx) => {
      if (idx === 0) ctx.moveTo(sx(p.hop), syC(p.ct_ms)); else ctx.lineTo(sx(p.hop), syC(p.ct_ms));
    });
    ctx.stroke();

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph);
    ctx.moveTo(pad.l + pw, pad.t); ctx.lineTo(pad.l + pw, pad.t + ph);
    ctx.stroke();

    ctx.fillStyle = t.cobalt; ctx.font = `10px ${t.mono}`; ctx.textAlign = "right";
    for (let i = 0; i <= 4; i++) {
      const rv = rMin + (i / 4) * (rMax - rMin);
      ctx.fillText(rv.toFixed(1), pad.l - 5, syR(rv) + 3);
    }
    ctx.fillStyle = t.amber; ctx.textAlign = "left";
    [150, 200, 250].forEach((c) => ctx.fillText(`${c}ms`, pad.l + pw + 4, syC(c) + 3));

    ctx.fillStyle = t.ink2; ctx.font = `600 10.5px ${t.mono}`; ctx.textAlign = "center";
    ctx.fillText(`RSI 10/5=${h10.rsi_10_5 == null ? "有效跳不足" : h10.rsi_10_5.toFixed(2)} · RFI₁₀=${h10.rfi_10_pct}% · SDI₁₀=${h10.sdi_10_pct}% · 斜率 k=${h10.slope_rsi}`, pad.l + pw / 2, h - 10);
  }

  // =========================================================================
  // CHART 9 (NEW DEDICATED): Slow-SSC Strategy Quadrant (EUR vs CMJ TTT)
  // =========================================================================
  function drawSlowSscMatrixChart(canvasId, { diagnosis, squadPoints, activeAthleteId }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const d = diagnosis.derived;
    if (d.eur == null || d.cmj_ttt_ms == null) {
      drawEmptyNotice(ctx, w, h, t, "未同时录入 CMJ 与 SJ 数据");
      return;
    }

    const pad = { l: 52, r: 22, t: 26, b: 40 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const xMin = Math.min(620, d.cmj_ttt_ms - 75), xMax = Math.max(960, d.cmj_ttt_ms + 75);
    const yMin = Math.min(.98, d.eur - .07), yMax = Math.max(1.38, d.eur + .07);
    const xTicks = Array.from({length: 6}, (_, i) => Math.round(xMin + (xMax - xMin) * i / 5));
    const yTicks = Array.from({length: 5}, (_, i) => yMin + (yMax - yMin) * i / 4);
    const sx = (ms) => pad.l + ((Math.min(xMax, Math.max(xMin, ms)) - xMin) / (xMax - xMin)) * pw;
    const sy = (eur) => pad.t + ph - ((Math.min(yMax, Math.max(yMin, eur)) - yMin) / (yMax - yMin)) * ph;

    // Grid
    ctx.strokeStyle = t.grid; ctx.lineWidth = 1;
    xTicks.forEach((v) => {
      ctx.beginPath(); ctx.moveTo(sx(v), pad.t); ctx.lineTo(sx(v), pad.t + ph); ctx.stroke();
    });
    yTicks.forEach((v) => {
      ctx.beginPath(); ctx.moveTo(pad.l, sy(v)); ctx.lineTo(pad.l + pw, sy(v)); ctx.stroke();
    });

    const eurSpec = (diagnosis.standards?.tier_benchmarks || []).find(b => b.key === "eur");
    const eurRegLo = eurSpec?.regular_bounds?.[0] ?? 1.05;
    const eurRegHi = eurSpec?.regular_bounds?.[1] ?? 1.30;
    const eurEliLo = eurSpec?.elite_bounds?.[0] ?? 1.10;
    const eurEliHi = eurSpec?.elite_bounds?.[1] ?? 1.25;

    // Unified VALD EUR Balanced Corridor (Regular 1.05-1.30, Ideal 1.10-1.25, TTT <= 700ms)
    ctx.fillStyle = alpha(t.teal, 0.06);
    ctx.fillRect(pad.l, sy(eurRegHi), sx(700) - pad.l, sy(eurRegLo) - sy(eurRegHi));
    ctx.fillStyle = alpha(t.teal, 0.12);
    ctx.fillRect(pad.l, sy(eurEliHi), sx(700) - pad.l, sy(eurEliLo) - sy(eurEliHi));
    // Dead-stop concentric deficit zone (EUR > 1.30)
    ctx.fillStyle = alpha(t.crimson, 0.08);
    ctx.fillRect(pad.l, pad.t, pw, sy(eurRegHi) - pad.t);
    // Slow-frog sluggish zone (TTT > 700ms)
    ctx.fillStyle = alpha(t.amber, 0.08);
    ctx.fillRect(sx(700), pad.t, pad.l + pw - sx(700), ph);

    ctx.strokeStyle = t.amber; ctx.setLineDash([4, 3]);
    ctx.beginPath(); ctx.moveTo(sx(700), pad.t); ctx.lineTo(sx(700), pad.t + ph); ctx.stroke();
    ctx.strokeStyle = t.crimson;
    ctx.beginPath(); ctx.moveTo(pad.l, sy(eurRegHi)); ctx.lineTo(pad.l + pw, sy(eurRegHi)); ctx.stroke();
    ctx.setLineDash([]);

    ctx.font = `600 10px ${t.sans}`;
    ctx.fillStyle = t.crimson; ctx.textAlign = "left";
    ctx.fillText(`EUR > ${eurRegHi} · 偏高（复核静蹲起动）`, pad.l + 8, pad.t + 14);
    ctx.fillStyle = t.teal;
    ctx.fillText(`理想平衡 ${eurEliLo}–${eurEliHi}（合理 ${eurRegLo}–${eurRegHi}）`, pad.l + 8, sy(0.5 * (eurEliLo + eurEliHi)));
    ctx.fillStyle = t.amber; ctx.textAlign = "right";
    ctx.fillText("TTT > 700ms · 复核下蹲深度", pad.l + pw - 6, pad.t + ph - 8);
    ctx.fillStyle = t.sky; ctx.textAlign = "left";
    ctx.fillText(`EUR < ${eurRegLo} · 偏低（复核反应力量）`, pad.l + 8, pad.t + ph - 8);

    // Squad points
    (squadPoints || []).forEach((pt) => {
      if (pt.athlete_id === activeAthleteId || pt.eur == null || pt.cmj_ttt_ms == null) return;
      const x = sx(pt.cmj_ttt_ms), y = sy(pt.eur);
      ctx.beginPath(); ctx.arc(x, y, 6, 0, Math.PI * 2);
      ctx.fillStyle = alpha(t.slate, 0.35); ctx.fill();
      ctx.strokeStyle = alpha(t.slate, 0.8); ctx.lineWidth = 1.2; ctx.stroke();
      ctx.fillStyle = t.muted; ctx.font = `9.5px ${t.mono}`; ctx.textAlign = "center";
      ctx.fillText(pt.jersey || pt.name.slice(0, 2), x, y - 9);
      hits.push({
        x, y, r: 8,
        html: `<b>${tooltipText(pt.name)}</b><br>EUR: ${pt.eur} · TTT: ${pt.cmj_ttt_ms}ms · RSImod: ${pt.rsi_mod}`,
      });
    });

    // Active athlete point (bubble radius reflects RSImod)
    const ax = sx(d.cmj_ttt_ms), ay = sy(d.eur);
    const ar = Math.max(8, Math.min(15, (d.rsi_mod || 0.55) * 20));
    ctx.beginPath(); ctx.arc(ax, ay, ar, 0, Math.PI * 2);
    ctx.fillStyle = alpha(t.cobalt, 0.88); ctx.fill();
    ctx.strokeStyle = t.bg; ctx.lineWidth = 2; ctx.stroke();
    ctx.fillStyle = "#ffffff"; ctx.font = `700 9.5px ${t.mono}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(d.rsi_mod ? d.rsi_mod.toFixed(2) : "-", ax, ay);

    hits.push({
      x: ax, y: ay, r: ar + 4,
      html: `<b>当前运动员慢速 SSC 策略</b><br>CMJ/SJ (EUR): <b>${d.eur}</b> (${d.cmj_h_cm}cm / ${d.sj_h_cm}cm)<br>起跳耗时 TTT: <b>${d.cmj_ttt_ms} ms</b><br>CMJ-RSImod: <b>${d.rsi_mod} m/s</b>`,
    });

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph); ctx.stroke();
    ctx.fillStyle = t.muted; ctx.font = `10.5px ${t.mono}`; ctx.textAlign = "center"; ctx.textBaseline = "top";
    xTicks.forEach((v) => ctx.fillText(`${v}`, sx(v), pad.t + ph + 6));
    ctx.textAlign = "right"; ctx.textBaseline = "middle";
    yTicks.forEach((v) => ctx.fillText(v.toFixed(2), pad.l - 6, sy(v)));

    ctx.fillStyle = t.ink2; ctx.font = `600 11px ${t.sans}`; ctx.textAlign = "center";
    ctx.fillText("CMJ 起跳总耗时 TTT (ms) — 越靠左启动越敏捷", pad.l + pw / 2, h - 10);
    ctx.save(); ctx.translate(14, pad.t + ph / 2); ctx.rotate(-Math.PI / 2);
    ctx.fillText("离心利用率 EUR (CMJ / SJ)", 0, 0); ctx.restore();
  }

  // =========================================================================
  // CHART 10 (NEW DEDICATED): Anterior-Posterior Chain (APR) × Bilateral Deficit (BLD/USR)
  // =========================================================================
  function drawChainBilateralChart(canvasId, { diagnosis }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const d = diagnosis.derived;

    const haveStrength = [d.sq_rel, d.dl_rel, d.pc_rel].some(value => value != null);
    const haveRebound = [d.dj30_rsi_ft, d.sl_l_rsi, d.sl_r_rsi, d.bld_h_pct].some(value => value != null);
    const mid = haveStrength && haveRebound ? Math.round(w * 0.52) : haveStrength ? w : 0;
    if (haveStrength) {
      // --- Left: Barbell Relative Strength vs Benchmarks + APR Balance Bar ---
      const padL = { l: 74, r: 18, t: 28, b: 64 };
      const lw = mid - padL.l - padL.r;
      const lh = h - padL.t - padL.b;

      ctx.fillStyle = t.ink; ctx.font = `700 11px ${t.sans}`; ctx.textAlign = "left";
      ctx.fillText("前后动力链相对力量与 APR 平衡", 12, 15);

      const tbList = diagnosis.standards?.tier_benchmarks || [];
      const sqSpec = tbList.find((b) => b.key === "sq_rel");
      const dlSpec = tbList.find((b) => b.key === "dl_rel");
      const pcSpec = tbList.find((b) => b.key === "pc_rel");
      const bars = [
        {
          lbl: "深蹲 SQ",
          val: d.sq_rel,
          bench: sqSpec?.elite_bounds?.[0] ?? 2.05,
          min: sqSpec?.regular_bounds?.[0] ?? 1.50,
          max: 2.8,
          unit: "BW",
        },
        {
          lbl: "硬拉 DL",
          val: d.dl_rel,
          bench: dlSpec?.elite_bounds?.[0] ?? 2.30,
          min: dlSpec?.regular_bounds?.[0] ?? 1.80,
          max: 2.9,
          unit: "BW",
        },
        {
          lbl: "膝上高翻",
          val: d.pc_rel,
          bench: pcSpec?.elite_bounds?.[0] ?? 1.32,
          min: pcSpec?.regular_bounds?.[0] ?? 1.00,
          max: 2.2,
          unit: "BW",
        },
      ].filter(bar => bar.val != null);
      const rH = lh / bars.length;
      bars.forEach((b, i) => {
        const cy = padL.t + i * rH + rH / 2;
        ctx.fillStyle = t.ink2; ctx.font = `600 11px ${t.sans}`; ctx.textAlign = "right"; ctx.textBaseline = "middle";
        ctx.fillText(b.lbl, padL.l - 8, cy);

        // Track & benchmark marker
        ctx.fillStyle = alpha(t.slate, 0.08);
        ctx.fillRect(padL.l, cy - 9, lw, 18);
        const bxBench = padL.l + (b.bench / b.max) * lw;
        ctx.strokeStyle = t.teal; ctx.lineWidth = 1.5; ctx.setLineDash([3, 2]);
        ctx.beginPath(); ctx.moveTo(bxBench, cy - 13); ctx.lineTo(bxBench, cy + 13); ctx.stroke();
        ctx.setLineDash([]);

        const bw = Math.min(lw, (b.val / b.max) * lw);
        const col = b.val < b.min ? t.crimson : (b.val >= b.bench ? t.teal : t.cobalt);
        ctx.fillStyle = alpha(col, 0.84);
        ctx.fillRect(padL.l, cy - 8, bw, 16);
        ctx.fillStyle = col; ctx.font = `700 10.5px ${t.mono}`; ctx.textAlign = "left";
        ctx.fillText(`${b.val.toFixed(2)}`, padL.l + bw + 5, cy);
        hits.push({
          type: "rect", x: padL.l, y: cy - 12, w: lw, h: 24,
          html: `<b>${b.lbl} 相对力量</b><br>实测: <b>${b.val.toFixed(2)} BW</b><br>竞技下限: ${b.min} BW · 精英标尺: ${b.bench} BW`,
        });
      });

      if (d.apr != null) {
        // APR Gauge Bar at Bottom-Left (0.65 .. 1.05, golden 0.78..0.90)
        const gy = h - 32;
        const gx = 16, gw = mid - 32;
        const mapApr = (v) => gx + ((Math.min(1.06, Math.max(0.64, v)) - 0.64) / 0.42) * gw;
        ctx.fillStyle = alpha(t.slate, 0.12); ctx.fillRect(gx, gy - 5, gw, 10);
        ctx.fillStyle = alpha(t.teal, 0.35); ctx.fillRect(mapApr(0.78), gy - 5, mapApr(0.90) - mapApr(0.78), 10);
        ctx.fillStyle = t.muted; ctx.font = `9.5px ${t.sans}`;
        ctx.textAlign = "left"; ctx.fillText("后强前弱(<0.74)", gx, gy + 16);
        ctx.textAlign = "center"; ctx.fillText("APR均衡 0.78-0.90", mapApr(0.84), gy + 16);
        ctx.textAlign = "right"; ctx.fillText("前强后弱(>0.93)", gx + gw, gy + 16);
        const px = mapApr(d.apr);
        ctx.beginPath(); ctx.arc(px, gy, 5.5, 0, Math.PI * 2);
        ctx.fillStyle = (d.apr > 0.93 || d.apr < 0.74) ? t.crimson : t.cobalt; ctx.fill();
        ctx.fillStyle = t.ink; ctx.font = `700 10px ${t.mono}`; ctx.textAlign = "center";
        ctx.fillText(`APR=${d.apr.toFixed(2)}`, px, gy - 12);
      }
    }
    if (!haveRebound) return;

    // Divider
    ctx.strokeStyle = t.grid;
    ctx.beginPath(); ctx.moveTo(mid, 14); ctx.lineTo(mid, h - 14); ctx.stroke();

    // --- Right: Bilateral vs Unilateral Reaction & BLD/USR ---
    const padR = { l: mid + 42, r: 16, t: 30, b: 48 };
    const rw = w - padR.l - padR.r;
    const rh = h - padR.t - padR.b;
    ctx.fillStyle = t.ink; ctx.font = `700 11px ${t.sans}`; ctx.textAlign = "left";
    ctx.fillText("双腿 vs 叉腰单腿 RSI & 双侧亏损", mid + 14, 15);

    const itemsR = [
      { lbl: "双腿 DJ30", val: d.dj30_rsi_ft, col: t.cobalt },
      { lbl: "左腿单跳", val: d.sl_l_rsi, col: t.sky },
      { lbl: "右腿单跳", val: d.sl_r_rsi, col: (d.ila_rsi_pct || 0) > 15 ? t.crimson : t.teal },
      { lbl: "左+右和", val: (d.sl_l_rsi && d.sl_r_rsi) ? +(d.sl_l_rsi + d.sl_r_rsi).toFixed(2) : null, col: t.violet },
    ].filter(item => item.val != null);
    const maxR = Math.max(3.5, ...itemsR.map((x) => x.val || 0)) * 1.12;
    const bwR = Math.min(34, (rw / Math.max(1, itemsR.length)) * 0.56);

    itemsR.forEach((it, i) => {
      const cx = padR.l + ((i + 0.5) / itemsR.length) * rw;
      const bh = (it.val / maxR) * rh;
      const y = padR.t + rh - bh;
      ctx.fillStyle = alpha(it.col, 0.85);
      ctx.fillRect(cx - bwR / 2, y, bwR, bh);
      ctx.fillStyle = it.col; ctx.font = `700 10px ${t.mono}`; ctx.textAlign = "center";
      ctx.fillText(it.val.toFixed(2), cx, y - 6);
      hits.push({
        type: "rect", x: cx - bwR / 2, y, w: bwR, h: bh,
        html: `<b>${it.lbl}</b><br>RSI: <b>${it.val.toFixed(2)}</b>`,
      });
      ctx.fillStyle = t.muted; ctx.font = `10px ${t.sans}`; ctx.textAlign = "center";
      ctx.fillText(it.lbl, cx, padR.t + rh + 13);
    });

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(padR.l, padR.t); ctx.lineTo(padR.l, padR.t + rh); ctx.lineTo(padR.l + rw, padR.t + rh); ctx.stroke();
    ctx.fillStyle = t.ink2; ctx.font = `600 10px ${t.mono}`; ctx.textAlign = "center";
    const usrSpec = (diagnosis.standards?.tier_benchmarks || []).find((b) => b.key === "usr");
    const usrDanger = usrSpec?.danger ?? 0.40;
    const metrics = [d.usr != null ? `USR=${d.usr} (红线<${usrDanger.toFixed(2)})` : "",
      d.bld_h_pct != null ? `BLD_H=${d.bld_h_pct}%` : ""].filter(Boolean);
    ctx.fillText(metrics.join(" | "), padR.l + rw / 2, h - 12);
  }

  // =========================================================================
  // CHART 11: Normative Modified Z-Score Bullet Chart (Anti-Radar Replacement!)
  // =========================================================================
  function drawBulletZChart(canvasId, { diagnosis }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const items = (diagnosis.z_profile?.items || []).filter(item => item.z_score != null);
    if (!items.length) return;

    const pad = { l: 148, r: 58, t: 26, b: 30 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const rowH = ph / items.length;
    const zMin = -3.0, zMax = 3.0;
    const sx = (z) => pad.l + ((z - zMin) / (zMax - zMin)) * pw;

    ctx.fillStyle = alpha(t.slate, 0.13);
    ctx.fillRect(sx(-0.675), pad.t, sx(0.675) - sx(-0.675), ph);

    [-2, -1, 0, 1, 2].forEach((zv) => {
      ctx.strokeStyle = zv === 0 ? t.ink2 : t.grid;
      ctx.lineWidth = zv === 0 ? 1.5 : 1;
      ctx.beginPath(); ctx.moveTo(sx(zv), pad.t); ctx.lineTo(sx(zv), pad.t + ph); ctx.stroke();
      ctx.fillStyle = t.muted; ctx.font = `10px ${t.mono}`; ctx.textAlign = "center";
      ctx.fillText(zv === 0 ? "个人中位(0)" : `${zv > 0 ? "+" : ""}${zv}σ`, sx(zv), pad.t + ph + 14);
    });

    ctx.fillStyle = t.muted; ctx.font = `10px ${t.sans}`; ctx.textAlign = "center";
    ctx.fillText("灰带 = 个人中位数 ± 1 MAD", sx(0), 14);

    items.forEach((it, idx) => {
      const cy = pad.t + idx * rowH + rowH / 2;
      const barH = Math.min(13, rowH * 0.52);

      ctx.fillStyle = t.ink; ctx.font = `500 11px ${t.sans}`; ctx.textAlign = "right"; ctx.textBaseline = "middle";
      ctx.fillText(it.label, pad.l - 8, cy);

      ctx.fillStyle = alpha(t.slate, 0.06);
      ctx.fillRect(pad.l, cy - barH / 2, pw, barH);

      if (it.z_score != null) {
        const zc = Math.max(zMin, Math.min(zMax, it.z_score));
        const col = zc < -1.0 ? t.crimson : (zc < -0.35 ? t.amber : (zc >= 0.65 ? t.teal : t.cobalt));
        const x0 = sx(0), x1 = sx(zc);
        ctx.fillStyle = alpha(col, 0.88);
        ctx.fillRect(Math.min(x0, x1), cy - barH / 2, Math.max(2, Math.abs(x1 - x0)), barH);

        ctx.fillStyle = col; ctx.font = `700 10.5px ${t.mono}`; ctx.textAlign = "left";
        ctx.fillText(`${it.z_score >= 0 ? "+" : ""}${it.z_score.toFixed(2)}`, pad.l + pw + 6, cy);
      }

      hits.push({
        type: "rect", x: 0, y: cy - rowH / 2, w, h: rowH,
        html: `<b>${tooltipText(it.label)}</b><br>实测值: <b>${it.value} ${tooltipText(it.unit)}</b><br>个人中位 (n=${it.n}): ${it.median ?? "-"} (IQR: ${it.p25 ?? "-"}–${it.p75 ?? "-"})<br>修正 Z-Score: <b>${it.z_score ?? "-"}</b>`,
      });
    });
  }

  // =========================================================================
  // CHART 12 (NEW DEDICATED): Mass-Strength Exchange Curve (-3..+3kg) & Top-5 ROI Bars
  // =========================================================================
  function drawSensitivityChart(canvasId, { diagnosis }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const sens = diagnosis.sensitivity;
    if (!sens || !sens.mass_curve) return;
    if (sens.mass_curve[0].imtp_rel == null) {
      drawEmptyNotice(ctx, w, h, t, "待补 IMTP 实测值后计算体重变化曲线");
      return;
    }

    const splitY = Math.round(h * 0.48);
    // Top half: Mass-Strength Exchange Curve (-3kg to +3kg)
    const padT = { l: 50, r: 46, t: 24, b: 28 };
    const pw = w - padT.l - padT.r;
    const phT = splitY - padT.t - padT.b;
    const mc = sens.mass_curve;
    const sx = (i) => padT.l + (i / (mc.length - 1)) * pw;
    const imtps = mc.map((c) => c.imtp_rel);
    const iMin = Math.min(...imtps) - 0.15, iMax = Math.max(...imtps) + 0.15;
    const syI = (v) => padT.t + phT - ((v - iMin) / Math.max(0.1, iMax - iMin)) * phT;

    ctx.fillStyle = t.ink; ctx.font = `700 11px ${t.sans}`; ctx.textAlign = "left";
    ctx.fillText("体重-力量汇率曲线（固定绝对力下体重 ±3kg 对相对产力的影响）", padT.l, 14);

    // Unified sex-specific IMTP Elite line if in range (Male 4.6 BW / Female 3.9 BW)
    const imtpSpecS = (diagnosis.standards?.tier_benchmarks || []).find(b => b.key === "imtp_rel_measured");
    const imtpEli = imtpSpecS?.elite_bounds?.[0] ?? 4.6;
    if (imtpEli >= iMin && imtpEli <= iMax) {
      ctx.strokeStyle = alpha(t.teal, 0.7); ctx.setLineDash([4, 3]);
      ctx.beginPath(); ctx.moveTo(padT.l, syI(imtpEli)); ctx.lineTo(padT.l + pw, syI(imtpEli)); ctx.stroke();
      ctx.setLineDash([]);
    }

    ctx.strokeStyle = t.cobalt; ctx.lineWidth = 2.2;
    ctx.beginPath();
    mc.forEach((c, i) => (i === 0 ? ctx.moveTo(sx(i), syI(c.imtp_rel)) : ctx.lineTo(sx(i), syI(c.imtp_rel))));
    ctx.stroke();

    mc.forEach((c, i) => {
      const x = sx(i), y = syI(c.imtp_rel);
      const isCur = i === 3;
      ctx.beginPath(); ctx.arc(x, y, isCur ? 6 : 4, 0, Math.PI * 2);
      ctx.fillStyle = isCur ? t.crimson : t.cobalt; ctx.fill();
      ctx.fillStyle = t.muted; ctx.font = `9.5px ${t.mono}`; ctx.textAlign = "center";
      const delta = i - 3;
      ctx.fillText(`${delta > 0 ? "+" : ""}${delta}kg`, x, padT.t + phT + 12);
      hits.push({
        x, y, r: 8,
        html: `<b>模拟体重 ${c.mass_kg} kg (${delta >= 0 ? "+" : ""}${delta}kg)</b><br>IMTP_rel: <b>${c.imtp_rel} BW</b><br>SQ_rel: <b>${c.sq_rel} BW</b> · K_rel: <b>${c.k_rel} BW/m</b>`,
      });
    });

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(padT.l, padT.t); ctx.lineTo(padT.l, padT.t + phT); ctx.lineTo(padT.l + pw, padT.t + phT); ctx.stroke();
    ctx.fillStyle = t.muted; ctx.font = `9.5px ${t.mono}`; ctx.textAlign = "right";
    ctx.fillText(iMax.toFixed(2), padT.l - 5, padT.t + 6);
    ctx.fillText(iMin.toFixed(2), padT.l - 5, padT.t + phT);

    // Bottom half: Top-5 Marginal ROI Horizontal Ranking Bars
    const rois = sens.top5_roi || sens.top3_roi || [];
    const topB = splitY + 24;
    const phB = h - topB - 14;
    const rowH = phB / Math.max(1, rois.length);
    const barL = 175, barW = w - barL - 52;

    ctx.fillStyle = t.ink; ctx.font = `700 11px ${t.sans}`; ctx.textAlign = "left";
    ctx.fillText("训练关注项 · 项目经验评分，仅供复核", 12, splitY + 13);

    rois.forEach((r, idx) => {
      const cy = topB + idx * rowH + rowH / 2;
      ctx.fillStyle = t.ink2; ctx.font = `500 10.5px ${t.sans}`; ctx.textAlign = "right"; ctx.textBaseline = "middle";
      const lbl = r.target.length > 15 ? r.target.slice(0, 15) + "…" : r.target;
      ctx.fillText(`#${idx + 1} ${lbl}`, barL - 8, cy);

      ctx.fillStyle = alpha(t.slate, 0.08);
      ctx.fillRect(barL, cy - 7, barW, 14);
      const col = idx === 0 ? t.crimson : (idx === 1 ? t.amber : t.cobalt);
      const fillW = (Math.min(100, r.roi_score) / 100) * barW;
      ctx.fillStyle = alpha(col, 0.85);
      ctx.fillRect(barL, cy - 7, fillW, 14);

      ctx.fillStyle = col; ctx.font = `700 10.5px ${t.mono}`; ctx.textAlign = "left";
      ctx.fillText(r.roi_score.toFixed(1), barL + fillW + 6, cy);
      hits.push({
        type: "rect", x: 0, y: cy - rowH / 2, w, h: rowH,
        html: `<b>#${idx + 1} ${tooltipText(r.target)}</b> (${tooltipText(r.leverage_type)})<br>ROI 敏感度: <b>${r.roi_score}/100</b><br>${tooltipText(r.metric)}<br>${tooltipText(r.why)}`,
      });
    });
  }

  // =========================================================================
  // CHART 13 (NEW DEDICATED): Conjugate Bayesian True-Fatigue Posterior Density
  // =========================================================================
  function drawBayesianFatigueChart(canvasId, { diagnosis }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const gateB = diagnosis.gates.bayesian_fatigue;
    const rb = gateB && gateB.rsimod_bayes;
    if (!rb || !rb.available) {
      drawEmptyNotice(ctx, w, h, t, "历史追踪不足 2 次，尚无法构建个体 4 周贝叶斯滚动先验分布");
      return;
    }

    const pad = { l: 48, r: 22, t: 28, b: 40 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;

    const mu0 = rb.mu0, s0 = Math.max(1e-4, rb.sigma0 || 0.02);
    const cur = rb.cur, te = Math.max(1e-4, rb.te || 0.02);
    const swcLine = mu0 - rb.swc;
    const varPost = 1.0 / (1.0 / (s0 * s0) + 1.0 / (te * te));
    const muPost = rb.mu_post;
    const sdPost = Math.max(1e-4, Math.sqrt(varPost));

    const xMin = Math.min(mu0 - 3.2 * s0, cur - 2.6 * te, swcLine - 0.05);
    const xMax = Math.max(xMin + 1e-4, mu0 + 3.0 * s0, cur + 2.6 * te);
    const gauss = (x, m, s) => Math.exp(-0.5 * Math.pow((x - m) / s, 2)) / (s * Math.sqrt(2 * Math.PI));

    const yMax = Math.max(1e-4, gauss(mu0, mu0, s0), gauss(muPost, muPost, sdPost), gauss(cur, cur, te)) * 1.15;
    const sx = (v) => pad.l + ((v - xMin) / (xMax - xMin)) * pw;
    const sy = (v) => pad.t + ph - (v / yMax) * ph;

    // Shaded Posterior True-Fatigue Tail Area (theta < mu0 - SWC)
    ctx.beginPath();
    ctx.moveTo(sx(xMin), sy(0));
    const steps = 160;
    for (let i = 0; i <= steps; i++) {
      const xv = xMin + (i / steps) * (swcLine - xMin);
      if (xv > swcLine) break;
      ctx.lineTo(sx(xv), sy(gauss(xv, muPost, sdPost)));
    }
    ctx.lineTo(sx(swcLine), sy(0));
    ctx.closePath();
    ctx.fillStyle = alpha(gateB.triggered ? t.crimson : t.amber, 0.25);
    ctx.fill();

    // Plot Prior (slate dashed), Likelihood/TE (sky dotted), Posterior (cobalt solid)
    const drawCurve = (m, s, col, lw, dash = []) => {
      ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.setLineDash(dash);
      ctx.beginPath();
      for (let i = 0; i <= 160; i++) {
        const xv = xMin + (i / 160) * (xMax - xMin);
        const yv = gauss(xv, m, s);
        if (i === 0) ctx.moveTo(sx(xv), sy(yv)); else ctx.lineTo(sx(xv), sy(yv));
      }
      ctx.stroke(); ctx.setLineDash([]);
    };
    drawCurve(mu0, s0, alpha(t.slate, 0.85), 1.6, [5, 4]);
    drawCurve(cur, te, alpha(t.sky, 0.7), 1.4, [2, 3]);
    drawCurve(muPost, sdPost, t.cobalt, 2.5);

    // SWC Threshold Line
    ctx.strokeStyle = t.crimson; ctx.lineWidth = 1.6; ctx.setLineDash([4, 3]);
    ctx.beginPath(); ctx.moveTo(sx(swcLine), pad.t); ctx.lineTo(sx(swcLine), pad.t + ph); ctx.stroke();
    ctx.setLineDash([]);

    const probLabel = gateB.posterior_prob_pct == null ? "证据不足" : `${gateB.posterior_prob_pct}%`;
    const histN = b.history_n || 3;
    ctx.fillStyle = t.crimson; ctx.font = `700 10.5px ${t.mono}`; ctx.textAlign = "right";
    ctx.fillText(`SWC 参考线 (${swcLine.toFixed(3)})`, sx(swcLine) - 5, pad.t + 16);
    ctx.fillText(`波动探索分=${probLabel}`, sx(swcLine) - 5, pad.t + 32);

    // Today observation pin
    ctx.beginPath(); ctx.arc(sx(cur), sy(0) - 5, 5, 0, Math.PI * 2);
    ctx.fillStyle = t.cobalt; ctx.fill();
    hits.push({
      x: sx(muPost), y: sy(gauss(muPost, muPost, sdPost) * 0.5), r: 30,
      html: `<b>参数化近期波动探索分布</b><br>同协议历史 (${histN} 场) 均值 μ₀: ${mu0} (σ₀=${s0})<br>今日实测 RSImod: <b>${cur}</b> (预设测量误差 TE=${te})<br>平滑估计均值 μ_post: <b>${muPost}</b><br>近期下降探索分: <b>${probLabel}</b>（不替代个人实测监测）`,
    });

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph); ctx.stroke();
    ctx.fillStyle = t.muted; ctx.font = `10px ${t.mono}`; ctx.textAlign = "center";
    for (let i = 0; i <= 4; i++) {
      const xv = xMin + (i / 4) * (xMax - xMin);
      ctx.fillText(xv.toFixed(2), sx(xv), pad.t + ph + 14);
    }

    ctx.font = `600 10px ${t.sans}`; ctx.textAlign = "left";
    ctx.fillStyle = t.slate; ctx.fillText(`-- 近 ${histN} 场同协议基线`, pad.l + 8, 15);
    ctx.fillStyle = t.sky; ctx.fillText("·· 预设测量误差 TE", pad.l + 138, 15);
    ctx.fillStyle = t.cobalt; ctx.fillText("— 平滑探索分布", pad.l + 258, 15);
  }

  // =========================================================================
  // CHART 14: Dual-Plate Fz_L(t) vs Fz_R(t) + TTS [0.95BW, 1.05BW] Envelope
  // =========================================================================
  function drawDualPlateWaveformChart(canvasId, { wf }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    if (!wf || !wf.series) {
      drawEmptyNotice(ctx, w, h, t, "请加载或上传 1000Hz 双侧原始波形");
      return;
    }
    const pad = { l: 48, r: 18, t: 24, b: 36 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const ts = wf.series.t_ms;
    const fl = wf.series.fz_l_bw;
    const fr = wf.series.fz_r_bw;
    const xMin = ts[0], xMax = ts[ts.length - 1];
    const yMax = Math.max(2.6, Math.max(...fl, ...fr) * 1.12);
    const sx = (v) => pad.l + ((v - xMin) / Math.max(1, xMax - xMin)) * pw;
    const sy = (v) => pad.t + ph - (v / yMax) * ph;

    // TTS Stabilization Band [0.475, 0.525] BW per plate after landing
    if (wf.phases_ms && wf.phases_ms.landing != null) {
      const lx = sx(wf.phases_ms.landing);
      ctx.fillStyle = alpha(t.teal, 0.12);
      ctx.fillRect(lx, sy(0.525), pad.l + pw - lx, sy(0.475) - sy(0.525));
      if (wf.extracted_metrics && wf.extracted_metrics.tts_30_ms != null) {
        const ttsX = sx(wf.phases_ms.landing + wf.extracted_metrics.tts_30_ms);
        if (ttsX < pad.l + pw) {
          ctx.strokeStyle = t.teal; ctx.lineWidth = 1.4; ctx.setLineDash([3, 3]);
          ctx.beginPath(); ctx.moveTo(ttsX, pad.t); ctx.lineTo(ttsX, pad.t + ph); ctx.stroke();
          ctx.setLineDash([]);
          ctx.fillStyle = t.teal; ctx.font = `600 9.5px ${t.mono}`; ctx.textAlign = "right";
          ctx.fillText(`TTS 锁点 ${wf.extracted_metrics.tts_30_ms.toFixed(0)}ms`, ttsX - 4, pad.t + 16);
        }
      }
    }

    ctx.strokeStyle = t.grid; ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(pad.l, sy(0.5)); ctx.lineTo(pad.l + pw, sy(0.5)); ctx.stroke();
    ctx.setLineDash([]);

    const plot = (arr, col) => {
      ctx.strokeStyle = col; ctx.lineWidth = 1.9;
      ctx.beginPath();
      arr.forEach((v, i) => (i === 0 ? ctx.moveTo(sx(ts[i]), sy(v)) : ctx.lineTo(sx(ts[i]), sy(v))));
      ctx.stroke();
    };
    plot(fl, t.cobalt);
    plot(fr, t.crimson);

    for (let i = 0; i < ts.length; i += 4) {
      hits.push({
        x: sx(ts[i]), y: sy(fl[i]), r: 7,
        html: `<b>t = ${ts[i].toFixed(0)} ms</b><br>左板 Fz_L: ${fl[i]} BW · 右板 Fz_R: ${fr[i]} BW<br>瞬时双侧差: ${(fl[i] - fr[i]).toFixed(3)} BW`,
      });
    }

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph); ctx.stroke();
    ctx.fillStyle = t.muted; ctx.font = `10px ${t.mono}`; ctx.textAlign = "right";
    [0, 0.5, 1.0, 1.5, 2.0, 2.5].filter((v) => v <= yMax).forEach((v) => ctx.fillText(`${v}BW`, pad.l - 5, sy(v) + 3));
    ctx.textAlign = "center";
    ctx.fillText("时间 (ms, 相对卸载启动点 t=0，绿带=落地 BW±5% 稳态通道)", pad.l + pw / 2, h - 10);

    ctx.font = `600 10.5px ${t.sans}`; ctx.textAlign = "left";
    ctx.fillStyle = t.cobalt; ctx.fillText("— 左板 Fz_L(t)", pad.l + 8, 14);
    ctx.fillStyle = t.crimson; ctx.fillText("— 右板 Fz_R(t)", pad.l + 106, 14);
  }

  // =========================================================================
  // CHART 15 (DEDICATED): RB-YMFDXA Cross-Scale Detrended Correlation rho_DCCA(s)
  // =========================================================================
  function drawMfdxaRhoChart(canvasId, { mf }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    if (!mf || !mf.available) {
      drawEmptyNotice(ctx, w, h, t, (mf && mf.reason) || "无多重分形计算数据");
      return;
    }

    const pad = { l: 48, r: 20, t: 26, b: 38 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const scales = mf.scales_ms;
    const rhos = mf.rho_dcca;
    const sx = (i) => pad.l + (i / Math.max(1, scales.length - 1)) * pw;
    const sy = (v) => pad.t + ph - ((Math.max(-0.2, Math.min(1.05, v)) + 0.2) / 1.25) * ph;

    // Micro scale (<45ms) highlighting
    const microEndIdx = scales.filter((s) => s <= 45).length - 1;
    if (microEndIdx >= 0) {
      ctx.fillStyle = alpha(t.amber, 0.11);
      ctx.fillRect(pad.l, pad.t, sx(microEndIdx) - pad.l + 10, ph);
      ctx.fillStyle = t.amber; ctx.font = `600 10px ${t.sans}`; ctx.textAlign = "left";
      ctx.fillText("微尺度快速神经协同窗 (<45ms)", pad.l + 6, pad.t + 14);
    }

    // Threshold line rho = 0.72
    ctx.strokeStyle = alpha(t.crimson, 0.55); ctx.setLineDash([4, 3]);
    ctx.beginPath(); ctx.moveTo(pad.l, sy(0.72)); ctx.lineTo(pad.l + pw, sy(0.72)); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = t.crimson; ctx.font = `9.5px ${t.mono}`; ctx.textAlign = "right";
    ctx.fillText("微时序失步警戒 ρ=0.72", pad.l + pw - 6, sy(0.72) - 5);

    ctx.strokeStyle = t.cobalt; ctx.lineWidth = 2.4;
    ctx.beginPath();
    rhos.forEach((r, i) => (i === 0 ? ctx.moveTo(sx(i), sy(r)) : ctx.lineTo(sx(i), sy(r))));
    ctx.stroke();

    rhos.forEach((r, i) => {
      const x = sx(i), y = sy(r);
      ctx.beginPath(); ctx.arc(x, y, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = r < 0.72 ? t.crimson : t.cobalt; ctx.fill();
      ctx.fillStyle = t.muted; ctx.font = `9.5px ${t.mono}`; ctx.textAlign = "center";
      ctx.fillText(`${scales[i]}`, x, pad.t + ph + 13);
      hits.push({
        x, y, r: 9,
        html: `<b>时间尺度 s = ${scales[i]} ms</b><br>去趋势互相关 ρ_DCCA = <b>${r}</b><br>双侧发力微时序延迟: ${mf.micro_lag_ms} ms`,
      });
    });

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph); ctx.stroke();
    ctx.fillStyle = t.muted; ctx.font = `10px ${t.mono}`; ctx.textAlign = "right";
    [-0.2, 0.0, 0.4, 0.7, 1.0].forEach((v) => ctx.fillText(v.toFixed(1), pad.l - 5, sy(v) + 3));
    ctx.fillStyle = t.ink2; ctx.font = `600 10.5px ${t.sans}`; ctx.textAlign = "center";
    ctx.fillText("对数去趋势时间窗口尺度 s (ms)", pad.l + pw / 2, h - 10);
  }

  // =========================================================================
  // CHART 16 (DEDICATED): Generalized Multifractal Hurst Spectrum H(q) & MBDI
  // =========================================================================
  function drawMfdxaHurstChart(canvasId, { mf }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    if (!mf || !mf.available) {
      drawEmptyNotice(ctx, w, h, t, (mf && mf.reason) || "无多重分形谱数据");
      return;
    }

    const pad = { l: 48, r: 20, t: 26, b: 38 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const qs = mf.q_values;
    const allH = [...mf.h_xy, ...mf.h_left, ...mf.h_right];
    const hMin = Math.min(0.4, Math.min(...allH) - 0.15);
    const hMax = Math.max(1.8, Math.max(...allH) + 0.15);
    const sx = (i) => pad.l + (i / Math.max(1, qs.length - 1)) * pw;
    const sy = (v) => pad.t + ph - ((v - hMin) / Math.max(0.2, hMax - hMin)) * ph;

    // Shaded bilateral divergence area between H_L(q) and H_R(q)
    ctx.beginPath();
    mf.h_left.forEach((v, i) => (i === 0 ? ctx.moveTo(sx(i), sy(v)) : ctx.lineTo(sx(i), sy(v))));
    for (let i = qs.length - 1; i >= 0; i--) ctx.lineTo(sx(i), sy(mf.h_right[i]));
    ctx.closePath();
    ctx.fillStyle = alpha(t.amber, 0.16);
    ctx.fill();

    const drawLine = (arr, col, lw, dash = []) => {
      ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.setLineDash(dash);
      ctx.beginPath();
      arr.forEach((v, i) => (i === 0 ? ctx.moveTo(sx(i), sy(v)) : ctx.lineTo(sx(i), sy(v))));
      ctx.stroke(); ctx.setLineDash([]);
    };
    drawLine(mf.h_left, t.cobalt, 2.0);
    drawLine(mf.h_right, t.crimson, 2.0);
    drawLine(mf.h_xy, t.teal, 2.2, [5, 3]);

    qs.forEach((q, i) => {
      const x = sx(i);
      ctx.beginPath(); ctx.arc(x, sy(mf.h_xy[i]), 4, 0, Math.PI * 2);
      ctx.fillStyle = t.teal; ctx.fill();
      ctx.fillStyle = t.muted; ctx.font = `10px ${t.mono}`; ctx.textAlign = "center";
      ctx.fillText(`q=${q}`, x, pad.t + ph + 13);
      hits.push({
        x, y: sy(mf.h_xy[i]), r: 10,
        html: `<b>阶数 q = ${q}</b><br>左板 H_L(q): <b>${mf.h_left[i]}</b> · 右板 H_R(q): <b>${mf.h_right[i]}</b><br>交叉 H_xy(q): <b>${mf.h_xy[i]}</b><br>谱宽 Δα = ${mf.delta_alpha} · MBDI = ${mf.mbdi_score}/100`,
      });
    });

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph); ctx.stroke();
    ctx.fillStyle = t.muted; ctx.font = `10px ${t.mono}`; ctx.textAlign = "right";
    for (let i = 0; i <= 4; i++) {
      const v = hMin + (i / 4) * (hMax - hMin);
      ctx.fillText(v.toFixed(2), pad.l - 5, sy(v) + 3);
    }

    ctx.font = `600 10px ${t.sans}`; ctx.textAlign = "left";
    ctx.fillStyle = t.cobalt; ctx.fillText("— 左板 H_L(q)", pad.l + 6, 14);
    ctx.fillStyle = t.crimson; ctx.fillText("— 右板 H_R(q)", pad.l + 94, 14);
    ctx.fillStyle = t.teal; ctx.fillText("-- 交叉 H_xy(q)", pad.l + 184, 14);
    ctx.fillStyle = t.ink2; ctx.textAlign = "center";
    ctx.fillText(`广义波动阶数 q（阴影面积 = 左右标度律非对称偏移 · Δα=${mf.delta_alpha}）`, pad.l + pw / 2, h - 10);
  }

  // =========================================================================
  // CHART 17: Lab Pro Banister ODE Fatigue-Recovery & Tapering Window
  // =========================================================================
  function drawOdeTaperingChart(canvasId, { ode }) {
    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    if (!ode?.series || ode.illustrative) {
      drawEmptyNotice(ctx, w, h, t, "同测法历史记录不足，暂不展示个人预测");
      return;
    }

    const pad = { l: 52, r: 48, t: 28, b: 38 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const s = ode.series;
    const days = s.rel_days;
    const preds = s.predicted_rsimod;
    const dMin = days[0], dMax = days[days.length - 1];
    const allY = [...preds, ...s.observed_points.map((p) => p.rsimod)];
    const yMin = Math.min(...allY) - 0.04;
    const yMax = Math.max(...allY) + 0.04;
    const fMax = Math.max(1.0, ...s.fitness, ...s.fatigue) * 1.18;

    const sx = (d) => pad.l + ((d - dMin) / Math.max(1, dMax - dMin)) * pw;
    const syP = (v) => pad.t + ph - ((v - yMin) / Math.max(0.05, yMax - yMin)) * ph;
    const syF = (v) => pad.t + ph - (v / fMax) * ph;

    // Daily load bars (subtle background histogram)
    const maxW = Math.max(1.0, ...s.daily_load);
    const barW = Math.max(2, pw / days.length - 2);
    s.daily_load.forEach((wl, i) => {
      const bh = (wl / maxW) * (ph * 0.25);
      ctx.fillStyle = alpha(t.slate, 0.14);
      ctx.fillRect(sx(days[i]) - barW / 2, pad.t + ph - bh, barW, bh);
    });

    const [w1, w2] = ode.optimal_window_days;
    const formalOk = Boolean(ode.formal_recommendation_eligible);
    ctx.fillStyle = alpha(formalOk ? t.teal : t.amber, 0.14);
    ctx.fillRect(sx(w1), pad.t, sx(w2) - sx(w1), ph);
    ctx.fillStyle = formalOk ? t.teal : t.amber; ctx.font = `700 10.5px ${t.sans}`; ctx.textAlign = "center";
    ctx.fillText(
      formalOk ? `模型减量观察窗 (+${w1} 至 +${w2} 天)` : `预设负荷探索峰区 (+${w1} 至 +${w2} 天 · 不作正式推荐)`,
      (sx(w1) + sx(w2)) / 2, pad.t + 14
    );

    ctx.strokeStyle = t.axis; ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(sx(0), pad.t); ctx.lineTo(sx(0), pad.t + ph); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = t.muted; ctx.font = `10px ${t.mono}`; ctx.textAlign = "left";
    ctx.fillText(formalOk ? "今日(0d) → 14天模型推演" : "今日(0d) → 预设负荷曲线（非实测日负荷）", sx(0) + 5, pad.t + ph - 8);

    const plotArr = (arr, yFn, col, lw, dash = []) => {
      ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.setLineDash(dash);
      ctx.beginPath();
      arr.forEach((v, i) => (i === 0 ? ctx.moveTo(sx(days[i]), yFn(v)) : ctx.lineTo(sx(days[i]), yFn(v))));
      ctx.stroke(); ctx.setLineDash([]);
    };
    plotArr(s.fitness, syF, alpha(t.teal, 0.55), 1.6, [3, 3]);
    plotArr(s.fatigue, syF, alpha(t.crimson, 0.55), 1.6, [3, 3]);
    plotArr(preds, syP, t.cobalt, 2.6);

    s.observed_points.forEach((pt) => {
      const x = sx(pt.rel_day), y = syP(pt.rsimod);
      ctx.beginPath(); ctx.arc(x, y, 5, 0, Math.PI * 2);
      ctx.fillStyle = t.cobalt; ctx.fill();
      ctx.strokeStyle = t.bg; ctx.lineWidth = 1.5; ctx.stroke();
      hits.push({
        x, y, r: 9,
        html: `<b>实测场次观测点 (${pt.rel_day}d${pt.date ? " · " + tooltipText(pt.date) : ""})</b><br>实测 CMJ-RSImod: <b>${pt.rsimod}</b>`,
      });
    });

    const pkX = sx(ode.optimal_taper_day), pkY = syP(ode.peak_predicted_rsimod);
    ctx.beginPath(); ctx.arc(pkX, pkY, 6.5, 0, Math.PI * 2);
    ctx.fillStyle = formalOk ? t.teal : t.amber; ctx.fill();
    hits.push({
      x: pkX, y: pkY, r: 10,
      html: `<b>${formalOk ? "模型峰值日" : "探索模型峰值（缺实测日负荷，不作比赛日推荐）"} (+${ode.optimal_taper_day} 天)</b><br>模型 CMJ-RSImod: <b>${ode.peak_predicted_rsimod}</b> (+${Math.max(0, ode.predicted_gain_pct)}%)`,
    });

    ctx.strokeStyle = t.axis; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(pad.l, pad.t); ctx.lineTo(pad.l, pad.t + ph); ctx.lineTo(pad.l + pw, pad.t + ph); ctx.stroke();
    ctx.fillStyle = t.muted; ctx.font = `10px ${t.mono}`; ctx.textAlign = "right";
    for (let i = 0; i <= 4; i++) {
      const v = yMin + (i / 4) * (yMax - yMin);
      ctx.fillText(v.toFixed(2), pad.l - 6, syP(v) + 3);
    }
    ctx.textAlign = "center";
    for (let d = Math.ceil(dMin / 7) * 7; d <= dMax; d += 7) {
      ctx.fillText(`${d > 0 ? "+" : ""}${d}d`, sx(d), pad.t + ph + 14);
    }

    ctx.font = `10px ${t.sans}`; ctx.textAlign = "left";
    ctx.fillStyle = t.cobalt; ctx.fillText("— 预测就绪度 (RSImod)", pad.l + 8, pad.t + 14);
    ctx.fillStyle = t.teal; ctx.fillText("-- 体能 g(t)", pad.l + 148, pad.t + 14);
    ctx.fillStyle = t.crimson; ctx.fillText("-- 疲劳 h(t)", pad.l + 225, pad.t + 14);
    ctx.fillStyle = t.muted; ctx.fillText("■ 日训练负荷 w(t)", pad.l + 305, pad.t + 14);
  }


  // =========================================================================
  // COACH CHART A: Plain-Language Left vs Right Leg Balance Mirror Chart
  // =========================================================================
  // Small canvases use one line of text per row and a separate value track.
  function compactCoachChart(env, rows, tierMode) {
    if (env.w >= 600) return false;
    const { ctx, w, h, t, hits } = env;
    const step = (h - 28) / rows.length;
    ctx.font = `600 12px ${t.sans}`;
    ctx.textBaseline = "middle";
    rows.forEach((row, i) => {
      const y = 10 + i * step;
      const bilateral = row.diff_pct != null;
      const value = bilateral ? `差 ${row.diff_pct}% · ${row.status === "ok" ? "均衡" : row.weaker_side}` : row.current;
      const ref = tierMode === "elite" ? row.elite_ref : row.regular_ref;
      const note = bilateral ? row.detail : ref + " · " + row.note;
      const color = bilateral ? (row.status === "ok" ? t.teal : row.status === "warn" ? t.amber : t.crimson)
        : row.score >= (tierMode === "elite" ? 72 : 38) ? t.teal : t.amber;
      ctx.fillStyle = t.ink;
      ctx.textAlign = "left";
      ctx.fillText(row.label, 8, y + 5, w * .4);
      ctx.textAlign = "right";
      ctx.fillText(value, w - 8, y + 5, w * .53);
      ctx.fillStyle = alpha(t.slate, .14);
      ctx.fillRect(8, y + 15, w - 16, 5);
      ctx.fillStyle = color;
      if (bilateral) {
        const side = row.left_share >= row.right_share ? -1 : 1;
        const offset = side * Math.min(row.diff_pct / 30, 1) * (w / 2 - 14);
        ctx.fillRect(w / 2 - 1, y + 12, 2, 11);
        ctx.fillRect(w / 2 + offset - 4, y + 13, 8, 9);
      } else {
        ctx.fillRect(8, y + 15, (w - 16) * Math.min(100, Math.max(0, row.score)) / 100, 5);
      }
      ctx.textAlign = "left";
      ctx.fillStyle = t.muted;
      ctx.fillText(note, 8, y + 31, w - 16);
      hits.push({type:"rect", x:0, y, w, h:step, html:tooltipText(note)});
    });
    return true;
  }
  function drawCoachAsymmetryChart(canvasId, { visual, tierMode }) {
    const cv = typeof canvasId === "string" ? document.getElementById(canvasId) : canvasId;
    if (!cv) return;
    const bars = (visual && visual.bars) || [];
    const desiredH = Math.max(210, 86 + Math.max(1, bars.length) * 48);
    if (cv.parentElement) cv.parentElement.style.height = desiredH + "px";

    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;

    if (!bars.length) {
      drawEmptyNotice(ctx, w, h, t, "本次未录入左右单脚跳或双板分侧数据，下次补测即可查看左右腿天平对比");
      return;
    }

    if (bars.length && compactCoachChart(env, bars, tierMode)) return;
    const limitPct = tierMode === "elite" ? (visual.elite_limit_pct || 8) : (visual.regular_limit_pct || 12);
    const pad = { l: 118, r: 122, t: 36, b: 32 };
    const pw = Math.max(120, w - pad.l - pad.r);
    const ph = h - pad.t - pad.b;
    const midX = pad.l + pw / 2;
    const halfW = pw / 2;

    // Max visual deviation scale = 30% asymmetry mapped across halfW
    const maxScale = 30;
    const dxPct = (pct) => Math.min(halfW - 4, (Math.abs(pct) / maxScale) * halfW);

    // Safe symmetry green band around center spine
    const safeHalf = dxPct(limitPct);
    const dangerHalf = dxPct(visual.danger_limit_pct || 15);
    ctx.fillStyle = alpha(t.teal, 0.09);
    ctx.fillRect(midX - safeHalf, pad.t, safeHalf * 2, ph);

    // Limit lines
    ctx.save();
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = alpha(t.teal, 0.65);
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(midX - safeHalf, pad.t); ctx.lineTo(midX - safeHalf, pad.t + ph);
    ctx.moveTo(midX + safeHalf, pad.t); ctx.lineTo(midX + safeHalf, pad.t + ph);
    ctx.stroke();

    ctx.strokeStyle = alpha(t.crimson, 0.55);
    ctx.beginPath();
    ctx.moveTo(midX - dangerHalf, pad.t); ctx.lineTo(midX - dangerHalf, pad.t + ph);
    ctx.moveTo(midX + dangerHalf, pad.t); ctx.lineTo(midX + dangerHalf, pad.t + ph);
    ctx.stroke();
    ctx.restore();

    // Center perfect balance line
    ctx.strokeStyle = t.axis;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(midX, pad.t - 4);
    ctx.lineTo(midX, pad.t + ph + 4);
    ctx.stroke();

    // Top axis plain-language labels
    ctx.font = `600 11.5px ${t.sans}`;
    ctx.fillStyle = t.cobalt;
    ctx.textAlign = "right";
    ctx.fillText("← 左侧数值较大", midX - 10, 18);
    ctx.textAlign = "left";
    ctx.fillText("右侧数值较大 →", midX + 10, 18);
    ctx.font = `11px ${t.sans}`;
    ctx.fillStyle = t.teal;
    ctx.textAlign = "center";
    ctx.fillText("圆点越靠近中线，两边越接近。各项按本档对应标准着色。", midX, pad.t + ph + 20, w - 18);

    const rowH = ph / bars.length;
    bars.forEach((b, idx) => {
      const cy = pad.t + rowH * idx + rowH / 2;
      const barH = Math.min(22, rowH * 0.54);
      const color = b.status === "danger" ? t.crimson : (b.status === "warn" ? t.amber : t.teal);

      // Row label on left
      ctx.font = `600 12px ${t.sans}`;
      ctx.fillStyle = t.ink;
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillText(b.label, pad.l - 10, cy);

      // Track background
      ctx.fillStyle = alpha(t.slate, 0.10);
      ctx.fillRect(pad.l, cy - barH / 2, pw, barH);

      // Opposing left & right share bars + directional imbalance highlight
      const leftLen = Math.max(8, (b.left_share / 100) * pw * 0.85);
      const rightLen = Math.max(8, (b.right_share / 100) * pw * 0.85);
      const lHalf = Math.min(halfW - 3, (b.left_share / 65) * halfW * 0.85);
      const rHalf = Math.min(halfW - 3, (b.right_share / 65) * halfW * 0.85);

      const leftIsHigher = b.left_share >= b.right_share;
      ctx.fillStyle = leftIsHigher && b.status !== "ok" ? alpha(color, 0.82) : alpha(t.cobalt, 0.55);
      ctx.fillRect(midX - lHalf, cy - barH / 2 + 2, lHalf, barH - 4);

      ctx.fillStyle = !leftIsHigher && b.status !== "ok" ? alpha(color, 0.82) : alpha(t.teal, 0.65);
      ctx.fillRect(midX, cy - barH / 2 + 2, rHalf, barH - 4);

      // Deviation marker dot showing exact diff_pct on the overburdened side
      const devPx = dxPct(b.diff_pct) * (leftIsHigher ? -1 : 1);
      ctx.beginPath();
      ctx.arc(midX + devPx, cy, 5.5, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1.5;
      ctx.stroke();

      // Share numbers inside/near bars
      ctx.font = `600 10.5px ${t.sans}`;
      ctx.fillStyle = t.ink;
      ctx.textAlign = "left";
      ctx.fillText(`左 ${Math.round(b.left_share)}%`, pad.l + 4, cy);
      ctx.textAlign = "right";
      ctx.fillText(`右 ${Math.round(b.right_share)}%`, pad.l + pw - 4, cy);

      // Plain verdict on right margin
      ctx.font = `600 11.5px ${t.sans}`;
      ctx.fillStyle = color;
      ctx.textAlign = "left";
      const tag = b.status === "ok" ? `差 ${b.diff_pct}% · 均衡` : `差 ${b.diff_pct}% · ${b.weaker_side}`;
      ctx.fillText(tag, pad.l + pw + 8, cy, pad.r - 14);

      hits.push({
        type: "rect",
        x: pad.l,
        y: cy - barH / 2 - 4,
        w: pw + 110,
        h: barH + 8,
        html: `<b>${tooltipText(b.label)}</b><br>${tooltipText(b.detail)}<br>判定：${tooltipText(tag)}`,
      });
    });
  }

  // =========================================================================
  // COACH CHART B: Plain-Language Jump Grade vs Barbell Strength Ruler Chart
  // =========================================================================
  function drawCoachStrengthChart(canvasId, { visual, tierMode }) {
    const cv = typeof canvasId === "string" ? document.getElementById(canvasId) : canvasId;
    if (!cv) return;
    const gauges = (visual && visual.gauges) || [];
    const hasDivider = gauges.some((g) => g.group === "弹跳等级") && gauges.some((g) => g.group === "底盘力量");
    const desiredH = Math.max(220, 78 + Math.max(1, gauges.length) * 42 + (hasDivider ? 20 : 0));
    if (cv.parentElement) cv.parentElement.style.height = desiredH + "px";

    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;

    if (!gauges.length) {
      drawEmptyNotice(ctx, w, h, t, "本次未录入深蹲、高翻、硬拉或跳高成绩，录入后自动生成尺码对比图");
      return;
    }

    if (gauges.length && compactCoachChart(env, gauges, tierMode)) return;
    const pad = { l: 118, r: 158, t: 38, b: 28 };
    const pw = Math.max(120, w - pad.l - pad.r);
    const ph = h - pad.t - pad.b;
    const sx = (sc) => pad.l + (Math.max(0, Math.min(100, sc)) / 100) * pw;
    const xReg = sx(visual.regular_mark || 38);
    const xEli = sx(visual.elite_mark || 72);

    // Three intuitive background zones: 待补强区 | 普通组达标区 | 精英高水平区
    ctx.fillStyle = alpha(t.crimson, 0.055);
    ctx.fillRect(pad.l, pad.t, xReg - pad.l, ph);
    ctx.fillStyle = alpha(t.cobalt, 0.065);
    ctx.fillRect(xReg, pad.t, xEli - xReg, ph);
    ctx.fillStyle = alpha(t.teal, 0.085);
    ctx.fillRect(xEli, pad.t, pad.l + pw - xEli, ph);

    // Zone headers
    ctx.font = `600 11px ${t.sans}`;
    ctx.textAlign = "center";
    ctx.fillStyle = t.crimson;
    ctx.fillText("待补强区", (pad.l + xReg) / 2, 18);
    ctx.fillStyle = t.cobalt;
    ctx.fillText("普通训练组达标区", (xReg + xEli) / 2, 18);
    ctx.fillStyle = t.teal;
    ctx.fillText("精英高水平区", (xEli + pad.l + pw) / 2, 18);

    // Vertical milestone lines
    ctx.save();
    ctx.setLineDash([5, 3]);
    ctx.lineWidth = tierMode === "regular" ? 2.0 : 1.2;
    ctx.strokeStyle = t.cobalt;
    ctx.beginPath(); ctx.moveTo(xReg, pad.t - 4); ctx.lineTo(xReg, pad.t + ph + 4); ctx.stroke();

    ctx.lineWidth = tierMode === "elite" ? 2.0 : 1.2;
    ctx.strokeStyle = t.teal;
    ctx.beginPath(); ctx.moveTo(xEli, pad.t - 4); ctx.lineTo(xEli, pad.t + ph + 4); ctx.stroke();
    ctx.restore();

    let curY = pad.t + 20;
    let prevGroup = null;
    const stepY = (ph - (hasDivider ? 18 : 0)) / gauges.length;

    gauges.forEach((g, idx) => {
      if (prevGroup && prevGroup !== g.group) {
        ctx.save();
        ctx.strokeStyle = t.axis;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(pad.l - 95, curY - stepY * 0.42);
        ctx.lineTo(pad.l + pw + 145, curY - stepY * 0.42);
        ctx.stroke();
        ctx.restore();
        curY += 18;
      }
      prevGroup = g.group;
      const cy = idx === 0 ? pad.t + stepY / 2 : curY;
      curY = cy + stepY;

      const barH = Math.min(20, stepY * 0.54);
      const isJump = g.group === "弹跳等级";
      const targetThreshold = tierMode === "elite" ? 72 : 38;
      const barColor = isJump
        ? t.sky
        : (g.score < targetThreshold ? (g.score < 32 ? t.crimson : t.amber) : (g.score >= 72 ? t.teal : t.cobalt));

      // Label on left
      ctx.font = `600 12px ${t.sans}`;
      ctx.fillStyle = t.ink;
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillText(g.label, pad.l - 10, cy);

      // Bar track
      ctx.fillStyle = alpha(t.slate, 0.11);
      ctx.fillRect(pad.l, cy - barH / 2, pw, barH);

      // Value bar
      const bwPx = Math.max(8, sx(g.score) - pad.l);
      ctx.fillStyle = alpha(barColor, 0.85);
      ctx.fillRect(pad.l, cy - barH / 2 + 1, bwPx, barH - 2);

      // Current value printed cleanly inside/next to bar
      ctx.font = `600 11px ${t.sans}`;
      ctx.fillStyle = t.ink;
      ctx.textAlign = "left";
      ctx.fillText(g.current, pad.l + 6, cy, pw - 12);

      // Gap / status note on right margin
      ctx.font = `600 11px ${t.sans}`;
      ctx.fillStyle = isJump ? t.cobalt : barColor;
      ctx.fillText(g.note, pad.l + pw + 8, cy, pad.r - 14);

      hits.push({
        type: "rect",
        x: pad.l,
        y: cy - barH / 2 - 4,
        w: pw + 150,
        h: barH + 8,
        html: `<b>${tooltipText(g.label)}</b>：${tooltipText(g.current)}<br>${tooltipText(g.regular_ref)} ｜ ${tooltipText(g.elite_ref)}<br>状态：${tooltipText(g.note)}`,
      });
    });

    ctx.font = `10.5px ${t.sans}`;
    ctx.fillStyle = t.muted;
    ctx.textAlign = "center";
    ctx.fillText("蓝线为普通组参考，绿线为精英组参考。负重按本人体重换算。", w / 2, h - 8, w - 20);
  }

  // =========================================================================
  // COACH CHART C: Plain-Language Elastic Gain & Fast Rebound Efficiency Chart
  // =========================================================================
  function drawCoachElasticityChart(canvasId, { visual, tierMode }) {
    const cv = typeof canvasId === "string" ? document.getElementById(canvasId) : canvasId;
    if (!cv) return;
    const meters = (visual && visual.meters) || [];
    const jc = visual && visual.jump_compare;
    const topBandH = jc ? 74 : 0;
    const desiredH = Math.max(220, 74 + topBandH + Math.max(1, meters.length) * 42);
    if (cv.parentElement) cv.parentElement.style.height = desiredH + "px";

    const env = setupCanvas(canvasId);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;

    if (!meters.length && !jc) {
      drawEmptyNotice(ctx, w, h, t, "本次未录入停稳跳、跳箱反弹或快速发力数据，补测后自动展示借力与回弹效率图");
      return;
    }

    if (meters.length && compactCoachChart(env, meters, tierMode)) return;
    const pad = { l: 126, r: 150, t: 34 + topBandH, b: 26 };
    const pw = Math.max(120, w - pad.l - pad.r);
    const ph = Math.max(60, h - pad.t - pad.b);

    // Optional Top Visual: Side-by-side Squat Jump vs Fast Countermovement Jump comparison
    if (jc) {
      const boxY = 12;
      const boxH = 56;
      ctx.fillStyle = alpha(t.cobalt, 0.055);
      ctx.fillRect(16, boxY, w - 32, boxH);
      ctx.strokeStyle = alpha(t.cobalt, 0.22);
      ctx.strokeRect(16, boxY, w - 32, boxH);

      const maxCm = Math.max(60, jc.cmj_cm * 1.15, jc.sj_cm * 1.15);
      const barStart = 148;
      const barMaxW = Math.max(90, w - barStart - 185);
      const sjW = (jc.sj_cm / maxCm) * barMaxW;
      const cmjW = (jc.cmj_cm / maxCm) * barMaxW;

      ctx.font = `600 11.5px ${t.sans}`;
      ctx.fillStyle = t.ink2;
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillText("蹲好停稳死起跳", barStart - 10, boxY + 18);
      ctx.fillText("快速下蹲借力跳", barStart - 10, boxY + 40);

      ctx.fillStyle = alpha(t.slate, 0.55);
      ctx.fillRect(barStart, boxY + 11, sjW, 13);
      const goodGain = tierMode === "elite"
        ? (jc.gain_pct >= 12 && jc.gain_pct <= 25)
        : (jc.gain_pct >= 8 && jc.gain_pct <= 30);
      const gainColor = goodGain ? t.teal : t.amber;
      ctx.fillStyle = alpha(gainColor, 0.85);
      ctx.fillRect(barStart, boxY + 33, cmjW, 13);

      ctx.font = `600 11px ${t.sans}`;
      ctx.fillStyle = t.ink;
      ctx.textAlign = "left";
      ctx.fillText(`${jc.sj_cm} 厘米`, barStart + sjW + 6, boxY + 18);
      ctx.fillStyle = gainColor;
      ctx.fillText(`${jc.cmj_cm} 厘米（下蹲借力 ${jc.gain_cm >= 0 ? "+" : ""}${jc.gain_cm} 厘米 / ${jc.gain_pct}%）`, barStart + cmjW + 6, boxY + 40);
    }

    const sx = (sc) => pad.l + (Math.max(0, Math.min(100, sc)) / 100) * pw;
    const xReg = sx(visual.regular_mark || 38);
    const xEli = sx(visual.elite_mark || 72);

    ctx.fillStyle = alpha(t.amber, 0.06);
    ctx.fillRect(pad.l, pad.t, xReg - pad.l, ph);
    ctx.fillStyle = alpha(t.cobalt, 0.065);
    ctx.fillRect(xReg, pad.t, xEli - xReg, ph);
    ctx.fillStyle = alpha(t.teal, 0.085);
    ctx.fillRect(xEli, pad.t, pad.l + pw - xEli, ph);

    ctx.font = `600 11px ${t.sans}`;
    ctx.textAlign = "center";
    ctx.fillStyle = t.amber;
    ctx.fillText("弹性偏弱区", (pad.l + xReg) / 2, pad.t - 10);
    ctx.fillStyle = t.cobalt;
    ctx.fillText("普通组达标区", (xReg + xEli) / 2, pad.t - 10);
    ctx.fillStyle = t.teal;
    ctx.fillText("精英高水平区", (xEli + pad.l + pw) / 2, pad.t - 10);

    ctx.save();
    ctx.setLineDash([5, 3]);
    ctx.lineWidth = tierMode === "regular" ? 2.0 : 1.2;
    ctx.strokeStyle = t.cobalt;
    ctx.beginPath(); ctx.moveTo(xReg, pad.t - 3); ctx.lineTo(xReg, pad.t + ph + 3); ctx.stroke();

    ctx.lineWidth = tierMode === "elite" ? 2.0 : 1.2;
    ctx.strokeStyle = t.teal;
    ctx.beginPath(); ctx.moveTo(xEli, pad.t - 3); ctx.lineTo(xEli, pad.t + ph + 3); ctx.stroke();
    ctx.restore();

    const rowH = ph / Math.max(1, meters.length);
    const targetScore = tierMode === "elite" ? 72 : 38;
    meters.forEach((m, idx) => {
      const cy = pad.t + rowH * idx + rowH / 2;
      const barH = Math.min(20, rowH * 0.54);
      const col = m.score < targetScore ? (m.score < 28 ? t.crimson : t.amber) : (m.score >= 72 ? t.teal : t.cobalt);

      ctx.font = `600 12px ${t.sans}`;
      ctx.fillStyle = t.ink;
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillText(m.label, pad.l - 10, cy);

      ctx.fillStyle = alpha(t.slate, 0.11);
      ctx.fillRect(pad.l, cy - barH / 2, pw, barH);

      const bwPx = Math.max(8, sx(m.score) - pad.l);
      ctx.fillStyle = alpha(col, 0.85);
      ctx.fillRect(pad.l, cy - barH / 2 + 1, bwPx, barH - 2);

      ctx.font = `600 11px ${t.sans}`;
      ctx.fillStyle = t.ink;
      ctx.textAlign = "left";
      ctx.fillText(m.current, pad.l + 6, cy, pw - 12);

      ctx.fillStyle = col;
      ctx.fillText(m.note, pad.l + pw + 8, cy, pad.r - 14);

      hits.push({
        type: "rect",
        x: pad.l,
        y: cy - barH / 2 - 4,
        w: pw + 145,
        h: barH + 8,
        html: `<b>${tooltipText(m.label)}</b>：${tooltipText(m.current)}<br>${tooltipText(m.regular_ref)} ｜ ${tooltipText(m.elite_ref)}<br>状态：${tooltipText(m.note)}`,
      });
    });

    ctx.font = `10.5px ${t.sans}`;
    ctx.fillStyle = t.muted;
    ctx.textAlign = "center";
    ctx.fillText(visual.base_tag || "对比停稳起跳、快速下蹲、0.25秒快速发力与落地回弹速度", pad.l + pw / 2, h - 7);
  }

  function hasVisualData(dim) {
    const visual = dim?.visual;
    return Boolean(visual && (visual.bars?.length || visual.gauges?.length
      || visual.meters?.length || visual.jump_compare));
  }

  // Build from the selected session, never from stale or hidden DOM pixels.
  function exportVisualPng(record, bundle) {
    const sheet = document.createElement("canvas");
    const width = 760;
    const drawings = [];
    const scratch = sheet.getContext("2d");
    let y = 28;
    const ink = "#111827", gray = "#475569";
    const accent = "#1d63c6";
    function paragraph(text, size = 15, color = ink, bold = false) {
      if (!text) return;
      const font = (bold ? "700 " : "400 ") + size + 'px "Microsoft YaHei", sans-serif';
      scratch.font = font;
      let line = "";
      const pushLine = () => {
        drawings.push({line, y, color, font});
        y += Math.ceil(size * 1.55);
        line = "";
      };
      for (const char of text) {
        if (scratch.measureText(line + char).width > width - 56) pushLine();
        line += char;
      }
      if (line) pushLine();
      y += 6;
    }
    paragraph([record.athlete.name, record.test_date, bundle.tier_label, "测试 #" + record.session_id].join("    ·    "), 16, gray, true);
    paragraph("数据可视化", 24, "#234e70", true);
    const cmp = record.coach_brief.comparison;
    if (cmp?.pairs.length) paragraph("对比 " + cmp.date + "    " + cmp.pairs.map(p =>
      p.label + " " + p.before + " → " + p.now + "（" + p.change + "）").join("    "), 14, gray);
    paragraph(record.coach_brief.facts.map(pair => pair.join(" ")).join("    "), 14, gray);
    const render = { asymmetry: drawCoachAsymmetryChart, strength: drawCoachStrengthChart, elasticity: drawCoachElasticityChart };
    for (const dim of bundle.dimensions) {
      if (!hasVisualData(dim)) continue;
      y += 12;
      paragraph(dim.title + (dim.measurable ? "    ·    " + dim.level_label : ""), 17, dim.is_shortcoming ? "#a44b12" : ink, true);
      const frame = document.createElement("div");
      const canvas = document.createElement("canvas");
      frame.appendChild(canvas);
      render[dim.key](canvas, {visual: dim.visual, tierMode: bundle.tier_mode});
      drawings.push({canvas, y});
      y += canvas.height / 2 + 6;
    }
    paragraph("跃力维度 · 力台数据工作台", 12, gray);
    sheet.width = width * 2;
    sheet.height = Math.ceil(y + 20) * 2;
    const ctx = sheet.getContext("2d");
    ctx.scale(2, 2);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, width, sheet.height / 2);
    ctx.fillStyle = "#1e293b";
    ctx.fillRect(0, 0, width, 4);
    ctx.fillStyle = "#e67617";
    ctx.fillRect(0, 0, 120, 4);
    ctx.textBaseline = "top";
    for (const item of drawings) {
      if (item.canvas) ctx.drawImage(item.canvas, 28, item.y, width - 56, item.canvas.height / 2);
      else {
        ctx.font = item.font;
        ctx.fillStyle = item.color;
        ctx.fillText(item.line, 28, item.y);
      }
    }
    const link = document.createElement("a");
    link.download = [record.athlete.name, record.test_date, record.session_id, bundle.tier_label, "数据可视化"]
      .join("_").replace(/[\\/:*?"<>|]/g, "_").slice(0, 140) + ".png";
    link.href = sheet.toDataURL("image/png");
    if (!link.href.startsWith("data:image/png")) throw new Error("图片未生成");
    link.click();
  }
  function exportCanvasPng(canvasId, filenamePrefix = "forceplate_chart") {
    const cv = document.getElementById(canvasId);
    if (!cv) return;
    const link = document.createElement("a");
    link.download = `${filenamePrefix}_${canvasId}.png`.replace(/[\\/:*?"<>|]/g, "_");
    link.href = cv.toDataURL("image/png");
    link.click();
  }

  return {
    drawDsiQuadrantChart,
    drawImtpIgnitionChart,
    drawPhaseWaveformChart,
    drawAsymmetryButterflyChart,
    drawDjBoxCurveChart,
    drawTriStatePhaseChart,
    drawHop10PhaseDriftChart,
    drawHop10DecayChart,
    drawSlowSscMatrixChart,
    drawChainBilateralChart,
    drawBulletZChart,
    drawSensitivityChart,
    drawBayesianFatigueChart,
    drawDualPlateWaveformChart,
    drawMfdxaRhoChart,
    drawMfdxaHurstChart,
    drawOdeTaperingChart,
    drawCoachAsymmetryChart,
    drawCoachStrengthChart,
    drawCoachElasticityChart,
    exportVisualPng,
    hasVisualData,
    exportCanvasPng,
  };
})();

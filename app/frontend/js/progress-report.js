/**
 * Longitudinal Athlete Progress & Regression Visualization Suite.
 * 100% offline Retina Canvas trend charts, plain-language progress/regression cards,
 * chronological comparison ledger, and one-click shareable PNG report export.
 */
(function () {
  "use strict";

  const VERDICT_META = {
    improved: { icon: "▲", cls: "is-up" },
    slight_up: { icon: "↗", cls: "is-up" },
    stable: { icon: "—", cls: "is-stable" },
    mixed: { icon: "◐", cls: "is-mixed" },
    caution: { icon: "↘", cls: "is-warn" },
    regressed: { icon: "▼", cls: "is-down" },
    single: { icon: "●", cls: "is-single" },
  };

  const STATUS_META = {
    improved: { icon: "▲", cls: "is-up" },
    slight_up: { icon: "↗", cls: "is-up" },
    stable: { icon: "—", cls: "is-stable" },
    slight_down: { icon: "↘", cls: "is-warn" },
    regressed: { icon: "▼", cls: "is-down" },
    neutral: { icon: "•", cls: "is-neutral" },
  };

  const uiState = {
    compareMode: "first", // "first" | "prev"
    category: "all",
    selectedKey: null,
    lastAthleteId: null,
    lastRecord: null,
    lastState: null,
    fetchSeq: 0,
    onSelectSession: null,
    onSelectAthlete: null,
    onRetest: null,
    bound: false,
  };

  const hitMap = new WeakMap();

  function esc(val) {
    return String(val ?? "").replace(/[&<>"']/g, (ch) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
    ));
  }

  function finite(v) {
    return typeof v === "number" && Number.isFinite(v);
  }

  function fmtNum(val, digits = 1) {
    if (!finite(val)) return "—";
    if (digits <= 0) return String(Math.round(val));
    return String(Number(val.toFixed(digits)));
  }

  function alpha(hex, a) {
    if (!hex || !hex.startsWith("#")) return `rgba(35,78,112,${a})`;
    let h = hex.slice(1);
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    const r = parseInt(h.slice(0, 2), 16);
    const g = parseInt(h.slice(2, 4), 16);
    const b = parseInt(h.slice(4, 6), 16);
    return `rgba(${r},${g},${b},${a})`;
  }

  function readTokens(forceLight = false) {
    if (forceLight || typeof document === "undefined" || typeof getComputedStyle !== "function") {
      return {
        isDark: false,
        bg: "#ffffff",
        paper: "#ffffff",
        subtle: "#f4f6f9",
        ink: "#111827",
        ink2: "#475569",
        muted: "#64748b",
        border: "#e2e8f0",
        grid: "rgba(17,24,39,0.08)",
        axis: "rgba(17,24,39,0.28)",
        cobalt: "#1d63c6",
        teal: "#0d8a6a",
        amber: "#d96b16",
        crimson: "#c82333",
        slate: "#64748b",
        sans: '"Microsoft YaHei UI", "PingFang SC", "Segoe UI", system-ui, sans-serif',
        mono: '"Cascadia Mono", "Consolas", ui-monospace, monospace',
      };
    }
    const cs = getComputedStyle(document.documentElement);
    const get = (k, fb) => cs.getPropertyValue(k).trim() || fb;
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    return {
      isDark,
      bg: get("--bg-panel", isDark ? "#161c24" : "#ffffff"),
      paper: get("--bg-panel", isDark ? "#161c24" : "#ffffff"),
      subtle: get("--bg-subtle", isDark ? "#1d2530" : "#f4f6f9"),
      ink: get("--ink-primary", isDark ? "#f1f5f9" : "#111827"),
      ink2: get("--ink-secondary", isDark ? "#cbd5e1" : "#475569"),
      muted: get("--ink-muted", isDark ? "#94a3b8" : "#64748b"),
      border: get("--border-hairline", isDark ? "#273241" : "#e2e8f0"),
      grid: isDark ? "rgba(241,245,249,0.10)" : "rgba(17,24,39,0.08)",
      axis: isDark ? "rgba(241,245,249,0.34)" : "rgba(17,24,39,0.28)",
      cobalt: get("--cobalt", isDark ? "#5ca0f2" : "#1d63c6"),
      teal: get("--teal", isDark ? "#34c49c" : "#0d8a6a"),
      amber: get("--amber", isDark ? "#f09446" : "#d96b16"),
      crimson: get("--crimson", isDark ? "#f06a76" : "#c82333"),
      slate: get("--slate-trace", isDark ? "#94a3b8" : "#64748b"),
      sans: get("--font-sans", "sans-serif"),
      mono: get("--font-mono", "monospace"),
    };
  }

  function statusColor(status, t) {
    if (status === "improved" || status === "slight_up") return t.teal;
    if (status === "regressed") return t.crimson;
    if (status === "slight_down") return t.amber;
    if (status === "neutral") return t.slate;
    return t.cobalt;
  }

  function getCmp(series, mode) {
    return mode === "prev" ? series.vs_prev : series.vs_first;
  }

  function formatDeltaWithPct(cmp) {
    if (!cmp) return "—";
    if (finite(cmp.delta_pct)) {
      const s = cmp.delta_pct > 0 ? "+" : "";
      return `${cmp.delta_text}（${s}${cmp.delta_pct}%）`;
    }
    return cmp.delta_text;
  }

  function bindCanvasInteractive(cv) {
    if (!cv || cv.dataset.prBound) return;
    cv.dataset.prBound = "1";
    const tooltip = () => document.getElementById("chart-tooltip");
    const findHit = (e) => {
      const hits = hitMap.get(cv) || [];
      if (!hits.length) return null;
      const rect = cv.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      let best = null;
      let bestDist = Infinity;
      for (const h of hits) {
        const d = Math.hypot(mx - h.x, my - h.y);
        if (d <= (h.r || 14) + 6 && d < bestDist) {
          best = h;
          bestDist = d;
        }
      }
      return best;
    };

    cv.addEventListener("mousemove", (e) => {
      const best = findHit(e);
      const tt = tooltip();
      if (!tt) return;
      if (best) {
        tt.innerHTML = best.html;
        tt.style.display = "block";
        const tw = tt.offsetWidth || 230;
        const th = tt.offsetHeight || 86;
        const left = e.clientX + 14 + tw > window.innerWidth ? e.clientX - tw - 14 : e.clientX + 14;
        const top = e.clientY + 14 + th > window.innerHeight ? e.clientY - th - 14 : e.clientY + 14;
        tt.style.left = Math.max(8, left) + "px";
        tt.style.top = Math.max(8, top) + "px";
        cv.style.cursor = best.sessionId && uiState.onSelectSession ? "pointer" : "crosshair";
      } else {
        tt.style.display = "none";
        cv.style.cursor = "default";
      }
    });
    cv.addEventListener("mouseleave", () => {
      const tt = tooltip();
      if (tt) tt.style.display = "none";
      cv.style.cursor = "default";
    });
    cv.addEventListener("click", (e) => {
      const best = findHit(e);
      if (best && best.sessionId && uiState.onSelectSession) {
        const tt = tooltip();
        if (tt) tt.style.display = "none";
        uiState.onSelectSession(best.sessionId);
      }
    });
  }

  function niceStep(rawStep) {
    if (!finite(rawStep) || rawStep <= 0) return 1;
    const exp = Math.floor(Math.log10(rawStep));
    const mag = Math.pow(10, exp);
    const frac = rawStep / mag;
    const nice = frac <= 1.2 ? 1 : frac <= 2.4 ? 2 : frac <= 3.5 ? 2.5 : frac <= 6 ? 5 : 10;
    return nice * mag;
  }

  function computeYRange(series, includeRef = true) {
    const vals = series.points.map((p) => p.value).filter(finite);
    if (includeRef && series.ref_line && finite(series.ref_line.value)) {
      vals.push(series.ref_line.value);
    }
    if (includeRef && series.ref_band) {
      vals.push(series.ref_band.low, series.ref_band.high);
    }
    let lo = Math.min(...vals);
    let hi = Math.max(...vals);
    const minSpan = Math.max((series.strong_tol || 1) * 1.8, Math.abs(hi) * 0.08, 0.08);
    if (hi - lo < minSpan) {
      const mid = (lo + hi) / 2;
      lo = mid - minSpan / 2;
      hi = mid + minSpan / 2;
    }
    const pad = (hi - lo) * 0.18;
    lo = series.direction === "lower" && lo - pad < 0 ? 0 : lo - pad;
    hi = hi + pad;
    if (hi <= lo) hi = lo + 1;
    const step = niceStep((hi - lo) / 4);
    const snappedLo = series.direction === "lower" ? Math.max(0, Math.floor(lo / step) * step) : Math.floor(lo / step) * step;
    const snappedHi = Math.ceil(hi / step) * step;
    return [snappedLo, snappedHi > snappedLo ? snappedHi : snappedLo + step * 4, step];
  }

  function setupCanvas(cv, fallbackW, fallbackH, forceLight = false) {
    if (!cv) return null;
    const exporting = Boolean(forceLight);
    const parent = cv.parentElement;
    const w = exporting ? fallbackW : Math.max(240, (parent && parent.clientWidth) || fallbackW);
    const h = exporting ? fallbackH : Math.max(96, (parent && parent.clientHeight) || fallbackH);
    const dpr = exporting ? 2 : Math.min((typeof window !== "undefined" && window.devicePixelRatio) || 1, 2);
    cv.width = Math.round(w * dpr);
    cv.height = Math.round(h * dpr);
    cv.style.width = w + "px";
    cv.style.height = h + "px";
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const t = readTokens(forceLight);
    ctx.fillStyle = t.bg;
    ctx.fillRect(0, 0, w, h);
    const hits = [];
    if (!exporting) {
      hitMap.set(cv, hits);
      bindCanvasInteractive(cv);
    }
    return { ctx, w, h, t, hits };
  }

  function drawFocusChart(canvasOrId, series, opts = {}) {
    const cv = typeof canvasOrId === "string" ? document.getElementById(canvasOrId) : canvasOrId;
    if (!cv || !series || !series.points?.length) return;
    const forceLight = Boolean(opts.forceLight);
    const mode = opts.compareMode || uiState.compareMode;
    const env = setupCanvas(cv, opts.width || 680, opts.height || 270, forceLight);
    if (!env) return;
    const { ctx, w, h, t, hits } = env;
    const pts = series.points;
    const cmp = getCmp(series, mode);
    const lineColor = statusColor(cmp?.status || "stable", t);

    const pad = { l: 58, r: 28, t: 30, b: 42 };
    const pw = Math.max(80, w - pad.l - pad.r);
    const ph = Math.max(80, h - pad.t - pad.b);

    const [yMin, yMax, yStep] = computeYRange(series, true);
    const n = pts.length;
    const sx = (i) => (n === 1 ? pad.l + pw / 2 : pad.l + (i / (n - 1)) * pw);
    const sy = (v) => pad.t + ph - ((v - yMin) / (yMax - yMin)) * ph;

    // Horizontal grid & clean rounded Y ticks
    ctx.font = `11px ${t.mono}`;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    const maxTicks = 8;
    const step = (yMax - yMin) / yStep > maxTicks ? yStep * 2 : yStep;
    for (let val = yMin; val <= yMax + step * 0.01; val += step) {
      const py = sy(val);
      if (py < pad.t - 2 || py > pad.t + ph + 2) continue;
      ctx.strokeStyle = t.grid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(pad.l, py);
      ctx.lineTo(pad.l + pw, py);
      ctx.stroke();
      ctx.fillStyle = t.muted;
      ctx.fillText(fmtNum(val, series.digits), pad.l - 8, py);
    }

    // Ideal range band (e.g. EUR 1.10-1.26)
    if (series.ref_band) {
      const yTop = Math.max(pad.t, sy(series.ref_band.high));
      const yBot = Math.min(pad.t + ph, sy(series.ref_band.low));
      if (yBot > yTop) {
        ctx.fillStyle = alpha(t.teal, 0.09);
        ctx.fillRect(pad.l, yTop, pw, yBot - yTop);
        ctx.strokeStyle = alpha(t.teal, 0.35);
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(pad.l, yTop); ctx.lineTo(pad.l + pw, yTop);
        ctx.moveTo(pad.l, yBot); ctx.lineTo(pad.l + pw, yBot);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = t.teal;
        ctx.font = `600 10.5px ${t.sans}`;
        ctx.textAlign = "right";
        ctx.fillText(series.ref_band.label, pad.l + pw - 6, yTop + 11);
      }
    }

    // Baseline noise tolerance band (around reference session)
    if (cmp && finite(cmp.ref_value) && finite(series.stable_tol) && !series.ref_band) {
      const bTop = Math.max(pad.t, sy(cmp.ref_value + series.stable_tol));
      const bBot = Math.min(pad.t + ph, sy(cmp.ref_value - series.stable_tol));
      if (bBot > bTop + 1) {
        ctx.fillStyle = alpha(t.slate, t.isDark ? 0.13 : 0.08);
        ctx.fillRect(pad.l, bTop, pw, bBot - bTop);
      }
      const refY = sy(cmp.ref_value);
      ctx.save();
      ctx.strokeStyle = alpha(t.slate, 0.45);
      ctx.setLineDash([3, 3]);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(pad.l, refY);
      ctx.lineTo(pad.l + pw, refY);
      ctx.stroke();
      ctx.restore();
    }

    // Reference warning/target line
    if (series.ref_line && finite(series.ref_line.value)) {
      const ry = sy(series.ref_line.value);
      if (ry >= pad.t - 2 && ry <= pad.t + ph + 2) {
        const refCol = series.ref_line.kind === "good" ? t.teal : t.amber;
        ctx.save();
        ctx.strokeStyle = alpha(refCol, 0.72);
        ctx.setLineDash([6, 4]);
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(pad.l, ry);
        ctx.lineTo(pad.l + pw, ry);
        ctx.stroke();
        ctx.restore();
        ctx.fillStyle = refCol;
        ctx.font = `600 10.5px ${t.sans}`;
        ctx.textAlign = "right";
        ctx.textBaseline = "bottom";
        ctx.fillText(series.ref_line.label, pad.l + pw - 4, ry - 4);
      }
    }

    // Subtle area fill beneath polyline
    if (n >= 2) {
      ctx.save();
      ctx.beginPath();
      pts.forEach((p, i) => {
        const x = sx(i), y = sy(p.value);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.lineTo(sx(n - 1), pad.t + ph);
      ctx.lineTo(sx(0), pad.t + ph);
      ctx.closePath();
      const grad = ctx.createLinearGradient(0, pad.t, 0, pad.t + ph);
      grad.addColorStop(0, alpha(lineColor, t.isDark ? 0.20 : 0.12));
      grad.addColorStop(1, alpha(lineColor, 0.01));
      ctx.fillStyle = grad;
      ctx.fill();
      ctx.restore();

      // Main trend line
      ctx.save();
      ctx.strokeStyle = lineColor;
      ctx.lineWidth = 2.4;
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.beginPath();
      pts.forEach((p, i) => {
        const x = sx(i), y = sy(p.value);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.restore();
    }

    // Axes lines
    ctx.strokeStyle = t.axis;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.l, pad.t);
    ctx.lineTo(pad.l, pad.t + ph);
    ctx.lineTo(pad.l + pw, pad.t + ph);
    ctx.stroke();

    // Check duplicate dates to decide whether to append #index on X labels
    const dateCounts = {};
    pts.forEach((p) => { dateCounts[p.short_date] = (dateCounts[p.short_date] || 0) + 1; });

    const pbSid = series.pb?.session_id;
    const showAllValueLabels = n <= 9;
    pts.forEach((p, i) => {
      const px = sx(i);
      const py = sy(p.value);
      const isPb = pbSid != null && p.session_id === pbSid && n >= 2;
      const isCur = Boolean(p.is_current);
      const isFlagged = Boolean(p.qc_flag);

      // Point marker
      if (isCur) {
        ctx.beginPath();
        ctx.arc(px, py, 8, 0, Math.PI * 2);
        ctx.fillStyle = alpha(lineColor, 0.16);
        ctx.fill();
      }
      ctx.beginPath();
      ctx.arc(px, py, isCur ? 5 : 4.2, 0, Math.PI * 2);
      ctx.fillStyle = isFlagged ? t.bg : (isCur ? lineColor : t.bg);
      ctx.fill();
      ctx.lineWidth = isCur ? 2.2 : 2;
      ctx.strokeStyle = isFlagged ? t.amber : lineColor;
      ctx.stroke();

      // Numeric label directly on chart
      if (showAllValueLabels || i === 0 || i === n - 1 || isPb) {
        const above = py > pad.t + 26;
        const ly = above ? py - 12 : py + 15;
        ctx.font = `${isCur ? "700" : "600"} 11px ${t.mono}`;
        ctx.fillStyle = isCur ? t.ink : t.ink2;
        ctx.textAlign = i === 0 && n > 1 ? "left" : (i === n - 1 && n > 1 ? "right" : "center");
        ctx.textBaseline = "middle";
        const tag = isPb && n >= 2 ? ` ★` : "";
        ctx.fillText(fmtNum(p.value, series.digits) + tag, px, ly);
      }

      // X-axis date ticks (thin out if many points)
      const step = n > 10 ? Math.ceil(n / 7) : 1;
      if (i % step === 0 || i === n - 1) {
        ctx.font = `${isCur ? "700" : "500"} 10.5px ${t.mono}`;
        ctx.fillStyle = isCur ? t.ink : t.muted;
        ctx.textAlign = i === 0 && n > 1 ? "left" : (i === n - 1 && n > 1 ? "right" : "center");
        ctx.textBaseline = "top";
        const xLabel = dateCounts[p.short_date] > 1 ? `${p.short_date} #${p.session_index}` : p.short_date;
        ctx.fillText(xLabel, px, pad.t + ph + 8);
      }

      // Hover hit target
      const prevPt = i > 0 ? pts[i - 1] : null;
      const diffPrev = prevPt ? p.value - prevPt.value : null;
      const diffBase = i > 0 ? p.value - pts[0].value : null;
      const uStr = series.unit === "%" ? " 百分点" : (series.unit ? " " + series.unit : "");
      const deltaLine = (lbl, dv) => dv == null ? "" : `<br>${lbl}：<b>${dv > 0 ? "+" : ""}${fmtNum(dv, series.digits)}${esc(uStr)}</b>`;
      hits.push({
        x: px,
        y: py,
        r: 12,
        sessionId: p.session_id,
        html: `<b>${esc(series.label)} · ${esc(p.test_date)}</b>${isCur ? "（当前场次）" : ""}`
          + `<br>实测值：<b>${esc(p.text)}</b>${isPb && n >= 2 ? " ★ 个人最佳" : ""}`
          + (p.side_note ? `<br>左右倾向：${esc(p.side_note)}` : "")
          + deltaLine("较上次", diffPrev)
          + deltaLine("较首次", diffBase)
          + (isFlagged ? `<br><span style="color:#f59e0b">提示：该场次有体重波动标记</span>` : "")
          + (!isCur && uiState.onSelectSession ? `<br><small style="opacity:.8">点击可切换查看该场详细报告</small>` : ""),
      });
    });

    // Top-left unit & legend cue
    ctx.font = `600 10.5px ${t.sans}`;
    ctx.fillStyle = t.muted;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    const unitNote = series.unit ? `单位：${series.unit}` : "无量纲比值";
    const dirNote = series.direction === "higher" ? "越高越好" : series.direction === "lower" ? "越低越好" : series.direction === "band" ? "区间内更佳" : "中性参考";
    ctx.fillText(`${unitNote} · ${dirNote}${n >= 2 ? " · ★ 个人最佳 · 灰带为正常波动容差" : ""}`, pad.l, 8);
  }

  function drawMiniChart(canvasOrId, series, opts = {}) {
    const cv = typeof canvasOrId === "string" ? document.getElementById(canvasOrId) : canvasOrId;
    if (!cv || !series || !series.points?.length) return;
    const forceLight = Boolean(opts.forceLight);
    const mode = opts.compareMode || uiState.compareMode;
    const env = setupCanvas(cv, opts.width || 280, opts.height || 104, forceLight);
    if (!env) return;
    const { ctx, w, h, t } = env;
    const pts = series.points;
    const n = pts.length;
    const cmp = getCmp(series, mode);
    const lineColor = statusColor(cmp?.status || "stable", t);

    const pad = { l: 14, r: 14, t: 22, b: 22 };
    const pw = Math.max(40, w - pad.l - pad.r);
    const ph = Math.max(32, h - pad.t - pad.b);
    const [yMin, yMax] = computeYRange(series, false);
    const sx = (i) => (n === 1 ? pad.l + pw / 2 : pad.l + (i / (n - 1)) * pw);
    const sy = (v) => pad.t + ph - ((v - yMin) / (yMax - yMin)) * ph;

    // Subtle baseline dashed line
    if (pts.length >= 2) {
      const y0 = sy(pts[0].value);
      ctx.save();
      ctx.strokeStyle = alpha(t.slate, 0.25);
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(pad.l, y0);
      ctx.lineTo(pad.l + pw, y0);
      ctx.stroke();
      ctx.restore();
    }

    // Optional reference line if inside visible Y range
    if (series.ref_line && finite(series.ref_line.value)) {
      const ry = sy(series.ref_line.value);
      if (ry >= pad.t && ry <= pad.t + ph) {
        ctx.save();
        ctx.strokeStyle = alpha(t.amber, 0.45);
        ctx.setLineDash([4, 3]);
        ctx.beginPath();
        ctx.moveTo(pad.l, ry);
        ctx.lineTo(pad.l + pw, ry);
        ctx.stroke();
        ctx.restore();
      }
    }

    if (n >= 2) {
      ctx.save();
      ctx.beginPath();
      pts.forEach((p, i) => (i === 0 ? ctx.moveTo(sx(i), sy(p.value)) : ctx.lineTo(sx(i), sy(p.value))));
      ctx.lineTo(sx(n - 1), pad.t + ph);
      ctx.lineTo(sx(0), pad.t + ph);
      ctx.closePath();
      ctx.fillStyle = alpha(lineColor, t.isDark ? 0.14 : 0.08);
      ctx.fill();
      ctx.restore();

      ctx.strokeStyle = lineColor;
      ctx.lineWidth = 2;
      ctx.lineJoin = "round";
      ctx.beginPath();
      pts.forEach((p, i) => (i === 0 ? ctx.moveTo(sx(i), sy(p.value)) : ctx.lineTo(sx(i), sy(p.value))));
      ctx.stroke();
    }

    // Draw dots & start/end labels
    pts.forEach((p, i) => {
      const px = sx(i), py = sy(p.value);
      const isLast = i === n - 1;
      ctx.beginPath();
      ctx.arc(px, py, isLast ? 3.8 : 2.8, 0, Math.PI * 2);
      ctx.fillStyle = isLast ? lineColor : t.bg;
      ctx.fill();
      ctx.strokeStyle = lineColor;
      ctx.lineWidth = 1.6;
      ctx.stroke();
    });

    ctx.font = `600 10px ${t.mono}`;
    ctx.fillStyle = t.muted;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillText(`${pts[0].short_date} · ${fmtNum(pts[0].value, series.digits)}`, pad.l, 5);

    if (n >= 2) {
      ctx.fillStyle = t.ink;
      ctx.textAlign = "right";
      ctx.fillText(`${pts[n - 1].short_date} · ${fmtNum(pts[n - 1].value, series.digits)}`, pad.l + pw, 5);
    }

    ctx.font = `10px ${t.sans}`;
    ctx.fillStyle = t.muted;
    ctx.textAlign = "left";
    ctx.textBaseline = "bottom";
    ctx.fillText(series.trend_label || "", pad.l, h - 3);
    if (series.pb) {
      ctx.textAlign = "right";
      ctx.fillText(`最佳 ${series.pb.text}`, pad.l + pw, h - 3);
    }
  }

  function renderHighlightList(items, isUp, modeLabel) {
    if (!items.length) {
      const emptyMsg = isUp
        ? `对比${modeLabel}，暂无超出正常波动幅度的明显进步项。`
        : `对比${modeLabel}，未见明显退步或恶化项，状态保持稳健。`;
      return `<p class="pr-empty-note">${esc(emptyMsg)}</p>`;
    }
    return items.map((item) => {
      const meta = STATUS_META[item.status] || STATUS_META.stable;
      return `<button type="button" class="pr-hi-item ${meta.cls}" data-pr-pick="${esc(item.key)}">
        <div class="pr-hi-top">
          <strong>${esc(item.label)}</strong>
          <span class="pr-tag ${meta.cls}">${meta.icon} ${esc(item.status_label)}${item.is_pb ? " · 新高" : ""}</span>
        </div>
        <div class="pr-hi-nums mono">
          <span>${esc(item.before_text)}</span>
          <span class="pr-arrow" aria-hidden="true">→</span>
          <b>${esc(item.now_text)}</b>
          <em class="pr-delta ${meta.cls}">${esc(item.delta_text)}${finite(item.delta_pct) ? ` (${item.delta_pct > 0 ? "+" : ""}${item.delta_pct}%)` : ""}</em>
        </div>
        <p class="pr-hi-note">${esc(item.note)}${item.side_note ? `（本次：${esc(item.side_note)}）` : ""}</p>
      </button>`;
    }).join("");
  }

  function renderLedgerTable(report, filteredSeries) {
    const sessions = report.sessions || [];
    const shownSessions = sessions.slice(-6); // keep readable; latest 6 sessions
    const rows = filteredSeries.filter((s) => s.points.length >= 1);
    if (!rows.length) return "";
    const mode = uiState.compareMode;

    return `<section class="pr-card pr-ledger-card">
      <div class="pr-card-head">
        <div>
          <h3>历次测试明细对照表</h3>
          <span class="pr-sub">横向浏览每次导入记录的变化${sessions.length > 6 ? `（共 ${sessions.length} 场，表格展示最近 6 场）` : ""} · 加粗项为个人最佳</span>
        </div>
      </div>
      <div class="pr-table-wrap" tabindex="0" role="region" aria-label="历次测试明细对照表">
        <table class="pr-table">
          <thead>
            <tr>
              <th scope="col">能力指标</th>
              ${shownSessions.map((s) => `<th scope="col">${esc(s.short_date)}${s.is_current ? "<em>本次</em>" : ""}${s.mass_drift ? "<em>波动</em>" : ""}</th>`).join("")}
              <th scope="col">${mode === "prev" ? "较上次变化" : "较首次变化"}</th>
              <th scope="col">个人最佳</th>
            </tr>
          </thead>
          <tbody>
            ${rows.map((s) => {
              const bySid = Object.fromEntries(s.points.map((p) => [p.session_id, p]));
              const cmp = getCmp(s, mode);
              const meta = cmp ? (STATUS_META[cmp.status] || STATUS_META.stable) : null;
              const pbSid = s.pb?.session_id;
              return `<tr data-pr-pick="${esc(s.key)}" class="${s.key === uiState.selectedKey ? "is-selected" : ""}">
                <th scope="row">
                  <span>${esc(s.label)}</span>
                  <small>${esc(s.category_label)}${s.unit ? " · " + esc(s.unit) : ""}</small>
                </th>
                ${shownSessions.map((sess) => {
                  const pt = bySid[sess.session_id];
                  if (!pt) return `<td class="mono is-miss">—</td>`;
                  const isPb = pbSid != null && pt.session_id === pbSid && s.point_count >= 2;
                  return `<td class="mono${isPb ? " is-pb" : ""}${sess.is_current ? " is-cur" : ""}">${esc(fmtNum(pt.value, s.digits))}${isPb ? " ★" : ""}</td>`;
                }).join("")}
                <td class="mono">${cmp ? `<span class="pr-cell-delta ${meta.cls}">${meta.icon} ${esc(cmp.delta_text)}</span>` : "—"}</td>
                <td class="mono">${s.pb ? esc(s.pb.text) : "—"}</td>
              </tr>`;
            }).join("")}
          </tbody>
        </table>
      </div>
    </section>`;
  }

  const QUICK_VERDICT_LABEL = {
    improved: "进步",
    slight_up: "微升",
    stable: "稳定",
    mixed: "有升有降",
    caution: "略回落",
    regressed: "退步",
  };

  function renderQuickJumpBar(report, state) {
    const roster = state?.squad?.roster || [];
    const multiPeers = roster.filter((row) => (
      row?.athlete?.id
      && row.athlete.id !== report.athlete_id
      && row.progress_summary
      && row.progress_summary.session_count >= 2
      && row.progress_summary.verdict_key !== "single"
    ));
    if (!multiPeers.length || !uiState.onSelectAthlete) return "";
    return `<section class="pr-card pr-quick-card">
      <div class="pr-card-head">
        <div>
          <h3>队内已有多次追踪记录的队员</h3>
          <span class="pr-sub">点击下方队员，立即查看多场次折线图与进步/退步分析</span>
        </div>
        <span class="pr-count">${multiPeers.length} 人</span>
      </div>
      <div class="pr-quick-bar">
        ${multiPeers.map((row) => {
          const ps = row.progress_summary;
          const vMeta = VERDICT_META[ps.verdict_key] || VERDICT_META.stable;
          const vText = QUICK_VERDICT_LABEL[ps.verdict_key] || ps.verdict_label || "多次记录";
          return `<button type="button" class="pr-quick-pill ${vMeta.cls}" data-pr-athlete="${esc(row.athlete.id)}">
            <strong>${esc(row.athlete.name)}</strong>
            <span class="mono">${ps.session_count}次 · ${vMeta.icon} ${esc(vText)}</span>
          </button>`;
        }).join("")}
      </div>
    </section>`;
  }

  function renderSingleSession(report, state) {
    const first = report.comparisons?.first || {};
    const allItems = report.series || [];
    const multiSessions = (report.session_count || 0) >= 2 && (report.sessions || []).length >= 2;
    return `<section class="pr-hero is-single">
      <div class="pr-hero-main">
        <div class="pr-hero-badges">
          <span class="pr-verdict is-single">● ${esc(first.verdict_label || "已建个人基线")}</span>
          <span class="pr-span">${esc(report.date_range_text || "单次测试")}</span>
        </div>
        <h3 class="pr-headline">${esc(first.headline || "当前仅有单次测试记录，待复测对比")}</h3>
        <p class="pr-narrative">${esc(first.narrative || "下次导入同队员复测数据后，此处会自动绘制多场次折线图与进步/退步报表。")}</p>
      </div>
      <div class="pr-hero-actions">
        <button type="button" class="btn btn-primary" data-pr-retest>立即录入复测</button>
      </div>
    </section>
    ${renderQuickJumpBar(report, state)}
    ${allItems.length ? `<section class="pr-card">
      <div class="pr-card-head">
        <div>
          <h3>当前已建档的基线成绩（${allItems.length} 项）</h3>
          <span class="pr-sub">下一次复测同项目后，系统将自动以这批数据为起点计算变化幅度与折线趋势</span>
        </div>
      </div>
      <div class="pr-baseline-grid">
        ${allItems.map((s) => `<div class="pr-base-tile">
          <span>${esc(s.label)}</span>
          <strong class="mono">${esc(s.latest_text)}</strong>
          <small>${esc(s.category_label)}${multiSessions && s.latest_date ? " · " + esc(s.latest_date.slice(5)) : ""}${s.latest_side_note ? " · " + esc(s.latest_side_note) : ""}</small>
          ${s.benchmark_hint ? `<small class="pr-base-ref">${esc(s.benchmark_hint)}</small>` : ""}
        </div>`).join("")}
      </div>
    </section>` : ""}
    ${multiSessions ? renderLedgerTable(report, allItems) : ""}`;
  }

  function renderStaleBackendNotice(offline) {
    const msg = offline
      ? "当前离线副本由旧版本导出，未包含「成长变化」数据。请打开新版桌面工作台后重新导出离线网页。"
      : "当前连接的是旧版后台服务进程，尚未启用「成长变化」数据接口。请关闭所有旧工作台窗口后，重新双击「力台数据解读工作台」或「启动工作台.bat」即可自动启用最新版。";
    return `<section class="pr-card pr-stale-card">
      <div class="pr-card-head">
        <div>
          <h3>需要更新至新版后台服务</h3>
          <span class="pr-sub">${esc(msg)}</span>
        </div>
        ${offline ? "" : `<button type="button" class="btn btn-sm btn-primary" data-pr-reload>重新连接</button>`}
      </div>
    </section>`;
  }

  function render(state) {
    const container = document.getElementById("view-progress");
    if (!container) return;
    const record = state?.analysis;
    const report = record?.progress_report;
    uiState.lastState = state || null;
    uiState.lastRecord = record || null;

    if (!report) {
      if (record?.athlete?.id) {
        const apiClient = typeof window !== "undefined" ? window.WorkbenchAPI : null;
        if (apiClient && !apiClient.offline && typeof apiClient.getAthleteProgress === "function") {
          const seq = ++uiState.fetchSeq;
          container.innerHTML = `<section class="pr-card"><p class="pr-empty-note">正在读取该队员的成长变化追踪数据…</p></section>`;
          apiClient.getAthleteProgress(record.athlete.id, record.session_id).then((res) => {
            if (seq !== uiState.fetchSeq || uiState.lastRecord !== record) return;
            if (res?.ok && res.data && typeof res.data.session_count === "number") {
              record.progress_report = res.data;
              render(state);
            } else {
              container.innerHTML = renderStaleBackendNotice(false);
              bindContainerEvents(container);
            }
          }).catch(() => {
            if (seq !== uiState.fetchSeq || uiState.lastRecord !== record) return;
            container.innerHTML = renderStaleBackendNotice(false);
            bindContainerEvents(container);
          });
          return;
        }
        container.innerHTML = renderStaleBackendNotice(Boolean(apiClient?.offline));
        bindContainerEvents(container);
        return;
      }
      container.innerHTML = `<section class="pr-card"><p class="pr-empty-note">当前队员暂无可用于追踪变化的测试记录。</p></section>`;
      return;
    }

    if (!report.session_count) {
      container.innerHTML = `<section class="pr-card"><p class="pr-empty-note">当前队员暂无可用于追踪变化的测试记录。</p></section>`;
      return;
    }

    if (report.athlete_id && report.athlete_id !== uiState.lastAthleteId) {
      uiState.lastAthleteId = report.athlete_id;
      uiState.category = "all";
      uiState.selectedKey = null;
    }

    if (!report.has_trend) {
      container.innerHTML = renderSingleSession(report, state);
      bindContainerEvents(container);
      return;
    }

    const mode = uiState.compareMode;
    const summary = report.comparisons?.[mode] || report.comparisons?.first;
    const vMeta = VERDICT_META[summary.verdict_key] || VERDICT_META.stable;
    const c = summary.counts || {};
    const upTotal = (c.improved || 0) + (c.slight_up || 0);
    const downTotal = (c.regressed || 0) + (c.slight_down || 0);

    // Filter series by selected category
    const allSeries = report.series || [];
    const multiSeries = allSeries.filter((s) => s.point_count >= 2);
    const filtered = uiState.category === "all"
      ? allSeries
      : allSeries.filter((s) => s.category === uiState.category);
    const filteredMulti = filtered.filter((s) => s.point_count >= 2);

    // Keep selected metric valid within the active category filter
    if (!filteredMulti.some((s) => s.key === uiState.selectedKey)) {
      const def = filteredMulti.find((s) => s.key === report.default_metric_key) || filteredMulti[0] || (uiState.category === "all" ? multiSeries[0] : null);
      uiState.selectedKey = def ? def.key : null;
    }
    const active = filteredMulti.find((s) => s.key === uiState.selectedKey) || (uiState.category === "all" ? multiSeries[0] : null);
    const activeCmp = active ? getCmp(active, mode) : null;
    const activeMeta = activeCmp ? (STATUS_META[activeCmp.status] || STATUS_META.stable) : STATUS_META.stable;

    container.innerHTML = `
      <section class="pr-hero ${vMeta.cls}">
        <div class="pr-hero-main">
          <div class="pr-hero-badges">
            <span class="pr-verdict ${vMeta.cls}">${vMeta.icon} ${esc(summary.verdict_label)}</span>
            <span class="pr-span">${esc(report.date_range_text)}</span>
            ${report.current_protocol_label ? `<span class="pr-proto">当前测法：${esc(report.current_protocol_label)}</span>` : ""}
          </div>
          <h3 class="pr-headline">${esc(summary.headline)}</h3>
          <p class="pr-narrative">${esc(summary.narrative)}</p>
        </div>
        <div class="pr-hero-side">
          <div class="pr-seg" role="group" aria-label="选择对比基准">
            <button type="button" data-pr-mode="first" aria-pressed="${mode === "first"}">对比首次基线</button>
            <button type="button" data-pr-mode="prev" aria-pressed="${mode === "prev"}">对比上次复测</button>
          </div>
          <div class="pr-export-row">
            <button type="button" class="btn btn-sm" id="btn-progress-print">打印 / 存为 PDF</button>
            <button type="button" class="btn btn-sm btn-primary" id="btn-progress-png">导出变化报表长图</button>
          </div>
        </div>
      </section>

      <div class="pr-kpi-strip">
        <div class="pr-kpi">
          <span>累计导入</span>
          <strong class="mono">${report.session_count} 次</strong>
          <small>${report.span_days > 0 ? `跨度 ${report.span_days} 天` : "同日多次复测"}</small>
        </div>
        <div class="pr-kpi is-up">
          <span>进步 / 提升</span>
          <strong class="mono">${upTotal} 项</strong>
          <small>${c.new_pb ? `其中 ${c.new_pb} 项创个人新高` : `对比${summary.ref_label}`}</small>
        </div>
        <div class="pr-kpi is-stable">
          <span>基本稳定</span>
          <strong class="mono">${c.stable || 0} 项</strong>
          <small>处于正常日间波动内</small>
        </div>
        <div class="pr-kpi ${downTotal > 0 ? "is-down" : ""}">
          <span>退步 / 需关注</span>
          <strong class="mono">${downTotal} 项</strong>
          <small>${c.regressed ? `${c.regressed} 项明显退步` : downTotal ? "小幅回落需跟踪" : "未见明显退步"}</small>
        </div>
      </div>

      ${report.protocol_notes?.length ? `<div class="pr-notice">${report.protocol_notes.map((n) => `<span>${esc(n)}</span>`).join("")}</div>` : ""}

      <section class="pr-card pr-focus-card">
        <div class="pr-focus-toolbar">
          <div class="pr-cats" role="group" aria-label="按能力分类筛选指标">
            <button type="button" data-pr-cat="all" aria-pressed="${uiState.category === "all"}">全部关键项</button>
            ${(report.categories || []).map((cat) => `<button type="button" data-pr-cat="${esc(cat.key)}" aria-pressed="${uiState.category === cat.key}">${esc(cat.label)}</button>`).join("")}
          </div>
          <div class="pr-metric-chips" aria-label="切换重点折线图指标">
            ${filteredMulti.map((s) => {
              const sc = getCmp(s, mode);
              const sm = sc ? (STATUS_META[sc.status] || STATUS_META.stable) : STATUS_META.stable;
              return `<button type="button" class="pr-chip ${sm.cls}" data-pr-pick="${esc(s.key)}" aria-pressed="${s.key === active?.key}">${esc(s.short_label)}</button>`;
            }).join("")}
          </div>
        </div>

        ${active ? `<div class="pr-focus-head">
          <div>
            <h3>${esc(active.label)} · 多场次变化曲线</h3>
            <span class="pr-sub">${esc(active.category_label)} · 共 ${active.point_count} 次有效同测法记录 · 走势：${esc(active.trend_label)}${active.excluded_protocol_count ? ` · 另有 ${active.excluded_protocol_count} 场不同测法未混入` : ""}</span>
            ${active.benchmark_hint ? `<span class="pr-benchmark-pill">${esc(active.benchmark_hint)}</span>` : ""}
          </div>
          ${activeCmp ? `<span class="pr-tag ${activeMeta.cls}">${activeMeta.icon} ${esc(activeCmp.status_label)} · ${esc(formatDeltaWithPct(activeCmp))}</span>` : ""}
        </div>
        <div class="pr-stat-bar">
          <div><span>首次记录 (${esc(active.points[0].short_date)})</span><strong class="mono">${esc(active.points[0].text)}</strong></div>
          <div><span>上次测试 (${esc(active.points.length >= 2 ? active.points[active.points.length - 2].short_date : "—")})</span><strong class="mono">${esc(active.points.length >= 2 ? active.points[active.points.length - 2].text : "—")}</strong></div>
          <div><span>本次实测 (${esc(active.points[active.points.length - 1].short_date)})</span><strong class="mono">${esc(active.latest_text)}</strong></div>
          <div><span>个人最佳 (${esc(active.pb ? active.pb.date.slice(5) : "—")})</span><strong class="mono">${esc(active.pb ? active.pb.text : "—")}</strong></div>
          <div><span>${mode === "prev" ? "较上次变化" : "较首次变化"}</span><strong class="mono ${activeMeta.cls}">${esc(activeCmp ? activeCmp.delta_text : "—")}</strong></div>
        </div>
        <div class="pr-focus-canvas-wrap"><canvas id="chart-progress-focus"></canvas></div>
        <div class="pr-focus-foot">
          ${activeCmp && (activeCmp.status === "regressed" || activeCmp.status === "slight_down")
            ? `<span><b>教练提示：</b>${esc(active.action_down)}</span>`
            : activeCmp && (activeCmp.status === "improved" || activeCmp.status === "slight_up")
              ? `<span><b>教练提示：</b>${esc(active.action_up)}</span>`
              : `<span><b>教练提示：</b>该项目前处于个人常态波动区间内，持续记录复测即可观察中长期变化。</span>`}
          ${active.pb ? `<span class="pr-pb-note">${esc(active.pb.gap_text)}</span>` : ""}
        </div>` : `<p class="pr-empty-note">当前分类下暂无 2 次以上的同测法数据可绘制折线图。</p>`}
      </section>

      <div class="pr-hi-grid">
        <section class="pr-card">
          <div class="pr-card-head">
            <div>
              <h3>▲ 进步亮点</h3>
              <span class="pr-sub">点击任意项可切换上方折线图</span>
            </div>
            <span class="pr-count is-up">${summary.highlights_up.length} 项</span>
          </div>
          <div class="pr-hi-list">${renderHighlightList(summary.highlights_up, true, summary.ref_label)}</div>
        </section>

        <section class="pr-card">
          <div class="pr-card-head">
            <div>
              <h3>▼ 回落与关注</h3>
              <span class="pr-sub">按退步幅度与落地安全风险优先排序</span>
            </div>
            <span class="pr-count ${summary.highlights_down.length ? "is-down" : "is-stable"}">${summary.highlights_down.length} 项</span>
          </div>
          <div class="pr-hi-list">${renderHighlightList(summary.highlights_down, false, summary.ref_label)}</div>
        </section>
      </div>

      ${filteredMulti.length ? `<section class="pr-card">
        <div class="pr-card-head">
          <div>
            <h3>全指标趋势一览（${filteredMulti.length} 项）</h3>
            <span class="pr-sub">一屏扫完各维度的走向，点击任意小图可切换上方大图查看详情</span>
          </div>
        </div>
        <div class="pr-mini-grid">
          ${filteredMulti.map((s) => {
            const sc = getCmp(s, mode);
            const sm = sc ? (STATUS_META[sc.status] || STATUS_META.stable) : STATUS_META.stable;
            return `<button type="button" class="pr-mini-card${s.key === active?.key ? " is-active" : ""}" data-pr-pick="${esc(s.key)}">
              <div class="pr-mini-top">
                <strong>${esc(s.short_label)}</strong>
                <span class="pr-mini-delta ${sm.cls}">${sm.icon} ${esc(sc ? sc.delta_text : "—")}</span>
              </div>
              <div class="pr-mini-canvas-wrap"><canvas data-pr-mini="${esc(s.key)}"></canvas></div>
            </button>`;
          }).join("")}
        </div>
      </section>` : ""}

      ${renderLedgerTable(report, filtered)}
    `;

    bindContainerEvents(container);
    drawAllCanvases(report, active, filteredMulti);
  }

  function drawAllCanvases(report, active, filteredMulti) {
    if (!report || !report.has_trend) return;
    if (active) {
      drawFocusChart("chart-progress-focus", active, { compareMode: uiState.compareMode });
    }
    for (const s of filteredMulti || []) {
      const cv = document.querySelector(`canvas[data-pr-mini="${CSS.escape ? CSS.escape(s.key) : s.key}"]`);
      if (cv) drawMiniChart(cv, s, { compareMode: uiState.compareMode });
    }
  }

  function redraw(state) {
    const record = state?.analysis || uiState.lastRecord;
    const report = record?.progress_report;
    if (!report || !report.has_trend) return;
    const allSeries = report.series || [];
    const filtered = uiState.category === "all" ? allSeries : allSeries.filter((s) => s.category === uiState.category);
    const filteredMulti = filtered.filter((s) => s.point_count >= 2);
    const active = allSeries.find((s) => s.key === uiState.selectedKey) || filteredMulti[0];
    drawAllCanvases(report, active, filteredMulti);
  }

  function bindContainerEvents(container) {
    if (uiState.bound) return;
    uiState.bound = true;
    container.addEventListener("click", (e) => {
      const modeBtn = e.target.closest("[data-pr-mode]");
      if (modeBtn) {
        uiState.compareMode = modeBtn.dataset.prMode;
        if (uiState.lastRecord) render(uiState.lastState || { analysis: uiState.lastRecord });
        return;
      }
      const catBtn = e.target.closest("[data-pr-cat]");
      if (catBtn) {
        uiState.category = catBtn.dataset.prCat;
        if (uiState.lastRecord) render(uiState.lastState || { analysis: uiState.lastRecord });
        return;
      }
      const pickEl = e.target.closest("[data-pr-pick]");
      if (pickEl) {
        uiState.selectedKey = pickEl.dataset.prPick;
        if (uiState.lastRecord) {
          render(uiState.lastState || { analysis: uiState.lastRecord });
          const focusEl = container.querySelector(".pr-focus-card");
          if (focusEl && !e.target.closest(".pr-focus-card") && typeof focusEl.scrollIntoView === "function") {
            focusEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
          }
        }
        return;
      }
      const athBtn = e.target.closest("[data-pr-athlete]");
      if (athBtn) {
        if (uiState.onSelectAthlete) uiState.onSelectAthlete(athBtn.dataset.prAthlete);
        return;
      }
      if (e.target.closest("[data-pr-reload]")) {
        if (typeof window !== "undefined" && window.location) window.location.reload();
        return;
      }
      if (e.target.closest("[data-pr-retest]")) {
        if (uiState.onRetest) uiState.onRetest();
        return;
      }
      if (e.target.closest("#btn-progress-print")) {
        redraw();
        if (typeof window !== "undefined" && typeof window.print === "function") window.print();
        return;
      }
      if (e.target.closest("#btn-progress-png")) {
        if (uiState.lastRecord) exportProgressPng(uiState.lastRecord, uiState.compareMode);
      }
    });
  }

  function exportProgressPng(record, compareMode = "first") {
    const report = record?.progress_report;
    if (!report || !report.has_trend) throw new Error("需要至少两次同测法记录才能导出变化报表");
    const summary = report.comparisons?.[compareMode] || report.comparisons?.first;
    const t = readTokens(true);

    const width = 760;
    const padX = 28;
    const innerW = width - padX * 2;
    const sheet = document.createElement("canvas");
    const scratch = sheet.getContext("2d");
    const ops = [];
    let y = 26;

    function wrapLines(text, maxW, font) {
      scratch.font = font;
      const lines = [];
      let cur = "";
      for (const ch of String(text || "")) {
        if (scratch.measureText(cur + ch).width > maxW) {
          lines.push(cur);
          cur = ch;
        } else {
          cur += ch;
        }
      }
      if (cur) lines.push(cur);
      return lines;
    }

    function addText(text, size, color, bold = false, x = padX, maxW = innerW) {
      const font = `${bold ? "700" : "400"} ${size}px ${t.sans}`;
      const lines = wrapLines(text, maxW, font);
      for (const line of lines) {
        ops.push({ type: "text", x, y, line, font, color });
        y += Math.ceil(size * 1.48);
      }
      y += 4;
    }

    const ath = record.athlete || {};
    addText([ath.name, ath.jersey, ath.team, report.date_range_text].filter(Boolean).join("  ·  "), 13, t.muted, true);
    addText(`成长变化追踪报表（${compareMode === "prev" ? "对比上次复测" : "对比首次基线"}）`, 22, t.ink, true);

    // Verdict box
    const boxTop = y + 4;
    const vCol = statusColor(
      summary.verdict_key === "improved" || summary.verdict_key === "slight_up" ? "improved"
        : summary.verdict_key === "regressed" ? "regressed"
          : summary.verdict_key === "mixed" || summary.verdict_key === "caution" ? "slight_down" : "stable",
      t
    );
    const hlLines = wrapLines(`${summary.verdict_label} — ${summary.headline}`, innerW - 28, `700 15px ${t.sans}`);
    const narLines = wrapLines(summary.narrative, innerW - 28, `400 13px ${t.sans}`);
    const boxH = 22 + hlLines.length * 22 + narLines.length * 20;
    ops.push({ type: "box", x: padX, y: boxTop, w: innerW, h: boxH, fill: t.subtle, stroke: t.border, bar: vCol });
    let by = boxTop + 12;
    for (const line of hlLines) {
      ops.push({ type: "text", x: padX + 16, y: by, line, font: `700 15px ${t.sans}`, color: vCol });
      by += 22;
    }
    for (const line of narLines) {
      ops.push({ type: "text", x: padX + 16, y: by, line, font: `400 13px ${t.sans}`, color: t.ink2 });
      by += 20;
    }
    y = boxTop + boxH + 14;

    // Two-column highlights
    const colW = (innerW - 16) / 2;
    const ups = summary.highlights_up.slice(0, 3);
    const downs = summary.highlights_down.slice(0, 3);
    const maxRows = Math.max(ups.length, downs.length, 1);
    const hiTop = y;
    const hiH = 32 + maxRows * 38;
    ops.push({ type: "box", x: padX, y: hiTop, w: colW, h: hiH, fill: "#ffffff", stroke: t.border, bar: t.teal });
    ops.push({ type: "box", x: padX + colW + 16, y: hiTop, w: colW, h: hiH, fill: "#ffffff", stroke: t.border, bar: downs.length ? t.crimson : t.slate });
    ops.push({ type: "text", x: padX + 14, y: hiTop + 10, line: `▲ 进步亮点（${ups.length} 项）`, font: `700 13px ${t.sans}`, color: t.teal });
    ops.push({ type: "text", x: padX + colW + 30, y: hiTop + 10, line: `▼ 回落与关注（${downs.length} 项）`, font: `700 13px ${t.sans}`, color: downs.length ? t.crimson : t.muted });

    if (!ups.length) {
      ops.push({ type: "text", x: padX + 14, y: hiTop + 36, line: "暂无明显超波动带进步项", font: `400 12px ${t.sans}`, color: t.muted });
    } else {
      ups.forEach((u, idx) => {
        const ry = hiTop + 34 + idx * 36;
        ops.push({ type: "text", x: padX + 14, y: ry, line: `${u.label}${u.is_pb ? " ★新高" : ""}`, font: `600 12.5px ${t.sans}`, color: t.ink });
        ops.push({ type: "text", x: padX + 14, y: ry + 16, line: `${u.before_text} → ${u.now_text}（${u.delta_text}）`, font: `600 11.5px ${t.mono}`, color: t.teal });
      });
    }
    if (!downs.length) {
      ops.push({ type: "text", x: padX + colW + 30, y: hiTop + 36, line: "未见明显退步项，保持节奏", font: `400 12px ${t.sans}`, color: t.muted });
    } else {
      downs.forEach((d, idx) => {
        const ry = hiTop + 34 + idx * 36;
        ops.push({ type: "text", x: padX + colW + 30, y: ry, line: d.label, font: `600 12.5px ${t.sans}`, color: t.ink });
        ops.push({ type: "text", x: padX + colW + 30, y: ry + 16, line: `${d.before_text} → ${d.now_text}（${d.delta_text}）`, font: `600 11.5px ${t.mono}`, color: d.status === "regressed" ? t.crimson : t.amber });
      });
    }
    y = hiTop + hiH + 16;

    // Top 4-6 key trend charts in 2-column grid
    const chartSeries = (report.series || []).filter((s) => s.point_count >= 2 && s.direction !== "neutral").slice(0, 6);
    if (chartSeries.length) {
      addText("重点能力变化折线图", 15, t.ink, true);
      const cellW = Math.floor((innerW - 14) / 2);
      const cellH = 148;
      for (let i = 0; i < chartSeries.length; i += 2) {
        for (let col = 0; col < 2; col++) {
          const s = chartSeries[i + col];
          if (!s) continue;
          const cx = padX + col * (cellW + 14);
          const sc = getCmp(s, compareMode);
          const sCol = statusColor(sc?.status || "stable", t);
          ops.push({ type: "box", x: cx, y, w: cellW, h: cellH, fill: "#ffffff", stroke: t.border });
          ops.push({ type: "text", x: cx + 10, y: y + 8, line: s.label, font: `700 12px ${t.sans}`, color: t.ink });
          if (sc) {
            ops.push({ type: "text", x: cx + 10, y: y + 25, line: `${sc.status_label} · ${sc.delta_text}`, font: `600 11px ${t.mono}`, color: sCol });
          }
          const frame = document.createElement("div");
          const cv = document.createElement("canvas");
          frame.appendChild(cv);
          drawMiniChart(cv, s, { width: cellW - 16, height: cellH - 46, forceLight: true, compareMode });
          ops.push({ type: "canvas", canvas: cv, x: cx + 8, y: y + 42, w: cellW - 16, h: cellH - 46 });
        }
        y += cellH + 12;
      }
    }

    // Footer
    y += 4;
    ops.push({ type: "text", x: padX, y, line: `跃力维度 · 力台数据工作台 · 成长变化追踪报表 · ${report.current_protocol_label || "多场次记录"}`, font: `400 11px ${t.sans}`, color: t.muted });
    y += 22;

    sheet.width = width * 2;
    sheet.height = Math.ceil(y + 12) * 2;
    const ctx = sheet.getContext("2d");
    ctx.scale(2, 2);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, width, sheet.height / 2);
    ctx.fillStyle = "#1e293b";
    ctx.fillRect(0, 0, width, 3);
    ctx.fillStyle = "#e67617";
    ctx.fillRect(0, 0, 120, 3);
    ctx.textBaseline = "top";

    for (const op of ops) {
      if (op.type === "box") {
        ctx.fillStyle = op.fill;
        ctx.fillRect(op.x, op.y, op.w, op.h);
        ctx.strokeStyle = op.stroke;
        ctx.lineWidth = 1;
        ctx.strokeRect(op.x, op.y, op.w, op.h);
        if (op.bar) {
          ctx.fillStyle = op.bar;
          ctx.fillRect(op.x, op.y, 4, op.h);
        }
      } else if (op.type === "text") {
        ctx.font = op.font;
        ctx.fillStyle = op.color;
        ctx.fillText(op.line, op.x, op.y);
      } else if (op.type === "canvas") {
        ctx.drawImage(op.canvas, op.x, op.y, op.w, op.h);
      }
    }

    const link = document.createElement("a");
    link.download = [ath.name || "运动员", record.test_date || "", "成长变化报表"]
      .filter(Boolean).join("_").replace(/[\\/:*?"<>|]/g, "_").slice(0, 140) + ".png";
    link.href = sheet.toDataURL("image/png");
    if (!link.href.startsWith("data:image/png")) throw new Error("报表图片生成失败");
    link.click();
  }

  function init(options = {}) {
    uiState.onSelectSession = options.onSelectSession || null;
    uiState.onSelectAthlete = options.onSelectAthlete || null;
    uiState.onRetest = options.onRetest || null;
  }

  const api = {
    init,
    render,
    redraw,
    drawFocusChart,
    drawMiniChart,
    exportProgressPng,
    computeYRange,
  };

  if (typeof window !== "undefined") window.ProgressReport = api;
  if (typeof module === "object" && module.exports) module.exports = api;
})();

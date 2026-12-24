/* The two radars and the narrative share a single interpretation of each value. */
(function () {
  "use strict";
  const names = {
    imtp: ["IMTP", "等长大腿中段拉"], rsi: ["RSI", "30 cm 跌落跳反应力量"],
    eur: ["EUR", "下蹲借力比（CMJ / SJ）"], hip: ["髋伸等长", "髋伸等长峰值力"],
    sj: ["SJ", "静蹲跳高度"], single: ["单 / 双脚", "单脚与双脚 CMJ 高度比"],
    ankle: ["踝伸等长", "踝伸等长峰值力"], press: ["俯卧手压", "俯卧手压净峰值力"],
    tts: ["30 cm 站稳", "30 cm 单腿落地稳定时间"], pull: ["单腿 IMTP", "单腿 IMTP 峰值力对称率"],
    push: ["CMJ 峰值力", "双脚 CMJ 两板向心峰值力对称率"], height: ["单腿跳高", "单腿 CMJ 高度对称率"],
    // Extended selectable coach metrics (Fan Teacher / S&C multi-sport pool)
    dsi: ["DSI", "动态力量指数（CMJ峰力 / IMTP）"],
    cmj: ["CMJ 跳高", "双脚叉腰下蹲跳高度"],
    cmj_pf: ["相对峰力", "CMJ 起跳相对峰值力"],
    power: ["相对功率", "CMJ 起跳相对峰值功率"],
    mrsi: ["mRSI", "CMJ 反应力量效率"],
    sq_rel: ["深蹲相对力", "后深蹲相对体重力量"],
    rfd100: ["RFD 100", "IMTP 0–100 ms 相对发力率"],
    rfd150: ["RFD 150", "IMTP 0–150 ms 相对发力率"],
    rfd200: ["RFD 200", "IMTP 0–200 ms 相对发力率"],
    rfd250: ["RFD 250", "IMTP 0–250 ms 相对发力率"],
    con_rfd100: ["向心 RFD100", "CMJ 向心 0–100 ms 发力率"],
    ecc_rfd100: ["离心 RFD100", "CMJ 离心 0–100 ms 发力率"],
    edrfd: ["制动平均 RFD", "CMJ 制动阶段平均发力率（整段斜率）"],
    brake_lsi: ["制动对称", "下蹲制动总冲量对称率"],
    sl_dj_lsi: ["单腿反跳", "单腿 30 cm 跌落跳对称率"],
    sdi10: ["十连跳衰减", "十连跳刚度衰减率 SDI"],
  };

  const ABILITY_GROUPS = [
    { id: "strength", label: "基础力量与等长", keys: ["imtp", "sq_rel", "hip", "ankle", "press"] },
    { id: "jump", label: "跳跃与相对输出", keys: ["cmj", "sj", "cmj_pf", "power", "mrsi", "single", "rsi"] },
    { id: "rfd", label: "发力特征与 RFD 时窗", keys: ["dsi", "eur", "rfd100", "rfd150", "rfd200", "rfd250", "con_rfd100", "ecc_rfd100", "edrfd"] },
  ];

  const WARNING_GROUPS = [
    { id: "warning", label: "对称性、落地控制与刚度保持", keys: ["tts", "pull", "push", "height", "brake_lsi", "sl_dj_lsi", "sdi10"] },
  ];

  const actions = {
    imtp: [
      "在固定姿势中能调动较大的相对最大力量；可结合相对功率与 100–250 ms 发力率评估力量向专项速度的转化。",
      "同体重下的最大拉力低于本档参考；核对杠高与髋膝角度一致后，由专项教练结合周期决定是否增加基础力量储备。"],
    rsi: [
      "在这档落差下能兼顾反弹高度和接地节奏；可结合专项对快 SSC 的需求维持或进阶。",
      "反弹高度与触地时间的组合低于本档参考；可分开核查触地时长与反弹高度，由教练判断是否为专项所需能力。"],
    hip: [
      "在当前髋伸姿势下能稳定输出较高相对推力，可保持统一角度纵向追踪。",
      "当前伸髋输出低于参考线；先核对足跟位置与桥式起始支撑力，再由教练评估后链专项需求。"],
    sj: [
      "静止停稳后的纯向心起跳高度达到参考线，可作为无预拉伸启动能力的稳定对照。",
      "静止起跳高度低于参考线；核对起跳前无预下沉，结合向心 RFD 与相对力量定位起点环节。"],
    single: [
      "单脚支撑时保留了较高比例的双脚跳高，可结合左右各自绝对高度跟踪单侧专项效率。",
      "单脚相对双脚跳高比例偏低，可分开排查单侧支撑稳定性与独立蹬伸输出。"],
    ankle: [
      "当前姿势下足踝相对推力达到参考线，可结合直腿跳或跑跳刚度纵向对照。",
      "踝伸相对推力低于参考线；确认膝角与足位一致，结合项目对足踝刚度的需求决定是否强化。"],
    press: [
      "俯卧伸臂净下压力达到示意线，左右按同手位定期复测追踪上肢传导稳定性。",
      "手压净峰值力低于示意线；先确认已扣除静置臂重，再结合专项对上肢抗阻需求决定安排。"],
    cmj: [
      "双脚叉腰下蹲跳高度达到参考线，可作为解读 EUR 与相对功率表现的高度前提。",
      "双脚叉腰下蹲跳高度低于参考线；可联合相对峰值力、相对功率与发力率定位主要限制环节。"],
    cmj_pf: [
      "起跳相对峰值力达到参考线；若同步观察到相对功率偏低，可进一步排查 100–200 ms 发力率。",
      "起跳相对峰值力低于参考线；可结合 IMTP 或深蹲相对力量区分是最大力量储备还是动态动用问题。"],
    power: [
      "起跳相对峰值功率达到参考线，单位体重爆发输出满足本档对照。",
      "起跳相对峰值功率低于参考线；可反查相对峰值力（力量储备）与 RFD（发力速率）定位成因。"],
    mrsi: [
      "跳高与起跳耗时的综合效率达到参考线，说明发力节奏与腾空高度兼顾较好。",
      "mRSI 低于参考线；建议拆开核对是绝对跳高偏低还是起跳耗时偏长，再决定优化侧重。"],
    sq_rel: [
      "后深蹲相对体重力量达到参考线，为下肢最大产力提供了较好储备。",
      "后深蹲相对力量低于参考线；可结合专项周期与体型特点决定力量积累节奏。"],
    rfd100: [
      "IMTP 前 100 ms 相对发力率达到参考线，极早期神经募集与启动速度表现良好。",
      "IMTP 前 100 ms 相对发力率低于参考线；核对发力起点与指令一致性，关注极早期启动速率。"],
    rfd150: [
      "IMTP 前 150 ms 相对发力率达到参考线，短时窗爆发启动能力扎实。",
      "IMTP 前 150 ms 相对发力率低于参考线；可对照峰值力区分是最大力上限还是快速发力速率受限。"],
    rfd200: [
      "IMTP 前 200 ms 相对发力率达到参考线，中短发力时窗内的早期力量募集效率较好。",
      "IMTP 前 200 ms 相对发力率低于参考线；适合与相对峰值功率联合观察发力效率。"],
    rfd250: [
      "IMTP 前 250 ms 相对发力率达到参考线，早期力量动用充分。",
      "IMTP 前 250 ms 相对发力率低于参考线；可结合 250 ms 占峰值力比例与绝对峰值力综合判断。"],
    con_rfd100: [
      "向心推进前 100 ms 发力率达到参考线，纯向心起动初段发力速率较快。",
      "向心推进前 100 ms 发力率低于参考线；可结合 SJ 静蹲跳观察蹬伸初段的纯向心发力速率。"],
    ecc_rfd100: [
      "离心制动阶段前 100 ms 发力率达到参考线，下蹲快速刹车与刚度建立能力较好。",
      "离心制动前 100 ms 发力率低于参考线；可观察下蹲节奏是否过缓，由教练决定是否需要强化快速制动。"],
    edrfd: [
      "制动阶段整段平均发力率达到参考线（注意该值为整段减速平均斜率，不代替前 100 ms 固定时窗）。",
      "制动阶段整段平均发力率低于参考线；可结合制动时长与下蹲深度观察减速控制。"],
    tts: [
      "接地后能在参考时间内稳住，可继续观察足踝、膝盖与躯干的落地协同。",
      "接地后站稳耗时超出参考线；建议复核单腿落地控制、躯干晃动及左右侧差异。"],
    pull: [
      "单腿等长拉两侧峰值力接近，建议保持两侧绝对输出同步跟踪。",
      "单腿最大拉力左右存在差距；先核对双侧站位、杠高与关节角一致，再排查弱侧原因。"],
    push: [
      "双脚起跳时两板向心峰值力接近，可进一步留意两侧达峰时序是否同步。",
      "双脚起跳两板峰值力差异偏大；先检查站位对称与起身偏髋情况。"],
    height: [
      "左右脚独立起跳高度接近，可继续同步跟踪两侧绝对高度变化。",
      "单脚跳高左右存在差距；建议结合下蹲深度、支撑控制与历史伤病史综合评估。"],
    brake_lsi: [
      "下蹲制动阶段两板净冲量分配均衡，双侧离心缓冲分担较一致。",
      "下蹲制动阶段两板净冲量左右差偏大；优先复核测试站位与离心控膝姿势。"],
    sl_dj_lsi: [
      "单腿 30 cm 跌落跳反应效率左右接近，双侧快速反弹能力较均衡。",
      "单腿跌落跳左右反应效率存在差距；建议分别对照左右触地时间与跳高定位原因。"],
    sdi10: [
      "十连跳后段垂直刚度保持稳定，连续弹跳抗衰减能力达到参考线。",
      "十连跳后段刚度衰减超出参考线；可观察疲劳出现拐点及小腿跟腱负荷状态。"],
  };

  const finite = Number.isFinite;
  const fmt = x => String(Number(x.toFixed(Math.abs(x) < 10 ? 2 : 1)));
  const escape = s => String(s ?? "").replace(/[<>&"']/g, c =>
    ({"<":"&lt;",">":"&gt;","&":"&amp;",'"':"&quot;","'":"&#39;"})[c]);
  const unit = u => u === "%" ? "%" : u ? " " + u : "";
  const isLower = key => key === "tts" || key === "sdi10";
  const isRange = key => key === "eur" || key === "dsi";
  const polygonName = n => ({ 3: "三角形", 4: "四边形", 5: "五边形", 6: "六边形", 7: "七边形", 8: "八边形" }[n] || `${n} 边形`);

  const storageKey = "force-platform.overview-targets.v3";
  const selectStorageKey = "force-platform.overview-axes.v1";

  const id = (data, row) => [data.sex, row.key, row.protocol || row.unit].join("/");
  const get = () => {
    try { return JSON.parse(localStorage.getItem(storageKey)) || {}; } catch { return {}; }
  };
  // Module-level interactive state for pickers & overlay comparison (kept clean across re-renders)
  const uiState = {
    openPicker: { ability: false, warning: false },
    overlayKey: "",       // "" | "hist:<sessionId>" | "ath:<athleteId>"
    overlayCache: {},     // key -> { label, overview }
    overlaySeq: 0,
    pickerNotice: { ability: "", warning: "" },
    memAxes: null,
  };

  const getAxisSelection = () => {
    if (uiState.memAxes) return { ...uiState.memAxes };
    try {
      const parsed = JSON.parse(localStorage.getItem(selectStorageKey));
      if (parsed && typeof parsed === "object") return parsed;
    } catch { /* file:// or restricted storage */ }
    return {};
  };
  const saveAxisSelection = next => {
    uiState.memAxes = { ...next };
    if (window.WorkbenchAPI.offline) return true;
    try { localStorage.setItem(selectStorageKey, JSON.stringify(next)); return true; } catch { return true; }
  };

  const valid = (row, pair) => {
    if (!Array.isArray(pair) || pair.length !== 2) return false;
    const [lo, hi] = pair;
    const positive = x => finite(x) && x > 0;
    if (row.key === "eur") {
      return pair.every(a => Array.isArray(a) && a.length === 2 && a.every(positive)) &&
        lo[0] < hi[0] && hi[0] < hi[1] && hi[1] < lo[1];
    }
    if (row.key === "dsi") {
      return pair.every(a => Array.isArray(a) && a.length === 2 && a.every(positive)) &&
        lo[0] < lo[1] && hi[0] < hi[1] && lo[0] <= hi[0] && hi[1] <= lo[1];
    }
    if (!pair.every(positive)) return false;
    if (isLower(row.key)) return lo > hi;
    return lo < hi && (row.unit !== "%" || row.key === "single" || hi <= 100);
  };

  function allRawRows(data) {
    return [
      ...(data?.ability || []),
      ...(data?.extra_ability || []),
      ...(data?.warning || []),
      ...(data?.extra_warning || []),
    ];
  }

  function snapshot(data) {
    const settings = get();
    const saved = {};
    for (const row of allRawRows(data)) {
      const k = id(data, row);
      if (valid(row, settings[k]) || comparisonFor(row, settings[k])) saved[k] = settings[k];
    }
    return saved;
  }

  // A single coordinate system for thresholds, measurements and overlays.
  const GREEN = 0.60, BLUE = 0.80;
  const lerp = (v, a, b, ra, rb) =>
    v === a ? ra : v === b ? rb : ra + (rb - ra) * ((v - a) / (b - a));
  const hasReading = (key, v) => finite(v) && (v > 0 || key === "sdi10" ||
    (v === 0 && ["brake_lsi", "sl_dj_lsi"].includes(key)));

  function proportionalRadius(key, v, limits) {
    const [base, top] = limits;
    if (key === "eur") {
      // Each side of the target interval has its own pair of anchors.
      const [lo, hi] = base, [left, right] = top;
      const center = (left + right) / 2;
      if (v < lo) return GREEN * (v / lo);
      if (v <= left) return lerp(v, lo, left, GREEN, BLUE);
      if (v <= center) return lerp(v, left, center, BLUE, 1);
      if (v <= right) return lerp(v, center, right, 1, BLUE);
      if (v <= hi) return lerp(v, right, hi, BLUE, GREEN);
      return GREEN * (hi / v);
    }
    // DSI uses two reference bounds, never two ability grades.
    const [green, blue] = key === "dsi" ? base : limits;
    if (isLower(key)) {
      if (v > green) return GREEN * (green / v);
    } else if (v < green) {
      return GREEN * (v / green);
    }
    return lerp(v, green, blue, GREEN, BLUE);
  }

  function comparisonFor(row, key) {
    const options = row.comparisons;
    if (typeof key !== "string" || !options || !Object.hasOwn(options, key)) return null;
    return valid({ key: "cohort" }, options[key]?.limits) ? options[key] : null;
  }

  // A displayed value must remain on the same side of each line as the raw value.
  function reading(v, limits) {
    const rounded = fmt(v);
    const anchors = [0, ...(limits || []).flat()];
    return anchors.some(x => Math.sign(v - x) !== Math.sign(Number(rounded) - x))
      ? String(v) : rounded;
  }

  function evaluateGrade(key, v, limits) {
    const [base, top] = limits;
    if (isLower(key)) {
      const grade = v <= top ? "elite" : v <= base ? "regular" : "below";
      const gap = grade === "elite" ? 0 : v - (grade === "below" ? base : top);
      return { grade, gap, high: false };
    }
    if (key === "dsi") {
      if (v >= base[0] && v <= base[1]) {
        return { grade: "observation", gap: 0, high: false };
      }
      const high = v > base[1];
      const gap = high ? v - base[1] : base[0] - v;
      return { grade: "observation", gap, high };
    }
    if (key === "eur") {
      if (v >= top[0] && v <= top[1]) {
        return { grade: "elite", gap: 0, high: false };
      }
      if (v >= base[0] && v <= base[1]) {
        const gap = v < top[0] ? top[0] - v : v - top[1];
        return { grade: "regular", gap, high: v > top[1] };
      }
      const gap = v < base[0] ? base[0] - v : v - base[1];
      return { grade: "below", gap, high: v > base[1] };
    }
    const grade = v >= top ? "elite" : v >= base ? "regular" : "below";
    const gap = grade === "elite" ? 0 : (grade === "below" ? base : top) - v;
    return { grade, gap, high: false };
  }

  function evaluate(raw, custom) {
    const comparison = comparisonFor(raw, custom);
    const edited = valid(raw, custom) && valid(raw, raw.limits);
    const limits = comparison?.limits || (edited ? custom : raw.limits);
    const scaleKey = comparison ? "cohort" : raw.key;
    const hasLimits = Boolean(comparison) || valid(raw, limits);
    const meta = names[raw.key] || [raw.key, raw.key];
    const [short, title] = raw.protocol === "pogo_free" ? ["直腿 RSI", "自由直腿跳反应力量"] : meta;
    const v = raw.value;
    const present = hasReading(raw.key, v);
    const provisional = !edited && !comparison && raw.provisional;
    let radius = 0, grade = "missing", gap = 0, high = false;
    let status = raw.ungraded_reason || "未测";
    if (present && !hasLimits) {
      grade = "ungraded";
      status = raw.ungraded_reason || "未分级，需补充性别资料";
    } else if (present) {
      radius = proportionalRadius(scaleKey, v, limits);
      ({ grade, gap, high } = evaluateGrade(scaleKey, v, limits));
      if (comparison) {
        const [lo, hi] = limits;
        status = custom === "RSIT"
          ? (v < lo ? "低于样本区间" : v > hi ? "高于样本区间" : "样本区间内")
          : (v < lo ? "低于 P25" : v >= hi ? "达到 P75 或以上" : "P25 至不足 P75");
        grade = "observation";
      } else if (provisional) {
        grade = "observation";
        status = "示意线，仅观察";
      } else if (raw.key === "dsi") {
        const [lo, hi] = limits[0];
        status = v < lo ? `低于 ${lo}（快速发力侧）` : v > hi ? `高于 ${hi}（最大力量侧）` : "均衡参考区间内";
      } else if (raw.key === "eur") {
        status = grade === "elite" ? "内区间" : grade === "regular" ? "外区间内" : high ? "偏高" : "偏低";
      } else {
        status = { below: "较差", regular: "普通", elite: "精英" }[grade];
      }
    }
    const suffix = grade === "ungraded" ? " 待补资料" :
      raw.key === "eur" && grade === "below" ? " " + status : "";
    const label = present ? reading(v, limits) + unit(raw.unit) + suffix : "未测";
    return {
      ...raw, short, title, label, status, present, grade, radius, gap, high, limits, edited, provisional,
      scaleKey, comparison: comparison ? custom : null,
      source: comparison?.source || (edited ? "本机队内自定线" : raw.source),
      reference_layer: comparison ? "published_cohort" : edited ? "coach_target" : (raw.reference_layer || (provisional ? "demo_only" : "coach_target")),
      reference_layer_label: comparison?.label || (edited ? "教练目标线" : raw.reference_layer_label || (provisional ? "示意线，仅观察" : "项目参考线，待校准")),
    };
  }

  function model(data, settings = {}) {
    const evalList = list => (list || []).map(row => evaluate(row, settings[id(data, row)]));
    const ability = evalList(data.ability);
    const warning = evalList(data.warning);
    const extra_ability = evalList(data.extra_ability);
    const extra_warning = evalList(data.extra_warning);
    return { ability, warning, extra_ability, extra_warning };
  }

  function selectAxes(evaluatedPool, defaultRows, chosenKeys) {
    if (!Array.isArray(chosenKeys) || chosenKeys.length < 3) return defaultRows;
    const byKey = new Map(evaluatedPool.map(r => [r.key, r]));
    const picked = [];
    const seen = new Set();
    for (const k of chosenKeys) {
      if (!seen.has(k) && byKey.has(k)) {
        seen.add(k);
        picked.push(byKey.get(k));
      }
    }
    return picked.length >= 3 ? picked : defaultRows;
  }

  function overlayReading(row, overlay) {
    const other = overlay?.byKey?.get(row.key);
    const value = other?.value;
    let reason;
    if (!hasReading(row.key, value)) reason = "未测";
    else if ((row.protocol || "") !== (other.protocol || "") ||
             (other.unit != null && row.unit !== other.unit)) reason = "协议/时窗不同未叠加";
    else if (!row.comparison && !valid(row, row.limits)) reason = "待补资料";
    if (reason) return { present: false, label: reason, radius: 0 };
    return { present: true, value, label: reading(value, row.limits) + unit(row.unit),
      radius: proportionalRadius(row.scaleKey, value, row.limits) };
  }

  function radar(rows, heading, overlay = null) {
    const n = rows.length;
    const dense = n >= 10;
    const overlayByRow = overlay?.byKey ? rows.map(row => overlayReading(row, overlay)) : [];
    // Fit the entire chart at once. Clamping a point would break its distance to both rings.
    const extent = Math.max(1, ...rows.map(r => r.radius), ...overlayByRow.map(r => r.radius));
    const scale = 116 / extent;
    function point(i, r) {
      const angle = 2 * Math.PI * i / n;
      return [220 + Math.sin(angle) * r, 176 - Math.cos(angle) * r];
    }
    const coords = fraction => rows.map((_, i) => point(i, scale * fraction).join(",")).join(" ");
    const polygon = (style, r) => `<polygon class="ov-${style}" points="${coords(r)}"/>`;

    // V10: Build broken-axis contiguous segments so missing/ungraded axes NEVER connect through 0.
    function brokenSeriesSvg(plottedFlags, pointForIndex, baseClass, segmentClass) {
      const count = plottedFlags.filter(Boolean).length;
      if (count === 0) {
        return `<g class="${baseClass} ${baseClass}-empty" data-broken-axis="true" data-measured-count="0"></g>`;
      }
      if (count === n) {
        const pts = plottedFlags.map((_, i) => pointForIndex(i).join(",")).join(" ");
        return `<polygon class="${baseClass}" data-broken-axis="false" points="${pts}"/>`;
      }
      const firstGap = plottedFlags.indexOf(false);
      const runs = [];
      let current = [];
      for (let step = 1; step <= n; step++) {
        const idx = (firstGap + step) % n;
        if (plottedFlags[idx]) {
          current.push(idx);
        } else if (current.length) {
          runs.push(current);
          current = [];
        }
      }
      if (current.length) runs.push(current);
      const segs = runs
        .filter(run => run.length >= 2)
        .map(run => `<polyline class="${segmentClass}" fill="none" points="${run.map(i => pointForIndex(i).join(",")).join(" ")}"/>`)
        .join("");
      return `<g class="${baseClass}" data-broken-axis="true" data-measured-count="${count}">${segs}</g>`;
    }

    const rowPlottable = rows.map(row => Boolean(row.present && row.grade !== "ungraded"));
    const athleteSvg = brokenSeriesSvg(
      rowPlottable,
      i => point(i, scale * rows[i].radius),
      "ov-athlete",
      "ov-athlete-segment"
    );

    let overlaySvg = "";
    if (overlayByRow.length) {
      const ovPoint = i => point(i, scale * overlayByRow[i].radius);
      const ovShape = brokenSeriesSvg(overlayByRow.map(o => o.present), ovPoint,
        "ov-compare", "ov-compare-segment");
      const dots = overlayByRow.map((o, i) => {
        if (!o.present) return "";
        const [x, y] = ovPoint(i);
        return `<circle class="ov-compare-point" cx="${x}" cy="${y}" r="3.8"><title>${escape(overlay.label)} · ${escape(o.label)}</title></circle>`;
      }).join("");
      overlaySvg = `${ovShape}<g class="ov-compare-dots">${dots}</g>`;
    }

    return `<svg class="ov-chart" data-extent="${extent}" viewBox="0 0 440 352" role="img" aria-label="${escape(heading)} · ${n} 项，已测 ${rowPlottable.filter(Boolean).length} 项">
      <title>${escape(heading)} · 各轴按绿蓝参考线分段定位，缺测与未分级项断轴</title>
      <g class="ov-grid">${[1, BLUE, GREEN, .4, .2].map(r => polygon("ring", r)).join("")}
        ${rows.map((row, i) => {
          const [x, y] = point(i, 116);
          const missingCls = rowPlottable[i] ? "ov-spoke" : "ov-spoke ov-spoke-missing";
          return `<line class="${missingCls}" x1="220" y1="176" x2="${x}" y2="${y}"/>`;
        }).join("")}
      </g>
      ${polygon("regular", GREEN)}${polygon("elite", BLUE)}${overlaySvg}${athleteSvg}
      ${rows.map((row, i) => {
        const angle = 2 * Math.PI * i / n;
        const cos = Math.cos(angle);
        const labelR = Math.abs(cos) > 0.88 ? 144 : (n >= 9 ? 156 : 152);
        const isPlotted = rowPlottable[i];
        const [x, y] = point(i, isPlotted ? row.radius * scale : 116);
        const [tx, ty] = point(i, labelR);
        const ovInfo = overlayByRow[i];
        const tip = row.title + " · " + (row.present ? row.value + unit(row.unit) : "未测") +
          " · " + row.status + (isPlotted ? ` · 绿/蓝线 ${referencePair(row).map(v => Array.isArray(v) ? v.join("–") : v).join(" / ")} · 半径 ${fmt(row.radius * 100)}%` : "") +
          (ovInfo ? ` ｜ 对比(${overlay.label}): ${ovInfo.label}` : "") +
          (row.present ? " · " + (row.basis || "") : " · 断轴未计 0");
        const pointMarkup = isPlotted
          ? `<circle class="ov-point" cx="${x}" cy="${y}" r="4.4"/>`
          : `<circle class="ov-point-missing" cx="${x}" cy="${y}" r="3.2" data-missing-axis="true"/>`;
        return `<g class="ov-axis" data-key="${row.key}" data-grade="${row.grade}" data-high="${row.high ? "true" : "false"}" data-missing="${isPlotted ? "false" : "true"}">
          <title>${escape(tip)}</title>
          ${pointMarkup}
          <text x="${tx}" y="${ty - 3}">${dense ? i + 1 : escape(row.short)}</text>
          ${dense ? "" : `<text class="ov-reading" x="${tx}" y="${ty + 14}">${escape(row.label)}${row.present && (row.provisional || row.comparison) ? "*" : ""}</text>`}
        </g>`;
      }).join("")}
    </svg>
    ${dense ? `<ol class="ov-axis-list">${rows.map(r => `<li>${escape(r.short)} · ${escape(r.label)}${r.provisional || r.comparison ? "*" : ""}</li>`).join("")}</ol>` : ""}
    ${extent > 1 ? `<p>本图含超出标准外圈的点，参考线和所有实测点已等比缩放。最外点的标准半径为 ${fmt(extent * 100)}%。</p>` : ""}`;
  }

  function pickerPanel(kind, allRows, activeKeys, isOpen) {
    const groups = kind === "ability" ? ABILITY_GROUPS : WARNING_GROUPS;
    const byKey = new Map(allRows.map(r => [r.key, r]));
    const activeSet = new Set(activeKeys);
    const notice = uiState.pickerNotice[kind] || "";
    const panelId = `ov-picker-${kind}`;
    const headingId = `ov-picker-title-${kind}`;
    return `<div id="${panelId}" class="ov-picker" ${isOpen ? "" : "hidden"}>
      <form class="ov-picker-form" data-ov-picker-form="${kind}" aria-labelledby="${headingId}">
        <div class="ov-picker-head">
          <strong id="${headingId}">自选绘制指标（至少勾选 3 项，点「完成并绘制」生成对应多边形）</strong>
          <span class="ov-picker-count" data-ov-picker-count="${kind}">已选 ${activeKeys.length} 项 · ${polygonName(activeKeys.length)}</span>
        </div>
        ${groups.map(g => {
          const items = g.keys.filter(k => byKey.has(k)).map(k => byKey.get(k));
          if (!items.length) return "";
          return `<fieldset class="ov-picker-group">
            <legend>${escape(g.label)}</legend>
            <div class="ov-chip-grid">
              ${items.map(r => {
                const cid = `ov-chk-${kind}-${r.key}`;
                const checked = activeSet.has(r.key);
                return `<label class="ov-chip ${checked ? "is-checked" : ""} ${r.present ? "" : "is-missing"}" for="${cid}">
                  <input type="checkbox" id="${cid}" name="axis" value="${escape(r.key)}" ${checked ? "checked" : ""}>
                  <span class="ov-chip-name">${escape(r.short)}</span>
                  <small class="ov-chip-val">${escape(r.label)}</small>
                </label>`;
              }).join("")}
            </div>
          </fieldset>`;
        }).join("")}
        <p class="ov-picker-notice" role="status" aria-live="polite" data-ov-picker-notice="${kind}">${escape(notice)}</p>
        <div class="ov-picker-actions">
          <button type="submit" class="btn btn-primary">完成并绘制雷达图</button>
          <button type="button" class="btn" data-ov-picker-measured="${kind}">仅选本场已测</button>
          <button type="button" class="btn" data-ov-picker-clear="${kind}">清空重选</button>
          <button type="button" class="btn" data-ov-picker-reset="${kind}">恢复默认 ${kind === "ability" ? "8" : "4"} 项</button>
          <button type="button" class="btn" data-ov-picker-close="${kind}">收起</button>
        </div>
      </form>
    </div>`;
  }

  function card(kind, rows, allRows, title, description, overlay, isCustomized) {
    const count = rows.filter(r => r.present).length;
    const missingRows = rows.filter(r => !r.present);
    const open = Boolean(uiState.openPicker[kind]);
    const shapeBadge = `${polygonName(rows.length)}${isCustomized ? " · 自选" : ""}`;
    const panelId = `ov-picker-${kind}`;
    const missingHtml = missingRows.length
      ? `<div class="ov-missing-tags" role="note" aria-label="未测项列表">
          <span class="ov-missing-label">未测项（断轴未计 0）：</span>
          ${missingRows.map(r => `<span class="ov-missing-chip">${escape(r.short)} · 未测</span>`).join("")}
        </div>`
      : "";
    return `<section class="ov-card" data-ov-card="${kind}">
      <header>
        <div class="ov-card-title">
          <h3>${escape(title)}</h3>
          <span class="ov-shape-tag">${escape(shapeBadge)}</span>
        </div>
        <div class="ov-card-tools">
          <span>已测 ${count} / ${rows.length}</span>
          <button type="button" class="btn ov-picker-toggle" data-ov-picker-toggle="${kind}" aria-expanded="${open ? "true" : "false"}" aria-controls="${panelId}">${open ? "收起选单" : "自选指标"}</button>
        </div>
      </header>
      ${pickerPanel(kind, allRows, rows.map(r => r.key), open)}
      <figure class="ov-figure">
        ${radar(rows, title, overlay)}
        <figcaption class="visually-hidden">${escape(title)}：已测 ${count} / ${rows.length} 项；未测项采用断轴表示且不按 0 绘图，完整数值见下方指标明细表。</figcaption>
      </figure>
      ${missingHtml}
      <p>${escape(description)}</p>
    </section>`;
  }

  function explain(row, rows, shortfall) {
    const find = key => rows.find(r => r.key === key && r.present);
    const below = key => find(key)?.grade === "below";
    const pass = key => ["elite", "regular"].includes(find(key)?.grade);
    if (row.key === "sj" && shortfall && pass("imtp")) {
      return "等长拉力已达标，停稳后的起跳高度仍有差距，可结合 100–200 ms 发力率排查快速起动转化。";
    }
    if (row.key === "height" && pass("height") && below("single")) {
      return "两侧跳高相近，但单脚相对双脚的高度仍偏低，可关注单侧独立支撑与蹬伸效率。";
    }
    if (row.key === "single" && below("height") && !shortfall) {
      return "单脚相对双脚的表现达到参考线，但两腿高度差仍较大，建议分别记录左右腿完成质量。";
    }
    if (row.key === "rsi" && shortfall && pass("sj")) {
      return "停稳起跳高度已达标，快速反弹仍有差距；可拆开观察触地时间与反弹高度，按项目对快 SSC 的需求决定是否强化。";
    }
    const pair = actions[row.key];
    return pair ? pair[shortfall ? 1 : 0] : "保留同协议复测，由专项教练结合项目需求综合判读。";
  }

  function profileReferenceBar(allAbility, diag) {
    const byKey = new Map(allAbility.map(r => [r.key, r]));
    const dsi = byKey.get("dsi");
    const eur = byKey.get("eur");
    const cmj = byKey.get("cmj");
    const pf = byKey.get("cmj_pf");
    const pw = byKey.get("power");
    const chips = [];
    if (dsi?.present && Array.isArray(dsi.limits?.[0])) {
      chips.push(`<div><span>DSI 动态力量指数</span><b>${escape(dsi.label)}</b><small>${dsi.limits[0].join("–")} · ${escape(dsi.status)}</small></div>`);
    }
    if (eur?.present && eur.comparison) {
      chips.push(`<div><span>EUR 借力比（CMJ / SJ）</span><b>${escape(eur.label)}</b><small>${escape(eur.comparison)} · P25 / P75 为 ${eur.limits.join(" / ")} · ${escape(eur.status)}</small></div>`);
    } else if (eur?.present && Array.isArray(eur.limits?.[0])) {
      const cmjNote = cmj?.present ? ` · CMJ ${escape(cmj.label)}` : "";
      chips.push(`<div><span>EUR 借力比（CMJ / SJ）</span><b>${reading(eur.value, eur.limits)}</b><small>外区间 ${eur.limits[0].join("–")}，内区间 ${eur.limits[1].join("–")} · ${escape(eur.status)}${cmjNote}</small></div>`);
    }
    if (pf?.present && pw?.present && pf.grade !== "ungraded" && pw.grade !== "ungraded") {
      const pfOk = pf.grade === "regular" || pf.grade === "elite";
      const pwOk = pw.grade === "regular" || pw.grade === "elite";
      const cue = pfOk && !pwOk
        ? "相对峰值力达标而相对功率偏低 → 可调阅 100–200 ms 发力率排查起动速率"
        : !pfOk && pwOk
          ? "相对功率达标而相对峰值力略低于参考 → 起动速度/发力速率占优，可结合最大力量评估是否补强峰值力"
          : !pfOk && !pwOk
            ? "相对峰值力与相对功率同步偏低 → 可结合 IMTP / 深蹲排查峰值力基础"
            : "相对峰值力与相对峰值功率同步达标";
      chips.push(`<div><span>力-功率联查线索</span><b>${fmt(pf.value)} BW · ${fmt(pw.value)} W/kg</b><small>${cue}</small></div>`);
    }
    if (!chips.length) return "";
    return `<section class="ov-profile-strip" aria-label="发力特征客观参考">
      <div class="ov-profile-items">${chips.join("")}</div>
      <p class="ov-profile-disclaimer">发力特征仅给出通用判定口径与参考区间（不代替专项好坏结论），最终训练方向交由各项目教练员与体能训练师结合专项决定。</p>
    </section>`;
  }

  function findings(rows, tier, diag) {
    const good = [], weak = [], neutral = [];
    const advanced = tier === "elite";
    for (const row of rows) {
      if (!row.present) continue;
      if (row.grade === "ungraded") {
        neutral.push(`${row.title} ${fmt(row.value)}${unit(row.unit)}（未登记性别，暂不按男女参考线判级）。`);
        continue;
      }
      if (row.comparison || isRange(row.key)) {
        neutral.push(`${row.title} ${reading(row.value, row.limits)}${unit(row.unit)} · ${row.comparison ? row.reference_layer_label + " · " : ""}${row.status}。`);
        continue;
      }
      if (row.provisional) {
        const note = {
          press: "保持单臂伸直，肩膀不耸起，按同一手位复测，比较左右臂和个人历次成绩。",
          hip: "保留桥式起始支撑力再换算目标，避免把足跟位置改变带来的差异当成力量变化。",
          ankle: "坐姿提踵应在相同膝角和固定方式下比较，避免套用站姿踝伸目标。",
          rsi: row.protocol === "pogo_free" ? "取现场选中的反弹逐跳复算，单独比较同测法成绩。" : "保持同一箱高，记录触地时间和反弹高度。当前示意线使用假定的触地时间。",
        }[row.key];
        neutral.push(row.title + " " + row.label + "。" + (note || ""));
        continue;
      }
      const shortfall = row.grade === "below" || (advanced && row.grade === "regular");
      const target = row.grade === "below" ? "普通" : "精英";
      const extra = shortfall && row.gap > 0 ?
        " · 距" + target + "线差 " + (Number(fmt(row.gap)) ? fmt(row.gap) : Number(row.gap.toPrecision(3))) + (row.unit === "%" ? " 个百分点" : unit(row.unit)) : "";
      const value = row.label + " · " + row.status + extra;
      const detail = row.basis && (["pull", "push", "height", "single", "tts", "brake_lsi", "sl_dj_lsi"].includes(row.key)) ? row.basis : "";
      (shortfall ? weak : good).push({
        title: row.title, value, detail, text: explain(row, rows, shortfall),
        rank: shortfall && ["tts", "pull", "push", "height", "brake_lsi", "sl_dj_lsi"].includes(row.key) ? 0 : row.grade === "regular" ? 2 : 1,
      });
    }
    // Keep supporting tests out of the active radar list while avoiding duplicate rows if already selected on the radar!
    const selectedKeys = new Set(rows.map(r => r.key));
    const additional = {
      pc_rel: ["高翻相对重量", "快速伸髋和接杠已有一定基础，保持动作速度和技术质量。", "先练较轻重量下的伸髋和接杠衔接，动作稳定再加重量。"],
      floor_clean_rel: ["地面高翻", "从地面发力到快速伸髋的力量达到目标，可以低次数维护动作速度。", "先控制离地阶段的姿势，再练杠铃过膝后的加速。技术稳定后逐步加重。"],
      rfd_bw_s: ["相对发力率", "短时间提高出力的能力达到参考线，保留充分休息下的快速发力练习。", "保持起始姿势一致，练听口令快速发力。复测时留意启动是否变快。"],
      rfdi_pct: ["前 250 毫秒发力比例", "在起动早期能调动较多力量，同时关注峰值力水平。", "早期出力占比较低。先核对起点，再用少量短促的快速推蹬改善启动。"],
      bcr: ["高翻与深蹲重量比", "快速举起重量和深蹲力量的比例达到目标。继续保持高翻的伸髋节奏。", "高翻相对深蹲重量偏低，先检查接杠熟练度，再安排快速伸髋练习。"],
      cmj_asym_con_abs: ["蹬伸冲量左右差", "起跳时两侧的累计发力接近，仍需留意峰值和时序。", "起跳阶段两侧累计发力不均。检查双脚站位，再做停顿起身，观察骨盆是否偏移。"],
      tts_asym_abs: ["落地冲击左右差", "两脚承受的冲击峰值接近。继续观察能否不补步地站稳。", "落地缓冲不均，先降低落差，录像观察是否偏髋、躯干侧倾。"],
      ila_rsi_pct: ["单腿反跳效率差", "两脚反弹节奏接近，保持同一落差下的双侧质量。", "两脚的反弹效率差距较大，分开核对各自触地时间与跳高。"],
      ila_h_pct: ["单腿反跳高度差", "两侧落地后再起跳的高度接近，继续保持左右同量。", "两腿反跳高度存在差距，先降低落差，比较较低侧的支撑和蹬伸。"],
      sl_ct_diff_ms: ["单腿反跳触地时差", "两侧接触地面的时长接近，后续观察两腿能否同步提高反弹高度。", "先检查更慢一侧是否多蹲或脚跟下沉，再调整反跳节奏。"],
      hop10_asym_abs: ["连续跳支撑差", "连续反弹中两侧支撑相近，保持节奏和稳定性。", "检查后段是否偏向一侧，先拆成短组，动作变形前收组。"],
      dj30_asym_abs: ["跌落跳左右差", "落地到反弹时双方分工接近，保持同步蹬地。", "降低跳箱高度，先确认两脚同步接地，再练反弹。"],
      gamma_dj: ["升箱后反弹保持率", "提高箱高后仍能维持反弹表现，保留可控落差。", "升高箱子后反弹效率下降，不继续增加落差，先保持低箱动作质量。"],
      usr: ["单腿反弹保留比例", "单脚快速反跳能保留较多双脚反弹能力。继续观察两腿各自的表现。", "单腿反弹相对双腿偏低。先练习稳定单腿支撑，再逐步恢复快速蹬地。"],
      sq_rel: ["深蹲相对力量", "已有负重蹲起基础，保持深度一致，再检查这份力量能否快速用到起跳。", "先用能稳定完成的重量练全程蹲起，起身不偏髋再递增加重。"],
      dl_rel: ["硬拉相对力量", "髋部拉起重量达到参考线，可保留低次数髋铰链练习。", "先把髋向后移和躯干稳定练好，逐步提高同动作的负荷。"],
      cmj_h_cm: ["双脚下蹲跳高", "能取得较好的双脚起跳高度，继续观察是否需要越来越长的时间完成。", "固定手位和下蹲幅度，先练一次连贯的屈伸，避免只靠蹲深换高度。"],
      mcp_w_kg: ["起跳峰值功率", "短时蹬伸输出达标，保留少量快速起跳并确保充分休息。", "关注蹬地加速能力，练习轻负荷半蹲快速起身，动作变慢就停组。"],
      rsi_mod: ["下蹲跳起跳效率", "在起跳高度与动作时间之间取得较好平衡，保持现有节奏。", "观察下蹲到底后有无多余停顿，先保持高度，再尝试缩短发力时间。"],
      sdi_10_pct: ["连续跳刚度维持", "后段刚度保持在目标内，继续关注连续跳的高度和落地控制。", "后段弹跳刚度下降较多，把长串连跳拆短，出现下沉或拖地就收组。"],
      cmj_asym_ecc_abs: ["下蹲制动左右差", "下蹲刹车时左右差在参考线内，继续观察落地是否也均匀。", "下蹲刹车时两侧分工不均。先从低冲击定住练习开始，检查骨盆是否偏移。"],
    };
    const skipMap = {
      sq_rel: "sq_rel", cmj_h_cm: "cmj", mcp_w_kg: "power", rsi_mod: "mrsi",
      sdi_10_pct: "sdi10", cmj_asym_ecc_abs: "brake_lsi", ila_rsi_pct: "sl_dj_lsi",
    };
    for (const m of diag?.standards?.tier_benchmarks || []) {
      if (!finite(m.value) || !Object.hasOwn(additional, m.key)) continue;
      if (m.grade?.startsWith("ungraded") || m.meets_regular == null || m.meets_elite == null) continue;
      if (skipMap[m.key] && selectedKeys.has(skipMap[m.key])) continue;
      if (m.key === "mcp_w_kg" && diag.derived?.mcp_is_est) continue;
      if (["cmj_h_cm", "mcp_w_kg", "rsi_mod", "cmj_asym_ecc_abs"].includes(m.key) && diag.normalized_input?.cmj_protocol !== "akimbo") continue;
      const ok = advanced ? m.meets_elite : m.meets_regular;
      const [title, strong, weakness] = additional[m.key];
      (ok ? good : weak).push({
        title, value: fmt(m.value) + unit(m.unit) + " · " +
          (m.meets_elite ? "达精英线" : m.meets_regular ? "达普通线" : "未达普通线"),
        detail: "补充实测 · 工作台分组线", text: ok ? strong : weakness, rank: 3,
      });
    }
    for (const group of [good, weak]) group.sort((a, b) => a.rank - b.rank);
    return { good, weak, neutral };
  }

  function column(list, strong) {
    const title = strong ? "达标与保持参考" : "待关注与排查参考";
    const empty = strong ? "当前实测还没有达到所选线的项目。" : "本次可评项目均达到所选线，由教练结合专项节奏继续跟踪。";
    return `<section class="ov-column ${strong ? "ov-good" : "ov-weak"}">
      <header><h3>${title}</h3><span>${list.length} 项</span></header>
      ${list.length ? list.map(item => `<article>
        <h4>${escape(item.title)}</h4><b>${escape(item.value)}</b>
        ${item.detail ? `<small>${escape(item.detail)}</small>` : ""}
        <p>${escape(item.text)}</p></article>`).join("") : `<p class="ov-empty">${empty}</p>`}
    </section>`;
  }

  const sources = [
    ["VALD 常模分组", "https://support.vald.com/hc/en-au/articles/16120582173337-How-is-normative-data-calculated"],
    ["ForceDecks 指标", "https://support.vald.com/hc/en-au/articles/59342932219289-Default-result-metrics-in-ForceDecks-iOS"],
    ["NFL 功率分位表", "https://valdperformance.com/news/what-are-norms-and-normative-data"],
    ["SJ 与 EUR 样本", "https://valdperformance.com/news/understanding-the-eccentric-utilization-ratio-eur"],
    ["DSI 训练方向", "https://www.valdperformance.com/news/research-summary-what-is-the-dynamic-strength-index"],
    ["跑姿髋踝等长", "https://valdperformance.com/news/run-specific-isometrics-what-i-have-changed-and-learned-since-2023"],
    ["髋伸起始支撑力", "https://valdperformance.com/en/news/pre-season-assessments-and-monitoring"],
    ["30 cm 反跳样本", "https://cdn.uksca.org.uk/assets/pdfs/UkscaIqPdfs/comparing-drop-jumps-with-105-repeated-jumps-to-measure-reactive-strength-index-637302405560399773.pdf"],
    ["坐姿踝伸研究", "https://www.sciencedirect.com/science/article/pii/S1466853X26001288"],
    ["坐姿踝伸橄榄球样本", "https://pubmed.ncbi.nlm.nih.gov/37003219/"],
    ["俯卧手压 ASH", "https://support.vald.com/hc/en-au/articles/4999891912345-ForceDecks-Test-Protocol-Athletic-Shoulder-ASH-Test"],
    ["左右差的解释范围", "https://pubmed.ncbi.nlm.nih.gov/33770741/"],
  ];

  function referencePair(row) {
    return row.key === "dsi" ? row.limits?.[0] : row.limits;
  }

  function referenceCell(row, col, offline) {
    const target = referencePair(row)?.[col];
    if (target == null) return `<span class="ov-ungraded-cell">待补性别资料</span>`;
    const value = Array.isArray(target) ? target : [target];
    const prefix = isRange(row.key) || row.comparison ? "" : isLower(row.key) ? "≤ " : "≥ ";
    return prefix + value.map((v, j) => offline ? v :
      `<input type="number" min="0.0001" step="any" required name="${row.key}-${col}-${j}" value="${v}" ${row.comparison ? "disabled" : ""}
        aria-label="${escape(row.title)}${col ? "蓝" : "绿"}线${value.length === 2 ? j ? "上界" : "下界" : ""}">`).join(" – ");
  }

  function targets(rows, offline, overlay = null) {
    const comparisonPicker = row => {
      if (offline || !row.comparisons) return "";
      return `<select data-ov-comparison="${row.key}" name="${row.key}-comparison" aria-label="${escape(row.title)}参考来源">
        <option value="">项目线 / 自定线</option>
        ${Object.entries(row.comparisons).map(([key, option]) =>
          `<option value="${escape(key)}" ${row.comparison === key ? "selected" : ""}>${escape(option.label)}</option>`).join("")}
      </select>`;
    };
    const hasOv = Boolean(overlay && overlay.byKey);
    return `<details id="ov-settings" class="ov-card ov-settings"><summary>当前图指标明细与参考线${offline ? "" : "设置"}（${rows.length} 项）</summary>
      <p>项目线和队内线按较差、普通、精英分档，恰好压线计入更高档。* 为示意或具名样本对照，均不参与优缺点评价。VALD 样本的分位点或区间边界仅用于定位。${offline ? "" : "可在最后一列选择参考人群，点击保存后按性别和测法在本机应用，仅影响本页。"}</p>
      <form id="ov-targets"><div class="ov-scroll" tabindex="0" role="region" aria-label="当前图指标明细与参考线表"><table>
        <thead><tr><th scope="col">项目 / 单位</th><th scope="col">本场</th>${hasOv ? `<th scope="col">对比（${escape(overlay.label)}）</th>` : ""}<th scope="col">绿线 · 普通 / 下界</th><th scope="col">蓝线 · 精英 / 上界</th><th scope="col">测法与分层依据</th></tr></thead>
        <tbody>${rows.map(r => {
          const ov = hasOv ? overlayReading(r, overlay) : null;
          const delta = r.present && ov?.present ? r.value - ov.value : null;
          const diffStr = delta == null ? "" : `${delta >= 0 ? "+" : ""}${reading(Number(delta.toPrecision(10)))}${unit(r.unit)}`;
          const layerTag = r.reference_layer_label ? `【${r.reference_layer_label}】` : "";
          return `<tr><th scope="row">${escape(r.title)}<small>${escape(r.unit)}</small></th>
            <td>${escape(r.present ? reading(r.value, r.limits) : "未测")}<small>${escape(r.status)}</small>
              ${r.present && r.grade !== "ungraded" ? `<small>标准半径 ${fmt(r.radius * 100)}%</small>` : ""}</td>
            ${hasOv ? `<td>${escape(ov.label)}<small>${escape(diffStr || "—")}</small></td>` : ""}
            <td class="ov-green-cell">${referenceCell(r, 0, offline)}</td><td class="ov-blue-cell">${referenceCell(r, 1, offline)}</td>
            <td>${comparisonPicker(r)}${escape(r.basis)}<small>${escape(layerTag)}${escape(r.source)}</small></td></tr>`;
        }).join("")}</tbody>
      </table></div>
      ${offline ? "" : `<div class="ov-buttons"><button type="submit" class="btn btn-primary">保存本机参考线</button>
        <button type="button" class="btn" data-ov-reset>恢复默认参考线</button></div>`}
      </form>
      <p>绿线和蓝线分别在标准半径的 60% 和 80%。正向指标从 0 到绿线按实测比例绘制，两线之间线性插值，越过蓝线按相同斜率外推。时间和衰减反向计量，超过绿线上限时按上限与实测值之比向内收。DSI 的两线是参考区间两端。EUR 项目线按外、内区间边界落在绿、蓝线上，内区间中点在 100%，向两侧偏离均向内收。选择分位样本后，按原值从低到高绘制，仅表示分布位置。</p>
      <nav>${sources.map(([label, url]) => `<a href="${url}" target="_blank" rel="noreferrer">${label} ↗</a>`).join("")}</nav>
    </details>`;
  }

  const csvMeasurements = {
    cmj_h_cm: ["叉腰 CMJ", "cm"], sj_h_cm: ["叉腰 SJ", "cm"],
    cmja_h_cm: ["摆臂 CMJA", "cm"], cmja_selected_h_cm: ["入选 CMJA · 统一复算", "cm"],
    sja_h_cm: ["摆臂 SJA", "cm"], sl_cmj_l_h_cm: ["左腿 CMJ", "cm"], sl_cmj_r_h_cm: ["右腿 CMJ", "cm"],
    sl_sj_l_h_cm: ["左腿 SJ", "cm"], sl_sj_r_h_cm: ["右腿 SJ", "cm"],
    ash_i_l_n: ["左肩 I 位净峰力", "N"], ash_i_r_n: ["右肩 I 位净峰力", "N"],
    tts_l_ms: ["左腿落地稳定", "ms"], tts_r_ms: ["右腿落地稳定", "ms"],
    imtp_pf_n: ["双腿等长拉力", "N"], sl_imtp_l_n: ["左腿等长拉力", "N"], sl_imtp_r_n: ["右腿等长拉力", "N"],
    hip_ext_iso_n: ["髋伸等长", "N"], ankle_ext_iso_n: ["踝伸等长", "N"],
    cmj_pf_l_n: ["CMJ 左板向心峰值", "N"], cmj_pf_r_n: ["CMJ 右板向心峰值", "N"],
    pogo_free_rsr: ["自由直腿跳 · 现场 RSR", ""], pogo_selected_rsr: ["选中反弹 · 复算时间比", ""],
    pogo_selected_rsi: ["选中反弹 · 复算 RSI", "m/s"],
  };

  function trialDetails(r) {
    const m = r.metrics || {};
    const meta = [
      r.file, r.source_row && "第 " + r.source_row + "–" + r.source_end + " 行", r.time, r.samples ? r.samples + " 行波形" : "仅索引",
      r.sample_counts ? "左板 " + r.sample_counts[0] + " 点，右板 " + r.sample_counts[1] + " 点" : "",
      finite(r.mass_kg) ? "参考体重 " + r.mass_kg + " kg" : "",
      finite(r.origin_s) ? "肩等长评分原点 " + r.origin_s + " s" : "",
      r.hops?.length ? "现场选中第 " + r.hops.join("、") + " 跳" : "",
      r.chosen ? "摆臂跳入选试次" : "", r.reason,
    ].filter(Boolean);
    const items = [
      ["冲量跳高", "h_imp_cm", "cm"], ["腾空法跳高", "h_ft_cm", "cm"], ["起跳用时", "ttt_ms", "ms"],
      ["腾空时间", "flight_ms", "ms"], ["触地时间", "gct_ms", "ms"], ["峰值力", "pf_n", "N"],
      ["静置支撑力", "support_n", "N"], ["峰值功率", "peak_power_w_kg", "W/kg"],
      ["预下沉占体重", "sj_pre_dip_pct_bw", "%"], ["静止时长", "sj_quiet_duration_s", "s"], ["起跳速度", "takeoff_vel_m_s", "m/s"],
      ["稳定时间", "tts_ms", "ms"], ["落地峰值", "landing_pf_n", "N"],
      ["左板峰值", "cmj_pf_l_n", "N"], ["右板峰值", "cmj_pf_r_n", "N"],
    ].filter(([, key]) => finite(m[key])).map(([title, key, u]) => title + " " + m[key] + " " + u);
    const hops = m.pogo_rebounds_all || [];
    return `<details><summary>${escape(r.name)}${r.side && !/[左右]/.test(r.name) ? (r.side === "L" ? "（左）" : "（右）") : ""} · 第 ${Number(r.index)} 次${r.chosen ? " · 入选" : ""}</summary>
      <p>${escape(meta.join(" · "))}</p>
      ${r.qc ? `<p>本地波形校验 · ${escape(r.qc_note || (r.qc === "OK" ? "通过" : r.qc))}</p>` : ""}
      ${items.length ? `<p>本地复算 · ${escape(items.join("，"))}</p>` : ""}
      ${hops.map(h => `<p>${r.hops.includes(h.hop_index) ? "✓ " : ""}反弹 ${Number(h.hop_index)}　触地 ${Number(h.gct_ms)} ms　腾空 ${Number(h.flight_ms)} ms　时间比 ${Number(h.ft_gct)}　跳高 / 触地 ${Number(h.rsi_jh)} m/s</p>`).join("")}
      ${r.qc ? `<details><summary>全部波形指标</summary><pre>${escape(JSON.stringify({ metrics: m, phases_ms: r.phases_ms, warnings: r.warnings }, null, 2))}</pre></details>` : ""}
    </details>`;
  }

  function importPanel(diagnosis, professional = false) {
    const data = diagnosis?.csv_results, ratios = diagnosis?.ratios || [];
    const d = diagnosis?.derived || {}, n = diagnosis?.normalized_input || {};
    const values = { ...d, ...Object.fromEntries(Object.entries(n).filter(([, v]) => finite(v))) };
    if (!finite(n.imtp_pf_n) || d.imtp_is_proxy) delete values.imtp_pf_n;
    if (n.cmj_protocol === "akimbo" && n.cmj_h_m) values.cmj_h_cm = n.cmj_h_m * 100;
    else delete values.cmj_h_cm;
    if (n.sj_h_m && (!n.sj_qc_status || n.sj_qc_status === "valid")) values.sj_h_cm = n.sj_h_m * 100;
    else delete values.sj_h_cm;
    if (!data && !ratios.length && !["ash_i_l_n", "ash_i_r_n", "sja_h_cm", "sl_sj_l_h_cm", "sl_sj_r_h_cm", "pogo_free_rsr"].some(k => finite(values[k]))) return "";
    const readings = Object.entries(csvMeasurements).filter(([key]) => finite(values[key]));
    const eur = ratios.find(r => r.key === "eur");
    const num = (x, digits = 3) => Number(x.toFixed(digits));
    const counts = data?.counts;
    const trialRows = data?.trials || [];
    const trialNumber = kind => {
      const chosen = trialRows.find(t => t.kind === kind && t.status === "已采用");
      return chosen ? "第 " + Number(chosen.index) + " 次 " : "";
    };
    const pogo = trialRows.find(t => t.kind === "POGO_FREE" && t.status === "已采用");
    return `<section class="ov-card csv-readings">
      <header><h3>${data ? "组测成绩与比值" : "本场实测与比值"}</h3>
      ${counts ? `<span>共 ${Number(counts.total)} 次 · 采用 ${Number(counts["已采用"])} · 合格备选 ${Number(counts["合格备选"])} · 未计分 ${Number(counts["未计分"])}</span>` : ""}</header>
      ${eur ? `<p class="csv-eur"><b>叉腰 EUR　${num(eur.value, 4)}</b>　CMJ ${trialNumber("CMJ")}${num(eur.numerator, 6)} cm ÷ SJ ${trialNumber("SJ")}${num(eur.denominator, 6)} cm${counts ? " · 现场采用成绩" : ""}</p>` : ""}
      ${data?.notes?.map(x => `<p>${escape(x)}</p>`).join("") || ""}
      ${readings.length ? `<dl>${readings.map(([key, [title, u]]) => `<div><dt>${title}</dt><dd>${num(values[key])} ${u}</dd></div>`).join("")}</dl>` : ""}
      ${pogo ? `<p>自由直腿跳${pogo.hops.length ? "现场选中第 " + escape(pogo.hops.join("、")) + " 跳" : ""}。${pogo.samples ? "本地识别 " + Number(pogo.metrics.pogo_rebounds_all?.length || 0) + " 次完整反弹。" : ""}现场时间比与本地按 20 N 阈值识别的结果分别展示，不作为 30 cm 跌落跳。</p>` : ""}
      ${ratios.length ? `<details ${professional ? "open" : ""}><summary>自动计算的比值 · ${ratios.length} 项</summary>
        <div class="ov-scroll"><table><thead><tr><th>指标</th><th>计算依据</th><th>结果</th></tr></thead><tbody>
        ${ratios.map(r => `<tr><th>${escape(r.label)}</th><td>${r.gain ? "(" : ""}${num(r.numerator, 6)} ÷ ${num(r.denominator, 6)}${r.gain ? " − 1)" : ""}${r.unit === "%" ? " × 100" : ""}</td><td>${num(r.value, 4)}${escape(r.unit)}</td></tr>`).join("")}
        </tbody></table></div></details>` : ""}
      ${data?.local ? `<details><summary>逐次查看波形指标与本地质控 · ${trialRows.length} 次</summary>
        <div class="ov-scroll"><table><thead><tr><th>试次</th><th>本地质控</th><th>说明</th></tr></thead><tbody>
        ${trialRows.map(r => `<tr><td>${trialDetails(r)}</td><td>${escape(r.status)}</td><td>${escape(r.qc_note)}</td></tr>`).join("")}
        </tbody></table></div></details>` : trialRows.length ? `<details><summary>查看全部 ${trialRows.length} 次采集及原评分</summary>
        <p>主成绩取原系统「已采用」试次。备选与未计分试次不参与主比值。展开项目可查来源及本地复算。</p>
        <div class="ov-scroll"><table><thead><tr><th>试次</th><th>现场状态</th><th>原合格成绩</th><th>统一复算跳高</th></tr></thead><tbody>
          ${trialRows.map(r => `<tr><td>${trialDetails(r)}</td><td>${escape(r.status)}</td>
            <td>${finite(r.score) ? num(r.score, 6) + " <small>" + escape(r.unit) + "</small>" : "—"}</td>
            <td>${finite(r.uniform) ? num(r.uniform, 6) + " cm" : "—"}</td></tr>`).join("")}
        </tbody></table></div></details>` : ""}
    </section>`;
  }

  function buildOverlayModel(overlayEntry) {
    if (!overlayEntry || !overlayEntry.overview) return null;
    const all = allRawRows(overlayEntry.overview);
    return {
      label: overlayEntry.label,
      sex: overlayEntry.overview.sex,
      byKey: new Map(all.map(r => [r.key, r])),
    };
  }

  function overlaySelectorHtml(state, record, activeOverlay) {
    const offline = Boolean(window.WorkbenchAPI.offline);
    const curAid = record.athlete?.id;
    const curSid = record.session_id;
    const histOptions = (!offline && Array.isArray(record.sessions_list) ? record.sessions_list : [])
      .filter(s => String(s.id) !== String(curSid))
      .map(s => `<option value="hist:${escape(s.id)}" ${uiState.overlayKey === `hist:${s.id}` ? "selected" : ""}>历史 · ${escape(s.test_date)} (${escape(s.tier || "-")})</option>`)
      .join("");
    const rosterOptions = (state.squad?.roster || [])
      .filter(r => r.athlete?.id && r.athlete.id !== curAid)
      .map(r => `<option value="ath:${escape(r.athlete.id)}" ${uiState.overlayKey === `ath:${r.athlete.id}` ? "selected" : ""}>队员 · ${escape(r.athlete.name)}${r.athlete.jersey ? " " + escape(r.athlete.jersey) : ""}</option>`)
      .join("");
    if (!histOptions && !rosterOptions) return "";
    return `<div class="ov-overlay-ctrl">
      <label for="ov-overlay-select">同图叠加对比</label>
      <select id="ov-overlay-select" data-ov-overlay>
        <option value="">不叠加（仅看当前）</option>
        ${histOptions ? `<optgroup label="本队员历史场次">${histOptions}</optgroup>` : ""}
        ${rosterOptions ? `<optgroup label="队内其他队员">${rosterOptions}</optgroup>` : ""}
      </select>
      ${activeOverlay ? `<button type="button" class="btn ov-overlay-clear" data-ov-overlay-clear>清除叠加</button>` : ""}
    </div>`;
  }

  function render(state) {
    const view = document.getElementById("view-overview");
    const record = state.analysis;
    const data = record?.diagnosis?.overview;
    if (!data) {
      view.textContent = "当前数据服务尚未更新，请从桌面重新启动工作台。";
      return;
    }
    const offline = Boolean(window.WorkbenchAPI.offline);
    const { ability: defaultAbility, warning: defaultWarning, extra_ability, extra_warning } = model(
      data,
      offline ? data.overrides : snapshot(data)
    );
    const allAbility = [...defaultAbility, ...extra_ability];
    const allWarning = [...defaultWarning, ...extra_warning];

    if (offline && !uiState.memAxes) uiState.memAxes = { ...data.selected_axes };
    const savedAxes = getAxisSelection();
    const activeAbility = selectAxes(allAbility, defaultAbility, savedAxes.ability);
    const activeWarning = selectAxes(allWarning, defaultWarning, savedAxes.warning);
    const isCustomAbility = Array.isArray(savedAxes.ability) && savedAxes.ability.length >= 3 &&
      JSON.stringify(activeAbility.map(r => r.key)) !== JSON.stringify(defaultAbility.map(r => r.key));
    const isCustomWarning = Array.isArray(savedAxes.warning) && savedAxes.warning.length >= 3 &&
      JSON.stringify(activeWarning.map(r => r.key)) !== JSON.stringify(defaultWarning.map(r => r.key));

    // Validate overlay key belongs to a valid option for current athlete; clear stale historical overlay on athlete switch
    if (uiState.overlayKey.startsWith("hist:")) {
      const targetSid = uiState.overlayKey.slice(5);
      const validHist = (record.sessions_list || []).some(s => String(s.id) === targetSid && String(s.id) !== String(record.session_id));
      if (!validHist) uiState.overlayKey = "";
    } else if (uiState.overlayKey === `ath:${record.athlete?.id}`) {
      uiState.overlayKey = "";
    }
    const activeOverlay = uiState.overlayKey ? buildOverlayModel(uiState.overlayCache[uiState.overlayKey]) : null;
    const sexMismatchNote = activeOverlay && activeOverlay.sex && activeOverlay.sex !== data.sex
      ? " · 对比对象与当前性别不同，已统一按当前参考线比例尺标点"
      : "";

    const rows = [...activeAbility, ...activeWarning];
    const { good, weak, neutral } = findings(rows, state.coachTier, record.diagnosis);
    const headline = [good[0] && good[0].title + "达标", weak[0] && "关注" + weak[0].title].filter(Boolean).join("，");
    const gate = record.risk_radar?.safety;
    const signals = gate?.veto ? "本场触发负荷限制，暂缓高冲击训练。先按状态波动与动作复核雷达的提示处理。" :
      record.risk_radar?.qc?.mass_drift ? "同日体重信号波动，请先核对归零与实测体重。" : "";
    const previous = !offline && !rows.some(r => r.present) && record.sessions_list?.findIndex(s => s.id === record.session_id) > 0;

    view.innerHTML = `<div class="ov-summary">
      <div><strong>${escape(headline || "本场以实测记录为主")}</strong>
        <small>按${state.coachTier === "elite" ? "精英" : "普通"}线对照 · 当前画布已测 ${rows.filter(r => r.present).length} / ${rows.length} 项（可点各图右上角「自选指标」自由组合 3 至多项多边形）${escape(sexMismatchNote)}</small>
        ${signals ? `<p>${escape(signals)}</p>` : ""}
        ${previous ? '<button class="btn" type="button" data-ov-earlier>查看上一场实测</button>' : ""}</div>
      <div class="ov-summary-right">
        ${overlaySelectorHtml(state, record, activeOverlay)}
        <div class="ov-legend">
          <span class="ov-red">当前队员</span>
          ${activeOverlay ? `<span class="ov-compare-legend">对比：${escape(activeOverlay.label)}</span>` : ""}
          <span class="ov-green">普通线 / 参考界线</span>
          <span class="ov-blue">精英线 / 参考界线</span>
        </div>
      </div>
    </div>
    ${profileReferenceBar(allAbility, record.diagnosis)}
    <div class="ov-grid-two">
      ${card(
        "ability", activeAbility, allAbility, "运动能力雷达图",
        "项目线用于队内评价。DSI 看区间上下界，EUR 默认看与目标区间的距离。带 * 的点仅作对照，分位线越靠外表示原值越大。",
        activeOverlay, isCustomAbility
      )}
      ${card(
        "warning", activeWarning, allWarning, "对称与落地控制雷达图",
        "向内收的已测项优先排查。站稳越快、刚度衰减越低、左右对称率越高，越靠外。",
        activeOverlay, isCustomWarning
      )}
    </div>
    ${neutral.length ? `<p class="ov-neutral">仅供对照 · ${escape(neutral.join(" "))}</p>` : ""}
    ${targets(rows, offline, activeOverlay)}
    ${importPanel(record.diagnosis)}
    ${good.length || weak.length ? `<div class="ov-grid-two">${column(good, true)}${column(weak, false)}</div>` :
      '<p class="ov-neutral">本次没有可与当前标准比较的项目，保留实测记录，不将空项判为短板。</p>'}`;
  }

  function bind(state, toast, loadAthlete) {
    const pane = document.getElementById("view-overview");
    if (!pane) return;

    function updateTargets(reset, form) {
      if (window.WorkbenchAPI.offline || state.role !== "overview" || !state.analysis) return;
      const data = state.analysis.diagnosis.overview;
      const next = get();
      const rawMap = new Map(allRawRows(data).map(r => [r.key, r]));
      if (reset) {
        for (const row of rawMap.values()) delete next[id(data, row)];
      } else {
        for (const row of rawMap.values()) {
          const firstField = form.elements.namedItem(row.key + "-0-0");
          if (!firstField || !Array.isArray(row.limits)) continue; // Only validate/save rows currently rendered with editable bounds
          const key = id(data, row);
          const choice = form.elements.namedItem(row.key + "-comparison")?.value;
          if (comparisonFor(row, choice)) {
            next[key] = choice;
            continue;
          }
          const inputs = referencePair(row).map((limit, i) => {
            const read = j => Number(form.elements.namedItem(row.key + "-" + i + "-" + j).value);
            return Array.isArray(limit) ? limit.map((_, j) => read(j)) : read(0);
          });
          const values = row.key === "dsi" ? [inputs, inputs] : inputs;
          if (!valid(row, values)) {
            const title = (names[row.key] || [row.key, row.key])[1];
            toast(title + "的参考线有误。时间/衰减类越低越好，区间类精英范围应在普通范围内，其余项目精英线应更高。", true);
            return;
          }
          if (JSON.stringify(values) === JSON.stringify(row.limits)) delete next[key];
          else next[key] = values;
        }
      }
      try { localStorage.setItem(storageKey, JSON.stringify(next)); }
      catch { toast("当前浏览器无法保存参考线。", true); return; }
      render(state);
      const det = document.getElementById("ov-settings");
      if (det) det.open = true;
      toast(reset ? "已恢复本组默认标准。" : "已更新本组参考线和特征对照。");
    }

    function applyAxisSelection(kind, keys, closeAfter = true) {
      const data = state.analysis?.diagnosis?.overview;
      const avail = new Set(
        data
          ? (kind === "ability" ? [...(data.ability || []), ...(data.extra_ability || [])] : [...(data.warning || []), ...(data.extra_warning || [])]).map(r => r.key)
          : []
      );
      const validKeys = Array.isArray(keys) ? keys.filter(k => !avail.size || avail.has(k)) : [];
      if (validKeys.length < 3) {
        uiState.pickerNotice[kind] = "当前数据服务缺少该预设所需的扩展指标，或勾选不足 3 项；请至少勾选 3 项可用指标（如刚升级版本请重启工作台服务）。";
        const noticeEl = pane.querySelector(`[data-ov-picker-notice="${kind}"]`);
        if (noticeEl) noticeEl.textContent = uiState.pickerNotice[kind];
        return false;
      }
      const next = getAxisSelection();
      next[kind] = validKeys;
      saveAxisSelection(next);
      uiState.pickerNotice[kind] = "";
      if (closeAfter) uiState.openPicker[kind] = false;
      render(state);
      toast(`已更新为 ${validKeys.length} 项指标（${polygonName(validKeys.length)}），跨队员切换自动保持相同维度。`);
      return true;
    }

    async function selectOverlay(val) {
      const seq = ++uiState.overlaySeq;
      uiState.overlayKey = val || "";
      if (!val) {
        render(state);
        return;
      }
      delete uiState.overlayCache[val];
      const curRecord = state.analysis;
      if (!curRecord) return;
      let targetAid, targetSid = null, label = "";
      if (val.startsWith("hist:")) {
        targetAid = curRecord.athlete.id;
        targetSid = val.slice(5);
        const sObj = (curRecord.sessions_list || []).find(s => String(s.id) === targetSid);
        label = `历史 ${sObj?.test_date || targetSid}`;
      } else if (val.startsWith("ath:")) {
        targetAid = val.slice(4);
        const rObj = (state.squad?.roster || []).find(r => r.athlete?.id === targetAid);
        label = rObj ? `${rObj.athlete.name}${rObj.test_date ? " " + rObj.test_date : ""}` : targetAid;
      } else {
        return;
      }
      const res = await window.WorkbenchAPI.getAthleteAnalysis(targetAid, null, targetSid).catch(() => null);
      if (seq !== uiState.overlaySeq || uiState.overlayKey !== val) return;
      if (!res?.ok || !res.data?.diagnosis?.overview) {
        uiState.overlayKey = "";
        toast("无法读取对比对象数据，请重试。", true);
        render(state);
        return;
      }
      uiState.overlayCache[val] = { label, overview: res.data.diagnosis.overview };
      render(state);
    }

    pane.addEventListener("submit", event => {
      event.preventDefault();
      const pickerForm = event.target.closest("[data-ov-picker-form]");
      if (pickerForm) {
        const kind = pickerForm.dataset.ovPickerForm;
        const checked = [...pickerForm.querySelectorAll('input[name="axis"]:checked')].map(el => el.value);
        applyAxisSelection(kind, checked, true);
        return;
      }
      if (event.target.id === "ov-targets") {
        updateTargets(false, event.target);
      }
    });

    pane.addEventListener("change", event => {
      const choice = event.target.closest("[data-ov-comparison]");
      if (choice) {
        const row = allRawRows(state.analysis.diagnosis.overview).find(r => r.key === choice.dataset.ovComparison);
        if (!row) return;
        const saved = get()[id(state.analysis.diagnosis.overview, row)];
        const preview = evaluate(row, choice.value || (valid(row, saved) ? saved : null));
        const tr = choice.closest("tr");
        tr.querySelector(".ov-green-cell").innerHTML = referenceCell(preview, 0, false);
        tr.querySelector(".ov-blue-cell").innerHTML = referenceCell(preview, 1, false);
        choice.closest("td").querySelector("small").textContent = preview.source + "（保存后应用）";
        return;
      }
      const overlaySel = event.target.closest("[data-ov-overlay]");
      if (overlaySel) {
        selectOverlay(overlaySel.value);
        return;
      }
      const chk = event.target.closest('.ov-picker-form input[name="axis"]');
      if (chk) {
        const form = chk.closest("[data-ov-picker-form]");
        const kind = form.dataset.ovPickerForm;
        const chip = chk.closest(".ov-chip");
        if (chip) chip.classList.toggle("is-checked", chk.checked);
        const n = form.querySelectorAll('input[name="axis"]:checked').length;
        const cntEl = form.querySelector(`[data-ov-picker-count="${kind}"]`);
        if (cntEl) cntEl.textContent = n >= 3 ? `已选 ${n} 项 · 将绘制${polygonName(n)}` : `已选 ${n} 项（需至少 3 项）`;
        const noticeEl = form.querySelector(`[data-ov-picker-notice="${kind}"]`);
        if (noticeEl && n >= 3) {
          uiState.pickerNotice[kind] = "";
          noticeEl.textContent = "";
        }
      }
    });

    pane.addEventListener("click", event => {
      const toggleBtn = event.target.closest("[data-ov-picker-toggle]");
      if (toggleBtn) {
        const kind = toggleBtn.dataset.ovPickerToggle;
        uiState.openPicker[kind] = !uiState.openPicker[kind];
        uiState.pickerNotice[kind] = "";
        render(state);
        return;
      }
      const closeBtn = event.target.closest("[data-ov-picker-close]");
      if (closeBtn) {
        const kind = closeBtn.dataset.ovPickerClose;
        uiState.openPicker[kind] = false;
        uiState.pickerNotice[kind] = "";
        render(state);
        return;
      }
      const resetPickerBtn = event.target.closest("[data-ov-picker-reset]");
      if (resetPickerBtn) {
        const kind = resetPickerBtn.dataset.ovPickerReset;
        const next = getAxisSelection();
        delete next[kind];
        saveAxisSelection(next);
        uiState.openPicker[kind] = false;
        uiState.pickerNotice[kind] = "";
        render(state);
        toast(`已恢复${kind === "ability" ? "运动能力" : "对称与落地控制"}默认指标组合。`);
        return;
      }
      const clearPickerBtn = event.target.closest("[data-ov-picker-clear]");
      if (clearPickerBtn) {
        const kind = clearPickerBtn.dataset.ovPickerClear;
        const form = pane.querySelector(`[data-ov-picker-form="${kind}"]`);
        if (form) {
          form.querySelectorAll('input[name="axis"]').forEach(el => {
            el.checked = false;
            const chip = el.closest(".ov-chip");
            if (chip) chip.classList.remove("is-checked");
          });
          const cntEl = form.querySelector(`[data-ov-picker-count="${kind}"]`);
          if (cntEl) cntEl.textContent = "已选 0 项（需至少 3 项）";
          const noticeEl = form.querySelector(`[data-ov-picker-notice="${kind}"]`);
          if (noticeEl) noticeEl.textContent = "已清空勾选，请自由选择至少 3 项指标后点击「完成并绘制雷达图」。";
        }
        return;
      }
      const measuredBtn = event.target.closest("[data-ov-picker-measured]");
      if (measuredBtn && state.analysis?.diagnosis?.overview) {
        const kind = measuredBtn.dataset.ovPickerMeasured;
        const data = state.analysis.diagnosis.overview;
        const m = model(data, window.WorkbenchAPI.offline ? data.overrides : snapshot(data));
        const pool = kind === "ability" ? [...m.ability, ...m.extra_ability] : [...m.warning, ...m.extra_warning];
        const presentSet = new Set(pool.filter(r => r.present).map(r => r.key));
        const form = pane.querySelector(`[data-ov-picker-form="${kind}"]`);
        if (form) {
          form.querySelectorAll('input[name="axis"]').forEach(el => {
            el.checked = presentSet.has(el.value);
            const chip = el.closest(".ov-chip");
            if (chip) chip.classList.toggle("is-checked", el.checked);
          });
          const n = presentSet.size;
          const cntEl = form.querySelector(`[data-ov-picker-count="${kind}"]`);
          if (cntEl) cntEl.textContent = n >= 3 ? `已选 ${n} 项 · 将绘制${polygonName(n)}` : `已选 ${n} 项（需至少 3 项）`;
          const noticeEl = form.querySelector(`[data-ov-picker-notice="${kind}"]`);
          if (noticeEl) {
            noticeEl.textContent = n >= 3
              ? "已勾选本场全部已测项，可继续增删或直接点「完成并绘制雷达图」。"
              : `本场仅测得 ${n} 项，请手动多勾几项凑足至少 3 项后再绘制。`;
          }
        }
        return;
      }
      if (event.target.closest("[data-ov-overlay-clear]")) {
        uiState.overlayKey = "";
        render(state);
        return;
      }
      if (event.target.closest("[data-ov-reset]")) {
        updateTargets(true);
        return;
      }
      if (event.target.closest("[data-ov-earlier]") && state.analysis) {
        const { sessions_list, session_id, athlete } = state.analysis;
        const index = sessions_list.findIndex(s => s.id === session_id);
        if (index > 0) loadAthlete(athlete.id, sessions_list[index - 1].id);
      }
    });
  }

  const api = {
    render, bind, importPanel, model, findings, radar, valid, snapshot,
    selectAxes, proportionalRadius, getSelection: () => getAxisSelection(),
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  else window.AthleteOverview = api;
})();

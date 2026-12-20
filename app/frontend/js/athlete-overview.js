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
  };
  const actions = {
    imtp: [
      "在固定姿势中能调动较大的相对力量。保留低次数的基础力量练习，再看这份力量能否在起跳时快速用出来。",
      "同体重下的最大拉力还有提升空间。先统一杠高与髋膝角度，再用可控的蹲、拉训练积累力量，避免靠改变角度抬高读数。"],
    rsi: [
      "在这档落差下能兼顾反弹高度和接地节奏。保留短组反弹练习，观察后几次能否保持高度。",
      "反弹高度与触地时间的组合偏低。先降低落差，看是接触过久还是反弹偏低，别让队员用僵直落地换速度。"],
    eur: [
      "下蹲后起跳与停稳起跳的高度关系处在目标区间。复测时保持同样手位和下蹲深度，两项高度同步提升才有训练价值。",
      "下蹲带来的额外高度有限。先检查静蹲跳有无预先下沉，再练下蹲到底后立即反向蹬起，观察下蹲跳能否提高。"],
    hip: [
      "在这次髋伸姿势下能稳定地对抗外力。保留相同角度的等长推蹬，并在起跑和加速练习中观察骨盆控制。",
      "这次伸髋输出低于目标。先核对足跟位置与起始支撑力，再做定角度伸髋，注意髋部发力时别用腰背代偿。"],
    sj: [
      "停稳后仍能取得较好的起跳高度。保留停顿起蹲和短距离启动，强调一次蹬起，避免先偷蹲再发力。",
      "从静止状态启动的跳高偏低。采用停稳半蹲后快速蹬伸，固定膝角，从侧面确认口令后没有二次下沉。"],
    single: [
      "单脚支撑时保留了较多的双脚跳高。把这种能力用于单脚起跳和跨步衔接，同时观察左右腿各自的绝对高度。",
      "从双脚换到单脚后，跳高损失偏多。先用扶架分腿蹲稳住骨盆，再练单脚蹬伸，比较两侧动作深度。"],
    ankle: [
      "当前姿势下足踝能产生较好的相对推力。保留提踵与短时间等长练习，并观察连续触地时脚跟高度能否维持。",
      "踝伸出力偏低，先固定膝角和足位，练习有支撑的提踵与慢放。保持足跟竖直，再逐步提高蹬地速度。"],
    press: [
      "俯卧伸臂时能向力台传递较好的下压力。保持肩胛和躯干稳定，左右分别重复测试，确认峰值可重复。",
      "手压输出距目标仍有差距。先核对是否扣除了手臂静置重量，再从无痛、低强度的肩胛控制与定角度下压开始。"],
    tts: [
      "接地后能在目标时间内稳住。保留低台落地定住的动作质量，关注足踝、膝盖和躯干是否同时保持稳定。",
      "接地后需要更久才能稳住身体。先减少连续落台和高速急停，用低落差落地定住，观察是否补步、侧倾或翻脚。"],
    pull: [
      "两腿分开做等长拉时峰值接近。维持两侧同量训练，复测时两边都要有足够输出，防止两侧一起下降仍显得对称。",
      "单腿最大拉力分配不均。核对两侧杠高、足位和髋膝角度，先从两侧都能控制的负荷练习，避免直接给低值侧加量。"],
    push: [
      "这次双脚起跳时，两板各自的最大蹬地力接近。保留同步蹬伸练习，另看两侧达到峰值的时刻是否一致。",
      "同一次起跳中，两侧向心峰值力相差较大。先检查站位与起身偏髋，再用双脚停顿起身练均匀蹬地。"],
    height: [
      "左右腿单独起跳的高度接近。保持左右相同手位、下蹲幅度和练习量，继续提升两侧的绝对高度。",
      "左右脚独立起跳的结果不一致。先检查较低一侧的支撑、摆腿和下蹲深度，动作稳定后再增加单脚起跳强度。"],
  };
  const finite = Number.isFinite;
  const fmt = x => String(Number(x.toFixed(Math.abs(x) < 10 ? 2 : 1)));
  const escape = s => String(s ?? "").replace(/[<>&"']/g, c =>
    ({"<":"&lt;",">":"&gt;","&":"&amp;",'"':"&quot;","'":"&#39;"})[c]);
  const unit = u => u === "%" ? "%" : u ? " " + u : "";
  const storageKey = "force-platform.overview-targets.v3";
  const id = (data, row) => [data.sex, row.key, row.protocol || row.unit].join("/");
  const get = () => {
    try { return JSON.parse(localStorage.getItem(storageKey)) || {}; } catch { return {}; }
  };
  const valid = (row, pair) => {
    if (!Array.isArray(pair) || pair.length !== 2) return false;
    const [lo, hi] = pair;
    const positive = x => finite(x) && x > 0;
    if (row.key === "eur") {
      return pair.every(a => Array.isArray(a) && a.length === 2 && a.every(positive)) &&
        lo[0] < hi[0] && hi[0] < hi[1] && hi[1] < lo[1];
    }
    if (!pair.every(positive)) return false;
    if (row.key === "tts") return lo > hi;
    return lo < hi && (row.unit !== "%" || row.key === "single" || hi <= 100);
  };
  function snapshot(data) {
    const settings = get();
    const saved = {};
    for (const row of [...data.ability, ...data.warning]) {
      const k = id(data, row);
      if (valid(row, settings[k])) saved[k] = settings[k];
    }
    return saved;
  }

  // Unified zero-kink constant-step proportional radius mapping across all 12 axes:
  //   Green dashed ring (0.60) = gVal | Blue solid ring (0.80) = bVal | Ring step (0.20) = |bVal - gVal|
  // Every ring (0.20, 0.40, 0.60, 0.80, 1.00) advances by the exact same physical increment with zero slope
  // kinks across the active range, and positive readings below the inner 0.20 ring taper smoothly to 0.06
  // so missing items (0.00 at origin) remain unambiguous.
  function proportionalRadius(key, v, limits, unitStr) {
    const [base, top] = limits;
    if (key === "tts") {
      const step = Math.max(1e-6, base - top);
      const lowRingVal = base + 2 * step;
      const r = v <= lowRingVal
        ? 0.60 + 0.20 * ((base - v) / step)
        : 0.20 * (lowRingVal / Math.max(1e-6, v));
      return Math.min(1.05, Math.max(0.06, r));
    }
    const gVal = key === "eur" ? base[0] : base;
    const bVal = key === "eur" ? (top[0] + top[1]) / 2 : top;
    const step = Math.max(1e-6, bVal - gVal);
    const lowRingVal = gVal - 2 * step;
    let r;
    if (lowRingVal > 0) {
      if (v < lowRingVal) {
        r = 0.20 * (v / lowRingVal);
      } else if (v <= bVal || !(unitStr === "%" && key !== "single")) {
        r = 0.60 + 0.20 * ((v - gVal) / step);
      } else {
        r = 0.80 + 0.20 * ((v - bVal) / Math.max(step, 100 - bVal));
      }
    } else {
      r = v <= gVal
        ? 0.60 * (v / Math.max(1e-6, gVal))
        : 0.60 + 0.20 * ((v - gVal) / step);
    }
    return Math.min(1.05, Math.max(0.06, r));
  }

  function evaluateGrade(key, v, limits) {
    const [base, top] = limits;
    if (key === "tts") {
      const grade = v <= top + 1e-9 ? "elite" : v <= base + 1e-9 ? "regular" : "below";
      const gap = grade === "elite" ? 0 : v - (grade === "below" ? base : top);
      return { grade, gap, high: false };
    }
    if (key === "eur") {
      const high = v > (top[0] + top[1]) / 2;
      if (v >= top[0] - 1e-9 && v <= top[1] + 1e-9) {
        return { grade: "elite", gap: 0, high: false };
      }
      if (v >= base[0] - 1e-9 && v <= base[1] + 1e-9) {
        const gap = v < top[0] ? top[0] - v : v - top[1];
        return { grade: "regular", gap, high: v > top[1] };
      }
      const gap = v < base[0] ? base[0] - v : v - base[1];
      return { grade: "below", gap, high: v > base[1] };
    }
    const grade = v >= top - 1e-9 ? "elite" : v >= base - 1e-9 ? "regular" : "below";
    const gap = grade === "elite" ? 0 : (grade === "below" ? base : top) - v;
    return { grade, gap, high: false };
  }

  function evaluate(raw, custom) {
    const edited = valid(raw, custom);
    const limits = edited ? custom : raw.limits;
    const [short, title] = raw.protocol === "pogo_free" ? ["直腿 RSI","自由直腿跳反应力量"] : names[raw.key];
    const v = raw.value, present = finite(v) && v > 0;
    const provisional = !edited && raw.provisional;
    let radius = 0, grade = "missing", gap = 0, high = false;
    if (present) {
      radius = proportionalRadius(raw.key, v, limits, raw.unit);
      ({ grade, gap, high } = evaluateGrade(raw.key, v, limits));
      if (provisional) grade = "observation";
    }
    const status = {
      missing: "未测",
      observation: "仅展示",
      below: raw.key === "eur" ? (high ? "偏高（超平衡区）" : "偏低（低于平衡区）") : "未达普通线",
      regular: raw.key === "eur" ? "合理平衡区" : "达普通线",
      elite: raw.key === "eur" ? "理想平衡区" : "达精英线",
    }[grade];
    const eurTag = raw.key === "eur" && present && grade === "below" ? (high ? " 偏高" : " 偏低") : "";
    const label = present ? fmt(v) + unit(raw.unit) + eurTag : "0 · 未测";
    return {...raw, short,title,label,status,present,grade,radius,gap,high,limits,edited,provisional,
      source: edited ? "本机队内自定线" : raw.source};
  }

  function model(data, settings = {}) {
    const rows = list => list.map(row => evaluate(row, settings[id(data, row)]));
    return {ability:rows(data.ability), warning:rows(data.warning)};
  }

  const round = n => Math.round(n*100)/100;
  function radar(rows, heading) {
    const n = rows.length;
    function point(i, r) {
      const angle = 2 * Math.PI * i / n;
      return [round(220 + Math.sin(angle) * r), round(176 - Math.cos(angle) * r)];
    }
    const coords = fraction => rows.map((row, i) => point(i, 116 * (fraction ?? row.radius)).join(",")).join(" ");
    const polygon = (style, r) => `<polygon class="ov-${style}" points="${coords(r)}"/>`;
    return `<svg class="ov-chart" viewBox="0 0 440 352" role="img" aria-label="${heading} · ${n} 项">
      <title>${heading} · 各轴按实测数值同比例向外绘制，缺测项在中心</title>
      <g class="ov-grid">${[1,.8,.6,.4,.2].map(r=>polygon("ring",r)).join("")}
        ${rows.map((row,i)=>{const [x,y]=point(i,116); return `<line x1="220" y1="176" x2="${x}" y2="${y}"/>`;}).join("")}
      </g>
      ${polygon("regular",.60)}${polygon("elite",.80)}${polygon("athlete",null)}
      ${rows.map((row,i)=>{
        const [x,y]=point(i,row.radius*116), [tx,ty]=point(i, i % (n/2) === 0 ? 145 : 154);
        return `<g class="ov-axis" data-key="${row.key}" data-grade="${row.grade}" data-high="${row.high ? "true" : "false"}">
          <title>${escape(row.title + " · " + row.label + (row.present ? " · " + row.basis : ""))}</title>
          <circle class="ov-point" cx="${x}" cy="${y}" r="${row.present ? 4.4 : 3.4}"/>
          <text x="${tx}" y="${ty-3}">${escape(row.short)}</text>
          <text class="ov-reading" x="${tx}" y="${ty+14}">${escape(row.label)}${row.present && row.provisional ? "*" : ""}</text>
        </g>`;
      }).join("")}
    </svg>`;
  }

  function card(rows,title,description) {
    const count = rows.filter(r=>r.present).length;
    return `<section class="ov-card">
      <header><h3>${title}</h3><span>已测 ${count} / ${rows.length}</span></header>
      ${radar(rows,title)}<p>${description}</p></section>`;
  }

  function explain(row, rows, shortfall) {
    const find = key => rows.find(r => r.key === key && r.present);
    const below = key => find(key)?.grade === "below";
    const pass = key => ["elite","regular"].includes(find(key)?.grade);
    if (row.key === "eur") {
      const hiLim = fmt(row.grade === "below" ? row.limits[0][1] : row.limits[1][1]);
      if (row.high && shortfall) return `下蹲借力比偏高（>${hiLim}），说明更依赖下蹲惯性、停稳起跳与最大力量储备相对偏弱。建议着重提升最大力量（深蹲/等长拉）与静止起跳，并核对两次跳的测高方法一致。`;
      if (below("sj") && !shortfall) return "两种跳的高度比例在目标内，但静蹲跳仍低于普通线。优先提高静止起跳输出，别为了抬高比值牺牲静蹲跳。";
    }
    if (row.key === "sj" && shortfall && pass("imtp")) return "等长拉力已达标，停稳后的起跳高度仍有差距。把部分慢速力量练习换成轻负荷快速起身，关注第一下能否迅速蹬起。";
    if (row.key === "height" && pass("height") && below("single"))
      return "两侧跳高相近，但单脚相对双脚的高度仍偏低。保留两侧相同的练习量，同时提高独立支撑和蹬伸能力。";
    if (row.key === "single" && below("height") && !shortfall)
      return "单脚相对双脚的表现达到参考线，但两腿高度差仍较大。训练中分别记录左右腿的完成质量。";
    if (row.key === "rsi" && shortfall && pass("sj"))
      return "停稳起跳高度已达标，快速反弹仍有差距。先降低落差，分开观察反弹高度和触地时间，避免盲目增加大重量训练。";
    return actions[row.key][shortfall ? 1 : 0];
  }

  function findings(rows, tier, diag) {
    const good = [], weak = [], neutral = [];
    const advanced = tier === "elite";
    for (const row of rows) {
      if (!row.present) continue;
      if (row.provisional) {
        const note = {
          press: "保持单臂伸直，肩膀不耸起，按同一手位复测，比较左右臂和个人历次成绩。",
          hip: "保留桥式起始支撑力再换算目标，避免把足跟位置改变带来的差异当成力量变化。",
          ankle: "坐姿提踵应在相同膝角和固定方式下比较，避免套用站姿踝伸目标。",
          rsi: row.protocol === "pogo_free" ? "取现场选中的反弹逐跳复算，单独比较同测法成绩。" : "保持同一箱高，记录触地时间和反弹高度。当前示意线取自男子样本。",
        }[row.key];
        neutral.push(row.title + " " + row.label + "。" + (note || ""));
        continue;
      }
      const shortfall = row.grade === "below" || (advanced && row.grade === "regular");
      const target = row.grade === "below" ? "普通" : "精英";
      const extra = shortfall && row.gap > 0 ?
        " · 距" + target + "线差 " + fmt(row.gap) + (row.unit === "%" ? " 个百分点" : unit(row.unit)) : "";
      const value = row.label + " · " + row.status + extra;
      const detail = row.basis && (["pull","push","height","single","tts"].includes(row.key)) ? row.basis : "";
      (shortfall ? weak : good).push({title:row.title, value, detail, text:explain(row,rows,shortfall),
        rank: shortfall && ["tts","pull","push","height"].includes(row.key) ? 0 : row.grade === "regular" ? 2 : 1});
    }
    // A squat-only or height-only session still deserves an explanation. Keep
    // supporting tests out of the two fixed sets of radar axes.
    const additional = {
      pc_rel: ["高翻相对重量","快速伸髋和接杠已有一定基础，保持动作速度和技术质量。","先练较轻重量下的伸髋和接杠衔接，动作稳定再加重量。"],
      floor_clean_rel: ["地面高翻","从地面发力到快速伸髋的力量达到目标，可以低次数维护动作速度。","先控制离地阶段的姿势，再练杠铃过膝后的加速。技术稳定后逐步加重。"],
      rfd_bw_s: ["相对发力率","短时间提高出力的能力达到参考线，保留充分休息下的快速发力练习。","保持起始姿势一致，练听口令快速发力。复测时留意启动是否变快。"],
      rfdi_pct: ["前 250 毫秒发力比例","在起动早期能调动较多力量，同时关注峰值力水平。","早期出力占比较低。先核对起点，再用少量短促的快速推蹬改善启动。"],
      bcr: ["高翻与深蹲重量比","快速举起重量和深蹲力量的比例达到目标。继续保持高翻的伸髋节奏。","高翻相对深蹲重量偏低，先检查接杠熟练度，再安排快速伸髋练习。"],
      cmj_asym_con_abs: ["蹬伸冲量左右差","起跳时两侧的累计发力接近，仍需留意峰值和时序。","起跳阶段两侧累计发力不均。检查双脚站位，再做停顿起身，观察骨盆是否偏移。"],
      tts_asym_abs: ["落地冲击左右差","两脚承受的冲击峰值接近。继续观察能否不补步地站稳。","落地缓冲不均，先降低落差，录像观察是否偏髋、躯干侧倾。"],
      ila_rsi_pct: ["单腿反跳效率差","两脚反弹节奏接近，保持同一落差下的双侧质量。","两脚的反弹效率差距较大，分开核对各自触地时间与跳高。"],
      ila_h_pct: ["单腿反跳高度差","两侧落地后再起跳的高度接近，继续保持左右同量。","两腿反跳高度存在差距，先降低落差，比较较低侧的支撑和蹬伸。"],
      sl_ct_diff_ms: ["单腿反跳触地时差","两侧接触地面的时长接近，后续观察两腿能否同步提高反弹高度。","先检查更慢一侧是否多蹲或脚跟下沉，再调整反跳节奏。"],
      hop10_asym_abs: ["连续跳支撑差","连续反弹中两侧支撑相近，保持节奏和稳定性。","检查后段是否偏向一侧，先拆成短组，动作变形前收组。"],
      dj30_asym_abs: ["跌落跳左右差","落地到反弹时双方分工接近，保持同步蹬地。","降低跳箱高度，先确认两脚同步接地，再练反弹。"],
      gamma_dj: ["升箱后反弹保持率","提高箱高后仍能维持反弹表现，保留可控落差。","升高箱子后反弹效率下降，不继续增加落差，先保持低箱动作质量。"],
      usr: ["单腿反弹保留比例","单脚快速反跳能保留较多双脚反弹能力。继续观察两腿各自的表现。","单腿反弹相对双腿偏低。先练习稳定单腿支撑，再逐步恢复快速蹬地。"],
      sq_rel: ["深蹲相对力量","已有负重蹲起基础，保持深度一致，再检查这份力量能否快速用到起跳。","先用能稳定完成的重量练全程蹲起，起身不偏髋再递增加重。"],
      dl_rel: ["硬拉相对力量","髋部拉起重量达到参考线，可保留低次数髋铰链练习。","先把髋向后移和躯干稳定练好，逐步提高同动作的负荷。"],
      cmj_h_cm: ["双脚下蹲跳高","能取得较好的双脚起跳高度，继续观察是否需要越来越长的时间完成。","固定手位和下蹲幅度，先练一次连贯的屈伸，避免只靠蹲深换高度。"],
      mcp_w_kg: ["起跳峰值功率","短时蹬伸输出达标，保留少量快速起跳并确保充分休息。","关注蹬地加速能力，练习轻负荷半蹲快速起身，动作变慢就停组。"],
      rsi_mod: ["下蹲跳起跳效率","在起跳高度与动作时间之间取得较好平衡，保持现有节奏。","观察下蹲到底后有无多余停顿，先保持高度，再尝试缩短发力时间。"],
      sdi_10_pct: ["连续跳刚度维持","后段刚度保持在目标内，继续关注连续跳的高度和落地控制。","后段弹跳刚度下降较多，把长串连跳拆短，出现下沉或拖地就收组。"],
      cmj_asym_ecc_abs: ["下蹲制动左右差","下蹲刹车时左右差在参考线内，继续观察落地是否也均匀。","下蹲刹车时两侧分工不均。先从低冲击定住练习开始，检查骨盆是否偏移。"],
    };
    for (const m of diag?.standards?.tier_benchmarks || []) {
      if (!finite(m.value) || !Object.hasOwn(additional,m.key)) continue;
      if (m.key === "mcp_w_kg" && diag.derived?.mcp_is_est) continue;
      if (["cmj_h_cm","mcp_w_kg","rsi_mod","cmj_asym_ecc_abs"].includes(m.key) && diag.normalized_input?.cmj_protocol !== "akimbo") continue;
      const ok = advanced ? m.meets_elite : m.meets_regular;
      const [title,strong,weakness] = additional[m.key];
      (ok ? good : weak).push({title, value:fmt(m.value)+unit(m.unit)+" · "+
        (m.meets_elite ? "达精英线" : m.meets_regular ? "达普通线" : "未达普通线"),
        detail:"补充实测 · 工作台分组线", text:ok ? strong : weakness, rank:3});
    }
    for (const group of [good,weak]) group.sort((a,b)=>a.rank-b.rank);
    return {good,weak,neutral};
  }

  function column(list, strong) {
    const title = strong ? "优势与保持方向" : "短板与改进方向";
    const empty = strong ? "当前实测还没有达到所选线的项目。" : "本次可评项目均达到所选线，继续关注动作质量。";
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
    ["SJ 与 EUR 样本", "https://valdperformance.com/news/understanding-the-eccentric-utilization-ratio-eur"],
    ["跑姿髋踝等长", "https://valdperformance.com/news/run-specific-isometrics-what-i-have-changed-and-learned-since-2023"],
    ["髋伸起始支撑力", "https://valdperformance.com/en/news/pre-season-assessments-and-monitoring"],
    ["30 cm 反跳样本", "https://cdn.uksca.org.uk/assets/pdfs/UkscaIqPdfs/comparing-drop-jumps-with-105-repeated-jumps-to-measure-reactive-strength-index-637302405560399773.pdf"],
    ["坐姿踝伸研究", "https://www.sciencedirect.com/science/article/pii/S1466853X26001288"],
    ["坐姿踝伸橄榄球样本", "https://pubmed.ncbi.nlm.nih.gov/37003219/"],
    ["俯卧手压 ASH", "https://support.vald.com/hc/en-au/articles/4999891912345-ForceDecks-Test-Protocol-Athletic-Shoulder-ASH-Test"],
    ["左右差的解释范围", "https://pubmed.ncbi.nlm.nih.gov/33770741/"],
  ];
  function targets(data, rows, offline) {
    const cell = (row, target, col) => {
      const value = Array.isArray(target) ? target : [target];
      const prefix = row.key === "tts" ? "≤ " : value.length === 1 ? "≥ " : "";
      return prefix + value.map((v, j) => offline ? v :
        `<input type="number" min="0.0001" step="any" required name="${row.key}-${col}-${j}" value="${v}"
          aria-label="${row.title}${col ? "精英" : "普通"}线${value.length === 2 ? j ? "上界" : "下界" : ""}">`).join(" – ");
    };
    return `<details id="ov-settings" class="ov-card ov-settings"><summary>指标明细与参考线${offline ? "" : "设置"}</summary>
      <p>绿色和蓝色分别对应普通、精英目标。VALD 按测试方法和人群提供常模，两档分界采用下表标注的样本或工作台目标。带 * 的示意项不计入优缺点。${offline ? "" : "本机修改只影响整体分析，按性别和测法保存。"}</p>
      <form id="ov-targets"><div class="ov-scroll"><table>
        <thead><tr><th>项目 / 单位</th><th>本场</th><th>普通线</th><th>精英线</th><th>测法与依据</th></tr></thead>
        <tbody>${rows.map(r=>`<tr><th>${escape(r.title)}<small>${escape(r.unit)}</small></th>
          <td>${escape(r.present ? fmt(r.value) : "未测")}<small>${escape(r.present ? r.status : "图上取 0")}</small></td>
          <td>${cell(r,r.limits[0],0)}</td><td>${cell(r,r.limits[1],1)}</td>
          <td>${escape(r.present ? r.basis : "")}<small>${escape(r.source)}</small></td></tr>`).join("")}</tbody>
      </table></div>
      ${offline ? "" : `<div class="ov-buttons"><button type="submit" class="btn btn-primary">保存本机参考线</button>
        <button type="button" class="btn" data-ov-reset>恢复默认参考线</button></div>`}
      </form>
      <p>参考线是训练对照。各轴均按等步长实测比例单调向外绘制（绿虚线为普通线，蓝实线为精英线，相邻环间距恒等于普通与精英之差）。稳定时间取较慢一侧，越短越靠外；左右对称率取低值除以高值。借力比（EUR）按比值等比向外延伸（1.12–1.25 理想平衡，1.08–1.30 合理；&gt;1.30 延伸至蓝线外圈并标注“偏高”，提示着重提升最大力量与静蹲跳）。图上各轴分别换算，不能用图形面积估算受伤概率。</p>
      <nav>${sources.map(([label,url])=>`<a href="${url}" target="_blank" rel="noreferrer">${label} ↗</a>`).join("")}</nav>
    </details>`;
  }

  const csvMeasurements = {
    cmj_h_cm:["叉腰 CMJ","cm"], sj_h_cm:["叉腰 SJ","cm"],
    cmja_h_cm:["摆臂 CMJA","cm"], cmja_selected_h_cm:["入选 CMJA · 统一复算","cm"],
    sja_h_cm:["摆臂 SJA","cm"], sl_cmj_l_h_cm:["左腿 CMJ","cm"], sl_cmj_r_h_cm:["右腿 CMJ","cm"],
    sl_sj_l_h_cm:["左腿 SJ","cm"], sl_sj_r_h_cm:["右腿 SJ","cm"],
    ash_i_l_n:["左肩 I 位净峰力","N"], ash_i_r_n:["右肩 I 位净峰力","N"],
    tts_l_ms:["左腿落地稳定","ms"], tts_r_ms:["右腿落地稳定","ms"],
    imtp_pf_n:["双腿等长拉力","N"], sl_imtp_l_n:["左腿等长拉力","N"], sl_imtp_r_n:["右腿等长拉力","N"],
    hip_ext_iso_n:["髋伸等长","N"], ankle_ext_iso_n:["踝伸等长","N"],
    cmj_pf_l_n:["CMJ 左板向心峰值","N"], cmj_pf_r_n:["CMJ 右板向心峰值","N"],
    pogo_free_rsr:["自由直腿跳 · 现场 RSR",""], pogo_selected_rsr:["选中反弹 · 复算时间比",""],
    pogo_selected_rsi:["选中反弹 · 复算 RSI","m/s"],
  };

  function trialDetails(r) {
    const m = r.metrics || {};
    const meta = [
      r.file, r.source_row && "第 "+r.source_row+"–"+r.source_end+" 行", r.time, r.samples ? r.samples + " 行波形" : "仅索引",
      r.sample_counts ? "左板 "+r.sample_counts[0]+" 点，右板 "+r.sample_counts[1]+" 点" : "",
      finite(r.mass_kg) ? "参考体重 " + r.mass_kg + " kg" : "",
      finite(r.origin_s) ? "肩等长评分原点 " + r.origin_s + " s" : "",
      r.hops?.length ? "现场选中第 " + r.hops.join("、") + " 跳" : "",
      r.chosen ? "摆臂跳入选试次" : "", r.reason,
    ].filter(Boolean);
    const items = [
      ["冲量跳高","h_imp_cm","cm"],["腾空法跳高","h_ft_cm","cm"],["起跳用时","ttt_ms","ms"],
      ["腾空时间","flight_ms","ms"],["触地时间","gct_ms","ms"],["峰值力","pf_n","N"],
      ["静置支撑力","support_n","N"],["峰值功率","peak_power_w_kg","W/kg"],
      ["预下沉占体重","sj_pre_dip_pct_bw","%"],["静止时长","sj_quiet_duration_s","s"],["起跳速度","takeoff_vel_m_s","m/s"],
      ["稳定时间","tts_ms","ms"],["落地峰值","landing_pf_n","N"],
      ["左板峰值","cmj_pf_l_n","N"],["右板峰值","cmj_pf_r_n","N"],
    ].filter(([,key])=>finite(m[key])).map(([title,key,u])=>title+" "+m[key]+" "+u);
    const hops = m.pogo_rebounds_all || [];
    return `<details><summary>${escape(r.name)}${r.side && !/[左右]/.test(r.name) ? (r.side==="L" ? "（左）" : "（右）") : ""} · 第 ${Number(r.index)} 次${r.chosen ? " · 入选" : ""}</summary>
      <p>${escape(meta.join(" · "))}</p>
      ${r.qc ? `<p>本地波形校验 · ${escape(r.qc_note || (r.qc === "OK" ? "通过" : r.qc))}</p>` : ""}
      ${items.length ? `<p>本地复算 · ${escape(items.join("，"))}</p>` : ""}
      ${hops.map(h=>`<p>${r.hops.includes(h.hop_index) ? "✓ " : ""}反弹 ${Number(h.hop_index)}　触地 ${Number(h.gct_ms)} ms　腾空 ${Number(h.flight_ms)} ms　时间比 ${Number(h.ft_gct)}　跳高 / 触地 ${Number(h.rsi_jh)} m/s</p>`).join("")}
      ${r.qc ? `<details><summary>全部波形指标</summary><pre>${escape(JSON.stringify({metrics:m,phases_ms:r.phases_ms,warnings:r.warnings},null,2))}</pre></details>` : ""}
    </details>`;
  }

  function importPanel(diagnosis, professional=false) {
    const data = diagnosis?.csv_results, ratios = diagnosis?.ratios || [];
    const d = diagnosis?.derived || {}, n = diagnosis?.normalized_input || {};
    const values = {...d, ...Object.fromEntries(Object.entries(n).filter(([,v])=>finite(v)))};
    if (!finite(n.imtp_pf_n) || d.imtp_is_proxy) delete values.imtp_pf_n;
    if (n.cmj_protocol === "akimbo" && n.cmj_h_m) values.cmj_h_cm = n.cmj_h_m * 100;
    else delete values.cmj_h_cm;
    if (n.sj_h_m && (!n.sj_qc_status || n.sj_qc_status === "valid")) values.sj_h_cm = n.sj_h_m * 100;
    else delete values.sj_h_cm;
    if (!data && !ratios.length && !["ash_i_l_n","ash_i_r_n","sja_h_cm","sl_sj_l_h_cm","sl_sj_r_h_cm","pogo_free_rsr"].some(k=>finite(values[k]))) return "";
    const readings = Object.entries(csvMeasurements).filter(([key])=>finite(values[key]));
    const eur = ratios.find(r=>r.key==="eur");
    const num = (x,digits=3) => Number(x.toFixed(digits));
    const counts = data?.counts;
    const trialRows = data?.trials || [];
    const trialNumber = kind => {
      const chosen = trialRows.find(t=>t.kind===kind && t.status==="已采用");
      return chosen ? "第 "+Number(chosen.index)+" 次 " : "";
    };
    const pogo = trialRows.find(t=>t.kind==="POGO_FREE"&&t.status==="已采用");
    return `<section class="ov-card csv-readings">
      <header><h3>${data ? "组测成绩与比值" : "本场实测与比值"}</h3>
      ${counts ? `<span>共 ${Number(counts.total)} 次 · 采用 ${Number(counts["已采用"])} · 合格备选 ${Number(counts["合格备选"])} · 未计分 ${Number(counts["未计分"])}</span>` : ""}</header>
      ${eur ? `<p class="csv-eur"><b>叉腰 EUR　${num(eur.value,4)}</b>　CMJ ${trialNumber("CMJ")}${num(eur.numerator,6)} cm ÷ SJ ${trialNumber("SJ")}${num(eur.denominator,6)} cm${counts ? " · 现场采用成绩" : ""}</p>` : ""}
      ${data?.notes?.map(x=>`<p>${escape(x)}</p>`).join("") || ""}
      ${readings.length ? `<dl>${readings.map(([key,[title,u]])=>`<div><dt>${title}</dt><dd>${num(values[key])} ${u}</dd></div>`).join("")}</dl>` : ""}
      ${pogo ? `<p>自由直腿跳${pogo.hops.length ? "现场选中第 "+escape(pogo.hops.join("、"))+" 跳" : ""}。${pogo.samples ? "本地识别 "+Number(pogo.metrics.pogo_rebounds_all?.length || 0)+" 次完整反弹。" : ""}现场时间比与本地按 20 N 阈值识别的结果分别展示，不作为 30 cm 跌落跳。</p>` : ""}
      ${ratios.length ? `<details ${professional ? "open" : ""}><summary>自动计算的比值 · ${ratios.length} 项</summary>
        <div class="ov-scroll"><table><thead><tr><th>指标</th><th>计算依据</th><th>结果</th></tr></thead><tbody>
        ${ratios.map(r=>`<tr><th>${escape(r.label)}</th><td>${r.gain?"(":""}${num(r.numerator,6)} ÷ ${num(r.denominator,6)}${r.gain?" − 1)":""}${r.unit==="%"?" × 100":""}</td><td>${num(r.value,4)}${escape(r.unit)}</td></tr>`).join("")}
        </tbody></table></div></details>` : ""}
      ${data?.local ? `<details><summary>逐次查看波形指标与本地质控 · ${trialRows.length} 次</summary>
        <div class="ov-scroll"><table><thead><tr><th>试次</th><th>本地质控</th><th>说明</th></tr></thead><tbody>
        ${trialRows.map(r=>`<tr><td>${trialDetails(r)}</td><td>${escape(r.status)}</td><td>${escape(r.qc_note)}</td></tr>`).join("")}
        </tbody></table></div></details>` : trialRows.length ? `<details><summary>查看全部 ${trialRows.length} 次采集及原评分</summary>
        <p>主成绩取原系统「已采用」试次。备选与未计分试次不参与主比值。展开项目可查来源及本地复算。</p>
        <div class="ov-scroll"><table><thead><tr><th>试次</th><th>现场状态</th><th>原合格成绩</th><th>统一复算跳高</th></tr></thead><tbody>
          ${trialRows.map(r=>`<tr><td>${trialDetails(r)}</td><td>${escape(r.status)}</td>
            <td>${finite(r.score) ? num(r.score,6)+" <small>"+escape(r.unit)+"</small>" : "—"}</td>
            <td>${finite(r.uniform) ? num(r.uniform,6)+" cm" : "—"}</td></tr>`).join("")}
        </tbody></table></div></details>` : ""}
    </section>`;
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
    const {ability,warning} = model(data,offline ? data.overrides : snapshot(data));
    const rows = [...ability,...warning];
    const {good,weak,neutral} = findings(rows,state.coachTier,record.diagnosis);
    const headline = [good[0] && good[0].title + "达标", weak[0] && "优先改善" + weak[0].title].filter(Boolean).join("，");
    const gate = record.risk_radar?.safety;
    const signals = gate?.veto ? "本场触发负荷限制，暂缓高冲击训练。先按风险雷达的提示处理。" :
      record.risk_radar?.qc?.mass_drift ? "同日体重信号波动，请先核对归零与实测体重。" : "";
    const previous = !offline && !rows.some(r=>r.present) && record.sessions_list?.findIndex(s=>s.id===record.session_id)>0;
    view.innerHTML = `<div class="ov-summary">
      <div><strong>${escape(headline || "本场以实测记录为主")}</strong>
        <small>按${state.coachTier === "elite" ? "精英" : "普通"}线解读 · 本场 ${rows.filter(r=>r.present).length} / 12 项 · 缺测在图上取 0，不计入优缺点</small>
        ${signals ? `<p>${escape(signals)}</p>` : ""}
        ${previous ? '<button class="btn" type="button" data-ov-earlier>查看上一场实测</button>' : ""}</div>
      <div class="ov-legend"><span class="ov-red">运动员</span><span class="ov-green">普通线</span><span class="ov-blue">精英线</span></div>
    </div>
    <div class="ov-grid-two">
      ${card(ability,"运动能力雷达图","各轴按实测数值同比例向外延伸（绿虚线=普通线，蓝实线=精英线；EUR 超出 1.30 属偏高，提示补最大力量）。")}
      ${card(warning,"伤病预警雷达图","向内收的已测项优先排查。站稳越快、左右对称率越高，越靠外。")}
    </div>
    ${neutral.length ? `<p class="ov-neutral">* 仅对照示意线，校准后参与评价。${escape(neutral.join(" "))}</p>` : ""}
    ${targets(data,rows,offline)}
    ${importPanel(record.diagnosis)}
    ${good.length || weak.length ? `<div class="ov-grid-two">${column(good,true)}${column(weak,false)}</div>` :
      '<p class="ov-neutral">本次没有可与当前标准比较的项目，保留实测记录，不将空项判为短板。</p>'}`;
  }

  function bind(state, toast, loadAthlete) {
    if (window.WorkbenchAPI.offline) return;
    function update(reset, form) {
      if (state.role !== "overview" || !state.analysis) return;
      const data = state.analysis.diagnosis.overview;
      const next = get();
      for (const row of [...data.ability,...data.warning]) {
        const key = id(data,row);
        if (reset) { delete next[key]; continue; }
        const values = row.limits.map((limit,i) => {
          const read = j => Number(form.elements.namedItem(row.key+"-"+i+"-"+j).value);
          return Array.isArray(limit) ? limit.map((_,j)=>read(j)) : read(0);
        });
        if (!valid(row,values)) {
          toast(names[row.key][1] + "的参考线有误。稳住时间越短越好，借力比精英区间应在普通区间内，其余项目精英线应更高。",true);
          return;
        }
        if (JSON.stringify(values) === JSON.stringify(row.limits)) delete next[key];
        else next[key] = values;
      }
      try { localStorage.setItem(storageKey,JSON.stringify(next)); }
      catch { toast("当前浏览器无法保存参考线。",true); return; }
      render(state);
      document.getElementById("ov-settings").open = true;
      toast(reset ? "已恢复本组默认标准。" : "已更新本组参考线和优缺点解读。");
    }
    const pane = document.getElementById("view-overview");
    pane.addEventListener("submit",event=>{event.preventDefault();update(false,event.target);});
    pane.addEventListener("click",event=>{
      if (event.target.closest("[data-ov-reset]")) update(true);
      if (event.target.closest("[data-ov-earlier]") && state.analysis) {
        const {sessions_list,session_id,athlete} = state.analysis;
        const index = sessions_list.findIndex(s=>s.id===session_id);
        if (index>0) loadAthlete(athlete.id, sessions_list[index-1].id);
      }
    });
  }

  const api = {render, bind, importPanel, model, findings, radar, valid, snapshot};
  if (typeof module === "object" && module.exports) module.exports = api;
  else window.AthleteOverview = api;
})();

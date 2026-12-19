/* Each plan is a coaching example. A measured task selects the cue and follow-up.
 * Symptoms are questions for the athlete, never inferred clinical findings. */
(function () {
  "use strict";
  const tracks = {
    landing: {
      domain: "asymmetry", title: "制动与落地控制", cue: "先练刹住，再练起跳",
      meaning: "落地阶段要接住身体重量。看两脚能否同时承重，屈髋屈膝后能否稳住，不能从垂直力读出膝内扣。",
      avoid: "撤掉高箱跳深、连续抢跳和高速急停转向",
      drill: "从踮脚快速下沉到半蹲，双脚留在地面，定住 2 秒。做 2 组 × 4 次，组间休息 60 秒。",
      cueing: "从正面看骨盆有没有移向一侧，膝盖是否跟随脚尖。出现挪脚或偏移就减小下沉幅度。",
      check: "固定起始高度和手位，看站稳是否更快、两侧是否更均匀。连续两组都能定住再尝试低台落地。",
    },
    support: {
      domain: "asymmetry", title: "单腿支撑与左右协调", cue: "两侧都练，按控制较差的一侧定量",
      meaning: "单腿接地时要独立稳住髋、膝、踝。先看脚踝是否晃动、躯干是否侧倒，再看两边起跳节奏。",
      avoid: "把单脚跨跳和急转折返换成有支撑的单腿控制",
      drill: "扶架做单腿浅蹲，每侧 2 组 × 5 次，下放 3 秒，底部停 1 秒，组间休息 60 秒。",
      cueing: "先做较难控制的一侧，足跟和前脚掌都压稳，另一侧做相同次数。不要给低值侧额外加组。",
      check: "同一侧、同一动作复看。两侧都能不晃、不挪脚完成后，先撤手扶，再加速度。",
    },
    push: {
      domain: "asymmetry", title: "双侧推蹬分工", cue: "先把蹬地做匀",
      meaning: "发力分配和落地分配是两件事。检查起身时是否偏髋、转身，或一只脚先离地。",
      avoid: "减少单侧大重量蹬伸与全力启动",
      drill: "扶架分腿蹲，每侧 2 组 × 5 次，底部停 2 秒再平稳蹬起，组间休息 75 秒。",
      cueing: "脚距做标记，骨盆朝前，前脚全掌踩稳。镜头从正面拍，若起身偏向一边就减轻负重。",
      check: "保持脚位、下蹲深度和手位一致，复看同一阶段的左右差。两边轨迹一致再加负重。",
    },
    calf: {
      domain: "asymmetry", title: "小腿与足踝出力", cue: "先把提踵做稳",
      meaning: "踝跖屈参与蹬地。分别观察屈膝和伸膝时提踵的高度和控制，等长峰值不能直接反映跟腱受力。",
      avoid: "减少直膝快跳、上坡冲刺和密集踝跳",
      drill: "扶架双脚提踵，顶端停 1 秒，用 3 秒放下。做 2 组 × 6 次，组间休息 60 秒。",
      cueing: "膝角保持一致，脚跟竖直升降。若一侧先掉下去，缩小幅度，不做弹震。",
      check: "同一膝角、相同装置复看踝力。动作对称且次晨没有新不适，才增加一次或一组。",
    },
    posterior: {
      domain: "asymmetry", title: "后侧链伸髋出力", cue: "先找回稳定伸髋",
      meaning: "后侧链在跑动中参与伸髋和摆腿控制。检查两脚推地时骨盆是否转动，单项峰值无法定位到某块肌肉。",
      avoid: "撤掉全速冲刺、长距离跨步跳和大重量离心拉",
      drill: "仰卧双脚臀桥，顶端停 2 秒，慢放 3 秒。做 2 组 × 6 次，组间休息 75 秒。",
      cueing: "肋骨收住，骨盆保持水平，用髋抬起，避免腰背代偿。出现大腿后侧牵扯痛就停。",
      check: "同一髋膝角度复看等长出力。无症状且两边稳定后先做低速跑，再逐步提高跑速。",
    },
    strength: {
      domain: "strength", title: "基础力量储备", cue: "先把基础力量做扎实",
      meaning: "最大用力测试反映能调动多少力量。短板可能来自出力能力或动作熟练度，不能用它定位伤处。",
      avoid: "今天不试最大重量，也不在动作变慢后继续堆次数",
      drill: "用熟悉的杯式深蹲做 3 组 × 5 次，下放 2 秒，平稳蹬起，组间休息 2 分钟。选每组还可做 3 次的重量。",
      cueing: "全脚掌着地，深度一致。最后一次若明显变慢或偏髋，下组减重。",
      check: "隔次训练记录相同重量的完成质量。连续两课动作稳定、仍有余力，再小幅加重，次数不变。",
    },
    drive: {
      domain: "elasticity", title: "快速发力与力量转化", cue: "把力量更快地用出来",
      meaning: "短时间能用出多少力，与最大力量是不同问题。观察启动是否拖沓、最后几次蹬伸是否变慢。",
      avoid: "少做力竭组，不在疲劳后追求极限速度",
      drill: "轻负重半蹲快速起身，脚掌不离地。做 3 组 × 3 次，每次重新站稳，组间休息 90 秒。",
      cueing: "保持相同起始深度，听口令后加速蹬直。连续两次变慢就结束本组。",
      check: "固定负重、角度和口令，复看早期发力或峰值功率。速度稳定后先加一组，重量保持不变。",
    },
    jump: {
      domain: "elasticity", title: "起跳输出与节奏", cue: "练干净利落的起跳",
      meaning: "跳高是输出结果，起跳用时是完成代价。单项低不能区分最大力量、协调和疲劳。",
      avoid: "取消疲劳后的连续摸高，不靠越蹲越深换高度",
      drill: "叉腰快速下蹲后蹬起，做 3 组 × 3 次单次练习。每次站稳重置，组间休息 90 秒。",
      cueing: "固定下蹲深度，髋膝同步伸展。若动作拖长或落地需要补步，结束本组。",
      check: "同一手位、同一测高方法复做 2–3 次。先让高度稳定，再尝试缩短起跳时间。",
    },
    start: {
      domain: "elasticity", title: "静止启动", cue: "练停稳后一次蹬起",
      meaning: "停稳后起跳减少了预先下蹲的帮助。先排除偷蹲、起始深度不同等技术因素。",
      avoid: "先减少借助连续预摆和反复蓄力的练习",
      drill: "半蹲静止 2 秒，听口令快速站起，不离地。做 3 组 × 3 次，组间休息 90 秒。",
      cueing: "从侧面看髋部，口令后直接上升，若先向下再蹬就重置。",
      check: "用相同膝角、相同静止时长复看静蹲跳，确保没有预下蹲再比较高度。",
    },
    transition: {
      domain: "elasticity", title: "下蹲到蹬伸的衔接", cue: "缩短下蹲到底的停顿",
      meaning: "下蹲跳比停稳跳多出的高度，反映两种起跳策略的差别。还要看两项各自的高度。",
      avoid: "不要直接增加高箱跳深，用低冲击练习调整节奏",
      drill: "同一深度做停顿半蹲起 2 次，再做连续下蹲快速起身 2 次，脚不离地。做 2 轮，轮间休息 90 秒。",
      cueing: "两种动作的手位和深度一样。连续版到底立刻反向，别靠更深下蹲补偿。",
      check: "同测高法复看两种跳。下蹲跳提高、静蹲跳保持时才算衔接改善。",
    },
    bounce: {
      domain: "elasticity", title: "触地与快速反弹", cue: "先降箱高，再练快离地",
      meaning: "触地更久可能是主动加深缓冲。先看脚跟、膝髋是否下沉过多，不能据此认定肌腱受损。",
      avoid: "撤掉高箱跳深和连续跨栏跳，先在平地练习",
      drill: "扶架双脚提踵，顶端短停后控制放下。做 2 组 × 6 次，组间休息 60 秒。",
      cueing: "两脚同步，膝髋不反复下沉。先保证脚踝对齐，再提高蹬地速度。",
      check: "稳定无痛后从平地小跳开始。对比同箱高、同手位的触地时间与反弹高度，高度不掉再求快。",
    },
    repeat: {
      domain: "elasticity", title: "连续弹跳维持能力", cue: "把长串连跳拆成短组",
      meaning: "后段触地拖长或刚度降低时，检查足踝能否维持节奏，也看髋膝是否越蹲越深。",
      avoid: "取消长串连续起跳和疲劳后的冲刺",
      drill: "先做双脚提踵，2 组 × 5 次，组间休息 75 秒。脚跟同步升降，全程保持相同幅度。",
      cueing: "从侧面看脚跟和髋部，出现拖地、下沉或节奏变慢就停组。",
      check: "下次同节奏复看后段触地和刚度。掉速点后移且动作稳定后，每组再增加 1 次。",
    },
  };

  const sources = {
    vald: ["VALD · ForceDecks 测试和指标定义", "https://support.vald.com/hc/en-au/articles/16299047617305-Common-tests-and-metrics-for-ForceDecks-application"],
    screening: ["筛查与个体预测的区别", "https://bjsm.bmj.com/content/50/13/776"],
    asym: ["左右差与伤病的系统综述", "https://pubmed.ncbi.nlm.nih.gov/33770741/"],
    landing: ["落地力与髌腱病的证据局限", "https://pubmed.ncbi.nlm.nih.gov/34554424/"],
    training: ["落地控制与神经肌肉训练建议", "https://pubmed.ncbi.nlm.nih.gov/29314903/"],
  };
  const ortho = "https://orthoinfo.aaos.org/en/diseases--conditions/";
  const conditions = {
    acl: ["膝前交叉韧带（ACL）损伤", "急停、变向或落地时有没有突然扭膝、听到响声，随后肿起来或打软腿？",
      "发生上述情况立即停训并尽快就医，不再用跳跃验证。力台看不到韧带状态。", ortho + "anterior-cruciate-ligament-acl-injuries/"],
    patella: ["髌腱病（跳跃膝）", "连续起跳、落地时，膝盖骨下缘有没有定点疼痛？最近跳跃次数是否突然增加？",
      "若有痛，撤掉重复跳和诱发疼痛的负重蹲，交队医评估。峰值高低不能单独预测髌腱病。", "https://my.clevelandclinic.org/health/diseases/17324-patellar-tendonitis"],
    knee: ["髌股疼痛", "下楼、蹲起或久坐起身时，膝盖骨周围或后面有没有酸痛？",
      "若有痛，暂停诱发疼痛的深蹲幅度和反复下台阶，记录出现症状的角度给队医。", ortho + "patellofemoral-pain-syndrome/"],
    ankle: ["外侧踝扭伤与反复崴脚", "落地有没有翻脚、踝外侧痛或肿？以前崴过的脚最近是否又会突然发软？",
      "先撤掉变向和单脚跳。有新扭伤、明显肿痛或无法负重时停训就医。", ortho + "sprained-ankle/"],
    achilles: ["跟腱病", "早晨第一步时脚跟上方是否僵痛？跑跳后或次晨是否加重？",
      "有症状先取消快速反弹，记录次晨反应。若突然啪响、蹬地困难，立即就医排查跟腱断裂。", ortho + "achilles-tendinitis/"],
    calf: ["小腿肌肉拉伤", "加速或蹬地时，小腿肚是否突然出现局部锐痛、无力或肿胀？",
      "突发痛时立即停止跑跳和负重提踵，请队医评估，别用反复试跳判断轻重。", "https://my.clevelandclinic.org/health/diseases/21558-pulled-calf-muscle"],
    hamstring: ["腘绳肌拉伤或再伤", "快速跑时大腿后侧有没有突发牵扯痛？是否有近期同部位拉伤史？",
      "有症状时停掉冲刺和大幅度伸髋负重，交队医检查。不能凭后链峰值定位受伤肌肉。", ortho + "hamstring-muscle-injuries/"],
  };
  const rationale = {
    acl: "急停变向时，单脚承重又突然旋转是要留意的场景。看膝和躯干控制，垂直力不能测出韧带负荷。",
    patella: "连续蹬起和刹车要反复伸膝，髌腱传递大腿前侧肌肉的力量。重点核对近期跳量和疼痛位置。",
    knee: "下蹲和接地时膝盖在弯曲中承重。若单侧反复承担更多动作，要问清膝前疼痛和屈膝角度的关系。",
    ankle: "脚刚接地时需要迅速稳住踝关节。观察是否翻向脚外缘，尤其留意有崴脚史的一侧。",
    achilles: "短触地反弹反复用到小腿和跟腱。节奏改变时先核对跳量、跑量和次晨反应，力台无法分离跟腱的受力。",
    calf: "连续蹬地和突然加速都需要小腿快速出力。区分整组逐渐疲劳和某一下突然局部疼痛。",
    hamstring: "快速跑时大腿后侧既参与伸髋，也要控制前摆的小腿。把近期冲刺量和旧伤史一起交给队医。",
  };
  function checks(row) {
    if (row.key.startsWith("tts_") && row.unit === "ms") return ["ankle", "acl"];
    if (row.key === "hip_iso") return ["hamstring"];
    if (["dj30_asym_abs", "hop10_asym_abs", "ila_rsi_pct", "sl_ct_diff_ms", "usr"].includes(row.key)) return ["ankle", "achilles"];
    return ({
      landing: ["acl", "patella", "knee", "ankle"], support: ["ankle", "knee"],
      push: ["knee", "patella"], posterior: ["hamstring"], calf: ["achilles", "calf"],
      repeat: ["achilles", "calf"], bounce: ["achilles", "patella"],
    })[row.track] || [];
  }

  const format = n => Number(n.toFixed(Math.abs(n) < 1 ? 3 : Math.abs(n) < 10 ? 2 : 1));
  const unit = u => u === "BW" ? " 倍体重" : u === "%" || !u ? u : " " + u;
  function evaluate(row, tier, config) {
    const {key, value, bounds, higher} = row;
    let track = row.track;
    let regular, elite, limit = "", watch = false;
    const direction = !higher ? "" : (key === "sl_ct_diff_ms" ? "，" + higher + "侧更久" : "，" + higher + "侧较高");
    const evidence = row.label + " " + format(value) + unit(row.unit) + direction;
    if (bounds?.[0] === "watch") {
      watch = value > bounds[1];
      limit = "观察线 ≤" + bounds[1] + unit(row.unit);
    } else if (bounds?.[0] === "floor") {
      watch = value < bounds[1];
      limit = "观察线 ≥" + bounds[1] + unit(row.unit);
    } else if (bounds) {
      const [polarity, reg, top] = bounds;
      const isDiff = polarity === "lower" && row.unit === "%" && key !== "sdi_10_pct";
      const regMax = isDiff ? config.asymRegular ?? reg[1] : reg[1];
      const topMax = isDiff ? Math.min(config.asymElite ?? top[1], regMax) : top[1];
      const custom = key === "imtp_rel_measured" ? config.imtpElite : key === "dj30_rsi_ft" ? config.reboundElite : null;
      const topMin = Math.max(custom ?? top[0], reg[0]);
      const inside = (min, max) => (polarity === "lower" || value >= min) && (polarity === "higher" || value <= max);
      regular = inside(reg[0], regMax);
      elite = inside(topMin, topMax);
      const [lo, hi] = tier === "elite" ? [topMin, topMax] : [reg[0], regMax];
      limit = (tier === "elite" ? "精英线 " : "普通线 ") +
        (polarity === "higher" ? "≥" + lo : polarity === "lower" ? "≤" + hi : lo + "–" + hi) + unit(row.unit);
      if (key === "eur" && value > hi) track = "start";
      if (key === "dsi_measured" && value > hi) track = "strength";
    }
    // The existing safety floor can be more conservative than a performance grade.
    if (key === "tts_30_ms" && value > 1100 || key === "cmj_asym_ecc_abs" && value >= 10) watch = true;
    const grade = regular == null ? "" : elite ? "已达精英组" : regular ? "已达普通组 · 未达精英组" :
      bounds[0] === "window" && value > bounds[1][1] ? "高于普通组区间" : "未达普通组";
    const gap = (tier === "elite" ? elite : regular) === false || watch;
    const caution = (regular === false || watch) && checks({...row, track}).length > 0;
    const domain = tracks[track].domain;
    const priority = caution ? 0 : regular === false ? 1 : gap ? 2 : bounds ? 3 : 4;
    return {...row, domain, track, evidence, limit, grade, gap, caution, priority};
  }

  const order = ["landing", "support", "push", "calf", "posterior", "strength", "repeat", "bounce", "transition", "start", "drive", "jump"];
  function analyze(risk = {}, tier = "regular", config = {}) {
    const rows = (risk.measures || []).filter(m => tracks[m.track] && Number.isFinite(m.value))
      .map(m => evaluate(m, tier, config));
    for (const hop of risk.rebound || []) {
      if (hop.kind === "stiffness" && !hop.first && rows.some(row => row.key === "sdi_10_pct")) continue;
      if (!hop.warning && rows.some(row => row.track === "repeat")) continue;
      const evidence = hop.first ? hop.name + "第 " + hop.first + " 跳起" + (hop.kind === "contact" ? "触地变长" : "触地或刚度变化") : hop.name + (hop.warning ? "后段衰减" : "已记录");
      rows.push({ key: hop.kind, label: hop.name, track: "repeat", domain: "elasticity", evidence, grade: "", limit: "",
        priority: hop.warning ? 0 : 4, caution: Boolean(hop.warning), gap: Boolean(hop.warning), first: hop.first });
    }
    const safetyOrder = r => (r.key === "tts_30_ms" && r.value > 1300 || r.key === "cmj_asym_ecc_abs" && r.value > 15 ||
      r.key === "tts_asym_abs" && r.value > 20 || ["ila_h_pct", "ila_rsi_pct"].includes(r.key) && r.value > 15 ||
      r.key === "usr" && r.value < .42) ? 0 : 1;
    rows.sort((a, b) => a.priority - b.priority || safetyOrder(a) - safetyOrder(b) || order.indexOf(a.track) - order.indexOf(b.track));
    const cards = ["asymmetry", "strength", "elasticity"].flatMap(domain => {
      const group = rows.filter(r => r.domain === domain);
      if (!group.length) return [];
      const lead = group[0];
      return [{domain, lead, group, ...tracks[lead.track]}];
    });
    const concerns = new Map();
    for (const row of rows.filter(r => r.caution)) {
      for (const key of checks(row)) {
        if (!concerns.has(key)) concerns.set(key, {key, item: conditions[key], reason: rationale[key], triggers: []});
        concerns.get(key).triggers.push(row);
      }
    }
    // These questions follow the motion tested. No abnormal value is required
    // to ask about symptoms, and these prompts must never change the light.
    const prompts = new Set();
    if (!concerns.size && rows.length) {
      const task = rows[0];
      const topics = checks(task);
      const fallback = {
        jump: ["patella", "achilles"], start: ["patella", "knee"], transition: ["patella", "knee"],
        drive: ["knee"], strength: task.key === "dl_rel" ? ["hamstring"] : ["knee", "patella"],
      };
      for (const topic of (topics.length ? topics : fallback[task.track] || [])) prompts.add(topic);
    }
    return {rows, cards, concerns: [...concerns.values()], prompts: [...prompts].map(k => conditions[k])};
  }

  function interpretation(row, rows) {
    const find = key => rows.find(r => r.key === key);
    const strength = rows.find(r => ["sq_rel", "imtp_rel_measured", "dl_rel"].includes(r.key));
    const height = find("cmj_h_cm"), eur = find("eur"), support = find("sl_dl_ratio");
    const weakLeg = row.higher === "左" ? "右" : "左";
    const other = row.higher ? "先看" + weakLeg + "侧是否提前卸力，同时检查" + row.higher + "侧是否接得更重。" : "";
    if (row.key === "sl_ct_diff_ms" && row.higher) return row.higher + "脚接地更久。看这侧是否多蹲了一下，再比较两侧起跳高度。";
    if (row.track === "landing" && row.unit === "ms") {
      const l = find("tts_l_ms"), r = find("tts_r_ms");
      return (l && r && l.value !== r.value ? (l.value > r.value ? "左" : "右") + "脚用时更久。" : "") +
        (row.caution ? "接地后重新稳住身体偏慢。先检查落地是否补步、翻脚或躯干大幅摇摆。" : "观察落地后有没有补步，比较每次能否在同一脚位站稳。");
    }
    if (row.higher && row.gap) {
      if (["sl_cmj_asym_pct","ila_h_pct","ila_rsi_pct"].includes(row.key)) return weakLeg + "侧表现较低。比较两腿的下蹲幅度、摆动和支撑时间，先排除动作差异。";
      if (["calf","posterior","push"].includes(row.track)) return weakLeg + "侧输出较低。先核对两边姿势和发力时长，再看能否保持骨盆、足跟稳定。";
      return other + "高值侧和低值侧都要看，不能按数值指定伤侧。";
    }
    if (row.track === "strength" && row.gap && row.key !== "dsi_measured") return "实测力量低于当前组别目标，先把相同重量做稳，再小幅加重。";
    if (row.key === "dsi_measured" && row.gap) return row.track === "strength" ?
      "起跳峰值已占等长峰值较大比例。先查最大力量储备，同时核对等长测试是否充分发力。" :
      "起跳动用的力量比例较低，优先练短时间蹬伸，别单靠增加慢速重量。";
    if (row.gap && row.key === "sl_dl_ratio" && eur) return "较低侧单腿跳相对双腿偏低。" +
      (eur.track === "transition" && eur.gap ? "双腿下蹲借力也少，先把单腿支撑稳住，再练快速转换。" : "先练独立支撑，不能据此断定双腿最大力量不足。");
    if (row.gap && row.key === "eur" && row.track === "start") return "下蹲跳与静蹲跳差距偏大，检查静止启动是否慢，避免把比值高当作弹性强。";
    if (row.gap && row.key === "eur") return (strength && !strength.gap ? "基础力量已有达标项。" : "") +
      "下蹲带来的增高有限，先比较两种跳的起始深度，再练到底后立即蹬起。";
    if (row.gap && row.track === "jump") {
      if (strength && !strength.gap) return "力量已有达标项，起跳表现仍偏低。减少慢速力竭组，把精力留给快速蹬伸。";
      if (row.key === "rsi_mod" && height && !height.gap) return "高度能达到目标，但完成得慢。先把起跳前的停顿去掉，不再刻意多蹲。";
      if (support?.gap) return "起跳表现和单腿支撑都偏低，先练稳单脚，再练双脚协同蹬伸。";
      return "先统一手位和下蹲幅度，练习快速蹬伸。仅凭这次起跳不能把原因锁定为绝对力量弱。";
    }
    if (row.gap && row.key === "gamma_dj") return "加高跳箱后反弹效率下降，留在低箱或平地练习，不继续加高。";
    if (row.gap && row.track === "bounce" && row.unit === "ms")
      return "这次接地时间偏长，先看脚跟是否下沉、膝髋是否多蹲了一次。降低落差，不要为缩短触地时间而僵直着陆。";
    if (row.gap && row.track === "bounce") return "先看是触地变久还是反弹高度不够。降低落差，别用僵直着陆换更短的触地时间。";
    if (row.gap && row.track === "repeat" && row.key === "sdi_10_pct") return "第 8–10 跳的刚度比第 2–4 跳下降。检查后段是否越跳越低、脚跟下沉或膝髋加深缓冲。";
    if (row.gap && row.key === "sl_dl_ratio") return "单腿跳相对双腿跳偏低，先练单腿独立支撑，不能仅凭这个比例指定受伤一侧。";
    if (row.gap && row.track === "drive") return "短时间内的发力表现低于目标。用轻负荷快速蹬伸，观察能否从第一下就加速。";
    return tracks[row.track].meaning;
  }

  const api = { analyze, tracks, interpretation, sources };
  if (typeof module === "object" && module.exports) module.exports = api;
  else window.WorkbenchGuidance = api;
})();

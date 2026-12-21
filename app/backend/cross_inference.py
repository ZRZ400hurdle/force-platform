"""Server-only joint interpretation. Scores are ordinal categories, never injury probabilities."""
from .constants import G_ACCEL
from .metrics import SLOTS, Trial, diff
from .signal_core import classify_asymmetry_review_band
from .standards import get_tier_pair, get_tier_spec, normalize_sex

SLOT_NAMES = dict(zip(SLOTS, ("双腿反向跳","左腿反向跳","右腿反向跳","静蹲跳","跳深","连续十跳","等长中段拉","落地稳定")))
DIMENSIONS = ("下肢绝对力量","快速借力与速度","踝刚性与回弹","左右均衡与落地缓冲")
SIDES = {"brakeGrossAsymPct":"下蹲制动","pushAsymPct":"蹬地推进","landingAsymPct":"落地承重",
         "contactAsymPct":"反弹支撑","pullAsymPct":"等长拉力","singleAsymPct":"单腿跳高"}
LEVELS = ("短板","一般","强")
METRICS = {"heightCm":("跳高","cm"),"flightHeightCm":("腾空法跳高","cm"),"flightMs":("腾空时间","ms"),"peakBW":("峰值力","倍体重"),
           "takeoffMs":("起跳用时","ms"),"pushImpulseNs":("净推进冲量","N·s"),
           "brakeRfd":("制动力增长率","N/s/kg"),"stiffnessNm":("垂直刚度估计","N/m"),
           "ttsMs":("落地站稳时间","ms"),"landingPeakBW":("落地峰值力","倍体重"),
           "rsiMod":("修正反应力量指数","m/s"),"rsi":("反应力量指数（腾空/触地）",""),
           "rsiHeight":("反弹高度/触地","m/s"),"gctMs":("触地时间","ms"),
           "count":("有效反弹","次"),"rsiDecayPct":("后程反弹衰减","%"),"impulseHeightCm":("冲量推算跳高","cm"),
           "brakeNetEqualBwAsymPct":("下蹲制动净冲量侧差（等分体重对照）","%"),
           "at250Pct":("前 250 毫秒力量兑现","%"),"peakN":("峰值力","N")}


def _pair_same_method_heights(num_m: dict, den_m: dict) -> tuple[float | None, float | None, str | None]:
    if not num_m or not den_m:
        return None, None, None
    m1 = num_m.get("primaryHeightMethod")
    m2 = den_m.get("primaryHeightMethod")
    h1 = num_m.get("heightCm")
    h2 = den_m.get("heightCm")
    if m1 and m2 and m1 == m2 and (h1 or 0) > 0 and (h2 or 0) > 0:
        return float(h1), float(h2), str(m1)
    # If one trial switched to flight-time due to manual flight-marker drag, use flight-time on both so method stays uniform
    if (
        (num_m.get("heightFallbackReason") == "MANUAL_FLIGHT_MARKER_OVERRIDE"
         or den_m.get("heightFallbackReason") == "MANUAL_FLIGHT_MARKER_OVERRIDE")
        and (num_m.get("flightHeightCm") or 0) > 0
        and (den_m.get("flightHeightCm") or 0) > 0
    ):
        return float(num_m["flightHeightCm"]), float(den_m["flightHeightCm"]), "ft"
    if m1 is None and m2 is None and (h1 or 0) > 0 and (h2 or 0) > 0:
        return float(h1), float(h2), "unspecified"
    return None, None, "mismatch"


def report(trials, sex="unknown"):
    if not trials:
        raise ValueError("至少需要一条有效测试记录。")
    sex = normalize_sex(sex)
    sex_known = sex in ("male", "female")
    seen_slots = set()
    for t in trials:
        if t.slot in seen_slots:
            raise ValueError("每个测试槽只能关联一条记录。")
        seen_slots.add(t.slot)
    data = {t.slot:t.metrics for t in trials}
    cmj, sj, pull, land = (data.get(k,{}) for k in ("DL-CMJ","SJ","IMTP","LANDING"))
    singles = {}
    ratios = {}
    for side in ("L", "R"):
        sl_m = data.get("SL-CMJ-" + side)
        if sl_m and (sl_m.get("heightCm") or 0) > 0:
            singles[side] = sl_m["heightCm"]
            if cmj:
                sl_h, dl_h, pair_m = _pair_same_method_heights(sl_m, cmj)
                if sl_h and dl_h and pair_m != "mismatch":
                    ratios[side] = sl_h / dl_h
    cmj_h = cmj.get("heightCm")
    sj_h = sj.get("heightCm")
    pull_pk = pull.get("peakBW")
    cmj_pk = cmj.get("peakBW")
    eur = None
    eur_method = None
    if cmj and sj and not sj.get("preDip"):
        e_num, e_den, e_m = _pair_same_method_heights(cmj, sj)
        if e_num and e_den and e_m != "mismatch":
            eur = e_num / e_den
            eur_method = e_m
    dsi = (
        cmj_pk / pull_pk
        if (cmj_pk is not None and cmj_pk > 0 and pull_pk is not None and pull_pk > 0)
        else None
    )
    findings, risks, rows, alerts, notes = [], [], [], [], []
    if cmj and sj and not sj.get("preDip") and eur is None and (cmj_h or 0) > 0 and (sj_h or 0) > 0:
        notes.append("反向跳与静蹲跳测高方法不一致，已暂停借力比 EUR 计算。")
    if not sex_known:
        notes.append("未提供性别资料，依赖性别的常模档位暂不分级，仅按个人实测值与性别无关比值判读。")
    grades = [None]*4

    def grade(i, score):
        grades[i] = score if grades[i] is None else min(score,grades[i])

    def finding(priority, code, text, reasons, focus):
        findings.append(dict(priority=priority, code=code, headline=text, evidence=reasons, direction=focus))

    def row(slot, name, value, unit=""):
        if value is not None:
            rows.append(dict(slot=slot, name=name, value=round(value,3),unit=unit))

    def symmetry(slot, key, value):
        if value is None:
            return
        gap = round(abs(value),6)
        band = classify_asymmetry_review_band(gap, method="gross_impulse")
        level = band["quick_level"]
        grade(3, {"red":0,"yellow":1,"green":2}[level])
        lower, higher = ("右","左") if value>0 else ("左","右")
        row(slot,SIDES[key]+"左右差",gap,"%")
        if level=="green":
            return
        height = key=="singleAsymPct"
        detail = (f"{lower}腿跳得低，{higher}腿跳得高，需复测支撑能力。" if height else
                  f"{lower}腿出力少，{higher}腿承担更多，关注{higher}侧膝踝负荷。")
        risks.append(dict(slot=slot, metric_key=key, method="gross_impulse", level=level,
                          lower=lower, higher=higher, gap=round(gap,2),
                          label=f"{SIDES[key]}差 {gap:.1f}% · "+detail))
        finding(100 if level=="red" else 52,"D_ASYM",
                f"{lower}腿跳得低，先复核单侧支撑" if height else f"{lower}腿出力少，{higher}腿在硬扛",
                [SLOT_NAMES.get(slot,"左右单腿跳"),f"{SIDES[key]}相差 {gap:.1f}%",
                 f"关注{higher}侧膝踝负荷" if not height else f"{lower}腿偏低"],
                f"先复核站位和两块力台的归零，再增加{lower}侧单腿控制与落地缓冲练习的比例。")

    for t in trials:
        m = t.metrics
        for k,(name,unit) in METRICS.items():
            row(t.slot,name,m.get(k),unit)
        for k in SIDES:
            val_s = m.get(k)
            # Fallback only when legacy caller constructed pre-measured metrics without brakeGrossAsymPct
            if val_s is None and k == "brakeGrossAsymPct" and "brakeGrossAsymPct" not in m and m.get("brakingImpulseDetail") is None:
                val_s = m.get("brakeAsymPct")
            symmetry(t.slot,k,val_s)
        alerts.extend(t.alerts)
        notes.extend(t.notes)
    if len(singles)==2:
        s_l, s_r, s_m = _pair_same_method_heights(data["SL-CMJ-L"], data["SL-CMJ-R"])
        if s_l and s_r and s_m != "mismatch":
            symmetry("SL-CMJ","singleAsymPct", diff(s_l, s_r))

    ref_sex = sex if sex_known else "male"
    eur_reg_lo, eur_reg_hi = get_tier_spec("eur")["regular"]
    eur_eli_lo, eur_eli_hi = get_tier_spec("eur")["elite"]
    sl_reg, sl_eli = get_tier_pair("sl_dl_ratio", ref_sex)
    mrsi_reg, mrsi_eli = get_tier_pair("rsi_mod", ref_sex) if sex_known else (None, None)
    dj_reg, dj_eli = get_tier_pair("dj30_rsi_ft", ref_sex) if sex_known else (None, None)
    ct_reg, _ = get_tier_pair("dj30_ct_ms", ref_sex)
    imtp_reg, imtp_eli = get_tier_pair("imtp_rel_measured", ref_sex) if sex_known else (None, None)
    rfdi_reg, rfdi_eli = get_tier_pair("rfdi_pct", ref_sex)
    dsi_lo, dsi_hi = get_tier_spec("dsi_measured")["regular"]
    tts_reg, _ = get_tier_pair("tts_30_ms", ref_sex)
    tts_danger = get_tier_spec("tts_30_ms")["danger"]

    if eur is not None:
        row("联合","离心利用率 EUR",eur)
        eur_grade = 2 if (eur_eli_lo <= eur <= eur_eli_hi) else 1 if (eur_reg_lo <= eur <= eur_reg_hi) else 0
        grade(1, eur_grade)
        if not ratios:
            finding(40,"EUR","借力比偏高，静蹲起跳相对偏弱" if eur > eur_reg_hi else
                    "下蹲没有充分转化为跳高" if eur < eur_reg_lo else "静止起跳与下蹲借力在平衡区间内",
                    [f"反向跳 {cmj['heightCm']:.1f} 厘米", f"静蹲跳 {sj['heightCm']:.1f} 厘米", f"借力比 {eur:.2f}"],
                    "补测左右单腿跳，区分单侧支撑和快速发力短板。")
    for side,ratio in ratios.items():
        row("联合",("左" if side=="L" else "右")+"单腿 / 双腿跳高",ratio*100,"%")
    if ratios:
        side = min(ratios,key=ratios.get)
        name = "左腿" if side=="L" else "右腿"
        ratio = ratios[side]
        low = ratio < sl_reg
        grade(0, 0 if low else 2 if ratio >= sl_eli else 1)
        chain = [f"{name}是双腿的 {ratio:.0%}"+(" · 偏低" if low else " · 够用")]
        if eur is not None:
            chain.append(f"借力比 {eur:.2f}"+(" · 偏高" if eur > eur_reg_hi else " · 偏低" if eur < eur_reg_lo else ""))
        if low and eur is not None and eur > 1.18:
            finding(80,"A_STRENGTH","回弹借力好，短板在单侧绝对力量",chain,
                    f"不必再盲目加练快速弹跳。增加下肢绝对力量训练的比例，尤其是{name}单侧负重支撑。")
        elif low and eur is not None and eur < eur_reg_lo:
            finding(80,"A_BOTH","单腿支撑和快速借力都偏弱",chain,
                    "先增加单腿基础力量和下蹲制动控制，再逐渐加入快速回弹练习。")
        elif not low and eur is not None and eur < eur_reg_lo:
            finding(80,"A_SPEED","单腿支撑够用，下蹲后不会快速借力",chain,
                    "适当减少慢速深蹲的比重，增加快速伸缩跳和速度力量练习。")
        else:
            finding(47,"A_SUPPORT",f"{name}单独支撑偏弱" if low else "已测单腿支撑表现够用",chain,
                    "补测静蹲跳，分清是力量不足还是不善借力。" if eur is None else
                    "继续跟踪单腿支撑表现，结合等长拉力复核力量上限。")

    for slot in ("DJ","10-HOP","DL-CMJ"):
        m = data.get(slot)
        if not m:
            continue
        is_cmj = slot=="DL-CMJ"
        gct, stiffness = m.get("gctMs"), m.get("stiffnessNm")
        low_k = stiffness is not None and stiffness < (6094 if is_cmj else 25000)
        if is_cmj:
            weak = (m["rsiMod"] < mrsi_reg) if sex_known else low_k
            chain = [f"跳高 {m['heightCm']:.1f} 厘米", f"起跳用时 {m['takeoffMs']:.0f} 毫秒"]
            if low_k:
                chain.append("下肢刚度偏低")
        else:
            weak = (
                (m["rsi"] < dj_reg)
                if sex_known
                else bool((gct is not None and gct > ct_reg) or low_k or (gct is not None and gct < 220 and (m.get("heightCm") or 99) < 12))
            )
            chain = [f"反弹指数 {m['rsi']:.2f}"] + ([f"触地 {gct:.0f} 毫秒"] if gct is not None else [])
        if weak and ((gct is not None and gct > ct_reg) or low_k):
            grade(2,0)
            finding(74,"B_STIFF","回弹偏慢，优先复核踝刚性" if is_cmj else "触地卸力、回弹慢，踝刚性可能不足",
                    chain,"适当上调踝刚性和短触地快速反弹练习的比例，先保证落地可控。")
        elif weak and gct is not None and gct<220 and (m.get("heightCm") is not None and m["heightCm"]<12):
            grade(2,1)
            grade(0,0)
            finding(74,"B_PUSH","触地够快，但蹬伸推力不够",chain+[f"跳高 {m['heightCm']:.1f} 厘米"],
                    "保持短触地节奏，增加下肢向心爆发蹬伸练习的比例。")
        elif is_cmj:
            if eur is None and sex_known:
                grade(1, 0 if weak else 2 if m["rsiMod"] >= mrsi_eli else 1)
            slow_squat = m["takeoffMs"] > 820
            fast_snap = m["takeoffMs"] <= 720 and not weak
            cmj_head = (
                "起跳偏慢或跳高不足，先复核下蹲转换节奏" if weak else
                "跳高够用但下蹲蓄能偏慢，偏向深蹲慢发力节奏" if slow_squat else
                "起跳干脆连贯，可补测静蹲跳细分力量与弹性比例" if fast_snap else
                "起跳效率尚可，单次跳不能区分力量和借力"
            )
            finding(22,"CMJ",cmj_head,
                    chain,"用同样的叉腰姿势补测静蹲跳和左右单腿跳，再精确锁定力量或借力重点。")
        else:
            decay = m.get("rsiDecayPct")
            if slot == "10-HOP" and decay is not None and decay >= 20.0:
                grade(2, 0 if decay >= 32.0 else 1)
                finding(72, "B_FADE", "前段反弹够快，后半程明显掉劲变黏",
                        chain + [f"后程衰减 {decay:.0f}%"],
                        "将连续弹跳拆成每组 4–6 次的短簇组练习，触地变慢前即停组休息，提升连续回弹耐力。")
            else:
                if sex_known:
                    grade(2, 1 if weak or (gct is not None and gct > ct_reg) else 2)
                elif gct is not None:
                    grade(2, 1 if gct > ct_reg else 2)
                finding(38,"REBOUND","反弹偏弱，需对照跳高和触地节奏" if weak else "反弹表现尚可，继续保持落地控制",
                        chain,"先稳定每次落地和反弹的节奏，再比较相同条件的测试。")

    if pull:
        peak, early = pull["peakBW"], pull["at250Pct"]
        if sex_known:
            grade(0, 2 if peak >= imtp_eli else 1 if peak >= imtp_reg else 0)
        row("联合","动态力量指数 DSI",dsi)
        chain = [f"峰值拉力是体重的 {peak:.2f} 倍"]
        if dsi is not None:
            chain.append(f"动态力量比 {dsi:.2f}")
        if early is not None:
            chain.append(f"前 250 毫秒用出 {early:.0f}%")
        if ((not sex_known) or peak >= imtp_reg) and ((dsi is not None and dsi < dsi_lo) or (early is not None and early < rfdi_eli)):
            grade(1,0)
            finding(78,"C_SPEED","有劲使不出，起动和速度转化偏慢",chain,
                    "暂缓追大重量，上调轻中负荷快速发力和速度力量训练的比例。")
        elif ((not sex_known) or peak < imtp_reg) and dsi is not None and dsi > dsi_hi:
            finding(78,"C_MAX","爆发已经接近上限，缺最大绝对力量",chain,
                    "增加下肢最大力量训练的比例，把力量上限拉高。")
        elif sex_known:
            finding(41,"PULL","最大拉力偏低，先补基础力量" if peak < imtp_reg else "最大拉力够用，继续观察起动表现",
                    chain,"适当增加基础力量训练。" if peak < imtp_reg else "保持力量训练，配合双腿反向跳复核转化表现。")
        else:
            finding(41,"PULL","已记录最大拉力，补充性别资料后可对照常模档位",
                    chain,"保持同姿势纵向追踪，配合双腿反向跳复核转化表现。")

    prolonged = land.get("ttsMs") is not None and land["ttsMs"] > tts_danger and land.get("dropCm")==30
    slow = cmj and cmj["brakeRfd"]<80
    if cmj and cmj["peakBW"]>=2.5 and (slow or prolonged):
        grade(3,0)
        reason = f"落地站稳 {land['ttsMs']:.0f} 毫秒" if prolonged else "下蹲制动力增长慢"
        risks.append(dict(level="red",slot="LANDING" if prolonged else "DL-CMJ",metric_key="brake_or_tts_safety",
                          label="急停变向注意膝关节和大腿后侧负荷。"))
        finding(94,"D_BRAKE","蹬得猛，但刹不住车",[f"蹬地峰值 {cmj['peakBW']:.2f} 倍体重",reason],
                "增加落地缓冲、减速稳定和离心制动训练，先复核急停动作。")
    if land:
        tts = land.get("ttsMs")
        if tts is not None and land["dropCm"]==30:
            grade(3, 0 if prolonged else 1 if tts > tts_reg else 2)
            if tts > tts_reg and not any(r["slot"]=="LANDING" for r in risks):
                risks.append(dict(level="red" if prolonged else "yellow",slot="LANDING",metric_key="ttsMs",
                                  label=f"落地后用时 {tts:.0f} 毫秒才站稳，复核减速控制。"))
        if tts is None:
            risks.append(dict(level="yellow",slot="LANDING",metric_key="ttsMs",label="站稳时间未确认，请补录稳定段。"))
        finding(60 if prolonged else 30,"LANDING","落地后站稳偏慢" if prolonged else
                "落地站稳时间已记录" if tts is not None else "还没确认站稳，先补测",
                [f"站稳用时 {tts:.0f} 毫秒" if tts is not None else "缺少稳定段"],
                "增加落地缓冲与平衡控制，复核站稳过程。")
    for alert in alerts:
        if alert["code"] in ("impact","flat","double","lag","split","touch","tuck","fade"):
            safety = alert["code"] in ("impact","lag","split","touch")
            if safety:
                grade(3,1)
                risks.append(dict(level="yellow",slot=alert["slot"],metric_key=alert["code"],label=alert["label"]+"，复核膝踝承重。"))
            finding(43,"SHAPE",alert["label"],[SLOT_NAMES[alert["slot"]],"已定位波形片段"],
                    "复核落地缓冲和左右协调。" if safety else "重点练习下蹲刹住后连续蹬地，保持发力连贯。")
    if not findings:
        m = trials[0].metrics
        finding(10,"SINGLE","已记录单次跳高，力量和速度还需对照",
                [SLOT_NAMES[trials[0].slot],f"跳高 {m['heightCm']:.1f} 厘米"],
                "补测同场双腿反向跳，再确定力量或速度的训练侧重。")
    findings.sort(key=lambda x:-x["priority"])
    risks.sort(key=lambda x:x["level"]!="red")
    if len(risks)>2 and risks[0].get("higher"):
        for i,risk in enumerate(risks[1:],1):
            if risk["level"]==risks[0]["level"] and risk.get("higher")!=risks[0]["higher"]:
                risks.insert(1,risks.pop(i))
                break
    main = findings[0]
    if main["code"]=="D_ASYM" and any(x["code"]=="D_BRAKE" for x in findings) and risks and risks[0].get("lower"):
        main["direction"] = f"先复核站位和力台归零。适当增加{risks[0]['lower']}侧单腿控制、离心制动和落地缓冲练习。"
    return dict(mode="combined" if len(trials)>1 else "single", sex=sex, headline=main["headline"],
                evidence=main["evidence"], direction=main["direction"], rule=main["code"],
                dimensions=[dict(label=label,grade=g,level=LEVELS[g] if g is not None else ("待补性别" if not sex_known and idx in (0, 1) else "待测"))
                            for idx, (label,g) in enumerate(zip(DIMENSIONS,grades))],
                risk=risks[0]["level"] if risks else "green" if grades[3] is not None else "unknown",
                risks=risks, highlights=alerts, metrics=rows, notes=notes,
                cross=dict(SL_DL_Ratio=ratios,EUR=eur,EUR_method=eur_method,DSI=dsi),
                findings=[dict(code=x["code"],headline=x["headline"],evidence=x["evidence"]) for x in findings],
                measured=data)


def diagnose(body):
    if not isinstance(body, dict):
        raise ValueError("需提供 JSON 对象格式的测试数据。")
    records = body.get("records",[body])
    if not isinstance(records,list) or not 1<=len(records)<=len(SLOTS):
        raise ValueError("需提供一条或多条不同槽位的曲线。")
    multiple = len(records)>1
    for key in ("athleteId","sessionId"):
        value = body.get(key)
        if multiple and (not isinstance(value,str) or not value.strip()):
            raise ValueError("联合分析需要队员编号和场次编号。")
        for r in records:
            if not isinstance(r,dict) or (multiple and r.get(key)!=value) or (value and r.get(key,value)!=value):
                raise ValueError("不能合并不同队员或不同场次的数据。")
    trials = [Trial(r) for r in records]
    if len({t.slot for t in trials})!=len(trials):
        raise ValueError("每个测试槽只能关联一条记录。")
    ref_kg = next((t.mass for t in trials if t.mass is not None), None)
    if ref_kg is None:
        ref_bw = next((t.bw for t in trials if t.slot in ("DL-CMJ", "SJ") and t.bw is not None), None)
        if ref_bw is not None:
            ref_kg = round(ref_bw / G_ACCEL, 3)
    if ref_kg is not None and len(trials) > 1:
        rebuilt = []
        for r, t in zip(records, trials):
            has_explicit_mass = any(r.get(k) not in (None, "") for k in ("massKg", "bw_kg", "mass_kg"))
            needs_mass = (not has_explicit_mass) and (
                t.bw is None or (t.slot == "IMTP" and t.bw > ref_kg * G_ACCEL * 1.06)
            )
            if needs_mass:
                t_new = Trial({**r, "massKg": ref_kg})
                t_new.notes.append(f"已自动沿用本场次校准体重 {ref_kg:.1f} kg 计算冲击与相对力量。")
                rebuilt.append(t_new)
            else:
                rebuilt.append(t)
        trials = rebuilt
    rec0 = records[0] if records and isinstance(records[0], dict) else {}
    raw_sex = next(
        (v for v in (body.get("sex"), body.get("gender"), rec0.get("sex"), rec0.get("gender")) if v not in (None, "")),
        None,
    )
    sex = normalize_sex(raw_sex)
    return report([t.measure() for t in trials], sex=sex)

"""Plain-language decisions shared by the roster, dashboard and exports."""


def comparisons(d, n, history):
    """Compare like-for-like values from one earlier visit. No team or proxy values."""
    previous = next((row for row in reversed(history or ())
                     if row.get("test_date", "") <= n["test_date"]
                     and row.get("cmj_protocol") == n["cmj_protocol"]
                     and row.get("cmj_height_method") == n["cmj_height_method"]), None)
    pairs = []
    if previous:
        for key, label, unit in (
            ("cmj_h_cm", "单脚跳" if n["cmj_protocol"] == "single" else "下蹲跳", "厘米"), ("cmj_ttt_ms", "起跳用时", "毫秒"),
            ("cmj_asym_ecc", "刹车左右差", "%"), ("tts_30_ms", "站稳用时", "毫秒"),
            ("sq_rel", "深蹲与体重比", "倍"), ("sj_h_cm", "停稳跳", "厘米"),
            ("dj30_ct_ms", "反弹触地", "毫秒"), ("sl_cmj_asym_pct", "单脚跳左右差", "%"),
        ):
            old, new = previous.get(key), d.get(key)
            if old is None or new is None:
                continue
            if unit == "%":
                old, new = abs(old), abs(new)
            delta = round(new - old, 2)
            change = (f"{delta:+g}" + ("个百分点" if unit == "%" else unit)) if delta else "持平"
            pairs.append(dict(label=label, before=f"{old:g}", now=f"{new:g}{unit}", change=change))
    return {"date": previous["test_date"] if pairs else None, "pairs": pairs[:3]}


def next_test(d, n, missing):
    if n["cmj_protocol"] == "single":
        return "补测双脚叉腰下蹲跳，单脚跳高不套用双脚跳的标准。"
    if n.get("sl_cmj_l_h_cm") is not None and n.get("sl_cmj_r_h_cm") is None:
        return "补测右脚单脚跳高度，和左脚用同样的动作。"
    if n.get("sl_cmj_r_h_cm") is not None and n.get("sl_cmj_l_h_cm") is None:
        return "补测左脚单脚跳高度，和右脚用同样的动作。"
    if d.get("dj30_ct_ms") is not None and d.get("dj30_rsi_ft") is None:
        return "补记这次反弹的腾空时间或跳高，单看触地快慢还不够。"
    if "elasticity" in missing:
        if d.get("cmj_h_cm") is not None:
            return "补记同一次下蹲跳从开始到离地的用时，才能分清跳得高和跳得快。"
        return "补测原地下蹲跳高度和起跳用时，看看能否快速离地。"
    if "asymmetry" in missing:
        return "补测左右脚各自的跳高，或记录双板下蹲时左右出力差。"
    if "strength" in missing:
        return "补录近期同动作标准的深蹲重量或实测最大拉力，确认力量是否够用。"
    return "复测时保持热身、手臂姿势和测量方式一致。"


def action_for(key, dim, d, n, supplement):
    """Return an emphasis, drill, coaching cue and retest tied to the same finding."""
    if key == "asymmetry":
        flagged = [bar for bar in dim["visual"]["bars"] if bar["status"] != "ok"]
        if flagged:
            bar = max(flagged, key=lambda b: b["diff_pct"] - b["limit_pct"])
            label, side = bar["label"], bar["weaker_side"]
            landing = label == "高处落地缓冲分担"
            if landing:
                practice = "从低高度双脚落地后站稳开始，先观察双脚是否同时着地，再看左右受力。"
                cue = f"用正面录像核对「{side}」是反复出现还是偶发。每次落地站稳再开始下一次。"
            else:
                practice = "用熟悉的分腿蹲或单脚站稳练习左右控制，保持两侧相同的幅度和节奏。"
                cue = f"同一动作中确认「{side}」能重复出现。若下蹲、蹬地或落地偏向不同侧，分别记录。"
            return (f"先处理{label}中的左右差。", practice, cue,
                    f"同条件复测{label}。以本次 {bar['diff_pct']:g}% 为起点，向本档 {bar['limit_pct']:g}% 以内靠近，同时保持整体成绩。")
        if d.get("sl_dl_ratio") is not None and d["sl_dl_ratio"] < dim["support_ratio_limit"]:
            ratio = d["sl_dl_ratio"] * 100
            goal = dim["support_ratio_limit"] * 100
            return ("先改善单脚支撑后的蹬地能力。",
                    "用低台阶上步或分腿蹲做单脚支撑练习，再练可控的单脚起跳。",
                    "比较左右时用相同下蹲幅度。重点看是否稳住重心后再发力。",
                    f"重测两侧单脚跳和双脚跳。较低一侧目前为双脚跳高度的 {ratio:.0f}%，向 {goal:.0f}% 靠近，双脚跳高度也要保持。")
        if d.get("usr") is not None and d["usr"] < dim["rebound_ratio_limit"]:
            return ("先复核单脚和双脚反弹之间的差距。", "用稳定的单脚支撑练习，之后再尝试原测试高度。",
                    "看两侧触地节奏和反弹高度。避免为了更快离地而明显跳低。",
                    f"重测同一高度的单脚和双脚反弹。较弱侧当前保有 {d['usr']*100:.0f}%，向本档 {dim['rebound_ratio_limit']*100:.0f}% 参考水平靠近。")
        gap = d.get("sl_ct_diff_ms")
        return ("先复核单脚落地节奏。", "用轻松、可控的落地练习观察左右差。",
                "从正面记录两侧触地和重新蹬起的时机。",
                f"同一条件复测单脚触地时间，左右差从 {gap:g} 毫秒向 {dim['contact_gap_limit']:g} 毫秒以内靠近。"
                if gap is not None else "同条件复测左右跳高或双脚出力，同时记录两侧成绩。")

    if key == "strength":
        lift = min(dim["strength_tests"], key=lambda row: row["value"] / row["reference"])
        label, weight = lift["label"], lift["kg"]
        if weight is not None:
            target = d["bw_kg"] * lift["reference"]
            measure = f"用同一动作复测{label}重量和体重，以本次 {weight:g} 公斤为起点。"
            if lift["value"] < lift["reference"]:
                measure += f"本档参考约为 {target:.0f} 公斤，先看同标准下的重量是否稳步提高。"
            practice = f"把熟悉的{label}或同类基础力量动作放在体力较好的时段，先做到每次发力方向和动作幅度一致。"
            cue = "复测沿用同一深度、起始位置和器械。动作变形或幅度明显缩短时，先调整当前负荷。"
        else:
            measure = f"复测固定杠铃全力上拉。对照本次 {lift['value']:.2f} 倍体重与本档 {lift['reference']:.2f} 倍体重。"
            practice = "先确认全力上拉的站位和起始姿势，再用教练熟悉的蹲拉动作发展力量。"
            cue = "记录杠铃高度和关节位置。复测用同一设置，确保发力指令一致。"
        if d.get("cmj_h_cm") is not None and n["cmj_protocol"] != "single":
            measure += f"同时确认双脚跳高能否保持本次的 {d['cmj_h_cm']:g} 厘米。"
        return (f"优先补{label}所反映的力量能力。", practice, cue, measure)

    if key == "elasticity":
        triggers = dim["triggers"]
        focus = max(triggers, key=triggers.get)
        cmj_h, ttt = d.get("cmj_h_cm"), d.get("cmj_ttt_ms")
        if focus in ("contact", "rebound", "box_height"):
            ratio = d["dj30_rsi_ft"]
            ct = d.get("dj30_ct_ms")
            target = dim["contact_reference_ms"]
            if focus == "box_height":
                goal = f"保持测试动作与箱高。先核对从 30 到 45 厘米时反弹表现保留的 {d['gamma_dj']*100:.0f}%，暂以低箱为主。"
            elif focus == "contact" and ct is not None:
                goal = f"同一箱高复测，把触地用时从 {ct:g} 毫秒逐步向 {target:g} 毫秒以内靠近，同时保持跳高。"
            else:
                goal = f"同一箱高复测。观察腾空时间与触地时间之比能否超过本次 {ratio:.2f}，并分别核对跳高和触地用时。"
            return ("先改善落地到再次蹬起的节奏。",
                    "用熟悉的低高度双脚反弹，先做到落地平稳、蹬起连贯，再尝试减少触地停留。",
                    "同时观察落地控制、离地速度和跳高。动作变重、连续跳低时先结束这一轮。", goal)
        if focus == "repeat":
            return ("优先保持连续反弹后段的质量。",
                    "把连续弹跳练习拆成较短的小段。下降明显时先休息，再开始下一段。",
                    "观察前段和后段是否保持相同节奏。出现明显降高或触地拖长时结束该段。",
                    f"用相同方式重测十次连跳。关注衰减从 {d['sdi_10_pct']:g}% 向本档 {dim['decay_reference_pct']:g}% 以内靠近，同时保留前段输出。")
        if focus in ("early_force", "force_rise", "peak_force_ratio", "clean", "power"):
            if focus == "early_force":
                goal = (f"同姿势全力上拉，前 0.25 秒达到的力量比例从 {d['rfdi_pct']:g}% "
                        f"向 {dim['early_force_reference']:g}% 参考线靠近，同时记录最大拉力。")
            elif focus == "force_rise":
                goal = f"用相同起始姿势和发力指令复测，力量上升速度以本次每秒 {d['rfd_bw_s']:g} 倍体重为起点。"
            elif focus == "peak_force_ratio":
                goal = f"重复测起跳与上拉峰值力，对照本次 {d['dsi']*100:.0f}% 的两项峰值比，同时记录跳高和起跳用时。"
            elif focus == "clean":
                goal = f"同动作复测高翻和深蹲，观察高翻重量占深蹲的比例能否超过本次 {d['bcr']*100:.0f}%。"
            else:
                goal = f"同测法复测起跳功率，以本次 {d['mcp_w_kg']:g} 瓦/公斤为起点，同时记录跳高。"
            return ("优先练短时间内把力量发出来。",
                    "在充分休息后做熟悉的快速蹬伸练习，从轻负荷和清楚的起跳节奏开始。",
                    "看开始发力是否果断，每次动作能否保持同样的速度和幅度。", goal)
        height = f"本次双脚跳高 {cmj_h:g} 厘米。" if cmj_h is not None else ""
        time = f"本次从下蹲到离地用时 {ttt:g} 毫秒。" if ttt is not None else ""
        if n["cmj_protocol"] == "single":
            # Paired single-leg records may still contain valid barbell or rebound tests.
            cmj_h, ttt, height, time = None, None, "", ""
        if focus == "jump_pair":
            target = (f"本次下蹲跳 {cmj_h:g} 厘米、停稳跳 {d['sj_h_cm']:g} 厘米。"
                      "同条件分别复测两种跳法，看下蹲跳是否提高，同时保持停稳跳的高度。")
        else:
            target = height + time + "同姿势复测。跳高相当时争取更快离地，起跳用时相当时比较跳高。"
        return ("优先把已有力量转成连贯的起跳。" if focus == "conversion" else "优先改善从下蹲到蹬起的节奏。",
                "从双脚原地下蹲跳开始，保持固定手臂姿势，体会蹲下后连续蹬地。保留基础力量练习。",
                "从侧面看蹲到底后是否有额外停顿。每次用相近的下蹲幅度，同时观察起跳用时和跳高。", target)

    if key == "balanced":
        return ("维持本阶段训练安排。", "下一次训练继续用近期熟悉的动作和节奏。",
                "关注重复动作的质量和运动员反馈，先确认表现能稳定重复。", supplement)
    return ("先核对现有记录，再补一项能改变判断的测试。",
            "下一次热身后，用相同的动作要求记录有效试次。", "核对单位、测试设备和运动员编号。", supplement)


def review_details(diag, red):
    """Translate triggers already reported by the professional analysis."""
    f = diag["standards"]
    m = f["monitoring"]
    gate = diag["gates"]["safety_mahalanobis"]
    d = diag["derived"]
    translations = {"CMJ 离心制动期双侧不对称": "双脚下蹲刹住时的左右出力差",
                    "TTS ": "落地站稳用时 ", "RSI 失衡": "反弹能力左右差", "USR=": "",
                    "塌陷红线": "复核线", " 红线": " 复核线", "ms": " 毫秒", "BW": " 倍体重"}
    line_items = []
    if m["flag"] in ("RED", "ORANGE", "YELLOW", "REVIEW"):
        for label, field in (("个人基线", "drop_pct"), ("上一次同测法结果", "acute_drop_pct")):
            drop = m.get(field)
            if drop is not None and drop > 0:
                line_items.append(f"本次起跳效率比{label}下降 {drop:.1f}%。")
        if not line_items:
            line_items.append("同测法的起跳表现出现明显变化，先确认本次测试和恢复状态。")
    if m["asym_alert"]:
        line_items.append(f"下蹲刹住时的左右出力差较个人基线增加 {m['asym_change_pp']:.1f} 个百分点。")
    for reason in gate["reasons"]:
        if reason.startswith("马氏距离"):
            line_items.append("下蹲时的左右受力、单脚反弹、触地时间和落地站稳用时组合偏离工作台参考范围。")
        else:
            for old, new in translations.items():
                reason = reason.replace(old, new)
            line_items.append(reason + "。")
    if not line_items and f["today"] == "WHITE" and d.get("rsi_mod") is not None:
        line_items.append(f"本次计入跳高和起跳用时的起跳效率为 {d['rsi_mod']:.2f} 米/秒，触发当前位置的保护分组。")
    if not line_items and gate["warning"]:
        line_items.append("本次左右出力或落地站稳达到了复核条件，详情结合下方测试依据查看。")
    if not line_items and red:
        line_items.append("本次表现触发了训练状态复核。用同样方法重测后再决定当天负荷。")
    return line_items


def recorded_results(d, n, mods):
    values = []
    for key, label, unit in (("cmj_h_cm", "单脚跳高" if n["cmj_protocol"] == "single" else "双脚下蹲跳", "厘米"),
                             ("sj_h_cm", "停稳跳", "厘米"), ("cmj_ttt_ms", "起跳用时", "毫秒"),
                             ("tts_30_ms", "落地站稳用时", "毫秒"), ("dj30_ct_ms", "30 厘米反弹触地", "毫秒")):
        if d.get(key) is not None:
            values.append(f"{label} {d[key]:g} {unit}")
    for side, label in (("l", "左脚"), ("r", "右脚")):
        value = n.get(f"sl_cmj_{side}_h_cm")
        if value is not None:
            values.append(f"{label}单脚跳高 {value:g} 厘米")
    found = [f"已记录{'、'.join(values)}。"] if values else []
    found.extend(dim["summary"] for dim in mods.values() if dim["measurable"])
    return found or ["已保存本次成绩。需要补齐同一动作的对照项目，才能判断应优先训练的能力。"]


def decision_sections(evidence, training, cues, retest):
    return [{"title": "为什么这么判", "lines": evidence},
            {"title": "今天怎么安排", "lines": training},
            {"title": "现场观察", "lines": cues},
            {"title": "下次复测", "lines": retest}]


def guide(diag, mods, ranked, choices):
    d, n = diag["derived"], diag["normalized_input"]
    missing = [k for k, dim in mods.items() if not dim["measurable"]]
    count = len(mods) - len(missing)
    supplement = next_test(d, n, missing)
    monitor = diag["standards"]["monitoring"]
    red = diag["readiness"]["light"] == "RED" or monitor["flag"] == "RED"
    caution = (monitor["flag"] in ("YELLOW", "ORANGE", "REVIEW") or monitor["asym_alert"]
               or diag["standards"]["screen"] == "复核" or diag["gates"]["safety_mahalanobis"]["warning"])
    primary = ranked[0]["key"] if ranked else ("partial" if missing else "balanced")
    if missing and not ranked:
        choices.clear()
        choices.append(dict(choice_id="partial", title="补齐关键测试", rank=1, recommended=True,
                            badge="待补测", button_label="先补一项", level_label="信息不完整",
                            severity_score=0, reason_short=supplement, why_lines=[supplement],
                            coaching_tips=["保留这次记录，补测时用相同的动作要求和单位。"],
                            plan=dict(focus_title="下次测试", coach_quote=supplement, days=[])))
    focus_titles = []
    for choice in choices:
        cid = choice["choice_id"]
        key = primary if cid == "combo" else cid
        action, practice, cue, goal = action_for(key, mods.get(key), d, n, supplement)
        focus_titles.append(action.rstrip("。"))
        evidence = list(choice["why_lines"])
        if cid in ("partial", "balanced"):
            evidence = recorded_results(d, n, mods)
        training, cues, retest = [practice], [cue], [goal]
        if cid == "combo":
            second = ranked[1]
            _, next_practice, next_cue, next_goal = action_for(second["key"], second, d, n, supplement)
            action += f"兼顾{second['title']}，沿用同一份训练总量。"
            training.append(next_practice)
            cues.append(next_cue)
            retest.append(next_goal)
        elif choice["recommended"] and len(ranked) > 1:
            evidence.append(f"本档先处理{ranked[0]['title']}，并跟踪{ranked[1]['title']}。")
        if red or caution:
            evidence = review_details(diag, red) + evidence
            cues.insert(0, "确认队员当天状态、设备设置和测试动作与上次一致。")
        if red:
            action = "今天先暂停高冲击和大负荷练习，复核后再确定训练安排。"
            training = ["保留教练确认可做的低负荷活动。重点检查本次异常是否在同条件下重复出现。"]
            red_retest = "用相同测试方式复核触发提醒的项目，再由教练决定是否恢复原负荷。"
            if diag["gates"]["safety_mahalanobis"]["veto"] and (d.get("tts_30_ms") or 0) > 1300:
                red_retest = f"先复核落地站稳用时。记录能否从本次 {d['tts_30_ms']:g} 毫秒回到 1300 毫秒以内，保持箱高和落地要求一致。"
            retest = [red_retest, "若本次有疼痛或不适，请先交由专业人员评估。"]
        elif caution:
            action = "今天先复测，暂缓加量。复核通过后，" + action
            training.insert(0, "先完成同条件复测。确认状态后，再采用下面的训练方向。")
        if missing and not red and supplement not in retest:
            retest.append(supplement)
        choice["action"] = action
        choice["decision"] = decision_sections(evidence, training, cues, retest)
        plan = choice["plan"]
        plan["retest_goal"] = " ".join(retest)
        plan["coach_quote"] = action
        if red or cid == "partial":
            plan.update(days=[], focus_title="复测前先核对 · " + choice["title"])
        elif caution:
            plan["focus_title"] = "复测确认状态后执行 · " + plan["focus_title"]
    if red:
        if monitor["flag"] == "RED":
            title = "起跳表现明显回落，先复核今天的状态"
        elif d.get("tts_30_ms") is not None and d["tts_30_ms"] > 1300:
            title = f"跳下后用了 {d['tts_30_ms']/1000:g} 秒才站稳，先查落地控制"
        elif diag["gates"]["safety_mahalanobis"]["veto"]:
            title = "左右受力或落地表现需要复核，先不加负荷"
        else:
            title = "今天先复核起跳表现，暂缓加量"
    elif ranked:
        title = focus_titles[0]
    elif missing:
        title = f"已评估 {count} 项，先补齐关键测试" if count else "已记录成绩，还不能判断训练短板"
    else:
        title = "已测的三项能力均达标，保持当前节奏"
    return dict(primary_status=primary, headline=title, priority_advice=choices[0]["action"],
                measured_count=count, supplement=supplement if missing and not red else "",
                review="stop" if red else "check" if caution else "none")

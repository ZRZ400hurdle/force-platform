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


def action_for(key, dim, d, supplement):
    if key == "asymmetry":
        bars = dim["visual"]["bars"]
        if not any(b["status"] != "ok" for b in bars):
            return ("先练单脚支撑和稳稳落地，左右都练。", "比较两边单脚成绩，同时看双脚跳高有没有下降。")
        bar = max(bars, key=lambda b: b["diff_pct"])
        return ("先练左右均匀受力，观察分腿蹲和落地时身体有没有偏向一边。",
                f"复测{bar['label']}，看左右差能否从 {bar['diff_pct']:g}% 缩小，同时保住总成绩。")
    if key == "strength":
        return ("把训练重点放在稳定蹬地发力。先把蹲起做稳，再由教练决定是否加重量。",
                "用同一个力量动作、同样的幅度复测，同时检查跳高是否保持。")
    if key == "elasticity":
        ct = d.get("dj30_ct_ms")
        if dim["long_contact"] and d.get("dj30_rsi_ft") is not None:
            return ("先练落地后连贯蹬起，减少脚在地面停留的时间。先稳住，不急着加箱高。",
                    f"用同一箱高复测。触地比本次 {ct:g} 毫秒短，还要能跳得一样高。")
        if dim["conversion_gap"]:
            return ("深蹲力量已有储备，先把下蹲和蹬起连起来。保留力量练习，给快速起跳留出精力。",
                    f"同样的手臂姿势下，看跳高能否超过 {d['cmj_h_cm']:g} 厘米，起跳用时有没有变长。")
        if dim["decay"]:
            return ("留意连续跳后半段。节奏变慢、落地变重时先休息，优先保证每次动作质量。",
                    "按相同节奏再测连续跳，看后段掉速是否减少。")
        return ("练习下蹲接蹬起，动作连贯后再提速。不要为了抢时间牺牲跳高。",
                "复测同一动作，跳得一样高时看起跳是否更快，速度相同时看能否跳得更高。")
    if key == "balanced":
        return ("维持近期训练重点，留意同样动作的表现是否稳定。", supplement)
    return ("先保留熟悉的练习，暂不据此增加负荷。", supplement)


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
    for choice in choices:
        cid = choice["choice_id"]
        key = primary if cid == "combo" else cid
        action, goal = action_for(key, mods.get(key), d, supplement)
        if cid == "combo":
            action += f"兼顾{ranked[1]['title']}，不叠加两套训练量。"
        if red:
            action = "今天先暂停高冲击和大负荷练习。核对测试动作和身体状态，复测后再决定训练安排。"
            goal = "按相同方法复测异常项目。若有疼痛或不适，先交由专业人员评估。"
            choice["coaching_tips"] = ["先问队员是否有不适，再检查左右板位置、起跳和落地动作。"]
        elif caution:
            action = "今天先复测，不加量。确认状态后，" + action
        choice["action"] = action
        plan = choice["plan"]
        plan["retest_goal"] = goal
        if red or caution or missing:
            plan.update(days=[], coach_quote=action, focus_title="复测前先核对 · " + choice["title"])
    if red:
        if monitor["flag"] == "RED":
            title = "起跳表现明显回落，先复核今天的状态"
        elif d.get("tts_30_ms") is not None and d["tts_30_ms"] > 1300:
            title = f"跳下后用了 {d['tts_30_ms']/1000:g} 秒才站稳，先查落地控制"
        elif diag["gates"]["safety_mahalanobis"]["veto"]:
            title = "左右受力或落地表现需要复核，先不加负荷"
        else:
            title = "今天先复核起跳表现，暂缓加量"
    elif ranked and primary == "elasticity" and mods["elasticity"]["conversion_gap"]:
        title = "深蹲力量有储备，重点练怎样更快蹬起来"
    elif ranked and primary == "elasticity" and mods["elasticity"]["long_contact"]:
        title = "落地后停留较久，重点练稳住后快速弹起"
    elif ranked:
        title = {"asymmetry": "先看左右两腿能否一起出力", "strength": "优先补腿部力量，先把蹬地做稳",
                 "elasticity": "优先练快速发力，让下蹲和蹬起接得上"}[primary]
    elif missing:
        title = f"已评估 {count} 项，先补齐关键测试" if count else "已记录成绩，还不能判断训练短板"
    else:
        title = "已测的三项能力均达标，保持当前节奏"
    return dict(primary_status=primary, headline=title, priority_advice=choices[0]["action"],
                measured_count=count, supplement=supplement if missing and not red else "",
                review="stop" if red else "check" if caution else "none")

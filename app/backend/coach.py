"""Plain-language presentation of the professional engine's finalized decisions."""

import re

# Keep all cut-offs and load decisions in standards/biomechanics/prescription.
_SAFETY = {
    "30cm": "从 30 厘米高处落地后，站稳用时偏长。",
    "TTS": "落地时冲击较大，站稳也慢。",
    "落地冲击": "落地时，两条腿承受的冲击相差较大。",
    "单腿叉腰跌落跳 RSI": "单脚落地再起跳时，左右腿的反弹能力差距较大。",
    "单腿叉腰跌落跳高度": "单脚落地再起跳时，两条腿跳出的高度差距较大。",
    "CMJ": "下蹲刹住身体时，两条腿用力差距较大。",
    "单腿反应": "和双脚跳相比，单脚的反弹表现偏低。",
    "马氏": "把左右腿的用力、触地和落地表现放在一起看，与参考范围差距较大。",
}
_PHASE = {
    "前段偏低": "从最低点开始蹬地时，前半程发力偏少。",
    "后段偏低": "快要离地时，后半程发力偏少。",
    "两段偏低": "蹬地前后两段的发力都偏少。",
    "均衡": "蹬地前后两段的发力都达到了同档参考水平。",
}


def coach_status(diag, plan):
    rows = plan["final_weekly_plan"]
    rd = diag["readiness"]
    if not rows or rd["volume_coeff"] == 0:
        return "hold"
    if (rd["light"] != "GREEN" or rd["volume_coeff"] != 1
            or any(item["sets"] == 0 for item in rows)):
        return "review"
    return "usual"


def _plain_slot(slot):
    """Describe the actual slot, avoiding inherited template counts on substitutes."""
    day = slot["day"]
    if not slot["sets"]:
        return dict(day=day, name="跌落跳" if slot["id"] == "S1_PLYO_HIGH" else "连续跳",
                    cue="先不做，补测后再定", held=True)
    if slot["exercise"] == "低冲击制动控制":
        return dict(day=day, name="分腿蹲，下蹲后保持不动", cue="替代跳跃练习，复测后再提速", held=False)
    if slot.get("override_note") == "实测候选":
        return dict(day=day, name=slot["exercise"], cue="先复测，触地不超过 0.25 秒后再定组数", held=False)
    name = re.sub(r" \([^)]+\)", "", slot["exercise"]).replace("VBT ", "").replace("快速向心", "快速起身")
    name = name.replace("去摆臂高刚度簇组", "叉腰快速连续跳").replace("克服式等长拉", "固定杠铃用力上拉")
    text = slot["prescription"].split(" · 分段重点")[0]
    text = re.sub(r"^\d+ 组 · ", "", text)
    text = re.sub(r"(\d+)×(\d+)/侧", r"\1 组，每侧 \2 次", text)
    text = re.sub(r"(\d+)×(\d+)m\b", r"\1 组，每组走 \2 米", text)
    text = re.sub(r"(\d+)×(\d+)s\b", r"\1 组，每组保持 \2 秒", text)
    text = re.sub(r"(\d+)×\[(\d+)次叉腰快跳\]", r"\1 组，每组快跳 \2 次", text)
    text = re.sub(r"(\d+)×(\d+)", r"\1 组，每组 \2 次", text)
    text = re.sub(r"休 (\d+)s", lambda m: f"休息 {int(m[1]) // 60} 分钟" if int(m[1]) % 60 == 0
                  else f"休息 {m[1]} 秒", text)
    for key, value in (
        ("节奏 2-0-X-0", "下放 2 秒，随即快速起身"), ("Cluster 1+1+1", "每次之间短歇"),
        ("RPE 8", "用力感 8 分，满分 10 分"), ("锚定 ", ""), ("VBT ≥ ", "杠铃速度至少 "),
        (" m/s", " 米/秒"), ("1RM", "单次最大重量"), ("RDL", "罗马尼亚硬拉"),
        ("Nordic", "北欧挺"), ("3s离心", "下放 3 秒"), ("3s 匀速离心退让不后坐", "匀速下蹲 3 秒，不后坐"),
        ("CT<190ms", "触地少于 0.19 秒"), ("目标 CT < 200ms", "触地少于 0.2 秒"),
        ("簇间休 12–15s", "组间休息 12 至 15 秒"), ("等长炸拉", "固定杠铃快速发力"),
        ("骨盆零侧倾", "骨盆保持水平"), ("kg", " 公斤"),
    ):
        text = text.replace(key, value)
    text = re.sub(r"(\d+%(?:–\d+%)?) 单次最大重量", r"用单次最大重量的 \1", text)
    # Only expose conversions for an explicit 1RM percentage, never velocity loss or effort.
    load = re.search(r"(\d+)%(?:–(\d+)%)? 1RM", slot["prescription"])
    percentages = [int(x) for x in load.groups() if x] if load else []
    old = slot.get("sets_before_adjustment")
    if old and old != slot["sets"]:
        name += f"（原 {old} 组，现 {slot['sets']} 组）"
    return dict(day=day, name=name, cue=text, held=False, percentages=percentages)


def _missing(d, f):
    required = {"cmj_asym_ecc": "下蹲时左右腿的用力差", "tts_30_ms": "落地站稳时间"}
    if d["ila_rsi_pct"] is None or d["sl_ct_diff_ms"] is None:
        required.update(sldj="左右单脚跳高和触地时间")
    if f["today"] == "PENDING":
        required.update(cmj_h_cm="跳高", cmj_ttt_ms="起跳用时",
                        cmj_epf_bw="下蹲时最大受力", cmj_peak_power_w_kg="起跳峰值功率")
    return [label for key, label in required.items() if d.get(key) is None]


def explain(diag, history, status, reasons, retest, plan):
    d = diag["derived"]
    f = diag["standards"]
    n = diag["normalized_input"]
    guide = []
    hold = status == "hold"
    def section(title, *lines):
        lines = [line for line in lines if line]
        if lines:
            guide.append([title, lines])

    height, time = d["cmj_h_cm"], d["cmj_ttt_ms"]
    gap, stable = d["cmj_asym_ecc"], d["tts_30_ms"]
    previous = next((r for r in reversed(history) if
        all(r.get(k) == n.get(k) for k in ("cmj_protocol", "cmj_height_method"))
        and r.get("cmj_h_cm") is not None and r.get("cmj_ttt_ms") is not None), None)
    if hold:
        priority = "先把原课表里的大重量和连续冲击项目划掉。先看队员怎样刹住、能否站稳，再谈跳得够不够高。"
    elif any(r.get("sets_before_adjustment") for r in plan["final_weekly_plan"]):
        priority = "本周先减量。下方动作表写的就是调整后的组数，不要再减一次，也不要把少做的组数挪到第二天补齐。"
    elif any(not r["sets"] for r in plan["final_weekly_plan"]):
        priority = "先看本周动作表里的暂停项。缺了一项测试，只能说明证据不够，不能据此说队员这项能力差。"
    else:
        priority = "课前先问最近睡眠、上一堂课有多累、今天有没有不舒服，再对照下面的测试表现安排本次训练。"
    section("这堂课先抓什么", priority, *reasons[2:])
    if height is not None or time is not None:
        comparison = "还没有可对照的完整记录。这次先记下来，不凭一次成绩判断进步或退步。"
        if previous and height is not None and time is not None:
            change = height-previous["cmj_h_cm"]
            delay = time-previous["cmj_ttt_ms"]
            h = "跳高持平" if abs(change)<.05 else f"跳高{'增加' if change>0 else '减少'}了 {abs(change):.1f} 厘米"
            t = "起跳用时相同" if abs(delay)<.5 else f"起跳{'多用' if delay>0 else '少用'}了 {abs(delay)/1000:.3f} 秒"
            comparison = f"和 {previous['test_date']} 的上次记录相比，{h}，{t}。"
            comparison += ("成绩保住了，但准备时间变长。看一看是不是蹲得更深，或蹲到底后停了一下。" if delay>0 and change>=0
                else "虽然离地更快，但跳低了。先看动作是否做完整，别只催他快。" if delay<0 and change<0
                else "跳得更低，准备也更久。先问近期训练量和恢复情况，再按相同条件复测。" if delay>0 and change<0
                else "下次继续对照这两个数，看变化能不能重复出现。")
            if n.get("cmj_height_method") in (None,"unspecified"):
                comparison += "记录未标明测高方法，请先确认两次用的是同一种方法。"
        section("跳得高，起跳就一定快吗",
                f"这次跳高 {height:g} 厘米，反映最后把身体送上去多高。" if height is not None else "",
                f"从开始下蹲到双脚离地用了 {time/1000:.3f} 秒。这段时间包括下蹲、刹住和蹬地，不是身体在空中停留的时间。" if time is not None else "",
                comparison)
    if gap is not None:
        more, less = ("左","右") if gap>0 else ("右","左")
        side = f"这次两腿相差 {abs(gap):g}%，{more}腿承担得更多，{less}腿贡献较少。" if gap else "这次下蹲制动时两侧贡献相同。"
        section("下蹲时，哪条腿承担得更多",
                "想象队员从站立开始下蹲。到最低点之前，两腿要先把下落的身体刹住。这里看的是这一小段里两条腿各出了多少力。"+side,
                f"回看正面录像，留意腰带扣有没有向{more}边移，{less}脚有没有提前抬跟。先核对两脚是不是各踩一块板、站距是否一致。差值不能直接当作两腿肌力差。" if gap else "这一段对称，不代表蹬地和落地也完全一致。",
                "复测时看差距有没有缩小，也看每次是否总往同一边偏。若每次方向都不同，先检查脚位和动作是否一致。")
    if stable is not None:
        section("落地后能不能及时站稳",
                f"这次从 30 厘米高处落地，脚碰地后用了 {stable/1000:.2f} 秒才站稳。这和跳深时脚接触地面多久是两件事。",
                "回看落地后第一步，先看脚有没有挪，再看身体是否左右晃、是否又蹲了一次才稳住。把观察到的动作记下来，别只记录一个时间。",
                "下一次保持相同落差、鞋和站位。既看站稳时间，也看有没有通过迈步、换脚或扶物来找平衡。")
    sj=d.get("sj_h_cm")
    if sj and height:
        section("下蹲这一下，有没有帮上忙",
                f"先蹲好、停稳再跳是 {sj:g} 厘米，站着快速下蹲再跳是 {height:g} 厘米。两种跳法相差 {abs(height-sj):.1f} 厘米。",
                "两次都要叉腰，第二次才允许快速下蹲。如果静蹲跳偷偷又蹲了一下，两次成绩就不好比。" if n.get("cmj_protocol")=="akimbo" else "起跳姿势和摆臂方式不同会影响结果，先统一动作再比较。",
                "快速下蹲后高度提高较多，也可能是停稳起跳做得不好。先复核静蹲动作，再决定是否需要补基础力量。")
    if d.get("imtp_rel") is not None:
        section("有多大劲，和能不能马上用出来",
                "最大拉力来自估算。不能把它当作力台实测成绩，也不要照它给队员加重量。" if d["imtp_is_proxy"] else
                f"固定住杠铃向上用力拉，测得的峰值力约为体重的 {d['imtp_rel']:.2f} 倍。它描述用力上限，不能直接换成深蹲重量。",
                f"开始用力后的四分之一秒，已用出这次峰值的 {d['eta_250']:g}%。短时间发力要看这个过程，不能只看最后拉到多大。" if d.get("eta_250") is not None and not d["imtp_is_proxy"] else "要判断能不能快速用出力量，还需要同次测试的早期拉力记录。")
    section("下次复测怎么判断",retest,
            "沿用相同热身、脚位、摆臂方式和测高方法。记录每次有效动作，比较平均表现，别只挑最高的一跳。",
            "如果跳得更高，但偏向一侧更明显，或者落地更久才站稳，先复核动作，不急着增加难度。")
    words = "今天先不抢高度和重量。我们先把刚才的动作看清楚，等复核完再决定什么时候恢复。" if hold else (
        "今天先按调整后的量做，不补组。下次我们一起看，能不能用更短的时间跳到原来的高度。" if f["monitoring"]["flag"]=="YELLOW"
        else "今天先把已经确认的动作做好。每次站在同一个位置，落地后稳住，让我看清楚两边怎么用力。")
    section("可以直接这样跟队员说", "“"+words+"”")
    return guide


def coach_brief(diag, plan, history=()):
    status = coach_status(diag, plan)
    if not diag["dirty_data_gate"]["passed"]:
        return dict(status=status, headline="先核对记录，暂不排课", action="请核对测试数值和单位。",
                    reasons=["这次数据没有通过检查。"], retest="更正或补测后重新录入。", week=[], facts=[])
    d, f = diag["derived"], diag["standards"]
    gate, monitor = diag["gates"]["safety_mahalanobis"], f["monitoring"]
    if status != "hold" and not any(d.get(k) is not None for k in (
            "cmj_h_cm", "rsi_mod", "cmj_pf_bw", "sj_h_cm", "sq_rel", "dl_rel", "pc_rel", "imtp_rel",
            "sdi_10_pct", "dj30_rsi_ft", "dj45_rsi_ft", "ila_rsi_pct", "tts_30_ms")):
        return dict(status="review", headline="测试记录不足，先补测", action="先核对录入项目，暂不按模板安排训练。",
                    reasons=["缺少可用于安排本周训练的力量、跳跃或落地表现。"],
                    retest="按原测试方法补充本次实测值后再查看。", week=[], facts=[])
    rows = plan["final_weekly_plan"]
    flag, diff = monitor["flag"], d["cmj_asym_ecc"]
    reasons = [next((value for key, value in _SAFETY.items() if r.startswith(key)),
                    "落地或左右腿表现需要复核。") for r in gate["reasons"]]
    if flag in ("YELLOW", "ORANGE", "RED", "REVIEW"):
        acute = monitor["acute_drop_pct"]
        if flag in ("RED", "REVIEW") and acute is not None and acute > 10:
            reasons.append(f"综合跳高和起跳用时，这次表现比上一次下降了 {acute:g}%。")
        else:
            prefix = "连续两次" if flag in ("YELLOW", "ORANGE") else "本次"
            reasons.append(f"综合跳高和起跳用时，{prefix}低于个人基准，本次低了 {monitor['drop_pct']:g}%。")
    if f["screen"] == "复核":
        reasons.append("下蹲时两条腿用力有差别，先核对站位和两块力台的零点。")
    if monitor["asym_alert"]:
        reasons.append("左右腿用力差比个人基准明显增大。")
    if f["signal"] == "白组":
        reasons.append("综合跳高和起跳用时，表现低于该位置的训练参考。")
    missing = _missing(d, f)
    if gate["warning"] and not reasons:
        reasons.append("落地站稳或左右腿表现需要再确认。")
    if missing:
        reasons.append("还缺" + "、".join(missing) + "。")
    if status == "hold":
        headline, action = "暂缓大重量和强冲击训练", "先停下原计划中的大重量、快速发力和跳跃练习，交由教练与专业人员复核。"
        retest = "今天先安排专业评估，确认可以复测后，再按相同动作和条件测试。"
        if flag != "RED" and f["screen"] == "限制":
            retest = "48 小时内请专业人员复核。确认可以复测后，再按相同站位检查左右腿用力。"
    else:
        retest = "下次队测沿用相同动作、设备和测量方法，和自己的记录比较。"
        if status == "review":
            retest = "恢复原训练量或增加冲击前，按相同动作和条件复测。"
        if flag == "YELLOW":
            retest = "48 小时内按相同条件复测跳高和起跳用时，再决定是否恢复原量。"
        elif flag == "ORANGE":
            retest = "本轮训练周期先复核状态，恢复反弹跳之前再测一次。"
        scaled = [row for row in rows if "sets_before_adjustment" in row]
        held = [row for row in rows if row["sets"] == 0]
        replaced = any(row["exercise"] == "低冲击制动控制" for row in rows)
        if scaled:
            old = sum(row["sets_before_adjustment"] for row in scaled)
            new = sum(row["sets"] for row in scaled)
            headline = "本周减少训练组数" if new < old else "本周训练量需确认"
            action = f"本周受调整的主项合计从 {old} 组改为 {new} 组。下表已算好，无需再次调整。"
            if monitor["baseline"] is None:
                reasons.append("根据近期多项测试的变化，建议课前再核对状态。")
        elif diag["readiness"]["volume_coeff"] != 1:
            headline, action = "先确认本周训练量", "建议的组数调整尚未应用，请和体能教练确认后再执行。"
        elif replaced:
            headline, action = "把跳跃改为低冲击练习", "用分腿蹲停顿练习替代跳跃，重点练习下蹲时稳稳刹住身体。"
        elif held:
            headline = "先补测，再安排" + "和".join(_plain_slot(r)["name"] for r in held)
            action = "标记为暂停的项目先不做，其余项目按表复核。"
        elif status == "review":
            headline, action = "课前先复核", "先核对本次表现和身体感受，确认后再按下表训练。"
        else:
            headline, action = "按本周计划训练", "已测项目未触发限制，按下表执行，课前照常询问身体感受。"
        if held:
            reasons.append("跳跃测试或落地复核还不完整，暂不安排" + "、".join(_plain_slot(r)["name"] for r in held) + "。")
        if replaced:
            reasons.append("根据本次起跳和下蹲表现，先练控制，再提高速度。")
        if d["imtp_is_proxy"]:
            reasons.append("最大拉力来自估算，安排加重前先补测。")
        if f["phase"]["quadrant"] in _PHASE and f["today"] in ("GOLD", "PURPLE"):
            reasons.append(_PHASE[f["phase"]["quadrant"]])
    if not reasons:
        reasons.append("现有测试未提示需要减量。" if status == "usual" else "请对照专业分析复核本次训练安排。")
    facts = []
    for label, value, unit in (("跳了多高", d["cmj_h_cm"], "厘米"),
                               ("起跳用了多久", d["cmj_ttt_ms"], "毫秒"),
                               ("落地多久站稳", d["tts_30_ms"], "毫秒")):
        if value is not None:
            facts.append([label, f"{value:g} {unit}"])
    if diff is not None:
        side = "左侧较大" if diff > 0 else "右侧较大" if diff < 0 else "两侧相同"
        facts.append(["下蹲时左右用力差", f"{abs(diff):g}% · {side}"])
    return dict(status=status, headline=headline, action=action, reasons=reasons, retest=retest,
                week=[] if status == "hold" else [_plain_slot(row) for row in rows], facts=facts,
                guide=explain(diag, history, status, reasons, retest, plan))

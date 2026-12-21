"""Plain-language decisions and per-dimension coaching advice shared by the roster, dashboard and exports."""

from .history_filter import is_metric_history_comparable
from .standards import get_tier_spec, normalize_sex


def _kg_range_hint(base_kg, low_pct, high_pct=None):
    """Return a friendly rounded kg hint from a known 1-rep max without jargon."""
    if base_kg is None or base_kg <= 0:
        return ""
    lo = round(base_kg * low_pct / 100.0 / 2.5) * 2.5
    if high_pct is None or high_pct == low_pct:
        return f"（约 {lo:g} 公斤）"
    hi = round(base_kg * high_pct / 100.0 / 2.5) * 2.5
    return f"（约 {lo:g} 至 {hi:g} 公斤）"


def _as_list(val):
    if isinstance(val, (list, tuple)):
        return [x for x in val if x]
    return [val] if val else []


def _dedupe(lines):
    seen = set()
    out = []
    for line in lines:
        if line and line not in seen:
            seen.add(line)
            out.append(line)
    return out


def comparisons(d, n, history):
    """Compare like-for-like values from the latest compatible visit that shares >=1 measured metric."""
    spec_rows = (
        ("cmj_h_cm", "单脚跳" if n["cmj_protocol"] == "single" else "下蹲跳", "厘米"), ("cmj_ttt_ms", "起跳用时", "毫秒"),
        ("cmj_asym_ecc", "刹车左右差", "%"), ("tts_30_ms", "站稳用时", "毫秒"),
        ("sq_rel", "深蹲与体重比", "倍"), ("sj_h_cm", "停稳跳", "厘米"),
        ("dj30_ct_ms", "反弹触地", "毫秒"), ("sl_cmj_asym_pct", "单脚跳左右差", "%"),
    )
    target_ctx = {
        "cmj_protocol": n.get("cmj_protocol", "akimbo"),
        "cmj_height_method": n.get("cmj_height_method", "unspecified"),
        "sj_height_method": n.get("sj_height_method", "unspecified"),
        "sj_qc_status": n.get("sj_qc_status", "valid"),
        "cmj_asym_caliber": n.get("cmj_asym_caliber", "gross_impulse"),
        "imtp_is_proxy": d.get("imtp_is_proxy", False),
    }
    for row in reversed(history or ()):
        if row.get("test_date", "") > n["test_date"]:
            continue
        pairs = []
        for key, label, unit in spec_rows:
            ok, _ = is_metric_history_comparable(key, row, target_ctx)
            if not ok:
                continue
            old, new = row.get(key), d.get(key)
            if old is None or new is None:
                continue
            if unit == "%":
                old, new = abs(old), abs(new)
            delta = round(new - old, 2)
            change = (f"{delta:+g}" + ("个百分点" if unit == "%" else unit)) if delta else "持平"
            pairs.append(dict(label=label, before=f"{old:g}", now=f"{new:g}{unit}", change=change))
        if pairs:
            return {"date": row["test_date"], "pairs": pairs[:3]}
    return {"date": None, "pairs": []}


def next_test(d, n, missing, *, ungraded_sex=False):
    if n["cmj_protocol"] == "single":
        return "补测双脚叉腰下蹲跳，单脚跳高不套用双脚跳的标准。"
    if d.get("eur") is None and n.get("sj_qc_status") == "all_pre_dip":
        return "静蹲跳均存在明显预下沉，暂不评估弹性利用率，建议指导运动员蹲稳停顿 2 秒后直接发力重测。"
    if d.get("eur") is None and n.get("sj_qc_status") == "insufficient_quiet":
        return "静蹲跳起跳前静止停顿不足 0.8 秒最低要求，暂不评估弹性利用率，建议指导运动员蹲稳停顿满 2 秒后直接发力重测。"
    if d.get("tts_30_ms") is None and n.get("tts_qc_status") == "releft_plate":
        return "单脚落地测试在站稳前再次离板，暂未取得有效站稳时间，建议指导运动员落地后稳住单脚满 1 秒重测。"
    if ungraded_sex and normalize_sex(n.get("sex")) == "unknown":
        return "请先补充运动员性别资料，依赖性别的分档参考将在确认资料后启用。"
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


def action_for(key, dim, d, n, supplement, tier_mode="regular"):
    """Return an emphasis, practice list, coaching cues list and retest goals tied to the same finding."""
    sq_kg = n.get("sq_1rm")
    dl_kg = n.get("dl_1rm")
    pc_kg = n.get("pc_1rm") or n.get("floor_clean_kg")

    if key == "asymmetry":
        flagged = [bar for bar in dim["visual"]["bars"] if bar["status"] != "ok"]
        if flagged:
            bar = max(flagged, key=lambda b: b["diff_pct"] - b["limit_pct"])
            label, side = bar["label"], bar["weaker_side"]
            landing = label == "高处落地缓冲分担"
            if landing:
                practices = [
                    "从 15 至 20 厘米低高度双脚落地后站稳开始（3 组，每组 5 次，落地后静止稳住 2 秒），先确认双脚同时着地，再看左右受力。",
                    f"搭配单腿控速缓冲练习：针对「{side}」先做 3 组，每组 6 次慢速单腿下蹲触箱（下放用时 3 秒），另一侧保持同重同数。",
                    "主练前先做 2 组弹力带侧步走与单腿臀桥激活，若落地膝盖明显内扣或脚踝晃动，立刻退回原地落地稳停。",
                ]
                cues = [
                    f"用正面录像核对「{side}」是反复出现还是偶发。每次落地站稳再开始下一次。",
                    "观察脚尖与膝盖是否保持同一方向，落地声音是否均匀轻脆，避免单侧脚跟先砸地。",
                    "单侧出现膝踝隐痛、打软腿或明显避重时，当场停止高处落地练习。",
                ]
            else:
                practices = [
                    f"用熟悉的分腿蹲或保加利亚单腿蹲练习左右控制（3 至 4 组，每侧 6 至 8 次，组休 90 秒），先练「{side}」并用弱侧可稳控的重量固定两侧负荷。",
                    "热身阶段加入 2 组单脚站稳控膝与低台阶慢速上步（每侧 8 次），体会弱侧全脚掌稳踩发力，再进入双腿主项。",
                    "若场地无杠铃，可用自重控速分腿蹲（下放 3 秒、底部停 1 秒）替代，弱侧可酌情多补 1 组低疲劳技术组。",
                ]
                cues = [
                    f"同一动作中确认「{side}」能重复出现。若下蹲、蹬地或落地偏向不同侧，分别记录。",
                    "从正面观察骨盆是否水平、身体是否向强侧平移借力，动作幅度必须左右完全一致。",
                    "若弱侧最后两次明显变形或晃动，宁可降重或减次，不用强侧代偿凑数。",
                ]
            retests = [
                f"同条件复测{label}。以本次 {bar['diff_pct']:g}% 为起点，向本档 {bar['limit_pct']:g}% 以内靠近，同时保持整体成绩。",
                "建议 2 至 3 周后在相同热身和站位下复测，确认左右差稳定收敛后再逐步加回大负荷双腿跳跃。",
            ]
            return (f"先处理{label}中的左右差。", practices, cues, retests)

        if d.get("sl_dl_ratio") is not None and d["sl_dl_ratio"] < dim["support_ratio_limit"]:
            ratio = d["sl_dl_ratio"] * 100
            goal = dim["support_ratio_limit"] * 100
            return (
                "先改善单脚支撑后的蹬地能力。",
                [
                    "用低台阶上步或保加利亚分腿蹲做单脚支撑练习（4 组，每侧 6 次，组休 90 秒），先把单腿推起做稳。",
                    "随后衔接低幅可控单脚起跳落地稳停（3 组，每侧 4 次），强调先稳住重心再向上蹬伸。",
                    "全程保持弱侧先行、两侧同重同数，避免用双腿大负荷疲劳后再练单脚。",
                ],
                [
                    "比较左右时用相同下蹲幅度。重点看是否稳住重心后再发力。",
                    "正面观察支撑腿膝盖是否内扣、上半身是否过度前趴借力。",
                    "单脚起跳落地晃动超过两步时，先降低起跳高度或减慢节奏。",
                ],
                [
                    f"重测两侧单脚跳和双脚跳。较低一侧目前为双脚跳高度的 {ratio:.0f}%，向 {goal:.0f}% 靠近，双脚跳高度也要保持。",
                    "每 2 至 3 周同条件跟踪一次，同时核对左右单脚跳高度差是否保持在安全范围内。",
                ],
            )

        if d.get("usr") is not None and d["usr"] < dim["rebound_ratio_limit"]:
            return (
                "先复核单脚和双脚反弹之间的差距。",
                [
                    "先用稳定的单脚支撑与低幅单脚垫步练习脚踝刚度（3 组，每侧 6 次），之后再尝试原测试高度。",
                    "搭配后脚垫高分腿蹲（3 组，每侧 6 次）与坐姿/站姿单脚提踵控速（3 组，每侧 10 次），补足单脚支撑底子。",
                    "本阶段暂不增加高箱单脚跌落总量，优先把触地节奏和落地控制做干净。",
                ],
                [
                    "看两侧触地节奏和反弹高度。避免为了更快离地而明显跳低。",
                    "观察较弱一侧着地时脚跟是否砸地、膝盖是否明显下塌缓冲。",
                    "如出现脚踝发软或单侧触地明显拖慢，立刻停止该组并延长休息。",
                ],
                [
                    f"重测同一高度的单脚和双脚反弹。较弱侧当前保有 {d['usr']*100:.0f}%，向本档 {dim['rebound_ratio_limit']*100:.0f}% 参考水平靠近。",
                    "复测时保持相同箱高和鞋具，同时记录左右两脚各自的触地时间和跳高。",
                ],
            )

        gap = d.get("sl_ct_diff_ms")
        return (
            "先复核单脚落地节奏。",
            [
                "用轻松、可控的低幅单脚落地稳停与原地单脚轻弹练习观察左右差（3 组，每侧 5 次，组休 90 秒）。",
                "热身中加入单脚平衡与脚踝小幅弹性垫步，先让较慢一侧找到清晰的前脚掌触地发力感。",
                "主课保留对称分腿蹲 3 组、每侧 6 次，确保左右动作速度与幅度一致。",
            ],
            [
                "从正面记录两侧触地和重新蹬起的时机。",
                "听落地声音是否清脆一致，留意较慢一侧是否习惯全脚掌着地导致粘地。",
                "每次落地稳停 2 秒确认不晃动，再进行下一次。",
            ],
            [
                (f"同一条件复测单脚触地时间，左右差从 {gap:g} 毫秒向 {dim['contact_gap_limit']:g} 毫秒以内靠近。"
                 if gap is not None else "同条件复测左右跳高或双脚出力，同时记录两侧成绩。"),
                "2 至 3 周后在相同鞋具与热身下复测，确认左右节奏同步后再提高难度。",
            ],
        )

    if key == "strength":
        lift = min(dim["strength_tests"], key=lambda row: row["value"] / row["reference"])
        label, weight = lift["label"], lift["kg"]
        ref_kg = weight if weight is not None else sq_kg
        if weight is not None:
            target = d["bw_kg"] * lift["reference"]
            measure = f"用同一动作复测{label}重量和体重，以本次 {weight:g} 公斤为起点。"
            if lift["value"] < lift["reference"]:
                measure += f"本档参考约为 {target:.0f} 公斤，先看同标准下的重量是否稳步提高。"
            hint = _kg_range_hint(ref_kg, 80, 85)
            practices = [
                f"把熟悉的{label}或同类基础力量动作放在体力较好的时段，先做到每次发力方向和动作幅度一致；推荐 4 至 5 组，每组 3 至 5 次，使用最大重量的 80% 至 85%{hint}，组间充分休息 3 分钟。",
                "搭配 1 项后链或单腿辅助力量（如六角杠硬拉、罗马尼亚硬拉或保加利亚分腿蹲，3 组，每组 6 至 8 次），巩固下肢整体推力与骨盆稳定。",
                "训练顺序上先做轻快热身激活，再做主项大力量；若当天无杠铃或状态偏累，改用负重高脚杯蹲或慢速控速分腿蹲（下放 3 秒）保质不冲极限。",
            ]
            cues = [
                "复测沿用同一深度、起始位置和器械。动作变形或幅度明显缩短时，先调整当前负荷。",
                "下放阶段保持核心收紧、脊柱中立，蹲起或拉起时全力加速，避免靠借力猛弹或塌腰硬撑。",
                "每组保留 1 至 2 次余力，做到动作变慢明显或重心前倾即止，不拼力竭组。",
            ]
        else:
            measure = f"复测固定杠铃全力上拉。对照本次 {lift['value']:.2f} 倍体重与本档 {lift['reference']:.2f} 倍体重。"
            practices = [
                "先确认全力上拉的站位和起始姿势，再用教练熟悉的蹲拉动作发展力量（每周 2 次基础力量主课，每次 4 组，每组 4 至 5 次，组休 3 分钟）。",
                "加入 3 秒固定杆分段发力或暂停深蹲（底部停顿 2 秒后快速推起，4 组，每组 4 次），强化静止启动时的全身刚性。",
                "搭配核心抗屈曲练习与后链臀腿强化，确保上肢拉力和下肢蹬地力能顺畅传导。",
            ]
            cues = [
                "记录杠铃高度和关节位置。复测用同一设置，确保发力指令一致。",
                "启动前先拉紧杆身消除松弛，听到口令瞬间垂直向上发力，避免耸肩借力或后仰拉扯腰部。",
                "每组间充分休息 2 至 3 分钟，保持每一次发力质量而非追求出汗疲劳。",
            ]
        if d.get("cmj_h_cm") is not None and n["cmj_protocol"] != "single":
            measure += f"同时确认双脚跳高能否保持本次的 {d['cmj_h_cm']:g} 厘米。"
        retests = [
            measure,
            "建议 3 至 4 周为一个基础力量周期，周期末安排 2 至 3 天减量恢复后再同条件复测，避免带着疲劳测不出真实增长。",
        ]
        return (f"优先补{label}所反映的力量能力。", practices, cues, retests)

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
            return (
                "先改善落地到再次蹬起的节奏。",
                [
                    "用熟悉的 20 至 30 厘米低高度双脚反弹（4 组，每组 4 至 5 次，组休 2 分钟），先做到落地平稳、蹬起连贯，再尝试减少触地停留。",
                    "把快速反弹安排在热身后、大力量之前，确保神经状态最清爽；总有效触地次数控制在 20 至 30 次以内，重质不重量。",
                    "配合脚踝刚度打底（如直腿小幅轻快垫步 3 组，每组 10 次 + 负重提踵控速保持 3 组，每组 25 秒），让脚掌像弹簧一样短促回弹。",
                ],
                [
                    "同时观察落地控制、离地速度和跳高。动作变重、连续跳低时先结束这一轮。",
                    "听着地声音：清脆短促说明脚踝绷住了，沉闷拍地或膝盖深弯说明缓冲太久。",
                    "每次从箱上自然迈下而非向上跳下，前脚掌主动迎地发力，不让脚跟重砸。",
                ],
                [
                    goal,
                    "每 2 至 3 周同箱高复测一次，触地时间稳步缩短且跳高不掉，再考虑小幅提高箱高。",
                ],
            )

        if focus == "repeat":
            hop_reps = max(4, (d.get("hop10_inflection_k") or 7) - 1)
            return (
                "优先保持连续反弹后段的质量。",
                [
                    f"把连续弹跳练习拆成较短的小段（4 组，每组连续快跳 {hop_reps} 次，组休 90 秒）。下降明显时先休息，再开始下一段。",
                    "主练后加入小腿与跟腱耐力支撑（站姿/坐姿提踵保持 3 组，每组 30 秒），提升后半程脚踝刚度保持能力。",
                    "每周安排 2 次即可，中间间隔至少 48 小时，避免小腿过劳导致越跳越粘。",
                ],
                [
                    "观察前段和后段是否保持相同节奏。出现明显降高或触地拖长时结束该段。",
                    "全程保持核心收紧、手臂贴稳或协调摆动，避免跳到后半段身体前倾乱晃。",
                    "若小腿肚或跟腱发紧发沉，立刻缩短每组次数并延长组休。",
                ],
                [
                    f"用相同方式重测十次连跳。关注衰减从 {d['sdi_10_pct']:g}% 向本档 {dim['decay_reference_pct']:g}% 以内靠近，同时保留前段输出。",
                    "复测时记录前 3 跳与后 3 跳的高度和触地变化，确认后段稳住而非靠前段留力。",
                ],
            )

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
            sq_hint = _kg_range_hint(sq_kg, 35, 45)
            pc_hint = _kg_range_hint(pc_kg, 70, 75)
            return (
                "优先练短时间内把力量发出来。",
                [
                    f"在充分休息后做熟悉的快速蹬伸练习，从轻负荷和清楚的起跳节奏开始：如轻负重快速蹲跳 4 组，每组 4 次（深蹲最大重量的 35% 至 45%{sq_hint}），每次追求最快离地速度。",
                    f"如会做爆发举重动作，可搭配膝上快速高翻 4 组，每组 3 次（高翻最大重量的 70% 至 75%{pc_hint}）；不会举重或无杠铃时，改用原地全力摸高跳 + 药球向上爆发抛。",
                    "组间休息保持 2 至 3 分钟，力量主项减量保持（如 3 组，每组 3 次不力竭），把神经精力留给瞬间发力。",
                ],
                [
                    "看开始发力是否果断，每次动作能否保持同样的速度和幅度。",
                    "发力指令强调“一瞬间炸出来”，而不是慢慢蓄力硬推；一旦起跳速度肉眼变慢就结束该组。",
                    "保持全程身体垂直向上发力，避免落地重心前冲或弯腰代偿。",
                ],
                [
                    goal,
                    "3 至 4 周后同姿势复测，确认瞬间发力加快的同时原有基础力量没有掉。",
                ],
            )

        height = f"本次双脚跳高 {cmj_h:g} 厘米。" if cmj_h is not None else ""
        time = f"本次从下蹲到离地用时 {ttt:g} 毫秒。" if ttt is not None else ""
        if n["cmj_protocol"] == "single":
            cmj_h, ttt, height, time = None, None, "", ""
        eur_val = d.get("eur")
        eur_reg_hi = get_tier_spec("eur", normalize_sex(n.get("sex")))["regular"][1]
        if focus == "jump_pair" and eur_val is not None and eur_val > eur_reg_hi:
            sq_pause_hint = _kg_range_hint(sq_kg, 70, 78)
            sj_now_txt = f"、停稳跳 {d['sj_h_cm']:g} 厘米" if d.get("sj_h_cm") is not None else ""
            cmj_now_txt = f"本次下蹲跳 {cmj_h:g} 厘米{sj_now_txt}。" if cmj_h is not None else ""
            return (
                "优先补强半蹲静止启动力量，缩小停稳跳与下蹲跳的落差。",
                [
                    "半蹲停稳直接起跳（4 组，每组 4 至 5 次，组休 2 分钟）：下蹲到固定角度完全静止稳住 2 秒，不往下沉借力，直接用最快速度垂直向上蹬起。",
                    f"底部停顿深蹲或箱式坐停蹲起（4 组，每组 4 次，单次最大重量的 70% 至 78%{sq_pause_hint}，底部停稳 2 秒再爆发推起），专门强化无借力状态下的瞬间启动推力。",
                    "所有停稳启动练习安排在训练课前半段精力充沛时完成，避免腿部疲劳后靠下沉借力代偿。",
                ],
                [
                    "从侧面盯住起跳前那一下：身体必须纹丝不动直接往上顶，一旦出现先往下沉再跳的习惯就提醒重来。",
                    "每次停稳的半蹲角度保持一致，宁可组数少、每次都用全力干脆蹬起。",
                    "起跳高度明显掉下来或底部憋不住变形时，当即结束本组。",
                ],
                [
                    cmj_now_txt + "同条件分别复测两种跳法，重点看停稳跳高度是否追上来，同时稳住下蹲跳高度。",
                    "3 至 4 周后用同一姿势复测，关注无借力静止起跳是否更有力、两种跳法的比例是否回到均衡区间。",
                ],
            )
        if focus == "jump_pair":
            target = (f"本次下蹲跳 {cmj_h:g} 厘米、停稳跳 {d['sj_h_cm']:g} 厘米。"
                      "同条件分别复测两种跳法，看下蹲跳是否提高，同时保持停稳跳的高度。")
        else:
            target = height + time + "同姿势复测。跳高相当时争取更快离地，起跳用时相当时比较跳高。"
        sq_hint = _kg_range_hint(sq_kg, 30, 40)
        return (
            "优先把已有力量转成连贯的起跳。" if focus == "conversion" else "优先改善从下蹲到蹬起的节奏。",
            [
                "从双脚原地下蹲跳开始（4 组，每组 5 次，组休 2 分钟），保持固定手臂姿势，体会快速下蹲到底立刻连续蹬地，不留停顿。",
                f"搭配轻负重快速蹲跳或箱上落地轻弹（深蹲最大重量的 30% 至 40%{sq_hint}，或自重快速连续摸高），把已有大力量练活；每周保留 1 至 2 次基础力量维持（3 组，每组 3 至 4 次不力竭）。",
                "所有跳跃与快速发力动作都安排在训练课前半段，避免大重量深蹲疲劳后再练起跳转换。",
            ],
            [
                "从侧面看蹲到底后是否有额外停顿。每次用相近的下蹲幅度，同时观察起跳用时和跳高。",
                "观察发力顺序是否连贯（髋、膝、踝顺畅展体），避免只用腰甩头或下蹲过深导致粘底。",
                "起跳高度连续两次下滑或动作明显变慢时，当即结束本组。",
            ],
            [
                target,
                "3 至 4 周后用同一姿势复测，关注下蹲到底到离地的转换是否更干脆，跳高是否同步提升。",
            ],
        )

    if key == "balanced":
        sq_hint = _kg_range_hint(sq_kg, 80, 85)
        dl_hint = _kg_range_hint(dl_kg, 80, 82)
        if tier_mode == "elite":
            practices = [
                f"三项均已达精英高水平组标准：保持当前主项配比，采用“高质低量”波浪节奏维持峰值——基础力量每周 1 至 2 次（如深蹲/硬拉 3 至 4 组，每组 3 至 5 次，80% 至 85%{sq_hint}，留 1 至 2 次余力不力竭）。",
                "每周安排 2 次高质量快速弹跳维持（如 30 厘米低箱快弹或连续低栏快跳，单次课总有效触地控制在 25 至 35 次以内），安排在热身后精力最充沛时段。",
                "每周固定保留 1 次单腿对称保底（如保加利亚分腿蹲或单脚落地稳停 3 组，每侧 5 至 6 次，两侧同重同数），防止高强度周期后隐性偏载回潮。",
                "赛前或大负荷周主动下调 20% 至 30% 总组数、保持动作速度和重量质量，确保带着最佳神经状态上场。",
            ]
            cues = [
                "关注重复动作的质量和运动员反馈，先确认表现能稳定重复。",
                "重点盯防隐性疲劳：若同重量蹲起变慢、跳高回落或落地声音变闷，宁可减组保质，不硬堆量。",
                "留意单脚动作和落地时的左右对称，防止强侧悄悄接管负荷。",
            ]
            retests = [
                "每 2 至 4 周在相同热身、鞋具和动作要求下复测一次，建立个人基线波动区间。",
                "重点盯住三项核心锚点：跳高与起跳效率稳定在高位、左右出力差持续守住安全线内、触地时间不拖长。",
            ]
        else:
            practices = [
                f"三项均已达普通训练组标准：维持本阶段训练节奏的同时，可以开始稳步向更高一档进阶——每周 2 次基础力量巩固（深蹲或硬拉 4 组，每组 4 至 5 次，80% 至 83%{sq_hint or dl_hint}，组休 3 分钟）。",
                "每次力量主课前安排 15 分钟高质量爆发与弹性模块（如 20 至 30 厘米低箱快弹 3 至 4 组，每组 4 至 5 次 + 轻负重快速蹲跳），把底盘力量持续转成更快的离地速度。",
                "每周保留 1 至 2 次单腿对称控制练习（分腿蹲 + 单脚落地稳停，每侧 6 次，两侧同重同数），守住左右均衡优势不滑坡。",
                "如需冲击更高标准，可在上方切换至“精英高水平组”查看下一阶段的拔高重点和具体缺口。",
            ]
            cues = [
                "关注重复动作的质量和运动员反馈，先确认表现能稳定重复。",
                "加重量或加跳箱高度时每次只调一项变量，动作速度明显变慢或触地变粘时立即收住。",
                "记录每周睡眠、主观疲劳与下肢酸胀情况，保证高质量恢复后再进下一周期。",
            ]
            retests = [
                "每 2 至 4 周用相同动作、手臂姿势和热身流程复测一次，跟踪纵向进步趋势。",
                "复测时核对跳高、基础力量重量与左右差是否同步稳步提升，确认具备冲击精英档的条件。",
            ]
        if supplement and supplement not in retests:
            retests.append(supplement)
        return ("维持本阶段训练安排，并稳步巩固进阶。", practices, cues, retests)

    # partial (incomplete test data)
    return (
        "先核对现有记录，并补齐关键测试以解锁完整判断。",
        [
            "今日可先按“低风险通用打底课”执行：热身激活后做双脚与单腿基础力量控制（如高脚杯蹲或分腿蹲 3 组，每侧 6 至 8 次）+ 低幅可控弹性跳 3 组，每组 5 次，避免在未排查左右差和落地控制前盲目上大重量或高箱跌落。",
            "下一次热身后，优先按右侧补测建议用相同的动作要求记录有效试次，补齐后系统将自动解锁三项完整短板排查与专属周课表。",
        ],
        [
            "核对单位、测试设备和运动员编号，确保导入数据与实测动作一一对应。",
            "补测时固定热身流程、叉腰姿势与鞋具，连续记录 2 至 3 次有效试次取稳定发挥。",
            "观察落地是否平稳、左右发力是否对称，如有单侧不适先暂停高冲击测试。",
        ],
        [
            supplement,
            "补齐关键项目后重新查看本页，即可看到完整的三维度分析、优先级排序与每周课表。",
        ],
    )


def build_dimension_advice(key, dim, d, n, tier_mode="regular", review="none"):
    """Build tailored per-dimension coaching advice so clicking ANY of the 3 cards gives rich guidance."""
    tier_name = "精英高水平组" if tier_mode == "elite" else "普通训练组"
    sq_kg = n.get("sq_1rm")
    dl_kg = n.get("dl_1rm")
    pc_kg = n.get("pc_1rm") or n.get("floor_clean_kg")
    measurable = bool(dim and dim.get("measurable"))
    is_short = bool(dim and dim.get("is_shortcoming"))

    # 1. Safety-stop / review mode: safe screening & low-load substitution for each dimension
    if review == "stop":
        if key == "asymmetry":
            flagged = [b for b in (dim.get("visual", {}).get("bars") or []) if b.get("status") != "ok"] if dim else []
            side_hint = f"（当前重点留意「{flagged[0]['weaker_side']}」）" if flagged else ""
            return {
                "mode": "stop",
                "mode_tag": "待复核 · 低负荷排查与对称替代",
                "headline": f"暂缓高冲击单脚跳跃与负重变向，先在低负荷下核对左右受力是否稳定{side_hint}。",
                "drills": [
                    "低负荷排查：热身 8 分钟后，在原测试条件下重测双脚下蹲跳 2 至 3 次，确认左右差是真实偏载还是偶发站位偏差。",
                    "安全替代练习：双脚均匀承重慢速半蹲（3 组，每组 8 次，下放 3 秒）+ 弹力带侧步走与单腿臀桥激活（各 2 组，每侧 10 次）。",
                    "可控落地重建：15 厘米低高度双脚轻落定格 2 秒（3 组，每组 4 次），不求高度、只求双脚同时平稳着地。",
                ],
                "cues": [
                    "正面录像核对双膝是否内扣、重心是否偏向单侧，并询问双膝、脚踝或髋部是否有隐痛。",
                    "若重测后左右差依然明显超线或落地晃动，继续低冲击调整 48 至 72 小时再测。",
                ],
                "next_step": "复核门槛：同条件复测左右出力差回到安全线内、落地站稳用时回到 1300 毫秒以内且全程无痛，再按原负荷 70% 至 80% 试探恢复。",
            }
        if key == "strength":
            light_hint = _kg_range_hint(sq_kg, 60, 70)
            return {
                "mode": "stop",
                "mode_tag": "待复核 · 减载保技术替代",
                "headline": "暂停最大重量蹲拉与力竭组，改用轻中负荷动作控制维持神经募集，避免疲劳叠加。",
                "drills": [
                    f"安全替代主练：改为 60% 至 70% 轻中负荷技术深蹲或箱式控速蹲{light_hint}（3 组，每组 5 次，下放 3 秒、轻松推起），无杠铃时改做靠墙静蹲 3 组，每组 30 秒。",
                    "辅助稳定练习：核心死虫/侧桥支撑 + 徒手臀桥与髋关节灵活性放松（共 15 分钟），保持下肢发力感而不增加关节负担。",
                ],
                "cues": [
                    "重点排查本次异常是否由近期大力量累积疲劳引起，观察蹲起速度是否明显发沉。",
                    "任何负重动作若出现腰膝发紧或单侧避重，立即卸重改为徒手活动度放松。",
                ],
                "next_step": "复核门槛：待触发复核的起跳或落地项目重测回到正常区间后，先用原计划 75% 至 80% 负荷过渡 1 堂课，再恢复常规重量。",
            }
        return {
            "mode": "stop",
            "mode_tag": "待复核 · 暂停跳箱与低冲击激活",
            "headline": "今天暂停跳箱跌落、高强度连续弹跳和最大爆发摸高，先用低冲击脚踝激活排查状态。",
            "drills": [
                "状态核对：热身结束后做 2 至 3 次原地下蹲跳同条件复测，对比起跳效率和落地站稳时间是否恢复正常。",
                "安全替代练习：原地低幅轻快脚踝垫步（2 组，每组 10 次）+ 扶墙慢速提踵（3 组，每组 12 次），保持跟腱弹性但不加高冲击。",
                "若伴随落地站稳偏慢，补做单脚闭眼/睁眼原地平衡站立（每侧 3 组，每次 20 秒），强化踝关节本体感觉。",
            ],
            "cues": [
                "确认当天睡眠、场地鞋具和测力台归零无误，留意脚踝、跟腱与膝前是否有酸痛或僵硬。",
                "小幅垫步时落地声音必须轻快，一旦出现脚跟沉重砸地或发软立即停练。",
            ],
            "next_step": ("静蹲跳均存在明显预下沉，暂不评估弹性利用率，建议指导运动员蹲稳停顿 2 秒后直接发力重测；" if (d.get("eur") is None and n.get("sj_qc_status") == "all_pre_dip") else "") + "复核门槛：同条件复测落地站稳回到 1300 毫秒以内且起跳效率回升至个人基线附近，下一课先从低幅原地跳开始恢复。",
        }

    # 2. Missing / unmeasured / ungraded-missing-sex dimension: how to test + safe baseline drills
    if dim and dim.get("ungraded_missing_sex"):
        sj_st_ug = n.get("sj_qc_status") or ""
        sj_prefix = (
            "静蹲跳均存在明显预下沉，暂不评估弹性利用率，建议指导运动员蹲稳停顿 2 秒后直接发力重测；"
            if (key == "elasticity" and d.get("eur") is None and sj_st_ug == "all_pre_dip")
            else (
                "静蹲跳起跳前静止停顿不足 0.8 秒最低要求，建议指导运动员蹲稳停顿满 2 秒后直接发力重测；"
                if (key == "elasticity" and d.get("eur") is None and sj_st_ug == "insufficient_quiet")
                else ""
            )
        )
        return {
            "mode": "ungraded",
            "mode_tag": "未分级 · 需补充性别资料",
            "headline": "已保留本次实测成绩；当前缺少性别资料，暂不套用男女分档参考线。",
            "drills": [
                "先在运动员档案或复测表单中补充性别资料，确认后系统可按对应参考线重新计算分档。",
                "补充资料前可参考本人同动作历史变化、双侧对称性和落地稳定表现安排低风险常规训练。",
            ],
            "cues": [
                "复测时保持与本次相同的热身、手臂姿势与测试要求，确保本人纵向成绩可直接对比。",
            ],
            "next_step": sj_prefix + "补充并确认性别资料后，重新打开本场记录即可按对应分档参考查看。",
        }
    if not measurable:
        if key == "asymmetry":
            return {
                "mode": "missing",
                "mode_tag": "暂缺数据 · 补测与打底方案",
                "headline": "本次暂缺左右腿对比记录，建议先补测单脚跳或双板下蹲跳，同时用日常对称练习打底。",
                "drills": [
                    "优先补测：记录左右脚各自的单脚下蹲跳高度（每侧有效试次 2 至 3 次），或用双板测力台记录双脚下蹲刹住与蹬地的左右出力差。",
                    "日常打底：保加利亚分腿蹲或弓箭步蹲（3 组，每侧 6 至 8 次，两侧同重同数）+ 单脚站稳控制（每侧 3 组，每次 20 秒）。",
                ],
                "cues": [
                    "测试左右单脚跳时保持相同的叉腰姿势和下蹲幅度，避免一侧借力摆臂。",
                    "分腿蹲从正面观察双膝轨迹和骨盆水平度，先记录主观感觉较弱的一侧。",
                ],
                "next_step": "补齐左右脚跳高或双板左右出力差后，系统将自动判定左右均衡度等级并定位偏弱侧。",
            }
        if key == "strength":
            return {
                "mode": "missing",
                "mode_tag": "暂缺数据 · 补测与打底方案",
                "headline": "本次暂缺绝对力量实测记录，补录近期深蹲、硬拉或全力上拉成绩即可判断是否需要优先补力。",
                "drills": [
                    "优先补测：补录近期同动作标准的深蹲或硬拉最大重量（公斤），或在测力台上完成 2 次固定杠铃 3 秒全力上拉。",
                    "日常打底：高脚杯深蹲或杠铃后深蹲（3 至 4 组，每组 6 次，保留 2 次余力）+ 罗马尼亚硬拉（3 组，每组 8 次），先稳住标准深度与核心刚性。",
                ],
                "cues": [
                    "力量测试前做好循序渐进热身，确保每次深蹲深度一致，不靠半蹲虚高重量。",
                    "记录准确的当日体重，系统会自动换算体重倍数与参考训练公斤数。",
                ],
                "next_step": "补录有效力量数据后，系统将自动评估底盘力量档位，并判断已有力量能否顺利转成跳高。",
            }
        sj_st = n.get("sj_qc_status") or ""
        miss_head = (
            "静蹲跳均存在明显预下沉，暂不评估弹性利用率，建议指导运动员蹲稳停顿 2 秒后直接发力重测。"
            if sj_st == "all_pre_dip"
            else (
                "静蹲跳起跳前静止停顿不足 0.8 秒最低要求，暂不评估弹性利用率，建议指导运动员蹲稳停顿满 2 秒后直接发力重测。"
                if sj_st == "insufficient_quiet"
                else "本次暂缺起跳速度或快速反弹记录，补记下蹲跳起跳用时或 30 厘米跳下反弹即可解锁完整分析。"
            )
        )
        return {
            "mode": "missing",
            "mode_tag": "暂缺数据 · 补测与打底方案",
            "headline": miss_head,
            "drills": [
                "优先补测：记录同一次双脚叉腰下蹲跳的跳高和从开始下蹲到离地的用时；有条件时加测 30 厘米跳箱反弹的触地时间与跳高。",
                "日常打底：热身末尾加入双脚原地下蹲跳（3 组，每组 4 次，充分休息）+ 轻快原地脚踝弹性垫步（3 组，每组 10 次）。",
            ],
            "cues": [
                "测试下蹲跳时双手始终叉腰，蹲到底立刻连贯向上发力，不要刻意在底部停顿。",
                "跳跃练习重质不重量，感觉弹不起来或声音变闷即停。",
            ],
            "next_step": "补记起跳用时或反弹测试后，系统将自动区分“跳得高”和“跳得快”，给出针对性弹性方案。",
        }

    # 3. Shortcoming dimension: directly reuse targeted action_for tailored to this exact dimension
    if is_short:
        emphasis, practices, cues, retests = action_for(key, dim, d, n, "", tier_mode=tier_mode)
        return {
            "mode": "shortcoming",
            "mode_tag": f"当前短板 · {dim.get('level_label', '专项补强')}",
            "headline": emphasis,
            "drills": practices,
            "cues": cues[:2],
            "next_step": " ".join(retests[:2]),
        }

    # 4. Balanced / on-target dimension: rich maintenance + next-tier progression advice!
    if key == "asymmetry":
        next_hint = (
            "当前已达普通组对称要求；如需冲刺精英组，需将各阶段左右差进一步收紧（下蹲刹住控制在 6% 以内、向上蹬地控制在 5% 以内）。"
            if tier_mode == "regular"
            else "已达精英高水平组对称标准，持续守住左右差红线与落地稳定时间即可。"
        )
        return {
            "mode": "maintain",
            "mode_tag": f"本项达标 · {tier_name}巩固与进阶",
            "headline": "左右腿发力与控制目前均衡，保持每周单腿保底训练即可防止隐性偏载回潮。",
            "drills": [
                "对称巩固：每周保留 1 至 2 次单腿力量（如保加利亚分腿蹲或单腿硬拉，3 组，每侧 6 次，两侧同重同数，组休 90 秒）。",
                "动态稳控进阶：单脚跨步跳落地稳停 2 秒（3 组，每侧 4 次）或低箱单脚可控落地，在大力量与高强度跳跃周期中守住左右平衡。",
                "若后续增加大重量深蹲或专项冲刺跑量，保持双腿与单腿动作 2 比 1 的搭配比例。",
            ],
            "cues": [
                "大负荷训练后半段重点观察是否出现强侧偷偷借力或落地偏移，一旦偏移即收住组数。",
                "单腿动作坚持“较弱侧定重量和次数”，不让优势侧越练越强拉大差距。",
            ],
            "next_step": next_hint + " 建议每 2 至 4 周同条件复测一次，确保左右差不随训练量上升而扩大。",
        }

    if key == "strength":
        sq_hint = _kg_range_hint(sq_kg, 80, 85)
        speed_hint = _kg_range_hint(sq_kg, 60, 70)
        next_hint = (
            "当前已达普通组底盘力量要求；可切换至“精英高水平组”查看下一档力量目标，并把重点逐步向“快速发力转化”倾斜。"
            if tier_mode == "regular"
            else "已达精英高水平组力量标准，无需盲目堆砌极限重量，重点保持高速度、高质量的力量输出。"
        )
        return {
            "mode": "maintain",
            "mode_tag": f"本项达标 · {tier_name}巩固与进阶",
            "headline": "下肢绝对力量基础已经过关，保持主项质量并向“快速发力转化”进阶即可。",
            "drills": [
                f"力量保持日（每周 1 次）：杠铃后深蹲或六角杠硬拉 3 至 4 组，每组 3 至 5 次（最大重量的 80% 至 85%{sq_hint}，组休 3 分钟，留 1 至 2 次余力不力竭）。",
                f"速度力量日（每周 1 次）：中轻负荷快速蹲起或箱式快蹲 4 组，每组 3 次（最大重量的 60% 至 70%{speed_hint}），要求向起推起全程用最快速度爆发。",
                "赛前或疲劳周减量不减质：总组数下调 30%，保留核心高质组维持神经兴奋度。",
            ],
            "cues": [
                "保持每次蹲起幅度完整、推起果断，若同重量速度明显变慢说明疲劳累积，优先减组。",
                "力量训练后配合 2 至 3 组轻快原地跳激活，避免大力量练完腿发死。",
            ],
            "next_step": next_hint + " 每 3 至 4 周同标准复测深蹲/硬拉重量或全力上拉，确认力量与跳高同步稳步提升。",
        }

    # elasticity balanced
    pc_hint = _kg_range_hint(pc_kg, 70, 75)
    next_hint = (
        "当前已达普通组弹性与转化要求；可切换至“精英高水平组”挑战更短触地时间与更高反弹效率。"
        if tier_mode == "regular"
        else "已达精英高水平组弹性标准，严控跳跃总量、保持高神经清晰度是维持顶尖弹跳的关键。"
    )
    sj_st_bal = n.get("sj_qc_status") or ""
    if d.get("eur") is None and sj_st_bal == "all_pre_dip":
        next_hint = "静蹲跳均存在明显预下沉，暂不评估弹性利用率，建议指导运动员蹲稳停顿 2 秒后直接发力重测。"
    elif d.get("eur") is None and sj_st_bal == "insufficient_quiet":
        next_hint = "静蹲跳起跳前静止停顿不足 0.8 秒最低要求，暂不评估弹性利用率，建议指导运动员蹲稳停顿满 2 秒后直接发力重测。"
    return {
        "mode": "maintain",
        "mode_tag": f"本项达标 · {tier_name}巩固与进阶",
        "headline": "已测起跳节奏与快速反弹表现达标，通过“低量高质”的快速弹跳维持脚踝弹簧敏锐度。" if (d.get("eur") is None and sj_st_bal in ("all_pre_dip", "insufficient_quiet")) else "力量转化与快速反弹表现达标，通过“低量高质”的快速弹跳维持脚踝弹簧敏锐度。",
        "drills": [
            "高质量弹跳维持（每周 1 至 2 次）：30 厘米跳箱快速反弹跳 3 至 4 组，每组 4 至 5 次（触地干脆、跳高不掉，组休 2 分钟），安排在热身后体力最充沛时段。",
            f"爆发衔接进阶：连续低栏快跳 3 组，每组 5 至 6 次，或膝上快速高翻 3 组，每组 3 次（70% 至 75%{pc_hint}），保持全身快速蹬伸协同。",
            "单次课高冲击总触地控制在 25 至 40 次以内，与大力量课错开或放在大力量之前完成。",
        ],
        "cues": [
            "每次起跳和反弹只追求清脆、干脆和最高质量，跳低或触地变闷立即停组，绝不为了凑数硬跳。",
            "关注连续训练后小腿与跟腱反应，晨起若感觉跟腱明显发僵，当天减半跳跃量。",
        ],
        "next_step": next_hint + " 每 2 至 4 周同条件复测下蹲跳起跳用时与 30 厘米反弹表现，确认速度与高度同步保持。",
    }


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


def guide(diag, mods, ranked, choices, tier_mode="regular"):
    d, n = diag["derived"], diag["normalized_input"]
    missing = [k for k, dim in mods.items() if not dim["measurable"]]
    ungraded_sex = any(bool(dim.get("ungraded_missing_sex")) for dim in mods.values())
    count = len(mods) - len(missing)
    supplement = next_test(d, n, missing, ungraded_sex=ungraded_sex)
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
        action, practice, cue, goal = action_for(key, mods.get(key), d, n, supplement, tier_mode=tier_mode)
        focus_titles.append(action.rstrip("。"))
        evidence = list(choice["why_lines"])
        if cid in ("partial", "balanced"):
            evidence = recorded_results(d, n, mods)
        training = _as_list(practice)
        cues = _as_list(cue)
        retest = _as_list(goal)
        if cid == "combo":
            second = ranked[1]
            _, next_practice, next_cue, next_goal = action_for(second["key"], second, d, n, supplement, tier_mode=tier_mode)
            action += f"兼顾{second['title']}，沿用同一份训练总量。"
            training = _dedupe(training[:2] + _as_list(next_practice)[:2])
            cues = _dedupe(cues[:2] + _as_list(next_cue)[:2])
            retest = _dedupe(retest[:1] + _as_list(next_goal)[:1] + ["两项兼顾时总量不叠加，主攻项占七成精力，副补项占三成精力。"])
        elif choice["recommended"] and len(ranked) > 1:
            evidence.append(f"本档先处理{ranked[0]['title']}，并跟踪{ranked[1]['title']}。")
        if red or caution:
            evidence = _dedupe(review_details(diag, red) + evidence)
            cues.insert(0, "确认队员当天睡眠、近期负荷、设备归零和测试动作与上次一致。")
        if red:
            action = "今天先暂停高冲击和大负荷练习，先完成同条件复核，期间按低负荷安全替代方案执行。"
            training = [
                "先做同条件复核：充分热身 8 至 10 分钟后，按原姿势重测触发提醒的项目 2 至 3 次，确认是偶发动作失误、器材偏差还是真实疲劳。",
                "今日安全替代课（20 至 30 分钟）：暂停跳箱跌落、最大重量深蹲和全力连续弹跳；改做核心稳定、髋膝踝关节活动度、靠墙静蹲或慢速控速分腿蹲（3 组，每组 8 次）与弹力带臀部激活。",
                "分级恢复门槛：若同条件复测回到安全线内且全程无痛，下一堂课按原计划 70% 至 80% 负荷试探恢复；若复测依然超线，继续低冲击调整 48 至 72 小时再测。",
                "现场安全底线：任何动作一旦出现关节刺痛、落地打软腿或单侧明显避重，立即终止当天测试与训练。",
            ]
            red_cues = [
                "确认队员当天睡眠、近期大运动量累积、鞋具场地和设备归零与上次一致。",
                "针对触发项做重点观察：落地站稳偏慢时看双膝是否内扣、躯干是否大幅晃动；左右差超线时正面录像看哪一侧提前卸力或避重。",
                "主动询问双膝、脚踝、跟腱及腰髋是否有隐痛、僵硬或发沉感，并记录在案。",
            ]
            cues = _dedupe(red_cues)
            red_retest = "用相同测试方式复核触发提醒的项目，确认回到安全区间后再由教练决定是否恢复原负荷。"
            if diag["gates"]["safety_mahalanobis"]["veto"] and (d.get("tts_30_ms") or 0) > 1300:
                red_retest = f"先复核落地站稳用时。记录能否从本次 {d['tts_30_ms']:g} 毫秒回到 1300 毫秒以内，保持箱高和落地要求一致。"
            extra_red = []
            if d.get("cmj_asym_ecc") is not None and abs(d["cmj_asym_ecc"]) > 15:
                extra_red.append(f"同步核对下蹲刹住左右出力差能否从本次 {abs(d['cmj_asym_ecc']):g}% 回到 15% 以内。")
            retest = _dedupe([red_retest] + extra_red + ["若本次有疼痛或不适，请先交由专业人员评估。"])
        elif caution:
            action = "今天先复测，暂缓加量。复核通过后，" + action
            training.insert(0, "先完成同条件复测（热身后 2 至 3 次有效试次）。确认状态平稳、无明显下滑后，再采用下面的训练方向；若状态偏沉则维持 70% 至 80% 负荷保质不加量。")
        if missing and not red and supplement not in retest:
            retest.append(supplement)
        choice["action"] = action
        choice["decision"] = decision_sections(evidence, _dedupe(training), _dedupe(cues), _dedupe(retest))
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

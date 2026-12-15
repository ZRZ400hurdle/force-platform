"""Reference tables and decisions. Keep population bands separate from monitoring."""
from __future__ import annotations

import math
from typing import Any

VERSION = "2026.12.15"
POSITIONS = {
    "basketball_guard": (0.60, 0.69, 0.80, 30, 35),
    "basketball_center": (0.55, 0.65, 0.75, 38, 40),
}
BASKETBALL = {*POSITIONS, "basketball_forward"}
# label, unit, P25/50/75 as printed, optional actual decision limits (rounded in source)
NBA = {
    "rsi_mod": ("mRSI · H / 起跳耗时", "m/s", (.52, .60, .69), (.52, .69)),
    "cmj_peak_power_w_kg": ("向心峰值功率", "W/kg", (56.1, 60.8, 66.4), (56, 66)),
    "cmj_edrfd_n_s_kg": ("离心减速 RFD", "N/s/kg", (80, 105, 137), (80, 137)),
    "cmj_ecc_peak_power_w_kg": ("离心峰值功率幅值", "W/kg", (17.4, 21.1, 25.3), (17, 25)),
    "cmj_asym_ecc": ("制动冲量不对称幅值", "%", (), (10, 15)),
    "cmj_depth_cm": ("下蹲深度幅值", "cm", (26.6, 30.4, 34.4), None),
    "cmj_h_ft_cm": ("腾空法跳高", "cm", (38.2, 42.8, 47), None),
    "cmj_con_impulse_ns": ("向心净冲量", "N·s", (254, 278, 312), None),
    "cmj_con_impulse_100ms_ns": ("向心前 100 ms 净冲量", "N·s", (136, 160, 186), None),
    "cmj_con_rpd_100ms_w_s_kg": ("向心前 100 ms 功率增长率", "W/s/kg", (308, 398, 493), None),
    "cmj_fv0_n_kg": ("零速力 FV0", "N/kg", (23, 25.3, 27.8), None),
    "cmj_stiffness_n_m": ("CMJ 下肢刚度", "N/m", (6094, 7713, 9352), None),
    "cmj_ecc_peak_velocity_m_s": ("离心峰值速度幅值", "m/s", (1.20, 1.35, 1.49), None),
    "cmj_ecc_duration_s": ("离心时长", "s", (.413, .454, .497), None),
    "cmj_landing_peak_n_kg": ("CMJ 落地峰值力", "N/kg", (41, 48, 57), None),
}
# TT / CADC L2, supplied photo p.208. Never qualify athletes by these values.
JUMP = {
    "sq_rel": ("深蹲", "BW", 2, 2.5),
    "imtp_rel": ("IMTP 总峰值力", "BW", 4.5, 6),
    "calf_iso_bw": ("坐姿等长提踵", "BW", 4, 5),
    "keiser_squat_w_kg": ("Keiser 深蹲", "W/kg", 45, 55),
    "keiser_calf_w_kg": ("Keiser 坐姿提踵", "W/kg", 12, 18),
    "floor_clean_rel": ("地面高翻", "BW", 1.4, 1.6),
    "pc_rel": ("膝上高翻", "BW", 1.3, 1.5),
    "straight10_rsi_jh": ("连续 10 次直腿跳 H/CT", "m/s", 2, 3.2),
    "dj45_rsi_jh": ("45 cm 跌落跳 H/CT", "m/s", 2.3, 3),
}
FIELDS = {
    **{k: f"{v[0]} ({v[1]})" for k, v in NBA.items() if k not in ("rsi_mod", "cmj_asym_ecc")},
    "cmj_epf_bw": "离心峰值力 EPF (BW)",
    "cmj_ecc_mean_force_n": "离心平均力 (N)",
    "cmj_braking_net_ns": "制动净冲量 (N·s)",
    "cmj_p1_ns": "前半程 P1 (N·s)", "cmj_p2_ns": "后半程 P2 (N·s)",
    "quartile_p1_median_ns": "同档 P1 中位数 (N·s)", "quartile_p2_median_ns": "同档 P2 中位数 (N·s)",
    "baseline_rsi_mod": "个人基线 mRSI (m/s)", "baseline_asym_pct": "个人基线制动不对称 (%)",
    "floor_clean_kg": "地面高翻 (kg)", "calf_iso_bw": "坐姿等长提踵 (BW)",
    "keiser_squat_w_kg": "Keiser 深蹲 (W/kg)", "keiser_calf_w_kg": "Keiser 坐姿提踵 (W/kg)",
    "straight10_rsi_jh": "十次直腿跳 H/CT (m/s)", "dj45_rsi_jh": "45 cm DJ H/CT (m/s)",
    "straight10_rsi_ft": "直膝连续跳 FT/CT", "straight10_stiffness_n_m": "主动刚度 (N/m)",
    "imtp_start_n": "IMTP 发力起点总力 (N)", "imtp_f50_n": "IMTP 50 ms 总力 (N)",
    "imtp_f150_n": "IMTP 150 ms 总力 (N)", "imtp_f200_n": "IMTP 200 ms 总力 (N)",
    "imtp_rfd_100": "IMTP 0–100 ms RFD (N/s)", "imtp_f100_n": "IMTP 100 ms 力 (N)",
    "imtp_f250_n": "IMTP 250 ms 力 (N)", "sj_rfd": "SJ 峰值 RFD (N/s)",
    "run_vertical_pf_bw": "跑姿等长蹬伸 (BW)", "run_vertical_rfd50": "跑姿蹬伸 50 ms RFD (N/s)",
    "run_horizontal_pf_bw": "跑姿等长伸髋 (BW)",
}
EXTRA = set(FIELDS) - {"dj45_rsi_jh", "imtp_f100_n", "imtp_f250_n", "sj_rfd"}


def extra_inputs(raw, pick):
    values = {k: pick(k) for k in EXTRA}
    for key in ("cmj_depth_cm", "cmj_ecc_peak_velocity_m_s", "cmj_ecc_peak_power_w_kg"):
        if values[key] is not None:
            values[key] = abs(values[key])
    values["cmj_h_imp_cm"] = pick("cmj_h_imp_cm")
    values["cmj_fv0_n"] = pick("cmj_fv0_n")
    values["cmj_braking_net_ns"] = pick("cmj_braking_net_ns", "braking_impulse_ns")
    values["cmj_con_impulse_ns"] = pick("cmj_con_impulse_ns", "propulsive_impulse_ns")
    values["cmj_protocol"] = str(raw.get("cmj_protocol") or "akimbo")
    values["cmj_height_method"] = str(raw.get("cmj_height_method") or "unspecified")
    values["baseline_session"] = str(raw.get("baseline_session", "")).lower() in ("1", "true", "yes")
    values["reported_rsi_mod"] = pick("reported_rsi_mod", "cmj_rsi_mod", "rsi_mod")
    return values


def mrsi(n):
    h, t = n.get("cmj_h_ft_cm"), n.get("cmj_ttt_s")
    if h is not None and t:
        return round(h / 100 / t, 10)
    if n.get("reported_rsi_mod") is not None:
        return n["reported_rsi_mod"]
    return round(n["cmj_h_m"] / t, 10) if n.get("cmj_h_m") and t else None


def validate(norm):
    errors = []
    for k in ("baseline_rsi_mod", "reported_rsi_mod", "cmj_h_m", "cmj_h_ft_cm", "cmj_ttt_s",
              "cmj_epf_bw", "cmj_peak_power_w_kg", "dj45_ct_s", "sj_h_m", "imtp_pf_n",
              "straight10_rsi_ft", "straight10_stiffness_n_m", "dj45_rsi_jh", "dj45_rsi_ft", "dj30_rsi_ft"):
        if norm.get(k) is not None and norm[k] <= 0:
            errors.append({"code": "GATE_NONPOSITIVE", "field": k, "message": f"{k} 必须为正数"})
    for k in ("cmj_asym_ecc", "cmj_asym_con", "baseline_asym_pct"):
        if norm.get(k) is not None and abs(norm[k]) > 100:
            errors.append({"code": "GATE_ASYM", "field": k, "message": "侧差请按百分数输入，幅值不超过 100。"})
    if norm.get("cmj_height_method") not in ("ft", "impulse", "unspecified"):
        errors.append({"code": "GATE_METHOD", "field": "cmj_height_method", "message": "请选择 ft、impulse 或 unspecified。"})
    for key in ("dj30", "dj45"):
        ct, ft, h = (norm.get(f"{key}_{suffix}") for suffix in ("ct_s", "ft_s", "h_m"))
        for suffix, value in (("rsi_ft", ft), ("rsi_jh", h)):
            reported = norm.get(f"{key}_{suffix}")
            if ct and value and reported and not math.isclose(value / ct, reported, rel_tol=.02, abs_tol=.01):
                errors.append({"code": "GATE_RSI_CONFLICT", "field": f"{key}_{suffix}",
                               "message": f"{key} 的 {suffix} 与已报高度或腾空时间、触地时间不一致，请检查口径。"})
    if norm.get("baseline_session") and mrsi(norm) is None:
        errors.append({"code": "GATE_BASELINE", "field": "baseline_session", "message": "基线场次需要有效 mRSI。"})
    return errors


def apply_readiness(f, result, safety, bayes, quality):
    m = f["monitoring"]
    red = not quality["passed"] or safety["veto"] or f["today"] == "WHITE"
    alerts = []
    if m["baseline"] is None:
        red |= bayes["triggered"]
    else:
        result.update(volume_coeff=.85 if m["flag"] == "YELLOW" else 1., intensity_coeff=1.)
        result.update(light="AMBER" if safety["warning"] or not safety["complete"] else "GREEN")
        result["coach_redlines"] = ["按个人基线跟踪", "保持测试协议一致", "结合主观状态复核"]
    if not quality["passed"]:
        alerts.append("数据校验未通过，暂停出课表")
    if safety["veto"]:
        alerts.append("暂停高冲击，复核侧差和落地")
    if m["flag"] in ("REVIEW", "YELLOW", "ORANGE", "RED"):
        alerts.append(m["note"])
    if f["screen"] == "复核":
        alerts.append("制动侧差在 10%–15%，复测并跟踪")
    if m["asym_alert"]:
        alerts.append("制动侧差较基线增加超过5个百分点")
    if f["today"] in ("WHITE", "PURPLE", "PENDING"):
        alerts.append(f"CMJ {f['today_label']} · " + ("补测后再分组" if f["today"] == "PENDING" else f["actions"][0]))
    if red:
        if safety["veto"] or f["today"] == "WHITE" or not quality["passed"]:
            result.update(volume_coeff=0., intensity_coeff=0.)
        result.update(light="RED", light_label="红灯 · 暂缓高负荷")
    elif not safety["complete"] or alerts or f["screen"] == "复核" or result["light"] == "AMBER":
        result.update(light="AMBER", light_label="黄灯 · 需要复核")
    else:
        result.update(light="GREEN", light_label="绿灯 · 已测项未触发限制")
    if not safety["complete"] and not red:
        alerts.append("四维记录未齐，不作联合判读")
    if red:
        alerts += ["今日先做同协议复测", "教练复核后再调整负荷"]
    result["coach_redlines"] = (alerts + result["coach_redlines"])[:3]


def extend_metrics(d, n):
    d.update({k: n[k] for k in EXTRA | {"cmj_h_imp_cm", "cmj_fv0_n", "imtp_f100_n", "imtp_f250_n", "sj_rfd"}})
    mass = n["bw_kg"]
    if n["floor_clean_kg"]:
        d["floor_clean_rel"] = n["floor_clean_kg"] / mass
    if d["imtp_f100_n"] is not None and d["imtp_rfd_100"] is None:
        start = n["imtp_start_n"] if n["imtp_start_n"] is not None else n["bw_n"]
        d["imtp_rfd_100"] = (d["imtp_f100_n"] - start) / .1
    if n["cmj_fv0_n"] is not None:
        d["cmj_fv0_n_kg"] = n["cmj_fv0_n"] / mass
    elif n["cmj_fv0_n_kg"] is not None:
        d["cmj_fv0_n"] = n["cmj_fv0_n_kg"] * mass
    p1, p2 = n["cmj_p1_ns"], n["cmj_p2_ns"]
    if p1 is not None and p2 is not None and d["cmj_con_impulse_ns"] is None:
        d["cmj_con_impulse_ns"] = round(p1 + p2, 8)
    d["cmj_p1_p2"] = p1 / p2 if p1 is not None and p2 else None


def _row(key, name, unit, value, ref, label, source):
    return dict(key=key, label=name, unit=unit, value=value, reference=ref,
                result=label if value is not None else "未测", source=source)


def _bounds(x, lo, hi):
    return "未测" if x is None else "偏低" if x < lo else "偏高" if x > hi else "区间内"


def _rsi(x):
    if x is None:
        return "未测"
    return ("低" if x < 1.5 else "中等" if x < 2 else "良好" if x < 2.5
            else "很高" if x <= 3 else "最高档")


def reference_rows(d, pos, eligible):
    rows = []
    for key, label, lo, hi in (("dsi", "动态力量指数 DSI", .6, .8), ("eur", "离心利用率 EUR", 1.1, 1.3)):
        x = d[key]
        rows.append(_row(key, label, "", x, f"{lo}–{hi}", "仅代理估算" if key == "dsi" and d["imtp_is_proxy"]
                         else _bounds(x, lo, hi), "图 2"))
    for key, label in (("dj30_rsi_ft", "30 cm DJ"), ("dj45_rsi_ft", "45 cm DJ"), ("rsi_10_5", "十连跳 10/5")):
        rows.append(_row(key, label + " FT/CT", "", d[key], "1.5 / 2 / 2.5 / >3", _rsi(d[key]), "图 2"))
    for key, label, unit, low, start, end, high in (
        ("straight10_rsi_ft", "直膝连续跳 FT/CT", "", 2.1, 2.2, 2.9, 2.9),
        ("straight10_stiffness_n_m", "直膝跳主动刚度", "N/m", 25000, 25000, 55000, 55250),
    ):
        x = d.get(key)
        band = "原图未分档"
        if x is not None:
            band = "差" if x < low else "一般" if start <= x <= end else "好" if x > high else band
        rows.append(_row(key, label, unit, x, f"<{low} / {start}–{end} / >{high}", band, "图 2"))
    for key, (label, unit, lo, hi) in JUMP.items():
        x = d.get(key)
        if key == "imtp_rel" and d["imtp_is_proxy"]:
            x = None
        rows.append(_row(key, label, unit, x, f"{lo}–{hi}", _bounds(x, lo, hi), "图 1 · 助跑跳样本"))
    # Sports 9(1):4, tables 3-4. Mixed collegiate athletes, first trial, not a target.
    for key, name, unit, sample in (
        ("imtp_f50_n", "IMTP 50 ms 总力", "N", "983.9 ± 374.4"),
        ("imtp_f100_n", "IMTP 100 ms 总力", "N", "1243.0 ± 539.9"),
        ("imtp_f150_n", "IMTP 150 ms 总力", "N", "1524.3 ± 678.9"),
        ("imtp_f200_n", "IMTP 200 ms 总力", "N", "1793.6 ± 775.0"),
        ("imtp_pf_n", "IMTP 总峰值力", "N", "2790.2 ± 984.6"),
        ("imtp_rfd_100", "IMTP 0–100 ms RFD", "N/s", "3586.3 ± 3140.1"),
    ):
        value = None if key == "imtp_pf_n" and d["imtp_is_proxy"] else d.get(key)
        rows.append(_row(key, name, unit, value, sample, "均值 ± SD", "Sports 2021 · 112 人"))
    for key, label, unit, distance in (
        ("imtp_rfd_100", "IMTP 0–100 ms RFD", "N/s", "0–20"),
        ("sj_h_cm", "静蹲跳高", "cm", "0–5"),
        ("sj_rfd", "SJ 峰值 RFD", "N/s", "0–5"),
        ("cmj_h_cm", "CMJ 跳高", "cm", "5–20"),
        ("run_vertical_pf_bw", "跑姿等长蹬伸", "BW", "20–60"),
        ("run_vertical_rfd50", "跑姿蹬伸 0–50 ms RFD", "N/s", "20–60"),
        ("run_horizontal_pf_bw", "跑姿等长伸髋", "BW", "40–80"),
    ):
        rows.append(_row(key, label, unit, d.get(key), f"关注 {distance} m", "纵向跟踪", "图 2 · 速度"))
    if not eligible:
        for key, (label, unit, _, _) in NBA.items():
            if d.get(key) is not None:
                rows.append(_row(key, label, unit, d[key], "同协议个人基线", "纵向跟踪", "个人"))
        return rows
    for key, (label, unit, q, cut) in NBA.items():
        x = d[key]
        ref = " / ".join(map(str, q))
        band = "未测"
        if key == "cmj_asym_ecc":
            x = abs(x) if x is not None else None
            ref = "<10 / 10–15 / >15"
            if x is not None:
                band = "通过" if x < 10 else "复核" if x <= 15 else "限制"
        elif cut:
            ref += f" · 分界 {cut[0]} / {cut[1]}"
            if x is not None:
                band = "白" if x < cut[0] else "紫" if x < cut[1] else "金"
        elif key == "cmj_depth_cm" and x is not None:
            band = "浅" if x <= q[0] else "中间段" if x <= q[2] else "偏深"
            if pos in POSITIONS and x > POSITIONS[pos][4]:
                band = "深度警示"
        elif x is not None:
            band = "<P25" if x < q[0] else "P25–P50" if x < q[1] else "P50–P75" if x < q[2] else "≥P75"
        rows.append(_row(key, label, unit, x, ref, band, "图 3–6 · 篮球"))
    contexts = [("cmj_ttt_ms", "起跳耗时", "ms", 550, 650)]
    if pos == "basketball_forward":
        contexts.append(("cmj_braking_net_ns", "制动净冲量", "N·s", 143, None))
    if pos != "basketball_center":
        contexts.append(("cmj_ecc_mean_force_n", "离心平均力", "N", 800, 1000))
    if pos in POSITIONS:
        contexts.append(("cmj_fv0_n", "零速力", "N", *( (1900, 2200) if pos == "basketball_guard" else (2200, 2600))))
    for key, label, unit, lo, hi in contexts:
        x = d.get(key)
        rows.append(_row(key, label, unit, x, f"{lo}–{hi}" if hi else f"≥{lo}",
                         _bounds(x, lo, hi) if hi else "达到" if (x or 0) >= lo else "偏低", "图 6 · 辅助"))
    return rows


# A 100 ms impulse is not a substitute for the first half of the concentric phase.
PHASE_ACTIONS = {
    "前段偏低": ("保留总量，加入停顿蹲或 IMTP。", "优先练启动发力，减少末段增强式。", "采用等长拉和静态支撑，暂停增强式。"),
    "后段偏低": ("强调轻负荷跳蹲的末段伸展。", "减少大重量占比，练轻负荷快速伸展。", "只练无冲击的自重伸展，暂停反应跳。"),
    "均衡": ("逐步增加总刺激，维持前后段分配。", "关注总量和 mRSI 恢复。", "维持基础力量，不额外增加分段训练。"),
    "两段偏低": ("复查相对功率与总量。", "先提高相对力量，再考虑分段。", "先做基础负荷评估，必要时咨询专业人员。"),
}
GROUPS = {"GOLD": "金组", "PURPLE": "紫组", "WHITE": "白组", "PENDING": "待补测", "NA": "不适用"}


def phase_profile(d, n, eligible):
    total = d["cmj_con_impulse_ns"]
    p1, p2 = d["cmj_p1_ns"], d["cmj_p2_ns"]
    a, b = n["quartile_p1_median_ns"], n["quartile_p2_median_ns"]
    result = dict(quartile=None, quadrant=None, p1=p1, p2=p2, total=total, ratio=d["cmj_p1_p2"],
                  p1_median=a, p2_median=b, note="待补向心净冲量")
    if not eligible:
        result["note"] = "不套用篮球分档"
    elif total is not None:
        if not 180 <= total <= 392:
            result["note"] = "超出图 7 样本范围，不外推"
            return result
        result["quartile"] = "Q" + str(1 + sum(total >= v for v in (248, 274, 295)))
        result["note"] = "需实测 P1、P2 和当前档队内中位数"
        if None not in (a, b, p1, p2):
            if not math.isclose(p1 + p2, total, abs_tol=0.2):
                result["note"] = "P1 + P2 与总净冲量不符，请核对单位与阶段"
            else:
                result["quadrant"] = (("均衡", "后段偏低"), ("前段偏低", "两段偏低"))[p1 < a][p2 < b]
                result["note"] = f"本档中位数 {a:g} / {b:g} N·s"
    return result


def _monitor(n, d, history):
    # One row = one testing occasion. A new marked baseline resets the sequence.
    prior = [s for s in history if s.get("cmj_protocol", "akimbo") == n["cmj_protocol"]
             and s.get("cmj_height_method", "unspecified") == n["cmj_height_method"]
             and s.get("rsi_mod") is not None]
    marked = next((s for s in reversed(prior) if s.get("baseline_session")), {})
    base = n["baseline_rsi_mod"] or marked.get("rsi_mod")
    asym0 = n["baseline_asym_pct"]
    if asym0 is None:
        asym0 = marked.get("cmj_asym_ecc")
    x, asym = d["rsi_mod"], d["cmj_asym_ecc"]
    last = prior[-1]["rsi_mod"] if prior else None
    if n["baseline_session"]:
        base, asym0, last = x, asym, None

    def drop(value, ref):
        return round(100 * (1 - value / ref), 8) if ref and value is not None else None

    change, previous, acute = drop(x, base), drop(last, base), drop(x, last)
    delta = round(abs(asym) - abs(asym0), 6) if None not in (asym, asym0) else None
    flag, note = "INSUFFICIENT", "待补个人基线或当次 mRSI"
    if change is not None:
        flag, note = "NORMAL", "按个人基线监测，维持同协议复测"
        if change > 15 or (acute is not None and acute > 10):
            flag, note = "RED", "当日按白组保护，暂停高冲击并安排当日专业评估"
        elif previous is not None and min(previous, change) > 10:
            flag, note = "ORANGE", "本微周期按紫组调整，安排状态复核"
        elif previous is not None and min(previous, change) > 5:
            flag, note = "YELLOW", "训练量下调 15%–20%，48 小时内复测"
    elif acute is not None and acute > 10:
        flag, note = "RED", "相邻场次急降超过 10%，当日白组保护并复核"
    return dict(flag=flag, note=note, baseline=base, last=last, drop_pct=change, last_drop_pct=previous,
                acute_drop_pct=acute, asym_change_pp=delta, asym_alert=delta is not None and delta > 5)


def evaluate(d: dict[str, Any], n: dict[str, Any], history: list[dict]) -> dict:
    pos = n["sport_position"]
    eligible = pos in BASKETBALL and n["cmj_protocol"] == "akimbo"
    phase = phase_profile(d, n, eligible)
    monitoring = _monitor(n, d, history)
    rows = reference_rows(d, pos, eligible)
    group, signal, trace, actions = "NA", None, [], []
    x, epf, pp = d["rsi_mod"], d["cmj_epf_bw"], d["cmj_peak_power_w_kg"]
    asym, depth = d["cmj_asym_ecc"], d["cmj_depth_cm"]
    screen = "缺测" if asym is None else "通过" if abs(asym) < 10 else "复核" if abs(asym) <= 15 else "限制"
    if eligible:
        trace.append(f"制动冲量不对称 · {screen}")
        if screen in ("限制", "复核"):
            actions.append("复核左右板零点和站位，同条件复测制动冲量，每周跟踪侧差。")
        if screen == "限制":
            group = "WHITE"
            trace.append("超过 15%，优先按调整白组，限制双侧高负荷并在 48 小时内专业复核")
        elif pos in POSITIONS:
            low, mid, high, _, _ = POSITIONS[pos]
            signal = ("未测" if x is None else "白组" if x < low else "紫组" if x < mid
                      else "有条件金组" if x <= high else "金组候选")
            trace.append(f"mRSI · {signal}（{low:g} / {mid:g} / >{high:g} m/s）")
            if x is not None and x < low:
                group = "WHITE"
            elif asym is None or x is None:
                group = "PENDING"
                trace.append("缺少制动冲量侧差或 mRSI，暂不确认分组")
            elif x < mid or (epf is not None and epf <= 2.5) or (pp is not None and pp < 68):
                group = "PURPLE"
                trace.append("未同时达到金组的 mRSI、EPF 与峰值功率要求")
            elif epf is None or pp is None:
                group = "PENDING"
                trace.append("金组需补测 EPF 和峰值功率")
            else:
                group = "GOLD"
                trace.append("离心峰值力 >2.5 BW 且向心峰值功率 ≥68 W/kg")
        else:
            trace.append("锋线仅提供全位置分位参考，原图未给锋线分组阈值")
        if pos in POSITIONS and depth is not None and depth > POSITIONS[pos][3]:
            actions.append(f"下蹲深度 >{POSITIONS[pos][3]} cm，尝试缩短下蹲幅度，对比同跳高下起跳耗时。")
        if pos == "basketball_guard" and x is not None and x < .55:
            actions.append("mRSI <0.55，复核离心到向心转换时间，先练可控的制动与转换。")
        if epf is not None and epf < 2:
            actions.append("EPF <2 BW，优先离心控制，可从分腿蹲等长停顿、慢速下放开始。")
        if pos == "basketball_guard" and pp is not None and pp < 50:
            actions.append("峰值功率 <50 W/kg，评估向心发力和速度，恢复后再进阶负荷。")
        if (d["cmj_fv0_n_kg"] is not None and d["cmj_fv0_n_kg"] < 23
                and d["cmj_ttt_ms"] is not None and d["cmj_ttt_ms"] > 700):
            actions.append("零速力偏低且起跳时间长，复核下蹲策略，评估踝部等长控制。")
        if d["cmj_edrfd_n_s_kg"] is not None and d["cmj_edrfd_n_s_kg"] < 80:
            actions.append("减速 RFD 低于 P25，对比离心时长和深度，练习可控减速。")
        if d["cmj_ecc_peak_power_w_kg"] is not None and d["cmj_ecc_peak_power_w_kg"] < 17:
            actions.append("离心峰值功率偏低，先核对下蹲速度，再安排渐进离心训练。")
    else:
        trace.append("该项目或动作协议不套用篮球分组")
    if not d["imtp_is_proxy"] and d["dsi"] is not None:
        if d["dsi"] < .6:
            actions.append("DSI 低于 0.60，复核向心峰值力，状态允许时优先发展快速力量。")
        elif d["dsi"] > .8:
            actions.append("DSI 高于 0.80，复核 IMTP 动作与相对最大力量，再安排力量周期。")
    if d["eur"] is not None:
        if d["eur"] < 1.10:
            actions.append("EUR 低于 1.10，对比 SJ 与 CMJ 绝对高度，评估快速转换和反应力量。")
        elif d["eur"] > 1.30:
            actions.append("EUR 高于 1.30，先检查 SJ 静止起动，再考虑停顿蹲等训练。")
    if monitoring["asym_alert"]:
        actions.insert(0, "制动不对称较个人基线增加超过 5 个百分点，复核站位、负荷与两侧输出。")
    today = group
    if eligible and monitoring["flag"] == "RED":
        today = "WHITE"
    elif eligible and monitoring["flag"] == "ORANGE" and group != "WHITE":
        today = "PURPLE"
    if not eligible and monitoring["flag"] in ("RED", "ORANGE", "YELLOW"):
        monitoring.update(flag="REVIEW", note="同协议 mRSI 有明显下降，建议复测。该项目无篮球分组。")
    if phase["quadrant"] and today in ("GOLD", "PURPLE", "WHITE"):
        actions.append(PHASE_ACTIONS[phase["quadrant"]][("GOLD", "PURPLE", "WHITE").index(today)])
    if today == "WHITE":
        actions.insert(0, "暂缓高速、高冲击及双侧大负荷，复测并由专业人员评估。")
    elif today == "PURPLE":
        actions.insert(0, "优先练离心制动与基础力量，复测后再增加反应跳负荷。")
    elif today == "GOLD":
        actions.insert(0, "个人趋势正常时维持计划，分阶段渐进加量。" if monitoring["flag"] not in ("YELLOW", "ORANGE")
                       else "当日按个人预警减量，暂缓进阶。")
    return dict(version=VERSION, basketball=eligible, group=group, label=GROUPS[group], signal=signal,
                today=today, today_label=GROUPS[today], screen=screen, trace=trace, actions=actions,
                phase=phase, monitoring=monitoring, rows=rows)

"""Same-session inputs and provenance for the two athlete overview plots."""
from __future__ import annotations

from math import isclose, isfinite

from .constants import G_ACCEL
from .measurement_ratios import EXTRA_FIELDS
from .standards import (
    OVERVIEW_ISO_SPECS,
    dj30_rsi_jh_limits,
    get_tier_pair,
    normalize_sex,
)

FIELDS = {
    **EXTRA_FIELDS,
    "hip_ext_iso_bw": "髋伸等长峰值力（BW）",
    "hip_ext_iso_n": "髋伸等长峰值力（N）",
    "hip_system_weight_n": "髋伸桥式起始支撑力（N）",
    "ankle_ext_iso_bw": "踝伸等长峰值力（BW）",
    "ankle_ext_iso_n": "踝伸等长峰值力（N）",
    "prone_press_peak_n": "俯卧手压净峰值力 · 单臂 I 位（N）",
    "sl_imtp_l_n": "左腿单独 IMTP 总峰值力（N）",
    "sl_imtp_r_n": "右腿单独 IMTP 总峰值力（N）",
    "cmj_pf_l_n": "双脚 CMJ 左板向心峰值力（N）",
    "cmj_pf_r_n": "双脚 CMJ 右板向心峰值力（N）",
    "sl_imtp_lsi_pct": "单腿 IMTP 低侧 / 高侧（%）",
    "cmj_pf_lsi_pct": "双脚 CMJ 两板峰值力低侧 / 高侧（%）",
    "sl_dl_cmj_pct": "单脚 / 双脚 CMJ 跳高（%）",
    "reported_eur": "设备报告的同测法 CMJ / SJ",
}
ALIASES = {
    "hip_ext_iso_bw": ("hip_iso_bw", "hip_extension_bw", "hip_extension_iso_bw"),
    "ankle_ext_iso_bw": ("ankle_iso_bw", "ankle_extension_bw", "ankle_extension_iso_bw"),
    "prone_press_peak_n": ("ash_i_peak_n", "ash_peak_n", "prone_hand_peak_n"),
    "sl_imtp_l_n": ("sl_imtp_left_n", "imtp_l_n", "sl_imtp_l_pf_n"),
    "sl_imtp_r_n": ("sl_imtp_right_n", "imtp_r_n", "sl_imtp_r_pf_n"),
    "cmj_pf_l_n": ("cmj_left_pf_n", "cmj_l_pf_n"),
    "cmj_pf_r_n": ("cmj_right_pf_n", "cmj_r_pf_n"),
    "reported_eur": ("eur",),
}


def inputs(pick, weight):
    values = {k: pick(k, *ALIASES.get(k, ())) for k in FIELDS}
    for k in ("sl_imtp_l_n", "sl_imtp_r_n", "cmj_pf_l_n", "cmj_pf_r_n"):
        bw = pick(k[:-1] + "bw")
        if bw is not None:
            if values[k] is not None and not isclose(values[k], bw * weight, rel_tol=.01):
                raise ValueError(f"{k} 的 N 和 BW 数据不一致")
            values[k] = bw * weight
    shoulders = [x for x in (values["ash_i_l_n"], values["ash_i_r_n"]) if x is not None and x > 0]
    if shoulders:
        values["prone_press_peak_n"] = min(shoulders)
    return values


def validate(n):
    errors = []
    for key, label in {**FIELDS, "sl_cmj_lsi_pct": "单腿跳高对称指数（%）"}.items():
        v = n.get(key)
        if v is None:
            continue
        maximum = (100 if key.endswith("_lsi_pct") else 250 if key.endswith("_pct") else
                   20 if key.endswith("_bw") else 5 if key == "reported_eur" else 50000)
        if not 0 < v <= maximum:
            errors.append(dict(code="OVERVIEW_RANGE", field=key, message=f"{label} 应大于 0 且不超过 {maximum}，缺测请留空。"))
    for name in ("hip_ext_iso", "ankle_ext_iso"):
        bw, newtons = n.get(name + "_bw"), n.get(name + "_n")
        if bw and newtons and not isclose(bw * n["bw_n"], newtons, rel_tol=.01):
            errors.append(dict(code="OVERVIEW_UNITS", field=name + "_n",
                               message=FIELDS[name + "_bw"] + " 与牛顿数不一致，请检查单位。"))
    return errors


def _positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value > 0


def _pair(left, right, unit):
    if not _positive(left) or not _positive(right):
        return None, ""
    side = "两侧相同" if left == right else ("左侧较低" if left < right else "右侧较低")
    return min(left, right) / max(left, right) * 100, f"左 {left:g} / 右 {right:g} {unit}，{side}"


def _trace_peaks(wave):
    """Fallback for an older saved, measured CMJ trace. Never use landing or power."""
    if not wave or wave.get("source_test_type") not in (None, "CMJ", "CMJA"):
        return None
    phases = wave.get("phases_ms") or {}
    begin, end = phases.get("braking_end"), phases.get("takeoff")
    if begin is None or end is None or end <= begin:
        return None
    series = wave.get("series") or {}
    points = [(t, l, r) for t, l, r in zip(*(series.get(k) or [] for k in ("t_ms", "fz_l_bw", "fz_r_bw")))
              if t is not None and begin <= t <= end and _positive(l) and _positive(r)]
    if len(points) < 5 or points[0][0] > begin + 20 or points[-1][0] < end - 25:
        return None
    return max(p[1] for p in points), max(p[2] for p in points)


def _iso(n, raw, name):
    direct, force = n.get(name + "_ext_iso_bw"), n.get(name + "_ext_iso_n")
    if _positive(direct):
        return direct, "直接报告的体重倍数", name
    if _positive(force):
        return force / n["bw_n"], f"{force:g} N ÷ 静立体重力", name
    groups = (("hip", "髋推蹬"),) if name == "hip" else (("standing_ankle", "站姿踝伸"), ("seated_ankle", "坐姿踝伸"))
    for group, title in groups:
        per_side = []
        for side in ("l", "r"):
            try:
                v = float(raw.get(f"rtp_{group}_{side}"))
            except (TypeError, ValueError, OverflowError):
                continue
            if 0 < v <= 300:
                per_side.append((v, "左" if side == "l" else "右"))
        if per_side:
            v, side = min(per_side)
            basis = "两侧较低值" if len(per_side) == 2 else "仅测一侧"
            return v / G_ACCEL, f"{title} · {side}侧 {v:g} N/kg ÷ {G_ACCEL}，{basis}", group
    fallback, label = ("run_horizontal_pf_bw", "跑姿伸髋") if name == "hip" else ("calf_iso_bw", "坐姿提踵")
    return n.get(fallback), label, fallback


def build_overview(raw, n, d, framework, wave=None):
    """Keep nulls in storage/API. The renderer alone draws nulls at the origin."""
    benchmarks = {item["key"]: item for item in framework["tier_benchmarks"]}
    sex = normalize_sex(n.get("sex", "male"))
    female = sex == "female"
    rows = []

    def add(key, value, unit, limits, basis, source, *, provisional=False, protocol=""):
        rows.append(dict(key=key, value=round(value, 5) if _positive(value) else None,
                         unit=unit, limits=limits, basis=basis, source=source,
                         provisional=provisional, protocol=protocol))

    def limits(key):
        row = benchmarks[key]
        i = 1 if row["polarity"] == "lower" else 0
        return [row[group + "_bounds"][i] for group in ("regular", "elite")]

    add("imtp", None if d["imtp_is_proxy"] else d.get("imtp_rel"), "BW", limits("imtp_rel_measured"),
        "双腿等长大腿中段拉总峰值力 ÷ 体重力", benchmarks["imtp_rel_measured"]["source"])
    if not d.get("dj30_rsi_jh") and not d.get("dj30_rsi_ft") and n.get("pogo_selected_rsi"):
        pogo_spec = OVERVIEW_ISO_SPECS["pogo_rsi_jh"]
        add("rsi", n["pogo_selected_rsi"], "m/s", list(pogo_spec[sex]), "选中直腿反弹的跳高 / 触地时间均值",
            pogo_spec["source"], provisional=True, protocol="pogo_free")
    elif d.get("dj30_rsi_ft") is not None:
        # Prefer uniform fixed FT/CT scale across all athletes so radar radii stay strictly proportional
        # to RSI without per-athlete contact-time shifting, matching Standards Table 1:1.
        add("rsi", d["dj30_rsi_ft"], "FT/CT", limits("dj30_rsi_ft"),
            "30 cm 跌落跳的腾空时间 ÷ 触地时间", benchmarks["dj30_rsi_ft"]["source"], protocol="ft")
    else:
        jh_lims = dj30_rsi_jh_limits(None, sex=sex)
        ft_reg, ft_eli = get_tier_pair("dj30_rsi_ft", sex)
        jh_src = f"VALD/冠能 30 cm 跌落跳高度法统一固定刻度（由 FT/CT {ft_reg:g}/{ft_eli:g} 换算）"
        add("rsi", d.get("dj30_rsi_jh"), "m/s", jh_lims, "30 cm 跌落跳的跳高（米）÷ 触地时间（秒）",
            jh_src, provisional=False, protocol="jh")
    sj_valid = n.get("sj_qc_status") in (None, "", "valid") and (n.get("sj_pre_dip_pct") or 0) <= 5
    akimbo = n.get("cmj_protocol") == "akimbo"
    eur = d.get("eur") if akimbo and sj_valid else None
    eur_ref = benchmarks["eur"]
    add("eur", eur, "", [eur_ref["regular_bounds"], eur_ref["elite_bounds"]],
        "双脚叉腰下蹲跳 ÷ 同测高法静蹲跳（平衡区间指标，过高属静蹲跳偏弱而非更优）",
        eur_ref["source"])
    hip, note, protocol = _iso(n, raw, "hip")
    support = n.get("hip_system_weight_n")
    weight_ratio = support / n["bw_n"] if _positive(support) else .25
    hip_spec = OVERVIEW_ISO_SPECS["hip_xsw"]
    base = list(hip_spec[sex])
    add("hip", hip, "BW", [round(x * weight_ratio, 4) for x in base], note,
        hip_spec["source"] if support else "按支撑力约占体重 25% 示意，录入桥式起始支撑力或设定队内线后分级",
        provisional=not bool(support), protocol="hip")
    add("sj", n["sj_h_m"] * 100 if sj_valid and n.get("sj_h_m") else None, "cm", limits("sj_h_cm"),
        "静止半蹲后直接起跳的高度", benchmarks["sj_h_cm"]["source"])
    left, right = n.get("sl_cmj_l_h_cm"), n.get("sl_cmj_r_h_cm")
    legs = [v for v in (left, right) if _positive(v)]
    single = n.get("sl_dl_cmj_pct") if akimbo else None
    note = "设备报告的单脚 / 双脚跳高比"
    if akimbo and legs and _positive(d.get("cmj_h_cm")):
        single = min(legs) / (n["cmj_h_m"] * 100) * 100
        desc = "较低侧" if len(legs) == 2 else "只测左侧" if left else "只测右侧"
        note = f"{desc} {min(legs):g} cm ÷ 双脚 {d['cmj_h_cm']:g} cm"
    add("single", single, "%", [round(v * 100, 2) for v in limits("sl_dl_ratio")], note, benchmarks["sl_dl_ratio"]["source"])
    ankle, note, protocol = _iso(n, raw, "ankle")
    if protocol in ("calf_iso_bw", "seated_ankle"):
        seated_spec = OVERVIEW_ISO_SPECS["ankle_seated_bw"]
        add("ankle", ankle, "BW", list(seated_spec[sex]), note, seated_spec["source"],
            provisional=True, protocol="seated")
    else:
        stand_spec = OVERVIEW_ISO_SPECS["ankle_standing_bw"]
        add("ankle", ankle, "BW", list(stand_spec[sex]), note, stand_spec["source"],
            protocol="standing")
    shoulder_note = "俯卧单臂 I 位手压净峰值力，扣除静置臂重"
    if n.get("ash_i_l_n") and n.get("ash_i_r_n"):
        shoulder_note = f"左 {n['ash_i_l_n']:.2f} N / 右 {n['ash_i_r_n']:.2f} N，取较低侧"
    ash_spec = OVERVIEW_ISO_SPECS["ash_i_n"]
    ash_lims = [float(ash_spec[sex][0]), float(ash_spec[sex][1])]
    add("press", n.get("prone_press_peak_n"), "N", ash_lims, shoulder_note,
        ash_spec["source"], provisional=True)

    times = [(n.get(f"tts_{s}_ms"), label) for s, label in (("l", "左"), ("r", "右"))]
    times = [(v, label) for v, label in times if _positive(v)]
    tts = n.get("tts_30_s") * 1000 if n.get("tts_30_s") else None
    if times:
        tts = max(times)[0]
    if n.get("tts_qc_status") not in (None, "", "valid") or not n.get("tts_stable_end", True):
        tts = None
    text = " / ".join(f"{side} {v:g} ms" for v, side in times)
    add("tts", tts, "ms", limits("tts_30_ms"), text or "30 cm 单腿落地至站稳",
        benchmarks["tts_30_ms"]["source"])
    # Bilateral symmetry LSI = 100% - Asymmetry%, unified directly with TIER_SPECS!
    con_reg, con_eli = get_tier_pair("cmj_asym_con_abs", sex)
    sl_reg, sl_eli = get_tier_pair("sl_cmj_asym_pct", sex)
    lsi_push = [round(100.0 - con_reg, 2), round(100.0 - con_eli, 2)]
    lsi_single = [round(100.0 - sl_reg, 2), round(100.0 - sl_eli, 2)]
    src_single = (
        f"VALD 对称标准 · 低侧 ÷ 高侧（普通 ≥{lsi_single[0]:g}% / 精英 ≥{lsi_single[1]:g}%，"
        f"与左右差 ≤{sl_reg:g}%/≤{sl_eli:g}% 等价）"
    )
    src_push = (
        f"VALD 推蹬对称标准 · 低侧 ÷ 高侧（普通 ≥{lsi_push[0]:g}% / 精英 ≥{lsi_push[1]:g}%，"
        f"与左右差 ≤{con_reg:g}%/≤{con_eli:g}% 等价）"
    )
    for key, prefix, lsi_lims, lsi_src in (
        ("pull", "sl_imtp", lsi_single, src_single),
        ("push", "cmj_pf", lsi_push, src_push),
    ):
        value, note = _pair(n.get(prefix + "_l_n"), n.get(prefix + "_r_n"), "N")
        if value is None and n.get(prefix + "_lsi_pct"):
            value, note = n[prefix + "_lsi_pct"], "设备报告的低侧 / 高侧"
        if key == "push":
            if n.get("cmj_protocol") == "single":
                value = None
            elif value is None and not (n.get("cmj_pf_l_n") or n.get("cmj_pf_r_n")):
                peaks = _trace_peaks(wave)
                if peaks:
                    value, note = _pair(*peaks, "BW")
                    note = "历史曲线采样估算 · " + note
        add(key, value, "%", lsi_lims, note, lsi_src)
    value, note = _pair(left, right, "cm")
    add("height", value or n.get("sl_cmj_lsi_pct"), "%", lsi_single,
        note or "设备报告的单腿跳高对称指数",
        f"VALD 单腿对称标准 · 低侧 ÷ 高侧（普通 ≥{lsi_single[0]:g}% / 精英 ≥{lsi_single[1]:g}%，与左右差 ≤{sl_reg:g}%/≤{sl_eli:g}% 等价）")
    return {"sex": sex, "ability": rows[:8], "warning": rows[8:]}

"""Same-session inputs and provenance for the two athlete overview plots."""
from __future__ import annotations

from math import isclose, isfinite

from .constants import G_ACCEL
from .measurement_ratios import EXTRA_FIELDS
from .standards import (
    OVERVIEW_ISO_SPECS,
    VALD_FOOTBALL_QUARTILES,
    VALD_NFL_POWER_QUARTILES,
    VALD_TEAM_ISOMETRIC_RANGES,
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
    """Keep missing measurements distinct from valid zero readings and ungraded values."""
    benchmarks = {item["key"]: item for item in framework["tier_benchmarks"]}
    sex = normalize_sex(n.get("sex"))
    sex_known = sex in ("male", "female")
    ref_sex = sex if sex_known else "male"
    rows = []

    def add_pool(target, key, value, unit, lims, basis, source, *, provisional=False,
                 protocol="", group=None, ungraded_reason=None):
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value):
            value = None
        elif key != "sdi10" and (value < 0 or (value == 0 and key not in ("brake_lsi", "sl_dj_lsi"))):
            value = None
        if not ungraded_reason and lims is None and not sex_known:
            ungraded_reason = "未分级，需补充性别资料"
        layer, label = "coach_target", "项目参考线，待校准"
        if provisional:
            layer, label = "demo_only", "示意线，仅观察"
        elif key == "dsi":
            layer, label = "published_adapted_norm", "VALD 综述，训练方向参考"
        row = dict(key=key, value=round(value, 10) if value is not None else None,
                   unit=unit, limits=lims, basis=basis, source=source,
                   provisional=provisional, protocol=protocol,
                   reference_layer=layer, reference_layer_label=label)
        if ungraded_reason:
            row["ungraded_reason"] = ungraded_reason
        if group:
            row["group"] = group
        target.append(row)

    def add(*args, **kwargs):
        add_pool(rows, *args, **kwargs)

    def limits(key):
        row = benchmarks[key]
        if row.get("regular_bounds") is None or row.get("elite_bounds") is None:
            return None
        i = 1 if row["polarity"] == "lower" else 0
        return [row[group + "_bounds"][i] for group in ("regular", "elite")]

    def iso_limits(spec):
        return list(spec[sex]) if sex_known else None

    add("imtp", None if d["imtp_is_proxy"] else d.get("imtp_rel"), "BW", limits("imtp_rel_measured"),
        "双腿等长大腿中段拉总峰值力 ÷ 体重力", benchmarks["imtp_rel_measured"]["source"])
    if not d.get("dj30_rsi_jh") and not d.get("dj30_rsi_ft") and n.get("pogo_selected_rsi"):
        pogo_spec = OVERVIEW_ISO_SPECS["pogo_rsi_jh"]
        add("rsi", n["pogo_selected_rsi"], "m/s", iso_limits(pogo_spec), "选中直腿反弹的跳高 / 触地时间均值",
            pogo_spec["source"], provisional=True, protocol="pogo_free")
    elif d.get("dj30_rsi_ft") is not None:
        add("rsi", d["dj30_rsi_ft"], "FT/CT", limits("dj30_rsi_ft"),
            "30 cm 跌落跳的腾空时间 ÷ 触地时间", benchmarks["dj30_rsi_ft"]["source"], protocol="ft")
    else:
        jh_lims = dj30_rsi_jh_limits(None, sex=sex) if sex_known else None
        jh_src = "缺少触地时间，按 210 / 185 ms 假设换算的 H/CT 示意线"
        add("rsi", d.get("dj30_rsi_jh"), "m/s", jh_lims, "30 cm 跌落跳的跳高（米）÷ 触地时间（秒）",
            jh_src, provisional=True, protocol="jh")
    sj_valid = n.get("sj_qc_status") in (None, "", "valid") and (n.get("sj_pre_dip_pct") or 0) <= 5
    akimbo = n.get("cmj_protocol") == "akimbo"
    eur = d.get("eur")
    eur_ref = benchmarks["eur"]
    eur_method_proto = (
        f"eur_{n.get('cmj_height_method')}"
        if eur is not None and n.get("cmj_height_method") in ("impulse", "ft")
        else ""
    )
    eur_ungraded = None
    if eur is None and d.get("eur_device_raw_ref") is not None:
        eur_ungraded = "设备与本地波形质控冲突，挂起待复核"
    elif eur is None and d.get("eur_legacy_ref") is not None:
        eur_ungraded = "测高方法未注明，仅保留参考值不分级"
    add("eur", eur, "", [eur_ref["regular_bounds"], eur_ref["elite_bounds"]],
        "双脚叉腰下蹲跳 ÷ 同测高法静蹲跳（平衡区间指标，结合两项绝对高度解读）",
        eur_ref["source"], protocol=eur_method_proto, ungraded_reason=eur_ungraded)
    hip, note, protocol = _iso(n, raw, "hip")
    support = n.get("hip_system_weight_n")
    weight_ratio = support / n["bw_n"] if _positive(support) else .25
    hip_spec = OVERVIEW_ISO_SPECS["hip_xsw"]
    hip_lims = [round(x * weight_ratio, 10) for x in list(hip_spec[sex])] if sex_known else None
    add("hip", hip, "BW", hip_lims, note,
        hip_spec["source"] if support else "按支撑力约占体重 25% 示意，录入桥式起始支撑力或设定队内线后分级",
        provisional=not bool(support) or protocol != "hip", protocol=protocol)
    sj_proto = n.get("sj_height_method") if n.get("sj_height_method") in ("impulse", "ft") else "sj"
    add("sj", n["sj_h_m"] * 100 if sj_valid and n.get("sj_h_m") else None, "cm", limits("sj_h_cm"),
        "静止半蹲后直接起跳的高度", benchmarks["sj_h_cm"]["source"], protocol=sj_proto)
    left, right = n.get("sl_cmj_l_h_cm"), n.get("sl_cmj_r_h_cm")
    legs = [v for v in (left, right) if _positive(v)]
    single = n.get("sl_dl_cmj_pct") if akimbo else None
    note = "设备报告的单脚 / 双脚跳高比"
    if akimbo and legs and _positive(d.get("cmj_h_cm")):
        single = min(legs) / (n["cmj_h_m"] * 100) * 100
        desc = "较低侧" if len(legs) == 2 else "只测左侧" if left else "只测右侧"
        note = f"{desc} {min(legs):g} cm ÷ 双脚 {d['cmj_h_cm']:g} cm"
    add("single", single, "%", [round(v * 100, 2) for v in limits("sl_dl_ratio")], note,
        benchmarks["sl_dl_ratio"]["source"], protocol=n.get("cmj_height_method") or "")
    ankle, note, protocol = _iso(n, raw, "ankle")
    if protocol in ("calf_iso_bw", "seated_ankle"):
        seated_spec = OVERVIEW_ISO_SPECS["ankle_seated_bw"]
        add("ankle", ankle, "BW", iso_limits(seated_spec), note, seated_spec["source"],
            provisional=True, protocol="seated")
    else:
        stand_spec = OVERVIEW_ISO_SPECS["ankle_standing_bw"]
        add("ankle", ankle, "BW", iso_limits(stand_spec), note, stand_spec["source"],
            protocol="standing")
    shoulder_note = "俯卧单臂 I 位手压净峰值力，扣除静置臂重"
    if n.get("ash_i_l_n") and n.get("ash_i_r_n"):
        shoulder_note = f"左 {n['ash_i_l_n']:.2f} N / 右 {n['ash_i_r_n']:.2f} N，取较低侧"
    ash_spec = OVERVIEW_ISO_SPECS["ash_i_n"]
    ash_lims = [float(ash_spec[sex][0]), float(ash_spec[sex][1])] if sex_known else None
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
    # Bilateral symmetry LSI = 100% - Asymmetry%, unified directly with TIER_SPECS (sex-independent)!
    con_reg, con_eli = get_tier_pair("cmj_asym_con_abs", ref_sex)
    sl_reg, sl_eli = get_tier_pair("sl_cmj_asym_pct", ref_sex)
    lsi_push = [round(100.0 - con_reg, 2), round(100.0 - con_eli, 2)]
    lsi_single = [round(100.0 - sl_reg, 2), round(100.0 - sl_eli, 2)]
    src_single = (
        f"单腿 IMTP 项目线 · 低侧 ÷ 高侧（普通 ≥{lsi_single[0]:g}% / 精英 ≥{lsi_single[1]:g}%，"
        f"与左右差 ≤{sl_reg:g}%/≤{sl_eli:g}% 等价）"
    )
    src_push = (
        f"双板向心峰值力项目线 · 低侧 ÷ 高侧（普通 ≥{lsi_push[0]:g}% / 精英 ≥{lsi_push[1]:g}%，"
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
        add(key, value, "%", lsi_lims, note, lsi_src,
            provisional=note.startswith("历史曲线采样估算"),
            protocol=n.get("cmj_protocol") if key == "push" else "")
    value, note = _pair(left, right, "cm")
    add("height", value or n.get("sl_cmj_lsi_pct"), "%", lsi_single,
        note or "设备报告的单腿跳高对称指数",
        f"单腿跳高项目线 · 低侧 ÷ 高侧（普通 ≥{lsi_single[0]:g}% / 精英 ≥{lsi_single[1]:g}%，与左右差 ≤{sl_reg:g}%/≤{sl_eli:g}% 等价）")

    # Coach-selectable extended metric pool (for custom 3-gon..N-gon radar assembly without cluttering default report)
    extra_ability = []
    extra_warning = []

    dsi_val = None if d.get("imtp_is_proxy") or not akimbo else d.get("dsi")
    dsi_spec = benchmarks["dsi_measured"]
    add_pool(
        extra_ability, "dsi", dsi_val, "",
        [dsi_spec["regular_bounds"], dsi_spec["elite_bounds"]],
        "叉腰 CMJ 向心峰值力 ÷ 实测 IMTP 等长峰值力，结合绝对力量判断训练方向",
        dsi_spec["source"],
        group="profile",
    )
    cmj_proto_tag = f"cmj_{n.get('cmj_height_method')}" if n.get("cmj_height_method") in ("impulse", "ft") else "cmj"
    add_pool(
        extra_ability, "cmj", d.get("cmj_h_cm") if akimbo else None, "cm",
        limits("cmj_h_cm"),
        "双脚叉腰下蹲跳高度（作为 EUR 发力特征解读的高度前提）",
        benchmarks["cmj_h_cm"]["source"],
        protocol=cmj_proto_tag,
        group="jump",
    )
    cmj_pf_spec = OVERVIEW_ISO_SPECS["cmj_pf_bw"]
    add_pool(
        extra_ability, "cmj_pf", d.get("cmj_pf_bw") if akimbo else None, "BW",
        iso_limits(cmj_pf_spec),
        "双脚 CMJ 推蹬峰值力 ÷ 静立体重力（可与相对峰值功率联合排查力量/发力率）",
        cmj_pf_spec["source"],
        group="jump",
    )
    mcp_measured = None if d.get("mcp_is_est") else d.get("mcp_w_kg")
    add_pool(
        extra_ability, "power", mcp_measured if akimbo else None, "W/kg",
        limits("mcp_w_kg"),
        "双脚 CMJ 向心阶段相对体重峰值功率（实测值）",
        benchmarks["mcp_w_kg"]["source"],
        group="jump",
    )
    add_pool(
        extra_ability, "mrsi", d.get("rsi_mod") if akimbo else None, "m/s",
        limits("rsi_mod"),
        "双脚 CMJ 跳高（米）÷ 起跳总耗时（秒）",
        benchmarks["rsi_mod"]["source"],
        protocol=cmj_proto_tag,
        group="jump",
    )
    add_pool(
        extra_ability, "sq_rel", d.get("sq_rel"), "BW",
        limits("sq_rel"),
        "深蹲 1RM 最大重量 ÷ 体重（下肢相对力量对照）",
        benchmarks["sq_rel"]["source"],
        group="strength",
    )
    for w_ms, pkey, spec_k in (
        (100, "rfd100", "imtp_rfd_100_kg"),
        (150, "rfd150", "imtp_rfd_150_kg"),
        (200, "rfd200", "imtp_rfd_200_kg"),
        (250, "rfd250", "imtp_rfd_250_kg"),
    ):
        spec = OVERVIEW_ISO_SPECS[spec_k]
        raw_rfd = d.get(f"imtp_rfd_{w_ms}")
        rel_rfd = d.get(f"imtp_rfd_{w_ms}_kg")
        note_rfd = (
            f"IMTP 0–{w_ms} ms 相对发力率（绝对值 {raw_rfd:g} N/s ÷ 体重）"
            if _positive(raw_rfd)
            else f"IMTP 0–{w_ms} ms 相对体重发力率"
        )
        add_pool(
            extra_ability, pkey, rel_rfd, "N/s/kg",
            iso_limits(spec), note_rfd, spec["source"],
            protocol=f"imtp_0_{w_ms}ms",
            group="rfd",
        )
    con_rfd_spec = OVERVIEW_ISO_SPECS["cmj_con_rfd_100_kg"]
    add_pool(
        extra_ability, "con_rfd100", d.get("cmj_con_rfd_100_kg") if akimbo else None, "N/s/kg",
        iso_limits(con_rfd_spec),
        "CMJ 向心推进前 100 ms 相对发力率（固定 0–100 ms 实测时窗）",
        con_rfd_spec["source"],
        protocol="cmj_con_0_100ms",
        group="rfd",
    )
    ecc_rfd_spec = OVERVIEW_ISO_SPECS["cmj_ecc_rfd_100_kg"]
    ecc_unavail_reason = None
    if akimbo and d.get("cmj_ecc_rfd_100_kg") is None and d.get("cmj_edrfd_n_s_kg") is not None:
        ecc_unavail_reason = "仅提供整段制动发力率 EDRFD，不能代替固定 0–100 ms 时窗"
    add_pool(
        extra_ability, "ecc_rfd100", d.get("cmj_ecc_rfd_100_kg") if akimbo else None, "N/s/kg",
        iso_limits(ecc_rfd_spec),
        "CMJ 离心制动前 100 ms 相对发力率（仅固定 0–100 ms 完整时窗，不以整段 EDRFD 替代）",
        ecc_rfd_spec["source"],
        protocol="cmj_ecc_0_100ms",
        group="rfd",
        ungraded_reason=ecc_unavail_reason,
    )
    edrfd_spec = OVERVIEW_ISO_SPECS["cmj_edrfd_kg"]
    add_pool(
        extra_ability, "edrfd", d.get("cmj_edrfd_n_s_kg") if akimbo else None, "N/s/kg",
        iso_limits(edrfd_spec),
        "CMJ 制动阶段平均发力率（整段减速斜率，与固定 0–100 ms RFD 独立展示）",
        edrfd_spec["source"],
        protocol="cmj_ecc_full_phase",
        group="rfd",
    )

    # Extra selectable warning/asymmetry axes (sex-independent)
    ecc_reg, ecc_eli = get_tier_pair("cmj_asym_ecc_abs", ref_sex)
    lsi_brake = [round(100.0 - ecc_reg, 2), round(100.0 - ecc_eli, 2)]
    brake_val = (100.0 - abs(d["cmj_asym_ecc"])) if d.get("cmj_asym_ecc") is not None and akimbo else None
    brake_side = (
        "" if d.get("cmj_asym_ecc") is None
        else ("两侧相同" if d["cmj_asym_ecc"] == 0 else ("右侧偏低" if d["cmj_asym_ecc"] > 0 else "左侧偏低"))
    )
    add_pool(
        extra_warning, "brake_lsi", brake_val, "%", lsi_brake,
        f"下蹲制动总冲量左右对称率（左右差 {abs(d['cmj_asym_ecc']):.1f}%，{brake_side}）" if d.get("cmj_asym_ecc") is not None else "下蹲制动总冲量对称率",
        "制动总冲量项目线，100% 减去左右差绝对值",
        protocol="gross_impulse",
        group="warning",
    )
    ila_val = (100.0 - abs(d["ila_rsi_pct"])) if d.get("ila_rsi_pct") is not None else None
    dj_lsi = [100 - v for v in get_tier_pair("ila_rsi_pct", ref_sex)]
    add_pool(
        extra_warning, "sl_dj_lsi", ila_val, "%", dj_lsi,
        f"单腿 30 cm 跌落跳反应效率对称率（左右差 {d['ila_rsi_pct']:.1f}%，较弱侧 {d.get('weak_side', '—')}）" if d.get("ila_rsi_pct") is not None else "单腿跌落跳反应对称率",
        "单腿反跳项目线，100% 减去反跳效率左右差绝对值",
        group="warning",
    )
    add_pool(
        extra_warning, "sdi10", d.get("sdi_10_pct"), "%", limits("sdi_10_pct"),
        "十连跳后段相对前段的刚度衰减率，负值表示后段上升",
        benchmarks["sdi_10_pct"]["source"], group="warning",
    )

    # Named cohorts are opt-in comparisons. Resolve ×SW from this session,
    # including when restoring a previously saved reference choice.
    football = sex == "male" and not n.get("external_load_kg")
    for row in rows + extra_ability:
        key = row["key"]
        if football and (key == "sj" or (key == "cmj" and akimbo)
                         or (key == "eur" and eur is not None and akimbo)):
            row["comparisons"] = {
                cohort: dict(label=f"VALD · {cohort} 美式橄榄球 P25 / P75",
                             limits=list(metrics[key]),
                             source="2024/25 男子样本，原表未标明测高法，仅比较分位位置")
                for cohort, metrics in VALD_FOOTBALL_QUARTILES.items()
            }
        if football and key == "power" and akimbo and mcp_measured is not None:
            row["comparisons"] = {
                "NFL": dict(label="VALD · NFL 美式橄榄球 P25 / P75",
                            limits=list(VALD_NFL_POWER_QUARTILES),
                            source="VALD 常模说明表 1，男子 CMJ 相对峰值功率，仅限实测值")
            }
        if sex_known and ((key == "hip" and support and row["protocol"] == "hip")
                          or (key == "ankle" and row["protocol"] == "standing")):
            factor = weight_ratio if key == "hip" else 1.0
            lo, hi = VALD_TEAM_ISOMETRIC_RANGES[key][sex]
            basis_unit = "×SW，按本场支撑力换算" if key == "hip" else "×BW"
            row["comparisons"] = {
                "RSIT": dict(label="VALD · RSIT 团队项目上下界",
                             limits=[round(v * factor, 10) for v in (lo, hi)],
                             source=f"Natera 跑姿等长 {lo:g}–{hi:g} {basis_unit}，仅限相同动作姿势")
            }

    return {
        "sex": sex,
        "ability": rows[:8],
        "warning": rows[8:],
        "extra_ability": extra_ability,
        "extra_warning": extra_warning,
    }

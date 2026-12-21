"""Only observations from this session, shared by the roster and individual views."""
from __future__ import annotations

from .signal_core import compute_bilateral_asymmetry
from .standards import get_tier_pair

from math import isfinite


# Each track describes the task tested, not a disease. Unreferenced measurements
# are useful coaching observations but never get a made-up normative grade.
TRACKS = {
    "landing": "tts_30_ms tts_asym_abs cmj_asym_ecc_abs",
    "support": "ila_rsi_pct ila_h_pct sl_ct_diff_ms sl_cmj_asym_pct sl_dl_ratio usr dj30_asym_abs hop10_asym_abs",
    "push": "cmj_asym_con_abs",
    "strength": "sq_rel dl_rel imtp_rel_measured",
    "drive": "pc_rel floor_clean_rel mcp_w_kg rfd_bw_s rfdi_pct bcr dsi_measured",
    "jump": "cmj_h_cm rsi_mod",
    "start": "sj_h_cm",
    "transition": "eur",
    "bounce": "gamma_dj dj30_ct_ms dj30_rsi_ft",
    "repeat": "sdi_10_pct",
}
TRACK = {key: track for track, fields in TRACKS.items() for key in fields.split()}
LABELS = {
    "tts_asym_abs": "落地冲击左右差", "cmj_asym_con_abs": "蹬伸冲量左右差",
    "cmj_asym_ecc_abs": "制动冲量左右差", "sl_cmj_asym_pct": "单腿起跳高度差",
    "cmj_h_cm": "叉腰下蹲跳", "sj_h_cm": "静蹲跳", "eur": "下蹲跳 / 静蹲跳",
    "rsi_mod": "起跳效率", "mcp_w_kg": "起跳峰值功率", "rfd_bw_s": "相对发力率",
    "dj30_ct_ms": "30 厘米反跳触地", "dj30_rsi_ft": "30 厘米反跳腾空 / 触地",
    "sdi_10_pct": "十跳刚度衰减", "hop10_asym_abs": "连续跳支撑左右差",
    "tts_30_ms": "30 厘米落地站稳用时", "ila_h_pct": "单腿反跳高度差",
    "sl_ct_diff_ms": "单腿反跳触地时差", "ila_rsi_pct": "单腿反跳效率差",
    "sq_rel": "深蹲", "dl_rel": "硬拉", "pc_rel": "高翻", "floor_clean_rel": "地面高翻",
    "imtp_rel_measured": "等长大腿中段拉", "sl_dl_ratio": "较低侧单腿 / 双腿跳高",
}
SIGNED = {
    "cmj_asym_con_abs": "cmj_asym_con", "cmj_asym_ecc_abs": "cmj_asym_ecc",
    "tts_asym_abs": "tts_asym", "hop10_asym_abs": "hop10_asym_pct",
    "dj30_asym_abs": "dj30_asym_pct", "sl_cmj_asym_pct": "sl_cmj_signed_pct",
    "ila_rsi_pct": "ila_rsi_signed",
}
EXTRA = {
    "landing": {
        "tts_l_ms": ("左脚站稳", "ms"), "tts_r_ms": ("右脚站稳", "ms"),
        "land_pf_bw": ("落地冲击峰值", "BW"), "cmj_landing_peak_n_kg": ("下蹲跳落地峰值", "N/kg"),
        "cmj_edrfd_n_s_kg": ("制动发力率", "N/s/kg"), "cmj_epf_bw": ("离心峰值力", "BW"),
        "cmj_ecc_peak_power_w_kg": ("离心峰值功率", "W/kg"), "cmj_braking_net_ns": ("制动净冲量", "N·s"),
        "cmj_ecc_duration_s": ("下蹲时长", "s"), "cmj_ecc_peak_velocity_m_s": ("下蹲峰值速度", "m/s"),
        "cmj_ecc_mean_force_n": ("离心平均力", "N"),
    },
    "jump": {
        "cmj_ttt_ms": ("起跳用时", "ms"), "cmj_depth_cm": ("下蹲深度", "cm"),
        "cmj_pf_bw": ("向心峰值力", "BW"), "cmja_h_cm": ("摆臂跳", "cm"),
        "arm_swing_gain_cm": ("摆臂增高", "cm"), "arm_swing_gain_pct": ("摆臂增益", "%"),
        "cmj_stiffness_n_m": ("下蹲跳刚度", "N/m"), "cmj_fv0_n_kg": ("最低点相对力", "N/kg"),
    },
    "drive": {
        "cmj_con_impulse_ns": ("蹬伸净冲量", "N·s"), "cmj_con_impulse_100ms_ns": ("前 100 毫秒冲量", "N·s"),
        "cmj_p1_ns": ("蹬伸前半冲量", "N·s"), "cmj_p2_ns": ("蹬伸后半冲量", "N·s"),
        "cmj_con_rpd_100ms_w_s_kg": ("早期功率增长率", "W/s/kg"),
        "run_vertical_rfd50": ("跑姿蹬伸早期发力率", "N/s"), "keiser_squat_w_kg": ("气阻深蹲", "W/kg"),
        **{f"imtp_f{ms}_n": (f"等长拉 {ms} 毫秒力", "N") for ms in (50, 100, 150, 200, 250)},
    },
    "start": {"sj_rfd": ("静蹲跳发力率", "N/s")},
    "calf": {"calf_iso_bw": ("坐姿提踵", "BW"), "keiser_calf_w_kg": ("气阻提踵", "W/kg")},
    "posterior": {"run_horizontal_pf_bw": ("跑姿伸髋", "BW")},
    "push": {"run_vertical_pf_bw": ("跑姿蹬伸", "BW")},
    "support": {
        "sl_cmj_l_h_cm": ("左腿起跳", "cm"), "sl_cmj_r_h_cm": ("右腿起跳", "cm"),
        "sl_l_ct_ms": ("左腿反跳触地", "ms"), "sl_r_ct_ms": ("右腿反跳触地", "ms"),
        "sl_l_rsi": ("左腿反跳效率", ""), "sl_r_rsi": ("右腿反跳效率", ""),
        "sl_cmj_lsi_pct": ("单腿跳对称指数", "%"),
    },
    "repeat": {
        "straight10_rsi_ft": ("直膝跳腾空 / 触地", ""), "straight10_rsi_jh": ("直膝跳高度 / 触地", "m/s"),
        "straight10_stiffness_n_m": ("直膝跳刚度", "N/m"), "rsi_10_5": ("十跳最佳五跳反弹比", ""),
        "k_vert_nm": ("连续跳垂直刚度", "N/m"),
    },
    "bounce": {
        "dj30_h_cm": ("30 厘米反跳高度", "cm"), "dj30_rsi_jh": ("30 厘米跳高 / 触地", "m/s"),
        "dj45_rsi_jh": ("45 厘米跳高 / 触地", "m/s"), "dj45_rsi_ft": ("45 厘米腾空 / 触地", ""),
        "dj45_ct_ms": ("45 厘米反跳触地", "ms"), "dj30_ft_ms": ("30 厘米反跳腾空", "ms"),
    },
}


def _valid(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def collect_measures(diag, rtp, landing):
    d, n = diag["derived"], diag["normalized_input"]
    from .standards import normalize_sex
    sex_canon = normalize_sex(n.get("sex"))
    ref_sex = sex_canon if sex_canon in ("male", "female") else "male"
    protocol = n.get("cmj_protocol", "akimbo")
    partner = n.get("vendor") == "dual_plate_partner"
    invalid_sj = n.get("sj_qc_status") not in (None, "", "valid") or (n.get("sj_pre_dip_pct") or 0) > 5
    invalid_tts = n.get("tts_qc_status") not in (None, "", "valid") or not n.get("tts_stable_end", True)
    result = []

    def add(key, track, label, value, unit, *, bounds=None, signed=None):
        if not _valid(value):
            return
        if invalid_sj and track in ("start", "transition"):
            return
        if invalid_tts and (key.startswith("tts_") or key == "land_pf_bw"):
            return
        row = dict(key=key, track=track, label=label, value=round(value, 4), unit=unit)
        if bounds:
            row["bounds"] = bounds
        if _valid(signed) and signed:
            row["higher"] = "左" if signed > 0 else "右"
        result.append(row)

    def difference(key, track, label, signed, regular=10, elite=8):
        if _valid(signed):
            add(key, track, label, abs(signed), "%", bounds=["lower", [0, regular], [0, elite]], signed=signed)

    for spec in diag["standards"]["tier_benchmarks"]:
        key = spec["key"]
        if key not in TRACK or spec["value"] is None or (key == "mcp_w_kg" and d.get("mcp_is_est")):
            continue
        label = LABELS.get(key, spec["plain_label"])
        signed = d.get(SIGNED.get(key))
        if key == "ila_h_pct" and n.get("sldj_l_h_m") is not None and n.get("sldj_r_h_m") is not None:
            signed = n["sldj_l_h_m"] - n["sldj_r_h_m"]
        if key == "sl_ct_diff_ms" and d.get("sl_l_ct_ms") is not None and d.get("sl_r_ct_ms") is not None:
            signed = d["sl_l_ct_ms"] - d["sl_r_ct_ms"]
        has_bounds = bool(spec.get("regular_bounds") and spec.get("elite_bounds")) and spec.get("grade") != "ungraded"
        bounds = [spec["polarity"], spec["regular_bounds"], spec["elite_bounds"]] if has_bounds else None
        if protocol != "akimbo":
            if key in ("sl_dl_ratio", "dsi_measured"):
                continue
            if key in ("cmj_h_cm", "rsi_mod", "mcp_w_kg"):
                bounds = None
                if key == "cmj_h_cm":
                    label = "单腿跳" if protocol == "single" else "摆臂跳"
        if protocol == "single" and key.startswith("cmj_asym"):
            continue
        add(key, TRACK[key], label, spec["value"], spec["unit"], bounds=bounds, signed=signed)

    for track, items in EXTRA.items():
        for key, (label, unit) in items.items():
            value = d.get(key)
            bounds = None
            if key == "land_pf_bw" and _valid(value):
                bounds = ["watch", 4.5]
            if key in ("tts_l_ms", "tts_r_ms") and not _valid(d.get("tts_30_ms")):
                tts_reg, _ = get_tier_pair("tts_30_ms", ref_sex)
                bounds = ["watch", tts_reg]
            if key == "dj45_ct_ms":
                ct_reg, _ = get_tier_pair("dj30_ct_ms", ref_sex)
                bounds = ["watch", ct_reg]
            if key == "straight10_rsi_ft":
                bounds = ["floor", 2.1]
            if key == "straight10_stiffness_n_m":
                bounds = ["floor", 25000]
            add(key, track, label, value, unit, bounds=bounds)

    if protocol != "single":
        con_reg, con_eli = get_tier_pair("cmj_asym_con_abs", ref_sex)
        difference("cmj_asym_power", "push", "蹬伸峰值功率左右差", d.get("cmj_asym_power"), con_reg, con_eli)
    if landing:
        land_reg, land_eli = get_tier_pair("tts_asym_abs", ref_sex)
        difference("wave_landing", "landing", "落地后 200 毫秒内两板峰值差", landing["pct"], land_reg, land_eli)
    iso_reg, iso_eli = get_tier_pair("sl_cmj_asym_pct", ref_sex)
    for key, entry in rtp.items():
        if key == "sl_cmj":
            continue
        track = "calf" if "ankle" in key else "posterior" if key == "posterior_iso" else "push"
        left, right = entry["left"], entry["right"]
        if left and right:
            asym = compute_bilateral_asymmetry(left, right)["signed_asym_pct"]
            difference(key, track, entry["label"] + "左右差", asym, iso_reg, iso_eli)
        else:
            add(key, track, ("左" if left else "右") + entry["label"], left or right, entry["unit"])
    # A team may import just one side, one box or one early force sample.
    for key, track, label, scale, unit in (
        ("sj_pf_n", "start", "静蹲跳峰值力", 1, "N"),
        ("cmj_ecc_power", "landing", "离心功率（设备原值）", 1, ""),
        ("sldj_l_h_m", "support", "左腿反跳高度", 100, "cm"),
        ("sldj_r_h_m", "support", "右腿反跳高度", 100, "cm"),
        ("dj45_h_m", "bounce", "45 厘米反跳高度", 100, "cm"),
        ("dj45_ft_s", "bounce", "45 厘米反跳腾空", 1000, "ms"),
        ("dj20_rsi_ft", "bounce", "20 厘米腾空 / 触地", 1, ""),
        ("dj60_rsi_ft", "bounce", "60 厘米腾空 / 触地", 1, ""),
        ("dj20_ct_s", "bounce", "20 厘米反跳触地", 1000, "ms"),
        ("dj60_ct_s", "bounce", "60 厘米反跳触地", 1000, "ms"),
    ):
        if _valid(n.get(key)):
            add(key, track, label, n[key] * scale, unit,
                bounds=["watch", 250] if key.endswith("_ct_s") else None)
    return result

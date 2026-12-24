"""
Deterministic Biomechanics Calculation, Data Governance, Three-Tier Fallback,
Dual Top-Level Risk Gates (Mahalanobis + Bayesian), 14-Subtype Boolean Matrix,
12-Archetype Coupling, Mass-Strength Exchange Rate, and ODE Tapering Engine.

Zero LLM guessing: every number, flag, and classification is mathematically traceable.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any
from datetime import date
from . import athlete_overview, history_filter, measurement_ratios, metric_contracts, reliability_stats, rule_registry, standards

_FLEX_DATE_RE = re.compile(
    r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T\s]+\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)


def parse_flexible_date(raw_val: Any) -> date:
    if raw_val is None or (isinstance(raw_val, str) and not raw_val.strip()):
        return date.today()
    s = str(raw_val).strip()
    m = _FLEX_DATE_RE.match(s)
    if not m:
        raise ValueError("测试日期无效，请使用年-月-日，例如 2026-12-16。")
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError as exc:
        raise ValueError("测试日期无效，请使用年-月-日，例如 2026-12-16。") from exc

import numpy as np
from scipy import optimize, stats

from .constants import (
    ARCHETYPE_CATALOG,
    G_ACCEL,
    MAHALANOBIS_CHI2_CRITICAL_95,
    MAHALANOBIS_CHI2_CRITICAL_99,
    MAHALANOBIS_HEALTHY_COV,
    MAHALANOBIS_HEALTHY_MU,
    NORM_LIBRARIES,
    SUBTYPE_CATALOG,
)


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or val == "":
        return default
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _ft_from_height_m(h_m: float) -> float:
    return math.sqrt(max(0.0, 8.0 * h_m / G_ACCEL))


def _height_m_from_ft(ft_s: float) -> float:
    return (G_ACCEL * (ft_s ** 2)) / 8.0


def _epley_1rm(weight_kg: float, reps: int = 1) -> float:
    if reps <= 1:
        return weight_kg
    return weight_kg * (1.0 + reps / 30.0)


# ---------------------------------------------------------------------------
# 1. API Schema Normalization & Unit Alignment Layer
# ---------------------------------------------------------------------------
def normalize_vendor_payload(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """
    Harmonizes heterogeneous force-plate inputs (Canonical, VALD ForceDecks,
    Hawkin Dynamics, Domestic Dual-Plate JSON/CSV) into canonical SI + standard keys.
    Returns (normalized_dict, alignment_log).
    """
    merged: dict[str, Any] = dict(raw)
    for k, v in raw.items():
        if isinstance(k, str):
            kl = k.strip().lower()
            if kl not in merged or merged[kl] in (None, ""):
                merged[kl] = v
    raw = merged
    log: list[str] = []
    vendor = str(raw.get("vendor", "canonical")).lower()

    def number(data, key):
        raw_value = data.get(key)
        if raw_value is None or (isinstance(raw_value, str) and not raw_value.strip()):
            return None
        value = _safe_float(raw_value)
        if isinstance(raw_value, bool) or value is None or abs(value) > 1e9:
            raise ValueError(f"{key} 请输入有限数字，按字段单位填写。没有测量请留空。")
        return value

    def repetitions(key):
        reps = pick(key, default=1.0)
        if reps < 1 or not reps.is_integer():
            raise ValueError(f"{key} 需要大于零的整数。")
        return int(reps)
    def pick(*keys: str, default: float | None = None) -> float | None:
        for k in keys:
            if k in raw and raw[k] is not None and raw[k] != "":
                v = number(raw, k)
                if v is not None:
                    return v
        return default

    bw_kg = pick("bw_kg", "BW_kg", "body_mass_kg", "systemWeightKg", "massKg", "mass_kg", "weight_kg")
    bw_n = pick("bw_n", "BW_N", "system_weight_n")
    if bw_kg is None and bw_n is not None:
        bw_kg = bw_n / G_ACCEL
        log.append(f"由静立重力 BW_N={bw_n:.1f}N 换算体重 BW_kg={bw_kg:.2f}kg")
    elif bw_kg is not None:
        bw_n = bw_kg * G_ACCEL
    else:
        raise ValueError("请提供实测体重 bw_kg 或静立重力 bw_n。")
    if bw_kg < 5 or bw_kg > 500:
        raise ValueError("请核对体重单位，需输入 kg。")

    # Barbell 1RM / 3-5RM Epley normalization
    sq_w = pick("sq_1rm", "SQ_1RM", "squat_kg", "squat")
    sq_reps = repetitions("sq_reps")
    if sq_w is not None and sq_reps > 1:
        est = _epley_1rm(sq_w, sq_reps)
        log.append(f"深蹲 {sq_w:.1f}kg×{sq_reps}RM 经 Epley 公式换算为 1RM={est:.1f}kg")
        sq_w = est

    dl_w = pick("dl_1rm", "DL_1RM", "deadlift_kg", "deadlift")
    dl_reps = repetitions("dl_reps")
    if dl_w is not None and dl_reps > 1:
        est = _epley_1rm(dl_w, dl_reps)
        log.append(f"硬拉 {dl_w:.1f}kg×{dl_reps}RM 经 Epley 公式换算为 1RM={est:.1f}kg")
        dl_w = est

    pc_w = pick("pc_1rm", "PC_1RM", "hang_clean_kg", "hangClean", "hc_1rm")
    pc_reps = repetitions("pc_reps")
    if pc_w is not None and pc_reps > 1:
        est = _epley_1rm(pc_w, pc_reps)
        log.append(f"悬挂高翻 {pc_w:.1f}kg×{pc_reps}RM 经 Epley 公式换算为 1RM={est:.1f}kg")
        pc_w = est

    # IMTP peak force: handle BW input, N total force, or Net force (VALD/Hawkin net flag)
    imtp_pf_n = pick("imtp_pf_n", "IMTP_PF", "imtpPeakForceN", "imtp_peak_force_n")
    imtp_pf_bw = pick("imtp_pf_bw", "imtpPeak", "imtp_rel")
    net_flag = raw.get("imtp_is_net_force", raw.get("isNetForce", vendor == "vald_net"))
    imtp_is_net = str(net_flag).strip().lower() in ("true", "yes", "1")
    if imtp_pf_n is not None:
        if imtp_is_net:
            orig = imtp_pf_n
            imtp_pf_n = imtp_pf_n + bw_n
            log.append(
                f"IMTP 口径对齐（{vendor}净力模式）：PF_IMTP = PF_net({orig:.1f}N) + BW_N({bw_n:.1f}N) = {imtp_pf_n:.1f}N"
            )
        imtp_pf_bw = imtp_pf_n / bw_n
    elif imtp_pf_bw is not None:
        imtp_pf_bw += int(imtp_is_net)
        imtp_pf_n = imtp_pf_bw * bw_n

    # IMTP 100ms, 250ms & RFD
    imtp_f100_n = pick("imtp_f100_n", "IMTP_F100", "forceAt100ms")
    imtp_f250_n = pick("imtp_f250_n", "IMTP_F250", "forceAt250ms")
    imtp_250_pct = pick("imtp_250_pct", "imtp250Pct", "eta_250")
    imtp_rfd = pick("imtp_rfd", "imtpRfd", "peakRfd")
    extra = standards.extra_inputs(raw, pick)
    extra.update(athlete_overview.inputs(pick, bw_n))
    extra["imtp_rfd_100"] = pick("imtp_rfd_100", "IMTP_RFD100")
    if imtp_is_net:
        for field in ("imtp_start_n", "imtp_f50_n", "imtp_f150_n", "imtp_f200_n"):
            if extra[field] is not None:
                extra[field] += bw_n
        if imtp_f100_n is not None:
            imtp_f100_n += bw_n
        if imtp_f250_n is not None:
            imtp_f250_n += bw_n
    if imtp_f100_n is not None and extra["imtp_start_n"] is None and extra["imtp_rfd_100"] is None:
        log.append("未录入 IMTP 发力起点总力，以静立 BW 近似，0–100 ms RFD 为估计值。")
    if imtp_pf_n:
        if imtp_f250_n is not None:
            imtp_250_pct = imtp_f250_n / imtp_pf_n * 100
        elif imtp_250_pct is not None:
            imtp_f250_n = imtp_pf_n * (imtp_250_pct / 100)

    # Respect explicit SI / cm / ms suffixes. Only unlabelled legacy aliases
    # allow the original unit inference.
    def physical(data, keys, small_unit, si_unit, factor, limit):
        for key in keys:
            x = number(data, key)
            if x is None:
                continue
            if key.endswith(small_unit) or key == "jumpHeightCm":
                return x / factor
            if key.endswith(si_unit):
                return x
            return x / factor if x > limit else x
        return None

    def height(*keys, data=raw):
        return physical(data, keys, "_cm", "_m", 100., 2.5)

    def seconds(*keys, data=raw):
        return physical(data, keys, "_ms", "_s", 1000., 5.)

    cmj_h_m = height("cmj_h_cm", "cmj_h_m", "CMJ_H", "cmjHeight", "jumpHeightCm")
    if extra["cmj_h_ft_cm"] is not None:
        if extra["cmj_height_method"] == "impulse" and extra["cmj_h_imp_cm"] is not None:
            cmj_h_m = extra["cmj_h_imp_cm"] / 100
        elif cmj_h_m is None or extra["cmj_height_method"] == "ft":
            cmj_h_m = extra["cmj_h_ft_cm"] / 100
            extra["cmj_height_method"] = "ft"
        elif extra["cmj_height_method"] == "unspecified":
            # Some vendors report a primary height and a different flight-time value.
            # Never label the primary value as FT solely because both fields exist.
            if math.isclose(cmj_h_m * 100, extra["cmj_h_ft_cm"], abs_tol=.01):
                extra["cmj_height_method"] = "ft"
            elif extra["cmj_h_imp_cm"] is not None and math.isclose(cmj_h_m * 100, extra["cmj_h_imp_cm"], abs_tol=.01):
                extra["cmj_height_method"] = "impulse"
    elif extra["cmj_height_method"] == "ft" and cmj_h_m is not None:
        extra["cmj_h_ft_cm"] = cmj_h_m * 100
    elif extra["cmj_h_imp_cm"] is not None and cmj_h_m is None:
        cmj_h_m = extra["cmj_h_imp_cm"] / 100
        extra["cmj_height_method"] = "impulse"
    cmj_pf_n = pick("cmj_pf_n", "CMJ_PF", "cmjPeakForceN")
    cmj_pf_bw = pick("cmj_pf_bw", "cmjPeak")
    if cmj_pf_n is not None:
        cmj_pf_bw = cmj_pf_n / bw_n
    elif cmj_pf_bw is not None:
        cmj_pf_n = cmj_pf_bw * bw_n

    cmj_ttt_s = seconds("cmj_ttt_ms", "cmj_ttt_s", "CMJ_TTT", "timeToTakeoff")
    cmj_asym_con = pick("cmj_asym_con", "cmj_asym_con_pct", "CMJ_ASYM_CON", "CMJ_ASYM")
    cmj_asym_ecc = pick("cmj_asym_ecc", "cmj_asym_ecc_pct", "CMJ_ASYM_ECC")
    cmj_ecc_pwr = pick("cmj_ecc_power", "CMJ_ECC_PWR", default=None)

    sj_h_m = height("sj_h_cm", "sj_h_m", "SJ_H", "sjHeight")
    sj_pf_n = pick("sj_pf_n", "SJ_PF")
    sj_rfd = pick("sj_rfd", "SJ_RFD")
    sj_pre_dip_pct = pick("sj_pre_dip_pct", "SJ_PRE_DIP_PCT", default=0.0) or 0.0

    # 30cm Drop Jump & High Box DJ (45cm) — RSI_FT / RSI_JH harmonization
    dj30_ct_s = seconds("dj30_ct_ms", "dj30_ct_s", "DJ30_CT", "dj30Ct")
    dj30_ft_s = seconds("dj30_ft_ms", "dj30_ft_s", "DJ30_FT")
    dj30_h_m = height("dj30_h_cm", "dj30_h_m", "DJ30_H")
    dj30_rsi_ft_in = pick("dj30_rsi_ft", "dj30Rsi", "DJ30_RSI_FT")
    dj30_rsi_jh_in = pick("dj30_rsi_jh", "DJ30_RSI_JH")

    if dj30_ct_s is not None and dj30_ct_s > 0:
        if dj30_ft_s is None and dj30_h_m is not None:
            dj30_ft_s = _ft_from_height_m(dj30_h_m)
            log.append(f"DJ30 仅有高度 H={dj30_h_m*100:.1f}cm，按 FT=√(8H/g) 换算 FT={dj30_ft_s*1000:.1f}ms 对齐 RSI_FT 口径")
        elif dj30_ft_s is None and dj30_rsi_ft_in is not None:
            dj30_ft_s = dj30_rsi_ft_in * dj30_ct_s
            dj30_h_m = _height_m_from_ft(dj30_ft_s)
        elif dj30_ft_s is None and dj30_rsi_jh_in is not None:
            dj30_h_m = dj30_rsi_jh_in * dj30_ct_s
            dj30_ft_s = _ft_from_height_m(dj30_h_m)
            log.append(
                f"DJ30 源口径为 RSI_JH={dj30_rsi_jh_in:.2f} (H/CT)，已自动换算并保留双口径 RSI_FT={dj30_ft_s/dj30_ct_s:.2f}"
            )
        elif dj30_ft_s is not None and dj30_h_m is None:
            dj30_h_m = _height_m_from_ft(dj30_ft_s)

    # 45cm / High-box DJ
    dj45_ct_s = seconds("dj45_ct_ms", "dj45_ct_s", "DJ45_CT")
    dj45_ft_s = seconds("dj45_ft_ms", "dj45_ft_s", "DJ45_FT")
    dj45_h_m = height("dj45_h_cm", "dj45_h_m", "DJ45_H")
    dj45_rsi_ft_in = pick("dj45_rsi_ft", "dj45Rsi", "DJ45_RSI_FT")

    dj45_jh = pick("dj45_rsi_jh", "DJ45_RSI_JH")
    if dj45_h_m is None and dj45_jh is not None and dj45_ct_s:
        dj45_h_m = dj45_jh * dj45_ct_s
    if dj45_ct_s is None and dj45_rsi_ft_in is not None:
        log.append("45 cm DJ 缺少 CT，仅保留所报 FT/CT，不推算箱高曲线或 H/CT。")
    if dj45_ct_s is not None and dj45_ct_s > 0:
        if dj45_ft_s is None and dj45_h_m is not None:
            dj45_ft_s = _ft_from_height_m(dj45_h_m)
        elif dj45_ft_s is None and dj45_rsi_ft_in is not None:
            dj45_ft_s = dj45_rsi_ft_in * dj45_ct_s
            dj45_h_m = _height_m_from_ft(dj45_ft_s)
        elif dj45_ft_s is not None and dj45_h_m is None:
            dj45_h_m = _height_m_from_ft(dj45_ft_s)

    # Single-leg Drop Jump (Akimbo) L & R
    sl_l_h = height("sldj_l_h_cm", "sldj_l_h_m", "SLDJ_L_H")
    sl_l_ct = seconds("sldj_l_ct_ms", "sldj_l_ct_s", "SLDJ_L_CT")
    sl_l_ft = seconds("sldj_l_ft_ms", "sldj_l_ft_s", "SLDJ_L_FT")
    sl_r_h = height("sldj_r_h_cm", "sldj_r_h_m", "SLDJ_R_H")
    sl_r_ct = seconds("sldj_r_ct_ms", "sldj_r_ct_s", "SLDJ_R_CT")
    sl_r_ft = seconds("sldj_r_ft_ms", "sldj_r_ft_s", "SLDJ_R_FT")

    if sl_l_ft is None and sl_l_h is not None:
        sl_l_ft = _ft_from_height_m(sl_l_h)
    elif sl_l_h is None and sl_l_ft is not None:
        sl_l_h = _height_m_from_ft(sl_l_ft)
    if sl_r_ft is None and sl_r_h is not None:
        sl_r_ft = _ft_from_height_m(sl_r_h)
    elif sl_r_h is None and sl_r_ft is not None:
        sl_r_h = _height_m_from_ft(sl_r_ft)

    # Support shorthand sl_asym override (e.g., interactive sandbox slider)
    sl_asym_override = pick("sl_asym_override")

    # Ten rebound contacts, excluding the initial CMJ before these contacts.
    # Supports JSON array, JSON string in CSV cell, or flat CSV columns hop1_ct_ms..hop10_ct_ms + hop1_ft_ms/hop1_h_cm.
    hop10_raw = raw.get("hop10_hops")
    if isinstance(hop10_raw, str):
        hop10_str = hop10_raw.strip()
        if hop10_str:
            try:
                parsed_hops = json.loads(hop10_str)
            except json.JSONDecodeError as exc:
                raise ValueError("hop10_hops 需为有效的 JSON 数组，或使用 hop1_ct_ms..hop10_ct_ms 扁平列。") from exc
            if not isinstance(parsed_hops, list):
                raise ValueError("hop10_hops 需为包含 10 次反跳对象的数组。")
            hop10_raw = parsed_hops
        else:
            hop10_raw = None
    if not hop10_raw:
        flat_hops = []
        any_flat_hop = False
        for i in range(1, 11):
            item_i: dict[str, Any] = {}
            for suffix in ("ct_ms", "ct_s", "ft_ms", "ft_s", "h_cm", "h_m"):
                col_k = f"hop{i}_{suffix}"
                if col_k in raw and raw[col_k] not in (None, ""):
                    any_flat_hop = True
                    item_i[suffix] = raw[col_k]
            if item_i:
                flat_hops.append(item_i)
        if any_flat_hop:
            hop10_raw = flat_hops
    hop10_list = None
    if isinstance(hop10_raw, list) and len(hop10_raw) == 10:
        hop10_list = []
        for idx, item in enumerate(hop10_raw, start=1):
            if not isinstance(item, dict):
                continue
            ct_i = seconds("ct_s", "ct_ms", data=item)
            ft_i = seconds("ft_s", "ft_ms", data=item)
            h_i = height("h_m", "h_cm", data=item)
            if ct_i and ct_i > 0:
                if ft_i is None and h_i is not None:
                    ft_i = _ft_from_height_m(h_i)
                elif h_i is None and ft_i is not None:
                    h_i = _height_m_from_ft(ft_i)
                if ft_i and h_i and ft_i > 0 and h_i > 0:
                    hop10_list.append({"hop": idx, "ct_s": ct_i, "ft_s": ft_i, "h_m": h_i})
    if hop10_raw and len(hop10_list or []) != 10:
        log.append("十连跳需 10 个有效反跳，启动跳另计。未生成 10/5 指标。")
        hop10_list = None

    # 30cm Landing TTS
    tts_30_s = seconds("tts_30_ms", "tts_30_s", "TTS_30", "tts")
    land_pf_bw = pick("land_pf_bw", "LAND_PF_BW")
    land_pf_n = pick("land_pf_n", "LAND_PF")
    if land_pf_n is not None:
        land_pf_bw = land_pf_n / bw_n
    elif land_pf_bw is not None:
        land_pf_n = land_pf_bw * bw_n
    tts_asym = pick("tts_asym", "TTS_ASYM", default=None)
    tts_stable_end = raw.get("tts_stable_end", True)
    if isinstance(tts_stable_end, str):
        tts_stable_end = tts_stable_end.lower() not in ("false", "0", "no")

    raw_date = raw.get("test_date") if raw.get("test_date") not in (None, "") else (
        raw.get("testdate") if raw.get("testdate") not in (None, "") else raw.get("date")
    )
    test_date = parse_flexible_date(raw_date)
    raw_pos = raw.get("sport_position") if raw.get("sport_position") not in (None, "") else (
        raw.get("sportposition") if raw.get("sportposition") not in (None, "") else raw.get("position")
    )
    if not isinstance(raw_pos or "general", str):
        raise ValueError("专项位置应为文本。")
    raw_sex_in = raw.get("sex") if raw.get("sex") not in (None, "") else raw.get("gender")
    sex = standards.normalize_sex(raw_sex_in)
    normalized = {
        "vendor": vendor,
        "sex": sex,
        **extra,
        "test_date": test_date.isoformat(),
        "sport_position": (raw_pos or "general").strip() or "general",
        "dj30_rsi_ft": dj30_rsi_ft_in, "dj30_rsi_jh": dj30_rsi_jh_in,
        "dj45_rsi_ft": dj45_rsi_ft_in, "dj45_rsi_jh": dj45_jh,
        "sdi_10_pct": pick("sdi_10_pct", "sdi"),
        "bw_kg": round(bw_kg, 2),
        "bw_n": round(bw_n, 2),
        "sq_1rm": sq_w,
        "dl_1rm": dl_w,
        "pc_1rm": pc_w,
        "imtp_pf_n": imtp_pf_n,
        "imtp_pf_bw": imtp_pf_bw,
        "imtp_f100_n": imtp_f100_n,
        "imtp_f250_n": imtp_f250_n,
        "imtp_250_pct": imtp_250_pct,
        "imtp_rfd": imtp_rfd,
        "cmj_h_m": cmj_h_m,
        "cmj_pf_n": cmj_pf_n,
        "cmj_pf_bw": cmj_pf_bw,
        "cmj_ttt_s": cmj_ttt_s,
        "cmj_asym_con": cmj_asym_con,
        "cmj_asym_ecc": cmj_asym_ecc,
        "cmj_ecc_power": cmj_ecc_pwr,
        "sj_h_m": sj_h_m,
        "sj_pf_n": sj_pf_n,
        "sj_rfd": sj_rfd,
        "sj_pre_dip_pct": sj_pre_dip_pct,
        "dj30_h_m": dj30_h_m,
        "dj30_ct_s": dj30_ct_s,
        "dj30_ft_s": dj30_ft_s,
        "dj45_h_m": dj45_h_m,
        "dj45_ct_s": dj45_ct_s,
        "dj45_ft_s": dj45_ft_s,
        "dj20_rsi_ft": pick("dj20_rsi_ft"),
        "dj20_ct_s": seconds("dj20_ct_ms", "dj20_ct_s"),
        "dj60_rsi_ft": pick("dj60_rsi_ft"),
        "dj60_ct_s": seconds("dj60_ct_ms", "dj60_ct_s"),
        "sldj_l_h_m": sl_l_h,
        "sldj_l_ct_s": sl_l_ct,
        "sldj_l_ft_s": sl_l_ft,
        "sldj_r_h_m": sl_r_h,
        "sldj_r_ct_s": sl_r_ct,
        "sldj_r_ft_s": sl_r_ft,
        "sl_asym_override": sl_asym_override,
        "hop10_hops": hop10_list,
        "hop10_reconstructed": False,
        "tts_30_s": tts_30_s,
        "land_pf_n": land_pf_n,
        "land_pf_bw": land_pf_bw,
        "tts_asym": tts_asym,
        "tts_stable_end": bool(tts_stable_end),
        "session_rpe": pick("session_rpe"),
        "vbt_velocity_loss_pct": pick("vbt_velocity_loss_pct"),
    }
    return normalized, log


# ---------------------------------------------------------------------------
# 2. Physiological Dirty Data Gate (Hard Rejection & Quality Audit)
# ---------------------------------------------------------------------------
def validate_dirty_data(norm: dict[str, Any]) -> dict[str, Any]:
    """
    Runs strict deterministic biomechanical integrity checks prior to ingestion.
    Returns { passed: bool, errors: [...], warnings: [...] }.
    """
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    bw_kg = norm["bw_kg"]
    bw_n = norm["bw_n"]

    errors.extend(standards.validate(norm))
    errors.extend(athlete_overview.validate(norm))
    if bw_kg < 20.0 or bw_kg > 180.0:
        errors.append({
            "code": "GATE_BW_RANGE",
            "field": "bw_kg",
            "message": f"体重 {bw_kg:.1f}kg 超出有效测量区间 [20, 180]kg，请核查力台归零标定。",
        })
    elif bw_kg < 35.0 or bw_kg > 165.0:
        warnings.append({
            "code": "WARN_BW_EXTREME",
            "field": "bw_kg",
            "message": f"体重 {bw_kg:.1f}kg 处于青少年或大级别运动员区间，请结合年龄段解读常模。",
        })

    # Rule 1: SJ height > CMJ height
    #   - Waveform-verified SJ (no pre-dip) or modest +1.5..+3.5cm gap -> soft warning (preserve real athlete data!)
    #   - Unverified summary input with >3.5cm inversion -> hard review block (likely pre-dip cheat or swapped columns)
    cmj_h = norm.get("cmj_h_m")
    sj_h = norm.get("sj_h_m")
    if norm["cmj_protocol"] != "single" and cmj_h is not None and sj_h is not None:
        diff_cm = (sj_h - cmj_h) * 100.0
        waveform_verified_sj = (norm.get("vendor") == "dual_plate_partner") and (norm.get("sj_qc_status") == "valid")
        if diff_cm > 3.5 and not waveform_verified_sj:
            errors.append({
                "code": "GATE_SJ_EXCEEDS_CMJ",
                "field": "sj_h_m",
                "message": (
                    f"SJ 高度 ({sj_h*100:.1f}cm) 反超 CMJ ({cmj_h*100:.1f}cm) 达 +{diff_cm:.1f}cm (>3.5cm 复核线)，"
                    "请核对 SJ 静止起动、摆臂协议和数据顺序。"
                ),
            })
        elif diff_cm > 1.5:
            warnings.append({
                "code": "WARN_SJ_EXCEEDS_CMJ",
                "field": "sj_h_m",
                "message": (
                    f"SJ 高度 ({sj_h*100:.1f}cm) 略高于 CMJ ({cmj_h*100:.1f}cm) +{diff_cm:.1f}cm，"
                    "提示下蹲节奏偏慢或静止起动占优，已保留记录供复核。"
                ),
            })

    # Rule 2: SJ unweighting dip > 5% BW
    if (norm.get("sj_pre_dip_pct") or 0.0) > 5.0:
        errors.append({
            "code": "GATE_SJ_PREDIP_WAVE",
            "field": "sj_pre_dip_pct",
            "message": (
                f"SJ 起跳前检测到 {norm['sj_pre_dip_pct']:.1f}% BW 反向卸载波谷 (>5% BW 阈值)，"
                "可能存在反向动作，请复核波形后重新测试。"
            ),
        })

    # Rule 3: IMTP physical floor vs Squat 1RM advisory check
    #   - Hard-block ONLY when IMTP total peak <= 1.05*BW (physically impossible / forgot to add BW net-force)
    #   - Soft-warn when IMTP < theoretical squat system load (common in grip-limited youth/female athletes!)
    imtp_pf_n = norm.get("imtp_pf_n")
    sq_1rm = norm.get("sq_1rm")
    if imtp_pf_n is not None and imtp_pf_n <= bw_n * 1.05:
        errors.append({
            "code": "GATE_IMTP_BELOW_BW",
            "field": "imtp_pf_n",
            "message": (
                f"IMTP 峰值总力 ({imtp_pf_n:.0f}N) 未超过静立体重力 ({bw_n:.0f}N)，"
                "请检查是否误填净力（未加回体重）或力台未正常触发。"
            ),
        })
    elif imtp_pf_n is not None and sq_1rm is not None:
        theo_lower_n = (sq_1rm + bw_kg) * G_ACCEL * 1.02
        if imtp_pf_n < theo_lower_n:
            warnings.append({
                "code": "WARN_IMTP_BELOW_SQ_BOUND",
                "field": "imtp_pf_n",
                "message": (
                    f"IMTP 峰值总力 ({imtp_pf_n:.0f}N / {imtp_pf_n/bw_n:.2f}BW) 低于深蹲 1RM ({sq_1rm:.0f}kg) 理论参考 "
                    f"({theo_lower_n:.0f}N)，可能受握力限制或深蹲口径差异，已保留记录供复核。"
                ),
            })

    # Rule 4: Landing TTS terminal stability check
    if norm.get("tts_30_s") is not None and not norm.get("tts_stable_end", True):
        errors.append({
            "code": "GATE_TTS_UNSTABLE_END",
            "field": "tts_stable_end",
            "message": "30cm 落地测试末端未连续 500ms 稳定在 [0.95BW, 1.05BW] 基线通道内，判定当次落地试跳无效。",
        })

    # Rule 5: Contact time & peak force — hard-block only physically impossible sensor faults;
    # keep slow/low-force rehab & beginner records with clear advisory warnings!
    dj30_ct = norm.get("dj30_ct_s")
    if dj30_ct is not None:
        if dj30_ct < 0.045 or dj30_ct > 1.500:
            errors.append({
                "code": "GATE_DJ30_CT_PHYS",
                "field": "dj30_ct_s",
                "message": f"30cm 跌落跳触地时间 {dj30_ct*1000:.0f}ms 超出传感器有效范围 [45ms, 1500ms]，请检查触发点。",
            })
        elif dj30_ct > 0.600:
            warnings.append({
                "code": "WARN_DJ30_CT_SLOW",
                "field": "dj30_ct_s",
                "message": f"30cm 跌落跳触地时间 {dj30_ct*1000:.0f}ms (>600ms) 偏慢，已转为慢速下蹲反跳模式，记录已保留。",
            })

    cmj_pf_bw = norm.get("cmj_pf_bw")
    if cmj_pf_bw is not None:
        if cmj_pf_bw < 1.02 or cmj_pf_bw > 8.00:
            errors.append({
                "code": "GATE_CMJ_PF_PHYS",
                "field": "cmj_pf_bw",
                "message": f"CMJ 相对峰值力 {cmj_pf_bw:.2f}BW 超出合理物理边界 [1.02, 8.00]BW。",
            })
        elif cmj_pf_bw < 1.35:
            warnings.append({
                "code": "WARN_CMJ_PF_LOW",
                "field": "cmj_pf_bw",
                "message": f"CMJ 相对峰值力 {cmj_pf_bw:.2f}BW 偏低（常见于康复初期、青少年或未全力起跳），记录已保留。",
            })

    # Advisory warnings (do not block ingestion)
    if norm.get("imtp_250_pct") is not None and norm["imtp_250_pct"] > 100.0:
        warnings.append({
            "code": "WARN_ETA250_CAP",
            "field": "imtp_250_pct",
            "message": "250ms 力值超过峰值力，已按 100% 截断。",
        })
    if norm.get("cmj_ttt_s") is not None and norm["cmj_ttt_s"] > 1.35:
        warnings.append({
            "code": "WARN_TTT_LONG",
            "field": "cmj_ttt_s",
            "message": f"CMJ 起跳总耗时 {norm['cmj_ttt_s']*1000:.0f}ms 显著偏长，请确认静立起始检测未被提前触发。",
        })

    eur_pair_check = measurement_ratios.evaluate_eur_pair(norm)
    if eur_pair_check["warning"] is not None:
        warnings.append(eur_pair_check["warning"])

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# 3. Three-Tier Fallback Classification (L1 / L2 / L3)
# ---------------------------------------------------------------------------
def determine_fallback_tier(norm: dict[str, Any]) -> dict[str, Any]:
    has_imtp = norm.get("imtp_pf_bw") is not None
    has_barbell = norm.get("sq_1rm") is not None or norm.get("dl_1rm") is not None
    has_cmj = norm.get("cmj_h_m") is not None or standards.mrsi(norm) is not None
    has_sj = norm.get("sj_h_m") is not None
    has_dj30 = norm.get("dj30_ct_s") is not None and norm.get("dj30_ft_s") is not None
    has_sldj = norm.get("sldj_l_ct_s") is not None and norm.get("sldj_r_ct_s") is not None
    has_hop10 = bool(norm.get("hop10_hops")) or norm.get("sdi_10_pct") is not None
    has_tts = norm.get("tts_30_s") is not None

    missing: list[str] = []
    if not has_imtp:
        missing.append("IMTP")
    if not has_barbell:
        missing.append("重训三项(深蹲/硬拉/高翻)")
    if not has_cmj:
        missing.append("CMJ")
    if not has_sj:
        missing.append("SJ")
    if not has_dj30:
        missing.append("30cm跌落跳")
    if not has_sldj:
        missing.append("单腿叉腰跌落跳")
    if not has_hop10:
        missing.append("十连跳(叉腰)")
    if not has_tts:
        missing.append("30cm落地TTS")

    # L1: Full lab suite (IMTP + core jumps + barbell)
    if has_imtp and has_barbell and has_cmj and has_sj and has_dj30 and has_hop10:
        return {
            "tier": "L1",
            "label": "L1 多项综合评测",
            "description": "按已测项目计算，SDI 汇总值不生成逐跳数据。缺测项目见清单。",
            "proxy_imtp_used": False,
            "missing_modules": missing,
        }

    # L3: In-season high-frequency monitoring (only CMJ and/or 10-Hop, missing barbell & IMTP & SJ)
    if (has_cmj or has_hop10) and not has_imtp and not has_barbell and not has_sj:
        return {
            "tier": "L3",
            "label": "L3 赛季高频监控级",
            "description": "仅录入 CMJ / 十连跳日常监控数据：冻结宏观周期定型，切入贝叶斯就绪度（Readiness）微调模式，仅输出周容量与强度系数。",
            "proxy_imtp_used": False,
            "missing_modules": missing,
        }

    # L2: Field standard (missing IMTP or 10-Hop or some modules, fallback to barbell strength proxy & 5D-24 subtype)
    proxy_used = (not has_imtp) and has_barbell
    return {
        "tier": "L2",
        "label": "L2 场地常规级",
        "description": (
            "缺少 IMTP 或十连跳模块：已自动以深蹲/硬拉相对力量线性回归代理最大产力轴，并映射至 5 维 24 亚型底座引擎保障照常出课表。"
            if proxy_used
            else "部分测试模块缺省：已启用场地常规级降级映射（5 维 24 亚型兼容模式），未实测维度保持透明缺省标注。"
        ),
        "proxy_imtp_used": proxy_used,
        "missing_modules": missing,
    }


# ---------------------------------------------------------------------------
# 4. Main Biomechanical Computation Engine
# ---------------------------------------------------------------------------
def derive_metrics(norm, tier_info, alignment_log):
    """Shared by historical and current sessions without running any classifiers."""

    bw_kg = norm["bw_kg"]
    bw_n = norm["bw_n"]

    # --- Derived Group 1: Relative Strength & IMTP Proxy ---
    sq_rel = (norm["sq_1rm"] / bw_kg) if norm["sq_1rm"] is not None else None
    dl_rel = (norm["dl_1rm"] / bw_kg) if norm["dl_1rm"] is not None else None
    pc_rel = (norm["pc_1rm"] / bw_kg) if norm["pc_1rm"] is not None else None
    snatch_equiv_kg = (norm["pc_1rm"] * 0.60) if norm["pc_1rm"] is not None else None

    imtp_rel = norm["imtp_pf_bw"]
    imtp_pf_n = norm["imtp_pf_n"]
    imtp_is_proxy = False
    if imtp_rel is None and tier_info["proxy_imtp_used"]:
        # Empirical regression proxy (explicitly marked, never disguised as measured!)
        if sq_rel is not None:
            imtp_rel = round(1.62 * sq_rel + 1.65, 2)
            imtp_pf_n = imtp_rel * bw_n
            imtp_is_proxy = True
            alignment_log.append(
                f"[L2 降级代理] IMTP 缺省，依据深蹲相对力量 SQ_rel={sq_rel:.2f}BW 回归代理 IMTP_rel≈{imtp_rel:.2f}BW"
            )
        elif dl_rel is not None:
            imtp_rel = round(1.32 * dl_rel + 1.72, 2)
            imtp_pf_n = imtp_rel * bw_n
            imtp_is_proxy = True
            alignment_log.append(
                f"[L2 降级代理] IMTP 缺省，依据硬拉相对力量 DL_rel={dl_rel:.2f}BW 回归代理 IMTP_rel≈{imtp_rel:.2f}BW"
            )

    # --- Derived Group 2: DSI, PCR/BCR, APR, H/K ---
    cmj_pf_bw = norm["cmj_pf_bw"]
    cmj_pf_n = norm["cmj_pf_n"]
    dsi = (cmj_pf_n / imtp_pf_n) if (cmj_pf_n and imtp_pf_n and imtp_pf_n > 0) else None
    pcr = (norm["pc_1rm"] / norm["sq_1rm"]) if (norm["pc_1rm"] and norm["sq_1rm"]) else None
    apr = (norm["sq_1rm"] / norm["dl_1rm"]) if (norm["sq_1rm"] and norm["dl_1rm"]) else None
    hk_ratio = (norm["dl_1rm"] / norm["sq_1rm"]) if (norm["dl_1rm"] and norm["sq_1rm"]) else None

    # --- Derived Group 3: Early Ignition EFR_100, eta_250, RFD, SSI ---
    efr_100 = (norm["imtp_f100_n"] / imtp_pf_n) if (norm["imtp_f100_n"] and imtp_pf_n and not imtp_is_proxy) else None
    eta_250 = min(100.0, norm["imtp_250_pct"]) if norm["imtp_250_pct"] is not None else None
    rfd_peak = norm["imtp_rfd"]
    sj_h_cm = (norm["sj_h_m"] * 100.0) if norm["sj_h_m"] is not None else None
    cmj_h_cm = (norm["cmj_h_m"] * 100.0) if norm["cmj_h_m"] is not None else None
    ssi = (sj_h_cm / (sq_rel * 20.0)) if (sj_h_cm is not None and sq_rel and sq_rel > 0) else None

    # --- Derived Group 4: Slow SSC (EUR, RSI_mod) via shared single-source EUR validator ---
    eur_eval = measurement_ratios.evaluate_eur_pair(norm)
    eur = eur_eval["eur"]
    eur_legacy_ref = eur_eval["eur_legacy_ref"]
    eur_device_raw_ref = eur_eval["eur_device_raw_ref"]
    cmj_ttt_s = norm["cmj_ttt_s"]
    mrsi_split = standards.mrsi_by_method(norm)
    rsi_mod = mrsi_split["rsi_mod"]
    rsi_mod_ft = mrsi_split["rsi_mod_ft"]
    rsi_mod_imp = mrsi_split["rsi_mod_imp"]
    reported_rsi_mod = mrsi_split["reported_rsi_mod"]

    # --- Derived Group 5: 30cm DJ & High-box DJ (RSI_FT, RSI_JH, ETI, Gamma_DJ, Delta_RSI_drop) ---
    dj30_ct_s = norm["dj30_ct_s"]
    dj30_ft_s = norm["dj30_ft_s"]
    dj30_h_m = norm["dj30_h_m"]
    dj30_rsi_ft = (dj30_ft_s / dj30_ct_s) if (dj30_ft_s and dj30_ct_s and dj30_ct_s > 0) else norm["dj30_rsi_ft"]
    dj30_rsi_jh = (dj30_h_m / dj30_ct_s) if (dj30_h_m and dj30_ct_s and dj30_ct_s > 0) else norm["dj30_rsi_jh"]
    eti = (dj30_h_m / norm["cmj_h_m"]) if (dj30_h_m and norm["cmj_h_m"] and norm["cmj_h_m"] > 0) else None

    dj45_ct_s = norm["dj45_ct_s"]
    dj45_ft_s = norm["dj45_ft_s"]
    dj45_h_m = norm["dj45_h_m"]
    dj45_rsi_ft = (dj45_ft_s / dj45_ct_s) if (dj45_ft_s and dj45_ct_s and dj45_ct_s > 0) else norm["dj45_rsi_ft"]
    dj45_rsi_jh = dj45_h_m / dj45_ct_s if dj45_h_m and dj45_ct_s else norm["dj45_rsi_jh"]
    gamma_dj = (dj45_rsi_ft / dj30_rsi_ft) if (dj45_rsi_ft and dj30_rsi_ft and dj30_rsi_ft > 0) else None
    delta_rsi_drop = ((dj45_rsi_ft - dj30_rsi_ft) / dj30_rsi_ft) if (dj45_rsi_ft and dj30_rsi_ft) else None
    delta_ct_ms = ((dj45_ct_s - dj30_ct_s) * 1000.0) if (dj45_ct_s and dj30_ct_s) else None

    # --- Derived Group 6: 10-Hop Akimbo Spring-Mass Stiffness & Decay ---
    hop10_metrics = _compute_hop10_metrics(norm.get("hop10_hops"), bw_kg, bw_n, eur)
    if not hop10_metrics["available"]:
        hop10_metrics["sdi_10_pct"] = norm["sdi_10_pct"]

    # --- Derived Group 7: Single-Leg Akimbo DJ (UBR, USR, BLD, R-BLD, ILA) ---
    sl_l_rsi = (norm["sldj_l_ft_s"] / norm["sldj_l_ct_s"]) if (norm["sldj_l_ft_s"] and norm["sldj_l_ct_s"]) else None
    sl_r_rsi = (norm["sldj_r_ft_s"] / norm["sldj_r_ct_s"]) if (norm["sldj_r_ft_s"] and norm["sldj_r_ct_s"]) else None

    # Apply interactive sandbox sl_asym_override cleanly if provided
    if norm.get("sl_asym_override") is not None and sl_l_rsi is not None and sl_r_rsi is not None:
        dom = max(sl_l_rsi, sl_r_rsi)
        target_asym = max(0.0, min(40.0, float(norm["sl_asym_override"])))
        weak = dom * (1.0 - target_asym / 100.0)
        if sl_l_rsi >= sl_r_rsi:
            sl_r_rsi = weak
            if norm.get("sldj_l_ct_s") and norm.get("sldj_r_ct_s"):
                norm["sldj_r_ct_s"] = max(norm["sldj_l_ct_s"], norm["sldj_l_ct_s"] * (1.0 + target_asym / 85.0))
                norm["sldj_r_ft_s"] = sl_r_rsi * norm["sldj_r_ct_s"]
                norm["sldj_r_h_m"] = _height_m_from_ft(norm["sldj_r_ft_s"])
        else:
            sl_l_rsi = weak
            if norm.get("sldj_l_ct_s") and norm.get("sldj_r_ct_s"):
                norm["sldj_l_ct_s"] = max(norm["sldj_r_ct_s"], norm["sldj_r_ct_s"] * (1.0 + target_asym / 85.0))
                norm["sldj_l_ft_s"] = sl_l_rsi * norm["sldj_l_ct_s"]
                norm["sldj_l_h_m"] = _height_m_from_ft(norm["sldj_l_ft_s"])

    sl_h_l = norm["sldj_l_h_m"]
    sl_h_r = norm["sldj_r_h_m"]
    sl_ct_l = norm["sldj_l_ct_s"]
    sl_ct_r = norm["sldj_r_ct_s"]

    ubr_rsi = (((sl_l_rsi + sl_r_rsi) / 2.0) / dj30_rsi_ft) if (sl_l_rsi and sl_r_rsi and dj30_rsi_ft) else None
    usr = (min(sl_l_rsi, sl_r_rsi) / dj30_rsi_ft) if (sl_l_rsi and sl_r_rsi and dj30_rsi_ft) else None
    bld_h_pct = (
        ((dj30_h_m - (sl_h_l + sl_h_r)) / (sl_h_l + sl_h_r)) * 100.0
        if (dj30_h_m and sl_h_l and sl_h_r and (sl_h_l + sl_h_r) > 0)
        else None
    )
    r_bld = (1.0 - dj30_rsi_ft / (sl_l_rsi + sl_r_rsi)) if (dj30_rsi_ft and sl_l_rsi and sl_r_rsi) else None
    ila_rsi_pct = (
        (abs(sl_l_rsi - sl_r_rsi) / max(sl_l_rsi, sl_r_rsi)) * 100.0 if (sl_l_rsi and sl_r_rsi) else None
    )
    ila_rsi_signed = (
        ((sl_l_rsi - sl_r_rsi) / max(sl_l_rsi, sl_r_rsi)) * 100.0 if (sl_l_rsi and sl_r_rsi) else None
    )
    ila_h_pct = (abs(sl_h_l - sl_h_r) / max(sl_h_l, sl_h_r)) * 100.0 if (sl_h_l and sl_h_r) else None
    sl_ct_mean_s = ((sl_ct_l + sl_ct_r) / 2.0) if (sl_ct_l and sl_ct_r) else None
    sl_ct_diff_ms = (abs(sl_ct_l - sl_ct_r) * 1000.0) if (sl_ct_l and sl_ct_r) else None
    weak_side = (
        "待测"
        if not (sl_l_rsi and sl_r_rsi)
        else ("双侧均衡" if math.isclose(sl_l_rsi, sl_r_rsi, rel_tol=1e-6, abs_tol=1e-6) else ("右侧(R)" if sl_l_rsi > sl_r_rsi else "左侧(L)"))
    )

    # --- Derived Group 8: Landing Control TTS ---
    tts_30_s = norm["tts_30_s"]
    tts_30_ms = (tts_30_s * 1000.0) if tts_30_s is not None else None
    land_pf_bw = norm["land_pf_bw"]
    tts_asym = norm["tts_asym"]
    cmj_asym_con = norm["cmj_asym_con"]
    cmj_asym_ecc = norm["cmj_asym_ecc"]

    # Pack all derived values cleanly
    derived = {
        "bw_kg": round(bw_kg, 2),
        "bw_n": round(bw_n, 1),
        "sq_rel": _r(sq_rel, 10),
        "dl_rel": _r(dl_rel, 2),
        "pc_rel": _r(pc_rel, 8),
        "snatch_equiv_kg": _r(snatch_equiv_kg, 1),
        "imtp_rel": _r(imtp_rel, 10),
        "imtp_pf_n": _r(imtp_pf_n, 1),
        "imtp_is_proxy": imtp_is_proxy,
        "dsi": _r(dsi, 10),
        "pcr": _r(pcr, 3),
        "bcr": _r(pcr, 3),
        "apr": _r(apr, 3),
        "hk_ratio": _r(hk_ratio, 3),
        "efr_100": _r(efr_100, 3),
        "eta_250": _r(eta_250, 1),
        "rfd_peak": _r(rfd_peak, 0),
        "ssi": _r(ssi, 3),
        "cmj_h_cm": _r(cmj_h_cm, 10),
        "cmj_pf_bw": _r(cmj_pf_bw, 10),
        "cmj_ttt_ms": _r(cmj_ttt_s * 1000.0 if cmj_ttt_s else None, 0),
        "cmj_asym_con": _r(cmj_asym_con, 10),
        "cmj_asym_ecc": _r(cmj_asym_ecc, 10),
        "sj_h_cm": _r(sj_h_cm, 10),
        "eur": _r(eur, 10),
        "standard_impulse_eur": _r(eur_eval["standard_impulse_eur"], 10),
        "eur_method": eur_eval["meta"].get("method"),
        "eur_status": eur_eval["meta"].get("reason") or eur_eval["meta"].get("status"),
        "eur_legacy_ref": _r(eur_legacy_ref, 10),
        "eur_device_raw_ref": _r(eur_device_raw_ref, 10),
        "rsi_mod": _r(rsi_mod, 10),
        "cmj_rsi_mod_ft": _r(rsi_mod_ft, 10),
        "cmj_rsi_mod_imp": _r(rsi_mod_imp, 10),
        "reported_rsi_mod": _r(reported_rsi_mod, 10),
        "metric_contract_version": metric_contracts.METRIC_CONTRACT_VERSION,
        "dj30_h_cm": _r(dj30_h_m * 100.0 if dj30_h_m else None, 1),
        "dj30_ct_ms": _r(dj30_ct_s * 1000.0 if dj30_ct_s else None, 1),
        "dj30_ft_ms": _r(dj30_ft_s * 1000.0 if dj30_ft_s else None, 1),
        "dj30_rsi_ft": _r(dj30_rsi_ft, 10),
        "dj30_rsi_jh": _r(dj30_rsi_jh, 10),
        "eti": _r(eti, 3),
        "dj45_rsi_ft": _r(dj45_rsi_ft, 10),
        "dj45_rsi_jh": _r(dj45_rsi_jh, 10),
        "dj45_ct_ms": _r(dj45_ct_s * 1000.0 if dj45_ct_s else None, 1),
        "gamma_dj": _r(gamma_dj, 3),
        "delta_rsi_drop_pct": _r(delta_rsi_drop * 100.0 if delta_rsi_drop is not None else None, 1),
        "delta_ct_ms": _r(delta_ct_ms, 1),
        "rsi_10_5": hop10_metrics["rsi_10_5"],
        "rsi_hops_2_4": hop10_metrics["rsi_hops_2_4"],
        "k_vert_nm": hop10_metrics["k_vert_nm"],
        "k_rel": hop10_metrics["k_rel"],
        "k_kn_m_kg": hop10_metrics["k_kn_m_kg"],
        "scr": hop10_metrics["scr"],
        "rfi_10_pct": hop10_metrics["rfi_10_pct"],
        "sdi_10_pct": hop10_metrics["sdi_10_pct"],
        "hop10_ct_gt250_count": hop10_metrics["ct_gt250_count"],
        "hop10_inflection_k": hop10_metrics["inflection_k"],
        "hop10_slope_rsi": hop10_metrics["slope_rsi"],
        "sl_l_rsi": _r(sl_l_rsi, 2),
        "sl_r_rsi": _r(sl_r_rsi, 2),
        "sl_l_ct_ms": _r(sl_ct_l * 1000.0 if sl_ct_l else None, 1),
        "sl_r_ct_ms": _r(sl_ct_r * 1000.0 if sl_ct_r else None, 1),
        "sl_ct_mean_ms": _r(sl_ct_mean_s * 1000.0 if sl_ct_mean_s else None, 1),
        "sl_ct_diff_ms": _r(sl_ct_diff_ms, 1),
        "ubr_rsi": _r(ubr_rsi, 3),
        "usr": _r(usr, 3),
        "bld_h_pct": _r(bld_h_pct, 1),
        "r_bld": _r(r_bld, 3),
        "ila_rsi_pct": _r(ila_rsi_pct, 10),
        "ila_rsi_signed": _r(ila_rsi_signed, 1),
        "ila_h_pct": _r(ila_h_pct, 1),
        "weak_side": weak_side,
        "tts_30_ms": _r(tts_30_ms, 10),
        "tts_30_s": _r(tts_30_s, 10),
        "land_pf_bw": _r(land_pf_bw, 2),
        "tts_asym": _r(tts_asym, 1),
    }

    standards.extend_metrics(derived, norm)
    return derived, hop10_metrics


def run_full_diagnosis(
    raw_input: dict[str, Any],
    history_sessions: list[dict[str, Any]] | None = None,
    team_healthy_matrix: list[list[float]] | None = None,
    last_macro_archetype: dict[str, Any] | None = None,
    waveform_data: dict[str, Any] | None = None,
    *,
    operating_mode: str | None = None,
) -> dict[str, Any]:
    """
    Executes the deterministic biomechanics analysis pipeline.
    `operating_mode`:
      - "production" (default): separates configured protection rules from uncalibrated
        exploratory statistical scores (Mahalanobis, Bayesian drop score, preset-load ODE).
      - "research_legacy": reproduces legacy mathematical outputs and action triggers for
        controlled experimental comparison.
    """
    op_raw = str(operating_mode or (raw_input or {}).get("_operating_mode") or "production").strip().lower()
    op_mode = "research_legacy" if op_raw == "research_legacy" else "production"

    norm, alignment_log = normalize_vendor_payload(raw_input)
    gate_dirty = validate_dirty_data(norm)
    tier_info = determine_fallback_tier(norm)
    derived, hop10_metrics = derive_metrics(norm, tier_info, alignment_log)
    derived.update({k: n for k, n in norm.items() if k in measurement_ratios.EXTRA_FIELDS and n is not None})
    measured_ratios = measurement_ratios.calculate(norm, derived, raw_input)
    history = history_sessions or []
    framework = standards.evaluate(derived, norm, history)
    norm_key = norm["sport_position"] if norm["sport_position"] in NORM_LIBRARIES else "general"
    target_hist_ctx = {
        "cmj_protocol": norm["cmj_protocol"],
        "cmj_protocol_explicit": norm.get("cmj_protocol_explicit", False),
        "cmj_height_method": norm["cmj_height_method"],
        "sj_height_method": norm.get("sj_height_method", "unspecified"),
        "sj_qc_status": norm.get("sj_qc_status", "valid"),
        "cmj_asym_caliber": norm.get("cmj_asym_caliber", "gross_impulse"),
        "imtp_is_proxy": derived["imtp_is_proxy"],
        "external_load_kg": norm.get("external_load_kg"),
        "mass_basis": norm.get("mass_basis"),
        "force_caliber": norm.get("force_caliber"),
        "box_height_cm": norm.get("box_height_cm"),
        "device_model": norm.get("device_model"),
        "algorithm_version": norm.get("algorithm_version") or (waveform_data or {}).get("algorithm_version") or "",
    }
    z_profile = _compute_modified_z_scores(derived, history, target_hist_ctx)
    gate_a = _compute_mahalanobis_and_safety_gate(derived, team_healthy_matrix, operating_mode=op_mode)
    gate_b = _compute_bayesian_fatigue_gate(derived, history, target_hist_ctx, operating_mode=op_mode)

    # --- 14-Subtype Parallel Boolean Scan ---
    measured = derived if not derived["imtp_is_proxy"] else dict(derived, dsi=None, imtp_rel=None)
    subtype_scan = _evaluate_14_subtypes(measured, norm)
    archetype = _classify_12_archetype(measured, gate_a, tier_info, last_macro_archetype, sex=norm["sex"])
    l2_24_code = _compute_l2_5d24_code(derived, sex=norm["sex"])

    # --- Multi-Box DJ Optimal Curve & 30cm Tri-State Phase Space ---
    box_curve = _build_dj_box_curve(derived, norm)
    tri_state = _build_30cm_tristate_phase(derived, norm)

    # --- Mass-Strength Exchange Rate (±2kg) & Top-3 ROI Partial Derivatives ---
    sensitivity = _compute_mass_exchange_and_roi(derived, norm)

    # --- Lab Pro: Force Plate × VBT ODE Fatigue-Recovery Tapering Dynamics ---
    cmj_matched_hist = history_filter.filter_metric_history("rsi_mod", history, target_hist_ctx)["comparable"]
    ode_model = _fit_banister_ode_tapering(
        derived,
        cmj_matched_hist,
        cur_date=norm.get("test_date"),
        raw_input=raw_input,
        operating_mode=op_mode,
    )

    # --- Readiness Traffic Light & Head Coach 3 Crisp Redlines (<=20 chars each) ---
    readiness = _compute_readiness_summary(derived, gate_a, gate_b, subtype_scan, archetype, tier_info)

    # --- Explicit Calculation Audit Traces (White-Box Math Proofs) ---
    formula_traces = _build_formula_traces(derived, norm)

    if gate_a["veto"] and framework["today"] != "WHITE":
        framework["actions"] = ["侧差或落地出现预警，先复核。暂停高负荷与高冲击，分组方向暂缓执行。"]
    if not gate_dirty["passed"]:
        framework["actions"] = ["未通过输入校验，当前分组无效。核对单位和动作后重测。"]
        framework.update(group="PENDING", today="PENDING", label="待复核", today_label="待复核")
    standards.apply_readiness(framework, readiness, gate_a, gate_b, gate_dirty)
    eur_meta = measurement_ratios.evaluate_eur_pair(norm, raw_input)["meta"]
    wf_em = (waveform_data or {}).get("extracted_metrics") or {}
    src_tag = str(norm.get("score_origin") or ("waveform" if waveform_data else norm.get("vendor") or "summary"))
    metric_meta = {
        "cmj_h_cm": {
            "unit": "cm",
            "method": norm["cmj_height_method"],
            "protocol": norm["cmj_protocol"],
            "trial_index": norm.get("cmj_trial_index"),
            "source": src_tag,
            "status": "valid" if derived.get("cmj_h_cm") is not None else "unmeasured",
            "algorithm_version": "fp-signal-v2",
        },
        "sj_h_cm": {
            "unit": "cm",
            "method": norm.get("sj_height_method", "unspecified"),
            "protocol": "akimbo",
            "trial_index": norm.get("sj_trial_index"),
            "source": src_tag,
            "status": (
                "qc_conflict_pending_review"
                if norm.get("sj_qc_status") in ("device_adopted_local_predip_conflict", "device_adopted_local_qc_conflict")
                else ("valid" if derived.get("sj_h_cm") is not None else "unmeasured")
            ),
            "algorithm_version": "fp-signal-v2",
        },
        "cmj_asym_ecc": {
            "unit": "%",
            "method": "gross_impulse",
            "baseline_mode": "zero",
            "protocol": norm["cmj_protocol"],
            "phase": "braking",
            "source": src_tag,
            "status": "valid" if derived.get("cmj_asym_ecc") is not None else "unmeasured",
            "algorithm_version": "fp-signal-v2",
        },
        "eur": eur_meta,
        "cmj_ecc_rfd_100_kg": {
            "unit": "N/s/kg",
            "method": "fixed_window_0_100ms",
            "phase": "braking",
            "protocol": norm["cmj_protocol"],
            "source": "cmj_ecc_rfd_100_n_s" if derived.get("cmj_ecc_rfd_100_kg") is not None else None,
            "status": "valid" if derived.get("cmj_ecc_rfd_100_kg") is not None else "unavailable",
            "reason": (
                None
                if derived.get("cmj_ecc_rfd_100_kg") is not None
                else (
                    wf_em.get("cmj_ecc_rfd_100_reason")
                    or ("ONLY_FULL_PHASE_EDRFD_PRESENT" if derived.get("cmj_edrfd_n_s_kg") is not None else "UNMEASURED")
                )
            ),
            "algorithm_version": "fp-signal-v2",
        },
        "cmj_edrfd_n_s_kg": {
            "unit": "N/s/kg",
            "method": "full_braking_phase_slope",
            "phase": "braking",
            "protocol": norm["cmj_protocol"],
            "source": "cmj_edrfd_n_s_kg" if derived.get("cmj_edrfd_n_s_kg") is not None else None,
            "status": "valid" if derived.get("cmj_edrfd_n_s_kg") is not None else "unmeasured",
            "algorithm_version": "fp-signal-v2",
        },
        "sex_grading": {
            "sex": norm["sex"],
            "status": "eligible" if norm["sex"] in ("male", "female") else "ungraded_missing_sex",
            "reason": None if norm["sex"] in ("male", "female") else "MISSING_SEX",
        },
        "cmj_stiffness_contracts": {
            "contract_version": metric_contracts.METRIC_CONTRACT_VERSION,
            "project_ecc_range_n_m": derived.get("cmj_ecc_range_stiffness_n_m"),
            "vald_v2_concentric_pf_over_depth_n_m": derived.get("cmj_vald_stiffness_n_m"),
            "vendor_reported_n_m": derived.get("cmj_stiffness_vendor_reported"),
        },
    }
    return {
        "tier": tier_info,
        "metric_contract_version": metric_contracts.METRIC_CONTRACT_VERSION,
        "comparability_key": history_filter.build_comparability_key(target_hist_ctx),
        "standards": framework,
        "ratios": measured_ratios,
        "overview": athlete_overview.build_overview(raw_input, norm, derived, framework, waveform_data),
        "alignment_log": alignment_log,
        "dirty_data_gate": gate_dirty,
        "normalized_input": norm,
        "derived": derived,
        "metric_meta": metric_meta,
        "formula_traces": formula_traces,
        "norm_library": {
            "key": norm_key,
            "label": NORM_LIBRARIES[norm_key]["label"],
            "code": NORM_LIBRARIES[norm_key]["code"],
        },
        "z_profile": z_profile,
        "gates": {
            "safety_mahalanobis": gate_a,
            "bayesian_fatigue": gate_b,
            "p0_any_veto": readiness["light"] == "RED",
        },
        "archetype": archetype,
        "l2_5d24_code": l2_24_code,
        "subtypes": subtype_scan,
        "hop10_detail": hop10_metrics,
        "box_curve": box_curve,
        "tri_state": tri_state,
        "sensitivity": sensitivity,
        "ode_tapering": ode_model,
        "readiness": readiness,
        "operating_mode": op_mode,
        "rule_snapshot": rule_registry.build_rule_snapshot(sex=norm["sex"], operating_mode=op_mode),
        "waveform_attached": waveform_data is not None,
    }


def _r(val: float | None, ndigits: int = 2) -> float | None:
    if val is None or not math.isfinite(val):
        return None
    return round(val, ndigits)


def _compute_hop10_metrics(
    hops: list[dict[str, float]] | None,
    bw_kg: float,
    bw_n: float,
    eur: float | None,
) -> dict[str, Any]:
    if not hops or len(hops) < 5:
        return {
            "available": False,
            "hops": [],
            "rsi_10_5": None,
            "rsi_hops_2_4": None,
            "k_vert_nm": None,
            "k_rel": None,
            "k_kn_m_kg": None,
            "scr": None,
            "rfi_10_pct": None,
            "sdi_10_pct": None,
            "ct_gt250_count": 0,
            "inflection_k": None,
            "slope_rsi": None,
            "slope_ct_ms": None,
        }

    # Initial CMJ is not among the ten rebound contacts.
    enriched = []
    for item in hops:
        hop_num = int(item["hop"])
        ct = float(item["ct_s"])
        ft = float(item["ft_s"])
        h_m = float(item["h_m"])
        rsi = ft / ct
        # Morin / Dalleau sine-wave vertical leg stiffness equation:
        # K_vert = m * pi * (FT + CT) / (CT^2 * ((FT + CT)/pi - CT/4))
        denom_inner = (ft + ct) / math.pi - ct / 4.0
        k_vert = (bw_kg * math.pi * (ft + ct)) / (ct * ct * max(0.015, denom_inner))
        k_rel_i = k_vert / bw_n
        k_kn_kg = k_vert / (1000.0 * bw_kg)
        enriched.append({
            "hop": hop_num,
            "ct_ms": round(ct * 1000.0, 1),
            "ft_ms": round(ft * 1000.0, 1),
            "h_cm": round(h_m * 100.0, 1),
            "rsi": round(rsi, 8), "rsi_jh": round(h_m / ct, 8),
            "k_vert_nm": round(k_vert, 0),
            "k_rel": round(k_rel_i, 1),
            "k_kn_m_kg": round(k_kn_kg, 3),
            "excluded_hop1": False,
        })

    valid = enriched
    fast = [row for row, src in zip(valid, hops) if src["ct_s"] < .250]
    top = sorted(fast, key=lambda x: x["rsi"], reverse=True)[:5]
    top_jh = sorted(fast, key=lambda x: x["rsi_jh"], reverse=True)[:5]
    rsi_10_5 = float(np.mean([h["rsi"] for h in top])) if len(top) == 5 else None
    rsi_jh = float(np.mean([h["rsi_jh"] for h in top_jh])) if len(top_jh) == 5 else None
    k_vert_mean = float(np.mean([h["k_vert_nm"] for h in top])) if len(top) == 5 else None
    k_rel_mean = k_vert_mean / bw_n if k_vert_mean else None
    k_kn_kg_mean = k_vert_mean / (1000 * bw_kg) if k_vert_mean else None

    # Early (hops 2,3,4) vs Late (hops 8,9,10)
    early = [h for h in valid if h["hop"] in (2, 3, 4)] or valid[:3]
    late = [h for h in valid if h["hop"] in (8, 9, 10)] or valid[-3:]
    rsi_2_4 = float(np.mean([h["rsi"] for h in early]))
    rsi_8_10 = float(np.mean([h["rsi"] for h in late]))
    k_2_4 = float(np.mean([h["k_vert_nm"] for h in early]))
    k_8_10 = float(np.mean([h["k_vert_nm"] for h in late]))

    rfi_10 = (1.0 - rsi_8_10 / max(1e-6, rsi_2_4)) * 100.0
    sdi_10 = ((k_2_4 - k_8_10) / max(1e-6, k_2_4)) * 100.0
    scr = (rsi_10_5 / (2.2 * eur)) if (rsi_10_5 and eur and eur > 0) else None
    ct_gt250 = sum(1 for src in hops if src["ct_s"] >= .250)

    # Linear regression slopes over hops 2..10 (excluding hop 1 initiation ramp when >= 4 hops)
    reg_hops = [h for h in valid if h["hop"] >= 2] if len(valid) >= 4 else valid
    xs = np.array([h["hop"] for h in reg_hops], dtype=np.float64)
    ys_rsi = np.array([h["rsi"] for h in reg_hops], dtype=np.float64)
    ys_ct = np.array([h["ct_ms"] for h in reg_hops], dtype=np.float64)
    slope_rsi, intercept_rsi = np.polyfit(xs, ys_rsi, 1)
    slope_ct, _ = np.polyfit(xs, ys_ct, 1)

    # Inflection hop k: first hop >= 4 where stiffness drops > 15% from early baseline or CT >= 250ms
    inflection_k = None
    for h, src in zip(valid, hops):
        if h["hop"] >= 4 and (h["k_vert_nm"] < k_2_4 * 0.85 or src["ct_s"] >= .250):
            inflection_k = h["hop"]
            break

    return {
        "available": True,
        "hops": enriched,
        "rsi_10_5": _r(rsi_10_5, 8), "rsi_10_5_jh": _r(rsi_jh, 8), "fast_count": len(fast),
        "rsi_hops_2_4": round(rsi_2_4, 2),
        "k_vert_nm": _r(k_vert_mean, 0),
        "k_rel": _r(k_rel_mean, 1),
        "k_kn_m_kg": _r(k_kn_kg_mean, 3),
        "scr": _r(scr, 2),
        "rfi_10_pct": round(rfi_10, 1),
        "sdi_10_pct": round(sdi_10, 10),
        "ct_gt250_count": ct_gt250,
        "inflection_k": inflection_k,
        "slope_rsi": round(float(slope_rsi), 4),
        "intercept_rsi": round(float(intercept_rsi), 3),
        "slope_ct_ms": round(float(slope_ct), 2),
    }


def _compute_modified_z_scores(
    derived: dict[str, Any],
    history: list[dict],
    target_ctx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Personal robust scores only, filtered per metric for protocol comparability."""
    items = []
    ctx = target_ctx or {}

    specs = [
        ("imtp_rel", "IMTP 相对峰值力", "BW", "axis_force"),
        ("sq_rel", "深蹲相对力量", "BW", "axis_force"),
        ("bcr", "高翻转化率 BCR", "", "axis_force"),
        ("eta_250", "250ms 峰值兑现率", "%", "axis_force"),
        ("rsi_mod", "CMJ-RSImod", "m/s", "axis_slow_ssc"),
        ("cmj_h_cm", "CMJ 纵跳高度", "cm", "axis_slow_ssc"),
        ("eur", "离心利用率 EUR", "", "axis_slow_ssc"),
        ("dj30_rsi_ft", "30cm 跌落跳 RSI", "", "axis_fast_ssc"),
        ("rsi_10_5", "十连跳 RSI 10/5", "", "axis_fast_ssc"),
        ("k_rel", "主动垂直相对刚度", "BW/m", "axis_fast_ssc"),
        ("sdi_10_pct", "十连跳刚度衰减率", "%", "axis_fast_ssc"),
        ("tts_30_ms", "30cm 落地稳定 TTS", "ms", "axis_braking"),
        ("ila_rsi_pct", "单腿叉腰 RSI 失衡", "%", "axis_braking"),
        ("usr", "单腿刚度保有率 USR", "", "axis_braking"),
    ]

    axis_buckets: dict[str, list[float]] = {
        "axis_force": [],
        "axis_slow_ssc": [],
        "axis_fast_ssc": [],
        "axis_braking": [],
    }

    for d_key, label, unit, axis_id in specs:
        val = derived.get(d_key)
        comp_rows = history_filter.filter_metric_history(d_key, history, ctx)["comparable"] if ctx else history
        xs = [s[d_key] for s in comp_rows if s.get(d_key) is not None
              and not (d_key == "imtp_rel" and s.get("imtp_is_proxy"))]
        q1, med, q3 = np.percentile(xs, [25, 50, 75]).tolist() if len(xs) >= 3 else (None, None, None)
        mad = float(np.median(np.abs(np.array(xs) - med))) if med is not None else None
        higher = d_key not in ("tts_30_ms", "sdi_10_pct", "ila_rsi_pct")
        z = None
        if val is not None and len(xs) >= 3 and not (d_key == "imtp_rel" and derived["imtp_is_proxy"]):
            if d_key == "eur":
                # EUR is a balanced window (ideal center ~1.175); score closeness to balance rather than raw increase!
                eur_center = 1.175
                dists = np.abs(np.asarray(xs, dtype=np.float64) - eur_center)
                med_d = float(np.median(dists))
                mad_d = float(np.median(np.abs(dists - med_d)))
                if mad_d > 1e-6:
                    z = 0.6745 * (med_d - abs(float(val) - eur_center)) / mad_d
            elif mad:
                z = .6745 * (val - med) / mad * (1 if higher else -1)
                axis_buckets[axis_id].append(z)
        items.append(dict(key=d_key, label=label, unit=unit, axis=axis_id, value=val,
                          z_score=_r(z, 2), median=_r(med, 3), p25=_r(q1, 3), p75=_r(q3, 3),
                          higher_better=higher if d_key != "eur" else None, n=len(xs)))

    axis_labels = {
        "axis_force": "轴一 · 最大产力与力-速动用",
        "axis_slow_ssc": "轴二 · 慢速 SSC 与弹性势能",
        "axis_fast_ssc": "轴三 · 快速 SSC 与连续反应刚度",
        "axis_braking": "轴四 · 制动缓冲与双侧对称",
    }
    axes = []
    for aid, alabel in axis_labels.items():
        vals = axis_buckets[aid]
        axes.append({
            "id": aid,
            "label": alabel,
            "z_score": round(float(np.mean(vals)), 2) if vals else None,
            "n_metrics": len(vals),
        })

    return {"axes": axes, "items": items}


def _compute_mahalanobis_and_safety_gate(
    derived: dict[str, Any],
    team_healthy_matrix: list[list[float]] | None,
    *,
    operating_mode: str = "production",
) -> dict[str, Any]:
    """
    Top-Level Safety Gate A:
    Separates configured single-metric protection rules from exploratory 4D joint deviation over:
      x = [|CMJ_ASYM_ECC|, ILA_RSI, SL_CT_DIFF_ms, TTS_30_ms]
    Uses a preset sample-size-weighted blend between project reference covariance and
    eligible same-team production cohort (minimum n >= 5), plus fixed diagonal ridge.
    Note: Because positive truncation `max(0, x - mu)` alters the reference distribution,
    4-df chi-square p-values are suppressed in production mode until empirically calibrated.
    """
    is_legacy = operating_mode == "research_legacy"
    x_vec = np.array(
        [
            abs(derived["cmj_asym_ecc"]) if derived["cmj_asym_ecc"] is not None else MAHALANOBIS_HEALTHY_MU[0],
            derived["ila_rsi_pct"] if derived["ila_rsi_pct"] is not None else MAHALANOBIS_HEALTHY_MU[1],
            derived["sl_ct_diff_ms"] if derived["sl_ct_diff_ms"] is not None else MAHALANOBIS_HEALTHY_MU[2],
            derived["tts_30_ms"] if derived["tts_30_ms"] is not None else MAHALANOBIS_HEALTHY_MU[3],
        ],
        dtype=np.float64,
    )

    mu0 = np.array(MAHALANOBIS_HEALTHY_MU, dtype=np.float64)
    cov0 = np.array(MAHALANOBIS_HEALTHY_COV, dtype=np.float64)
    n_team = len(team_healthy_matrix) if team_healthy_matrix else 0

    if team_healthy_matrix and n_team >= 5:
        mat = np.asarray(team_healthy_matrix, dtype=np.float64)
        mu_emp = np.mean(mat, axis=0)
        cov_emp = np.cov(mat, rowvar=False)
        blend_w = min(0.55, n_team / (n_team + 12.0))
        mu = (1.0 - blend_w) * mu0 + blend_w * mu_emp
        cov = (1.0 - blend_w) * cov0 + blend_w * cov_emp + np.diag([0.5, 0.5, 4.0, 200.0])
    else:
        blend_w = 0.0
        mu = mu0
        cov = cov0

    inv_cov = np.linalg.inv(cov)
    diff_one_sided = np.maximum(0.0, x_vec - mu)
    diff_two_sided = x_vec - mu
    d_m2 = float(diff_one_sided.T @ inv_cov @ diff_one_sided)
    d_m = math.sqrt(max(0.0, d_m2))
    d_m2_two_sided = float(diff_two_sided.T @ inv_cov @ diff_two_sided)
    legacy_chi2_tail = float(stats.chi2.sf(d_m2, df=4))

    tts_ms_exact = (derived["tts_30_s"] * 1000.0) if derived.get("tts_30_s") is not None else derived.get("tts_30_ms")
    configured_reasons: list[str] = []
    if tts_ms_exact is not None and tts_ms_exact > 1300.0:
        configured_reasons.append(f"30cm 落地稳定时间 {tts_ms_exact:.0f}ms > 1300ms 红线")
    elif (
        tts_ms_exact is not None
        and derived["land_pf_bw"] is not None
        and tts_ms_exact > 1150.0
        and derived["land_pf_bw"] > 4.50
    ):
        configured_reasons.append(f"TTS {tts_ms_exact:.0f}ms (>1150ms) 且落地冲击 {derived['land_pf_bw']:.2f}BW (>4.5BW)")
    if derived["tts_asym"] is not None and abs(derived["tts_asym"]) > 20.0:
        configured_reasons.append(f"落地冲击不对称 {abs(derived['tts_asym']):.1f}% > 20% 红线")
    if derived["ila_rsi_pct"] is not None and derived["ila_rsi_pct"] > 15.0:
        configured_reasons.append(f"单腿叉腰跌落跳 RSI 失衡 {derived['ila_rsi_pct']:.1f}% > 15% 红线")
    if derived["ila_h_pct"] is not None and derived["ila_h_pct"] > 15.0:
        configured_reasons.append(f"单腿叉腰跌落跳高度失衡 {derived['ila_h_pct']:.1f}% > 15% 红线")
    if derived["cmj_asym_ecc"] is not None and abs(derived["cmj_asym_ecc"]) > 15.0:
        configured_reasons.append(f"CMJ 离心制动期双侧不对称 {abs(derived['cmj_asym_ecc']):.1f}% > 15% 红线")
    usr_danger = float(standards.get_tier_spec("usr")["danger"])
    if derived["usr"] is not None and derived["usr"] < usr_danger:
        configured_reasons.append(f"单腿反应保有率 USR={derived['usr']:.2f} < {usr_danger:g} 塌陷红线")

    complete = all(derived[k] is not None for k in ("cmj_asym_ecc", "ila_rsi_pct", "sl_ct_diff_ms", "tts_30_ms"))
    mahalanobis_triggered = complete and d_m2 > MAHALANOBIS_CHI2_CRITICAL_99
    exploratory_reasons: list[str] = []
    if mahalanobis_triggered:
        if is_legacy:
            exploratory_reasons.append(
                f"马氏距离隐性代偿预警 D_M²={d_m2:.2f} > χ²(4,0.99)=13.28 (p={legacy_chi2_tail:.4f})，多指标联合偏离健康椭球"
            )
        else:
            exploratory_reasons.append(
                f"多指标联合偏离参考范围（单侧探索分 D²={d_m2:.2f} > 参考阈值 13.28），建议现场复核动作与双侧控制"
            )

    reasons = configured_reasons + exploratory_reasons
    mahalanobis_only_hidden = mahalanobis_triggered and len(configured_reasons) == 0

    tts_reg, _ = standards.get_tier_pair("tts_30_ms")
    asym_reg, _ = standards.get_tier_pair("cmj_asym_ecc_abs")
    if is_legacy:
        veto = len(reasons) > 0
    else:
        # In production mode, only configured protection rules trigger hard training holds;
        # uncalibrated joint scores prompt on-site review (WARN) without forcing stop-training.
        veto = len(configured_reasons) > 0

    warn = (not veto) and (
        mahalanobis_triggered
        or (complete and d_m2 > MAHALANOBIS_CHI2_CRITICAL_95)
        or (derived["ila_rsi_pct"] or 0.0) > asym_reg
        or (abs(derived["cmj_asym_ecc"] or 0.0) > asym_reg)
        or (derived["tts_30_ms"] or 0.0) > tts_reg
    )

    return {
        "veto": veto,
        "complete": complete,
        "warning": warn,
        "status": "VETO" if veto else ("WARN" if warn else "PASS" if complete else "INCOMPLETE"),
        "operating_mode": operating_mode,
        "estimator": "preset_sample_size_weighted_blend",
        "blend_weight": round(float(blend_w), 4),
        "team_reference_n": n_team,
        "calibration_status": "legacy_research_chi2" if is_legacy else "uncalibrated_exploratory",
        "d_m": round(d_m, 2) if complete else None,
        "d_m2": round(d_m2, 2) if complete else None,
        "d_m2_two_sided": round(d_m2_two_sided, 2) if complete else None,
        "critical_99": MAHALANOBIS_CHI2_CRITICAL_99,
        "critical_95": MAHALANOBIS_CHI2_CRITICAL_95,
        "p_value": (round(legacy_chi2_tail, 4) if is_legacy else None) if complete else None,
        "configured_protection_triggered": len(configured_reasons) > 0,
        "configured_protection_reasons": configured_reasons,
        "exploratory_reasons": exploratory_reasons,
        "mahalanobis_only_hidden": mahalanobis_only_hidden,
        "vector_labels": ["CMJ离心不对称(%)", "单腿叉腰RSI差(%)", "单腿触地差(ms)", "30cm落地TTS(ms)"],
        "vector_values": [
            abs(derived["cmj_asym_ecc"]) if derived["cmj_asym_ecc"] is not None else None,
            derived["ila_rsi_pct"],
            derived["sl_ct_diff_ms"],
            derived["tts_30_ms"],
        ],
        "healthy_mu": [round(float(v), 1) for v in mu],
        "reasons": reasons,
        "model_governance": reliability_stats.build_model_governance(
            model_id="mahalanobis_4d_joint_deviation",
            model_name_zh="四维马氏距离联合偏离探索分",
            assumptions=[
                "单侧截断 max(0, x-μ) 改变了标准 4 自由度卡方分布",
                "参考均值/协方差采用项目预设矩阵与同队样本加权混合（需队伍 n >= 5 且未跨协议/跨设备验证）",
            ],
            parameter_source="MAHALANOBIS_HEALTHY_MU/COV + 同队时间截断正式样本加权",
            sample_n=n_team,
            validation_status="unvalidated_exploratory",
            intended_use="research_and_onsite_review_only",
            coach_notice="生产模式下马氏探索分仅提示现场复核，不构成伤病预测、停训保证或复出许可。",
        ),
    }


def _compute_bayesian_fatigue_gate(
    derived: dict[str, Any],
    history_sessions: list[dict[str, Any]],
    target_ctx: dict[str, Any] | None = None,
    *,
    operating_mode: str = "production",
) -> dict[str, Any]:
    """
    Top-Level Gate B: Parameterized Conjugate Normal-Normal Drop Score.
    Uses up to 6 comparable prior sessions per metric (requires >= 3 comparable
    sessions per metric), with project preset measurement error (TE) and a
    weighted score fusion.
    When neither metric has >= 3 comparable prior sessions, returns `INSUFFICIENT`
    with `posterior_prob_pct = None` (never displaying "0% 疲劳").
    """
    is_legacy = operating_mode == "research_legacy"
    ctx = target_ctx or {}
    cur_rsimod = derived.get("rsi_mod")
    cur_dj30 = derived.get("dj30_rsi_ft")

    comp_rsi_rows = (
        history_filter.filter_metric_history("rsi_mod", history_sessions, ctx)["comparable"]
        if ctx else history_sessions
    )
    comp_dj_rows = (
        history_filter.filter_metric_history("dj30_rsi_ft", history_sessions, ctx)["comparable"]
        if ctx else history_sessions
    )

    rsi_entries = [s for s in comp_rsi_rows if s.get("rsi_mod") is not None][-6:]
    dj_entries = [s for s in comp_dj_rows if s.get("dj30_rsi_ft") is not None][-6:]

    def _span_days(rows: list[dict[str, Any]]) -> int | None:
        dts: list[date] = []
        for r in rows:
            if r.get("test_date"):
                try:
                    dts.append(parse_flexible_date(r["test_date"]))
                except ValueError:
                    pass
        return (max(dts) - min(dts)).days if len(dts) >= 2 else (0 if len(dts) == 1 else None)

    def _bayes_drop_prob(
        cur_val: float | None,
        rows: list[dict[str, Any]],
        field: str,
        te: float,
        min_swc: float,
    ) -> dict[str, Any]:
        hist_vals = [float(r[field]) for r in rows]
        n_hist = len(hist_vals)
        span_d = _span_days(rows)
        if cur_val is None or n_hist < 3:
            return {
                "available": False,
                "reason": "CURRENT_UNMEASURED" if cur_val is None else "INSUFFICIENT_COMPARABLE_HISTORY_LT_3",
                "history_n": n_hist,
                "date_span_days": span_d,
                "te": te,
                "te_source": "project_preset_te",
                "prob_pct": None,
                "z_drop": None,
                "mu0": None,
                "sigma0": None,
                "delta_from_median": None,
                "delta_pct": None,
                "swc": min_swc,
            }
        mu0 = float(np.median(hist_vals))
        mad_sd = 1.4826 * float(np.median(np.abs(np.asarray(hist_vals, dtype=np.float64) - mu0)))
        sample_sd = float(np.std(hist_vals, ddof=1))
        sigma0 = max(te * 1.15, min(sample_sd, max(mad_sd, te * 1.15)))
        swc = max(min_swc, 0.5 * sigma0)
        prec_prior = 1.0 / (sigma0 ** 2)
        prec_obs = 1.0 / (te ** 2)
        var_post = 1.0 / (prec_prior + prec_obs)
        mu_post = var_post * (mu0 * prec_prior + cur_val * prec_obs)
        sd_post = math.sqrt(var_post)
        prob = float(stats.norm.cdf((mu0 - swc - mu_post) / sd_post)) * 100.0
        z_drop = (mu0 - cur_val) / max(1e-6, sigma0)
        delta_val = cur_val - mu0
        delta_pct = (delta_val / mu0 * 100.0) if abs(mu0) > 1e-9 else None
        return {
            "available": True,
            "history_n": n_hist,
            "date_span_days": span_d,
            "cur": round(cur_val, 3),
            "mu0": round(mu0, 3),
            "sigma0": round(sigma0, 3),
            "te": te,
            "te_source": "project_preset_te",
            "swc": round(swc, 3),
            "mu_post": round(mu_post, 3),
            "delta_from_median": round(delta_val, 3),
            "delta_pct": round(delta_pct, 1) if delta_pct is not None else None,
            "prob_pct": round(prob, 1),
            "z_drop": round(z_drop, 2),
        }

    b_rsimod = _bayes_drop_prob(cur_rsimod, rsi_entries, "rsi_mod", te=0.022, min_swc=0.030)
    b_dj30 = _bayes_drop_prob(cur_dj30, dj_entries, "dj30_rsi_ft", te=0.090, min_swc=0.110)

    probs = [float(b["prob_pct"]) for b in (b_rsimod, b_dj30) if b["available"] and b["prob_pct"] is not None]
    z_drops = [float(b["z_drop"]) for b in (b_rsimod, b_dj30) if b["available"] and b["z_drop"] is not None]

    if not probs:
        return {
            "available": False,
            "operating_mode": operating_mode,
            "exploratory_only": not is_legacy,
            "triggered": False,
            "exploratory_triggered": False,
            "status": "INSUFFICIENT",
            "posterior_prob_pct": None,
            "exploratory_drop_score_pct": None,
            "threshold_pct": 85.0,
            "max_z_drop": None,
            "rsimod_bayes": b_rsimod,
            "dj30_bayes": b_dj30,
            "volume_coeff": 1.00,
            "intensity_coeff": 1.00,
            "exploratory_volume_coeff": None,
            "exploratory_intensity_coeff": None,
            "model_governance": reliability_stats.build_model_governance(
                model_id="bayesian_conjugate_drop_score",
                model_name_zh="贝叶斯共轭波动探索后验",
                assumptions=[
                    "需要至少 3 场同协议历史记录才计算探索分，当前样本不足已挂起",
                    "先验测量误差 TE（mRSI=0.022, DJ30=0.090）为项目预设参数，非本队实测重测 SEM",
                ],
                parameter_source="近 3–6 场同协议历史 + 项目预设 TE/SWC",
                sample_n=max(b_rsimod.get("history_n") or 0, b_dj30.get("history_n") or 0),
                validation_status="unvalidated_exploratory",
                intended_use="research_and_onsite_review_only",
                coach_notice="可比历史场次不足 3 场，暂不计算探索分；不构成医学真疲劳诊断或负荷保证。",
            ),
        }

    if len(probs) == 2:
        p1, p2 = probs[0] / 100.0, probs[1] / 100.0
        combined_prob = (0.60 * max(p1, p2) + 0.40 * min(1.0, p1 + p2 - p1 * p2)) * 100.0
    else:
        combined_prob = probs[0]

    max_z_drop = max(z_drops)
    raw_triggered = (combined_prob > 85.0) or (max_z_drop > 1.50)

    if raw_triggered:
        exp_vol, exp_int = 0.70, 0.90
        legacy_status = "FATIGUE_CUT"
    elif combined_prob >= 60.0 or max_z_drop >= 1.0:
        exp_vol, exp_int = 0.85, 0.95
        legacy_status = "CAUTION"
    elif max_z_drop <= -0.8:
        exp_vol, exp_int = 1.05, 1.02
        legacy_status = "PRIMED"
    else:
        exp_vol, exp_int = 1.00, 1.00
        legacy_status = "NORMAL"

    if is_legacy:
        triggered = raw_triggered
        status = legacy_status
        vol_coeff, int_coeff = exp_vol, exp_int
    else:
        # Production mode: uncalibrated Bayesian score prompts retest/review only,
        # without unilaterally forcing -30% cuts or +5% volume increases.
        triggered = False
        status = "EXPLORATORY_REVIEW" if (raw_triggered or legacy_status == "CAUTION") else "OBSERVED_STABLE"
        vol_coeff, int_coeff = 1.00, 1.00

    return {
        "available": True,
        "operating_mode": operating_mode,
        "exploratory_only": not is_legacy,
        "triggered": triggered,
        "exploratory_triggered": raw_triggered,
        "status": status,
        "legacy_research_status": legacy_status,
        "posterior_prob_pct": round(combined_prob, 1),
        "exploratory_drop_score_pct": round(combined_prob, 1),
        "threshold_pct": 85.0,
        "max_z_drop": round(max_z_drop, 2),
        "rsimod_bayes": b_rsimod,
        "dj30_bayes": b_dj30,
        "volume_coeff": vol_coeff,
        "intensity_coeff": int_coeff,
        "exploratory_volume_coeff": exp_vol,
        "exploratory_intensity_coeff": exp_int,
        "model_governance": reliability_stats.build_model_governance(
            model_id="bayesian_conjugate_drop_score",
            model_name_zh="贝叶斯共轭波动探索后验",
            assumptions=[
                "假设历史观测独立正态，未分离跨日真实趋势与系统误差",
                "先验测量误差 TE（mRSI=0.022, DJ30=0.090）为项目预设参数，非本队实测重测 SEM",
            ],
            parameter_source="近 3–6 场同协议历史 + 项目预设 TE/SWC",
            sample_n=max(b_rsimod.get("history_n") or 0, b_dj30.get("history_n") or 0),
            validation_status="unvalidated_exploratory",
            intended_use="research_and_onsite_review_only",
            coach_notice="生产模式下仅提示“状态波动待复核”，不自动强制减量或加量，不代表医学真疲劳诊断。",
        ),
    }


# ---------------------------------------------------------------------------
# 5. 14-Subtype Strict Boolean Scanner (Multi-Label Parallel Audit)
# ---------------------------------------------------------------------------
def _evaluate_14_subtypes(d: dict[str, Any], norm: dict[str, Any]) -> dict[str, Any]:
    def lt(k: str, v: float) -> bool:
        return d.get(k) is not None and d[k] < v

    def lte(k: str, v: float) -> bool:
        return d.get(k) is not None and d[k] <= v

    def gt(k: str, v: float) -> bool:
        return d.get(k) is not None and d[k] > v

    def gte(k: str, v: float) -> bool:
        return d.get(k) is not None and d[k] >= v

    def abs_gt(k: str, v: float) -> bool:
        return d.get(k) is not None and abs(d[k]) > v

    sex = standards.normalize_sex(norm.get("sex"))
    sex_known = sex in ("male", "female")
    ref_sex = sex if sex_known else "male"
    sq_reg, sq_eli = standards.get_tier_pair("sq_rel", ref_sex)
    dl_reg, dl_eli = standards.get_tier_pair("dl_rel", ref_sex)
    pc_reg, pc_eli = standards.get_tier_pair("pc_rel", ref_sex)
    imtp_reg, imtp_eli = standards.get_tier_pair("imtp_rel_measured", ref_sex)
    cmj_reg, cmj_eli = standards.get_tier_pair("cmj_h_cm", ref_sex)
    dj_reg, dj_eli = standards.get_tier_pair("dj30_rsi_ft", ref_sex)
    eur_lo, eur_hi = standards.get_tier_spec("eur", ref_sex)["regular"]
    dsi_lo, dsi_hi = standards.get_tier_spec("dsi_measured", ref_sex)["regular"]
    usr_reg, _ = standards.get_tier_pair("usr", ref_sex)
    tts_reg_s = standards.get_tier_pair("tts_30_ms", ref_sex)[0] / 1000.0
    tts_danger_s = float(standards.get_tier_spec("tts_30_ms", ref_sex)["danger"]) / 1000.0

    cmj_h_m = norm.get("cmj_h_m")
    cmj_ttt_s = norm.get("cmj_ttt_s")
    dj30_ct_s = norm.get("dj30_ct_s")
    tts_30_s = norm.get("tts_30_s")
    delta_drop = (d["delta_rsi_drop_pct"] / 100.0) if d["delta_rsi_drop_pct"] is not None else None
    sl_ct_mean_s = (d["sl_ct_mean_ms"] / 1000.0) if d["sl_ct_mean_ms"] is not None else None

    evaluations = [
        (
            "TYPE_01",
            sex_known and ((lt("sq_rel", sq_reg) and lt("dl_rel", dl_reg)) or lt("imtp_rel", imtp_reg)),
            f"SQ_rel={d['sq_rel']} BW, DL_rel={d['dl_rel']} BW, IMTP_rel={d['imtp_rel']} BW",
        ),
        (
            "TYPE_02",
            sex_known
            and gte("imtp_rel", round(0.70 * imtp_eli + 0.30 * imtp_reg, 2))
            and gte("sq_rel", round(0.80 * sq_eli + 0.20 * sq_reg, 2))
            and (lt("dsi", dsi_lo) or lt("pcr", 0.60) or lt("efr_100", 0.45)),
            f"IMTP={d['imtp_rel']}BW, SQ={d['sq_rel']}BW, DSI={d['dsi']}, PCR={d['pcr']}, EFR100={d['efr_100']}",
        ),
        (
            "TYPE_03",
            gt("eur", eur_hi),
            f"EUR={d['eur']}, SSI={d['ssi']}, EFR100={d['efr_100']}",
        ),
        (
            "TYPE_04",
            sex_known and gt("dsi", dsi_hi) and gt("pcr", 0.72) and (lt("imtp_rel", round(0.70 * imtp_eli + 0.30 * imtp_reg, 2)) or lt("sq_rel", round(0.80 * sq_eli + 0.20 * sq_reg, 2))),
            f"DSI={d['dsi']}, PCR={d['pcr']}, IMTP={d['imtp_rel']}BW, SQ={d['sq_rel']}BW",
        ),
        (
            "TYPE_05",
            gt("straight10_rsi_ft", 2.90) and gt("straight10_stiffness_n_m", 55250) and (dj30_ct_s is not None and dj30_ct_s <= 0.185) and lt("eur", eur_lo),
            f"直膝 FT/CT={d['straight10_rsi_ft']}, 刚度={d['straight10_stiffness_n_m']}N/m, CT30={d['dj30_ct_ms']}ms, EUR={d['eur']}",
        ),
        (
            "TYPE_06",
            gte("eur", 1.15)
            and (cmj_ttt_s is not None and cmj_ttt_s > 0.82)
            and (lt("straight10_rsi_ft", 2.10) or lt("straight10_stiffness_n_m", 25000) or (dj30_ct_s is not None and dj30_ct_s > 0.240)),
            f"EUR={d['eur']}, TTT={d['cmj_ttt_ms']}ms, 直膝 FT/CT={d['straight10_rsi_ft']}, 刚度={d['straight10_stiffness_n_m']}, CT30={d['dj30_ct_ms']}ms",
        ),
        (
            "TYPE_07",
            (sex_known and (cmj_h_m is not None and cmj_h_m >= (cmj_reg + 0.35 * (cmj_eli - cmj_reg)) / 100.0) and lt("eti", 0.88) and (dj30_ct_s is not None and dj30_ct_s > 0.250))
            or (delta_drop is not None and delta_drop < -0.15),
            f"CMJ={d['cmj_h_cm']}cm, ETI={d['eti']}, CT30={d['dj30_ct_ms']}ms, ΔRSI_drop={d['delta_rsi_drop_pct']}%",
        ),
        (
            "TYPE_08",
            gte("rsi_hops_2_4", 2.20)
            and (gt("rfi_10_pct", 18.0) or gt("sdi_10_pct", 18.0) or (d["hop10_ct_gt250_count"] >= 4)),
            f"RSI_2-4={d['rsi_hops_2_4']}, RFI10={d['rfi_10_pct']}%, SDI10={d['sdi_10_pct']}%, CT>250ms={d['hop10_ct_gt250_count']}次",
        ),
        (
            "TYPE_09",
            sex_known
            and (gte("dj30_rsi_ft", round(0.70 * dj_eli + 0.30 * dj_reg, 2)) or gte("sq_rel", round(0.80 * sq_eli + 0.20 * sq_reg, 2)))
            and (lt("ubr_rsi", 0.52) or lt("usr", usr_reg) or gt("bld_h_pct", -2.0) or (sl_ct_mean_s is not None and sl_ct_mean_s > 0.280)),
            f"DJ30_RSI={d['dj30_rsi_ft']}, UBR={d['ubr_rsi']}, USR={d['usr']}, BLD={d['bld_h_pct']}%, SL_CT={d['sl_ct_mean_ms']}ms",
        ),
        (
            "TYPE_10",
            lt("bld_h_pct", -18.0) and gt("ubr_rsi", 0.65) and ((sex_known and lt("sq_rel", sq_eli)) or lt("dsi", 0.68)),
            f"BLD_H={d['bld_h_pct']}%, UBR={d['ubr_rsi']}, SQ_rel={d['sq_rel']}BW, DSI={d['dsi']}",
        ),
        (
            "TYPE_11",
            gt("ila_rsi_pct", 15.0) or gt("ila_h_pct", 15.0) or abs_gt("cmj_asym_ecc", 15.0) or abs_gt("cmj_asym_con", 15.0),
            f"ILA_RSI={d['ila_rsi_pct']}%, ILA_H={d['ila_h_pct']}%, CMJ_EccAsym={d['cmj_asym_ecc']}%",
        ),
        (
            "TYPE_12",
            gt("apr", 0.93) or (sex_known and gte("sq_rel", sq_eli) and lt("dl_rel", round(0.60 * dl_eli + 0.40 * dl_reg, 2)) and lt("pc_rel", round(0.60 * pc_eli + 0.40 * pc_reg, 2))),
            f"APR={d['apr']}, SQ_rel={d['sq_rel']}BW, DL_rel={d['dl_rel']}BW, PC_rel={d['pc_rel']}BW",
        ),
        (
            "TYPE_13",
            sex_known and lt("apr", 0.74) and gte("dl_rel", round(0.80 * dl_eli + 0.20 * dl_reg, 2)) and (lt("eti", 0.92) or (tts_30_s is not None and tts_30_s > tts_reg_s)),
            f"APR={d['apr']}, DL_rel={d['dl_rel']}BW, ETI={d['eti']}, TTS={d['tts_30_ms']}ms",
        ),
        (
            "TYPE_14",
            (tts_30_s is not None and tts_30_s > tts_danger_s)
            or (tts_30_s is not None and tts_30_s > tts_reg_s and gt("land_pf_bw", 4.50))
            or abs_gt("tts_asym", 20.0),
            f"TTS30={d['tts_30_ms']}ms, LAND_PF={d['land_pf_bw']}BW, TTS_ASYM={d['tts_asym']}%",
        ),
    ]

    all_rows = []
    triggered = []
    for code, is_hit, observed in evaluations:
        meta = SUBTYPE_CATALOG[code]
        row = {
            **meta,
            "triggered": bool(is_hit),
            "observed": observed.replace("None%", "未测").replace("Nonems", "未测").replace("None", "—"),
        }
        all_rows.append(row)
        if is_hit:
            triggered.append(row)

    # Sort triggered by priority P0 -> P1 -> P2 -> P3
    prio_rank = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    triggered.sort(key=lambda r: prio_rank.get(r["priority"], 9))
    return {
        "triggered": triggered,
        "triggered_codes": [t["code"] for t in triggered],
        "all_14": all_rows,
    }


def _classify_12_archetype(
    d: dict[str, Any],
    gate_a: dict[str, Any],
    tier_info: dict[str, Any],
    last_macro_archetype: dict[str, Any] | None,
    sex: str = "male",
) -> dict[str, Any]:
    """
    Deterministic Primary Coupled Archetype (A01..A12) from the 4 Cross-Test Differential Clusters.
    In L3 mode, freezes and inherits the last L1/L2 macro archetype.
    """
    if tier_info["tier"] == "L3" and last_macro_archetype:
        return {
            **last_macro_archetype,
            "frozen_l3": True,
            "note": "L3 赛季高频监控模式：宏观周期画像已冻结继承最近一次全量评测结果，当前仅动态微调周容量与强度系数。",
        }

    sex_canon = standards.normalize_sex(sex)
    sex_known = sex_canon in ("male", "female")
    ref_sex = sex_canon if sex_known else "male"
    imtp_reg, imtp_eli = standards.get_tier_pair("imtp_rel_measured", ref_sex)
    sq_reg, sq_eli = standards.get_tier_pair("sq_rel", ref_sex)
    dl_reg, dl_eli = standards.get_tier_pair("dl_rel", ref_sex)
    dj_reg, dj_eli = standards.get_tier_pair("dj30_rsi_ft", ref_sex)
    rfd_reg, rfd_eli = standards.get_tier_pair("rfd_bw_s", ref_sex)
    rfdi_reg, rfdi_eli = standards.get_tier_pair("rfdi_pct", ref_sex)
    bcr_reg, bcr_eli = standards.get_tier_pair("bcr", ref_sex)
    usr_reg, _ = standards.get_tier_pair("usr", ref_sex)
    eur_lo, eur_hi = standards.get_tier_spec("eur", ref_sex)["regular"]
    dsi_lo, dsi_hi = standards.get_tier_spec("dsi_measured", ref_sex)["regular"]
    tts_reg, _ = standards.get_tier_pair("tts_30_ms", ref_sex)
    tts_danger = float(standards.get_tier_spec("tts_30_ms", ref_sex)["danger"])

    imtp = d.get("imtp_rel")
    dsi = d.get("dsi")
    bcr = d.get("bcr")
    eta250 = d.get("eta_250")
    rfd_bw = d.get("rfd_bw_s")
    eur = d.get("eur")
    ttt = d.get("cmj_ttt_ms")
    dj30_rsi = d.get("dj30_rsi_ft")
    dj30_ct = d.get("dj30_ct_ms")
    gamma = d.get("gamma_dj")
    usr = d.get("usr")
    ila = d.get("ila_rsi_pct")
    tts = d.get("tts_30_ms")
    land_pf = d.get("land_pf_bw")
    sdi = d.get("sdi_10_pct")
    hk = d.get("hk_ratio")
    sq = d.get("sq_rel")
    dl = d.get("dl_rel")

    # Deterministic hierarchical discrimination across the 12 coupled archetypes (sex-stratified!)
    code = "A01"
    if sex_known and (dj30_rsi or 0) >= dj_eli and ((tts or 0) > tts_danger or ((tts or 0) > tts_reg and (land_pf or 0) > 4.5)):
        code = "A11"  # 高刚度脆性弹簧型（能弹不能刹）
    elif sex_known and (imtp is not None and imtp >= imtp_eli) and ((dsi is not None and dsi < dsi_lo) or (eta250 is not None and eta250 < rfdi_reg) or (rfd_bw is not None and rfd_bw < rfd_reg)):
        code = "A02"  # 绝对力冗余-点火滞后型
    elif sex_known and (imtp is not None and imtp < imtp_eli) and (dsi is not None and dsi > dsi_hi) and (bcr is not None and bcr < bcr_reg):
        code = "A04"  # 空身弹簧-扛荷塌陷型
    elif sex_known and (imtp is not None and imtp < imtp_eli) and (dsi is not None and dsi > dsi_hi) and ((sq or 9) < 0.5 * (sq_reg + sq_eli) or (dl or 9) < 0.5 * (dl_reg + dl_eli)):
        code = "A05"  # 纯力量天花板受限型
    elif (usr is not None and usr < usr_reg) or (ila is not None and ila > 15.0):
        code = "A10"  # 单腿叉腰刚度坍塌型
    elif sex_known and (gamma is not None and gamma < 0.88) and (dj30_rsi is not None and dj30_rsi >= 0.55 * dj_eli + 0.45 * dj_reg):
        code = "A09"  # 高冲击离心屈服型
    elif (eur is not None and eur > eur_hi) and (ttt is not None and ttt > 700):
        code = "A07"  # 深度反弓依赖-启动迟缓型
    elif sex_known and (eur is not None and eur < eur_lo) and (imtp is not None and imtp >= imtp_eli):
        code = "A08"  # 刚性向心-弹性失用型
    elif sex_known and (hk is not None and hk > 1.32) and (imtp is not None and imtp >= imtp_eli):
        code = "A06"  # 髋强膝弱-后链偏科型
    elif (bcr is not None and bcr >= bcr_eli) and (dj30_ct is not None and dj30_ct > 235):
        code = "A03"  # 杠铃内行-空身慢弹型
    elif sdi is not None and sdi > 18.0:
        code = "A12"  # 峰值尚可-连续刚度速衰型
    elif (
        sex_known
        and (imtp is not None and imtp >= imtp_eli)
        and any(x is not None for x in (dsi, eur, dj30_rsi, bcr, eta250))
        and (eta250 is None or eta250 >= rfdi_eli)
        and (rfd_bw is None or rfd_bw >= rfd_eli)
        and (dsi is None or dsi_lo <= dsi <= dsi_hi)
        and (sdi is None or sdi < 14.0)
        and not gate_a["veto"]
    ):
        code = "A01"  # 六边形全能高阶爆发型
    else:
        if sex_known and imtp is not None and imtp < imtp_eli and dsi is not None and dsi > dsi_hi:
            code = "A05"
        elif dsi is not None and dsi < dsi_lo:
            code = "A02"
        elif sdi is not None and sdi > 16.0:
            code = "A12"
        elif (ttt is not None and ttt > 820) and (dj30_ct is not None and dj30_ct > 240):
            code = "A07"
        else:
            return {
                "code": "—",
                "name": "未分级，需补充性别资料" if not sex_known else "暂无明确分型",
                "bottleneck": "请补充性别资料后再对照常模分型。" if not sex_known else "请结合实测和历史复核。",
                "frozen_l3": False,
                "safety_lock_pinned": gate_a["veto"],
                "note": "缺失性别，已暂停依赖性别的常模定型" if not sex_known else "未命中明确画像",
            }

    meta = ARCHETYPE_CATALOG[code]
    return {
        **meta,
        "frozen_l3": False,
        "safety_lock_pinned": gate_a["veto"],
        "note": (
            "顶层红色安全门控已锁定：该画像训练处方由 P0 制动/对称风控优先接管。"
            if gate_a["veto"]
            else "分型仅供训练方向参考，当日调整以个人监测和安全复核为先。"
        ),
    }


def _compute_l2_5d24_code(d: dict[str, Any], sex: str = "unknown") -> dict[str, Any]:
    """
    Backward-compatible 5-Dimension 24-Subtype base workbench mapping
    (Strength × Velocity/DSI × SSC × Symmetry × Braking) for L2 field fallback.
    """
    sex_canon = standards.normalize_sex(sex)
    sex_known = sex_canon in ("male", "female")
    ref_sex = sex_canon if sex_known else "male"
    sq_reg, sq_eli = standards.get_tier_pair("sq_rel", ref_sex)
    eur_lo, eur_hi = standards.get_tier_spec("eur", ref_sex)["regular"]
    dsi_lo, dsi_hi = standards.get_tier_spec("dsi_measured", ref_sex)["regular"]
    asym_reg, _ = standards.get_tier_pair("cmj_asym_ecc_abs", ref_sex)
    tts_reg, _ = standards.get_tier_pair("tts_30_ms", ref_sex)

    sq = d.get("sq_rel")
    dsi = d.get("dsi")
    eur = d.get("eur")
    asym_candidates = [
        abs(float(v))
        for v in (
            d.get("ila_rsi_pct"),
            d.get("cmj_asym_ecc"),
            d.get("cmj_asym_con"),
            (100.0 - float(d["sl_cmj_lsi_pct"])) if d.get("sl_cmj_lsi_pct") is not None else None,
        )
        if v is not None
    ]
    ila = max(asym_candidates) if asym_candidates else 0.0
    tts = d.get("tts_30_ms")

    dim_vel = "V-" if (dsi is not None and dsi < dsi_lo) else ("V+" if (dsi is not None and dsi > dsi_hi) else "V0")
    dim_ssc = "E+" if (eur is not None and eur_lo <= eur <= eur_hi) else "E-"
    dim_sym = "A!" if ila > asym_reg else "A0"
    dim_brk = "B!" if (tts is not None and tts > tts_reg) else "B0"

    if not sex_known:
        return {
            "code": "5D24-UNGRADED-SEX",
            "vector": f"S?/{dim_vel}/{dim_ssc}/{dim_sym}/{dim_brk}",
            "ungraded_missing_sex": True,
            "desc": f"未分级（需补充性别资料以评估相对力量维）· 力速{dim_vel} · SSC{dim_ssc} · 对称{dim_sym} · 制动{dim_brk}",
        }

    dim_str = "S+" if (sq is not None and sq >= round(0.75 * sq_eli + 0.25 * sq_reg, 2)) else "S-"
    idx_s = 0 if dim_str == "S+" else 1
    idx_v = {"V-": 0, "V0": 1, "V+": 2}[dim_vel]
    idx_e = 0 if dim_ssc == "E+" else 1
    idx_a = 1 if (dim_sym == "A!" or dim_brk == "B!") else 0
    subtype_num = idx_s * 12 + idx_v * 4 + idx_e * 2 + idx_a + 1
    return {
        "code": f"5D24-{subtype_num:02d}",
        "vector": f"{dim_str}/{dim_vel}/{dim_ssc}/{dim_sym}/{dim_brk}",
        "ungraded_missing_sex": False,
        "desc": f"底座 5 维 24 亚型兼容编码 #{subtype_num:02d}（力量{dim_str} · 力速{dim_vel} · SSC{dim_ssc} · 对称{dim_sym} · 制动{dim_brk}）",
    }


def _build_dj_box_curve(d: dict[str, Any], norm: dict[str, Any]) -> dict[str, Any]:
    """
    Builds multi-box-height (20/30/45/60cm) CT & RSI dual-axis curve and finds
    exact optimal training box height (max RSI with CT <= 250ms).
    """
    pts = []
    for height in (20, 30, 45, 60):
        key = f"dj{height}"
        rsi = d.get(key + "_rsi_ft", norm.get(key + "_rsi_ft"))
        ct = norm.get(key + "_ct_s")
        if rsi is not None and ct and ct > 0:
            pts.append(dict(box_cm=height, rsi=rsi, ct_ms=ct * 1000, estimated=False))
    locked = d["gamma_dj"] is not None and d["gamma_dj"] < .88
    candidates = [p for p in pts if p["ct_ms"] <= 250 and (not locked or p["box_cm"] <= 30)]
    best = max(candidates, key=lambda p: p["rsi"]) if candidates and len(pts) >= 2 else {}
    return dict(available=bool(pts), points=pts, optimal_box_cm=best.get("box_cm"),
                optimal_rsi=best.get("rsi"), optimal_ct_ms=best.get("ct_ms"), yield_locked_30=locked)


def _build_30cm_tristate_phase(d: dict[str, Any], norm: dict[str, Any]) -> dict[str, Any]:
    """
    Projects 30cm TTS Braking Efficiency, 30cm DJ, 45cm DJ, and SL-DJ L/R (Akimbo)
    onto the Contact-Time / Effective-Stiffness phase plane.
    """
    bw_kg = d["bw_kg"]
    points = []

    def _stiff_kn_kg(ct_ms: float | None, rsi: float | None) -> float | None:
        if not ct_ms or not rsi:
            return None
        ct_s = ct_ms / 1000.0
        ft_s = rsi * ct_s
        denom = (ft_s + ct_s) / math.pi - ct_s / 4.0
        k = (bw_kg * math.pi * (ft_s + ct_s)) / (ct_s * ct_s * max(0.015, denom))
        return round(k / (1000.0 * bw_kg), 3)

    if d["dj30_ct_ms"] and d["dj30_rsi_ft"]:
        points.append({
            "id": "DJ30",
            "label": "30cm 双腿跌落跳",
            "ct_ms": d["dj30_ct_ms"],
            "stiffness_kn_kg": _stiff_kn_kg(d["dj30_ct_ms"], d["dj30_rsi_ft"]),
            "rsi": d["dj30_rsi_ft"],
        })
    if d["dj45_ct_ms"] and d["dj45_rsi_ft"]:
        points.append({
            "id": "DJ45",
            "label": "45cm 高箱跳深",
            "ct_ms": d["dj45_ct_ms"],
            "stiffness_kn_kg": _stiff_kn_kg(d["dj45_ct_ms"], d["dj45_rsi_ft"]),
            "rsi": d["dj45_rsi_ft"],
        })
    if d["sl_l_ct_ms"] and d["sl_l_rsi"]:
        points.append({
            "id": "SL_L",
            "label": "左腿叉腰跌落跳",
            "ct_ms": d["sl_l_ct_ms"],
            "stiffness_kn_kg": _stiff_kn_kg(d["sl_l_ct_ms"], d["sl_l_rsi"]),
            "rsi": d["sl_l_rsi"],
        })
    if d["sl_r_ct_ms"] and d["sl_r_rsi"]:
        points.append({
            "id": "SL_R",
            "label": "右腿叉腰跌落跳",
            "ct_ms": d["sl_r_ct_ms"],
            "stiffness_kn_kg": _stiff_kn_kg(d["sl_r_ct_ms"], d["sl_r_rsi"]),
            "rsi": d["sl_r_rsi"],
        })
    if d["tts_30_ms"]:
        # Braking dissipation index mapped to phase space reference
        brake_eff = round(max(0.10, min(0.85, 950.0 / max(450.0, d["tts_30_ms"]) * 0.45)), 3)
        points.append({
            "id": "TTS30",
            "label": "30cm 落地刹停控制",
            "ct_ms": round(min(420.0, d["tts_30_ms"] / 4.2), 1),
            "raw_tts_ms": d["tts_30_ms"],
            "stiffness_kn_kg": brake_eff,
            "rsi": None,
        })
    return {"points": points}


def _compute_mass_exchange_and_roi(d: dict[str, Any], norm: dict[str, Any]) -> dict[str, Any]:
    """
    1. Mass-Strength Exchange Rate (±2 kg simulation): computes exact delta in
       IMTP_rel, SQ_rel, and K_rel if body mass changes by -2kg or +2kg with fixed absolute force,
       plus exact absolute force gain needed to stay break-even per +2kg muscle gain.
    2. Partial-Derivative Top-3 Training ROI ranking based on normalized 6-week marginal gain.
    """
    bw = d["bw_kg"]
    imtp_n = None if d["imtp_is_proxy"] else d["imtp_pf_n"]
    sq_kg = norm["sq_1rm"]
    k_vert = d["k_vert_nm"]

    def _at_mass(m: float) -> dict[str, float]:
        w_n = m * G_ACCEL
        return {
            "mass_kg": round(m, 1),
            "imtp_rel": round(imtp_n / w_n, 2) if imtp_n else None,
            "sq_rel": round(sq_kg / m, 2) if sq_kg else None,
            "k_rel": round(k_vert / w_n, 1) if k_vert else None,
        }

    mass_scenarios = [_at_mass(bw - 2.0), _at_mass(bw), _at_mass(bw + 2.0)]
    mass_curve = [_at_mass(bw + delta) for delta in (-3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0)]
    breakeven_sq_gain_kg = round(2.0 * (sq_kg / bw), 1) if sq_kg else None
    breakeven_imtp_gain_n = round(2.0 * G_ACCEL * (imtp_n / (bw * G_ACCEL)), 0) if imtp_n else None

    # Marginal ROI sensitivity (partial derivative * realistic 6-week trainable increment)
    sex = norm.get("sex", "male")
    tts_reg, tts_eli = standards.get_tier_pair("tts_30_ms", sex)
    imtp_reg, imtp_eli = standards.get_tier_pair("imtp_rel_measured", sex)
    rfdi_reg, rfdi_eli = standards.get_tier_pair("rfdi_pct", sex)
    bcr_reg, bcr_eli = standards.get_tier_pair("bcr", sex)
    sdi_reg, sdi_eli = standards.get_tier_pair("sdi_10_pct", sex)
    candidates = []
    if d["tts_30_ms"] is not None and d["tts_30_ms"] > tts_reg:
        gap = (d["tts_30_ms"] - tts_eli) / 150.0
        candidates.append({
            "target": "30cm 落地刹停与本体减速控制 (TTS)",
            "metric": f"当前 {d['tts_30_ms']:.0f}ms → 目标 ≤{tts_reg:g}ms（精英 ≤{tts_eli:g}ms）",
            "roi_score": round(min(98.0, 62.0 + gap * 16.0), 1),
            "leverage_type": "P0 安全解锁",
            "why": "解除 P0 熔断红线后方能解锁高冲击增强式收益，损伤风险下降边际回报最高。",
        })
    if d["ila_rsi_pct"] is not None and d["ila_rsi_pct"] > 10.0:
        gap = (d["ila_rsi_pct"] - 8.0) / 4.0
        candidates.append({
            "target": f"单腿叉腰跌落对称与 {d['weak_side']} 补强",
            "metric": f"当前失衡 {d['ila_rsi_pct']:.1f}% → 目标 ≤8%",
            "roi_score": round(min(96.0, 58.0 + gap * 14.0), 1),
            "leverage_type": "P0/P1 动力链对称",
            "why": "消除健侧代偿泄漏，单脚起跳与变向推进力传递效率直接提升。",
        })
    if not d["imtp_is_proxy"] and d["dsi"] is not None and d["dsi"] > .80:
        gap = max(0.0, imtp_eli - d["imtp_rel"]) + max(0.0, (d["dsi"] or 0.7) - 0.75) * 4.0
        candidates.append({
            "target": "绝对最大力量底盘扩容 (IMTP / 后深蹲)",
            "metric": f"IMTP {d['imtp_rel']:.2f}BW (DSI {d['dsi']})",
            "roi_score": round(min(94.0, 56.0 + gap * 24.0), 1),
            "leverage_type": "P1 力量上限",
            "why": "当前神经动用率已接近上限，每增 +0.3BW 等长峰值力可直接拉升纵跳天花板。",
        })
    if not d["imtp_is_proxy"] and d["dsi"] is not None and d["dsi"] < .60:
        gap = max(0.0, 0.65 - (d["dsi"] or 0.65)) * 18.0 + max(0.0, rfdi_eli - (d["eta_250"] or rfdi_eli)) * 0.15
        candidates.append({
            "target": "250ms 早期点火速率与弹道转化 (高翻 / VBT)",
            "metric": f"DSI {d['dsi']} · η250 {d['eta_250']}% · RFD {d['rfd_bw_s']}BW/s",
            "roi_score": round(min(95.0, 60.0 + gap * 12.0), 1),
            "leverage_type": "P1 速度转化",
            "why": "沉睡力量库存巨大，释放 250ms 内有效募集无需增重即可立竿见影提升实战爆发。",
        })
    if d["sdi_10_pct"] is not None and d["sdi_10_pct"] > sdi_reg:
        gap = (d["sdi_10_pct"] - sdi_eli) / 5.0
        candidates.append({
            "target": "连续反应刚度耐力 (十连跳叉腰簇组)",
            "metric": f"SDI10 {d['sdi_10_pct']}% → 目标 ≤{sdi_eli:g}%",
            "roi_score": round(min(90.0, 54.0 + gap * 15.0), 1),
            "leverage_type": "P3 刚度维持",
            "why": "锁死末节高疲劳状态下的跟腱串联弹性刚度，降低跟腱炎与后程掉速。",
        })
    if d["gamma_dj"] is not None and d["gamma_dj"] < 0.88:
        gap = (0.96 - d["gamma_dj"]) * 10.0
        candidates.append({
            "target": "高冲击离心制动刚度 (渐进跳深脱敏)",
            "metric": f"Γ_DJ={d['gamma_dj']:.2f} → 目标 ≥0.96",
            "roi_score": round(min(88.0, 52.0 + gap * 16.0), 1),
            "leverage_type": "P2 离心抗冲击",
            "why": "脱敏腱器官保护性抑制，将 30cm 以上的下落动能真正转化为向上反弹冲量。",
        })
    if d["bcr"] is not None and d["bcr"] < bcr_reg:
        candidates.append({
            "target": "外负荷对抗传力 (悬挂高翻 BCR 提升)",
            "metric": f"BCR {d['bcr']:.2f} → 目标 ≥{bcr_eli:.2f}",
            "roi_score": round(min(87.0, 55.0 + (bcr_eli - d["bcr"]) * 180.0), 1),
            "leverage_type": "P1 躯干传力",
            "why": "提升有对抗、带负荷场景下的下肢到躯干三关节动量传递效率。",
        })

    candidates.sort(key=lambda c: c["roi_score"], reverse=True)
    return {
        "mass_scenarios": mass_scenarios,
        "mass_curve": mass_curve,
        "breakeven_sq_gain_kg": breakeven_sq_gain_kg,
        "breakeven_imtp_gain_n": breakeven_imtp_gain_n,
        "top3_roi": candidates[:3],
        "top5_roi": candidates[:5],
    }


def _fit_banister_ode_tapering(
    d: dict[str, Any],
    history_sessions: list[dict[str, Any]],
    cur_date: str | None = None,
    *,
    raw_input: dict[str, Any] | None = None,
    operating_mode: str = "production",
) -> dict[str, Any]:
    """
    Lab Pro Two-Compartment Banister Fitness-Fatigue Exploratory ODE:
      g[t+1] = g[t]*exp(-1/tau1) + w[t]
      h[t+1] = h[t]*exp(-1/tau2) + w[t]
      p[t]   = p0 + k1*g[t] - k2*h[t]
    Explicitly separates measured observations from modeled trajectory and measured
    daily training loads from preset weekly load assumptions. Without measured daily
    training loads, withholds formal optimal race-day / automatic taper recommendations.
    """
    raw_in = raw_input or {}
    daily_loads_raw = raw_in.get("daily_training_loads")
    has_measured_daily_loads = (
        isinstance(daily_loads_raw, list)
        and len(daily_loads_raw) >= 7
        and all(isinstance(v, (int, float)) and math.isfinite(float(v)) and float(v) >= 0.0 for v in daily_loads_raw)
    )

    raw_cur = d.get("rsi_mod")
    has_valid_cur = raw_cur is not None and math.isfinite(float(raw_cur)) and float(raw_cur) > 0.02
    rsimod_cur = float(raw_cur) if has_valid_cur else 0.54
    cur_has_vbt = d.get("vbt_velocity_loss_pct") is not None
    cur_has_rpe = d.get("session_rpe") is not None
    cur_vbt = float(d["vbt_velocity_loss_pct"]) if cur_has_vbt else 13.0
    cur_rpe = float(d["session_rpe"]) if cur_has_rpe else 7.2

    valid_hist = [
        s for s in history_sessions[-6:]
        if s.get("rsi_mod") is not None and math.isfinite(float(s["rsi_mod"])) and float(s["rsi_mod"]) > 0.02
    ]
    n_obs = len(valid_hist)
    is_illustrative = n_obs < 3 or not has_valid_cur

    obs_meta: list[dict[str, Any]] = []
    if is_illustrative:
        hist_pts = [
            (0, round(rsimod_cur * 0.99, 3), 11.0, 6.8),
            (7, round(rsimod_cur * 0.97, 3), 15.5, 8.2),
            (14, round(rsimod_cur * 0.95, 3), 18.0, 8.8),
            (21, round(rsimod_cur, 3), cur_vbt, cur_rpe),
        ]
        for day_i, val_i, _, _ in hist_pts:
            obs_meta.append({
                "day_idx": day_i,
                "rsimod": val_i,
                "test_date": None,
                "synthetic": True,
                "has_measured_rpe": False,
                "has_measured_vbt": False,
            })
    else:
        dated_rows: list[tuple[int, date | None, dict[str, Any]]] = []
        for idx_s, s in enumerate(valid_hist):
            try:
                dt_s = parse_flexible_date(s["test_date"]) if s.get("test_date") else None
            except ValueError:
                dt_s = None
            dated_rows.append((idx_s, dt_s, s))
        try:
            cur_dt_obj = parse_flexible_date(cur_date) if cur_date else None
        except ValueError:
            cur_dt_obj = None

        use_real_dates = cur_dt_obj is not None and all(dt_o is not None for _, dt_o, _ in dated_rows)
        if use_real_dates:
            dated_rows.sort(key=lambda tup: (tup[1], tup[0]))  # type: ignore[arg-type]

        hist_pts = []
        day_cursor = 0
        for i, (_, dt_s, s) in enumerate(dated_rows):
            if i > 0:
                if use_real_dates:
                    raw_gap = (dt_s - dated_rows[i - 1][1]).days  # type: ignore[operator]
                    if raw_gap == 0:
                        day_cursor += 0  # Same-day retest stays on the same calendar day!
                    elif raw_gap > 0:
                        day_cursor += min(60, raw_gap)
                    else:
                        day_cursor += 0
                else:
                    day_cursor += 7
            has_vl_s = s.get("vbt_velocity_loss_pct") is not None
            has_rpe_s = s.get("session_rpe") is not None
            vl_s = float(s["vbt_velocity_loss_pct"]) if has_vl_s else 12.0
            rpe_s = float(s["session_rpe"]) if has_rpe_s else 7.0
            hist_pts.append((day_cursor, float(s["rsi_mod"]), vl_s, rpe_s))
            obs_meta.append({
                "day_idx": day_cursor,
                "rsimod": float(s["rsi_mod"]),
                "test_date": s.get("test_date"),
                "synthetic": False,
                "has_measured_rpe": has_rpe_s,
                "has_measured_vbt": has_vl_s,
            })

        if use_real_dates:
            final_gap = (cur_dt_obj - dated_rows[-1][1]).days  # type: ignore[operator]
            if final_gap == 0:
                day_cursor += 0
            elif final_gap > 0:
                day_cursor += min(60, final_gap)
        else:
            day_cursor += 7
        hist_pts.append((day_cursor, rsimod_cur, cur_vbt, cur_rpe))
        obs_meta.append({
            "day_idx": day_cursor,
            "rsimod": rsimod_cur,
            "test_date": cur_date,
            "synthetic": False,
            "has_measured_rpe": cur_has_rpe,
            "has_measured_vbt": cur_has_vbt,
        })

    days_total = max(16, hist_pts[-1][0] + 15)  # historical span + 14-day taper forecast
    obs_days = np.array([p[0] for p in hist_pts], dtype=int)
    obs_y = np.array([p[1] for p in hist_pts], dtype=np.float64)

    w = np.zeros(days_total, dtype=np.float64)
    taper_start = int(obs_days[-1]) + 1
    if has_measured_daily_loads:
        supplied = [float(v) for v in daily_loads_raw]  # type: ignore[union-attr]
        hist_len = int(obs_days[-1]) + 1
        if len(supplied) >= hist_len:
            w[:hist_len] = np.asarray(supplied[-hist_len:], dtype=np.float64)
        else:
            w[hist_len - len(supplied) : hist_len] = np.asarray(supplied, dtype=np.float64)
    else:
        for idx in range(len(hist_pts)):
            d_start = hist_pts[idx][0]
            d_end = hist_pts[idx + 1][0] if idx + 1 < len(hist_pts) else hist_pts[-1][0] + 1
            vbt_vl = hist_pts[idx][2]
            rpe = hist_pts[idx][3]
            daily_load = (rpe / 10.0) * (1.0 + vbt_vl / 40.0)
            for day in range(d_start, min(max(d_start + 1, d_end), days_total)):
                w[day] = daily_load if (day % 7 in (0, 1, 3, 4)) else 0.15

    for dt_i, day in enumerate(range(taper_start, days_total)):
        taper_factor = 0.65 * math.exp(-dt_i / 8.0) + 0.22
        w[day] = (0.75 * taper_factor) if (dt_i % 2 == 0) else 0.08

    def _sim(params: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        tau1, tau2, k1, k2, p0 = params
        g = np.zeros(days_total, dtype=np.float64)
        h = np.zeros(days_total, dtype=np.float64)
        e1 = math.exp(-1.0 / tau1)
        e2 = math.exp(-1.0 / tau2)
        for t in range(1, days_total):
            g[t] = g[t - 1] * e1 + w[t - 1]
            h[t] = h[t - 1] * e2 + w[t - 1]
        p = p0 + k1 * g - k2 * h
        return g, h, p

    p0_init = float(np.mean(obs_y))
    x0 = np.array([38.0, 11.0, 0.0085, 0.0155, p0_init], dtype=np.float64)
    bounds_low = np.array([22.0, 5.0, 0.001, 0.002, p0_init * 0.70])
    bounds_high = np.array([60.0, 20.0, 0.035, 0.060, p0_init * 1.25])

    def _residuals(params: np.ndarray) -> np.ndarray:
        _, _, p = _sim(params)
        reg = np.array([(params[0] - 40.0) * 0.0004, (params[1] - 11.0) * 0.0008])
        return np.concatenate([p[obs_days] - obs_y, reg])

    res = optimize.least_squares(_residuals, x0, bounds=(bounds_low, bounds_high), max_nfev=200)
    tau1, tau2, k1, k2, p0 = [float(v) for v in res.x]
    g, h, p = _sim(res.x)

    forecast_slice = p[taper_start:]
    best_offset = int(np.argmax(forecast_slice)) + 1
    peak_rsimod = float(forecast_slice[best_offset - 1])
    gain_pct = ((peak_rsimod - float(p[obs_days[-1]])) / max(0.1, float(p[obs_days[-1]]))) * 100.0

    t0 = int(obs_days[-1])
    rel_days = [int(i - t0) for i in range(days_total)]
    rmse = float(np.sqrt(np.mean((p[obs_days] - obs_y) ** 2)))
    formal_eligible = (not is_illustrative) and (has_measured_daily_loads or operating_mode == "research_legacy")
    exp_window = [max(1, best_offset - 2), min(14, best_offset + 1)]

    if is_illustrative:
        summary_txt = "同测法历史数据不足（需至少 3 场历史 + 本场实测），暂不作个人减量曲线拟合。"
    elif not has_measured_daily_loads:
        summary_txt = (
            f"缺少连续实测日训练负荷（当前按预设周内 4 练模式拟合，仅供科研探索，不作正式最佳比赛日或自动减量推荐；"
            f"探索曲线峰值位于第 +{best_offset} 天，相对模型当前值 {gain_pct:+.1f}%）。"
        )
    else:
        summary_txt = (
            f"基于连续实测日负荷与同协议历史拟合：参考减量窗口为第 +{exp_window[0]} 至 +{exp_window[1]} 天"
            f"（模型峰值第 +{best_offset} 天，变化 {gain_pct:+.1f}%），请结合赛程与身体状态人工确认。"
        )

    return {
        "illustrative": is_illustrative,
        "operating_mode": operating_mode,
        "has_measured_daily_loads": has_measured_daily_loads,
        "load_source": "measured_daily_loads" if has_measured_daily_loads else "assumed_4day_weekly_pattern",
        "formal_recommendation_eligible": formal_eligible,
        "recommended_race_day": best_offset if formal_eligible else None,
        "recommended_window_days": exp_window if formal_eligible else None,
        "exploratory_model_peak_day": best_offset,
        "tau_fitness_days": round(tau1, 1),
        "tau_fatigue_days": round(tau2, 1),
        "k1_fitness": round(k1, 4),
        "k2_fatigue": round(k2, 4),
        "fit_rmse": round(rmse, 4),
        "optimal_taper_day": best_offset,
        "optimal_window_days": exp_window,
        "peak_predicted_rsimod": round(peak_rsimod, 3),
        "predicted_gain_pct": round(gain_pct, 1),
        "series": {
            "rel_days": rel_days,
            "fitness": [round(float(v), 2) for v in g],
            "fatigue": [round(float(v), 2) for v in h],
            "predicted_rsimod": [round(float(v), 3) for v in p],
            "daily_load": [round(float(v), 2) for v in w],
            "daily_load_is_assumed": not has_measured_daily_loads,
            "observed_points": [
                {
                    "rel_day": int(m["day_idx"] - t0),
                    "rsimod": round(float(m["rsimod"]), 3),
                    "test_date": m["test_date"],
                    "point_type": "synthetic_anchor" if m["synthetic"] else "measured_observation",
                    "has_measured_rpe": m["has_measured_rpe"],
                    "has_measured_vbt": m["has_measured_vbt"],
                }
                for m in obs_meta
            ],
        },
        "summary": summary_txt,
        "model_governance": reliability_stats.build_model_governance(
            model_id="banister_two_compartment_ode",
            model_name_zh="Banister 双室体能-疲劳探索拟合 (VBT/力台)",
            assumptions=[
                "假设体能与疲劳呈双指数线性叠加，未纳入睡眠、伤病、赛程压力等混杂因素",
                "缺少连续实测日负荷时采用预设周四练假设，拟合外推不具因果保证",
            ],
            parameter_source="实测日负荷（若有）或预设周四练模式 + 同协议 mRSI 历史",
            sample_n=n_obs + (1 if has_valid_cur else 0),
            validation_status="unvalidated_exploratory",
            intended_use="research_and_onsite_review_only",
            coach_notice="仅供科研探索与趋势可视化参考，不提供负荷效果保证、最佳赛日承诺或复出许可。",
        ),
    }


def _compute_readiness_summary(
    d: dict[str, Any],
    gate_a: dict[str, Any],
    gate_b: dict[str, Any],
    subtypes: dict[str, Any],
    archetype: dict[str, Any],
    tier_info: dict[str, Any],
) -> dict[str, Any]:
    """
    Head Coach Brief View payload: Traffic light (RED / AMBER / GREEN) + 3 crisp <=20-char redlines.
    """
    if gate_a["veto"] or gate_b["triggered"]:
        light = "RED"
        light_label = "红灯 · 风控熔断"
    elif gate_a["warning"] or gate_b["status"] == "CAUTION" or len(subtypes["triggered"]) >= 3:
        light = "AMBER"
        light_label = "黄灯 · 定向纠偏"
    else:
        light = "GREEN"
        light_label = "绿灯 · 全量放行"

    redlines: list[str] = []
    if gate_a["veto"]:
        if (d["tts_30_ms"] or 0) > 1300:
            redlines.append("本周严禁高箱跳深，改做30cm落地定帧")
        elif (d["ila_rsi_pct"] or 0) > 15:
            redlines.append(f"单腿失衡超15%，先练{d['weak_side']}补强")
        else:
            redlines.append("隐性代偿报警，暂停高冲击单腿跳跃")
    if gate_b["triggered"]:
        redlines.append("模型提示下降，复测并减少高负荷训练")
    if d["imtp_is_proxy"]:
        redlines.append("IMTP 为估算，先补实测")
    elif d["dsi"] is not None and d["dsi"] < 0.60:
        redlines.append("优先评估快速与弹道发力")
    elif d["dsi"] is not None and d["dsi"] > 0.80:
        redlines.append("优先评估相对最大力量")

    if d["gamma_dj"] is not None and d["gamma_dj"] < 0.88:
        redlines.append("高箱跳深屈服，本周箱高锁死30cm内")
    if d["sdi_10_pct"] is not None and d["sdi_10_pct"] > 18.0:
        k = d["hop10_inflection_k"]
        redlines.append(f"复核第 {k} 跳前后表现" if k else "衰减偏大，补测逐跳曲线")

    if not redlines:
        redlines = [
            "以同协议个人趋势复核状态",
            "先核对缺测项和侧差",
            "每周跟踪 CMJ 变化",
        ]
    while len(redlines) < 3:
        if tier_info["tier"] == "L3":
            redlines.append(f"本周负荷系数：容量×{gate_b['volume_coeff']:.2f} 强度×{gate_b['intensity_coeff']:.2f}")
        else:
            redlines.append(f"核心画像：{archetype['name'][:13]}")
        if len(redlines) < 3:
            redlines.append("课前先做5分钟叉腰踝刚度激活热身")

    return {
        "light": light,
        "light_label": light_label,
        "coach_redlines": redlines[:3],
        "volume_coeff": gate_b["volume_coeff"],
        "intensity_coeff": gate_b["intensity_coeff"],
    }


def _build_formula_traces(d: dict[str, Any], norm: dict[str, Any]) -> dict[str, str]:
    bw = d["bw_kg"]
    bw_n = d["bw_n"]
    traces = {}
    if d["imtp_rel"] is not None:
        if d["imtp_is_proxy"]:
            traces["imtp_rel"] = f"L2 回归代理 = 1.62 × SQ_rel({d['sq_rel']}) + 1.65 = {d['imtp_rel']} BW"
            if d["sq_rel"] is None:
                traces["imtp_rel"] = f"L2 回归代理 = 1.32 × DL_rel({d['dl_rel']}) + 1.72 = {d['imtp_rel']} BW"
        else:
            traces["imtp_rel"] = f"PF_IMTP({d['imtp_pf_n']}N) / BW_N({bw_n}N) = {d['imtp_rel']} BW"
    if d["dsi"] is not None:
        traces["dsi"] = f"PF_CMJ({norm['cmj_pf_n']:.0f}N) / PF_IMTP({d['imtp_pf_n']}N) = {d['dsi']:.3f}"
    if d["bcr"] is not None:
        traces["bcr"] = f"HangClean({norm['pc_1rm']:.0f}kg) / Squat({norm['sq_1rm']:.0f}kg) = {d['bcr']:.3f} (高抓60%折算={d['snatch_equiv_kg']}kg)"
    if d["apr"] is not None:
        traces["apr"] = f"Squat({norm['sq_1rm']:.0f}kg) / Deadlift({norm['dl_1rm']:.0f}kg) = {d['apr']:.3f} (H/K={d['hk_ratio']:.2f})"
    if d["eur"] is not None:
        traces["eur"] = f"H_CMJ({d['cmj_h_cm']}cm) / H_SJ({d['sj_h_cm']}cm) = {d['eur']:.3f}"
    if d["rsi_mod"] is not None:
        method = norm["cmj_height_method"]
        has_calc_pair = bool(norm.get("cmj_ttt_s")) and any(
            norm.get(k) is not None for k in ("cmj_h_m", "cmj_h_imp_cm", "cmj_h_ft_cm")
        )
        if has_calc_pair:
            traces["rsi_mod"] = f"跳高(m) / 起跳耗时(s) · {method} = {d['rsi_mod']:.4f} m/s"
        else:
            traces["rsi_mod"] = f"设备提供 mRSI = {d['rsi_mod']:.4f} m/s"
    if d["dj30_rsi_ft"] is not None:
        traces["dj30_rsi_ft"] = f"FT({d['dj30_ft_ms']}ms) / CT({d['dj30_ct_ms']}ms) = {d['dj30_rsi_ft']:.2f} (RSI_JH={d['dj30_rsi_jh']})"
        if d["dj30_ct_ms"] is None:
            traces["dj30_rsi_ft"] = "设备报告 FT/CT，缺少触地时间"
    if d["dj45_rsi_jh"] is not None:
        traces["dj45_rsi_jh"] = f"45 cm DJ 跳高(m) / CT(s) = {d['dj45_rsi_jh']:.3f} m/s"
    if d["gamma_dj"] is not None:
        traces["gamma_dj"] = f"RSI_DJ45({d['dj45_rsi_ft']}) / RSI_DJ30({d['dj30_rsi_ft']}) = {d['gamma_dj']:.3f}"
    if d["k_vert_nm"] is not None:
        traces["k_vert"] = f"Morin正弦半波模型: K_vert={d['k_vert_nm']:.0f} N/m, K_rel={d['k_rel']} BW/m"
    if d["sdi_10_pct"] is not None:
        traces["sdi_10"] = f"(K_2-4 - K_8-10) / K_2-4 × 100% = {d['sdi_10_pct']}% (拐点第 {d['hop10_inflection_k'] or '无'} 跳)"
        if not norm.get("hop10_hops"):
            traces["sdi_10"] = "仅提供 SDI 汇总值，无逐跳实测或拐点。"
    if d["ila_rsi_pct"] is not None:
        traces["ila_rsi"] = f"|RSI_L({d['sl_l_rsi']}) - RSI_R({d['sl_r_rsi']})| / max × 100% = {d['ila_rsi_pct']}%"
    if d["tts_30_ms"] is not None:
        traces["tts_30"] = f"落地 Fz>20N 起至连续 500ms 稳定于 [0.95BW, 1.05BW] = {d['tts_30_ms']:.0f} ms"
    return traces

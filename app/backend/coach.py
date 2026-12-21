"""
Coach Dashboard Evaluation, Zero-Jargon Visual Payloads, and Selectable Training Plans.

Directly anchored to the Two-Tier (普通组 Regular & 精英组 Elite) key metrics in
Professional Analysis (`standards.py` & `biomechanics_engine.py`), evaluating the
three core athletic bottlenecks:
  1. 双侧不对称性 (asymmetry: 左右腿不均衡 / 单侧偏载)
  2. 绝对力量较弱 (strength: 底盘力量不足 / 弹跳高但深蹲高翻弱)
  3. 弹性利用率低 (elasticity: 下蹲借力差 / 快速点火与反弹转化低)

Ranks multiple shortcomings by severity, recommends fixing the worst first, and
exposes all detected options (+ primary/secondary combo) so the coach can choose.
Strictly zero math/scientific acronyms in all user-facing strings.
"""

from __future__ import annotations

from typing import Any

from .coach_guidance import build_dimension_advice, comparisons, decision_sections, guide
from .standards import get_tier_pair, get_tier_spec, normalize_sex


def _has_results(d, n):
    keys = ("cmj_h_cm", "cmja_h_cm", "rsi_mod", "cmj_pf_bw", "sj_h_cm", "sq_rel", "dl_rel", "pc_rel",
            "imtp_rel", "floor_clean_rel", "sdi_10_pct", "dj30_rsi_ft", "dj45_rsi_ft", "ila_rsi_pct",
            "ila_h_pct", "tts_30_ms", "tts_l_ms", "tts_r_ms", "cmj_asym_ecc", "cmj_asym_power", "cmj_asym_con",
            "hop10_asym_pct", "tts_asym", "dj30_asym_pct", "sl_cmj_asym_pct", "dj30_ct_ms", "eta_250",
            "cmj_peak_power_w_kg", "cmj_ttt_ms", "cmj_epf_bw", "straight10_rsi_ft", "sl_cmj_l_h_cm", "sl_cmj_r_h_cm",
            "rfd_bw_s", "sl_l_rsi", "sl_r_rsi", "land_pf_bw", "sldj_l_h_m", "sldj_r_h_m")
    return any(d.get(k) is not None or n.get(k) is not None for k in keys)
CAPABILITY_ORDER = ("asymmetry", "strength", "elasticity")


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def _ruler_higher(val: float, reg_lo: float, eli_lo: float, top_hi: float) -> float:
    """Maps a 'higher-is-better' metric onto [0, 100] with reg_lo=38 and eli_lo=72."""
    if val < reg_lo:
        span = max(1e-6, reg_lo * 0.45)
        return round(_clamp(38.0 * (1.0 - (reg_lo - val) / span), 4.0, 37.5), 1)
    if val <= eli_lo:
        return round(38.0 + 34.0 * ((val - reg_lo) / max(1e-6, eli_lo - reg_lo)), 1)
    return round(_clamp(72.0 + 26.0 * ((val - eli_lo) / max(1e-6, top_hi - eli_lo)), 72.0, 98.0), 1)


def _ruler_lower(val: float, eli_hi: float, reg_hi: float, bad_hi: float) -> float:
    """Maps a 'lower-is-better' metric (like contact time or decay %) onto [0, 100] where right=better (reg=38, eli=72)."""
    if val <= eli_hi:
        return round(_clamp(72.0 + 24.0 * ((eli_hi - val) / max(1e-6, eli_hi)), 72.0, 96.0), 1)
    if val <= reg_hi:
        return round(38.0 + 34.0 * ((reg_hi - val) / max(1e-6, reg_hi - eli_hi)), 1)
    return round(_clamp(38.0 * (1.0 - (val - reg_hi) / max(1e-6, bad_hi - reg_hi)), 5.0, 37.5), 1)


def _ruler_window(val: float, reg_lo: float, reg_hi: float, eli_lo: float, eli_hi: float) -> float:
    """Maps a balanced-window metric (like EUR) onto [0, 100]: ideal core >=72, regular window 38..71, outside <38."""
    if eli_lo <= val <= eli_hi:
        mid = 0.5 * (eli_lo + eli_hi)
        half = max(1e-6, 0.5 * (eli_hi - eli_lo))
        closeness = 1.0 - min(1.0, abs(val - mid) / half)
        return round(74.0 + 18.0 * closeness, 1)
    if reg_lo <= val < eli_lo:
        frac = (val - reg_lo) / max(1e-6, eli_lo - reg_lo)
        return round(38.0 + 32.0 * frac, 1)
    if eli_hi < val <= reg_hi:
        frac = (reg_hi - val) / max(1e-6, reg_hi - eli_hi)
        return round(38.0 + 32.0 * frac, 1)
    span = max(0.08, reg_hi - reg_lo)
    dist = (reg_lo - val) if val < reg_lo else (val - reg_hi)
    return round(_clamp(36.0 * (1.0 - dist / span), 8.0, 36.0), 1)


def _zone_tag(score: float) -> str:
    if score >= 72.0:
        return "elite"
    if score >= 38.0:
        return "regular"
    return "below"


def _kg_hint(one_rm_kg: float | None, lo_pct: int, hi_pct: int | None = None) -> str:
    if not one_rm_kg or one_rm_kg <= 0:
        return ""
    lo = round(one_rm_kg * lo_pct / 100.0)
    if hi_pct and hi_pct != lo_pct:
        hi = round(one_rm_kg * hi_pct / 100.0)
        return f"按本次实测最大重量 {one_rm_kg:g} 公斤折算，建议挂片约 {lo} 至 {hi} 公斤"
    return f"按本次实测最大重量 {one_rm_kg:g} 公斤折算，建议挂片约 {lo} 公斤"


def _level_from_severity(score: int, measurable: bool, reached_elite: bool) -> tuple[str, str]:
    if not measurable:
        return "missing", "待补测相关项目"
    if score >= 70:
        return "severe", "严重短板 · 急需优先补"
    if score >= 38:
        return "moderate", "明显短板 · 建议重点补"
    if score >= 20:
        return "mild", "表现合格 · 可继续巩固"
    if reached_elite:
        return "elite", "达到精英组高水平"
    return "good", "达到普通组标准"


# Strength-to-jump conversion rule (力量转化 / 弹性一般).
# Suchomel, Nimphius & Stone 2016 (Sports Med 46:1419) and Suchomel et al. 2018: a back squat
# of >= 2.0x body mass marks the "strength reserve" phase, after which further jump gains come
# mainly from ballistic / plyometric work rather than more maximal strength.
# Team rule (coach-defined): with that strength base the countermovement jump should reach 60 cm.
# Below the elite jump line (47 cm) despite elite strength, conversion is rated poor.
STRONG_SQUAT_BW = 2.0
CONVERSION_JUMP_CM = 60.0
CONVERSION_POOR_CM = 47.0


def conversion_check(
    sq_rel: float | None,
    cmj_h: float | None,
    sj_h: float | None = None,
    *,
    height_method: str = "unspecified",
    sex: str | None = None,
) -> dict[str, Any] | None:
    sex_canon = normalize_sex(sex)
    if sex_canon not in ("male", "female"):
        return None
    is_female = sex_canon == "female"
    req_sq = 1.65 if is_female else STRONG_SQUAT_BW
    # #6: Impulse-momentum jump height is systematically lower than flight-time height
    if height_method == "impulse":
        target_cm = 40.0 if is_female else 52.0
        poor_cm = 32.0 if is_female else 42.0
    else:
        target_cm = 46.0 if is_female else CONVERSION_JUMP_CM
        poor_cm = 36.0 if is_female else CONVERSION_POOR_CM
    if sq_rel is None or cmj_h is None or sq_rel < req_sq or cmj_h >= target_cm:
        return None
    poor = cmj_h < poor_cm
    gap = round(target_cm - cmj_h, 1)
    penalty = (70.0 + min(20.0, (poor_cm - cmj_h) * 1.5)) if poor else (40.0 + min(28.0, gap * 1.6))
    sj_txt = f"，停稳起跳 {sj_h:g} 厘米" if sj_h is not None else ""
    grade = "力量转化差" if poor else "力量转化一般"
    note = (
        f"深蹲达到体重的 {sq_rel:.2f} 倍，原地下蹲跳 {cmj_h:g} 厘米{sj_txt}，"
        f"距队内 {target_cm:g} 厘米目标还差 {gap:g} 厘米，{grade}"
    )
    sc = _ruler_higher(cmj_h, poor_cm, target_cm, target_cm + 10.0)
    return {
        "grade": grade,
        "penalty": penalty,
        "note": note,
        "meter": {
            "label": "深蹲力量兑现成弹跳",
            "current": f"深蹲 {sq_rel:.2f} 倍体重 · 原地跳 {cmj_h:g} 厘米",
            "score": sc,
            "zone": _zone_tag(sc),
            "regular_ref": f"合格线 {poor_cm:g}厘米",
            "elite_ref": f"力量匹配线 {target_cm:g}厘米",
            "note": f"{grade}：力量够但跳不够高",
        },
    }


# ---------------------------------------------------------------------------
# 1. Dimension A: Bilateral Asymmetry (双侧不对称性 / 左右腿均衡度)
# ---------------------------------------------------------------------------
def _eval_asymmetry(d: dict[str, Any], n: dict[str, Any], tier_mode: str) -> dict[str, Any]:
    is_elite_mode = tier_mode == "elite"
    sex_canon = normalize_sex(n.get("sex"))
    sex = sex_canon if sex_canon in ("male", "female") else "male"
    sl_reg, sl_eli = get_tier_pair("sl_cmj_asym_pct", sex)
    con_reg, con_eli = get_tier_pair("cmj_asym_con_abs", sex)
    tts_a_reg, tts_a_eli = get_tier_pair("tts_asym_abs", sex)
    ct_d_reg, ct_d_eli = get_tier_pair("sl_ct_diff_ms", sex)
    usr_reg, usr_eli = get_tier_pair("usr", sex)
    tts_reg, tts_eli = get_tier_pair("tts_30_ms", sex)
    limit_pct = sl_eli if is_elite_mode else sl_reg
    danger_pct = float(get_tier_spec("sl_cmj_asym_pct", sex)["danger"])
    con_limit = con_eli if is_elite_mode else con_reg
    con_danger = float(get_tier_spec("cmj_asym_con_abs", sex)["danger"])
    tts_asym_limit = tts_a_eli if is_elite_mode else tts_a_reg
    tts_asym_danger = float(get_tier_spec("tts_asym_abs", sex)["danger"])
    ct_diff_limit = ct_d_eli if is_elite_mode else ct_d_reg
    usr_min = usr_eli if is_elite_mode else usr_reg
    tts_limit_ms = tts_eli if is_elite_mode else tts_reg

    ila_rsi = d.get("ila_rsi_pct")
    ila_h = d.get("ila_h_pct")
    sl_l_rsi, sl_r_rsi = d.get("sl_l_rsi"), d.get("sl_r_rsi")
    sl_l_ct, sl_r_ct = d.get("sl_l_ct_ms"), d.get("sl_r_ct_ms")
    sl_l_h = round(n["sldj_l_h_m"] * 100.0, 1) if n.get("sldj_l_h_m") else None
    sl_r_h = round(n["sldj_r_h_m"] * 100.0, 1) if n.get("sldj_r_h_m") else None
    sl_ct_diff = d.get("sl_ct_diff_ms")
    hop_asym = d.get("hop10_asym_pct")
    ecc_asym = d.get("cmj_asym_ecc")
    power_asym = d.get("cmj_asym_power")
    con_asym = d.get("cmj_asym_con")
    tts_asym = d.get("tts_asym")
    tts_ms = d.get("tts_30_ms")
    usr = d.get("usr")

    sl_cmj_asym = d.get('sl_cmj_asym_pct')
    sl_cmj_signed = d.get('sl_cmj_signed_pct')
    sl_dl_ratio = d.get('sl_dl_ratio')
    dj30_asym = d.get('dj30_asym_pct')
    sl_cmj_l = n.get('sl_cmj_l_h_cm')
    sl_cmj_r = n.get('sl_cmj_r_h_cm')
    measurable = any(v is not None for v in (ila_rsi, ila_h, sl_cmj_asym, sl_dl_ratio, dj30_asym, hop_asym, ecc_asym, power_asym, con_asym, tts_asym))

    # Determine weak leg vs overburdened strong leg in plain Chinese
    weak_leg = "弱侧腿"
    strong_leg = "强侧腿"
    if sl_l_rsi is not None and sl_r_rsi is not None and abs(sl_l_rsi - sl_r_rsi) > 0.01:
        if sl_l_rsi >= sl_r_rsi:
            weak_leg, strong_leg = "右腿", "左腿"
        else:
            weak_leg, strong_leg = "左腿", "右腿"
    elif sl_l_h is not None and sl_r_h is not None and ila_rsi is None and sl_l_h != sl_r_h:
        weak_leg, strong_leg = ("左腿", "右腿") if sl_l_h < sl_r_h else ("右腿", "左腿")
    else:
        candidates = [
            v for v in (sl_cmj_signed, hop_asym, dj30_asym, ecc_asym, power_asym, con_asym)
            if v is not None and abs(v) >= 1.0
        ]
        if not candidates and tts_asym is not None and abs(tts_asym) >= 1.0:
            candidates = [-tts_asym]
        if candidates:
            dominant = max(candidates, key=lambda v: abs(v))
            if dominant > 0:
                weak_leg, strong_leg = "右腿", "左腿"
            else:
                weak_leg, strong_leg = "左腿", "右腿"

    # Build zero-jargon bilateral visual comparison bars
    bars: list[dict[str, Any]] = []
    penalties: list[float] = []
    evidence_notes: list[str] = []

    def _share_from_signed(signed_pct: float) -> tuple[float, float]:
        # Unilateral max-normalized diff = (L - R) / max(L, R) * 100
        g = min(75.0, abs(signed_pct))
        if signed_pct >= 0:
            l_u, r_u = 100.0, max(15.0, 100.0 - g)
        else:
            r_u, l_u = 100.0, max(15.0, 100.0 - g)
        tot = l_u + r_u
        return round(l_u / tot * 100.0, 1), round(r_u / tot * 100.0, 1)

    def _share_from_mean_asym(signed_pct: float) -> tuple[float, float]:
        # Unified max-normalized formula across all bilateral & unilateral metrics: (L - R) / max(L, R) * 100
        return _share_from_signed(signed_pct)

    if ila_rsi is not None:
        gap = round(float(ila_rsi), 1)
        signed = float(d.get("ila_rsi_signed") if d.get("ila_rsi_signed") is not None else gap)
        l_share, r_share = _share_from_signed(signed)
        l_txt = f"左腿跳 {sl_l_h:g}厘米（触地 {sl_l_ct/1000:.2f}秒）" if (sl_l_h and sl_l_ct) else "左腿单脚反弹"
        r_txt = f"右腿跳 {sl_r_h:g}厘米（触地 {sl_r_ct/1000:.2f}秒）" if (sl_r_h and sl_r_ct) else "右腿单脚反弹"
        st = "danger" if gap > danger_pct else ("warn" if gap > limit_pct else "ok")
        bars.append({
            "label": "单脚跳落地反弹",
            "left_share": l_share,
            "right_share": r_share,
            "diff_pct": gap,
            "weaker_side": "两侧相同" if gap == 0 else "右腿偏弱" if signed >= 0 else "左腿偏弱",
            "detail": f"{l_txt} vs {r_txt}，相差 {gap:g}%",
            "status": st, "limit_pct": limit_pct,
        })
        if gap > danger_pct:
            penalties.append(74.0 + min(24.0, (gap - danger_pct) * 2.4))
            evidence_notes.append(f"单脚落地再起跳时，左右腿反弹能力相差 {gap:g}%（{weak_leg}明显偏弱，已超过 15% 警戒线）")
        elif gap > limit_pct:
            penalties.append(44.0 + (gap - limit_pct) / max(1.0, danger_pct - limit_pct) * 26.0)
            evidence_notes.append(f"单脚落地反弹左右相差 {gap:g}%（超出当前标准 {limit_pct:g}% 上限，{weak_leg}偏弱）")
        elif gap >= limit_pct * 0.75:
            penalties.append(20.0)
    elif ila_h is not None:
        gap = round(float(ila_h), 1)
        signed = gap if (sl_l_h or 0) >= (sl_r_h or 0) else -gap
        l_share, r_share = _share_from_signed(signed)
        st = "danger" if gap > danger_pct else ("warn" if gap > limit_pct else "ok")
        bars.append({
            "label": "单脚跳高度对比",
            "left_share": l_share,
            "right_share": r_share,
            "diff_pct": gap,
            "weaker_side": "两侧相同" if gap == 0 else "右腿偏低" if signed >= 0 else "左腿偏低",
            "detail": f"左腿 {sl_l_h:g}厘米 vs 右腿 {sl_r_h:g}厘米，相差 {gap:g}%",
            "status": st, "limit_pct": limit_pct,
        })
        if gap > danger_pct:
            penalties.append(72.0 + min(24.0, (gap - danger_pct) * 2.2))
            evidence_notes.append(f"单脚跳高度左右相差 {gap:g}%（{weak_leg}明显跳得更低）")
        elif gap > limit_pct:
            penalties.append(42.0 + (gap - limit_pct) * 5.5)
            evidence_notes.append(f"单脚跳高度左右相差 {gap:g}%（超出 {limit_pct:g}% 范围）")
    if sl_cmj_asym is not None and sl_cmj_l is not None and sl_cmj_r is not None:
        gap = round(float(sl_cmj_asym), 1)
        signed = float(sl_cmj_signed or 0.0)
        l_share, r_share = _share_from_signed(signed)
        st = "danger" if gap > danger_pct else ("warn" if gap > limit_pct else "ok")
        bars.append({
            "label": "单脚原地跳高度",
            "left_share": l_share,
            "right_share": r_share,
            "diff_pct": gap,
            "weaker_side": "两侧相同" if gap == 0 else "右腿偏低" if signed >= 0 else "左腿偏低",
            "detail": f"左腿 {sl_cmj_l:g}厘米 vs 右腿 {sl_cmj_r:g}厘米，相差 {gap:g}%",
            "status": st, "limit_pct": limit_pct,
        })
        if gap > danger_pct:
            penalties.append(72.0 + min(24.0, (gap - danger_pct) * 2.2))
            evidence_notes.append(f"单脚原地跳高度左右相差 {gap:g}%（左 {sl_cmj_l:g}厘米 vs 右 {sl_cmj_r:g}厘米）")
        elif gap > limit_pct:
            penalties.append(42.0 + (gap - limit_pct) * 5.5)
            evidence_notes.append(f"单脚原地跳高度左右相差 {gap:g}%（超出 {limit_pct:g}% 范围）")

    if dj30_asym is not None:
        gap = round(abs(float(dj30_asym)), 1)
        l_share, r_share = _share_from_mean_asym(float(dj30_asym))
        st = "danger" if gap > danger_pct else ("warn" if gap > limit_pct else "ok")
        bars.append({
            "label": "落台反跳左右支撑",
            "left_share": l_share,
            "right_share": r_share,
            "diff_pct": gap,
            "weaker_side": "两侧相同" if gap == 0 else "右腿出力少" if dj30_asym >= 0 else "左腿出力少",
            "detail": f"30厘米落台反跳触地阶段左右受力差 {gap:g}%",
            "status": st, "limit_pct": limit_pct,
        })
        if gap > danger_pct:
            penalties.append(72.0 + min(22.0, (gap - danger_pct) * 2.2))
            evidence_notes.append(f"30厘米落台反跳时左右腿触地出力相差 {gap:g}%")
        elif gap > limit_pct:
            penalties.append(42.0 + (gap - limit_pct) * 5.5)
            evidence_notes.append(f"30厘米落台反跳左右出力差 {gap:g}%（超出 {limit_pct:g}% 标准线）")

    sl_dl_reg, sl_dl_eli = get_tier_pair("sl_dl_ratio", sex)
    sl_dl_min = sl_dl_eli if is_elite_mode else sl_dl_reg
    if sl_dl_ratio is not None and sl_dl_ratio < sl_dl_min:
        penalties.append(44.0 + min(28.0, (sl_dl_min - sl_dl_ratio) * 240.0))
        evidence_notes.append(
            f"较低一侧的单脚跳占双脚跳高度的 {round(sl_dl_ratio*100)}%（左 {sl_cmj_l:g}厘米 / 右 {sl_cmj_r:g}厘米 vs 双脚 {d['cmj_h_cm']:g}厘米，标准至少占 {round(sl_dl_min*100)}%），单腿独立支撑力量偏弱"
        )

    if hop_asym is not None:
        gap = round(abs(float(hop_asym)), 1)
        l_share, r_share = _share_from_mean_asym(float(hop_asym))
        st = "danger" if gap > danger_pct else ("warn" if gap > limit_pct else "ok")
        bars.append({
            "label": "连续快跳左右支撑",
            "left_share": l_share,
            "right_share": r_share,
            "diff_pct": gap,
            "weaker_side": "两侧相同" if gap == 0 else "右腿出力少" if hop_asym >= 0 else "左腿出力少",
            "detail": f"连续弹跳过程中左右腿受力相差 {gap:g}%",
            "status": st, "limit_pct": limit_pct,
        })
        if gap > danger_pct:
            penalties.append(73.0 + min(23.0, (gap - danger_pct) * 2.3))
            evidence_notes.append(f"连续快速弹跳时，左右腿出力差距达 {gap:g}%，{bars[-1]['weaker_side']}")
        elif gap > limit_pct:
            penalties.append(43.0 + (gap - limit_pct) * 6.0)
            evidence_notes.append(f"连续快速弹跳左右差 {gap:g}%（超出 {limit_pct:g}% 标准线）")

    if ecc_asym is not None:
        gap = round(abs(float(ecc_asym)), 1)
        l_share, r_share = _share_from_mean_asym(float(ecc_asym))
        st = "danger" if gap > danger_pct else ("warn" if gap > limit_pct else "ok")
        bars.append({
            "label": "双脚下蹲刹住受力",
            "left_share": l_share,
            "right_share": r_share,
            "diff_pct": gap,
            "weaker_side": "右腿出力少" if ecc_asym > 0 else ("左腿出力少" if ecc_asym < 0 else "两侧均衡"),
            "detail": f"下蹲刹住身体时左腿占 {l_share:g}%、右腿占 {r_share:g}%（差 {gap:g}%）",
            "status": st, "limit_pct": limit_pct,
        })
        if gap > danger_pct:
            penalties.append(74.0 + min(24.0, (gap - danger_pct) * 2.3))
            evidence_notes.append(f"双脚下蹲刹住时，两腿出力相差 {gap:g}%。")
        elif gap > limit_pct:
            penalties.append(43.0 + (gap - limit_pct) / max(1.0, danger_pct - limit_pct) * 25.0)
            evidence_notes.append(f"双脚下蹲刹住时左右出力差 {gap:g}%（高于 {limit_pct:g}% 对称要求）")
        elif gap >= limit_pct * 0.75:
            penalties.append(18.0)

    if power_asym is not None:
        gap = round(abs(float(power_asym)), 1)
        l_share, r_share = _share_from_mean_asym(float(power_asym))
        st = "danger" if gap > con_danger else ("warn" if gap > con_limit else "ok")
        bars.append({
            "label": "双脚蹬地爆发功率",
            "left_share": l_share,
            "right_share": r_share,
            "diff_pct": gap,
            "weaker_side": "右腿偏弱" if power_asym > 0 else ("左腿偏弱" if power_asym < 0 else "两侧均衡"),
            "detail": f"起跳爆发功率峰值时左腿占 {l_share:g}%、右腿占 {r_share:g}%（差 {gap:g}%）",
            "status": st, "limit_pct": con_limit, "elite_limit_pct": con_eli,
        })
        if gap > con_danger:
            penalties.append(70.0 + min(22.0, (gap - con_danger) * 2.2))
            evidence_notes.append(f"双脚蹬地爆发功率峰值时左右腿贡献相差 {gap:g}%")
        elif gap > con_limit:
            penalties.append(40.0 + (gap - con_limit) * 5.0)
            evidence_notes.append(f"双脚蹬地爆发功率左右差 {gap:g}%（高于 {con_limit:g}% 标准线）")

    if con_asym is not None:
        gap = round(abs(float(con_asym)), 1)
        l_share, r_share = _share_from_mean_asym(float(con_asym))
        st = "danger" if gap > con_danger else ("warn" if gap > con_limit else "ok")
        bars.append({
            "label": "双脚向上蹬地发力",
            "left_share": l_share,
            "right_share": r_share,
            "diff_pct": gap,
            "weaker_side": "右腿偏弱" if con_asym > 0 else ("左腿偏弱" if con_asym < 0 else "两侧均衡"),
            "detail": f"向上发力起跳时左腿占 {l_share:g}%、右腿占 {r_share:g}%（差 {gap:g}%）",
            "status": st, "limit_pct": con_limit, "elite_limit_pct": con_eli,
        })
        if gap > con_danger:
            penalties.append(70.0 + min(22.0, (gap - con_danger) * 2.2))
            evidence_notes.append(f"双脚蹬地起跳时左右腿出力相差 {gap:g}%")
        elif gap > con_limit:
            penalties.append(40.0 + (gap - con_limit) * 5.0)
            evidence_notes.append(f"双脚蹬地发力左右差 {gap:g}%（高于 {con_limit:g}% 标准线）")

    if tts_asym is not None:
        gap = round(abs(float(tts_asym)), 1)
        l_share, r_share = _share_from_signed(float(tts_asym))
        st = "danger" if gap > tts_asym_danger else ("warn" if gap > tts_asym_limit else "ok")
        tts_tail = f"，落地耗时 {tts_ms/1000:.2f}秒才站稳" if tts_ms else ""
        bars.append({
            "label": "高处落地缓冲分担",
            "left_share": l_share,
            "right_share": r_share,
            "diff_pct": gap,
            "weaker_side": "左腿受力较多" if tts_asym > 0 else ("右腿受力较多" if tts_asym < 0 else "两侧均匀"),
            "detail": f"30厘米跳下落地左右腿承受冲击差 {gap:g}%{tts_tail}",
            "status": st, "limit_pct": tts_asym_limit, "elite_limit_pct": tts_a_eli,
        })
        if gap > 20.0:
            penalties.append(74.0 + min(22.0, (gap - 20.0) * 2.0))
            evidence_notes.append(f"从 30 厘米跳下落地时左右冲击相差 {gap:g}%，{bars[-1]['weaker_side']}")
        elif gap > tts_asym_limit:
            penalties.append(44.0 + (gap - tts_asym_limit) * 4.5)
            evidence_notes.append(f"落地缓冲左右腿承受冲击差 {gap:g}%（高于 {tts_asym_limit:g}% 标准）")

    if sl_ct_diff is not None and sl_ct_diff > ct_diff_limit:
        penalties.append(42.0 + min(26.0, (sl_ct_diff - ct_diff_limit) * 1.1))
        evidence_notes.append(f"左右单脚触地时间相差 {sl_ct_diff:g} 毫秒，超过本档 {ct_diff_limit:g} 毫秒参考线")

    if usr is not None and usr < usr_min:
        penalties.append(44.0 + min(30.0, (usr_min - usr) * 220.0))
        evidence_notes.append(f"换成{weak_leg}单脚跳时支撑明显掉档（仅达双脚反弹的 {round(usr*100)}%，标准至少 {round(usr_min*100)}%）")

    if tts_ms is not None and tts_ms > tts_limit_ms and penalties and max(penalties) >= 18.0:
        penalties.append(42.0 + min(28.0, (tts_ms - tts_limit_ms) / 18.0))
        evidence_notes.append(f"30 厘米跳下用了 {tts_ms/1000:.2f} 秒才站稳（超过 {tts_limit_ms/1000:.2f} 秒标准），落地晃动伴随偏载")

    if not penalties:
        severity = 0 if not measurable else 8
    else:
        top_p = max(penalties)
        extra_hits = sum(1 for p in penalties if p >= 40.0) - 1
        severity = int(round(_clamp(top_p + max(0, extra_hits) * 5.0, 0.0, 99.0)))

    all_elite = measurable and all(
        b["diff_pct"] <= b.get("elite_limit_pct", sl_eli) for b in bars
    ) and (usr is None or usr >= usr_eli) and (tts_ms is None or tts_ms <= tts_eli)
    level, level_label = _level_from_severity(severity, measurable, all_elite)
    is_shortcoming = measurable and severity >= 38

    if not measurable:
        summary = "本次尚未录入左右单脚跳或双板左右腿受力差，补测后即可评估左右腿均衡度。"
    elif is_shortcoming:
        flagged = [bar for bar in bars if bar["status"] != "ok"]
        main_bar = max(flagged, key=lambda x: x["diff_pct"] - x["limit_pct"], default=None)
        if main_bar and main_bar["status"] != "ok":
            summary = f"{main_bar['label']}时相差 {main_bar['diff_pct']:g}%，{main_bar['weaker_side']}。先核对动作和左右板位置。"
        else:
            summary = evidence_notes[0] + "。左右差距和单脚支撑能力要分开看。"
    else:
        max_gap = max((b["diff_pct"] for b in bars), default=0.0)
        summary = f"已测项目的最大左右差为 {max_gap:g}%，本档未将左右均衡列为优先短板。"

    why_lines = list(dict.fromkeys([summary, *evidence_notes]))[:4]
    coaching_tips = [
        "从正面观察下蹲与落地，看看身体有没有向一边偏。",
        "先用熟悉的动作比较左右两边，观察动作幅度和稳定程度。",
        "如果下蹲和起跳时偏向不同方向，分阶段核对，不要只给一条腿加量。",
    ]

    bw = d.get("bw_kg") or 75.0
    db_pair = round(bw * 0.16)
    plan = {
        "focus_title": f"补双侧对称性专项课表（重点追平{weak_leg}支撑与控制）",
        "coach_quote": f"这周我们先把{weak_leg}单独拎出来吃小灶，每次单腿动作先做{weak_leg}、落地稳住两秒不晃，等两条腿劲儿齐了再往上冲大重量！",
        "retest_goal": f"2 至 3 周后按相同动作复测：左右单脚跳与双脚下蹲左右差缩小到 {limit_pct:g}% 以内，30 厘米跳下 1.1 秒内稳稳站定。",
        "days": [
            {
                "day": "周一",
                "name": f"后脚抬高分腿蹲（先做{weak_leg}）",
                "purpose": f"单独强化{weak_leg}大腿与臀部承重力，杜绝{strong_leg}帮忙借力",
                "cue": f"4 组，每侧 6 次（{weak_leg}额外多做 1 组慢下放激活） · 下蹲用 3 秒，底部停稳 1 秒再起身 · 双手各持约 {db_pair} 公斤哑铃 · 组间休息 90 秒",
                "percentages": [70, 78],
                "auto_kg": _kg_hint(n.get("sq_1rm"), 36, 42) and f"若用杠铃分腿蹲，建议总负重约 {round((n['sq_1rm'] or bw*1.5)*0.40)} 公斤",
            },
            {
                "day": "周二",
                "name": f"20厘米低箱单脚跳下定帧站稳 + {weak_leg}单脚低跳反弹",
                "purpose": f"教会{weak_leg}落地瞬间主动刹住重心、对齐膝踝方向",
                "cue": f"单脚落地定帧 3 组，每侧 5 次（落地膝盖微屈锁死保持 2 秒不挪脚） + 单脚原地低幅快跳 3 组，每侧 6 次 · 休息 90 秒",
                "percentages": [],
                "auto_kg": "",
            },
            {
                "day": "周四",
                "name": f"单腿罗马尼亚硬拉 + 侧向弹力带跨步稳髋",
                "purpose": f"补齐{weak_leg}大腿后侧与髋外侧稳定肌，防止变向落地骨盆歪斜",
                "cue": f"单腿硬拉 4 组，每侧 8 次（先做{weak_leg}，下放 3 秒保持骨盆水平） + 弹力带侧向半蹲走 3 组，每侧 12 步 · 休息 90 秒",
                "percentages": [],
                "auto_kg": f"建议单手持约 {round(bw * 0.20)} 至 {round(bw * 0.28)} 公斤哑铃或壶铃",
            },
            {
                "day": "周五",
                "name": "双脚节奏停顿深蹲（镜前对称校准）",
                "purpose": "把修好的单侧发力重新整合回双腿动作，改掉下蹲偏重习惯",
                "cue": "4 组，每组 5 次 · 用单次最大重量的 70% 至 75% · 下蹲到底部停住 2 秒，确认两脚掌受力均匀再笔直蹬起 · 休息 2 分钟",
                "percentages": [70, 75],
                "auto_kg": _kg_hint(n.get("sq_1rm"), 70, 75),
            },
        ],
    }

    return {
        "key": "asymmetry",
        "title": "左右腿均衡度",
        "short_action": "补左右腿对称性",
        "measurable": measurable,
        "is_shortcoming": is_shortcoming,
        "severity_score": severity,
        "level": level,
        "level_label": level_label,
        "weak_leg": weak_leg,
        "strong_leg": strong_leg,
        "contact_gap_limit": ct_diff_limit,
        "support_ratio_limit": sl_dl_min,
        "rebound_ratio_limit": usr_min,
        "summary": summary,
        "why_lines": why_lines,
        "coaching_tips": coaching_tips,
        "visual": {
            "chart_type": "asymmetry_balance",
            "weak_leg": weak_leg,
            "strong_leg": strong_leg,
            "active_limit_pct": limit_pct,
            "regular_limit_pct": sl_reg,
            "elite_limit_pct": sl_eli,
            "danger_limit_pct": danger_pct,
            "tts_seconds": round(tts_ms / 1000.0, 2) if tts_ms else None,
            "usr_pct": round(usr * 100.0) if usr is not None else None,
            "bars": bars,
        },
        "plan": plan,
    }


# ---------------------------------------------------------------------------
# 2. Dimension B: Weak Absolute Strength (绝对力量较弱 / 弹跳高但深蹲高翻底盘虚)
# ---------------------------------------------------------------------------
def _eval_strength(d: dict[str, Any], n: dict[str, Any], tier_mode: str) -> dict[str, Any]:
    is_elite_mode = tier_mode == "elite"
    sex_canon = normalize_sex(n.get("sex"))
    sex_known = sex_canon in ("male", "female")
    sex = sex_canon if sex_known else "male"
    bw = d.get("bw_kg") or 75.0
    sq_rel = d.get("sq_rel")
    dl_rel = d.get("dl_rel")
    pc_rel = d.get("pc_rel")
    fc_rel = d.get("floor_clean_rel")
    imtp_rel = None if d.get("imtp_is_proxy") else d.get("imtp_rel")
    dsi = None if d.get("imtp_is_proxy") else d.get("dsi")
    cmj_h = d.get("cmj_h_cm")
    sj_h = d.get("sj_h_cm")

    sq_kg = n.get("sq_1rm")
    dl_kg = n.get("dl_1rm")
    pc_kg = n.get("pc_1rm")
    fc_kg = n.get("floor_clean_kg")

    if not sex_known:
        raw_gauges: list[dict[str, Any]] = []
        for grp, lbl, val_txt in (
            ("弹跳等级", "原地快速下蹲跳", f"{cmj_h:g} 厘米" if cmj_h is not None else None),
            ("弹跳等级", "蹲好停稳起跳", f"{sj_h:g} 厘米" if sj_h is not None else None),
            ("底盘力量", "深蹲最大重量", f"{sq_kg:g} 公斤（{sq_rel:.2f}倍体重）" if (sq_rel is not None and sq_kg is not None) else None),
            ("底盘力量", "高翻最大重量", f"{pc_kg:g} 公斤（{pc_rel:.2f}倍体重）" if (pc_rel is not None and pc_kg is not None) else None),
            ("底盘力量", "地面高翻重量", f"{fc_kg:g} 公斤（{fc_rel:.2f}倍体重）" if (pc_rel is None and fc_rel is not None and fc_kg is not None) else None),
            ("底盘力量", "硬拉最大重量", f"{dl_kg:g} 公斤（{dl_rel:.2f}倍体重）" if (dl_rel is not None and dl_kg is not None) else None),
            ("底盘力量", "固定杠铃全力上拉", f"{imtp_rel:.2f} 倍体重" if imtp_rel is not None else None),
        ):
            if val_txt is not None:
                raw_gauges.append({
                    "group": grp,
                    "label": lbl,
                    "current": val_txt,
                    "score": 50.0,
                    "zone": "ungraded",
                    "regular_ref": "待补充资料",
                    "elite_ref": "待补充资料",
                    "note": "未分级，需补充性别资料",
                })
        has_any_str = any(v is not None for v in (sq_rel, dl_rel, pc_rel, fc_rel, imtp_rel))
        if not has_any_str:
            pf_bw = d.get("cmj_pf_bw")
            pp_w = d.get("cmj_peak_power_w_kg")
            if cmj_h is not None and (pf_bw is not None or pp_w is not None):
                extra_bits = []
                if pf_bw is not None:
                    extra_bits.append(f"蹬地峰值力 {pf_bw:.2f} 倍体重")
                if pp_w is not None:
                    extra_bits.append(f"爆发功率 {pp_w:.1f} 瓦/公斤")
                ungraded_sum = (
                    f"已记录原地下蹲跳 {cmj_h:g} 厘米（{'、'.join(extra_bits)}）；"
                    "本次暂未录入深蹲、高翻、硬拉或固定杆全力上拉成绩，补录后即可对照弹跳表现判断底盘绝对力量储备。"
                )
            else:
                ungraded_sum = "本次未录入深蹲、高翻、硬拉或全力上拉成绩，补测后可对照弹跳高度判断底盘力量够不够。"
        else:
            ungraded_sum = "已保留本次实测力量成绩；当前未注明性别资料，暂不套用男女分档参考线。"
        return {
            "key": "strength",
            "title": "下肢绝对力量",
            "short_action": "补充性别资料后评估力量" if has_any_str else "补下肢绝对力量",
            "measurable": False,
            "ungraded_missing_sex": has_any_str,
            "is_shortcoming": False,
            "severity_score": 0,
            "level": "ungraded" if has_any_str else "missing",
            "level_label": "未分级 · 需补充资料" if has_any_str else "待补测相关项目",
            "mismatch_flag": False,
            "summary": ungraded_sum,
            "strength_tests": [],
            "why_lines": [ungraded_sum],
            "coaching_tips": [
                "先在运动员档案中补充并确认性别资料，避免误用另一组别的参考标准。",
                "观察深蹲起身时两脚是否一起发力，动作幅度能否保持一致。",
            ],
            "visual": {
                "chart_type": "strength_rulers",
                "bw_kg": bw,
                "mismatch_flag": False,
                "mismatch_banner": "",
                "regular_mark": 38,
                "elite_mark": 72,
                "gauges": raw_gauges,
            },
            "plan": {
                "focus_title": "补充性别资料后生成力量分档课表",
                "coach_quote": ungraded_sum,
                "retest_goal": "补充并确认性别资料后即可按对应标准重算。",
                "days": [],
            },
        }

    cmj_spec = get_tier_spec("cmj_h_cm", sex)
    sj_spec = get_tier_spec("sj_h_cm", sex)
    sq_spec = get_tier_spec("sq_rel", sex)
    pc_spec = get_tier_spec("pc_rel", sex)
    fc_spec = get_tier_spec("floor_clean_rel", sex)
    dl_spec = get_tier_spec("dl_rel", sex)
    imtp_spec = get_tier_spec("imtp_rel_measured", sex)

    cmj_reg, cmj_eli, cmj_top = cmj_spec["regular"][0], cmj_spec["elite"][0], cmj_spec["elite"][1]
    sj_reg, sj_eli, sj_top = sj_spec["regular"][0], sj_spec["elite"][0], sj_spec["elite"][1]
    sq_reg, sq_eli, sq_top = sq_spec["regular"][0], sq_spec["elite"][0], sq_spec["elite"][1]
    pc_reg, pc_eli, pc_top = pc_spec["regular"][0], pc_spec["elite"][0], pc_spec["elite"][1]
    fc_reg, fc_eli, fc_top = fc_spec["regular"][0], fc_spec["elite"][0], fc_spec["elite"][1]
    dl_reg, dl_eli, dl_top = dl_spec["regular"][0], dl_spec["elite"][0], dl_spec["elite"][1]
    imtp_reg, imtp_eli, imtp_top = imtp_spec["regular"][0], imtp_spec["elite"][0], imtp_spec["elite"][1]

    has_strength_metric = any(v is not None for v in (sq_rel, dl_rel, pc_rel, fc_rel, imtp_rel))
    measurable = has_strength_metric

    # Evaluate Jump Grade (0=low, 1=regular, 1.5=upper-regular, 2=elite) using sex-specific VALD/冠能 limits
    jump_grades: list[float] = []
    if cmj_h is not None:
        cmj_mid = 0.5 * (cmj_reg + cmj_eli)
        jump_grades.append(2.0 if cmj_h >= cmj_eli else (1.5 if cmj_h >= cmj_mid else (1.0 if cmj_h >= cmj_reg else 0.3)))
    if sj_h is not None:
        sj_mid = 0.5 * (sj_reg + sj_eli)
        jump_grades.append(2.0 if sj_h >= sj_eli else (1.5 if sj_h >= sj_mid else (1.0 if sj_h >= sj_reg else 0.3)))
    jump_grade = max(jump_grades) if jump_grades else None

    # Evaluate Barbell Squat / Clean / Pull Grades using sex-specific unified limits
    barbell_grades: list[float] = []
    if sq_rel is not None:
        barbell_grades.append(2.0 if sq_rel >= sq_eli else (1.3 if sq_rel >= 0.5 * (sq_reg + sq_eli) else (1.0 if sq_rel >= sq_reg else 0.2)))
    clean_eff = pc_rel if pc_rel is not None else ((fc_rel - (fc_reg - pc_reg)) if fc_rel is not None else None)
    if clean_eff is not None:
        barbell_grades.append(2.0 if clean_eff >= pc_eli else (1.3 if clean_eff >= 0.5 * (pc_reg + pc_eli) else (1.0 if clean_eff >= pc_reg else 0.2)))
    if dl_rel is not None:
        barbell_grades.append(2.0 if dl_rel >= dl_eli else (1.3 if dl_rel >= 0.5 * (dl_reg + dl_eli) else (1.0 if dl_rel >= dl_reg else 0.2)))
    if imtp_rel is not None:
        barbell_grades.append(2.0 if imtp_rel >= imtp_eli else (1.3 if imtp_rel >= 0.5 * (imtp_reg + imtp_eli) else (1.0 if imtp_rel >= imtp_reg else 0.2)))

    min_lift_grade = min(barbell_grades) if barbell_grades else None

    # Build ruler gauges for zero-math visual chart (38 = 普通组线, 72 = 精英组线) — 100% sex-stratified!
    gauges: list[dict[str, Any]] = []
    if cmj_h is not None:
        sc = _ruler_higher(cmj_h, cmj_reg, cmj_eli, cmj_top)
        gauges.append({
            "group": "弹跳等级",
            "label": "原地快速下蹲跳",
            "current": f"{cmj_h:g} 厘米",
            "score": sc,
            "zone": _zone_tag(sc),
            "regular_ref": f"普通线 {cmj_reg:g}厘米",
            "elite_ref": f"精英线 {cmj_eli:g}厘米",
            "note": "已达精英弹跳" if cmj_h >= cmj_eli else ("达普通组弹跳" if cmj_h >= cmj_reg else "弹跳待提升"),
        })
    if sj_h is not None:
        sc = _ruler_higher(sj_h, sj_reg, sj_eli, sj_top)
        gauges.append({
            "group": "弹跳等级",
            "label": "蹲好停稳起跳",
            "current": f"{sj_h:g} 厘米",
            "score": sc,
            "zone": _zone_tag(sc),
            "regular_ref": f"普通线 {sj_reg:g}厘米",
            "elite_ref": f"精英线 {sj_eli:g}厘米",
            "note": "已达精英弹跳" if sj_h >= sj_eli else ("达普通组弹跳" if sj_h >= sj_reg else "基础起跳偏弱"),
        })

    reg_sq_kg, eli_sq_kg = round(bw * sq_reg), round(bw * sq_eli)
    if sq_rel is not None and sq_kg is not None:
        sc = _ruler_higher(sq_rel, sq_reg, sq_eli, sq_top)
        target_kg = eli_sq_kg if is_elite_mode else reg_sq_kg
        gap_kg = round(target_kg - sq_kg)
        gauges.append({
            "group": "底盘力量",
            "label": "深蹲最大重量",
            "current": f"{sq_kg:g} 公斤（{sq_rel:.2f}倍体重）",
            "score": sc,
            "zone": _zone_tag(sc),
            "regular_ref": f"普通线 {reg_sq_kg}公斤",
            "elite_ref": f"精英线 {eli_sq_kg}公斤",
            "note": f"差 {gap_kg} 公斤达{'精英' if is_elite_mode else '普通'}线" if gap_kg > 0 else ("已达精英力量" if sq_rel >= sq_eli else "已达普通组力量"),
        })

    reg_pc_kg, eli_pc_kg = round(bw * pc_reg), round(bw * pc_eli)
    if pc_rel is not None and pc_kg is not None:
        sc = _ruler_higher(pc_rel, pc_reg, pc_eli, pc_top)
        target_kg = eli_pc_kg if is_elite_mode else reg_pc_kg
        gap_kg = round(target_kg - pc_kg)
        gauges.append({
            "group": "底盘力量",
            "label": "高翻最大重量",
            "current": f"{pc_kg:g} 公斤（{pc_rel:.2f}倍体重）",
            "score": sc,
            "zone": _zone_tag(sc),
            "regular_ref": f"普通线 {reg_pc_kg}公斤",
            "elite_ref": f"精英线 {eli_pc_kg}公斤",
            "note": f"差 {gap_kg} 公斤达{'精英' if is_elite_mode else '普通'}线" if gap_kg > 0 else ("已达精英水平" if pc_rel >= pc_eli else "已达普通组水平"),
        })
    elif fc_rel is not None and fc_kg is not None:
        reg_fc_kg, eli_fc_kg = round(bw * fc_reg), round(bw * fc_eli)
        sc = _ruler_higher(fc_rel, fc_reg, fc_eli, fc_top)
        target_kg = eli_fc_kg if is_elite_mode else reg_fc_kg
        gap_kg = round(target_kg - fc_kg)
        gauges.append({
            "group": "底盘力量",
            "label": "地面高翻重量",
            "current": f"{fc_kg:g} 公斤（{fc_rel:.2f}倍体重）",
            "score": sc,
            "zone": _zone_tag(sc),
            "regular_ref": f"普通线 {reg_fc_kg}公斤",
            "elite_ref": f"精英线 {eli_fc_kg}公斤",
            "note": f"差 {gap_kg} 公斤达{'精英' if is_elite_mode else '普通'}线" if gap_kg > 0 else "已达标",
        })

    reg_dl_kg, eli_dl_kg = round(bw * dl_reg), round(bw * dl_eli)
    if dl_rel is not None and dl_kg is not None:
        sc = _ruler_higher(dl_rel, dl_reg, dl_eli, dl_top)
        target_kg = eli_dl_kg if is_elite_mode else reg_dl_kg
        gap_kg = round(target_kg - dl_kg)
        gauges.append({
            "group": "底盘力量",
            "label": "硬拉最大重量",
            "current": f"{dl_kg:g} 公斤（{dl_rel:.2f}倍体重）",
            "score": sc,
            "zone": _zone_tag(sc),
            "regular_ref": f"普通线 {reg_dl_kg}公斤",
            "elite_ref": f"精英线 {eli_dl_kg}公斤",
            "note": f"差 {gap_kg} 公斤达{'精英' if is_elite_mode else '普通'}线" if gap_kg > 0 else ("已达精英力量" if dl_rel >= dl_eli else "已达普通组力量"),
        })

    if imtp_rel is not None:
        sc = _ruler_higher(imtp_rel, imtp_reg, imtp_eli, imtp_top)
        gauges.append({
            "group": "底盘力量",
            "label": "固定杠铃全力上拉",
            "current": f"{imtp_rel:.2f} 倍体重",
            "score": sc,
            "zone": _zone_tag(sc),
            "regular_ref": f"普通线 {imtp_reg:g}倍体重",
            "elite_ref": f"精英线 {imtp_eli:g}倍体重",
            "note": "底盘拉力充足" if imtp_rel >= (imtp_eli if is_elite_mode else imtp_reg) else "全身最大拉力偏弱",
        })

    # Compute Deficit Severity Score & Mismatch Detection from unified sex-specific targets
    penalties: list[float] = []
    evidence_notes: list[str] = []
    mismatch_flag = False
    mismatch_banner = ""

    sq_target = sq_eli if is_elite_mode else sq_reg
    pc_target = pc_eli if is_elite_mode else pc_reg
    fc_target = fc_eli if is_elite_mode else fc_reg
    dl_target = dl_eli if is_elite_mode else dl_reg
    imtp_target = imtp_eli if is_elite_mode else imtp_reg

    tests = [
        dict(label=label, value=value, reference=reference, kg=kg)
        for label, value, reference, kg in (
            ("深蹲", sq_rel, sq_target, sq_kg),
            ("硬拉", dl_rel, dl_target, dl_kg),
            ("膝上高翻", pc_rel, pc_target, pc_kg),
            ("地面高翻", fc_rel if pc_rel is None else None, fc_target, fc_kg),
            ("固定杠铃全力上拉", imtp_rel, imtp_target, None),
        )
        if value is not None
    ]

    if sq_rel is not None and sq_rel < sq_target:
        deficit_ratio = (sq_target - sq_rel) / sq_target
        penalties.append(45.0 + min(48.0, deficit_ratio * 155.0))
        evidence_notes.append(
            f"深蹲目前 {sq_kg:g} 公斤（{sq_rel:.2f} 倍体重），低于{'精英组' if is_elite_mode else '普通组'}要求（至少 {round(bw*sq_target)} 公斤 / {sq_target:.2f} 倍体重）"
        )
    if pc_rel is not None and pc_rel < pc_target:
        deficit_ratio = (pc_target - pc_rel) / pc_target
        penalties.append(44.0 + min(48.0, deficit_ratio * 150.0))
        evidence_notes.append(
            f"高翻目前 {pc_kg:g} 公斤（{pc_rel:.2f} 倍体重），低于{'精英组' if is_elite_mode else '普通组'}要求（至少 {round(bw*pc_target)} 公斤 / {pc_target:.2f} 倍体重）"
        )
    elif fc_rel is not None and fc_rel < fc_target:
        deficit_ratio = (fc_target - fc_rel) / fc_target
        penalties.append(42.0 + min(46.0, deficit_ratio * 145.0))
        evidence_notes.append(f"地面高翻 {fc_kg:g} 公斤（{fc_rel:.2f} 倍体重），尚未达到 {round(bw*fc_target)} 公斤标准线")

    if dl_rel is not None and dl_rel < dl_target:
        deficit_ratio = (dl_target - dl_rel) / dl_target
        penalties.append(40.0 + min(45.0, deficit_ratio * 145.0))
        evidence_notes.append(f"硬拉目前 {dl_kg:g} 公斤（{dl_rel:.2f} 倍体重），低于 {round(bw*dl_target)} 公斤标准线")

    if imtp_rel is not None and imtp_rel < imtp_target:
        deficit_ratio = (imtp_target - imtp_rel) / imtp_target
        penalties.append(44.0 + min(46.0, deficit_ratio * 155.0))
        evidence_notes.append(f"固定杠铃全力上拉峰值仅 {imtp_rel:.2f} 倍体重，低于 {imtp_target:.1f} 倍体重底盘线")

    # Cross-metric rule: High Jump Score (CMJ or SJ) + Lagging Squat / Clean / Max Pull
    jump_scores = []
    if cmj_h is not None:
        jump_scores.append(_ruler_higher(cmj_h, cmj_reg, cmj_eli, cmj_top))
    if sj_h is not None:
        jump_scores.append(_ruler_higher(sj_h, sj_reg, sj_eli, sj_top))
    best_jump_sc = max(jump_scores) if jump_scores else None

    sq_sc = _ruler_higher(sq_rel, sq_reg, sq_eli, sq_top) if sq_rel is not None else None
    pc_sc = _ruler_higher(clean_eff, pc_reg, pc_eli, pc_top) if clean_eff is not None else None
    imtp_sc = _ruler_higher(imtp_rel, imtp_reg, imtp_eli, imtp_top) if imtp_rel is not None else None

    sq_weak_vs_jump = (best_jump_sc is not None and sq_sc is not None
                       and best_jump_sc >= 55.0 and sq_sc < 54.0 and (best_jump_sc - sq_sc) >= 22.0)
    pc_weak_vs_jump = (best_jump_sc is not None and pc_sc is not None
                       and best_jump_sc >= 55.0 and pc_sc < 54.0 and (best_jump_sc - pc_sc) >= 22.0)
    imtp_weak_vs_jump = (best_jump_sc is not None and imtp_sc is not None
                         and best_jump_sc >= 72.0 and imtp_sc < 52.0 and (best_jump_sc - imtp_sc) >= 24.0)

    if sq_weak_vs_jump or pc_weak_vs_jump or imtp_weak_vs_jump:
        mismatch_flag = True
        j_desc = f"原地跳 {cmj_h:g} 厘米" if (cmj_h is not None and (sj_h is None or cmj_h >= sj_h)) else f"停稳起跳 {sj_h:g} 厘米"
        j_tier_txt = "精英水平" if (best_jump_sc or 0) >= 72.0 else "普通组中上水平"
        weak_parts = []
        gaps = []
        if sq_weak_vs_jump and sq_kg is not None:
            weak_parts.append(f"深蹲只有 {sq_kg:g} 公斤（{sq_rel:.2f} 倍体重）")
            gaps.append(best_jump_sc - sq_sc)
        if pc_weak_vs_jump and (pc_kg or fc_kg):
            w_kg = pc_kg if pc_kg is not None else fc_kg
            w_rel = pc_rel if pc_rel is not None else fc_rel
            weak_parts.append(f"高翻只有 {w_kg:g} 公斤（{w_rel:.2f} 倍体重）")
            gaps.append(best_jump_sc - pc_sc)
        if imtp_weak_vs_jump:
            weak_parts.append(f"全力上拉仅 {imtp_rel:.2f} 倍体重")
            gaps.append(best_jump_sc - imtp_sc)
        mismatch_banner = f"{j_desc}已达{j_tier_txt}，但{'、'.join(weak_parts)}，弹跳表现领先于已测力量。"
        gap_boost = _clamp(42.0 + max(gaps) * 0.82, 52.0, 86.0)
        penalties.append(gap_boost)
        evidence_notes.insert(0, mismatch_banner)

    dsi_ceil = get_tier_spec("dsi_measured", sex)["regular"][1]  # 0.80: maximal-strength deficit
    if dsi is not None and dsi > dsi_ceil and ((imtp_rel or 9) < imtp_eli or (sq_rel or 9) < sq_eli):
        penalties.append(62.0 + min(26.0, (dsi - dsi_ceil) * 180.0))
        evidence_notes.append(
            f"起跳峰值力相当于最大拉力的 {round(dsi*100)}%，已测力量储备偏少。先核对两项测试是否都充分发力。"
        )

    if not penalties:
        severity = 0 if not measurable else 10
    else:
        top_p = max(penalties)
        extra = sum(1 for p in penalties if p >= 44.0) - 1
        severity = int(round(_clamp(top_p + max(0, extra) * 5.0, 0.0, 98.0)))

    reached_elite = measurable and (min_lift_grade is not None and min_lift_grade >= 2.0) and not mismatch_flag
    level, level_label = _level_from_severity(severity, measurable, reached_elite)
    is_shortcoming = measurable and severity >= 38

    if not measurable:
        pf_bw = d.get("cmj_pf_bw")
        pp_w = d.get("cmj_peak_power_w_kg")
        if cmj_h is not None and (pf_bw is not None or pp_w is not None):
            extra_bits = []
            if pf_bw is not None:
                extra_bits.append(f"蹬地峰值力 {pf_bw:.2f} 倍体重")
            if pp_w is not None:
                extra_bits.append(f"爆发功率 {pp_w:.1f} 瓦/公斤")
            summary = (
                f"已记录原地下蹲跳 {cmj_h:g} 厘米（{'、'.join(extra_bits)}）；"
                "本次暂未录入深蹲、高翻、硬拉或固定杆全力上拉成绩，补录后即可对照弹跳表现判断底盘绝对力量储备。"
            )
        else:
            summary = "本次未录入深蹲、高翻、硬拉或全力上拉成绩，补测后可对照弹跳高度判断底盘力量够不够。"
    elif mismatch_flag:
        summary = mismatch_banner
    elif is_shortcoming:
        summary = evidence_notes[0] + "，下肢绝对力量底座偏弱。"
    else:
        parts = []
        if sq_rel is not None:
            parts.append(f"深蹲 {sq_rel:.2f}倍体重")
        if pc_rel is not None:
            parts.append(f"高翻 {pc_rel:.2f}倍体重")
        if imtp_rel is not None:
            parts.append(f"最大拉力 {imtp_rel:.2f}倍体重")
        if dl_rel is not None:
            parts.append(f"硬拉 {dl_rel:.2f}倍体重")
        if fc_rel is not None:
            parts.append(f"地面高翻 {fc_rel:.2f}倍体重")
        conv = conversion_check(sq_rel, cmj_h, sj_h, height_method=n.get("cmj_height_method", "unspecified"), sex=n.get("sex"))
        if conv:
            summary = f"已测力量达到本档参考线（{' · '.join(parts)}）。双脚跳高触发「{conv['grade']}」提示，重点看起跳速度和跳高。"
        else:
            summary = f"已测力量达到本档参考线（{' · '.join(parts)}）。"

    why_lines = evidence_notes[:3] if evidence_notes else [summary]
    coaching_tips = [
        "观察深蹲起身时两脚是否一起发力，动作幅度能否保持一致。",
        "先看动作稳定性。明显变慢或重心偏移时，先调整动作再考虑加重。",
        "用同一动作和相同深度比较重量，同时留意体重变化。",
    ]

    plan = {
        "focus_title": "补下肢绝对力量专项课表（扩容深蹲、硬拉与高翻底盘）",
        "coach_quote": "你现在的弹跳底子很好，但腿上绝对力量太轻，现有的劲儿已经用满格了。这几周我们少跳一点、多蹲一点，把深蹲和高翻涨上去，你的弹跳和对抗还能再涨一大截！",
        "retest_goal": f"4 至 6 周力量周期后复测：深蹲向 {eli_sq_kg if is_elite_mode else max(reg_sq_kg, round(bw*1.55))} 公斤推进，高翻向 {eli_pc_kg if is_elite_mode else max(reg_pc_kg, round(bw*1.05))} 公斤推进，同时原地跳高保持不掉。",
        "days": [
            {
                "day": "周一",
                "name": "杠铃后深蹲（大重量底盘主项）",
                "purpose": "直接提高大腿与臀部最大力量上限，给弹跳扩容发动机排量",
                "cue": "5 组，每组 3 至 4 次 · 用单次最大重量的 85% 至 90% · 下蹲 2 秒稳住，起身全力向上顶 · 组间必须休息 3 至 4 分钟",
                "percentages": [85, 90],
                "auto_kg": _kg_hint(sq_kg, 85, 90),
            },
            {
                "day": "周一",
                "name": "膝上悬挂高翻（全身协同传力主项）",
                "purpose": "学会把腿部大力量通过腰背干脆地传到全身，防止练成死肌肉",
                "cue": "5 组，每组 3 次 · 用高翻单次最大重量的 75% 至 82% · 杠铃贴身快速耸肩翻起，动作变形即停 · 休息 3 分钟",
                "percentages": [75, 82],
                "auto_kg": _kg_hint(pc_kg or fc_kg, 75, 82),
            },
            {
                "day": "周四",
                "name": "六角杠硬拉（或传统杠铃硬拉）",
                "purpose": "强化后链臀腿蹬地推力与躯干扛对抗底盘",
                "cue": "4 组，每组 4 次 · 用单次最大重量的 84% 至 88% · 腰背绷紧成一块铁板，脚掌全力把地面踩穿 · 休息 3 分钟",
                "percentages": [84, 88],
                "auto_kg": _kg_hint(dl_kg, 84, 88),
            },
            {
                "day": "周五",
                "name": "负重保加利亚分腿蹲 + 低组数腾空跳保温",
                "purpose": "巩固单腿负重支撑力，同时用极少量干脆起跳保持动作弹性感",
                "cue": "负重分腿蹲 3 组，每侧 5 次（休息 2 分钟） + 原地全力摸高或低箱跳 3 组，每组仅 3 次（重质不重量，休息 2 分钟）",
                "percentages": [],
                "auto_kg": f"分腿蹲建议双手各持约 {round(bw * 0.22)} 至 {round(bw * 0.30)} 公斤哑铃",
            },
        ],
    }

    return {
        "key": "strength",
        "title": "下肢绝对力量",
        "short_action": "补下肢绝对力量",
        "measurable": measurable,
        "is_shortcoming": is_shortcoming,
        "severity_score": severity,
        "level": level,
        "level_label": level_label,
        "mismatch_flag": mismatch_flag,
        "summary": summary,
        "strength_tests": tests,
        "why_lines": why_lines,
        "coaching_tips": coaching_tips,
        "visual": {
            "chart_type": "strength_rulers",
            "bw_kg": bw,
            "mismatch_flag": mismatch_flag,
            "mismatch_banner": mismatch_banner,
            "regular_mark": 38,
            "elite_mark": 72,
            "gauges": gauges,
        },
        "plan": plan,
    }


# ---------------------------------------------------------------------------
# 3. Dimension C: Low Elastic Utilization (弹性利用率低 / 有劲使不出 / 需补增强式与快速反弹)
# ---------------------------------------------------------------------------
def _eval_elasticity(d: dict[str, Any], n: dict[str, Any], tier_mode: str) -> dict[str, Any]:
    is_elite_mode = tier_mode == "elite"
    bw = d.get("bw_kg") or 75.0
    cmj_h = d.get("cmj_h_cm")
    sj_h = d.get("sj_h_cm")
    eur = d.get("eur")
    dsi = None if d.get("imtp_is_proxy") else d.get("dsi")
    imtp_rel = None if d.get("imtp_is_proxy") else d.get("imtp_rel")
    rfdi_pct = d.get("rfdi_pct")
    rfd_bw_s = d.get("rfd_bw_s")
    mcp = None if d.get("mcp_is_est") else d.get("mcp_w_kg")
    bcr = d.get("bcr")
    rsi_mod = d.get("rsi_mod")
    ttt_ms = d.get("cmj_ttt_ms")
    dj30_rsi = d.get("dj30_rsi_ft")
    dj30_ct = d.get("dj30_ct_ms")
    gamma = d.get("gamma_dj")
    sdi = d.get("sdi_10_pct")
    sq_rel = d.get("sq_rel")
    dl_rel = d.get("dl_rel")

    measurable = any(v is not None for v in (eur, dsi, rfdi_pct, dj30_rsi, rsi_mod, bcr, sdi))

    sex_canon = normalize_sex(n.get("sex"))
    sex_known = sex_canon in ("male", "female")
    sex = sex_canon if sex_known else "male"
    sq_reg, sq_eli = get_tier_pair("sq_rel", sex)
    dl_reg, dl_eli = get_tier_pair("dl_rel", sex)
    imtp_reg, imtp_eli = get_tier_pair("imtp_rel_measured", sex)

    # Check if athlete has a solid/strong absolute force base (sex-stratified; disabled when sex is unknown!)
    has_strong_base = sex_known and (
        (sq_rel is not None and sq_rel >= round(0.55 * sq_eli + 0.45 * sq_reg, 2))
        or (dl_rel is not None and dl_rel >= round(0.55 * dl_eli + 0.45 * dl_reg, 2))
        or (imtp_rel is not None and imtp_rel >= round(0.75 * imtp_eli + 0.25 * imtp_reg, 2))
    )

    eur_spec = get_tier_spec("eur", sex)
    eur_reg_lo, eur_reg_hi = eur_spec["regular"]
    eur_eli_lo, eur_eli_hi = eur_spec["elite"]
    eur_lo_target = eur_eli_lo if is_elite_mode else eur_reg_lo
    eur_hi_target = eur_eli_hi if is_elite_mode else eur_reg_hi

    dsi_min = get_tier_spec("dsi_measured", sex)["regular"][0]
    rfdi_reg, rfdi_eli = get_tier_pair("rfdi_pct", sex)
    rfdi_min = rfdi_eli if is_elite_mode else rfdi_reg
    rfd_spec = get_tier_spec("rfd_bw_s", sex)
    rfd_reg, rfd_eli, rfd_top = rfd_spec["regular"][0], rfd_spec["elite"][0], rfd_spec["elite"][1]
    rfd_min = rfd_eli if is_elite_mode else rfd_reg
    dj_spec = get_tier_spec("dj30_rsi_ft", sex)
    dj_reg, dj_eli, dj_top = dj_spec["regular"][0], dj_spec["elite"][0], dj_spec["elite"][1]
    dj_rsi_min = dj_eli if is_elite_mode else dj_reg
    dj_ct_reg, dj_ct_eli = get_tier_pair("dj30_ct_ms", sex)
    dj_ct_max = dj_ct_eli if is_elite_mode else dj_ct_reg
    mrsi_spec = get_tier_spec("rsi_mod", sex)
    mrsi_reg, mrsi_eli, mrsi_top = mrsi_spec["regular"][0], mrsi_spec["elite"][0], mrsi_spec["elite"][1]
    mrsi_min = mrsi_eli if is_elite_mode else mrsi_reg
    bcr_spec = get_tier_spec("bcr", sex)
    bcr_reg, bcr_eli, bcr_top = bcr_spec["regular"][0], bcr_spec["elite"][0], bcr_spec["elite"][1]
    bcr_min = bcr_eli if is_elite_mode else bcr_reg
    mcp_spec = get_tier_spec("mcp_w_kg", sex)
    mcp_reg, mcp_eli, mcp_top = mcp_spec["regular"][0], mcp_spec["elite"][0], mcp_spec["elite"][1]
    mcp_min = mcp_eli if is_elite_mode else mcp_reg
    gamma_reg, gamma_eli = get_tier_pair("gamma_dj", sex)
    gamma_min = gamma_eli if is_elite_mode else gamma_reg
    sdi_reg, sdi_eli = get_tier_pair("sdi_10_pct", sex)
    sdi_max = sdi_eli if is_elite_mode else sdi_reg

    penalties: list[float] = []
    evidence_notes: list[str] = []
    triggers: dict[str, float] = {}
    meters: list[dict[str, Any]] = []

    # 0) Strength-to-jump conversion (力量转化 — sex-dependent, skipped when sex is unknown)
    conv = conversion_check(sq_rel, cmj_h, sj_h, height_method=n.get("cmj_height_method", "unspecified"), sex=sex_canon)
    if conv:
        meters.append(conv["meter"])
        penalties.append(conv["penalty"])
        triggers["conversion"] = penalties[-1]
        evidence_notes.append(conv["note"])
        measurable = True

    # 1) Squat-down elastic gain (CMJ vs SJ) — STRICT BALANCED WINDOW (never higher-is-better!)
    jump_compare = None
    if cmj_h is not None and sj_h is not None and eur is not None:
        gain_cm = round(cmj_h - sj_h, 1)
        gain_pct = round((eur - 1.0) * 100.0, 1)
        sc = _ruler_window(eur, eur_reg_lo, eur_reg_hi, eur_eli_lo, eur_eli_hi)
        reg_lo_pct, reg_hi_pct = round((eur_reg_lo - 1.0) * 100), round((eur_reg_hi - 1.0) * 100)
        eli_lo_pct, eli_hi_pct = round((eur_eli_lo - 1.0) * 100), round((eur_eli_hi - 1.0) * 100)
        jump_compare = {
            "sj_cm": round(sj_h, 1),
            "cmj_cm": round(cmj_h, 1),
            "gain_cm": gain_cm,
            "gain_pct": gain_pct,
            "ideal_text": f"平衡区间 +{reg_lo_pct}% 至 +{reg_hi_pct}%（理想 +{eli_lo_pct}% 至 +{eli_hi_pct}%，非越高越好）",
        }
        eur_note = (
            "下蹲借力偏少（低于平衡区间）" if eur < eur_lo_target else
            "借力比偏高，停稳起跳相对偏弱（非越高越好）" if eur > eur_hi_target else
            "下蹲借力处于理想平衡区间" if (eur_eli_lo <= eur <= eur_eli_hi) else
            "下蹲借力在合理区间内"
        )
        meters.append({
            "label": "下蹲借力平衡区间",
            "current": f"多跳 {gain_cm:+g} 厘米（提升 {gain_pct:g}%）",
            "score": sc,
            "zone": _zone_tag(sc),
            "regular_ref": f"合理区间 +{reg_lo_pct}% 至 +{reg_hi_pct}%",
            "elite_ref": f"理想平衡 +{eli_lo_pct}% 至 +{eli_hi_pct}%",
            "note": eur_note,
        })
        if eur < eur_lo_target:
            base_p = 50.0 + min(38.0, (eur_lo_target - eur) * 420.0)
            penalties.append(base_p)
            triggers["jump_pair"] = penalties[-1]
            evidence_notes.append(
                f"停稳跳 {sj_h:g} 厘米，快速下蹲跳 {cmj_h:g} 厘米。相差 {gain_pct:g}%，低于本档 {round((eur_lo_target - 1)*100)}% 的参考提升下限。"
            )
        elif eur > eur_hi_target:
            over_gap = eur - eur_hi_target
            base_p = 44.0 + min(34.0, over_gap * 320.0)
            penalties.append(base_p)
            triggers["jump_pair"] = penalties[-1]
            evidence_notes.append(
                f"停稳跳 {sj_h:g} 厘米，快速下蹲跳 {cmj_h:g} 厘米。提升 {gain_pct:g}% 超出本档 +{round((eur_hi_target - 1)*100)}% 平衡上限，提示停稳起跳基础发力相对偏弱或下蹲过深。"
            )

    # 2) Rapid force ignition & dynamic utilization (RFDI / 250ms / RFD / DSI)
    if rfdi_pct is not None or dsi is not None:
        if rfdi_pct is not None:
            sc_fast = _ruler_higher(rfdi_pct, rfdi_reg, rfdi_eli, 95.0)
            cur_txt = f"0.25秒使出 {rfdi_pct:g}% 最大力气"
            if dsi is not None:
                cur_txt += f"（起跳动用 {round(dsi*100)}%）"
        else:
            sc_fast = _ruler_higher(dsi * 100.0, 60.0, 68.0, 80.0)
            cur_txt = f"起跳动用 {round(dsi*100)}% 最大底盘力"
        meters.append({
            "label": "瞬间点火发力速度",
            "current": cur_txt,
            "score": sc_fast,
            "zone": _zone_tag(sc_fast),
            "regular_ref": f"普通线 {rfdi_reg:g}% / 动用60%",
            "elite_ref": f"精英线 {rfdi_eli:g}% / 动用60%+",
            "note": "发力启动偏慢，劲使不出来" if (
                (rfdi_pct is not None and rfdi_pct < rfdi_min) or (dsi is not None and dsi < dsi_min)
            ) else "瞬间发力干脆",
        })
        if dsi is not None and dsi < dsi_min:
            penalties.append(54.0 + min(36.0, (dsi_min - dsi) * 260.0))
            triggers["peak_force_ratio"] = penalties[-1]
            evidence_notes.append(
                f"起跳峰值力相当于最大拉力的 {round(dsi*100)}%，低于本档 {round(dsi_min*100)}% 的参考线。结合起跳用时复核快速发力。"
            )
        if rfdi_pct is not None and rfdi_pct < rfdi_min:
            penalties.append(48.0 + min(36.0, (rfdi_min - rfdi_pct) * 2.2))
            triggers["early_force"] = penalties[-1]
            evidence_notes.append(
                f"开始发力后的前 0.25 秒仅使出最大力气的 {rfdi_pct:g}%（目标至少 {rfdi_min:g}%），场上短暂触地时间内来不及把力气放出来"
            )
    if rfd_bw_s is not None and rfdi_pct is None:
        if sex_known:
            score = _ruler_higher(rfd_bw_s, rfd_reg, rfd_eli, rfd_top)
            meters.append(dict(label="发力提升速度", current=f"每秒增加 {rfd_bw_s:g} 倍体重", score=score,
                               zone=_zone_tag(score), regular_ref=f"普通线 {rfd_reg:g}", elite_ref=f"精英线 {rfd_eli:g}",
                               note="发力偏慢" if rfd_bw_s < rfd_min else "发力速度达到参考线"))
            if rfd_bw_s < rfd_min:
                penalties.append(42.0 + min(30.0, (rfd_min - rfd_bw_s) * 4.5))
                triggers["force_rise"] = penalties[-1]
                evidence_notes.append(f"力量上升偏慢，每秒增加 {rfd_bw_s:g} 倍体重，低于 {rfd_min:g} 倍参考线")
        else:
            meters.append(dict(label="发力提升速度", current=f"每秒增加 {rfd_bw_s:g} 倍体重", score=50.0,
                               zone="ungraded", regular_ref="待补充资料", elite_ref="待补充资料",
                               note="未分级，需补充性别资料"))

    # 3) Fast ground rebound & contact crispness (DJ30 RSI / CT / mRSI) — 100% sex-stratified!
    if dj30_rsi is not None or rsi_mod is not None:
        if dj30_rsi is not None:
            ct_str = f" · 脚触地 {dj30_ct/1000:.2f}秒" if dj30_ct else ""
            if sex_known:
                sc_reb = _ruler_higher(dj30_rsi, dj_reg, dj_eli, dj_top)
                if dj30_ct is not None:
                    sc_ct = _ruler_lower(dj30_ct, dj_ct_eli, dj_ct_reg, 380.0)
                    sc_reb = min(sc_reb, sc_ct)
                meters.append({
                    "label": "跳箱落地快速反弹",
                    "current": f"反弹活力 {dj30_rsi:.2f}{ct_str}",
                    "score": sc_reb,
                    "zone": _zone_tag(sc_reb),
                    "regular_ref": f"普通线 {dj_reg:.2f}（触地≤{dj_ct_reg/1000:.3g}秒）",
                    "elite_ref": f"精英线 {dj_eli:.2f}（触地≤{dj_ct_eli/1000:.3g}秒）",
                    "note": "落地粘地偏慢" if (dj30_rsi < dj_rsi_min or (dj30_ct or 0) > dj_ct_max) else "触地反弹干脆",
                })
                if dj30_rsi < dj_rsi_min:
                    penalties.append(48.0 + min(40.0, (dj_rsi_min - dj30_rsi) * 45.0))
                    triggers["rebound"] = penalties[-1]
                    evidence_notes.append(
                        f"30 厘米跳下快速反弹表现偏低（{dj30_rsi:.2f}，低于 {dj_rsi_min:.2f} 标准线），落地后回弹不够清脆"
                    )
                elif has_strong_base and dj30_rsi < round(0.5 * (dj_reg + dj_eli), 2):
                    penalties.append(44.0)
                    triggers["rebound"] = penalties[-1]
                    evidence_notes.append(f"深蹲与底盘力量不错，但 30 厘米跳下反弹（{dj30_rsi:.2f}）没有跟上力量水平")
            else:
                if dj30_ct is not None:
                    sc_ct = _ruler_lower(dj30_ct, dj_ct_eli, dj_ct_reg, 380.0)
                    meters.append({
                        "label": "跳箱落地快速反弹",
                        "current": f"反弹活力 {dj30_rsi:.2f}{ct_str}",
                        "score": sc_ct,
                        "zone": _zone_tag(sc_ct),
                        "regular_ref": f"触地≤{dj_ct_reg/1000:.3g}秒（活力待补性别）",
                        "elite_ref": f"触地≤{dj_ct_eli/1000:.3g}秒（活力待补性别）",
                        "note": "落地粘地偏慢" if dj30_ct > dj_ct_max else "触地时长合格，反弹活力待补性别",
                    })
                else:
                    meters.append({
                        "label": "跳箱落地快速反弹",
                        "current": f"反弹活力 {dj30_rsi:.2f}",
                        "score": 50.0,
                        "zone": "ungraded",
                        "regular_ref": "待补充资料",
                        "elite_ref": "待补充资料",
                        "note": "未分级，需补充性别资料",
                    })
            if dj30_ct is not None and dj30_ct > dj_ct_max:
                penalties.append(46.0 + min(36.0, (dj30_ct - dj_ct_max) * 0.55))
                triggers["contact"] = penalties[-1]
                evidence_notes.append(
                    f"30 厘米反弹跳的触地用时为 {dj30_ct:g} 毫秒，超过本档 {dj_ct_max:g} 毫秒上限。复测时同时记录跳高。"
                )
        if rsi_mod is not None:
            ttt_str = f" · 耗时 {ttt_ms/1000:.2f}秒" if ttt_ms else ""
            if sex_known:
                sc_mrsi = _ruler_higher(rsi_mod, mrsi_reg, mrsi_eli, mrsi_top)
                slow_takeoff = rsi_mod < mrsi_min or (ttt_ms is not None and ttt_ms > (750 if is_elite_mode else 850))
                if slow_takeoff and sc_mrsi >= 38.0 and not is_elite_mode:
                    sc_mrsi = min(sc_mrsi, 34.0)
                meters.append({
                    "label": "原地起跳快慢效率",
                    "current": f"起跳效率 {rsi_mod:.2f}{ttt_str}",
                    "score": sc_mrsi,
                    "zone": _zone_tag(sc_mrsi),
                    "regular_ref": f"普通线 {mrsi_reg:.2f}（耗时≤0.85秒）",
                    "elite_ref": f"精英线 {mrsi_eli:.2f}（耗时≤0.75秒）",
                    "note": "下蹲蓄力拖太久" if slow_takeoff else "起跳节奏干脆",
                })
                if rsi_mod < mrsi_min:
                    penalties.append(48.0 + min(38.0, (mrsi_min - rsi_mod) * 150.0))
                    triggers["takeoff"] = penalties[-1]
                    evidence_notes.append(f"原地起跳节奏偏慢（起跳效率 {rsi_mod:.2f}{ttt_str}，低于 {mrsi_min:.2f} 标准线），下蹲到底后转换不够果断")
                elif ttt_ms is not None and ttt_ms > (750 if is_elite_mode else 850):
                    penalties.append(43.0)
                    triggers["takeoff"] = penalties[-1]
                    evidence_notes.append(f"原地从下蹲到离地耗时 {ttt_ms/1000:.2f} 秒偏长，蹲到底转蹬地不够快")
            else:
                meters.append({
                    "label": "原地起跳快慢效率",
                    "current": f"起跳效率 {rsi_mod:.2f}{ttt_str}",
                    "score": 50.0,
                    "zone": "ungraded",
                    "regular_ref": "待补充资料",
                    "elite_ref": "待补充资料",
                    "note": "未分级，需补充性别资料",
                })

    # 4) Barbell speed conversion (BCR), Takeoff Power (MCP), High-box hold (Gamma) & 10-Hop Endurance (SDI)
    if bcr is not None or mcp is not None:
        if bcr is not None and (not sex_known or sq_rel is None or sq_rel >= sq_reg):
            sc_conv = _ruler_higher(bcr * 100.0, bcr_reg * 100.0, bcr_eli * 100.0, bcr_top * 100.0)
            mcp_tail = f" · 起跳爆发火力 {mcp:g}" if mcp else ""
            meters.append({
                "label": "慢力气转快爆发比例",
                "current": f"高翻占深蹲 {round(bcr*100)}%{mcp_tail}",
                "score": sc_conv,
                "zone": _zone_tag(sc_conv),
                "regular_ref": f"普通线 {round(bcr_reg*100)}%",
                "elite_ref": f"精英线 {round(bcr_eli*100)}%",
                "note": "深蹲重但快速翻不起重量" if bcr < bcr_min else "力量向爆发转化顺畅",
            })
            if bcr < bcr_min:
                penalties.append(43.0 + min(32.0, (bcr_min - bcr) * 240.0))
                triggers["clean"] = penalties[-1]
                bcr_pct_txt = f"{bcr*100:.1f}%" if round(bcr * 100) >= round(bcr_min * 100) else f"{round(bcr*100)}%"
                evidence_notes.append(
                    f"高翻重量只占深蹲的 {bcr_pct_txt}（理想应达 {round(bcr_min*100)}% 以上），说明腿部慢力气没能顺畅转化成快速爆发"
                )
        elif mcp is not None:
            if sex_known:
                sc_mcp = _ruler_higher(mcp, mcp_reg, mcp_eli, mcp_top)
                meters.append({
                    "label": "起跳瞬间爆发火力",
                    "current": f"{mcp:g} 瓦/公斤",
                    "score": sc_mcp,
                    "zone": _zone_tag(sc_mcp),
                    "regular_ref": f"普通线 {mcp_reg:g}",
                    "elite_ref": f"精英线 {mcp_eli:g}",
                    "note": "起跳蹬伸爆发偏弱" if mcp < mcp_min else "起跳爆发功率达标",
                })
                if mcp < mcp_min and has_strong_base:
                    penalties.append(45.0 + min(30.0, (mcp_min - mcp) * 1.8))
                    triggers["power"] = penalties[-1]
                    evidence_notes.append(f"虽然力量底子够，但起跳瞬间爆发功率偏低（{mcp:g}，低于 {mcp_min:g} 标准线）")
            else:
                meters.append({
                    "label": "起跳瞬间爆发火力",
                    "current": f"{mcp:g} 瓦/公斤",
                    "score": 50.0,
                    "zone": "ungraded",
                    "regular_ref": "待补充资料",
                    "elite_ref": "待补充资料",
                    "note": "未分级，需补充性别资料",
                })

    if gamma is not None and gamma < gamma_min:
        penalties.append(44.0 + min(30.0, (gamma_min - gamma) * 210.0))
        triggers["box_height"] = penalties[-1]
        evidence_notes.append(
            f"跳箱从 30 厘米升到 45 厘米后，反弹表现掉到了原来的 {round(gamma*100)}%（低于 {round(gamma_min*100)}% 保持线），遇到高冲击容易软腿卸力"
        )

    if sdi is not None:
        sc_sdi = _ruler_lower(sdi, sdi_eli, sdi_reg, 30.0)
        meters.append({
            "label": "连跳10次连续耐弹力",
            "current": f"后半程掉劲 {sdi:g}%",
            "score": sc_sdi,
            "zone": _zone_tag(sc_sdi),
            "regular_ref": f"普通线 掉劲≤{sdi_reg:g}%",
            "elite_ref": f"精英线 掉劲≤{sdi_eli:g}%",
            "note": "跳几下后小腿跟腱迅速泄劲" if sdi > sdi_max else "连续弹跳弹性持久",
        })
        if sdi > sdi_max:
            penalties.append(42.0 + min(36.0, (sdi - sdi_max) * 2.2))
            triggers["repeat"] = penalties[-1]
            evidence_notes.append(
                f"叉腰连续快跳 10 次时，最后三跳比前几跳弹性衰减了 {sdi:g}%（超过 {sdi_max:g}% 上限），连续起跳后劲不足"
            )

    graded_meters = [m for m in meters if m["zone"] != "ungraded"]
    ungraded_only = bool(meters) and not graded_meters and not penalties
    measurable = bool(graded_meters) or bool(penalties)
    if not penalties:
        severity = 0 if not measurable else 9
    else:
        top_p = max(penalties)
        extra = sum(1 for p in penalties if p >= 42.0) - 1
        raw_sev = top_p + max(0, extra) * 5.0
        # Amplify when absolute strength is already strong ("绝对力量较强，但弹性利用率低")
        if has_strong_base and raw_sev >= 40.0:
            raw_sev = min(98.0, raw_sev * 1.15 + 4.0)
        severity = int(round(_clamp(raw_sev, 0.0, 98.0)))

    reached_elite = measurable and severity < 20 and all(m["score"] >= 70.0 for m in graded_meters[:3]) if graded_meters else False
    if ungraded_only:
        level, level_label = "ungraded", "未分级 · 需补充资料"
    else:
        level, level_label = _level_from_severity(severity, measurable, reached_elite)
    is_shortcoming = measurable and severity >= 38

    base_tag = (
        "未分级 · 需补充性别资料"
        if ungraded_only
        else (
            "底盘力量较强，但快速借力与地面回弹没有充分兑现"
            if (has_strong_base and is_shortcoming)
            else ("弹性借力与快速回弹转化偏弱" if is_shortcoming else "下蹲借力与地面快速回弹表现良好")
        )
    )

    sj_qc_status = n.get("sj_qc_status") or ""
    eur_ft_ref = d.get("eur_ft_ref")
    eur_status = d.get("eur_status") or ""
    sj_qc_note = ""
    if eur is None and sj_qc_status == "all_pre_dip":
        sj_qc_note = "静蹲跳均存在明显预下沉，暂不评估弹性利用率，建议指导运动员蹲稳停顿 2 秒后直接发力重测。"
        if eur_ft_ref is not None:
            sj_qc_note += f"（腾空时间估算参考借力比 {eur_ft_ref:.2f}，仅供动作回看，未纳入正式评分）"
    elif eur is None and sj_qc_status == "insufficient_quiet":
        sj_qc_note = "静蹲跳起跳前静止停顿不足 0.8 秒最低要求，暂不评估弹性利用率，建议指导运动员蹲稳停顿满 2 秒后直接发力重测。"
        if eur_ft_ref is not None:
            sj_qc_note += f"（腾空时间估算参考借力比 {eur_ft_ref:.2f}，仅供动作回看，未纳入正式评分）"
    elif eur is None and sj_qc_status == "device_adopted_local_predip_conflict":
        sj_qc_note = "现场采用试次存在起跳前预下沉冲突，借力比暂挂起待人工复核。"
    elif eur is None and eur_status == "HEIGHT_METHOD_MISMATCH":
        sj_qc_note = "两种起跳采用了不同测高方式，暂不合并计算借力比，请使用同一种测高方式复测。"
    elif eur is None and eur_status == "ONE_SIDE_METHOD_UNSPECIFIED":
        sj_qc_note = "其中一项起跳未注明测高方式，借力比暂不参与正式分档评判。"
    elif eur is None and eur_status == "reference_only_unspecified_methods":
        sj_qc_note = "两种起跳均未注明测高方式，参考比值仅供留档，暂不参与正式短板评判。"

    if ungraded_only:
        summary = "已保留本次起跳速度与反弹实测成绩；当前未注明性别资料，依赖性别的分档暂不判定。"
        if sj_qc_note:
            summary += sj_qc_note
    elif not measurable:
        summary = sj_qc_note or "本次尚未录入停稳起跳、跳箱反弹或瞬间发力指标，补测后即可评估弹性借力效率。"
    elif is_shortcoming:
        prefix = "绝对力量底子不错，但存在“有劲使不出”：" if has_strong_base else "弹性与快速反弹偏弱："
        summary = prefix + evidence_notes[0] + "。"
        if sj_qc_note:
            summary += "此外，" + sj_qc_note
    else:
        summary = f"{graded_meters[0]['label']}达到本档参考水平。" + (sj_qc_note if sj_qc_note else "其他能力还需结合对应测试。")

    why_lines = (evidence_notes[:2] + ([sj_qc_note] if sj_qc_note else [])) if evidence_notes else [summary]
    coaching_tips = [
        "看下蹲和起跳能不能连起来，蹲到底不要多停一下。",
        "比较前后两次时，保持手臂姿势、下蹲幅度和起跳要求一致。",
        "速度快了也要看高度。跳得更低或落地不稳时，先停下来核对动作。",
    ]

    sq_kg = n.get("sq_1rm")
    pc_kg = n.get("pc_1rm") or n.get("floor_clean_kg")
    hop_reps = max(4, (d.get("hop10_inflection_k") or 7) - 1) if (sdi and sdi > sdi_max) else 6

    plan = {
        "focus_title": "补快速反弹与借力弹性专项课表（激活跟腱弹簧与瞬间爆发）",
        "coach_quote": "你的腿部力气其实够用了，吃亏在起跳太粘、不会借那一下回弹的巧劲。这几周我们少扛大重量死蹲，重点练脚底下像踩弹簧一样一沾地就弹起来，把身上的死劲全都练活！",
        "retest_goal": f"3 至 4 周后同条件复测：快速下蹲跳比停稳跳多跳 10% 以上，30 厘米跳下触地压进 {dj_ct_max/1000:.2f} 秒以内，0.25 秒发力比例提升到 {rfdi_min:g}% 以上。",
        "days": [
            {
                "day": "周一",
                "name": "轻中负重快速蹲跳 + 膝上快速高翻",
                "purpose": "打通“瞬间点火”神经速度，把慢力气转化成零点二秒内的爆发蹬伸",
                "cue": "快速负重蹲跳 4 组，每组 4 次（用深蹲单次最大重量的 35% 至 45%，每次用最快速度腾空） + 快速高翻 4 组，每组 3 次（用高翻最大重量的 70% 至 75%） · 休息 2 至 3 分钟",
                "percentages": [35, 45],
                "auto_kg": _kg_hint(sq_kg, 35, 45),
            },
            {
                "day": "周二",
                "name": "20至30厘米低箱快速跌落反弹跳",
                "purpose": "专治落地粘地，强化脚踝与跟腱像皮筋一样瞬间借力回弹",
                "cue": "4 组，每组 5 次 · 从箱上自然迈下，双脚前脚掌刚一碰地立刻全力向上弹起（目标触地少于 0.20 秒，声音清脆不闷砸） · 休息 2 分钟",
                "percentages": [],
                "auto_kg": "",
            },
            {
                "day": "周四",
                "name": "快速下蹲转换起跳 + 固定杠铃 3 秒极限快拉",
                "purpose": "缩短下蹲到起跳的转换卡顿，提升一眨眼调动全身力量的速度",
                "cue": "快速下蹲连贯起跳 4 组，每组 5 次（下蹲到底不许停顿，像压弹簧立刻反弹摸高） + 固定杆极限快拉 4 组，每组全力拉 3 秒（口令：听哨音一瞬间炸出最大力） · 休息 2 分钟",
                "percentages": [],
                "auto_kg": "",
            },
            {
                "day": "周五",
                "name": f"连续低栏架快跳（或叉腰分段快跳每组 {hop_reps} 次）",
                "purpose": "提升连续弹跳时的脚踝刚度与耐弹能力，防止比赛后半段腿软掉速",
                "cue": f"4 组，每组连续快跳 {hop_reps} 次 · 全程脚跟不砸地、膝盖不深弯，一旦感觉变慢立刻停下休息 · 组间休息 90 秒 + 负重提踵保持 3 组，每组 30 秒",
                "percentages": [],
                "auto_kg": "",
            },
        ],
    }

    return {
        "key": "elasticity",
        "title": "力量转化与弹性",
        "short_action": "补快速反弹与借力弹性",
        "measurable": measurable,
        "ungraded_missing_sex": ungraded_only,
        "is_shortcoming": is_shortcoming,
        "severity_score": severity,
        "level": level,
        "level_label": level_label,
        "has_strong_base": has_strong_base, "conversion_gap": bool(conv),
        "triggers": triggers,
        "contact_reference_ms": dj_ct_max,
        "rebound_reference": dj_rsi_min,
        "decay_reference_pct": sdi_max,
        "early_force_reference": rfdi_min,
        "long_contact": dj30_ct is not None and dj30_ct > dj_ct_max,
        "decay": sdi is not None and sdi > sdi_max,
        "summary": summary,
        "why_lines": why_lines,
        "coaching_tips": coaching_tips,
        "visual": {
            "chart_type": "elasticity_meters",
            "base_tag": base_tag,
            "regular_mark": 38,
            "elite_mark": 72,
            "jump_compare": jump_compare,
            "meters": meters,
        },
        "plan": plan,
    }


def _build_combo_plan(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    """Builds a balanced Primary + Secondary combined weekly plan when >=2 shortcomings exist."""
    d1 = first["plan"]["days"]
    d2 = second["plan"]["days"]
    return {
        "key": "combo",
        "label": f"主副兼顾：先抓{first['title']} + 兼顾{second['title']}",
        "focus_title": f"主副兼顾周课表（70% 精力主补{first['title']} + 30% 精力兼顾{second['title']}）",
        "coach_quote": f"这周我们重点先解决最要紧的“{first['title']}”，同时每次课顺带保留一项“{second['title']}”练习，两边都不耽误，但绝不贪多求累！",
        "retest_goal": f"优先看【{first['title']}】达标进度（{first['plan']['retest_goal']}），同时跟踪【{second['title']}】稳步改善。",
        "days": [
            {**d1[0], "day": "周一（主攻）"},
            {**d1[1], "day": "周二（主攻）"},
            {**d2[0], "day": "周四（副补）", "name": f"【兼顾{second['title']}】" + d2[0]["name"]},
            {**d2[1], "day": "周五（主副衔接）", "name": f"【兼顾{second['title']}】" + d2[1]["name"]},
        ],
    }


def _build_balanced_plan(d: dict[str, Any], n: dict[str, Any], tier_mode: str) -> dict[str, Any]:
    tier_name = "精英高水平组" if tier_mode == "elite" else "普通训练组"
    sq_kg = n.get("sq_1rm")
    pc_kg = n.get("pc_1rm") or n.get("floor_clean_kg")
    dl_kg = n.get("dl_1rm")
    return {
        "focus_title": f"三大能力均衡保持与稳步进阶课表（当前已达{tier_name}标准）",
        "coach_quote": "你目前左右腿均衡度、底盘力量和快速弹跳都没有明显短板，按常规节奏稳步推进、注意睡好恢复就行！",
        "retest_goal": "每 2 至 4 周用相同动作复测一次，确认力量稳步增长、左右腿差距继续保持在安全区内。",
        "days": [
            {
                "day": "周一",
                "name": "杠铃后深蹲 + 膝上高翻（力量与爆发综合维持）",
                "purpose": "同步巩固下肢底盘力量与全身爆发协调传力",
                "cue": "深蹲 4 组，每组 5 次（单次最大重量的 80% 至 83%） + 高翻 4 组，每组 3 次（最大重量的 75%） · 组间休息 3 分钟",
                "percentages": [80, 83],
                "auto_kg": _kg_hint(sq_kg, 80, 83),
            },
            {
                "day": "周二",
                "name": "30厘米跳箱快速反弹跳",
                "purpose": "维持脚踝与跟腱的快速反弹敏锐度",
                "cue": "4 组，每组 5 次 · 触地少于 0.20 秒干脆弹起，落地稳健不偏载 · 休息 2 分钟",
                "percentages": [],
                "auto_kg": _kg_hint(pc_kg, 75),
            },
            {
                "day": "周四",
                "name": "六角杠硬拉 + 单腿分腿蹲对称巩固",
                "purpose": "维持后链蹬伸推力与左右单腿对称控制",
                "cue": "硬拉 4 组，每组 4 次（单次最大重量的 82%） + 分腿蹲 3 组，每侧 6 次（两侧同重同数） · 休息 2 分钟",
                "percentages": [82],
                "auto_kg": _kg_hint(dl_kg, 82),
            },
            {
                "day": "周五",
                "name": "连续跨栏快跳与单脚落地稳控",
                "purpose": "保持连续起跳弹性耐力与高冲击落地稳定性",
                "cue": "连续低栏快跳 3 组，每组 6 次 + 单脚跨步跳落地稳停 3 组，每侧 4 次 · 休息 2 分钟",
                "percentages": [],
                "auto_kg": "",
            },
        ],
    }


def describe_conversion(d, n):
    """Explain the existing squat-to-jump rule once, without scoring it again."""
    if n["cmj_protocol"] == "single":
        return {"grade": "待补双脚跳", "note": "单脚跳不能和双脚跳的目标直接比较。请补测双脚叉腰下蹲跳。"}
    strength, jump = d.get("sq_rel"), d.get("cmj_h_cm")
    if strength is None or jump is None:
        missing = []
        if strength is None:
            missing.append("深蹲最大重量")
        if jump is None:
            missing.append("双脚下蹲跳高度")
        return {"grade": "待补测", "note": "补录" + "和".join(missing) + "后，再判断深蹲力量能否转成起跳表现。"}
    sex_canon = normalize_sex(n.get("sex"))
    evidence = f"深蹲达到体重的 {strength:.2f} 倍，双脚下蹲跳 {jump:g} 厘米。"
    if sex_canon not in ("male", "female"):
        return {"grade": "未分级，需补充资料", "note": evidence + "未注明性别资料，暂不套用男女分档转化线。"}
    result = conversion_check(strength, jump, height_method=n.get("cmj_height_method", "unspecified"), sex=sex_canon)
    if result:
        return {"grade": result["grade"], "note": result["note"] + "。"}
    if strength < (1.65 if sex_canon == "female" else STRONG_SQUAT_BW):
        return {"grade": "暂不分档", "note": evidence + "还未达到这条队内规则的力量前提，结合实测力量和反弹表现分别判断。"}
    return {"grade": "达到转化目标", "note": evidence + "已达到队内的跳高目标。短触地回弹能力还要看反弹测试。"}


def _evaluate_tier_bundle(diag: dict[str, Any], tier_mode: str) -> dict[str, Any]:
    d = diag["derived"]
    n = diag["normalized_input"]
    tier_name = "精英高水平组" if tier_mode == "elite" else "普通训练组"

    if n["cmj_protocol"] == "single":
        # A unilateral height is not a double-leg reference or a conversion target.
        d = dict(d, cmj_h_cm=None, rsi_mod=None, eur=None, dsi=None, sl_dl_ratio=None)
    mods = {
        "asymmetry": _eval_asymmetry(d, n, tier_mode),
        "strength": _eval_strength(d, n, tier_mode),
        "elasticity": _eval_elasticity(d, n, tier_mode),
    }

    shortcomings = [mods[k] for k in CAPABILITY_ORDER if mods[k]["is_shortcoming"]]
    # Sort strictly by severity_score descending; tie-break by safety/foundation order: asymmetry -> strength -> elasticity
    tie_order = {"asymmetry": 0, "strength": 1, "elasticity": 2}
    shortcomings.sort(key=lambda item: (-item["severity_score"], tie_order[item["key"]]))

    for idx, item in enumerate(shortcomings, start=1):
        item["priority_rank"] = idx
    for k in CAPABILITY_ORDER:
        if not mods[k]["is_shortcoming"]:
            mods[k]["priority_rank"] = None

    shortcoming_keys = [s["key"] for s in shortcomings]

    # Build selectable focus options for the coach
    choices: list[dict[str, Any]] = []
    for idx, sc in enumerate(shortcomings, start=1):
        badge = "系统推荐首选（最薄弱项）" if idx == 1 else f"第 {idx} 顺位可选短板"
        choices.append({
            "choice_id": sc["key"],
            "rank": idx,
            "recommended": idx == 1,
            "badge": badge,
            "button_label": sc["short_action"],
            "title": sc["title"],
            "severity_score": sc["severity_score"],
            "level_label": sc["level_label"],
            "reason_short": sc["summary"],
            "plan": sc["plan"],
            "why_lines": sc["why_lines"],
            "coaching_tips": sc["coaching_tips"],
        })

    if len(shortcomings) >= 2:
        combo = _build_combo_plan(shortcomings[0], shortcomings[1])
        choices.append({
            "choice_id": "combo",
            "rank": len(shortcomings) + 1,
            "recommended": False,
            "badge": "双项折中兼顾模式",
            "button_label": f"主副兼顾：{shortcomings[0]['short_action']} + {shortcomings[1]['short_action']}",
            "title": f"{shortcomings[0]['title']} + {shortcomings[1]['title']}",
            "severity_score": shortcomings[0]["severity_score"],
            "level_label": "主攻第 1 项 · 辅补第 2 项",
            "reason_short": f"以最急需的【{shortcomings[0]['title']}】占七成训练量，同时保留三成训练量兼顾【{shortcomings[1]['title']}】。",
            "plan": combo,
            "why_lines": [shortcomings[0]["summary"], shortcomings[1]["summary"]],
            "coaching_tips": shortcomings[0]["coaching_tips"][:2] + shortcomings[1]["coaching_tips"][:1],
        })

    if not choices and all(dim["measurable"] for dim in mods.values()):
        bal_plan = _build_balanced_plan(d, n, tier_mode)
        choices.append({
            "choice_id": "balanced",
            "rank": 1,
            "recommended": True,
            "badge": f"三大维度均已达{tier_name}标准",
            "button_label": "全面达标：常规均衡进阶计划",
            "title": "三大能力均衡保持",
            "severity_score": 0,
            "level_label": f"已达{tier_name}要求",
            "reason_short": (
                "按普通训练组标准，该队员左右均衡度、绝对力量与快速弹性均已过关；如需更高要求，可在上方切换至“精英高水平组”查看拔高短板。"
                if tier_mode == "regular"
                else "按精英高水平组标准，该队员左右均衡度、绝对力量与快速弹性全部达标，保持当前训练配比并监控疲劳即可。"
            ),
            "plan": bal_plan,
            "why_lines": [mods[k]["summary"] for k in CAPABILITY_ORDER],
            "coaching_tips": [
                "继续保持每周单双腿动作均衡搭配，不盲目暴增单周跳跃总量。",
                "大重量训练注意动作幅度完整，跳跃训练保持清脆短触地。",
                "每 2 至 4 周用相同条件复测一次，跟踪纵向变化。",
            ],
        })

    guidance = guide(diag, mods, shortcomings, choices, tier_mode=tier_mode)
    for k in CAPABILITY_ORDER:
        mods[k]["coach_advice"] = build_dimension_advice(
            k, mods[k], d, n, tier_mode=tier_mode, review=guidance["review"]
        )
    return {
        "tier_mode": tier_mode,
        "tier_label": tier_name,
        **guidance,
        "conversion": describe_conversion(d, n),
        "shortcoming_keys": shortcoming_keys,
        "shortcoming_count": len(shortcomings),
        "default_choice_id": choices[0]["choice_id"],
        "dimensions": [mods[k] for k in CAPABILITY_ORDER],
        "choices": choices,
    }


def coach_squad_tags(diag: dict[str, Any]) -> dict[str, Any]:
    """Compact summary attached to every squad roster row for instant multi-tier filtering."""
    if not diag["dirty_data_gate"]["passed"]:
        return {
            "coach_status": "hold",
            "regular": {"primary": "hold", "keys": [], "count": 0, "badge": "数据待核对"},
            "elite": {"primary": "hold", "keys": [], "count": 0, "badge": "数据待核对"},
        }
    d = diag["derived"]
    has_any = _has_results(d, diag["normalized_input"])
    if not has_any:
        return {
            "coach_status": "hold",
            "regular": {"primary": "hold", "keys": [], "count": 0, "badge": "待补测试"},
            "elite": {"primary": "hold", "keys": [], "count": 0, "badge": "待补测试"},
        }

    badge_map = {
        "asymmetry": "左右不均衡",
        "strength": "绝对力量弱",
        "elasticity": "力量转化与弹性弱",
        "balanced": "三项达标",
        "partial": "待补测",
    }
    reg = _evaluate_tier_bundle(diag, "regular")
    eli = _evaluate_tier_bundle(diag, "elite")

    def _pack(bundle: dict[str, Any]) -> dict[str, Any]:
        p = bundle["primary_status"]
        cnt = bundle["shortcoming_count"]
        b = badge_map.get(p, "全面达标")
        if cnt >= 2:
            b = f"首选{b} · {cnt}项短板"
        if bundle["review"] == "stop":
            b = "先复核"
        return {"primary": p, "keys": bundle["shortcoming_keys"], "count": cnt,
                "badge": b, "review": bundle["review"]}

    return {
        "coach_status": reg["primary_status"],
        "regular": _pack(reg),
        "elite": _pack(eli),
    }


def coach_status(diag: dict[str, Any], plan: dict[str, Any] | None = None) -> str:
    return coach_squad_tags(diag)["coach_status"]


def coach_brief(diag: dict[str, Any], plan: dict[str, Any] | None = None, history: Any = ()) -> dict[str, Any]:
    d = diag["derived"]
    if not diag["dirty_data_gate"]["passed"]:
        return {
            "valid": False,
            "status": "hold",
            "default_tier": "regular",
            "headline": "测试数值或单位有冲突，请先核对重测",
            "action": "本次录入的数值超出了正常人体动作范围（例如停稳跳比下蹲跳还高、或落地未站稳），系统已暂停生成训练建议，请回看测试动作后重新录入。",
            "facts": [["当前体重", f"{d['bw_kg']:g} 公斤"]],
            "decision": decision_sections(
                ["本次测试未通过校验，暂无法根据这些数值判断短板。"],
                ["先检查原始测试记录，确认每个数值对应的动作。"],
                ["核对左右标签、重量和时间单位，以及站位和仪器零点。"],
                ["更正录入或用同一设备重测异常项目，然后重新生成分析。"],
            ),
            "tiers": {},
        }

    has_any = _has_results(d, diag["normalized_input"])
    if not has_any:
        return {
            "valid": False,
            "status": "hold",
            "default_tier": "regular",
            "headline": "测试记录不足，请先补测力量或跳跃项目",
            "action": "请补充实测的跳高、左右出力、反弹或力量成绩。未测项目请留空。",
            "facts": [["当前体重", f"{d['bw_kg']:g} 公斤"]],
            "decision": decision_sections(
                [f"本次只有体重 {d['bw_kg']:g} 公斤，缺少可用于训练判断的成绩。"],
                ["先选一个方便重复的动作收集基线，如双脚叉腰下蹲跳。"],
                ["记录跳高和从下蹲到离地的用时，保持手臂姿势一致。"],
                ["下一次沿用同一测法。想判断力量转化时，再补录同动作标准的深蹲重量。"],
            ),
            "tiers": {},
        }

    reg_bundle = _evaluate_tier_bundle(diag, "regular")
    eli_bundle = _evaluate_tier_bundle(diag, "elite")

    # Plain-language quick overview facts strip
    n = diag["normalized_input"]
    facts: list[list[str]] = [["体重", f"{d['bw_kg']:g} 公斤"]]
    if d.get("cmj_h_cm") is not None:
        facts.append(["单脚下蹲跳" if n["cmj_protocol"] == "single" else "原地快速下蹲跳", f"{d['cmj_h_cm']:g} 厘米"])
    if d.get("sj_h_cm") is not None:
        facts.append(["蹲好停稳起跳", f"{d['sj_h_cm']:g} 厘米"])
    if n.get("sq_1rm") is not None and d.get("sq_rel") is not None:
        facts.append(["深蹲最大重量", f"{n['sq_1rm']:g} 公斤（{d['sq_rel']:.2f}倍体重）"])
    if n.get("pc_1rm") is not None and d.get("pc_rel") is not None:
        facts.append(["高翻最大重量", f"{n['pc_1rm']:g} 公斤（{d['pc_rel']:.2f}倍体重）"])
    if not d.get("imtp_is_proxy") and d.get("imtp_rel") is not None:
        facts.append(["全力上拉峰值", f"{d['imtp_rel']:.2f} 倍体重"])
    if d.get("ila_rsi_pct") is not None:
        facts.append(["单脚反弹左右差", f"{d['ila_rsi_pct']:g}%"])
    elif d.get("cmj_asym_ecc") is not None:
        side = "右侧出力少" if d["cmj_asym_ecc"] > 0 else ("左侧出力少" if d["cmj_asym_ecc"] < 0 else "两侧相同")
        facts.append(["下蹲刹住左右差", f"{abs(d['cmj_asym_ecc']):g}% · {side}"])
    if d.get("dj30_rsi_ft") is not None:
        ct_part = f"（触地 {d['dj30_ct_ms']/1000:.2f}秒）" if d.get("dj30_ct_ms") else ""
        facts.append(["30厘米跳下反弹", f"{d['dj30_rsi_ft']:.2f}{ct_part}"])
    for key, label, unit in (
        ("sl_cmj_l_h_cm", "左脚跳高", "厘米"), ("sl_cmj_r_h_cm", "右脚跳高", "厘米"),
        ("cmj_ttt_ms", "起跳用时", "毫秒"), ("tts_30_ms", "落地站稳", "毫秒"),
        ("cmj_asym_con", "蹬地左右差", "%"), ("dj45_rsi_ft", "45厘米反弹时间比", ""),
        ("dl_1rm", "硬拉重量", "公斤"), ("floor_clean_kg", "地面高翻", "公斤"),
        ("cmj_peak_power_w_kg", "峰值功率", "瓦/公斤"), ("sdi_10_pct", "连跳衰减", "%"),
        ("straight10_rsi_ft", "直腿跳时间比", ""), ("cmj_epf_bw", "下蹲峰值力", "倍体重"),
    ):
        val = d.get(key) if d.get(key) is not None else n.get(key)
        if val is not None:
            facts.append([label, f"{abs(val) if key == 'cmj_asym_con' else val:g} {unit}".strip()])
    if d.get("arm_swing_gain_cm") is not None and d.get("arm_swing_gain_pct") is not None:
        facts.append(["摆臂起跳增益", f"{d['arm_swing_gain_cm']:+.1f} 厘米（{d['arm_swing_gain_pct']:+.1f}%）"])
    return {
        "valid": True,
        "status": reg_bundle["primary_status"],
        "default_tier": "regular",
        "headline": reg_bundle["headline"],
        "action": reg_bundle["priority_advice"],
        "facts": facts, "comparison": comparisons(d, n, history),
        "tiers": {
            "regular": reg_bundle,
            "elite": eli_bundle,
        },
    }

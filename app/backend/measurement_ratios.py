"""Calculate ratios from the selected observations before rounding any display values."""
from __future__ import annotations

import re
from math import isfinite
from typing import Any

EXTRA_FIELDS = {
    "sja_h_cm": "摆臂静蹲跳高度（cm）", "sl_sj_l_h_cm": "左腿静蹲跳（cm）",
    "sl_sj_r_h_cm": "右腿静蹲跳（cm）", "ash_i_l_n": "左肩 I 位净峰力（N）",
    "ash_i_r_n": "右肩 I 位净峰力（N）", "cmja_selected_h_cm": "摆臂反向跳入选高度（cm）",
    "pogo_free_rsr": "自由直腿跳现场腾空 / 触地", "pogo_selected_rsr": "自由直腿跳复算腾空 / 触地",
    "pogo_selected_rsi": "自由直腿跳复算跳高 / 触地（m/s）",
}

EUR_ALGORITHM_VERSION = "fp-eur-v2"


def parse_height_method_label(unit_text: str | None) -> str:
    """
    Parse height calculation method from an index/header unit string.
    '跳高 (cm)' indicates unit only -> 'unspecified'.
    """
    u = str(unit_text or "").strip().lower()
    if not u:
        return "unspecified"
    if "腾空" in u or "flight" in u or re.search(r"(?<![a-z])ft(?![a-z])", u):
        return "ft"
    if "冲量" in u or "imp" in u:
        return "impulse"
    return "unspecified"


def evaluate_eur_pair(norm: dict[str, Any], raw: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Single authoritative EUR (CMJ / SJ) pairing & eligibility validator shared across
    group_csv, partner_csv, biomechanics_engine, measurement_ratios, standards, overview,
    coach shortcomings, and prescription_engine.

    Rules:
      - CMJ and SJ may come from different trial_index values within the SAME session.
      - Both must be bilateral akimbo jumps.
      - If device register adopted SJ while local waveform QC detected pre-dip / start conflict,
        keep raw device SJ score, mark conflict ('qc_conflict_pending_review'), and suspend official EUR.
      - Both 'impulse' -> valid official EUR + standard_impulse_eur populated.
      - Both 'ft' -> valid official FT EUR + standard_impulse_eur is None.
      - Mixed ('impulse' vs 'ft') or one side 'unspecified' -> official EUR is None with explicit reason.
      - Legacy summary where BOTH methods are 'unspecified' (and not a device register) -> official EUR is None
        (excluded from official grading, cross-method trends, and prescription), while eur_legacy_ref preserves
        the unverified ratio transparently as '方法未注明，仅供参考'.
    """
    raw = raw if isinstance(raw, dict) else {}
    cmj_proto = str(norm.get("cmj_protocol") or "akimbo").strip().lower()
    cmj_method = str(norm.get("cmj_height_method") or "unspecified").strip().lower()
    sj_method = str(norm.get("sj_height_method") or "unspecified").strip().lower()
    cmj_m = _num(norm.get("cmj_h_m"))
    sj_m = _num(norm.get("sj_h_m"))
    cmj_cm = (cmj_m * 100.0) if (cmj_m is not None and cmj_m > 0) else None
    sj_cm = (sj_m * 100.0) if (sj_m is not None and sj_m > 0) else None
    sj_qc = str(norm.get("sj_qc_status") or "").strip().lower()
    pre_dip = _num(norm.get("sj_pre_dip_pct"))
    score_origin = str(raw.get("score_origin") or norm.get("score_origin") or "").strip().lower()
    cmj_trial = norm.get("cmj_trial_index", raw.get("cmj_trial_index"))
    sj_trial = norm.get("sj_trial_index", raw.get("sj_trial_index"))

    base_meta: dict[str, Any] = {
        "unit": "",
        "protocol": cmj_proto,
        "numerator_cm": round(cmj_cm, 4) if cmj_cm is not None else None,
        "denominator_cm": round(sj_cm, 4) if sj_cm is not None else None,
        "numerator_method": cmj_method,
        "denominator_method": sj_method,
        "numerator_trial_index": cmj_trial,
        "denominator_trial_index": sj_trial,
        "source": score_origin or str(norm.get("vendor") or "summary"),
        "algorithm_version": EUR_ALGORITHM_VERSION,
    }

    if cmj_cm is None or sj_cm is None:
        missing_reason = "MISSING_BOTH_CMJ_AND_SJ" if (cmj_cm is None and sj_cm is None) else (
            "MISSING_CMJ" if cmj_cm is None else "MISSING_SJ"
        )
        return {
            "eur": None,
            "standard_impulse_eur": None,
            "eur_legacy_ref": None,
            "eur_device_raw_ref": None,
            "warning": None,
            "meta": {
                **base_meta,
                "method": None,
                "status": "unmeasured",
                "reason": missing_reason,
                "eligible_for_grading": False,
                "eligible_for_trend": False,
                "eligible_for_prescription": False,
            },
        }

    if cmj_proto != "akimbo":
        return {
            "eur": None,
            "standard_impulse_eur": None,
            "eur_legacy_ref": None,
            "eur_device_raw_ref": None,
            "warning": None,
            "meta": {
                **base_meta,
                "method": None,
                "status": "not_comparable",
                "reason": "PROTOCOL_NOT_AKIMBO",
                "eligible_for_grading": False,
                "eligible_for_trend": False,
                "eligible_for_prescription": False,
            },
        }

    raw_ratio = cmj_cm / sj_cm

    if sj_qc in ("device_adopted_local_predip_conflict", "device_adopted_local_qc_conflict"):
        return {
            "eur": None,
            "standard_impulse_eur": None,
            "eur_legacy_ref": None,
            "eur_device_raw_ref": raw_ratio,
            "warning": {
                "code": "WARN_SJ_LOCAL_WAVEFORM_CONFLICT",
                "field": "eur",
                "message": "设备已采用 SJ 成绩，但本地波形质控检出预下沉或起点冲突：已保留设备原分与来源比值，正式 EUR 判级与自动调课挂起至人工复核。",
            },
            "meta": {
                **base_meta,
                "method": cmj_method if cmj_method == sj_method else "conflict",
                "status": "qc_conflict_pending_review",
                "reason": "SJ_LOCAL_WAVEFORM_PREDIP_CONFLICT",
                "device_raw_eur": round(raw_ratio, 6),
                "eligible_for_grading": False,
                "eligible_for_trend": False,
                "eligible_for_prescription": False,
            },
        }

    if sj_qc not in ("", "valid") or (pre_dip is not None and pre_dip > 5.0):
        return {
            "eur": None,
            "standard_impulse_eur": None,
            "eur_legacy_ref": None,
            "eur_device_raw_ref": None,
            "warning": None,
            "meta": {
                **base_meta,
                "method": None,
                "status": "invalid_sj_qc",
                "reason": "SJ_REJECTED_OR_PREDIP",
                "eligible_for_grading": False,
                "eligible_for_trend": False,
                "eligible_for_prescription": False,
            },
        }

    if cmj_method == "impulse" and sj_method == "impulse":
        return {
            "eur": raw_ratio,
            "standard_impulse_eur": raw_ratio,
            "eur_legacy_ref": None,
            "eur_device_raw_ref": None,
            "warning": None,
            "meta": {
                **base_meta,
                "method": "impulse",
                "status": "valid",
                "reason": None,
                "eligible_for_grading": True,
                "eligible_for_trend": True,
                "eligible_for_prescription": True,
            },
        }

    if cmj_method == "ft" and sj_method == "ft":
        return {
            "eur": raw_ratio,
            "standard_impulse_eur": None,
            "eur_legacy_ref": None,
            "eur_device_raw_ref": None,
            "warning": None,
            "meta": {
                **base_meta,
                "method": "ft",
                "status": "valid",
                "reason": None,
                "eligible_for_grading": True,
                "eligible_for_trend": True,
                "eligible_for_prescription": True,
            },
        }

    if {cmj_method, sj_method} == {"impulse", "ft"}:
        return {
            "eur": None,
            "standard_impulse_eur": None,
            "eur_legacy_ref": None,
            "eur_device_raw_ref": None,
            "warning": {
                "code": "WARN_EUR_METHOD_MISMATCH",
                "field": "eur",
                "message": (
                    f"CMJ ({cmj_method}) 与 SJ ({sj_method}) 测高方法不一致，已挂起正式 EUR 计算；"
                    "请使用同一测高口径（同为冲量法或同为腾空法）复核或补测。"
                ),
            },
            "meta": {
                **base_meta,
                "method": None,
                "status": "not_comparable",
                "reason": "HEIGHT_METHOD_MISMATCH",
                "eligible_for_grading": False,
                "eligible_for_trend": False,
                "eligible_for_prescription": False,
            },
        }

    if cmj_method != "unspecified" or sj_method != "unspecified" or score_origin == "device_register":
        return {
            "eur": None,
            "standard_impulse_eur": None,
            "eur_legacy_ref": None,
            "eur_device_raw_ref": None,
            "warning": {
                "code": "WARN_EUR_METHOD_UNSPECIFIED",
                "field": "eur",
                "message": (
                    f"CMJ ({cmj_method}) 与 SJ ({sj_method}) 至少一项未注明测高方法（如仅标“跳高 (cm)”），"
                    "未生成正式 EUR；请确认两项采用相同测高法后再比较。"
                ),
            },
            "meta": {
                **base_meta,
                "method": None,
                "status": "not_comparable",
                "reason": "HEIGHT_METHOD_UNSPECIFIED",
                "eligible_for_grading": False,
                "eligible_for_trend": False,
                "eligible_for_prescription": False,
            },
        }

    # Legacy summary record where BOTH cmj_height_method and sj_height_method are 'unspecified'
    return {
        "eur": None,
        "standard_impulse_eur": None,
        "eur_legacy_ref": raw_ratio,
        "eur_device_raw_ref": None,
        "warning": {
            "code": "WARN_EUR_LEGACY_UNSPECIFIED",
            "field": "eur",
            "message": "CMJ 与 SJ 均未注明测高方法：比值仅保存在 eur_legacy_ref 供历史参考，不参与正式判级、跨法趋势或自动调课。",
        },
        "meta": {
            **base_meta,
            "method": "unspecified",
            "status": "legacy_reference_only",
            "reason": "HEIGHT_METHOD_BOTH_UNSPECIFIED",
            "reference_field": "eur_legacy_ref",
            "reference_value": round(raw_ratio, 6),
            "eligible_for_grading": False,
            "eligible_for_trend": False,
            "eligible_for_prescription": False,
        },
    }


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (float, int)):
        try:
            f = float(v)
        except OverflowError:
            return None
        return f if isfinite(f) else None
    if isinstance(v, str) and v.strip():
        try:
            f = float(v.strip())
        except (ValueError, OverflowError):
            return None
        return f if isfinite(f) else None
    return None


def positive(v):
    f = _num(v)
    return f is not None and f > 0


def non_negative(v):
    f = _num(v)
    return f is not None and f >= 0


_DERIVED_RATIO_KEYS = (
    "uniform_eur", "eur_legacy_ref", "eur_device_raw_ref", "arm_eur", "arm_gain", "sja_gain",
    "sl_eur_l", "sl_eur_r", "sl_dl_l", "sl_dl_r", "sl_sj_dl_l", "sl_sj_dl_r",
    "sl_cmj_lsi_pct", "sl_sj_lsi_pct", "ash_lsi_pct", "tts_lsi_pct",
    "sl_imtp_lsi_pct", "cmj_pf_lsi_pct",
    "dj30_rsr", "dj30_rsi", "dj45_rsr", "dj45_rsi",
)


def calculate(n, d, raw):
    ratios = []
    n = n if isinstance(n, dict) else {}
    raw = raw if isinstance(raw, dict) else {}
    if isinstance(d, dict):
        for stale_k in _DERIVED_RATIO_KEYS:
            d.pop(stale_k, None)

    def add(key, label, a, b, percent=False, *, gain=False, allow_zero_num=False, unit_override=None, extra_meta=None):
        fa = _num(a)
        fb = _num(b)
        if fb is None or fb <= 0:
            return
        if fa is None or (fa < 0 if allow_zero_num else fa <= 0):
            return
        v = (fa / fb - int(gain)) * (100 if percent else 1)
        if not isfinite(v):
            return
        u = unit_override if unit_override is not None else ("%" if percent else "")
        item = dict(key=key, label=label, numerator=round(fa, 7), denominator=round(fb, 7),
                    value=round(v, 9), unit=u, gain=gain)
        if extra_meta:
            item.update(extra_meta)
        ratios.append(item)

    def symmetry(key, label, a, b, allow_zero=False):
        fa = _num(a)
        fb = _num(b)
        if fa is None or fb is None:
            return
        hi = max(fa, fb)
        lo = min(fa, fb)
        if hi <= 0 or (lo < 0 if allow_zero else lo <= 0):
            return
        add(key, label, lo, hi, True, allow_zero_num=allow_zero)

    cmj_m = _num(n.get("cmj_h_m")) if n.get("cmj_protocol") == "akimbo" else None
    cmj = cmj_m * 100 if positive(cmj_m) else None
    pre_dip = _num(n.get("sj_pre_dip_pct"))
    sj_m = (
        _num(n.get("sj_h_m"))
        if n.get("sj_qc_status") in (None, "", "valid") and (pre_dip is None or pre_dip <= 5)
        else None
    )
    sj = sj_m * 100 if positive(sj_m) else None

    eur_eval = evaluate_eur_pair(n, raw)
    eur_meta = eur_eval["meta"]
    if eur_eval["eur"] is not None:
        m_tag = "冲量法" if eur_meta.get("method") == "impulse" else "腾空法"
        add(
            "eur",
            f"叉腰 EUR · CMJ / SJ（{m_tag}）",
            cmj,
            sj,
            extra_meta={
                "method": eur_meta.get("method"),
                "eligible_for_grading": True,
                "ratio_direction": "window_neutral_profile",
                "components": {
                    "numerator_key": "cmj_h_cm",
                    "numerator_label": "叉腰 CMJ 跳高",
                    "numerator_value": round(float(cmj), 4),
                    "numerator_unit": "cm",
                    "numerator_method": eur_meta.get("numerator_method"),
                    "denominator_key": "sj_h_cm",
                    "denominator_label": "叉腰 SJ 跳高",
                    "denominator_value": round(float(sj), 4),
                    "denominator_unit": "cm",
                    "denominator_method": eur_meta.get("denominator_method"),
                    "is_proxy": False,
                },
            },
        )
    elif eur_eval["eur_legacy_ref"] is not None:
        add(
            "eur_legacy_ref",
            "方法未注明 · 参考 CMJ / SJ（仅供参考，不参与判级）",
            cmj,
            sj,
            extra_meta={
                "method": "unspecified",
                "eligible_for_grading": False,
                "ratio_direction": "window_neutral_profile",
                "components": {
                    "numerator_key": "cmj_h_cm",
                    "numerator_label": "CMJ 跳高",
                    "numerator_value": round(float(cmj), 4),
                    "numerator_unit": "cm",
                    "numerator_method": "unspecified",
                    "denominator_key": "sj_h_cm",
                    "denominator_label": "SJ 跳高",
                    "denominator_value": round(float(sj), 4),
                    "denominator_unit": "cm",
                    "denominator_method": "unspecified",
                    "is_proxy": False,
                },
            },
        )
    elif eur_eval["eur_device_raw_ref"] is not None:
        raw_sj_cm = (_num(n.get("sj_h_m")) or 0.0) * 100.0
        add(
            "eur_device_raw_ref",
            "设备原分参考 CMJ / SJ（本地波形质控冲突，待复核）",
            cmj,
            raw_sj_cm,
            extra_meta={
                "method": eur_meta.get("method"),
                "eligible_for_grading": False,
                "ratio_direction": "window_neutral_profile",
                "components": {
                    "numerator_key": "cmj_h_cm",
                    "numerator_label": "CMJ 跳高",
                    "numerator_value": round(float(cmj), 4),
                    "numerator_unit": "cm",
                    "numerator_method": eur_meta.get("numerator_method"),
                    "denominator_key": "sj_h_cm",
                    "denominator_label": "设备采用 SJ 跳高（质控待复核）",
                    "denominator_value": round(float(raw_sj_cm), 4),
                    "denominator_unit": "cm",
                    "denominator_method": eur_meta.get("denominator_method"),
                    "is_proxy": False,
                },
            },
        )

    if isinstance(d, dict) and _num(n.get("cmj_pf_n")) and _num(d.get("imtp_pf_n")):
        is_proxy_imtp = bool(d.get("imtp_is_proxy"))
        dsi_key = "dsi_proxy" if is_proxy_imtp else "dsi_measured"
        dsi_label = (
            "代理动态力量比 · CMJ 峰值力 / 深蹲回归估算 IMTP（仅供参考，不判档）"
            if is_proxy_imtp
            else "动态力量动用指数 DSI · CMJ 总峰值力 / 实测 IMTP 总峰值力"
        )
        add(
            dsi_key,
            dsi_label,
            n.get("cmj_pf_n"),
            d.get("imtp_pf_n"),
            extra_meta={
                "method": "squat_proxy_estimate" if is_proxy_imtp else "measured_gross_peak_force",
                "eligible_for_grading": not is_proxy_imtp,
                "ratio_direction": "window_neutral_profile",
                "is_proxy": is_proxy_imtp,
                "components": {
                    "numerator_key": "cmj_pf_n",
                    "numerator_label": "CMJ 总峰值力",
                    "numerator_value": round(float(n["cmj_pf_n"]), 2),
                    "numerator_bw": d.get("cmj_pf_bw"),
                    "numerator_unit": "N",
                    "denominator_key": "imtp_pf_n",
                    "denominator_label": "回归估算 IMTP 总力" if is_proxy_imtp else "实测 IMTP 总峰值力",
                    "denominator_value": round(float(d["imtp_pf_n"]), 2),
                    "denominator_bw": d.get("imtp_rel"),
                    "denominator_unit": "N",
                    "is_proxy": is_proxy_imtp,
                },
            },
        )

    for key, title in (("imtp_pf_n", "IMTP 总峰值力"), ("hip_ext_iso_n", "髋伸等长"),
                       ("ankle_ext_iso_n", "踝伸等长"), ("cmj_pf_n", "CMJ 峰值力")):
        add(key[:-1]+"bw", title+" / 体重力（BW）", n.get(key), n.get("bw_n"))
    register = raw.get("csv_results")
    jump_methods = (register.get("jump_methods") or {}) if isinstance(register, dict) else {}
    if isinstance(register, dict) and isinstance(register.get("uniform"), dict):
        uniform = register["uniform"]
        add("uniform_eur", "索引统一复算 · CMJ / SJ", uniform.get("cmj_h_cm"), uniform.get("sj_h_cm"),
            extra_meta={"method": "impulse_uniform", "eligible_for_grading": False})

    def _aux_compatible(m_a: str | None, m_b: str | None) -> bool:
        a_norm = (m_a or "unspecified").lower()
        b_norm = (m_b or "unspecified").lower()
        return {a_norm, b_norm} != {"impulse", "ft"}

    if _aux_compatible(jump_methods.get("cmja_h_cm"), jump_methods.get("sja_h_cm")):
        add("arm_eur", "摆臂跳高比 · CMJA / SJA", n.get("cmja_h_cm"), n.get("sja_h_cm"))
    if _aux_compatible(jump_methods.get("cmja_h_cm"), n.get("cmj_height_method")):
        add("arm_gain", "摆臂增益 · CMJA 相对 CMJ", n.get("cmja_h_cm"), cmj, True, gain=True)
    if _aux_compatible(jump_methods.get("sja_h_cm"), n.get("sj_height_method")):
        add("sja_gain", "摆臂静蹲跳增益 · SJA 相对 SJ", n.get("sja_h_cm"), sj, True, gain=True)
    for side, leg in (("l","左"), ("r","右")):
        sl_key = f"sl_cmj_{side}_h_cm"
        st_key = f"sl_sj_{side}_h_cm"
        sl = n.get(sl_key)
        static = n.get(st_key)
        if _aux_compatible(jump_methods.get(sl_key), jump_methods.get(st_key)):
            add(f"sl_eur_{side}", leg+"腿借力比 · 单腿 CMJ / 单腿 SJ", sl, static)
        if _aux_compatible(jump_methods.get(sl_key), n.get("cmj_height_method")):
            add(f"sl_dl_{side}", leg+"脚 / 双脚 CMJ", sl, cmj, True)
        if _aux_compatible(jump_methods.get(st_key), n.get("sj_height_method")):
            add(f"sl_sj_dl_{side}", leg+"脚 / 双脚 SJ", static, sj, True)
    for key, label, pair in (
        ("sl_cmj_lsi_pct","单腿 CMJ 高度对称率","sl_cmj_{}_h_cm"),
        ("sl_sj_lsi_pct","单腿 SJ 高度对称率","sl_sj_{}_h_cm"),
        ("ash_lsi_pct","肩部净峰力对称率","ash_i_{}_n"),
        ("tts_lsi_pct","落地稳定时间比 · 快侧 / 慢侧","tts_{}_ms"),
        ("sl_imtp_lsi_pct","单腿 IMTP 峰值力对称率","sl_imtp_{}_n"),
        ("cmj_pf_lsi_pct","CMJ 双板向心峰值力对称率","cmj_pf_{}_n"),
    ):
        if key == "tts_lsi_pct" and n.get("tts_qc_status") not in (None,"","valid"):
            continue
        if key == "cmj_pf_lsi_pct" and n.get("cmj_protocol") == "single":
            continue
        symmetry(key, label, n.get(pair.format("l")), n.get(pair.format("r")), allow_zero=(key == "tts_lsi_pct"))
    for height in (30,45):
        prefix = "dj"+str(height)
        ct = n.get(prefix+"_ct_s")
        add(prefix+"_rsr", f"{height} cm 跌落跳 · 腾空 / 触地", n.get(prefix+"_ft_s"), ct)
        add(prefix+"_rsi", f"{height} cm 跌落跳 · 跳高 / 触地（m/s）", n.get(prefix+"_h_m"), ct)
    if isinstance(d, dict):
        for r in ratios:
            if r["key"] not in ("eur", "dsi_measured", "dsi_proxy") and not r["key"].endswith("_bw"):
                d[r["key"]] = r["value"]
    return ratios

"""
Unified Historical Comparability & Time-Truncated Team Reference Filter (P1-07).
Ensures per-metric comparability rules are consistent across longitudinal progress,
coach comparisons, rolling trends, personal monitoring, Modified Z-scores, and
Bayesian drop checks, while isolating team reference baselines from future data,
other teams/orgs, demo records, unverified legacy imports, and target self-inclusion.
"""

from __future__ import annotations

from typing import Any

CMJ_HEIGHT_DEPENDENT_KEYS = {
    "cmj_h_cm",
    "rsi_mod",
    "cmj_ttt_ms",
}

CMJ_PROTO_ONLY_KEYS = {
    "cmj_pf_bw",
    "mcp_w_kg",
    "cmj_peak_power_w_kg",
    "cmj_epf_bw",
    "cmj_depth_cm",
    "cmj_edrfd_n_s_kg",
    "cmj_ecc_rfd_100_kg",
    "cmj_con_rfd_100_kg",
}

CMJ_ASYM_KEYS = {
    "cmj_asym_ecc",
    "cmj_asym_ecc_abs",
    "cmj_asym_con",
    "cmj_asym_con_abs",
}


def _norm_protocol(row: dict[str, Any]) -> tuple[str, bool, bool]:
    """
    Returns (protocol_value, is_explicit, explicitly_unspecified).
    Never silently maps an explicitly unknown/unspecified protocol to 'akimbo'.
    """
    raw = row.get("cmj_protocol")
    explicit_flag = row.get("cmj_protocol_explicit")
    if raw is None or str(raw).strip() == "":
        return "unspecified", False, False
    val = str(raw).strip().lower()
    if val in ("unspecified", "unknown"):
        return "unspecified", False, True
    if explicit_flag is False:
        return val, False, False
    return val, True, False


def _norm_opt_str(row: dict[str, Any], *keys: str) -> str:
    for k in keys:
        v = row.get(k)
        if v is not None and str(v).strip():
            return str(v).strip().lower()
    return ""


def _norm_load(row: dict[str, Any]) -> float | None:
    v = row.get("external_load_kg")
    if v in (None, ""):
        return None
    try:
        return round(float(v), 3)
    except (TypeError, ValueError):
        return None


def build_comparability_key(row: dict[str, Any], metric_key: str | None = None) -> dict[str, Any]:
    """
    Builds a structured protocol, device, and algorithm comparability key (V06).
    Covers: hand position/protocol, bilateral vs unilateral, box height, external load,
    body vs system mass basis, net vs total force caliber, instrument/device, algorithm version.
    """
    proto, proto_exp, proto_unspec = _norm_protocol(row)
    bilateral_mode = "unilateral" if proto == "single" else ("bilateral" if proto in ("akimbo", "arms") else "unspecified")
    box_h = row.get("box_height_cm")
    if box_h in (None, "") and metric_key:
        if metric_key.startswith("dj30"):
            box_h = 30.0
        elif metric_key.startswith("dj45"):
            box_h = 45.0
        elif metric_key.startswith("dj20"):
            box_h = 20.0
    load_kg = _norm_load(row)
    mass_basis = _norm_opt_str(row, "mass_basis") or ("system_mass" if (load_kg and load_kg > 0) else "body_mass")
    force_caliber = _norm_opt_str(row, "force_caliber") or "total"
    device = _norm_opt_str(row, "device_model", "device", "vendor")
    if device in ("canonical", "summary", ""):
        device = ""
    algo_ver = _norm_opt_str(row, "algorithm_version")
    return {
        "metric_key": metric_key,
        "cmj_protocol": proto,
        "cmj_protocol_explicit": proto_exp,
        "cmj_protocol_explicitly_unspecified": proto_unspec,
        "bilateral_mode": bilateral_mode,
        "cmj_height_method": _norm_opt_str(row, "cmj_height_method") or "unspecified",
        "sj_height_method": _norm_opt_str(row, "sj_height_method") or "unspecified",
        "box_height_cm": float(box_h) if box_h not in (None, "") else None,
        "external_load_kg": load_kg,
        "mass_basis": mass_basis,
        "force_caliber": force_caliber,
        "device_model": device or None,
        "algorithm_version": algo_ver or None,
    }


def _check_shared_metadata_compat(
    past_row: dict[str, Any],
    target_row: dict[str, Any],
    metric_key: str,
) -> tuple[bool, str | None]:
    # 1. External load & mass basis comparability
    p_load = _norm_load(past_row)
    t_load = _norm_load(target_row)
    if (p_load or 0.0) != (t_load or 0.0):
        return False, "EXTERNAL_LOAD_MISMATCH"
    p_mb = _norm_opt_str(past_row, "mass_basis")
    t_mb = _norm_opt_str(target_row, "mass_basis")
    if p_mb and t_mb and p_mb != t_mb:
        return False, "MASS_BASIS_MISMATCH"

    # 2. Force caliber comparability (net vs total)
    p_fc = _norm_opt_str(past_row, "force_caliber")
    t_fc = _norm_opt_str(target_row, "force_caliber")
    if p_fc and t_fc and p_fc != t_fc:
        return False, "FORCE_CALIBER_MISMATCH"

    # 3. Drop-jump box height comparability when explicit box_height_cm is provided
    p_box = past_row.get("box_height_cm")
    t_box = target_row.get("box_height_cm")
    if p_box not in (None, "") and t_box not in (None, ""):
        try:
            if abs(float(p_box) - float(t_box)) > 0.5:
                return False, "BOX_HEIGHT_MISMATCH"
        except (TypeError, ValueError):
            return False, "BOX_HEIGHT_INVALID"

    # 4. Device / instrument comparability (when both declare a concrete hardware device)
    p_dev = _norm_opt_str(past_row, "device_model", "device")
    t_dev = _norm_opt_str(target_row, "device_model", "device")
    if p_dev and t_dev and p_dev != t_dev:
        return False, "DEVICE_MISMATCH"

    # 5. Algorithm version comparability (when both declare an explicit signal/algorithm version)
    p_alg = _norm_opt_str(past_row, "algorithm_version")
    t_alg = _norm_opt_str(target_row, "algorithm_version")
    if p_alg and t_alg and p_alg != t_alg:
        return False, "ALGORITHM_VERSION_MISMATCH"

    return True, None


def _check_cmj_protocol_compat(
    past_row: dict[str, Any],
    target_row: dict[str, Any],
    *,
    strict_protocol: bool = False,
) -> tuple[bool, str | None]:
    p_proto, p_exp, p_unspec = _norm_protocol(past_row)
    t_proto, t_exp, t_unspec = _norm_protocol(target_row)

    # Explicitly unspecified/unknown protocol MUST NOT be formally compared with any explicit protocol
    if p_unspec or t_unspec:
        if p_exp or t_exp:
            return False, "PROTOCOL_UNSPECIFIED_VS_EXPLICIT"
        return False, "CMJ_PROTOCOL_UNSPECIFIED"

    # Missing protocol on one side vs explicit protocol on the other -> suspend formal comparison
    if p_proto == "unspecified" and t_exp:
        return False, "PROTOCOL_UNSPECIFIED_VS_EXPLICIT"
    if t_proto == "unspecified" and p_exp:
        return False, "PROTOCOL_UNSPECIFIED_VS_EXPLICIT"

    if strict_protocol and (not p_exp or not t_exp):
        return False, "CMJ_PROTOCOL_UNSPECIFIED"

    # Both omitted/legacy implicit (e.g. legacy summary dicts without explicit cmj_protocol)
    p_eff = "akimbo" if p_proto == "unspecified" else p_proto
    t_eff = "akimbo" if t_proto == "unspecified" else t_proto
    if p_eff != t_eff:
        return False, "CMJ_PROTOCOL_MISMATCH"
    return True, None


def is_metric_history_comparable(
    metric_key: str,
    past_row: dict[str, Any],
    target_row: dict[str, Any],
    *,
    strict_protocol: bool = False,
) -> tuple[bool, str | None]:
    """
    Determine whether `past_row` is comparable to `target_row` for `metric_key`.
    Strength, DJ, TTS, and single-leg metrics are NEVER discarded merely because
    CMJ height method changed between sessions, while protocol, external load,
    box height, force caliber, device, and algorithm-version mismatches suspend
    formal comparability with an explicit reason code (V06).
    """
    meta_ok, meta_reason = _check_shared_metadata_compat(past_row, target_row, metric_key)
    if not meta_ok:
        return False, meta_reason

    p_cmj_m = str(past_row.get("cmj_height_method") or "unspecified").strip().lower()
    t_cmj_m = str(target_row.get("cmj_height_method") or "unspecified").strip().lower()

    if metric_key in CMJ_HEIGHT_DEPENDENT_KEYS:
        ok_p, reason_p = _check_cmj_protocol_compat(past_row, target_row, strict_protocol=strict_protocol)
        if not ok_p:
            return False, reason_p
        if p_cmj_m != t_cmj_m:
            return False, "CMJ_HEIGHT_METHOD_MISMATCH"
        return True, None

    if metric_key == "eur":
        ok_p, reason_p = _check_cmj_protocol_compat(past_row, target_row, strict_protocol=strict_protocol)
        if not ok_p:
            return False, reason_p
        if p_cmj_m != t_cmj_m:
            return False, "CMJ_HEIGHT_METHOD_MISMATCH"
        p_sj_m = str(past_row.get("sj_height_method") or p_cmj_m).strip().lower()
        t_sj_m = str(target_row.get("sj_height_method") or t_cmj_m).strip().lower()
        if p_sj_m != t_sj_m:
            return False, "SJ_HEIGHT_METHOD_MISMATCH"
        return True, None

    if metric_key == "sj_h_cm":
        p_sj_m = str(past_row.get("sj_height_method") or "unspecified").strip().lower()
        t_sj_m = str(target_row.get("sj_height_method") or "unspecified").strip().lower()
        if p_sj_m != t_sj_m:
            return False, "SJ_HEIGHT_METHOD_MISMATCH"
        p_qc = str(past_row.get("sj_qc_status") or "valid").strip().lower()
        t_qc = str(target_row.get("sj_qc_status") or "valid").strip().lower()
        if p_qc not in ("", "valid") or t_qc not in ("", "valid"):
            return False, "SJ_QC_NOT_VALID"
        return True, None

    if metric_key in CMJ_PROTO_ONLY_KEYS:
        ok_p, reason_p = _check_cmj_protocol_compat(past_row, target_row, strict_protocol=strict_protocol)
        if not ok_p:
            return False, reason_p
        return True, None

    if metric_key in CMJ_ASYM_KEYS:
        ok_p, reason_p = _check_cmj_protocol_compat(past_row, target_row, strict_protocol=strict_protocol)
        if not ok_p:
            return False, reason_p
        p_cal = str(past_row.get("cmj_asym_caliber") or "gross_impulse").strip().lower()
        t_cal = str(target_row.get("cmj_asym_caliber") or "gross_impulse").strip().lower()
        if p_cal != t_cal:
            return False, "ASYM_CALIBER_MISMATCH"
        return True, None

    if metric_key in ("imtp_rel", "dsi"):
        if bool(past_row.get("imtp_is_proxy")) != bool(target_row.get("imtp_is_proxy")):
            return False, "IMTP_PROXY_VS_MEASURED_MISMATCH"
        return True, None

    # Barbell strength (sq_rel, dl_rel, pc_rel), DJ30/DJ45 (box height & FT/JH already distinct keys),
    # 30cm TTS, 10-hop SDI, single-leg jump/rebound, and body mass are independent of CMJ height method.
    return True, None


def filter_metric_history(
    metric_key: str,
    history_rows: list[dict[str, Any]],
    target_row: dict[str, Any],
) -> dict[str, Any]:
    comparable: list[dict[str, Any]] = []
    reasons: dict[str, int] = {}
    for row in history_rows:
        ok, reason = is_metric_history_comparable(metric_key, row, target_row)
        if ok:
            comparable.append(row)
        else:
            key = reason or "NOT_COMPARABLE"
            reasons[key] = reasons.get(key, 0) + 1
    return {
        "metric_key": metric_key,
        "comparable": comparable,
        "excluded_count": sum(reasons.values()),
        "exclusion_reasons": reasons,
    }


def describe_sampling_strategies() -> dict[str, str]:
    return {
        "previous_session": "按指标逐项回溯最近一场满足该指标可比条件（动作/方法/口径一致）的历史场次，同日早晚多场也可比较。",
        "previous_comparable_day": "风险雷达滚动中位数：仅取早于当场测试日的最近 4–6 个不同测试日同协议有效场次，排除体重漂移。",
        "personal_best": "同指标同协议历史全部合格场次中的个人最佳记录（优先排除质控波动标记）。",
        "marked_baseline": "教练显式标记为赛季基线（baseline_session=true）的同协议场次，新基线重置监测序列。",
        "team_reference": "同一机构、同一选定队伍、截至目标场次时间截断的正式生产记录（排除本人、演示样本及未确认旧数据，每人取最近一场）。",
    }


def _norm_time_sort_key(raw_time: Any) -> str:
    s = str(raw_time or "").strip()
    return s if s else "00:00:00"


def session_precedes_or_equals_cutoff(
    cand_date: str,
    cand_time: str,
    cand_sid: int | None,
    cutoff_date: str,
    cutoff_time: str,
    cutoff_sid: int | None,
) -> bool:
    if cand_date < cutoff_date:
        return True
    if cand_date > cutoff_date:
        return False
    ct = _norm_time_sort_key(cand_time)
    kt = _norm_time_sort_key(cutoff_time)
    if cutoff_time:
        if ct < kt:
            return True
        if ct > kt:
            return False
    elif cand_time and cutoff_sid is not None and cand_sid is not None:
        return cand_sid <= cutoff_sid
    if cutoff_sid is not None and cand_sid is not None:
        return cand_sid <= cutoff_sid
    return True

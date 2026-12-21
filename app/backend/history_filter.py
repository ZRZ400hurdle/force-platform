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


def is_metric_history_comparable(
    metric_key: str,
    past_row: dict[str, Any],
    target_row: dict[str, Any],
) -> tuple[bool, str | None]:
    """
    Determine whether `past_row` is comparable to `target_row` for `metric_key`.
    Strength, DJ, TTS, and single-leg metrics are NEVER discarded merely because
    CMJ height method changed between sessions.
    """
    p_proto = str(past_row.get("cmj_protocol") or "akimbo").strip().lower()
    t_proto = str(target_row.get("cmj_protocol") or "akimbo").strip().lower()
    p_cmj_m = str(past_row.get("cmj_height_method") or "unspecified").strip().lower()
    t_cmj_m = str(target_row.get("cmj_height_method") or "unspecified").strip().lower()

    if metric_key in CMJ_HEIGHT_DEPENDENT_KEYS:
        if p_proto != t_proto:
            return False, "CMJ_PROTOCOL_MISMATCH"
        if p_cmj_m != t_cmj_m:
            return False, "CMJ_HEIGHT_METHOD_MISMATCH"
        return True, None

    if metric_key == "eur":
        if p_proto != t_proto:
            return False, "CMJ_PROTOCOL_MISMATCH"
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
        if p_proto != t_proto:
            return False, "CMJ_PROTOCOL_MISMATCH"
        return True, None

    if metric_key in CMJ_ASYM_KEYS:
        if p_proto != t_proto:
            return False, "CMJ_PROTOCOL_MISMATCH"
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

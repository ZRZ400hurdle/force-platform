"""
Retest Reliability, Personal Change Uncertainty & Exploratory Model Governance (V09).

Separates three distinct sources of variation under identical protocols:
  1. Within-session trial variance (SD / CV across valid repetitions in the same session)
  2. Cross-day retest error (TE/SEM, MDC95 = 1.96 * sqrt(2) * SEM, CV%, log-ratio%, 95% CI)
  3. Longitudinal trend (observed delta, date span, sample size n, baseline caliber)

When comparable sample size n is too small or empirical retest error for the
device/protocol is unknown, personal changes are explicitly marked "变化待复核"
rather than statistically confirmed progress or fatigue.

Also provides a single governance metadata factory for all exploratory models
(Mahalanobis, Bayesian drop score, MF-DXA, VBT/Banister ODE).
"""

from __future__ import annotations

import math
from typing import Any

SQRT_2 = math.sqrt(2.0)
Z_95 = 1.96

PROHIBITED_UNVALIDATED_CLAIMS: tuple[str, ...] = (
    "no_load_guarantee",
    "no_injury_prediction",
    "no_rtp_clearance",
)


def summarize_within_session_trials(values: list[float | None]) -> dict[str, Any]:
    """Computes within-session repetition variability (distinct from cross-day retest error)."""
    clean = [float(v) for v in (values or []) if v is not None and math.isfinite(float(v))]
    n = len(clean)
    if n == 0:
        return {"n_trials": 0, "mean": None, "sd": None, "cv_pct": None, "range": None, "status": "unmeasured"}
    mean_v = sum(clean) / n
    if n == 1:
        return {
            "n_trials": 1,
            "mean": round(mean_v, 4),
            "sd": None,
            "cv_pct": None,
            "range": 0.0,
            "status": "single_trial_no_within_variance",
        }
    var = sum((x - mean_v) ** 2 for x in clean) / (n - 1)
    sd = math.sqrt(max(0.0, var))
    cv_pct = (sd / abs(mean_v) * 100.0) if abs(mean_v) > 1e-9 else None
    return {
        "n_trials": n,
        "mean": round(mean_v, 4),
        "sd": round(sd, 4),
        "cv_pct": round(cv_pct, 2) if cv_pct is not None else None,
        "range": round(max(clean) - min(clean), 4),
        "status": "measured",
    }


def compute_cross_day_retest_error(
    retest_pairs: list[tuple[float, float]] | None = None,
    *,
    positive_metric: bool = True,
) -> dict[str, Any]:
    """
    Estimates cross-day Typical Error (TE / SEM), MDC95 = 1.96 * sqrt(2) * SEM,
    CV%, log-ratio typical error%, and 95% confidence bounds from balanced paired
    same-device same-protocol test-retest sessions.
    """
    pairs = [
        (float(a), float(b))
        for a, b in (retest_pairs or [])
        if math.isfinite(float(a)) and math.isfinite(float(b))
    ]
    n_pairs = len(pairs)
    if n_pairs < 3:
        return {
            "available": False,
            "n_pairs": n_pairs,
            "error_source": "unknown_pending_retest_study",
            "te_sem": None,
            "mdc95": None,
            "cv_pct": None,
            "log_te_pct": None,
            "mean_bias": None,
            "bias_ci_95": None,
            "icc_2_1_approx": None,
            "note": "同设备同协议跨日重测样本不足（需 >=3 对平衡复测），重测误差未知，变化结论标记为“变化待复核”。",
        }
    diffs = [b - a for a, b in pairs]
    mean_bias = sum(diffs) / n_pairs
    var_diff = sum((d - mean_bias) ** 2 for d in diffs) / (n_pairs - 1)
    sd_diff = math.sqrt(max(0.0, var_diff))
    te_sem = sd_diff / SQRT_2
    mdc95 = Z_95 * SQRT_2 * te_sem
    se_bias = sd_diff / math.sqrt(n_pairs)
    bias_ci = [round(mean_bias - Z_95 * se_bias, 4), round(mean_bias + Z_95 * se_bias, 4)]

    grand_mean = sum(a + b for a, b in pairs) / (2.0 * n_pairs)
    cv_pct = (te_sem / abs(grand_mean) * 100.0) if (positive_metric and abs(grand_mean) > 1e-9) else None

    log_te_pct = None
    if positive_metric and all(a > 0.0 and b > 0.0 for a, b in pairs):
        log_diffs = [math.log(b) - math.log(a) for a, b in pairs]
        m_ld = sum(log_diffs) / n_pairs
        sd_ld = math.sqrt(max(0.0, sum((d - m_ld) ** 2 for d in log_diffs) / (n_pairs - 1)))
        log_te_pct = round((math.exp(sd_ld / SQRT_2) - 1.0) * 100.0, 2)

    # Two-way random absolute agreement ICC(2,1) from balanced test-retest pairs
    row_means = [(a + b) / 2.0 for a, b in pairs]
    col_means = [sum(a for a, _ in pairs) / n_pairs, sum(b for _, b in pairs) / n_pairs]
    ss_rows = 2.0 * sum((rm - grand_mean) ** 2 for rm in row_means)
    ss_cols = n_pairs * sum((cm - grand_mean) ** 2 for cm in col_means)
    ss_tot = sum((a - grand_mean) ** 2 + (b - grand_mean) ** 2 for a, b in pairs)
    ss_err = max(0.0, ss_tot - ss_rows - ss_cols)
    ms_r = ss_rows / max(1, n_pairs - 1)
    ms_c = ss_cols
    ms_e = ss_err / max(1, n_pairs - 1)
    denom = ms_r + ms_e + 2.0 * (ms_c - ms_e) / n_pairs
    icc = round((ms_r - ms_e) / denom, 4) if denom > 1e-12 else None

    return {
        "available": True,
        "n_pairs": n_pairs,
        "error_source": "empirical_retest_pairs",
        "te_sem": round(te_sem, 4),
        "mdc95": round(mdc95, 4),
        "cv_pct": round(cv_pct, 2) if cv_pct is not None else None,
        "log_te_pct": log_te_pct,
        "mean_bias": round(mean_bias, 4),
        "bias_ci_95": bias_ci,
        "icc_2_1_approx": icc,
        "note": f"基于 {n_pairs} 对同协议重测估计 TE/SEM 与 MDC95（独立等误差假设: 1.96 × √2 × SEM）。",
    }


def evaluate_personal_change_with_uncertainty(
    *,
    current_value: float | None,
    reference_value: float | None,
    comparable_values: list[float] | None = None,
    date_span_days: int | None = None,
    baseline_caliber: str = "same_protocol_previous",
    positive_metric: bool = True,
    known_retest_sem: float | None = None,
    sem_source: str = "unknown_pending_retest_study",
    within_session_trials: list[float | None] | None = None,
) -> dict[str, Any]:
    """
    Evaluates personal change separating within-session variance, cross-day retest error
    (SEM / MDC95), and longitudinal trend. Returns "变化待复核" when n < 3 or retest error
    is uncalibrated/unknown.
    """
    within = summarize_within_session_trials(within_session_trials or [])
    comp = [float(x) for x in (comparable_values or []) if x is not None and math.isfinite(float(x))]
    n_comp = len(comp)

    if current_value is None or reference_value is None or not (math.isfinite(float(current_value)) and math.isfinite(float(reference_value))):
        return {
            "n_comparable": n_comp,
            "date_span_days": date_span_days,
            "baseline_caliber": baseline_caliber,
            "delta": None,
            "pct_change": None,
            "log_ratio_pct": None,
            "cv_pct": None,
            "te_sem": known_retest_sem,
            "sem_source": sem_source,
            "mdc95": round(Z_95 * SQRT_2 * known_retest_sem, 4) if (known_retest_sem is not None and known_retest_sem > 0) else None,
            "delta_ci_95": None,
            "within_session": within,
            "change_status": "insufficient_data",
            "change_label": "变化待复核",
            "note": "缺少可比基线或当前实测值，暂不判定真实变化。",
        }

    cur = float(current_value)
    ref = float(reference_value)
    delta = cur - ref
    pct_change = (delta / abs(ref) * 100.0) if abs(ref) > 1e-9 else None
    log_ratio_pct = None
    if positive_metric and cur > 0.0 and ref > 0.0:
        log_ratio_pct = round((math.exp(math.log(cur / ref)) - 1.0) * 100.0, 2)

    # Longitudinal dispersion across comparable sessions (explicitly NOT equated to pure retest error!)
    longitudinal_sd = None
    longitudinal_cv_pct = None
    if n_comp >= 2:
        m_c = sum(comp) / n_comp
        longitudinal_sd = math.sqrt(max(0.0, sum((x - m_c) ** 2 for x in comp) / (n_comp - 1)))
        if positive_metric and abs(m_c) > 1e-9:
            longitudinal_cv_pct = round(longitudinal_sd / abs(m_c) * 100.0, 2)

    has_calibrated_sem = (
        known_retest_sem is not None
        and math.isfinite(float(known_retest_sem))
        and float(known_retest_sem) > 0.0
        and sem_source == "empirical_retest_pairs"
    )
    mdc95 = round(Z_95 * SQRT_2 * float(known_retest_sem), 4) if (known_retest_sem is not None and float(known_retest_sem) > 0) else None
    delta_ci_95 = (
        [round(delta - mdc95, 4), round(delta + mdc95, 4)]
        if mdc95 is not None
        else None
    )

    if n_comp < 3 or not has_calibrated_sem:
        status = "pending_review"
        label = "变化待复核"
        reason = (
            "可比场次少于 3 场且缺少本设备跨日重测误差校准"
            if (n_comp < 3 and not has_calibrated_sem)
            else ("可比场次少于 3 场，历史离散会混入短期波动" if n_comp < 3 else "缺少本设备同协议跨日重测 SEM 校准，暂以“变化待复核”提示")
        )
    elif mdc95 is not None and abs(delta) >= mdc95:
        status = "exceeds_mdc95"
        label = "超出 MDC95 误差带（建议结合训练与动作复核）"
        reason = f"|Δ|={abs(delta):.3g} ≥ MDC95={mdc95:.3g}（基于校准重测 SEM）"
    else:
        status = "within_retest_error_band"
        label = "位于重测误差带内（可能为测量波动）"
        reason = f"|Δ|={abs(delta):.3g} < MDC95={mdc95:.3g}"

    return {
        "n_comparable": n_comp,
        "date_span_days": date_span_days,
        "baseline_caliber": baseline_caliber,
        "delta": round(delta, 4),
        "pct_change": round(pct_change, 2) if pct_change is not None else None,
        "log_ratio_pct": log_ratio_pct,
        "longitudinal_sd": round(longitudinal_sd, 4) if longitudinal_sd is not None else None,
        "cv_pct": longitudinal_cv_pct,
        "te_sem": round(float(known_retest_sem), 4) if known_retest_sem is not None else None,
        "sem_source": sem_source,
        "mdc95": mdc95,
        "delta_ci_95": delta_ci_95,
        "within_session": within,
        "change_status": status,
        "change_label": label,
        "note": reason,
    }


def build_model_governance(
    *,
    model_id: str,
    model_name_zh: str,
    assumptions: list[str],
    parameter_source: str,
    sample_n: int | None,
    validation_status: str = "unvalidated_exploratory",
    intended_use: str = "research_and_onsite_review_only",
    coach_notice: str | None = None,
) -> dict[str, Any]:
    """Standardized V09 governance block embedded in Mahalanobis, Bayesian, MF-DXA, and Banister ODE outputs."""
    return {
        "model_id": model_id,
        "model_name_zh": model_name_zh,
        "assumptions": list(assumptions),
        "parameter_source": parameter_source,
        "sample_n": sample_n,
        "validation_status": validation_status,
        "validation_status_label": (
            "未经外部临床/队伍效度验证（仅研究与现场复核参考）"
            if validation_status == "unvalidated_exploratory"
            else validation_status
        ),
        "intended_use": intended_use,
        "prohibited_claims": list(PROHIBITED_UNVALIDATED_CLAIMS),
        "drives_load_guarantee": False,
        "drives_injury_prediction": False,
        "drives_rtp_clearance": False,
        "coach_notice": coach_notice or "该模型输出未经外部效度验证，仅供研究观察与现场复核参考，不提供负荷保证、伤病预测或复出许可。",
    }

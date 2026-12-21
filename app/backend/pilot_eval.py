"""
Optional local pilot-evaluation export (P2-13).

Purpose: give a paying pilot a *checkable* dataset instead of claims. Everything here is
local — nothing is uploaded — and the export is de-identified:

* athletes / sessions are replaced by HMAC-SHA256 pseudonyms derived from a local salt;
* no names, jersey numbers, contact details, raw payloads or waveforms are exported;
* free-text reasons are scrubbed of the athlete's own name / id / jersey and of
  phone-number or e-mail patterns.

Metric definitions (all denominators are reported next to every rate):

* system alert          = the session's review checklist contains ≥1 high/medium item
* reference standard    = adjudicator decision, else the agreeing decision of two
                          independent coaches; disagreements without adjudication stay
                          "unresolved" and are counted as missing
* false positive        = alerted, reference says no review was needed
* missed (false neg.)   = NOT alerted, reference says review was needed — only estimable
                          when un-alerted sessions were reviewed (full sample or spot check);
                          otherwise reported as ``None`` with status ``not_estimable``
* adoption rate         = accepted / actionable prescription suggestions (coach behaviour)
* correctness (PPV)     = confirmed alerts / alerts with a reference (system accuracy)

Adoption and correctness are deliberately separate numbers. A "30 % shorter review time"
is only an optional pilot target; this module never marks it as achieved, and pilots of
roughly 20–30 athletes × two rounds are labelled feasibility evidence only.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import re
import secrets
from datetime import date, datetime
from typing import Any

PILOT_EXPORT_VERSION = "2026.12.21-p2.13"
ALERT_PRIORITIES = ("high", "medium")

_PHONE_RE = re.compile(r"(?<!\d)1\d{10}(?!\d)|(?<!\d)\d{3,4}-\d{7,8}(?!\d)")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def pseudonym(salt: str, value: Any, prefix: str) -> str:
    digest = hmac.new(str(salt).encode("utf-8"), str(value).encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{prefix}_{digest[:12]}"


def scrub_text(text: Any, identifiers: list[str]) -> str:
    s = str(text or "")
    for ident in sorted({str(i) for i in identifiers if i and len(str(i)) >= 2}, key=len, reverse=True):
        s = s.replace(ident, "[队员]")
    s = _EMAIL_RE.sub("[联系方式]", s)
    s = _PHONE_RE.sub("[联系方式]", s)
    return s


def _minutes(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    try:
        a = datetime.fromisoformat(start)
        b = datetime.fromisoformat(end)
    except ValueError:
        return None
    if (a.tzinfo is None) != (b.tzinfo is None):
        return None
    m = (b - a).total_seconds() / 60.0
    return m if m >= 0 else None


def _rate(num: int | float, den: int | float) -> dict[str, Any]:
    if not den:
        return {"value_pct": None, "numerator": num, "denominator": den, "display": "暂无数据"}
    v = 100.0 * num / den
    return {"value_pct": round(v, 2), "numerator": num, "denominator": den, "display": f"{v:.1f}%"}


def _reference(records: list[dict[str, Any]]) -> tuple[bool | None, str]:
    adj = [r for r in records if r["reviewer_role"] == "adjudicator" and r["needs_review"] is not None]
    if adj:
        return adj[-1]["needs_review"], "adjudicated"
    a = [r for r in records if r["reviewer_role"] == "coach_a" and r["needs_review"] is not None]
    b = [r for r in records if r["reviewer_role"] == "coach_b" and r["needs_review"] is not None]
    if a and b:
        if a[-1]["needs_review"] == b[-1]["needs_review"]:
            return a[-1]["needs_review"], "two_coach_agreement"
        return None, "unresolved_disagreement"
    if a or b:
        return None, "single_reviewer_only"
    return None, "no_independent_review"


def build_pilot_export(
    sessions: list[dict[str, Any]],
    records: list[dict[str, Any]],
    *,
    pilot_id: str,
    salt: str | None = None,
) -> dict[str, Any]:
    """
    ``sessions``: one dict per (athlete, session) with keys
        athlete_id, athlete_name, jersey, team, session_id, test_date, rule_version,
        review_items (checklist items), decision_counts {pending, accepted, rejected, actionable},
        decision_reasons [str], retests [{item_key, linked_trial_index}]
    ``records``: rows from ``WorkbenchDB.list_pilot_review_records``.
    """
    salt_given = bool(salt)
    eff_salt = str(salt) if salt_given else secrets.token_hex(16)
    if salt_given and len(eff_salt) < 8:
        raise ValueError("试点导出盐值 salt 至少 8 位。")
    by_sess: dict[int, list[dict[str, Any]]] = {}
    for r in records:
        by_sess.setdefault(int(r["session_id"]), []).append(r)

    dates = []
    for s in sessions:
        try:
            dates.append(date.fromisoformat(str(s["test_date"])[:10]))
        except ValueError:
            pass
    day0 = min(dates) if dates else None

    rows: list[dict[str, Any]] = []
    for s in sorted(sessions, key=lambda x: (str(x["test_date"]), int(x["session_id"]))):
        sid = int(s["session_id"])
        recs = by_sess.get(sid, [])
        idents = [s.get("athlete_id"), s.get("athlete_name"), s.get("jersey"), s.get("team")]
        items = s.get("review_items") or []
        alert_items = [it for it in items if it.get("review_priority") in ALERT_PRIORITIES]
        info_items = [it for it in items if it.get("review_priority") not in ALERT_PRIORITIES]
        ref, ref_src = _reference(recs)
        arms = sorted({r["arm"] for r in recs})
        frames = sorted({r["sample_frame"] for r in recs})
        per_role = []
        coach_minutes = []
        for r in recs:
            m = _minutes(r.get("review_started_at"), r.get("review_ended_at"))
            if r["reviewer_role"] in ("coach_a", "coach_b") and m is not None:
                coach_minutes.append(m)
            per_role.append({
                "reviewer_role": r["reviewer_role"],
                "arm": r["arm"],
                "sample_frame": r["sample_frame"],
                "review_minutes": None if m is None else round(m, 3),
                "needs_review": r["needs_review"],
                "conclusion_code": r.get("conclusion_code") or "",
                "reason_codes": r.get("reason_codes") or [],
                "retest_performed": bool(r.get("retest_performed")),
                "retest_linked_trial_index": r.get("retest_linked_trial_index"),
            })
        try:
            rel_day = (date.fromisoformat(str(s["test_date"])[:10]) - day0).days if day0 else None
        except ValueError:
            rel_day = None
        dc = s.get("decision_counts") or {}
        rows.append({
            "pseudo_athlete": pseudonym(eff_salt, s["athlete_id"], "ath"),
            "pseudo_session": pseudonym(eff_salt, f"{s['athlete_id']}:{sid}", "ses"),
            "relative_day": rel_day,
            "rule_version": s.get("rule_version") or "",
            "arm": arms[0] if len(arms) == 1 else ("mixed" if arms else None),
            "sample_frames": frames,
            "system_alert": bool(alert_items),
            "system_alert_items": len(alert_items),
            "info_items": len(info_items),
            "alert_reason_codes": sorted({
                rc.get("code") for it in alert_items for rc in (it.get("why_review") or {}).get("reasons", []) if rc.get("code")
            }),
            "alert_trials": sorted({
                f"{it['target']['movement']}#{t}" for it in alert_items for t in (it.get("target") or {}).get("trial_indices", [])
            }),
            "coach_decisions": {
                "pending": int(dc.get("pending", 0)),
                "accepted": int(dc.get("accepted", 0)),
                "rejected": int(dc.get("rejected", 0)),
                "modified": int(dc.get("modified", 0)),
                "actionable": int(dc.get("actionable", 0)),
            },
            "modification_reasons": [scrub_text(x, idents) for x in (s.get("decision_reasons") or []) if str(x).strip()],
            "onsite_retests": len(s.get("retests") or []),
            "independent_reviews": per_role,
            "reference_needs_review": ref,
            "reference_source": ref_src,
            "mean_coach_review_minutes": round(sum(coach_minutes) / len(coach_minutes), 3) if coach_minutes else None,
        })

    summary = summarize_pilot(rows)
    return {
        "pilot_id": pilot_id,
        "export_version": PILOT_EXPORT_VERSION,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "local_only": True,
        "uploaded": False,
        "deidentification": {
            "method": "HMAC-SHA256 假名 + 相对日序号；不含姓名、号码、联系方式、原始负载与完整波形",
            "salt_supplied": salt_given,
            "linkable_across_exports": salt_given,
            "note": "未提供 salt 时每次导出随机生成且不返回，假名不能跨导出关联。",
        },
        "rows": rows,
        "summary": summary,
        "protocol": PILOT_PROTOCOL,
        "status": {
            "code_regression": "covered_by_unit_tests",
            "real_device_consistency": "not_verified",
            "scientific_predictive_validity": "not_verified",
        },
    }


def _kappa(pairs: list[tuple[bool, bool]]) -> float | None:
    n = len(pairs)
    if n == 0:
        return None
    po = sum(1 for a, b in pairs if a == b) / n
    pa = sum(1 for a, _ in pairs if a) / n
    pb = sum(1 for _, b in pairs if b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    if math.isclose(pe, 1.0):
        return None
    return round((po - pe) / (1 - pe), 4)


def _arm_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    athletes = {r["pseudo_athlete"] for r in rows}
    timed = [r for r in rows if r["mean_coach_review_minutes"] is not None]
    timed_athletes = {r["pseudo_athlete"] for r in timed}
    total_min = sum(r["mean_coach_review_minutes"] for r in timed)
    alerted = [r for r in rows if r["system_alert"]]
    unalerted = [r for r in rows if not r["system_alert"]]
    with_ref = [r for r in rows if r["reference_needs_review"] is not None]
    tp = sum(1 for r in with_ref if r["system_alert"] and r["reference_needs_review"])
    fp = sum(1 for r in with_ref if r["system_alert"] and not r["reference_needs_review"])
    unalerted_reviewed = [
        r for r in unalerted
        if r["reference_needs_review"] is not None
        and any(f in ("full_sample", "spot_check_unalerted") for f in r["sample_frames"])
    ]
    fn_obs = sum(1 for r in unalerted_reviewed if r["reference_needs_review"])
    if not unalerted:
        missed_status, missed = "complete_no_unalerted_sessions", 0
    elif not unalerted_reviewed:
        missed_status, missed = "not_estimable", None
    elif len(unalerted_reviewed) == len(unalerted):
        missed_status, missed = "complete", fn_obs
    else:
        missed_status, missed = "spot_check_sample_only", fn_obs
    dec = {k: sum(r["coach_decisions"][k] for r in rows) for k in ("pending", "accepted", "rejected", "modified", "actionable")}
    pairs = []
    for r in rows:
        a = [x for x in r["independent_reviews"] if x["reviewer_role"] == "coach_a" and x["needs_review"] is not None]
        b = [x for x in r["independent_reviews"] if x["reviewer_role"] == "coach_b" and x["needs_review"] is not None]
        if a and b:
            pairs.append((a[-1]["needs_review"], b[-1]["needs_review"]))
    n_ath = len(athletes)
    return {
        "athletes": n_ath,
        "sessions": len(rows),
        "review_time": {
            "sessions_with_timing": len(timed),
            "total_minutes": round(total_min, 3),
            "minutes_per_20_athletes": round(total_min / len(timed_athletes) * 20, 3) if timed_athletes else None,
            "denominator_athletes": len(timed_athletes),
        },
        "alerts": {
            "alerted_sessions": len(alerted),
            "alert_items_total": sum(r["system_alert_items"] for r in rows),
            "alerts_per_20_athletes": round(len(alerted) / n_ath * 20, 3) if n_ath else None,
            "denominator_athletes": n_ath,
        },
        "confusion": {
            "true_positive": tp,
            "false_positive": fp,
            "missed": missed,
            "missed_status": missed_status,
            "unalerted_sessions": len(unalerted),
            "unalerted_reviewed": len(unalerted_reviewed),
            "sessions_with_reference": len(with_ref),
        },
        "correctness_ppv": _rate(tp, tp + fp),
        "judgment_accuracy": {
            **_rate(tp + sum(1 for r in with_ref if not r["system_alert"] and not r["reference_needs_review"]), len(with_ref)),
            "note": "（真阳性 + 真阴性）/ 有独立参考结论的场次；未复核未报警样本时分母只含报警场次，需结合 missed_status 解读。",
        },
        "sensitivity": _rate(tp, tp + missed) if missed_status in ("complete", "complete_no_unalerted_sessions") else
        {"value_pct": None, "numerator": None, "denominator": None, "display": "不可估计（未完整复核未报警样本）"},
        "adoption": {
            "counts": dec,
            "adoption_rate": _rate(dec["accepted"], dec["actionable"]),
            "handled_rate": _rate(dec["accepted"] + dec["rejected"] + dec["modified"], dec["actionable"]),
            "note": "采纳率反映教练行为，与系统判断正确率分开统计。",
        },
        "inter_rater": {
            "paired_sessions": len(pairs),
            "raw_agreement": _rate(sum(1 for a, b in pairs if a == b), len(pairs)),
            "cohen_kappa": _kappa(pairs),
        },
        "missing": {
            "sessions_missing_timing": len(rows) - len(timed),
            "sessions_missing_reference": len(rows) - len(with_ref),
            "unresolved_disagreements": sum(1 for r in rows if r["reference_source"] == "unresolved_disagreement"),
            "single_reviewer_only": sum(1 for r in rows if r["reference_source"] == "single_reviewer_only"),
        },
        "retests": sum(r["onsite_retests"] for r in rows)
        + sum(1 for r in rows for x in r["independent_reviews"] if x["retest_performed"]),
    }


def summarize_pilot(rows: list[dict[str, Any]]) -> dict[str, Any]:
    arms = {
        arm: _arm_summary([r for r in rows if r["arm"] == arm])
        for arm in ("baseline_workflow", "assisted_workflow")
    }
    overall = _arm_summary(rows)
    b = arms["baseline_workflow"]["review_time"]["minutes_per_20_athletes"]
    a = arms["assisted_workflow"]["review_time"]["minutes_per_20_athletes"]
    change = round((a - b) / b * 100.0, 2) if (a is not None and b) else None
    n_ath = overall["athletes"]
    return {
        "overall": overall,
        "by_arm": arms,
        "review_time_comparison": {
            "baseline_minutes_per_20": b,
            "assisted_minutes_per_20": a,
            "observed_change_pct": change,
            "optional_target": {
                "description": "复核时间下降 30%（可选试点目标）",
                "is_claim": False,
                "status": "observational_only_not_a_result",
                "note": "观察到的变化仅用于可行性评估，不能写成已达成的效果，也不是单元测试通过条件。",
            },
        },
        "evidence_level": {
            "level": "feasibility_only",
            "athletes": n_ath,
            "note": "约 20–30 名队员、两轮测试只用于可行性评估；不构成科学有效性或效果结论。",
        },
    }


PILOT_PROTOCOL = {
    "independent_review": "两位教练（coach_a / coach_b）先各自独立复核同一批场次，互不查看对方结论；分歧由第三人（adjudicator）裁决。",
    "arms": "按组交替使用原流程（baseline_workflow）与辅助流程（assisted_workflow），每组在两轮之间互换，记录每个场次所属流程。",
    "missed_estimation": "必须对全部样本（full_sample）或抽查未报警样本（spot_check_unalerted）做独立复核，否则漏报数标记为不可估计。",
    "timing": "每位复核人记录 review_started_at / review_ended_at；缺失计入 missing，不插补。",
    "sample_size": "记录参与场次、队员数和轮次；20–30 人 × 两轮仅为可行性规模。",
    "privacy": "导出不自动上传，不含姓名、联系方式或完整波形；仅本机保存。",
}

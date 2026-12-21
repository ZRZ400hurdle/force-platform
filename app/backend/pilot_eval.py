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

PILOT_EXPORT_VERSION = "2026.12.21-v03-v13"
ALERT_PRIORITIES = ("high", "medium")

_PHONE_RE = re.compile(r"(?<!\d)1\d{10}(?!\d)|(?<!\d)\d{3,4}-\d{7,8}(?!\d)")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

# Audited closed allowlists (V03): external pilot exports ONLY emit codes in these tables.
VALID_CONCLUSION_CODES: dict[str, str] = {
    "": "未填写",
    "CONFIRM_QC_ISSUE": "确认质控异常",
    "CONFIRM_RETEST_NEEDED": "确认需要现场复测",
    "CONFIRM_TRAINING_CHANGE": "确认存在训练/负荷观察变化",
    "FALSE_ALARM_NO_ACTION": "误报/无需额外干预",
    "PROTOCOL_MISMATCH_EXCLUDED": "协议不一致暂不比较",
    "UNABLE_TO_DETERMINE": "信息不足无法判断",
    "DATA_VERIFIED_OK": "数据核验正常",
}

VALID_REASON_CODES: dict[str, str] = {
    "METHOD_CHECK": "测高/计算口径核查",
    "PROTOCOL_MISMATCH": "动作协议不一致",
    "QUIET_STANDING_ISSUE": "静立称重不稳定",
    "SJ_PREDIP_SUSPECTED": "静蹲跳疑似预下沉",
    "ASYMMETRY_CHECK": "双侧差异复核",
    "LANDING_TTS_CHECK": "落地稳定时间复核",
    "FORCE_CALIBER_CHECK": "净力/总力口径核查",
    "WAVEFORM_QC_FAIL": "波形质量未通过",
    "TRIAL_SELECTION_CHECK": "多试次选取复核",
    "MISSING_BASELINE": "缺少可比基线",
    "ATHLETE_FATIGUE_REPORTED": "队员主观状态报告",
    "SCHEDULE_OR_COMPETITION": "赛程/课表调整",
    "EQUIPMENT_OR_ZEROING": "设备归零/传感器核查",
    "FALSE_POSITIVE_SYSTEM": "系统提示误报",
    "MISSED_BY_SYSTEM": "系统未报警但人工检出",
    "OTHER_DOCUMENTED_LOCALLY": "其他原因（详情仅留存本地受限库）",
}

VALID_MODIFICATION_REASON_CODES: dict[str, str] = {
    "SCHEDULE_CONFLICT": "赛程或训练安排调整",
    "COMPETITION_TAPER": "赛前减量",
    "FATIGUE_OR_SORENESS": "主观疲劳或酸痛观察",
    "DATA_QC_PENDING": "待数据质控复核",
    "COACH_PLAN_PRIORITY": "教练优先其他专项内容",
    "MEDICAL_OR_RTP_HOLD": "医疗或复出团队把关",
    "LOCAL_FREE_TEXT_REDACTED": "本地备注已隐去（仅存本地受限库）",
}

_FRAME_PRIORITY = {"alerted": 1, "spot_check_unalerted": 2, "full_sample": 3}


def parse_strict_bool(
    value: Any,
    field: str,
    *,
    allow_none: bool = False,
    default_if_missing: bool | None = False,
) -> bool | None:
    """Strictly parses boolean values so strings like 'false' NEVER coerce via bool('false') == True."""
    if value is None:
        return None if allow_none else default_if_missing
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        s = value.strip().lower()
        if s == "":
            return None if allow_none else default_if_missing
        if s in ("true", "1", "yes"):
            return True
        if s in ("false", "0", "no"):
            return False
    raise ValueError(f"{field} 须为布尔值 true / false，收到无法解析的值：{value!r}。")


def validate_conclusion_code(code: Any) -> str:
    s = str(code or "").strip().upper()
    if len(s) > 64:
        raise ValueError("conclusion_code 长度不能超过 64 个字符。")
    if s not in VALID_CONCLUSION_CODES:
        allowed = ", ".join(k for k in VALID_CONCLUSION_CODES if k)
        raise ValueError(f"conclusion_code {code!r} 不在审核枚举白名单内（允许：{allowed}）。")
    return s


def validate_reason_codes(codes: Any) -> list[str]:
    if codes in (None, ""):
        return []
    if isinstance(codes, str):
        raw_list = [c.strip() for c in codes.split(",") if c.strip()]
    elif isinstance(codes, (list, tuple, set)):
        raw_list = [str(c or "").strip() for c in codes if str(c or "").strip()]
    else:
        raise ValueError("reason_codes 须为字符串数组或逗号分隔枚举代码。")
    if len(raw_list) > 12:
        raise ValueError("reason_codes 数量不能超过 12 项。")
    cleaned: list[str] = []
    for item in raw_list:
        up = item.upper()
        if up not in VALID_REASON_CODES:
            allowed = ", ".join(sorted(VALID_REASON_CODES))
            raise ValueError(f"reason_codes 包含未审核代码 {item!r}（严禁写入自由文本/联系方式；允许：{allowed}）。")
        if up not in cleaned:
            cleaned.append(up)
    return sorted(cleaned)


def sanitize_conclusion_code_for_export(code: Any) -> tuple[str, bool]:
    s = str(code or "").strip().upper()
    if s in VALID_CONCLUSION_CODES:
        return s, False
    return "UNAPPROVED_CODE_REDACTED", True


def sanitize_reason_codes_for_export(codes: Any) -> tuple[list[str], int]:
    if not codes:
        return [], 0
    items = codes.split(",") if isinstance(codes, str) else list(codes)
    out: list[str] = []
    redacted = 0
    for c in items:
        up = str(c or "").strip().upper()
        if not up:
            continue
        if up in VALID_REASON_CODES:
            if up not in out:
                out.append(up)
        else:
            redacted += 1
            if "OTHER_DOCUMENTED_LOCALLY" not in out:
                out.append("OTHER_DOCUMENTED_LOCALLY")
    return sorted(out), redacted


def map_modification_reason_to_code(raw_reason: Any) -> str:
    """Maps any local override note strictly to an audited enum code; raw free text NEVER exits locally."""
    s = str(raw_reason or "").strip().upper()
    if s in VALID_MODIFICATION_REASON_CODES:
        return s
    return "LOCAL_FREE_TEXT_REDACTED"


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


def _collapse_role_records(recs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """
    Collapses repeated submissions per reviewer_role so re-reviews NEVER double-count
    timing or retests while preserving submission counts and latest adjudicated verdicts.
    Returns (collapsed_role_entries, redacted_unapproved_code_count).
    """
    by_role: dict[str, list[dict[str, Any]]] = {}
    for r in recs:
        by_role.setdefault(str(r["reviewer_role"]), []).append(r)

    collapsed: list[dict[str, Any]] = []
    redacted_codes = 0
    for role in ("coach_a", "coach_b", "adjudicator"):
        group = by_role.get(role)
        if not group:
            continue
        # Latest non-None verdict; latest arm; highest-coverage sample_frame; first valid timing (no double-counting!)
        latest_verdict = None
        for r in group:
            if r.get("needs_review") is not None:
                latest_verdict = bool(r["needs_review"])
        best_frame = max(
            (str(r.get("sample_frame") or "alerted") for r in group),
            key=lambda f: _FRAME_PRIORITY.get(f, 0),
        )
        arm_vals = sorted({str(r.get("arm") or "") for r in group if r.get("arm")})
        eff_arm = arm_vals[0] if len(arm_vals) == 1 else "mixed"
        # Use first valid recorded review timing (initial review) to avoid summing re-review duplicates
        first_minutes = None
        for r in group:
            m = _minutes(r.get("review_started_at"), r.get("review_ended_at"))
            if m is not None:
                first_minutes = m
                break
        conc_code = ""
        for r in reversed(group):
            if r.get("conclusion_code"):
                conc_code, was_red = sanitize_conclusion_code_for_export(r.get("conclusion_code"))
                if was_red:
                    redacted_codes += 1
                break
        all_reasons: set[str] = set()
        for r in group:
            clean_rc, red_n = sanitize_reason_codes_for_export(r.get("reason_codes") or [])
            redacted_codes += red_n
            all_reasons.update(clean_rc)
        retest_any = any(bool(r.get("retest_performed")) for r in group)
        linked_trial = next(
            (r.get("retest_linked_trial_index") for r in reversed(group) if r.get("retest_linked_trial_index") is not None),
            None,
        )
        collapsed.append({
            "reviewer_role": role,
            "arm": eff_arm,
            "sample_frame": best_frame,
            "review_minutes": None if first_minutes is None else round(first_minutes, 3),
            "needs_review": latest_verdict,
            "conclusion_code": conc_code,
            "reason_codes": sorted(all_reasons),
            "retest_performed": retest_any,
            "retest_linked_trial_index": linked_trial,
            "submission_count": len(group),
            "latest_review_version": max((int(r.get("review_version") or 1) for r in group), default=1),
        })
    return collapsed, redacted_codes


def build_pilot_export(
    sessions: list[dict[str, Any]],
    records: list[dict[str, Any]],
    *,
    pilot_id: str,
    salt: str | None = None,
    enrollment_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    ``sessions``: one dict per (athlete, session) in the pilot cohort with keys
        athlete_id, athlete_name, jersey, team, session_id, test_date, rule_version,
        review_items (checklist items), decision_counts {pending, accepted, rejected, actionable},
        decision_reasons [str], retests [{item_key, linked_trial_index}],
        optional enrolled_arm, pilot_round, snapshot_mode.
    ``records``: rows from ``WorkbenchDB.list_pilot_review_records``.
    """
    salt_given = bool(salt)
    eff_salt = str(salt) if salt_given else secrets.token_hex(32)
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
    total_redacted_codes = 0
    total_redacted_notes = 0
    for s in sorted(sessions, key=lambda x: (str(x["test_date"]), int(x["session_id"]))):
        sid = int(s["session_id"])
        recs = by_sess.get(sid, [])
        items = s.get("review_items") or []
        alert_items = [it for it in items if it.get("review_priority") in ALERT_PRIORITIES]
        info_items = [it for it in items if it.get("review_priority") not in ALERT_PRIORITIES]
        per_role, red_c = _collapse_role_records(recs)
        total_redacted_codes += red_c
        ref, ref_src = _reference(per_role)
        arms = sorted({r["arm"] for r in recs if r.get("arm")})
        enrolled_arm = s.get("enrolled_arm")
        if enrolled_arm and not arms:
            arms = [str(enrolled_arm)]
        frames = sorted({r["sample_frame"] for r in per_role})
        coach_minutes = [
            float(r["review_minutes"])
            for r in per_role
            if r["reviewer_role"] in ("coach_a", "coach_b") and r["review_minutes"] is not None
        ]
        try:
            rel_day = (date.fromisoformat(str(s["test_date"])[:10]) - day0).days if day0 else None
        except ValueError:
            rel_day = None
        dc = s.get("decision_counts") or {}
        raw_dec_reasons = [x for x in (s.get("decision_reasons") or []) if str(x).strip()]
        audited_mod_codes = sorted({map_modification_reason_to_code(x) for x in raw_dec_reasons})
        redacted_note_cnt = sum(1 for x in raw_dec_reasons if map_modification_reason_to_code(x) == "LOCAL_FREE_TEXT_REDACTED")
        total_redacted_notes += redacted_note_cnt
        arm_mismatch = bool(enrolled_arm and arms and any(a != enrolled_arm for a in arms))
        rows.append({
            "pseudo_athlete": pseudonym(eff_salt, s["athlete_id"], "ath"),
            "pseudo_session": pseudonym(eff_salt, f"{s['athlete_id']}:{sid}", "ses"),
            "relative_day": rel_day,
            "pilot_round": s.get("pilot_round"),
            "rule_version": s.get("rule_version") or "",
            "snapshot_mode": s.get("snapshot_mode") or "unspecified",
            "enrolled_arm": enrolled_arm,
            "arm": arms[0] if len(arms) == 1 else ("mixed" if arms else None),
            "arm_conflict_detected": arm_mismatch or (len(arms) > 1),
            "sample_frames": frames,
            "reviewed_by_any": bool(per_role),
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
            # V03: External export emits audited enum codes ONLY; raw coach notes stay in local SQLite.
            "modification_reason_codes": audited_mod_codes,
            "modification_reasons": audited_mod_codes,
            "local_notes_redacted_count": redacted_note_cnt,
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
            "classification": "deidentified_linkable" if salt_given else "deidentified_unlinkable",
            "classification_label": (
                "去标识/可链接（使用机构指定盐值，仅限授权团队内部分析）"
                if salt_given
                else "去标识/不可跨导出链接（每次随机生成 256-bit 密钥且不留存）"
            ),
            "access_scope": "restricted_pilot_governance" if salt_given else "local_ephemeral_export",
            "method": "HMAC-SHA256 假名 + 相对日序号 + 审核枚举代码白名单；不含姓名、号码、联系方式、自由文本备注、原始负载与完整波形",
            "salt_supplied": salt_given,
            "salt_strength": ("strong" if len(eff_salt) >= 16 else "legacy_short_salt_upgrade_recommended") if salt_given else "ephemeral_256bit",
            "linkable_across_exports": salt_given,
            "raw_notes_exported": False,
            "audited_code_allowlists_enforced": True,
            "redacted_unapproved_codes": total_redacted_codes,
            "redacted_local_free_text_notes": total_redacted_notes,
            "note": "未提供 salt 时每次导出随机生成 256-bit 密钥且不返回，假名不能跨导出关联；所有自由文本备注仅保存在本机受限 SQLite。",
        },
        "enrollment_meta": enrollment_meta or {"explicit_cohort_frozen": False, "enrolled_sessions": len(rows)},
        "rows": rows,
        "summary": summary,
        "protocol": PILOT_PROTOCOL,
        "status": {
            "code_regression": "covered_by_unit_tests",
            "real_device_consistency": "not_verified",
            "scientific_predictive_validity": "not_verified",
        },
    }


def _wilson_ci_pct(num: int, den: int, z: float = 1.96) -> list[float] | None:
    if den <= 0:
        return None
    p = num / den
    z2 = z * z
    denom = 1.0 + z2 / den
    center = (p + z2 / (2.0 * den)) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p) + z2 / (4.0 * den)) / den)
    return [round(max(0.0, (center - half) * 100.0), 2), round(min(100.0, (center + half) * 100.0), 2)]


def _rate_with_ci(num: int, den: int) -> dict[str, Any]:
    base = _rate(num, den)
    base["ci_95_pct"] = _wilson_ci_pct(int(num), int(den))
    return base


def _kappa_with_ci(pairs: list[tuple[bool, bool]]) -> tuple[float | None, list[float] | None]:
    n = len(pairs)
    if n == 0:
        return None, None
    po = sum(1 for a, b in pairs if a == b) / n
    pa = sum(1 for a, _ in pairs if a) / n
    pb = sum(1 for _, b in pairs if b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    if math.isclose(pe, 1.0):
        return None, None
    k = (po - pe) / (1.0 - pe)
    if n < 2:
        return round(k, 4), None
    se = math.sqrt(max(0.0, po * (1.0 - po)) / (n * ((1.0 - pe) ** 2)))
    lo = max(-1.0, k - 1.96 * se)
    hi = min(1.0, k + 1.96 * se)
    return round(k, 4), [round(lo, 4), round(hi, 4)]


def _kappa(pairs: list[tuple[bool, bool]]) -> float | None:
    k, _ = _kappa_with_ci(pairs)
    return k


def _arm_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    athletes = {r["pseudo_athlete"] for r in rows}
    timed = [r for r in rows if r["mean_coach_review_minutes"] is not None]
    timed_athletes = {r["pseudo_athlete"] for r in timed}
    total_min = sum(r["mean_coach_review_minutes"] for r in timed)
    alerted = [r for r in rows if r["system_alert"]]
    unalerted = [r for r in rows if not r["system_alert"]]
    with_ref = [r for r in rows if r["reference_needs_review"] is not None]
    reviewed_any = [r for r in rows if r.get("reviewed_by_any")]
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
    kappa_val, kappa_ci = _kappa_with_ci(pairs)
    n_ath = len(athletes)
    # Per-round review time standardization (V13)
    by_round: dict[str, dict[str, Any]] = {}
    rounds_seen = sorted({r["pilot_round"] for r in rows if r.get("pilot_round") is not None})
    for rnd in rounds_seen:
        r_rows = [r for r in rows if r.get("pilot_round") == rnd]
        r_timed = [r for r in r_rows if r["mean_coach_review_minutes"] is not None]
        r_ath = {r["pseudo_athlete"] for r in r_timed}
        r_min = sum(r["mean_coach_review_minutes"] for r in r_timed)
        by_round[f"round_{rnd}"] = {
            "sessions": len(r_rows),
            "sessions_with_timing": len(r_timed),
            "denominator_athletes": len(r_ath),
            "total_minutes": round(r_min, 3),
            "minutes_per_session": round(r_min / len(r_timed), 3) if r_timed else None,
            "minutes_per_athlete": round(r_min / len(r_ath), 3) if r_ath else None,
        }
    mixed_arm_rows = [r["pseudo_session"] for r in rows if r.get("arm_conflict_detected") or r.get("arm") == "mixed"]
    return {
        "athletes": n_ath,
        "sessions": len(rows),
        "coverage": {
            "reviewed_sessions": len(reviewed_any),
            "unreviewed_sessions": len(rows) - len(reviewed_any),
            "review_coverage_rate": _rate_with_ci(len(reviewed_any), len(rows)),
            "reference_coverage_rate": _rate_with_ci(len(with_ref), len(rows)),
        },
        "mixed_arm_warnings": (
            [f"检测到 {len(mixed_arm_rows)} 个场次存在混组/分组冲突，请核查分组归属后再做臂间比较。"]
            if mixed_arm_rows
            else []
        ),
        "mixed_arm_session_count": len(mixed_arm_rows),
        "review_time": {
            "sessions_with_timing": len(timed),
            "total_minutes": round(total_min, 3),
            "minutes_per_session": round(total_min / len(timed), 3) if timed else None,
            "minutes_per_athlete": round(total_min / len(timed_athletes), 3) if timed_athletes else None,
            "minutes_per_20_athletes": round(total_min / len(timed_athletes) * 20, 3) if timed_athletes else None,
            "denominator_sessions": len(timed),
            "denominator_athletes": len(timed_athletes),
            "by_round": by_round,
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
            "spot_check_conditional_miss_rate": (
                _rate_with_ci(fn_obs, len(unalerted_reviewed))
                if missed_status == "spot_check_sample_only"
                else None
            ),
        },
        "correctness_ppv": _rate_with_ci(tp, tp + fp),
        "judgment_accuracy": {
            **_rate_with_ci(tp + sum(1 for r in with_ref if not r["system_alert"] and not r["reference_needs_review"]), len(with_ref)),
            "note": "（真阳性 + 真阴性）/ 有独立参考结论的场次；未复核未报警样本时分母只含报警场次，需结合 missed_status 解读。",
        },
        "sensitivity": _rate_with_ci(tp, tp + missed) if missed_status in ("complete", "complete_no_unalerted_sessions") else
        {"value_pct": None, "numerator": None, "denominator": None, "ci_95_pct": None,
         "display": "不可估计（未完整复核未报警样本；部分抽查仅见 spot_check_conditional_miss_rate）"},
        "adoption": {
            "counts": dec,
            "adoption_rate": _rate_with_ci(dec["accepted"], dec["actionable"]),
            "handled_rate": _rate_with_ci(dec["accepted"] + dec["rejected"] + dec["modified"], dec["actionable"]),
            "note": "采纳率反映教练行为，与系统判断正确率分开统计。",
        },
        "inter_rater": {
            "paired_sessions": len(pairs),
            "raw_agreement": _rate_with_ci(sum(1 for a, b in pairs if a == b), len(pairs)),
            "cohen_kappa": kappa_val,
            "cohen_kappa_ci_95": kappa_ci,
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

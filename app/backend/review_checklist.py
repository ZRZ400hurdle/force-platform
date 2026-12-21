"""
On-Site Coach Review Checklist Builder (P1-11).
Aggregates actionable data-quality, protocol, trial-conflict, and threshold-review
items directly from existing `csv_results.trials`, `radar_qc`, `metric_meta`,
`formula_traces`, `dirty_data_gate.warnings`, and `standards` outputs — without
maintaining any parallel threshold library.

Each item answers the 5 mandatory field questions:
  1. target      (谁、哪次、哪个动作: 队员、场次、动作、腿侧、试次号、原始采用状态)
  2. why_review  (为什么复核: 一人一项多原因合并，保留每条原因与试次号)
  3. evidence    (依据是什么: 原始成绩、复算值、单位、方法、来源、波形区间或无曲线提示)
  4. action_now  (现在做什么: 归零/站位核对、补资料、回看动作、按原协议补测、确认保留原分)
  5. resolution  (处理后留下什么: 处理人、时间、理由、是否补测、关联新试次；不静默改写原分)
"""

from __future__ import annotations

from typing import Any

MOVEMENT_LABELS = {
    "CMJ": "叉腰反向跳 (CMJ)",
    "SJ": "叉腰静蹲跳 (SJ)",
    "CMJA": "摆臂反向跳 (CMJA)",
    "SJA": "摆臂静蹲跳 (SJA)",
    "SL_CMJ": "单腿反向跳",
    "SL_SJ": "单腿静蹲跳",
    "DJ": "跌落跳 (DJ)",
    "TTS": "30cm 单腿落地稳定",
    "IMTP": "等长中段拉 (IMTP)",
    "SL_IMTP": "单腿等长拉",
    "ASH_I": "俯卧肩等长 (ASH-I)",
    "HIP_ISO": "髋伸等长",
    "ANKLE_ISO": "踝伸等长",
    "POGO_FREE": "自由直腿连续跳",
    "PROFILE": "档案与场次信息",
}

PRIORITY_ORDER = {"high": 0, "medium": 1, "info": 2}
PRIORITY_LABELS = {
    "high": "优先现场核对",
    "medium": "常规动作/方法核对",
    "info": "资料待补全",
}


def build_athlete_review_items(
    *,
    athlete: dict[str, Any],
    session_id: int,
    test_date: str,
    session_time: str = "",
    payload: dict[str, Any],
    diagnosis: dict[str, Any],
    coach_tags: dict[str, Any] | None = None,
    waveform: dict[str, Any] | None = None,
    resolutions: dict[tuple[int, str], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    aid = str(athlete.get("id") or "")
    aname = str(athlete.get("name") or aid)
    jersey = str(athlete.get("jersey") or "")
    team = str(athlete.get("team") or "")
    res_map = resolutions or {}

    reg_tag = ((coach_tags or {}).get("regular") or {}).get("badge") or (coach_tags or {}).get("coach_status") or "待评估"
    eli_tag = ((coach_tags or {}).get("elite") or {}).get("badge") or reg_tag

    has_wf = bool(waveform and isinstance(waveform.get("series"), dict) and waveform["series"].get("t_ms"))
    phases = (waveform or {}).get("phases_ms") or {}
    csv_res = payload.get("csv_results") if isinstance(payload.get("csv_results"), dict) else {}
    trials = csv_res.get("trials") if isinstance(csv_res.get("trials"), list) else []
    radar_qc = payload.get("radar_qc") if isinstance(payload.get("radar_qc"), dict) else {}
    metric_meta = diagnosis.get("metric_meta") or {}
    derived = diagnosis.get("derived") or {}
    norm = diagnosis.get("normalized_input") or {}
    traces = diagnosis.get("formula_traces") or {}
    std = diagnosis.get("standards") or {}

    grouped: dict[tuple[str, str], dict[str, Any]] = {}

    def _ensure_bucket(movement: str, side: str = "") -> dict[str, Any]:
        mv = str(movement or "PROFILE").upper()
        sd = str(side or "").upper()
        bkey = (mv, sd)
        if bkey not in grouped:
            item_key = f"{mv}:{sd}" if sd else mv
            grouped[bkey] = {
                "item_key": item_key,
                "movement": mv,
                "movement_label": MOVEMENT_LABELS.get(mv, mv),
                "side": sd,
                "trial_indices": [],
                "adopted_statuses": [],
                "priority": "info",
                "reasons": [],
                "actions": [],
                "original_score": None,
                "recomputed_value": None,
                "unit": "",
                "method": "",
                "source": str(norm.get("score_origin") or norm.get("vendor") or ("waveform" if has_wf else "summary")),
                "formula_trace": "",
                "waveform_window_ms": None,
            }
        return grouped[bkey]

    def _bump_priority(bucket: dict[str, Any], prio: str) -> None:
        if PRIORITY_ORDER.get(prio, 9) < PRIORITY_ORDER.get(bucket["priority"], 9):
            bucket["priority"] = prio

    def _add_reason(
        bucket: dict[str, Any],
        *,
        code: str,
        text: str,
        action: str,
        prio: str = "medium",
        trial_index: int | None = None,
        status: str | None = None,
    ) -> None:
        _bump_priority(bucket, prio)
        if trial_index is not None and trial_index not in bucket["trial_indices"]:
            bucket["trial_indices"].append(trial_index)
        if status and status not in bucket["adopted_statuses"]:
            bucket["adopted_statuses"].append(status)
        if not any(r["code"] == code and r.get("trial_index") == trial_index for r in bucket["reasons"]):
            bucket["reasons"].append({
                "code": code,
                "text": text,
                "trial_index": trial_index,
                "trial_status": status,
            })
        if action and action not in bucket["actions"]:
            bucket["actions"].append(action)

    # 1. Trial-level register & local waveform QC checks from csv_results.trials
    for tr in trials:
        mv = str(tr.get("kind") or tr.get("code") or "CMJ").upper()
        sd = str(tr.get("side") or "").upper()
        t_idx = tr.get("index")
        st = str(tr.get("status") or "")
        qc_code = str(tr.get("qc") or "")
        quality = str(tr.get("quality") or "")
        h_method = tr.get("height_method")
        score = tr.get("score")
        metrics = tr.get("metrics") or {}
        local_imp = metrics.get("h_imp_cm")
        local_tts = metrics.get("tts_ms")

        # Unspecified jump height method on adopted jump trial
        if st == "已采用" and mv in ("CMJ", "SJ", "CMJA", "SJA", "SL_CMJ", "SL_SJ") and h_method == "unspecified":
            b = _ensure_bucket(mv, sd)
            if b["original_score"] is None and score is not None:
                b["original_score"] = score
                b["unit"] = "cm"
                b["method"] = "unspecified"
            if local_imp is not None:
                b["recomputed_value"] = local_imp
            _add_reason(
                b,
                code="MISSING_HEIGHT_METHOD",
                text=f"试次 #{t_idx} 仅标“{tr.get('unit_raw') or '跳高 (cm)'}”未注明冲量法或腾空法",
                action="核对设备导出测高口径并补充测高方法，未确认前不跨方法配对借力比 EUR",
                prio="medium",
                trial_index=t_idx,
                status=st,
            )

        # Device adopted vs local waveform QC conflict (e.g. SJ pre-dip, opposite plate touch)
        if st in ("已采用", "有效") and qc_code and qc_code not in ("VALID", "SJ_STANDARD"):
            b = _ensure_bucket(mv, sd)
            if b["original_score"] is None and score is not None:
                b["original_score"] = score
                b["unit"] = "cm" if mv in ("CMJ", "SJ", "CMJA", "SJA", "SL_CMJ", "SL_SJ") else str(tr.get("unit") or "")
                b["method"] = str(h_method or "")
            if local_imp is not None:
                b["recomputed_value"] = local_imp
            elif local_tts is not None:
                b["recomputed_value"] = local_tts
            if "PRE_DIP" in qc_code:
                reason_txt = f"试次 #{t_idx} 设备状态为“{st}”，本地波形检出静蹲跳起跳前预下沉 ({qc_code})"
                act_txt = "回看起跳前静蹲段，指导队员半蹲稳停满 2 秒后按原协议补测，或确认仅保留原分作观察"
            elif "OPPOSITE" in qc_code:
                reason_txt = f"试次 #{t_idx} 动作期间检出非测试板额外受力触碰 ({qc_code})"
                act_txt = "核对单脚站位，确保悬空脚不擦碰邻板后按原协议补测"
            else:
                reason_txt = f"试次 #{t_idx} 本地波形质控提示异常 ({qc_code}: {tr.get('qc_note') or quality})"
                act_txt = "核对双板归零与起始静止段后决定重测或保留原分"
            _add_reason(
                b,
                code=f"TRIAL_QC_{qc_code}",
                text=reason_txt,
                action=act_txt,
                prio="high",
                trial_index=t_idx,
                status=st,
            )

        # Adopted CMJ missing waveform while other trials have waveforms
        if st == "已采用" and mv == "CMJ" and not tr.get("samples") and any(t.get("samples") for t in trials):
            b = _ensure_bucket("CMJ", sd)
            if b["original_score"] is None and score is not None:
                b["original_score"] = score
                b["unit"] = "cm"
                b["method"] = str(h_method or "")
            _add_reason(
                b,
                code="ADOPTED_TRIAL_MISSING_WAVEFORM",
                text=f"已采用试次 #{t_idx} 缺少对应原始力曲线（不以其他备选试次波形替代）",
                action="补导包含该试次的波形文件，或仅核对设备汇总原分",
                prio="medium",
                trial_index=t_idx,
                status=st,
            )

        # Trial-level mass drift warning
        for w in tr.get("warnings") or ():
            if "体质量漂移" in str(w):
                b = _ensure_bucket(mv, sd)
                _add_reason(
                    b,
                    code="TRIAL_MASS_DRIFT",
                    text=str(w),
                    action="先检查双板空载归零与队员静站姿势，排除衣装负重变化后复测",
                    prio="high",
                    trial_index=t_idx,
                    status=st,
                )

    # 2. Session-level radar_qc mass drift / SJ predip / opposite touch (when trial list is summary-level)
    if radar_qc.get("mass_drift") and not any(
        any(r["code"] == "TRIAL_MASS_DRIFT" for r in b["reasons"]) for b in grouped.values()
    ):
        b = _ensure_bucket("CMJ", "")
        b["original_score"] = derived.get("bw_kg")
        b["unit"] = "kg"
        _add_reason(
            b,
            code="SESSION_MASS_DRIFT",
            text="同场试次间静站体质量波动超出 2.0 kg 或 2.5% 阈值",
            action="暂停依据本场推定疲劳减量，先重新空载归零并核对实测体重后复测",
            prio="high",
        )

    # 3. EUR pairing / method mismatch / conflict from metric_meta["eur"]
    eur_meta = metric_meta.get("eur") or {}
    eur_reason = eur_meta.get("reason")
    if eur_reason in ("HEIGHT_METHOD_MISMATCH", "HEIGHT_METHOD_UNSPECIFIED", "SJ_LOCAL_WAVEFORM_PREDIP_CONFLICT"):
        b = _ensure_bucket("SJ" if "SJ" in eur_reason else "CMJ", "")
        b["original_score"] = b["original_score"] or eur_meta.get("numerator_cm")
        b["unit"] = b["unit"] or "cm"
        b["method"] = f"CMJ:{eur_meta.get('numerator_method')}/SJ:{eur_meta.get('denominator_method')}"
        b["formula_trace"] = traces.get("eur") or "EUR = H_CMJ / H_SJ（需同协议同测高法）"
        msg_map = {
            "HEIGHT_METHOD_MISMATCH": "CMJ 与 SJ 测高方法不一致（冲量法 vs 腾空法），正式 EUR 已挂起",
            "HEIGHT_METHOD_UNSPECIFIED": "CMJ 或 SJ 未注明测高方法，正式 EUR 已挂起",
            "SJ_LOCAL_WAVEFORM_PREDIP_CONFLICT": "设备采用 SJ 与本地波形预下沉质控冲突，正式 EUR 已挂起",
        }
        _add_reason(
            b,
            code=f"EUR_{eur_reason}",
            text=msg_map[eur_reason],
            action="统一 CMJ 与 SJ 测高口径（同为冲量法或同为腾空法）并确认 SJ 蹲稳停顿 2 秒无预蹲",
            prio="high" if "CONFLICT" in eur_reason or "MISMATCH" in eur_reason else "medium",
            trial_index=eur_meta.get("denominator_trial_index") or eur_meta.get("numerator_trial_index"),
        )

    # 4. Bilateral braking asymmetry review / hold trigger (>=10%)
    if std.get("screen") in ("复核", "限制") and derived.get("cmj_asym_ecc") is not None:
        b = _ensure_bucket("CMJ", "")
        b["original_score"] = round(abs(float(derived["cmj_asym_ecc"])), 1)
        b["unit"] = "%"
        b["method"] = "gross_impulse"
        if has_wf and phases.get("unweighting_end") is not None and phases.get("braking_end") is not None:
            b["waveform_window_ms"] = [phases["unweighting_end"], phases["braking_end"]]
        _add_reason(
            b,
            code="CMJ_BRAKE_ASYM_REVIEW",
            text=f"双腿反向跳制动总冲量左右差 {abs(float(derived['cmj_asym_ecc'])):.1f}%（处于“{std['screen']}”区间）",
            action="先核对左右板空载零点与双脚站位是否居中，询问既往疼痛史后同条件复测 2 次确认是否稳定重现",
            prio="high" if std["screen"] == "限制" else "medium",
            trial_index=norm.get("cmj_trial_index"),
        )

    # 5. Configured 30cm Landing TTS hold (>1300 ms)
    if derived.get("tts_30_ms") is not None and float(derived["tts_30_ms"]) > 1300.0:
        b = _ensure_bucket("TTS", "")
        b["original_score"] = round(float(derived["tts_30_ms"]), 0)
        b["unit"] = "ms"
        b["method"] = "500ms_bw_5pct_band"
        b["formula_trace"] = traces.get("tts_30") or ""
        if has_wf and phases.get("landing") is not None:
            b["waveform_window_ms"] = [phases["landing"], phases["landing"] + float(derived["tts_30_ms"])]
        _add_reason(
            b,
            code="TTS_30_SAFETY_HOLD",
            text=f"30cm 单腿落地站稳耗时 {float(derived['tts_30_ms']):.0f} ms > 1300 ms 保护线",
            action="询问踝膝症状，核对落地后是否保持静止满 1 秒无二次垫步，复测解除前暂缓高箱跳深",
            prio="high",
        )

    # 6. Same-day ambiguous multi-session flag from payload
    if payload.get("same_day_ambiguous_sessions"):
        b = _ensure_bucket("PROFILE", "")
        _add_reason(
            b,
            code="SAME_DAY_AMBIGUOUS_SESSIONS",
            text="同日存在跨时段（早/晚间隔较大）且缺少外部场次编号的多组试次，已按时段拆分避免混算",
            action="核对组测时间与批次编号（external_session_id / batch_id），确认早训与晚训记录归属",
            prio="medium",
        )

    # 7. Missing sex grading profile notice
    sex_meta = metric_meta.get("sex_grading") or {}
    if sex_meta.get("status") == "ungraded_missing_sex":
        b = _ensure_bucket("PROFILE", "")
        _add_reason(
            b,
            code="MISSING_SEX_PROFILE",
            text="未登记运动员性别，依赖性别的两档参考线已暂停判级（不默认按男性处理）",
            action="在运动员档案中补充并确认性别资料，系统将按对应性别标准自动重算分档",
            prio="info",
        )

    items: list[dict[str, Any]] = []
    for (_, _), b in grouped.items():
        ikey = b["item_key"]
        res_rec = res_map.get((int(session_id), ikey))
        curve_note = (
            f"可跳转定位波形区间 {b['waveform_window_ms'][0]:.0f}–{b['waveform_window_ms'][1]:.0f} ms"
            if (has_wf and b["waveform_window_ms"])
            else ("已附双板力曲线供回看" if has_wf else "无原始力曲线，仅可核对汇总成绩与试次索引")
        )
        # V10/V11: Classify each review item into one of the 3 prioritized coach actions
        # ("确认数据 / 复测试次 / 观察变化") and separate hardware/QC causes from possible training explanations.
        reason_codes_set = {str(r.get("code") or "") for r in b["reasons"]}
        has_qc_issue = any(
            any(tok in c for tok in ("QC", "PRE_DIP", "ZERO", "METHOD", "MASS_DRIFT", "TOUCH", "CALIBER", "WAVEFORM", "MISSING"))
            for c in reason_codes_set
        )
        if any(tok in c for c in reason_codes_set for tok in ("PRE_DIP", "TOUCH", "RETEST", "TTS", "WAVEFORM")):
            action_cat, action_cat_label = "retest_trial", "复测试次"
        elif has_qc_issue:
            action_cat, action_cat_label = "confirm_data", "确认数据"
        else:
            action_cat, action_cat_label = "observe_change", "观察变化"

        hw_qc_causes = [r["text"] for r in b["reasons"] if any(tok in str(r.get("code") or "") for tok in ("QC", "PRE_DIP", "METHOD", "MASS", "TOUCH", "MISSING", "WAVEFORM", "CALIBER"))]
        training_causes = [r["text"] for r in b["reasons"] if r["text"] not in hw_qc_causes]
        if not hw_qc_causes and b["priority"] in ("high", "medium"):
            hw_qc_causes = ["请先核对双板归零、站位对称、起跳协议及试次选取一致性"]
        if not training_causes and b["priority"] in ("high", "medium"):
            training_causes = ["排除采集/协议问题后，再结合近期负荷、恢复状态与专项动作观察"]

        items.append({
            "item_key": ikey,
            "review_priority": b["priority"],
            "review_priority_label": PRIORITY_LABELS[b["priority"]],
            "action_category": action_cat,
            "action_category_label": action_cat_label,
            "review_required_status": "需要复核" if (has_qc_issue or b["priority"] in ("high", "medium")) else "资料观察",
            "separated_explanations": {
                "hardware_or_qc": hw_qc_causes,
                "possible_training": training_causes,
            },
            "ability_tier": {
                "regular": reg_tag,
                "elite": eli_tag,
            },
            "target": {
                "athlete_id": aid,
                "athlete_name": aname,
                "jersey": jersey,
                "team": team,
                "session_id": int(session_id),
                "test_date": test_date,
                "session_time": session_time,
                "movement": b["movement"],
                "movement_label": b["movement_label"],
                "side": b["side"] or "双侧/未分侧",
                "trial_indices": b["trial_indices"],
                "original_status": " / ".join(b["adopted_statuses"]) if b["adopted_statuses"] else "汇总记录",
            },
            "why_review": {
                "reason_count": len(b["reasons"]),
                "merged_summary": "；".join(r["text"] for r in b["reasons"]),
                "reasons": b["reasons"],
            },
            "evidence": {
                "original_score": b["original_score"],
                "recomputed_value": b["recomputed_value"],
                "unit": b["unit"],
                "method": b["method"] or "summary",
                "source": b["source"],
                "formula_trace": b["formula_trace"],
                "has_waveform_curve": has_wf,
                "waveform_window_ms": b["waveform_window_ms"],
                "curve_note": curve_note,
            },
            "action_now": "；".join(b["actions"]),
            "resolution": res_rec or {
                "status": "pending",
                "reviewer": None,
                "action_taken": None,
                "reason": None,
                "retested": False,
                "linked_trial_index": None,
                "resolved_at": None,
            },
        })

    items.sort(key=lambda it: (
        1 if it["resolution"]["status"] == "resolved" else 0,
        PRIORITY_ORDER.get(it["review_priority"], 9),
        it["target"]["athlete_name"],
        it["item_key"],
    ))
    return items


def summarize_squad_review_checklist(all_items: list[dict[str, Any]]) -> dict[str, Any]:
    ordered = sorted(
        all_items,
        key=lambda it: (
            1 if it["resolution"]["status"] == "resolved" else 0,
            PRIORITY_ORDER.get(it["review_priority"], 9),
            it["target"]["athlete_name"],
            it["item_key"],
        ),
    )
    pending = [it for it in ordered if it["resolution"]["status"] != "resolved"]
    resolved = [it for it in ordered if it["resolution"]["status"] == "resolved"]
    return {
        "total_items": len(ordered),
        "pending_count": len(pending),
        "resolved_count": len(resolved),
        "high_priority_pending": sum(1 for it in pending if it["review_priority"] == "high"),
        "athletes_needing_review": len({it["target"]["athlete_id"] for it in pending}),
        "items": ordered,
    }

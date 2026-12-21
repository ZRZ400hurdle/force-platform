"""
Deterministic Override State Machine (P0 -> P1 -> P2 -> P3)
& White-Box Attribution Trace Engine.

Strict architectural law:
- Zero LLM-generated training loads, sets, reps, or periodization.
- Every prescription override is generated deterministically from biomechanical rules,
  producing a JSON Diff patch over the Baseline Weekly Template with full evidence trace.
- Strict separation between:
    1) System proposals (`proposed_weekly_plan` / `proposed_ratios`, default card state `pending`)
    2) Coach-confirmed overrides (`confirmed_weekly_plan` / `confirmed_ratios`, only `accepted` rules
       plus non-overridable mandatory safety / QC holds; `final_weekly_plan` aliases `confirmed_weekly_plan`)
    3) Structured `modified` state (explicitly marked `modified_supported=False` until structured
       slot editing is enabled — never faked via free-text rejection reasons).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from . import standards
from .constants import BASELINE_TEMPLATE

PRESCRIPTION_RULE_VERSION = "fp-rx-v2"
ALLOWED_DECISION_STATUSES = ("pending", "accepted", "rejected", "revoked")
RTP_CLINICAL_BOUNDARY_NOTICE = "复出跟踪仅展示多次实测观测与既定阶段目标；临床复出许可须由负责医疗与教练团队共同决定。"


def _scale_weekly_sets(slots, coeff):
    """Round a weekly target once so 3 x 4 sets at 85% becomes 10, not 9."""
    selected = [s for s in slots if s["is_high_neural"] and s["sets"] > 0]
    targets = [s["sets"] * coeff for s in selected]
    counts = [max(1, int(t)) for t in targets]
    remainder = max(0, round(sum(targets)) - sum(counts))
    for i in sorted(range(len(counts)), key=lambda i: targets[i] - counts[i], reverse=True)[:remainder]:
        counts[i] += 1
    for slot, count in zip(selected, counts):
        old = slot["sets"]
        slot["sets_before_adjustment"] = old
        slot["sets"] = count
        detail = re.sub(r"(?<![\d.])\d+×", f"{count}×", slot["prescription"], count=1)
        slot["prescription"] = f"{count} 组 · {detail}"
        slot["override_note"] = f"周容量目标 ×{coeff:.2f} · {old}→{count} 组"


def compute_prescription_fingerprint(diagnosis: dict[str, Any]) -> str:
    """Compute a deterministic fingerprint of rule version + substantive diagnosis inputs."""
    d = diagnosis.get("derived") or {}
    n = diagnosis.get("normalized_input") or {}
    f = diagnosis.get("standards") or {}
    mon = f.get("monitoring") or {}
    phase = f.get("phase") or {}
    rd = diagnosis.get("readiness") or {}
    ga = (diagnosis.get("gates") or {}).get("safety_mahalanobis") or {}
    gb = (diagnosis.get("gates") or {}).get("bayesian_fatigue") or {}
    bc = diagnosis.get("box_curve") or {}
    sub = diagnosis.get("subtypes") or {}

    def _r(val: Any) -> Any:
        if isinstance(val, float):
            return round(val, 4)
        return val

    core_keys = (
        "dsi", "imtp_rel", "imtp_is_proxy", "sq_rel", "dl_rel", "bcr", "eta_250",
        "apr", "hk_ratio", "eur", "sdi_10_pct", "rfi_10_pct", "hop10_inflection_k",
        "ila_rsi_pct", "weak_side", "cmj_h_cm", "rsi_mod", "dj30_rsi_ft",
    )
    material = {
        "rule_version": PRESCRIPTION_RULE_VERSION,
        "dirty_passed": bool((diagnosis.get("dirty_data_gate") or {}).get("passed")),
        "tier": (diagnosis.get("tier") or {}).get("tier"),
        "sex": standards.normalize_sex(n.get("sex")),
        "cmj_protocol": n.get("cmj_protocol"),
        "cmj_height_method": n.get("cmj_height_method"),
        "sj_height_method": n.get("sj_height_method"),
        "sj_qc_status": n.get("sj_qc_status"),
        "readiness_light": rd.get("light"),
        "volume_coeff": _r(rd.get("volume_coeff")),
        "intensity_coeff": _r(rd.get("intensity_coeff")),
        "std_group": f.get("group"),
        "std_today": f.get("today"),
        "mon_flag": mon.get("flag"),
        "mon_baseline": _r(mon.get("baseline")),
        "mon_asym_alert": bool(mon.get("asym_alert")),
        "phase_quadrant": phase.get("quadrant"),
        "gate_a_veto": bool(ga.get("veto")),
        "gate_a_complete": bool(ga.get("complete")),
        "gate_b_triggered": bool(gb.get("triggered")),
        "optimal_box_cm": bc.get("optimal_box_cm"),
        "triggered_codes": sorted(sub.get("triggered_codes") or []),
        "derived": {k: _r(d.get(k)) for k in core_keys},
    }
    encoded = json.dumps(material, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def _resolve_decision(
    coach_decisions: dict[str, dict[str, Any]],
    rule_id: str,
    input_fingerprint: str,
    *,
    overridable: bool = True,
) -> dict[str, Any]:
    raw = coach_decisions.get(rule_id)
    if not isinstance(raw, dict):
        return {
            "status": "pending",
            "reason": "",
            "updated_at": None,
            "actor": None,
            "stale": False,
            "prior_status": None,
        }
    stored_fp = raw.get("input_fingerprint")
    stored_ver = raw.get("rule_version")
    is_stale = bool(raw.get("stale")) or (
        bool(stored_fp) and stored_fp != input_fingerprint
    ) or (
        bool(stored_ver) and stored_ver != PRESCRIPTION_RULE_VERSION
    )
    raw_status = str(raw.get("status") or "pending").strip().lower()
    if raw_status not in ALLOWED_DECISION_STATUSES:
        raw_status = "pending"
    if raw_status == "revoked":
        return {
            "status": "pending",
            "revoked": True,
            "reason": raw.get("reason", ""),
            "updated_at": raw.get("updated_at"),
            "actor": raw.get("actor"),
            "stale": False,
            "prior_status": "revoked",
        }
    if not overridable and raw_status == "rejected":
        # Mandatory safety/QC holds cannot be bypassed by a rejection record.
        return {
            "status": "pending",
            "reason": raw.get("reason", ""),
            "updated_at": raw.get("updated_at"),
            "actor": raw.get("actor"),
            "stale": is_stale,
            "prior_status": raw_status,
        }
    if is_stale and raw_status in ("accepted", "rejected"):
        return {
            "status": "pending",
            "reason": raw.get("reason", ""),
            "updated_at": raw.get("updated_at"),
            "actor": raw.get("actor"),
            "stale": True,
            "prior_status": raw_status,
        }
    return {
        "status": raw_status,
        "reason": raw.get("reason", ""),
        "updated_at": raw.get("updated_at"),
        "actor": raw.get("actor"),
        "stale": False,
        "prior_status": None,
    }


def generate_prescription_diff(
    diagnosis: dict[str, Any],
    coach_decisions: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Applies P0 -> P1 -> P2 -> P3 conflict-arbitrated operators onto BASELINE_TEMPLATE.
    Separates system recommendation preview (`proposed_weekly_plan`) from coach-confirmed
    execution plan (`confirmed_weekly_plan` / `final_weekly_plan`).
    """
    coach_decisions = coach_decisions or {}
    input_fingerprint = compute_prescription_fingerprint(diagnosis)
    d = diagnosis["derived"]
    sex = standards.normalize_sex((diagnosis.get("normalized_input") or {}).get("sex"))
    sex_known = sex in ("male", "female")
    ref_sex = sex if sex_known else "male"
    tier = diagnosis["tier"]["tier"]
    gate_a = diagnosis["gates"]["safety_mahalanobis"]
    gate_b = diagnosis["gates"]["bayesian_fatigue"]
    box_curve = diagnosis["box_curve"]
    triggered_codes = set(diagnosis["subtypes"]["triggered_codes"])

    diff_cards: list[dict[str, Any]] = []
    decision_map: dict[str, dict[str, Any]] = {}

    def _base_ratios() -> dict[str, Any]:
        return {
            "bilateral": BASELINE_TEMPLATE["bilateral_ratio"],
            "unilateral": BASELINE_TEMPLATE["unilateral_ratio"],
            "squat": BASELINE_TEMPLATE["squat_ratio"],
            "hinge": BASELINE_TEMPLATE["hinge_ratio"],
            "weights": dict(BASELINE_TEMPLATE["module_weights"]),
        }

    def _base_slots() -> dict[str, dict[str, Any]]:
        return {s["id"]: copy.deepcopy(s) for s in BASELINE_TEMPLATE["weekly_sessions"]}

    def add_card(
        rule_id: str,
        level: str,
        title: str,
        status_tag: str,
        trigger_metric: str,
        deviation_expr: str,
        mechanism: str,
        slot_id: str | None,
        original_action: str,
        override_action: str,
        params_badge: str,
        severity: str = "normal",
        *,
        card_kind: str = "actionable",
    ) -> str:
        overridable = card_kind == "actionable"
        actionable = card_kind == "actionable"
        dec = _resolve_decision(coach_decisions, rule_id, input_fingerprint, overridable=overridable)
        decision_map[rule_id] = dec
        diff_cards.append({
            "rule_id": rule_id,
            "rule_version": PRESCRIPTION_RULE_VERSION,
            "input_fingerprint": input_fingerprint,
            "level": level,
            "title": title,
            "status_tag": status_tag,
            "severity": severity,
            "card_kind": card_kind,
            "actionable": actionable,
            "overridable": overridable,
            "trace": {
                "trigger_metric": trigger_metric.replace("None", "—"),
                "deviation_expr": deviation_expr.replace("None", "—"),
                "mechanism": mechanism.replace("None", "—"),
                "original_action": original_action.replace("None", "—"),
                "override_action": override_action.replace("None", "—"),
                "params_badge": params_badge.replace("None", "—"),
            },
            "slot_id": slot_id,
            "coach_decision": dec["status"],
            "coach_reason": dec["reason"],
            "decision_updated_at": dec["updated_at"],
            "decision_actor": dec["actor"],
            "stale_prior_decision": dec["stale"],
            "prior_decision_status": dec["prior_status"],
            "was_revoked": bool(dec.get("revoked")),
        })
        return dec["status"]

    f = diagnosis["standards"]
    monitor = f["monitoring"]
    rd = diagnosis["readiness"]
    has_base = monitor["baseline"] is not None
    protected = rd["light"] == "RED" or gate_a["veto"] or f["today"] == "WHITE"

    if not diagnosis["dirty_data_gate"]["passed"]:
        add_card(
            "P0_INVALID", "P0", "请核对数据后复测", "INVALID", "输入校验",
            " / ".join(e["message"] for e in diagnosis["dirty_data_gate"]["errors"]),
            "当前数据不适合生成训练计划。", None, "原模板", "暂不排课", "复核", "veto",
            card_kind="mandatory_hold",
        )
        return _finalize_prescription(
            _base_ratios(), {}, _base_ratios(), {}, diff_cards, tier, rd, input_fingerprint
        )

    if f["basketball"] or monitor["flag"] != "INSUFFICIENT" or monitor["asym_alert"]:
        phase = f["phase"]
        cmj_has_effect = bool(
            f["today"] == "PURPLE"
            or rd["volume_coeff"] != 1
            or (f["phase"]["quadrant"] and f["today"] in ("PURPLE", "GOLD"))
        )
        cmj_kind = (
            "mandatory_hold" if protected
            else ("actionable" if cmj_has_effect else "informational")
        )
        add_card(
            "CMJ_FRAMEWORK",
            "P0" if protected or monitor["flag"] in ("ORANGE", "YELLOW") else "P2",
            f"CMJ 分组 · {f['label']} / 当日 {f['today_label']}",
            monitor["flag"],
            f"mRSI {d['rsi_mod']} · EPF {d['cmj_epf_bw']} BW · 峰功率 {d['cmj_peak_power_w_kg']} W/kg",
            "。".join(f["trace"]),
            f"{monitor['note']}。{phase['quartile'] or ''} {phase['quadrant'] or phase['note']}",
            None,
            "按原周期计划",
            " ".join(f["actions"]) or monitor["note"],
            f"个人基线 {monitor['baseline'] or '待测'} · {monitor['flag']}",
            "veto" if protected else "warn" if rd["light"] != "GREEN" else "pass",
            card_kind=cmj_kind,
        )

    # Record rule mutations as deterministic closures so proposed vs confirmed plans use the exact same logic
    rule_mutations: list[tuple[str, Any]] = []

    def _compile_plan(mode: str) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        """mode='proposed' applies non-rejected rules; mode='confirmed' applies ONLY accepted rules + mandatory holds."""
        ratios = _base_ratios()
        plan_slots = _base_slots()

        def _active(rid: str) -> bool:
            st = decision_map.get(rid, {}).get("status", "pending")
            if mode == "proposed":
                return st != "rejected"
            return st == "accepted"

        p0_veto_local = protected or gate_a["veto"]
        if p0_veto_local:
            ratios["bilateral"], ratios["unilateral"] = 30, 70
            ratios["weights"] = {"max_strength": 30, "ballistic_olympic": 15, "plyometric": 15, "stability_aux": 40}

        for rid, fn in rule_mutations:
            if _active(rid):
                fn(ratios, plan_slots, p0_veto_local)

        if protected:
            for slot in plan_slots.values():
                slot.update(
                    exercise="暂缓原负荷 · 复核后安排",
                    sets=0,
                    prescription="暂停高冲击和双侧大负荷，复测后由教练与专业人员确认。",
                    override_note="当日保护优先",
                )
        else:
            use_cmj = _active("CMJ_FRAMEWORK")
            if f["today"] == "PURPLE" and use_cmj:
                for key in ("S1_PLYO_HIGH", "S3_SSC_CONT"):
                    plan_slots[key].update(
                        exercise="低冲击制动控制",
                        prescription="分腿蹲等长停顿，复测后再提高速度。",
                        override_note="紫组 · 离心控制",
                        is_high_neural=False,
                    )
            else:
                for key in ("S1_PLYO_HIGH", "S3_SSC_CONT"):
                    needs_review = f["today"] == "PENDING" or not gate_a["complete"]
                    if needs_review or (key == "S1_PLYO_HIGH" and not box_curve["optimal_box_cm"]):
                        plan_slots[key].update(
                            exercise="待复核",
                            prescription="补测制动、落地控制及相应箱高后再安排高冲击。",
                            sets=0,
                            override_note="测试不完整",
                        )
            for slot in plan_slots.values():
                match = re.search(r"(?<![\d.])(\d+)×", slot["prescription"])
                if match and slot["sets"]:
                    slot["sets"] = int(match[1])
            scaling_rule = "CMJ_FRAMEWORK" if has_base else "L3_READINESS_SCALE" if tier == "L3" else "P0_BAYES_FATIGUE"
            if rd["volume_coeff"] != 1 and scaling_rule in decision_map and _active(scaling_rule):
                _scale_weekly_sets(plan_slots.values(), rd["volume_coeff"])
            if use_cmj and f["phase"]["quadrant"] and f["today"] in ("PURPLE", "GOLD"):
                slot = plan_slots["S1_MAIN_STR"]
                slot["prescription"] += f" · 分段重点（{f['phase']['quadrant']}）{f['actions'][-1]}"

        strength = any(d.get(k) is not None for k in ("sq_rel", "dl_rel", "pc_rel", "floor_clean_rel", "imtp_rel"))
        jump = any(d.get(k) is not None for k in ("rsi_mod", "dj30_rsi_ft", "eur", "sdi_10_pct", "cmj_h_cm"))
        if not protected and not has_base and not (strength and jump):
            plan_slots.clear()
        return ratios, plan_slots

    def finish() -> dict[str, Any]:
        if protected:
            for card in diff_cards:
                if card["level"] != "P0":
                    card["trace"]["override_action"] = "暂缓。解除保护后再评估该方向。"
                    card["trace"]["params_badge"] = "未执行"
                    card["status_tag"] = "HOLD"
        strength = any(d.get(k) is not None for k in ("sq_rel", "dl_rel", "pc_rel", "floor_clean_rel", "imtp_rel"))
        jump = any(d.get(k) is not None for k in ("rsi_mod", "dj30_rsi_ft", "eur", "sdi_10_pct", "cmj_h_cm"))
        if not protected and not has_base and not (strength and jump):
            for card in diff_cards:
                card["trace"]["override_action"] = "只记录已测表现，补齐力量和跳跃测试后再排课。"
                card["trace"]["params_badge"] = "待补测"
                card["status_tag"] = "HOLD"

        prop_ratios, prop_slots = _compile_plan("proposed")
        conf_ratios, conf_slots = _compile_plan("confirmed")
        return _finalize_prescription(
            prop_ratios, prop_slots, conf_ratios, conf_slots, diff_cards, tier, rd, input_fingerprint
        )

    if tier == "L3":
        l3_is_hold = bool(protected or rd["light"] == "RED")
        add_card(
            "L3_READINESS_SCALE",
            "P0" if l3_is_hold else "P2",
            "L3 · 保留原周期分型",
            "READINESS",
            f"CMJ mRSI={d['rsi_mod']}",
            monitor["note"] if has_base else "无固定基线，贝叶斯模型仅供辅助",
            "单次测量不能用于伤病诊断。",
            None,
            "当周原计划",
            "暂停高负荷，先复核" if protected else f"容量 ×{rd['volume_coeff']:.2f}，强度 ×{rd['intensity_coeff']:.2f}",
            rd["light_label"],
            "veto" if rd["light"] == "RED" else "normal",
            card_kind="mandatory_hold" if l3_is_hold else "actionable",
        )
        return finish()

    # -----------------------------------------------------------------------
    # P0-1: Safety / Braking / Asymmetry / Mahalanobis Veto Gate (HIGHEST!)
    # -----------------------------------------------------------------------
    p0_veto = protected
    if p0_veto:
        trigger_str = "；".join(gate_a["reasons"][:2]) or f["today_label"]
        dev_str = " / ".join(f["trace"]) if f["today"] == "WHITE" else trigger_str
        add_card(
            rule_id="P0_SAFETY_VETO",
            level="P0",
            title="P0-1 缓冲失稳与双侧代偿熔断（最高一票否决权）",
            status_tag="VETO OVERRIDE",
            trigger_metric=trigger_str or "CMJ 当日保护",
            deviation_expr=dev_str,
            mechanism="异常结果需同协议复测，结合当前状况专业评估。",
            slot_id=None,
            original_action="原周模板",
            override_action="暂停高负荷及高冲击，复核后再安排。",
            params_badge="当日保护",
            severity="veto",
            card_kind="mandatory_hold",
        )
    elif gate_a["complete"] and not gate_a["warning"]:
        add_card(
            rule_id="P0_SAFETY_CLEAR",
            level="P0",
            title="P0-1 已测侧差与落地指标未触发限制",
            status_tag="GATE CLEARED",
            trigger_metric=f"TTS={d['tts_30_ms']}ms · 单腿失衡={d['ila_rsi_pct']}% · D_M²={gate_a['d_m2']}",
            deviation_expr=f"全部低于安全红线 (TTS≤1300ms, ILA≤15%, D_M²≤{gate_a['critical_99']})",
            mechanism="联合复核未触发警示，仍需遵守当日分组及专项限制。",
            slot_id=None,
            original_action="安全门控前置检查",
            override_action="按个人趋势和当前分组安排后续训练",
            params_badge="继续复核",
            severity="pass",
            card_kind="informational",
        )

    # -----------------------------------------------------------------------
    # P0-2: Bayesian Fatigue Gate
    # -----------------------------------------------------------------------
    if gate_b["triggered"] and not has_base and not protected:
        add_card(
            rule_id="P0_BAYES_FATIGUE",
            level="P0",
            title="P0-2 贝叶斯疲劳降量建议（高神经负荷减量 30%）",
            status_tag="FATIGUE CUT -30%",
            trigger_metric=f"模型分数 {gate_b['posterior_prob_pct']}% · Z 降幅 {gate_b['max_z_drop']:.2f}",
            deviation_expr="模型分数 >85% 或 Z 降幅 >1.5，使用项目原有经验参数。",
            mechanism="需要结合复测和主观状态由教练确认后执行。",
            slot_id=None,
            original_action="全周高神经负荷动作原定组数，VBT 掉速停组阈值 20%",
            override_action="全局高神经负荷动作（深蹲/高翻/跳深）总组数 ×0.70（削减 30%），VBT 掉速停组阈值收紧至 10%",
            params_badge="容量 ×0.70 · VBT 掉速≤10%即停",
            severity="warn",
            card_kind="actionable",
        )

    # -----------------------------------------------------------------------
    # P1: Force-Velocity / BCR / Anterior-Posterior Chain Redirection
    # -----------------------------------------------------------------------
    dsi = None if d["imtp_is_proxy"] else d.get("dsi")
    imtp = None if d["imtp_is_proxy"] else d.get("imtp_rel")
    sq = d.get("sq_rel")
    bcr = d.get("bcr")
    eta250 = d.get("eta_250")
    rfd = d.get("rfd_peak")
    apr = d.get("apr")
    hk = d.get("hk_ratio")
    snatch_kg = d.get("snatch_equiv_kg")

    _, imtp_eli_cut = standards.get_tier_pair("imtp_rel_measured", ref_sex)
    _, rfdi_eli_cut = standards.get_tier_pair("rfdi_pct", ref_sex)
    sdi_reg_cut, _ = standards.get_tier_pair("sdi_10_pct", ref_sex)
    ila_reg_cut, ila_eli_cut = standards.get_tier_pair("ila_rsi_pct", ref_sex)
    p0_veto = protected or gate_a["veto"]

    if (dsi is not None and dsi > .80) or (dsi is None and "TYPE_01" in triggered_codes):
        is_quad_weak = (hk is not None and hk > 1.30) or ("TYPE_13" in triggered_codes)
        main_ex = "前蹲 / 高杠深蹲 (Front/High-Bar Squat，补膝伸展链)" if is_quad_weak else "大重量后深蹲 + 1/4 超负荷蹲 (Cluster 簇组)"
        add_card(
            rule_id="P1_MAX_FORCE",
            level="P1",
            title="P1-1 最大产力底盘扩容（力量天花板受限）",
            status_tag="MAX FORCE +50%",
            trigger_metric=f"IMTP={imtp}BW · DSI={dsi} · 深蹲={sq}BW",
            deviation_expr="DSI >0.80 或缺少 DSI 时命中基础力量复核条件",
            mechanism="必须提升肌横截面积与最大高阈值运动单位募集上限，方能抬高动态爆发力绝对天花板。",
            slot_id="S1_MAIN_STR",
            original_action="高杠后深蹲 82% 1RM (4×5) + 常规徒手跳跃容量 25%",
            override_action=(
                f"{main_ex} @ 85%–92% 1RM (5×3 簇组 1+1+1，组间休 240s) + 六角杠硬拉 88% 1RM (4×3)；"
                "徒手快速跳跃容量削减 35%–50%"
            ),
            params_badge="最大力量权重→50% · 85–92% 1RM · 休240s",
            severity="add",
        )

        def _mut_p1_max(ratios_m, slots_m, veto_m, _ex=main_ex):
            if not veto_m:
                ratios_m["weights"] = {"max_strength": 50, "ballistic_olympic": 20, "plyometric": 15, "stability_aux": 15}
            slots_m["S1_MAIN_STR"]["exercise"] = _ex
            slots_m["S1_MAIN_STR"]["prescription"] = "85%–92% 1RM · 5×3 (Cluster 1+1+1) · 休 240s"
            slots_m["S1_MAIN_STR"]["override_note"] = "P1-1 最大力量底盘扩容"

        rule_mutations.append(("P1_MAX_FORCE", _mut_p1_max))

    elif (dsi is not None and dsi < .60) or (
        dsi is None and sex_known and imtp is not None and imtp >= imtp_eli_cut and eta250 is not None and eta250 < rfdi_eli_cut
    ):
        snatch_str = f"（高抓按 60% 折算≈{snatch_kg:.0f}kg 速度组）" if snatch_kg else ""
        add_card(
            rule_id="P1_IGNITION_RFD",
            level="P1",
            title="P1-2 250ms 早期点火速率与弹道转化重塑",
            status_tag="RFD & BALLISTIC",
            trigger_metric=f"IMTP={imtp}BW · DSI={dsi} · η250={eta250}% · RFD={rfd} N/s",
            deviation_expr=f"DSI <0.60，或缺少 DSI 时 IMTP ≥{imtp_eli_cut:g}BW 且 η250 <{rfdi_eli_cut:g}%",
            mechanism="结合峰值力与动作时长评估快速发力，峰值 RFD 不替代 0–100 ms RFD。",
            slot_id="S1_MAIN_STR",
            original_action="高杠后深蹲 82%–90% 1RM (4×5 慢速大重量)",
            override_action=(
                f"慢速大重量深蹲砍至 2×3 维持；主项覆写为悬挂式高翻 75%–82% 1RM (5×3){snatch_str} + "
                "VBT 快速向心跳蹲 (30%–55% 1RM, 平均速度 ≥ 0.85 m/s, 掉速 10% 即停) + "
                "克服式等长极限爆发拉 (4×3s, 口令：1秒内极限炸拉)"
            ),
            params_badge="弹道/奥举权重→45% · VBT≥0.85m/s · 掉速10%停",
            severity="add",
        )

        def _mut_p1_ign(ratios_m, slots_m, veto_m, _sn=snatch_str):
            if not veto_m:
                ratios_m["weights"] = {"max_strength": 15, "ballistic_olympic": 45, "plyometric": 25, "stability_aux": 15}
            slots_m["S1_MAIN_STR"]["exercise"] = "VBT 快速向心深蹲 / 负重蹲跳 (Ballistic VBT)"
            slots_m["S1_MAIN_STR"]["prescription"] = "45%–60% 1RM · 5×3 · 锚定 VBT ≥ 0.85 m/s · 掉速 10% 即停"
            slots_m["S1_MAIN_STR"]["override_note"] = "P1-2 点火与速度转化覆写"
            slots_m["S1_BALLISTIC"]["exercise"] = "悬挂式高翻 + 克服式等长拉 (Overcoming IMTP)"
            slots_m["S1_BALLISTIC"]["prescription"] = f"高翻 75%–82% 1RM 5×3{_sn} + 等长炸拉 4×3s"
            slots_m["S1_BALLISTIC"]["override_note"] = "P1-2 神经募集提速"

        rule_mutations.append(("P1_IGNITION_RFD", _mut_p1_ign))
    elif dsi is not None:
        add_card(
            "P1_MAINTAIN", "P1", "DSI 区间内", "MAINTAIN", f"DSI={dsi}",
            "0.60 ≤ DSI ≤ 0.80", "结合分组及个人监测结果安排。", None, "本周期主项",
            "保留当前力量与速度训练比例", "维持", "pass",
            card_kind="informational",
        )

    # P1-3: External Load Force Transfer (High DSI but low BCR)
    if (dsi is not None and dsi >= 0.72) and (bcr is not None and bcr < 0.58):
        add_card(
            rule_id="P1_BCR_TRANSFER",
            level="P1",
            title="P1-3 外负荷对抗传力补强（空身强但扛荷塌陷）",
            status_tag="BCR TRANSFER",
            trigger_metric=f"无负重 DSI={dsi} (≥0.72)，但悬挂高翻/深蹲 BCR={bcr} (<0.58)",
            deviation_expr="空身弹动优异，但外负荷杠铃三关节传导效率显著低于 0.62–0.70 均衡带",
            mechanism="躯干刚性与髋膝踝带负荷动量传递链存在泄漏，对抗状态下爆发力折损严重。",
            slot_id="S1_BALLISTIC",
            original_action="常规高翻技术组",
            override_action="中负荷挂膝高翻技术强化 (70%–78% 1RM, 5×3) + 重负荷农夫行走 & 抗旋转核心刚性支撑 (3×25m)",
            params_badge="挂膝高翻 + 重农夫行走 · 打通躯干传力",
            severity="warn",
        )

        def _mut_p1_bcr(_r, slots_m, _v):
            slots_m["S1_BALLISTIC"]["exercise"] = "挂膝高翻技术强化 + 重负荷农夫行走"
            slots_m["S1_BALLISTIC"]["prescription"] = "70%–78% 1RM 5×3 + 农夫行走 3×25m (强化躯干刚性)"
            slots_m["S1_BALLISTIC"]["override_note"] = "P1-3 外负荷传力强化"

        rule_mutations.append(("P1_BCR_TRANSFER", _mut_p1_bcr))

    # P1-4: Anterior-Posterior Torque Imbalance (TYPE_12 / TYPE_13) & Bilateral/Unilateral Balance (TYPE_09 / TYPE_10)
    if "TYPE_12" in triggered_codes:
        add_card(
            rule_id="P1_POSTERIOR_CHAIN",
            level="P1",
            title="P1-4 前强后弱纠偏（蹲:拉重配至 30:70）",
            status_tag="POSTERIOR 70%",
            trigger_metric=f"APR={apr} (>0.93) · SQ_rel={sq}BW · DL_rel={d['dl_rel']}BW",
            deviation_expr="膝主导股四头肌发力远高于后链伸髋力矩，冲刺高速段腘绳肌拉伤风险上升",
            mechanism="需大幅提升长肌长位髋铰链张力与高速离心抗过载能力，平衡前后动力链力矩。",
            slot_id="S2_HINGE",
            original_action="常规六角杠硬拉 4×4 (蹲:拉 50:50)",
            override_action="罗马尼亚硬拉 RDL (80% 4×5) + 北欧挺 Nordic (3×5 慢速离心) + 重雪橇水平推拉 (4×20m)",
            params_badge="蹲:拉→30:70 · 后链离心防拉伤",
            severity="warn",
        )

        def _mut_p1_post(ratios_m, slots_m, _v):
            ratios_m["squat"], ratios_m["hinge"] = 30, 70
            slots_m["S2_HINGE"]["exercise"] = "罗马尼亚硬拉 (RDL) + 北欧挺离心"
            slots_m["S2_HINGE"]["prescription"] = "RDL 80% 4×5 + Nordic 3×5 (3s离心)"
            slots_m["S2_HINGE"]["override_note"] = "P1-4 后链补强"

        rule_mutations.append(("P1_POSTERIOR_CHAIN", _mut_p1_post))
    elif "TYPE_13" in triggered_codes:
        add_card(
            rule_id="P1_ANTERIOR_QUAD",
            level="P1",
            title="P1-4 后强前弱纠偏（蹲:拉重配至 70:30）",
            status_tag="QUAD BRAKING 70%",
            trigger_metric=f"APR={apr} (<0.74) · H/K={hk} · DL_rel={d['dl_rel']}BW",
            deviation_expr="后链硬拉极强，但股四头肌深屈膝抗粘滞与高速离心制动冲量薄弱",
            mechanism="需强制躯干直立并增加膝关节伸展离心退让冲量，缓解急停变向时膝前侧剪切过载。",
            slot_id="S2_HINGE",
            original_action="常规硬拉主项 (蹲:拉 50:50)",
            override_action="前蹲 (Front Squat 80% 4×5, 3s离心) + 脚跟垫高斜板深蹲 (Cyclist Squat 3×8) + 单腿下台阶离心控制",
            params_badge="蹲:拉→70:30 · 3s匀速离心防髋代偿",
            severity="warn",
        )

        def _mut_p1_ant(ratios_m, slots_m, _v):
            ratios_m["squat"], ratios_m["hinge"] = 70, 30
            slots_m["S2_HINGE"]["exercise"] = "前蹲 (Front Squat) + 斜板深蹲离心"
            slots_m["S2_HINGE"]["prescription"] = "80% 1RM · 4×5 · 3s 匀速离心退让不后坐"
            slots_m["S2_HINGE"]["override_note"] = "P1-4 前链膝伸展补强"

        rule_mutations.append(("P1_ANTERIOR_QUAD", _mut_p1_ant))

    if (not p0_veto) and ("TYPE_09" in triggered_codes):
        add_card(
            rule_id="P1_UNILAT_COLLAPSE",
            level="P1",
            title="P1-5 双强单弱反转（双:单重配至 25:75）",
            status_tag="UNILATERAL 75%",
            trigger_metric=f"UBR_RSI={d['ubr_rsi']} · USR={d['usr']} · 单腿均触地={d['sl_ct_mean_ms']}ms",
            deviation_expr="双腿宽基底支撑优秀，但单腿承重冠状面锁髋与踝刚性严重坍塌",
            mechanism="主项全面单侧化并强化骨盆冠状面刚性，打通单脚起跳与变向切入传力。",
            slot_id="S2_UNILAT",
            original_action="常规保加利亚分腿蹲 3×6/侧",
            override_action="重负荷保加利亚分腿蹲 (等效 82% 4×5/侧) + 单腿蹬台零借力 + 20cm 单腿叉腰低箱快速反弹",
            params_badge="双:单→25:75 · 强制骨盆水平锁髋",
            severity="warn",
        )

        def _mut_p1_uni(ratios_m, slots_m, veto_m):
            if not veto_m:
                ratios_m["bilateral"], ratios_m["unilateral"] = 25, 75
            slots_m["S2_UNILAT"]["exercise"] = "重负荷保加利亚分腿蹲 + 髋锁等长抗旋转"
            slots_m["S2_UNILAT"]["prescription"] = "等效 82% · 4×5/侧 · 着地骨盆零侧倾"
            slots_m["S2_UNILAT"]["override_note"] = "P1-5 单侧刚性重塑"

        rule_mutations.append(("P1_UNILAT_COLLAPSE", _mut_p1_uni))
    elif (not p0_veto) and ("TYPE_10" in triggered_codes):
        add_card(
            rule_id="P1_BILAT_DEFICIT",
            level="P1",
            title="P1-5 高双侧赤字纠偏（双:单重配至 80:20）",
            status_tag="BILATERAL 80%",
            trigger_metric=f"BLD_H={d['bld_h_pct']}% (<-18%) · UBR_RSI={d['ubr_rsi']}",
            deviation_expr="左右单腿输出之和远超双腿，存在显著双侧皮层间神经抑制",
            mechanism="回归双侧复合大重量与双脚同步弹道跳，打通双侧皮层同步运动单位募集通道。",
            slot_id="S2_UNILAT",
            original_action="常规单侧辅助 3×6/侧",
            override_action="双侧同步跳深 + 双脚立定跳远衔接 (4×4) + 双侧大重量后蹲 88% 1RM",
            params_badge="双:单→80:20 · 消除双侧抑制",
            severity="add",
        )

        def _mut_p1_bil(ratios_m, slots_m, veto_m):
            if not veto_m:
                ratios_m["bilateral"], ratios_m["unilateral"] = 80, 20
            slots_m["S2_UNILAT"]["exercise"] = "双侧同步弹道跳衔接 + 单侧低量维持"
            slots_m["S2_UNILAT"]["prescription"] = "4×4 双脚同步跳远衔接 + 单侧分腿蹲 2×4/侧维持"
            slots_m["S2_UNILAT"]["override_note"] = "P1-5 双侧同步募集重塑"

        rule_mutations.append(("P1_BILAT_DEFICIT", _mut_p1_bil))

    # -----------------------------------------------------------------------
    # P2: Fast-SSC Box Height Lock, EUR Dead-Stop Pause SJ & Akimbo Stiffness
    # -----------------------------------------------------------------------
    gamma = d.get("gamma_dj")
    eur = d.get("eur")
    opt_box = box_curve["optimal_box_cm"]
    if not protected and (eur is not None or opt_box is not None):
        notes = []
        can_set_box = bool(opt_box is not None and gate_a["complete"] and f["today"] not in ("PENDING", "PURPLE"))
        if can_set_box:
            notes.append(f"实测候选中 FT/CT 最高的合格箱高为 {opt_box} cm。")
        else:
            notes.append("暂不推荐箱高，需至少两档完整实测和落地复核。")
        eur_outside = False
        if eur is not None:
            eur_lo, eur_hi = standards.get_tier_spec("eur", ref_sex)["regular"]
            eur_eli_lo, eur_eli_hi = standards.get_tier_spec("eur", ref_sex)["elite"]
            eur_outside = eur < eur_lo or eur > eur_hi
            notes.append(
                f"EUR 偏高（>{eur_hi:g}，超出平衡区间），侧重静蹲起始力量与动作幅度核查，可评估停顿蹲。" if eur > eur_hi
                else f"EUR 偏低（<{eur_lo:g}），逐步发展快速转换与反应力量。" if eur < eur_lo
                else f"EUR 处于理想平衡区 {eur_eli_lo:g}–{eur_eli_hi:g}，维持当前训练方向。" if eur_eli_lo <= eur <= eur_eli_hi
                else f"EUR 处于合理平衡区 {eur_lo:g}–{eur_hi:g}，结合绝对高度维持当前训练方向。"
            )
        p2_kind = "actionable" if (can_set_box or eur_outside) else "informational"
        add_card(
            "P2_MICRO_PARAMS", "P2", "箱高与离心利用率", "DJ / EUR",
            f"Γ={gamma} · EUR={eur}", "EUR 平衡区间（非越高越好）",
            "单次比值需结合 SJ 与 CMJ 绝对高度解读。", "S1_PLYO_HIGH", "原周期安排",
            " ".join(notes), "仅比较同协议", "normal" if p2_kind == "actionable" else "pass",
            card_kind=p2_kind,
        )
        if can_set_box:
            def _mut_p2_box(_r, slots_m, _v, _box=opt_box):
                slots_m["S1_PLYO_HIGH"].update(
                    exercise=f"{_box} cm 跌落跳",
                    prescription="同协议复测，触地 ≤250 ms，结合当周负荷确定组次。",
                    override_note="实测候选",
                )

            rule_mutations.append(("P2_MICRO_PARAMS", _mut_p2_box))

    # -----------------------------------------------------------------------
    # P3: 10-Hop Akimbo Repeat-Stiffness Cluster & Unilateral Maintenance
    # -----------------------------------------------------------------------
    sdi = d.get("sdi_10_pct")
    rfi = d.get("rfi_10_pct")
    k_inflect = d.get("hop10_inflection_k")
    if k_inflect and not p0_veto and ((sdi is not None and sdi > sdi_reg_cut) or (rfi is not None and rfi > 18.0) or ("TYPE_08" in triggered_codes)):
        cluster_reps = k_inflect - 1
        add_card(
            rule_id="P3_STIFFNESS_CLUSTER",
            level="P3",
            title=f"P3-1 连续反应刚度抗衰减补丁（拐点第 {k_inflect} 跳前截断簇组）",
            status_tag=f"CLUSTER {cluster_reps}×4",
            trigger_metric=f"十连跳叉腰 SDI₁₀={sdi}% · RFI₁₀={rfi}% · 刚度崩盘拐点=第 {k_inflect} 跳",
            deviation_expr=f"刚度衰减率 >{sdi_reg_cut:g}% 预警线，从第 {k_inflect} 跳起触地时间膨胀、垂直刚度雪崩漂移",
            mechanism="去摆臂条件下跟腱-小腿三头肌串联弹性元（SEC）刚性耐力不足，须在崩盘拐点前 1 跳截断组次并以短簇间歇维持高刚度刺激。",
            slot_id="S3_SSC_CONT",
            original_action="周五 30cm 连续跨栏跳 3×8 (长连续力竭跳)",
            override_action=(
                f"周二/周五课末注入去摆臂高刚度簇组 (Akimbo Stiffness Cluster)：每簇连续叉腰快速跳 {cluster_reps} 次 × 4 簇，"
                "簇间歇仅 12–15s（强制 CT<190ms）+ 大负荷比目鱼肌等长维持 (80% MVC × 35s × 4组)"
            ),
            params_badge=f"每簇 {cluster_reps} 次×4簇 · 簇间休12–15s · 比目鱼肌等长",
            severity="warn",
        )

        def _mut_p3_stiff(_r, slots_m, veto_m, _cr=cluster_reps, _ki=k_inflect):
            if not veto_m:
                slots_m["S3_SSC_CONT"]["exercise"] = f"去摆臂高刚度簇组 ({_cr}次×4簇) + 比目鱼肌等长"
                slots_m["S3_SSC_CONT"]["prescription"] = f"4×[{_cr}次叉腰快跳] 簇间休 12–15s (CT<190ms) + 坐姿提踵等长 4×35s"
                slots_m["S3_SSC_CONT"]["override_note"] = f"P3-1 拐点第{_ki}跳截断补丁"

        rule_mutations.append(("P3_STIFFNESS_CLUSTER", _mut_p3_stiff))
    elif (d["ila_rsi_pct"] is not None and d["ila_rsi_pct"] > ila_reg_cut) and not p0_veto:
        add_card(
            rule_id="P3_ASYM_WARN_COMP",
            level="P3",
            title=f"P3-2 单侧中度预警补偿（{d['weak_side']} +1 组）",
            status_tag=f"ASYM {ila_reg_cut:g}-15%",
            trigger_metric=f"单腿叉腰失衡 {d['ila_rsi_pct']}%（处于 {ila_reg_cut:g}%–15% 中度预警带）",
            deviation_expr="虽未触及 15% 熔断红线，但已出现明显单侧偏载趋势",
            mechanism=f"通过先练弱侧并追加 1 组离心控制与课前 MVIC 激活，将不对称度压回 ≤{ila_eli_cut:g}% 精英区。",
            slot_id="S2_UNILAT",
            original_action="常规保加利亚分腿蹲 3×6/侧",
            override_action=f"保加利亚分腿蹲先做{d['weak_side']}并额外 +1 组 (4×6)，课前弱侧臀中肌/比目鱼肌 MVIC 激活 4×5s",
            params_badge=f"{d['weak_side']} +1组 · 课前MVIC激活",
            severity="warn",
        )

        def _mut_p3_asym(_r, slots_m, veto_m, _ws=d["weak_side"]):
            if not veto_m:
                slots_m["S2_UNILAT"]["exercise"] = f"保加利亚分腿蹲（先做{_ws}）+ 课前弱侧 MVIC 激活"
                slots_m["S2_UNILAT"]["prescription"] = f"{_ws} 4×6 / 强侧 3×6 + 课前臀中肌/比目鱼肌 4×5s"
                slots_m["S2_UNILAT"]["override_note"] = f"P3-2 {_ws} +1组纠偏"

        rule_mutations.append(("P3_ASYM_WARN_COMP", _mut_p3_asym))
    elif sdi is not None and sdi <= sdi_reg_cut and not p0_veto:
        add_card(
            rule_id="P3_STIFFNESS_MAINT",
            level="P3",
            title="P3 连续刚度维持与周度监测",
            status_tag="MAINTENANCE",
            trigger_metric=f"十连跳 SDI₁₀={sdi}% · 单腿失衡={d['ila_rsi_pct']}%",
            deviation_expr=f"连续反应刚度衰减 ≤{sdi_reg_cut:g}% 且双侧对称受控",
            mechanism="精简冗余矫正容量，保留每周 2 组叉腰十连跳作为刚度基准监测与神经敏化刺激。",
            slot_id=None,
            original_action="常规连续跳跃辅助模块",
            override_action="保留叉腰低幅节律跳 2×10 (监控 SDI <14%) + 负重分腿弓步走 3×5/侧",
            params_badge="维持监控 · 释放主项恢复窗",
            severity="pass",
            card_kind="informational",
        )

    return finish()


def _finalize_prescription(
    proposed_ratios: dict[str, Any],
    proposed_slots: dict[str, dict[str, Any]],
    confirmed_ratios: dict[str, Any],
    confirmed_slots: dict[str, dict[str, Any]],
    diff_cards: list[dict[str, Any]],
    tier: str,
    gate_b: dict[str, Any],
    input_fingerprint: str,
) -> dict[str, Any]:
    actionable_cards = [c for c in diff_cards if c["actionable"]]
    act_n = len(actionable_cards)
    pending_count = sum(1 for c in actionable_cards if c["coach_decision"] == "pending")
    accepted_count = sum(1 for c in actionable_cards if c["coach_decision"] == "accepted")
    modified_count = sum(1 for c in actionable_cards if c["coach_decision"] == "modified")
    rejected_count = sum(1 for c in actionable_cards if c["coach_decision"] == "rejected")
    handled_count = accepted_count + modified_count + rejected_count
    handled_rate_pct = round(handled_count / act_n * 100.0, 1) if act_n > 0 else None
    acceptance_rate_pct = round(accepted_count / act_n * 100.0, 1) if act_n > 0 else None

    proposed_plan = list(proposed_slots.values())
    confirmed_plan = list(confirmed_slots.values())

    return {
        "rule_version": PRESCRIPTION_RULE_VERSION,
        "input_fingerprint": input_fingerprint,
        "final_weekly_plan_semantics": "confirmed_only_plus_mandatory_safety_holds",
        "modified_supported": False,
        "tier": tier,
        "baseline_ratios": {
            "bilateral": BASELINE_TEMPLATE["bilateral_ratio"],
            "unilateral": BASELINE_TEMPLATE["unilateral_ratio"],
            "squat": BASELINE_TEMPLATE["squat_ratio"],
            "hinge": BASELINE_TEMPLATE["hinge_ratio"],
            "weights": BASELINE_TEMPLATE["module_weights"],
        },
        "proposed_ratios": proposed_ratios,
        "confirmed_ratios": confirmed_ratios,
        "adjusted_ratios": confirmed_ratios,
        "diff_cards": diff_cards,
        "proposed_weekly_plan": proposed_plan,
        "confirmed_weekly_plan": confirmed_plan,
        "final_weekly_plan": confirmed_plan,
        "summary_counts": {
            "total_rules": len(diff_cards),
            "actionable_rules": act_n,
            "informational_rules": sum(1 for c in diff_cards if c["card_kind"] == "informational"),
            "mandatory_hold_rules": sum(1 for c in diff_cards if c["card_kind"] == "mandatory_hold"),
            "pending": pending_count,
            "accepted": accepted_count,
            "modified": modified_count,
            "rejected": rejected_count,
            "handled": handled_count,
            "handled_rate_pct": handled_rate_pct,
            "handled_rate_display": f"{handled_rate_pct:.1f}%" if handled_rate_pct is not None else "暂无数据",
            "acceptance_rate_pct": acceptance_rate_pct,
            "acceptance_rate_display": f"{acceptance_rate_pct:.1f}%" if acceptance_rate_pct is not None else "暂无数据",
            "modified_supported": False,
            "has_veto": any(
                c["severity"] == "veto" and (not c["overridable"] or c["coach_decision"] != "rejected")
                for c in diff_cards
            ),
        },
        "readiness_multipliers": {
            "volume_coeff": gate_b["volume_coeff"],
            "intensity_coeff": gate_b["intensity_coeff"],
        },
        "governance": {
            "named_confirmation_required": True,
            "revocation_supported": True,
            "actual_load_tracked_separately": True,
            "rtp_boundary_notice": RTP_CLINICAL_BOUNDARY_NOTICE,
            "uncalibrated_threshold_notice": "未校准项目参考线仅作为现场复核与教练确认依据，不替代人工决策或医疗判断。",
        },
    }

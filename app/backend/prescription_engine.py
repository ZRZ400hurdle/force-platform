"""
Deterministic Override State Machine (P0 -> P1 -> P2 -> P3)
& White-Box Attribution Trace Engine.

Strict architectural law:
- Zero LLM-generated training loads, sets, reps, or periodization.
- Every prescription override is generated deterministically from biomechanical rules,
  producing a JSON Diff patch over the Baseline Weekly Template with full evidence trace.
- Supports coach accept / reject overrides persisted to SQLite for rule tuning audit.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from . import standards
from .constants import BASELINE_TEMPLATE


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


def generate_prescription_diff(
    diagnosis: dict[str, Any],
    coach_decisions: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Applies P0 -> P1 -> P2 -> P3 conflict-arbitrated operators onto BASELINE_TEMPLATE.
    Returns:
      - ratio_shift: before/after bilateral:unilateral, squat:hinge, module weights
      - diff_cards: ordered list of White-Box Attribution Trace Diff Cards
      - final_weekly_plan: concrete weekly sessions with applied patches (honoring coach rejections)
      - l3_readiness_mode: volume/intensity multiplier output when in L3 tier
    """
    coach_decisions = coach_decisions or {}
    d = diagnosis["derived"]
    sex = standards.normalize_sex((diagnosis.get("normalized_input") or {}).get("sex", "male"))
    tier = diagnosis["tier"]["tier"]
    gate_a = diagnosis["gates"]["safety_mahalanobis"]
    gate_b = diagnosis["gates"]["bayesian_fatigue"]
    box_curve = diagnosis["box_curve"]
    triggered_codes = set(diagnosis["subtypes"]["triggered_codes"])

    # Mutable state initialized from canonical baseline template
    ratios = {
        "bilateral": BASELINE_TEMPLATE["bilateral_ratio"],
        "unilateral": BASELINE_TEMPLATE["unilateral_ratio"],
        "squat": BASELINE_TEMPLATE["squat_ratio"],
        "hinge": BASELINE_TEMPLATE["hinge_ratio"],
        "weights": dict(BASELINE_TEMPLATE["module_weights"]),
    }
    plan_slots = {s["id"]: copy.deepcopy(s) for s in BASELINE_TEMPLATE["weekly_sessions"]}
    diff_cards: list[dict[str, Any]] = []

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
    ) -> None:
        decision = coach_decisions.get(rule_id, {"status": "accepted", "reason": ""})
        diff_cards.append({
            "rule_id": rule_id,
            "level": level,
            "title": title,
            "status_tag": status_tag,
            "severity": severity,
            "trace": {
                "trigger_metric": trigger_metric.replace("None", "—"),
                "deviation_expr": deviation_expr.replace("None", "—"),
                "mechanism": mechanism.replace("None", "—"),
                "original_action": original_action.replace("None", "—"),
                "override_action": override_action.replace("None", "—"),
                "params_badge": params_badge.replace("None", "—"),
            },
            "slot_id": slot_id,
            "coach_decision": decision["status"],
            "coach_reason": decision.get("reason", ""),
        })

    f = diagnosis["standards"]
    monitor = f["monitoring"]
    rd = diagnosis["readiness"]
    has_base = monitor["baseline"] is not None
    protected = rd["light"] == "RED" or gate_a["veto"] or f["today"] == "WHITE"
    if not diagnosis["dirty_data_gate"]["passed"]:
        add_card("P0_INVALID", "P0", "请核对数据后复测", "INVALID", "输入校验",
                 " / ".join(e["message"] for e in diagnosis["dirty_data_gate"]["errors"]),
                 "当前数据不适合生成训练计划。", None, "原模板", "暂不排课", "复核", "veto")
        return _finalize_prescription(ratios, {}, diff_cards, tier, rd)

    if f["basketball"] or monitor["flag"] != "INSUFFICIENT" or monitor["asym_alert"]:
        phase = f["phase"]
        add_card("CMJ_FRAMEWORK", "P0" if protected or monitor["flag"] in ("ORANGE", "YELLOW") else "P2",
                 f"CMJ 分组 · {f['label']} / 当日 {f['today_label']}", monitor["flag"],
                 f"mRSI {d['rsi_mod']} · EPF {d['cmj_epf_bw']} BW · 峰功率 {d['cmj_peak_power_w_kg']} W/kg",
                 "。".join(f["trace"]), f"{monitor['note']}。{phase['quartile'] or ''} {phase['quadrant'] or phase['note']}",
                 None, "按原周期计划", " ".join(f["actions"]) or monitor["note"],
                 f"个人基线 {monitor['baseline'] or '待测'} · {monitor['flag']}", "veto" if protected else "warn" if rd["light"] != "GREEN" else "pass")

    def finish():
        # Resolve the daily restriction last, including L3. A lower-priority
        # strength/plyometric suggestion must never restore a protected slot.
        if protected:
            for slot in plan_slots.values():
                slot.update(exercise="暂缓原负荷 · 复核后安排", sets=0,
                            prescription="暂停高冲击和双侧大负荷，复测后由教练与专业人员确认。",
                            override_note="当日保护优先")
            for card in diff_cards:
                if card["level"] != "P0":
                    card["trace"]["override_action"] = "暂缓。解除保护后再评估该方向。"
                    card["trace"]["params_badge"] = "未执行"
                    card["status_tag"] = "HOLD"
        else:
            use_cmj = coach_decisions.get("CMJ_FRAMEWORK", {}).get("status") != "rejected"
            if f["today"] == "PURPLE" and use_cmj:
                for key in ("S1_PLYO_HIGH", "S3_SSC_CONT"):
                    plan_slots[key].update(exercise="低冲击制动控制", prescription="分腿蹲等长停顿，复测后再提高速度。",
                                           override_note="紫组 · 离心控制", is_high_neural=False)
            else:
                for key in ("S1_PLYO_HIGH", "S3_SSC_CONT"):
                    needs_review = f["today"] == "PENDING" or not gate_a["complete"]
                    if needs_review or (key == "S1_PLYO_HIGH" and not box_curve["optimal_box_cm"]):
                        plan_slots[key].update(exercise="待复核", prescription="补测制动、落地控制及相应箱高后再安排高冲击。",
                                               sets=0, override_note="测试不完整")
            # Keep the main exercise count consistent even without a volume adjustment.
            for slot in plan_slots.values():
                match = re.search(r"(?<![\d.])(\d+)×", slot["prescription"])
                if match and slot["sets"]:
                    slot["sets"] = int(match[1])
            scaling_rule = "CMJ_FRAMEWORK" if has_base else "L3_READINESS_SCALE" if tier == "L3" else "P0_BAYES_FATIGUE"
            if rd["volume_coeff"] != 1 and coach_decisions.get(scaling_rule, {}).get("status") != "rejected":
                _scale_weekly_sets(plan_slots.values(), rd["volume_coeff"])
            if use_cmj and f["phase"]["quadrant"] and f["today"] in ("PURPLE", "GOLD"):
                slot = plan_slots["S1_MAIN_STR"]
                slot["prescription"] += f" · 分段重点（{f['phase']['quadrant']}）{f['actions'][-1]}"
        # Do not turn an isolated result into a full default lifting week.
        # The existing monitored-baseline protocol keeps its own scaling rules.
        strength = any(d.get(k) is not None for k in ("sq_rel", "dl_rel", "pc_rel", "floor_clean_rel", "imtp_rel"))
        jump = any(d.get(k) is not None for k in ("rsi_mod", "dj30_rsi_ft", "eur", "sdi_10_pct", "cmj_h_cm"))
        if not protected and not has_base and not (strength and jump):
            plan_slots.clear()
            for card in diff_cards:
                card["trace"]["override_action"] = "只记录已测表现，补齐力量和跳跃测试后再排课。"
                card["trace"]["params_badge"] = "待补测"
                card["status_tag"] = "HOLD"
        return _finalize_prescription(ratios, plan_slots, diff_cards, tier, rd)

    if tier == "L3":
        add_card("L3_READINESS_SCALE", "P0" if protected or rd["light"] == "RED" else "P2",
                 "L3 · 保留原周期分型", "READINESS", f"CMJ mRSI={d['rsi_mod']}",
                 monitor["note"] if has_base else "无固定基线，贝叶斯模型仅供辅助",
                 "单次测量不能用于伤病诊断。", None, "当周原计划",
                 "暂停高负荷，先复核" if protected else f"容量 ×{rd['volume_coeff']:.2f}，强度 ×{rd['intensity_coeff']:.2f}",
                 rd["light_label"], "veto" if rd["light"] == "RED" else "normal")
        return finish()

    # -----------------------------------------------------------------------
    # P0-1: Safety / Braking / Asymmetry / Mahalanobis Veto Gate (HIGHEST!)
    # -----------------------------------------------------------------------
    p0_veto = protected
    if p0_veto:
        ratios["bilateral"], ratios["unilateral"] = 30, 70
        ratios["weights"] = {"max_strength": 30, "ballistic_olympic": 15, "plyometric": 15, "stability_aux": 40}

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
            slot_id=None, original_action="原周模板", override_action="暂停高负荷及高冲击，复核后再安排。",
            params_badge="当日保护", severity="veto",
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
        )

    # -----------------------------------------------------------------------
    # P0-2: Bayesian True-Fatigue Gate
    # -----------------------------------------------------------------------
    if gate_b["triggered"] and not has_base and not protected:
        add_card(
            rule_id="P0_BAYES_FATIGUE",
            level="P0",
            title="P0-2 贝叶斯真疲劳熔断（高神经负荷砍量 30%）",
            status_tag="FATIGUE CUT -30%",
            trigger_metric=f"模型概率 {gate_b['posterior_prob_pct']}% · Z 降幅 {gate_b['max_z_drop']:.2f}",
            deviation_expr="模型概率 >85% 或 Z 降幅 >1.5，使用项目原有经验参数。",
            mechanism="需要结合复测和主观状态验证。",
            slot_id=None,
            original_action="全周高神经负荷动作原定组数，VBT 掉速停组阈值 20%",
            override_action="全局高神经负荷动作（深蹲/高翻/跳深）总组数 ×0.70（削减 30%），VBT 掉速停组阈值收紧至 10%",
            params_badge="容量 ×0.70 · VBT 掉速≤10%即停",
            severity="veto",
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

    _, imtp_eli_cut = standards.get_tier_pair("imtp_rel_measured", sex)
    _, rfdi_eli_cut = standards.get_tier_pair("rfdi_pct", sex)
    sdi_reg_cut, _ = standards.get_tier_pair("sdi_10_pct", sex)
    ila_reg_cut, ila_eli_cut = standards.get_tier_pair("ila_rsi_pct", sex)
    p0_veto = protected or gate_a["veto"]

    if (dsi is not None and dsi > .80) or (dsi is None and "TYPE_01" in triggered_codes):
        # P1-1: Expand Maximum Strength Ceiling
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
        if coach_decisions.get("P1_MAX_FORCE", {}).get("status") != "rejected":
            if not p0_veto:
                ratios["weights"] = {"max_strength": 50, "ballistic_olympic": 20, "plyometric": 15, "stability_aux": 15}
            plan_slots["S1_MAIN_STR"]["exercise"] = main_ex
            plan_slots["S1_MAIN_STR"]["prescription"] = "85%–92% 1RM · 5×3 (Cluster 1+1+1) · 休 240s"
            plan_slots["S1_MAIN_STR"]["override_note"] = "P1-1 最大力量底盘扩容"

    elif (dsi is not None and dsi < .60) or (dsi is None and imtp is not None and imtp >= imtp_eli_cut and eta250 is not None and eta250 < rfdi_eli_cut):
        # P1-2: 250ms Ignition & Ballistic Velocity Conversion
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
        if coach_decisions.get("P1_IGNITION_RFD", {}).get("status") != "rejected":
            if not p0_veto:
                ratios["weights"] = {"max_strength": 15, "ballistic_olympic": 45, "plyometric": 25, "stability_aux": 15}
            plan_slots["S1_MAIN_STR"]["exercise"] = "VBT 快速向心深蹲 / 负重蹲跳 (Ballistic VBT)"
            plan_slots["S1_MAIN_STR"]["prescription"] = "45%–60% 1RM · 5×3 · 锚定 VBT ≥ 0.85 m/s · 掉速 10% 即停"
            plan_slots["S1_MAIN_STR"]["override_note"] = "P1-2 点火与速度转化覆写"
            plan_slots["S1_BALLISTIC"]["exercise"] = "悬挂式高翻 + 克服式等长拉 (Overcoming IMTP)"
            plan_slots["S1_BALLISTIC"]["prescription"] = f"高翻 75%–82% 1RM 5×3{snatch_str} + 等长炸拉 4×3s"
            plan_slots["S1_BALLISTIC"]["override_note"] = "P1-2 神经募集提速"
    elif dsi is not None:
        add_card("P1_MAINTAIN", "P1", "DSI 区间内", "MAINTAIN", f"DSI={dsi}",
                 "0.60 ≤ DSI ≤ 0.80", "结合分组及个人监测结果安排。", None, "本周期主项",
                 "保留当前力量与速度训练比例", "维持", "pass")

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
        if coach_decisions.get("P1_BCR_TRANSFER", {}).get("status") != "rejected":
            plan_slots["S1_BALLISTIC"]["exercise"] = "挂膝高翻技术强化 + 重负荷农夫行走"
            plan_slots["S1_BALLISTIC"]["prescription"] = "70%–78% 1RM 5×3 + 农夫行走 3×25m (强化躯干刚性)"
            plan_slots["S1_BALLISTIC"]["override_note"] = "P1-3 外负荷传力强化"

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
        if coach_decisions.get("P1_POSTERIOR_CHAIN", {}).get("status") != "rejected":
            ratios["squat"], ratios["hinge"] = 30, 70
            plan_slots["S2_HINGE"]["exercise"] = "罗马尼亚硬拉 (RDL) + 北欧挺离心"
            plan_slots["S2_HINGE"]["prescription"] = "RDL 80% 4×5 + Nordic 3×5 (3s离心)"
            plan_slots["S2_HINGE"]["override_note"] = "P1-4 后链补强"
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
        if coach_decisions.get("P1_ANTERIOR_QUAD", {}).get("status") != "rejected":
            ratios["squat"], ratios["hinge"] = 70, 30
            plan_slots["S2_HINGE"]["exercise"] = "前蹲 (Front Squat) + 斜板深蹲离心"
            plan_slots["S2_HINGE"]["prescription"] = "80% 1RM · 4×5 · 3s 匀速离心退让不后坐"
            plan_slots["S2_HINGE"]["override_note"] = "P1-4 前链膝伸展补强"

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
        if coach_decisions.get("P1_UNILAT_COLLAPSE", {}).get("status") != "rejected":
            ratios["bilateral"], ratios["unilateral"] = 25, 75
            plan_slots["S2_UNILAT"]["exercise"] = "重负荷保加利亚分腿蹲 + 髋锁等长抗旋转"
            plan_slots["S2_UNILAT"]["prescription"] = "等效 82% · 4×5/侧 · 着地骨盆零侧倾"
            plan_slots["S2_UNILAT"]["override_note"] = "P1-5 单侧刚性重塑"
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
        if coach_decisions.get("P1_BILAT_DEFICIT", {}).get("status") != "rejected":
            ratios["bilateral"], ratios["unilateral"] = 80, 20
            plan_slots["S2_UNILAT"]["exercise"] = "双侧同步弹道跳衔接 + 单侧低量维持"
            plan_slots["S2_UNILAT"]["prescription"] = "4×4 双脚同步跳远衔接 + 单侧分腿蹲 2×4/侧维持"
            plan_slots["S2_UNILAT"]["override_note"] = "P1-5 双侧同步募集重塑"

    # -----------------------------------------------------------------------
    # P2: Fast-SSC Box Height Lock, EUR Dead-Stop Pause SJ & Akimbo Stiffness
    # -----------------------------------------------------------------------
    gamma = d.get("gamma_dj")
    eur = d.get("eur")
    opt_box = box_curve["optimal_box_cm"]
    if not protected and (eur is not None or opt_box is not None):
        notes = []
        if opt_box is not None and gate_a["complete"] and f["today"] not in ("PENDING", "PURPLE"):
            notes.append(f"实测候选中 FT/CT 最高的合格箱高为 {opt_box} cm。")
            if coach_decisions.get("P2_MICRO_PARAMS", {}).get("status") != "rejected":
                plan_slots["S1_PLYO_HIGH"].update(exercise=f"{opt_box} cm 跌落跳",
                    prescription="同协议复测，触地 ≤250 ms，结合当周负荷确定组次。", override_note="实测候选")
        else:
            notes.append("暂不推荐箱高，需至少两档完整实测和落地复核。")
        if eur is not None:
            eur_lo, eur_hi = standards.get_tier_spec("eur", sex)["regular"]
            eur_eli_lo, eur_eli_hi = standards.get_tier_spec("eur", sex)["elite"]
            notes.append(
                f"EUR 偏高（>{eur_hi:g}，超出平衡区间），侧重静蹲起始力量与动作幅度核查，可评估停顿蹲。" if eur > eur_hi
                else f"EUR 偏低（<{eur_lo:g}），逐步发展快速转换与反应力量。" if eur < eur_lo
                else f"EUR 处于理想平衡区 {eur_eli_lo:g}–{eur_eli_hi:g}，维持当前训练方向。" if eur_eli_lo <= eur <= eur_eli_hi
                else f"EUR 处于合理平衡区 {eur_lo:g}–{eur_hi:g}，结合绝对高度维持当前训练方向。"
            )
        add_card("P2_MICRO_PARAMS", "P2", "箱高与离心利用率", "DJ / EUR",
                 f"Γ={gamma} · EUR={eur}", "VALD 2024/25 EUR 平衡区间（非越高越好）",
                 "单次比值需结合 SJ 与 CMJ 绝对高度解读。", "S1_PLYO_HIGH", "原周期安排",
                 " ".join(notes), "仅比较同协议", "normal")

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
        if (not p0_veto) and coach_decisions.get("P3_STIFFNESS_CLUSTER", {}).get("status") != "rejected":
            plan_slots["S3_SSC_CONT"]["exercise"] = f"去摆臂高刚度簇组 ({cluster_reps}次×4簇) + 比目鱼肌等长"
            plan_slots["S3_SSC_CONT"]["prescription"] = f"4×[{cluster_reps}次叉腰快跳] 簇间休 12–15s (CT<190ms) + 坐姿提踵等长 4×35s"
            plan_slots["S3_SSC_CONT"]["override_note"] = f"P3-1 拐点第{k_inflect}跳截断补丁"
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
        if coach_decisions.get("P3_ASYM_WARN_COMP", {}).get("status") != "rejected":
            plan_slots["S2_UNILAT"]["exercise"] = f"保加利亚分腿蹲（先做{d['weak_side']}）+ 课前弱侧 MVIC 激活"
            plan_slots["S2_UNILAT"]["prescription"] = f"{d['weak_side']} 4×6 / 强侧 3×6 + 课前臀中肌/比目鱼肌 4×5s"
            plan_slots["S2_UNILAT"]["override_note"] = f"P3-2 {d['weak_side']} +1组纠偏"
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
        )

    return finish()


def _finalize_prescription(
    ratios: dict[str, Any],
    plan_slots: dict[str, dict[str, Any]],
    diff_cards: list[dict[str, Any]],
    tier: str,
    gate_b: dict[str, Any],
) -> dict[str, Any]:
    accepted_count = sum(1 for c in diff_cards if c["coach_decision"] == "accepted")
    rejected_count = sum(1 for c in diff_cards if c["coach_decision"] == "rejected")
    return {
        "tier": tier,
        "baseline_ratios": {
            "bilateral": BASELINE_TEMPLATE["bilateral_ratio"],
            "unilateral": BASELINE_TEMPLATE["unilateral_ratio"],
            "squat": BASELINE_TEMPLATE["squat_ratio"],
            "hinge": BASELINE_TEMPLATE["hinge_ratio"],
            "weights": BASELINE_TEMPLATE["module_weights"],
        },
        "adjusted_ratios": ratios,
        "diff_cards": diff_cards,
        "final_weekly_plan": list(plan_slots.values()),
        "summary_counts": {
            "total_rules": len(diff_cards),
            "accepted": accepted_count,
            "rejected": rejected_count,
            "has_veto": any(c["severity"] == "veto" and c["coach_decision"] != "rejected" for c in diff_cards),
        },
        "readiness_multipliers": {
            "volume_coeff": gate_b["volume_coeff"],
            "intensity_coeff": gate_b["intensity_coeff"],
        },
    }

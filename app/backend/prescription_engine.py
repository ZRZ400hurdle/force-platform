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
from typing import Any

from .constants import BASELINE_TEMPLATE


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
                "trigger_metric": trigger_metric,
                "deviation_expr": deviation_expr,
                "mechanism": mechanism,
                "original_action": original_action,
                "override_action": override_action,
                "params_badge": params_badge,
            },
            "slot_id": slot_id,
            "coach_decision": decision["status"],
            "coach_reason": decision.get("reason", ""),
        })

    # -----------------------------------------------------------------------
    # L3 High-Frequency Season Monitoring Mode (Freeze macro archetype!)
    # -----------------------------------------------------------------------
    if tier == "L3":
        vc = gate_b["volume_coeff"]
        ic = gate_b["intensity_coeff"]
        add_card(
            rule_id="L3_READINESS_SCALE",
            level="P0" if gate_b["triggered"] else "P2",
            title="L3 赛季高频就绪度微调（宏观定型冻结）",
            status_tag="READINESS SCALE",
            trigger_metric=f"CMJ-RSImod={d['rsi_mod']}, 贝叶斯真疲劳概率={gate_b['posterior_prob_pct']}%",
            deviation_expr=f"较近 4 周均值偏离 Z={gate_b['max_z_drop']:+.2f}σ（阈值 >85% 或 >1.5σ）",
            mechanism="L3 仅测 CMJ/十连跳，冻结宏观周期大框架，依据真疲劳后验概率确定性缩放当周神经容量与负荷强度。",
            slot_id=None,
            original_action="原周模板容量系数 1.00 × 强度系数 1.00",
            override_action=f"当周容量系数锁定 ×{vc:.2f}，强度系数锁定 ×{ic:.2f}（高神经组数按比例增减）",
            params_badge=f"容量 ×{vc:.2f} · 强度 ×{ic:.2f}",
            severity="veto" if gate_b["triggered"] else "add",
        )
        # Apply scaling to high-neural slots
        for s in plan_slots.values():
            if s["is_high_neural"]:
                new_sets = max(2, int(round(s["sets"] * vc)))
                s["override_note"] = f"L3 容量缩放：{s['sets']}组 → {new_sets}组 (强度×{ic:.2f})"
                s["sets"] = new_sets

        return _finalize_prescription(ratios, plan_slots, diff_cards, tier, gate_b)

    # -----------------------------------------------------------------------
    # P0-1: Safety / Braking / Asymmetry / Mahalanobis Veto Gate (HIGHEST!)
    # -----------------------------------------------------------------------
    p0_veto = gate_a["veto"]
    if p0_veto:
        weak = d["weak_side"]
        ratios["bilateral"], ratios["unilateral"] = 30, 70
        ratios["weights"] = {"max_strength": 30, "ballistic_olympic": 15, "plyometric": 15, "stability_aux": 40}

        trigger_str = "；".join(gate_a["reasons"][:2])
        dev_str = (
            f"TTS={d['tts_30_ms']}ms (>1300ms) / 单腿失衡={d['ila_rsi_pct']}% (>15%) / "
            f"马氏距离 D_M²={gate_a['d_m2']} (χ²₀.₉₉={gate_a['critical_99']}, p={gate_a['p_value']})"
        )
        add_card(
            rule_id="P0_SAFETY_VETO",
            level="P0",
            title="P0-1 缓冲失稳与双侧代偿熔断（最高一票否决权）",
            status_tag="VETO OVERRIDE",
            trigger_metric=trigger_str,
            deviation_expr=dev_str,
            mechanism=(
                "落地减速能量耗散异常或单侧快速 SSC 严重偏载（含多指标联合马氏距离偏离健康椭球），"
                "强行执行高箱跳深与单腿连跳将导致 ACL/跟腱被动过载。"
            ),
            slot_id="S1_PLYO_HIGH",
            original_action="45cm 高箱跳深 (4×5) & 周五单腿连续跨步跳 (3×8)",
            override_action=(
                f"30cm 跳箱双起单落静默刹停定帧 (Box Jump / Drop Stick Landing 稳停3s, 3×5/侧) + "
                f"{weak}优先慢速离心分腿蹲 (4s离心下放, 弱侧额外+1组, 4×6)"
            ),
            params_badge="双:单→30:70 · 高冲击增强式归零 · 稳停<1.0s晋级",
            severity="veto",
        )
        if coach_decisions.get("P0_SAFETY_VETO", {}).get("status") != "rejected":
            plan_slots["S1_PLYO_HIGH"]["exercise"] = "30cm 跳箱缓冲静默刹停 (Stick Landing)"
            plan_slots["S1_PLYO_HIGH"]["prescription"] = "3×5/侧 · 落地 <1.0s 完全静止维持 3s · 弱侧先做"
            plan_slots["S1_PLYO_HIGH"]["override_note"] = "P0-1 安全熔断覆写"
            plan_slots["S3_SSC_CONT"]["exercise"] = f"{weak}优先单侧离心退让控制 + 低幅踝稳态"
            plan_slots["S3_SSC_CONT"]["prescription"] = "4×6/侧 · 4s 匀速离心 · 禁用单腿连续跨步跳"
            plan_slots["S3_SSC_CONT"]["override_note"] = "P0-1 拦截高冲击单腿连跳"
    else:
        add_card(
            rule_id="P0_SAFETY_CLEAR",
            level="P0",
            title="P0-1 安全门控校验通过（放行高刚度冲击）",
            status_tag="GATE CLEARED",
            trigger_metric=f"TTS={d['tts_30_ms']}ms · 单腿失衡={d['ila_rsi_pct']}% · D_M²={gate_a['d_m2']}",
            deviation_expr=f"全部低于安全红线 (TTS≤1300ms, ILA≤15%, D_M²≤{gate_a['critical_99']})",
            mechanism="双侧制动冲量对称且动态落地本体控制稳健，允许按最优箱高执行高刚度快速 SSC 冲击负荷。",
            slot_id=None,
            original_action="安全门控前置检查",
            override_action="放行 P1–P3 进阶弹道与增强式模块，保持例行监控",
            params_badge="P0 绿灯放行",
            severity="pass",
        )

    # -----------------------------------------------------------------------
    # P0-2: Bayesian True-Fatigue Gate
    # -----------------------------------------------------------------------
    if gate_b["triggered"]:
        add_card(
            rule_id="P0_BAYES_FATIGUE",
            level="P0",
            title="P0-2 贝叶斯真疲劳熔断（高神经负荷砍量 30%）",
            status_tag="FATIGUE CUT -30%",
            trigger_metric=f"真疲劳后验概率 P={gate_b['posterior_prob_pct']}% (>85%), Z降幅={gate_b['max_z_drop']:.2f}σ",
            deviation_expr=f"CMJ-RSImod={d['rsi_mod']} 较个人近 4 周基线真实跌落超过最小有意义变化 SWC",
            mechanism="已剥离力台测量典型误差 TE，确认为真实中枢/外周神经肌肉疲劳，继续堆砌高神经负荷将触发过度训练。",
            slot_id=None,
            original_action="全周高神经负荷动作原定组数，VBT 掉速停组阈值 20%",
            override_action="全局高神经负荷动作（深蹲/高翻/跳深）总组数 ×0.70（削减 30%），VBT 掉速停组阈值收紧至 10%",
            params_badge="容量 ×0.70 · VBT 掉速≤10%即停",
            severity="veto",
        )
        if coach_decisions.get("P0_BAYES_FATIGUE", {}).get("status") != "rejected":
            for s in plan_slots.values():
                if s["is_high_neural"]:
                    orig_sets = s["sets"]
                    s["sets"] = max(2, int(round(orig_sets * 0.70)))
                    s["prescription"] = f"[疲劳砍量 {orig_sets}→{s['sets']}组] " + s["prescription"]

    # -----------------------------------------------------------------------
    # P1: Force-Velocity / BCR / Anterior-Posterior Chain Redirection
    # -----------------------------------------------------------------------
    dsi = d.get("dsi")
    imtp = d.get("imtp_rel")
    sq = d.get("sq_rel")
    bcr = d.get("bcr")
    eta250 = d.get("eta_250")
    rfd = d.get("rfd_peak")
    apr = d.get("apr")
    hk = d.get("hk_ratio")
    snatch_kg = d.get("snatch_equiv_kg")

    if (imtp is not None and imtp < 4.50) or (dsi is not None and dsi > 0.80) or ("TYPE_01" in triggered_codes) or ("TYPE_04" in triggered_codes):
        # P1-1: Expand Maximum Strength Ceiling
        if not p0_veto:
            ratios["weights"] = {"max_strength": 50, "ballistic_olympic": 20, "plyometric": 15, "stability_aux": 15}
        is_quad_weak = (hk is not None and hk > 1.30) or ("TYPE_13" in triggered_codes)
        main_ex = "前蹲 / 高杠深蹲 (Front/High-Bar Squat，补膝伸展链)" if is_quad_weak else "大重量后深蹲 + 1/4 超负荷蹲 (Cluster 簇组)"
        add_card(
            rule_id="P1_MAX_FORCE",
            level="P1",
            title="P1-1 最大产力底盘扩容（力量天花板受限）",
            status_tag="MAX FORCE +50%",
            trigger_metric=f"IMTP={imtp}BW (<4.5BW) · DSI={dsi} (>0.80) · 深蹲={sq}BW",
            deviation_expr=f"绝对产力底盘不足或神经募集已榨干至 {round((dsi or 0.82)*100)}%，继续堆砌徒手跳跃边际收益归零",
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
            plan_slots["S1_MAIN_STR"]["exercise"] = main_ex
            plan_slots["S1_MAIN_STR"]["prescription"] = "85%–92% 1RM · 5×3 (Cluster 1+1+1) · 休 240s"
            plan_slots["S1_MAIN_STR"]["override_note"] = "P1-1 最大力量底盘扩容"

    elif (dsi is not None and dsi < 0.60) or (imtp is not None and imtp >= 4.80 and ((eta250 is not None and eta250 < 80.0) or (rfd is not None and rfd < 12000.0))):
        # P1-2: 250ms Ignition & Ballistic Velocity Conversion
        if not p0_veto:
            ratios["weights"] = {"max_strength": 15, "ballistic_olympic": 45, "plyometric": 25, "stability_aux": 15}
        snatch_str = f"（高抓按 60% 折算≈{snatch_kg:.0f}kg 速度组）" if snatch_kg else ""
        add_card(
            rule_id="P1_IGNITION_RFD",
            level="P1",
            title="P1-2 250ms 早期点火速率与弹道转化重塑",
            status_tag="RFD & BALLISTIC",
            trigger_metric=f"IMTP={imtp}BW · DSI={dsi} · η250={eta250}% · RFD={rfd} N/s",
            deviation_expr="最大力量储备充沛，但 DSI < 0.60 或 250ms 未达 80% 峰值力标尺 / RFD < 12,000 N/s",
            mechanism="实战触地窗 <250ms 内运动单位点火速率迟缓，存在大量沉睡力量库存，需砍慢速大重量转弹道速度锚定。",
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
            plan_slots["S1_MAIN_STR"]["exercise"] = "VBT 快速向心深蹲 / 负重蹲跳 (Ballistic VBT)"
            plan_slots["S1_MAIN_STR"]["prescription"] = "45%–60% 1RM · 5×3 · 锚定 VBT ≥ 0.85 m/s · 掉速 10% 即停"
            plan_slots["S1_MAIN_STR"]["override_note"] = "P1-2 点火与速度转化覆写"
            plan_slots["S1_BALLISTIC"]["exercise"] = "悬挂式高翻 + 克服式等长拉 (Overcoming IMTP)"
            plan_slots["S1_BALLISTIC"]["prescription"] = f"高翻 75%–82% 1RM 5×3{snatch_str} + 等长炸拉 4×3s"
            plan_slots["S1_BALLISTIC"]["override_note"] = "P1-2 神经募集提速"
    else:
        # Balanced Force-Velocity Corridor -> French Contrast
        add_card(
            rule_id="P1_FRENCH_CONTRAST",
            level="P1",
            title="P1 力-速黄金走廊（0.60–0.80）· 法式对比复合强化",
            status_tag="FRENCH CONTRAST",
            trigger_metric=f"IMTP={imtp}BW · DSI={dsi} · BCR={bcr}",
            deviation_expr="落入 IMTP 4.5–6.0 BW 与 DSI 0.60–0.80 双黄金均衡走廊",
            mechanism="绝对产力与神经动用比例均衡，采用高张力+增强式+负重弹道+超速辅助四元法式对比组同步推高力-速曲线。",
            slot_id="S1_MAIN_STR",
            original_action="常规恒定负荷线性深蹲 4×5",
            override_action="法式对比组 [85%后深蹲×3 + 徒手全力CMJ×4 + 75%悬挂高翻×3 + 弹力带加速跳×4] × 3–4 轮（组间休 240s）",
            params_badge="法式对比 3–4 轮 · 全谱功率拉升",
            severity="pass",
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
        if coach_decisions.get("P1_BCR_TRANSFER", {}).get("status") != "rejected":
            plan_slots["S1_BALLISTIC"]["exercise"] = "挂膝高翻技术强化 + 重负荷农夫行走"
            plan_slots["S1_BALLISTIC"]["prescription"] = "70%–78% 1RM 5×3 + 农夫行走 3×25m (强化躯干刚性)"
            plan_slots["S1_BALLISTIC"]["override_note"] = "P1-3 外负荷传力强化"

    # P1-4: Anterior-Posterior Torque Imbalance (TYPE_12 / TYPE_13) & Bilateral/Unilateral Balance (TYPE_09 / TYPE_10)
    if "TYPE_12" in triggered_codes:
        ratios["squat"], ratios["hinge"] = 30, 70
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
            plan_slots["S2_HINGE"]["exercise"] = "罗马尼亚硬拉 (RDL) + 北欧挺离心"
            plan_slots["S2_HINGE"]["prescription"] = "RDL 80% 4×5 + Nordic 3×5 (3s离心)"
            plan_slots["S2_HINGE"]["override_note"] = "P1-4 后链补强"
    elif "TYPE_13" in triggered_codes:
        ratios["squat"], ratios["hinge"] = 70, 30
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
            plan_slots["S2_HINGE"]["exercise"] = "前蹲 (Front Squat) + 斜板深蹲离心"
            plan_slots["S2_HINGE"]["prescription"] = "80% 1RM · 4×5 · 3s 匀速离心退让不后坐"
            plan_slots["S2_HINGE"]["override_note"] = "P1-4 前链膝伸展补强"

    if (not p0_veto) and ("TYPE_09" in triggered_codes):
        ratios["bilateral"], ratios["unilateral"] = 25, 75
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
            plan_slots["S2_UNILAT"]["exercise"] = "重负荷保加利亚分腿蹲 + 髋锁等长抗旋转"
            plan_slots["S2_UNILAT"]["prescription"] = "等效 82% · 4×5/侧 · 着地骨盆零侧倾"
            plan_slots["S2_UNILAT"]["override_note"] = "P1-5 单侧刚性重塑"
    elif (not p0_veto) and ("TYPE_10" in triggered_codes):
        ratios["bilateral"], ratios["unilateral"] = 80, 20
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

    # -----------------------------------------------------------------------
    # P2: Fast-SSC Box Height Lock, EUR Dead-Stop Pause SJ & Akimbo Stiffness
    # -----------------------------------------------------------------------
    gamma = d.get("gamma_dj")
    eur = d.get("eur")
    opt_box = box_curve.get("optimal_box_cm", 30)

    p2_notes: list[str] = []
    if p0_veto:
        p2_notes.append("受 P0 熔断保护：高箱跳深全部暂停，仅保留弹力带减重低幅踝刚度激活 (CT<175ms)")
    elif gamma is not None and gamma < 0.90:
        p2_notes.append(f"高箱冲击屈服 (Γ={gamma:.2f} < 0.90)：本周跳深箱高物理锁死 ≤30cm，触地严控 ≤190ms")
        if coach_decisions.get("P2_MICRO_PARAMS", {}).get("status") != "rejected":
            plan_slots["S1_PLYO_HIGH"]["exercise"] = "30cm 跳箱极限快触地跌落跳 (Box Locked ≤30cm)"
            plan_slots["S1_PLYO_HIGH"]["prescription"] = "4×4 · 箱高锁死 30cm · 触地严格 < 190ms · 休 180s"
            plan_slots["S1_PLYO_HIGH"]["override_note"] = "P2-1 拐点箱高锁定"
    else:
        p2_notes.append(f"跳深拐点图锁定本周最优训练箱高 = {opt_box}cm（CT 严控 ≤200ms，目标 RSI ≥ {box_curve.get('optimal_rsi', 2.4):.2f}）")
        if coach_decisions.get("P2_MICRO_PARAMS", {}).get("status") != "rejected":
            plan_slots["S1_PLYO_HIGH"]["exercise"] = f"{opt_box}cm 最优拐点箱高跳深 (Optimal DJ)"
            plan_slots["S1_PLYO_HIGH"]["prescription"] = f"4×4 · 锁定最优箱高 {opt_box}cm · CT ≤ 200ms · 休 160s"
            plan_slots["S1_PLYO_HIGH"]["override_note"] = f"P2-1 拐点锁箱 {opt_box}cm"

    if eur is not None and eur > 1.18:
        p2_notes.append(f"EUR={eur:.2f} (>1.18 过度依赖反弓借力)：热身主项后强制插入底部静停 2s 叉腰无反弓蹲跳 (Pause SJ 4×4) + 安德森死点蹲")
    elif eur is not None and eur < 1.08:
        p2_notes.append(f"EUR={eur:.2f} (<1.08 慢速弹性失用)：增补全幅度深蹲与大幅度反向跳 (Deep-tier CMJ, 卸载窗 280–380ms)")
    elif "TYPE_06" in triggered_codes:
        p2_notes.append("慢蓄能青蛙型 (TTT>820ms/刚度偏低)：强化 15–25cm 极速直膝踝跳，口令「滚烫铁板，落地前勾脚尖锁踝」，CT<180ms")

    add_card(
        rule_id="P2_MICRO_PARAMS",
        level="P2",
        title="P2-1 微观执行参数注入（箱高拐点锁定 + SSC 策略纠偏）",
        status_tag=f"BOX {opt_box}CM · SSC",
        trigger_metric=f"Γ_DJ={gamma} · 最优箱高={opt_box}cm · EUR={eur} · CT30={d['dj30_ct_ms']}ms",
        deviation_expr=f"基于多箱高拐点曲线 (RSI达峰且 CT≤250ms) 与慢速离心利用率 EUR 精确写入动作备注",
        mechanism="把图表诊断出的个体力学阈值直接固化为周计划硬性执行约束（箱高/触地毫秒数/停顿秒数），消除教练凭感觉定高度。",
        slot_id="S1_PLYO_HIGH",
        original_action="通用 45cm 跳深 (无箱高与触地毫秒硬上限)",
        override_action="；".join(p2_notes),
        params_badge=f"锁定 {opt_box}cm · CT≤190–200ms" + (" · 插入2s Pause SJ" if (eur or 0) > 1.18 else ""),
        severity="warn" if (p0_veto or (gamma is not None and gamma < 0.90) or (eur is not None and eur > 1.18)) else "add",
    )

    # -----------------------------------------------------------------------
    # P3: 10-Hop Akimbo Repeat-Stiffness Cluster & Unilateral Maintenance
    # -----------------------------------------------------------------------
    sdi = d.get("sdi_10_pct")
    rfi = d.get("rfi_10_pct")
    k_inflect = d.get("hop10_inflection_k") or 6
    cluster_reps = max(4, min(7, k_inflect - 1))

    if (sdi is not None and sdi > 18.0) or (rfi is not None and rfi > 18.0) or ("TYPE_08" in triggered_codes):
        add_card(
            rule_id="P3_STIFFNESS_CLUSTER",
            level="P3",
            title=f"P3-1 连续反应刚度抗衰减补丁（拐点第 {k_inflect} 跳前截断簇组）",
            status_tag=f"CLUSTER {cluster_reps}×4",
            trigger_metric=f"十连跳叉腰 SDI₁₀={sdi}% · RFI₁₀={rfi}% · 刚度崩盘拐点=第 {k_inflect} 跳",
            deviation_expr=f"刚度衰减率 >18% 红线，从第 {k_inflect} 跳起触地时间膨胀、垂直刚度雪崩漂移",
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
    elif (d["ila_rsi_pct"] is not None and d["ila_rsi_pct"] > 10.0) and not p0_veto:
        add_card(
            rule_id="P3_ASYM_WARN_COMP",
            level="P3",
            title=f"P3-2 单侧中度预警补偿（{d['weak_side']} +1 组）",
            status_tag="ASYM 10-15%",
            trigger_metric=f"单腿叉腰失衡 {d['ila_rsi_pct']}%（处于 10%–15% 中度预警带）",
            deviation_expr="虽未触及 15% 熔断红线，但已出现明显单侧偏载趋势",
            mechanism="通过先练弱侧并追加 1 组离心控制与课前 MVIC 激活，将不对称度压回 <8% 安全区。",
            slot_id="S2_UNILAT",
            original_action="常规保加利亚分腿蹲 3×6/侧",
            override_action=f"保加利亚分腿蹲先做{d['weak_side']}并额外 +1 组 (4×6)，课前弱侧臀中肌/比目鱼肌 MVIC 激活 4×5s",
            params_badge=f"{d['weak_side']} +1组 · 课前MVIC激活",
            severity="warn",
        )
    else:
        add_card(
            rule_id="P3_STIFFNESS_MAINT",
            level="P3",
            title="P3 连续刚度维持与周度监测",
            status_tag="MAINTENANCE",
            trigger_metric=f"十连跳 SDI₁₀={sdi}% · 单腿失衡={d['ila_rsi_pct']}%",
            deviation_expr="连续反应刚度衰减 <18% 且双侧对称受控",
            mechanism="精简冗余矫正容量，保留每周 2 组叉腰十连跳作为刚度基准监测与神经敏化刺激。",
            slot_id=None,
            original_action="常规连续跳跃辅助模块",
            override_action="保留叉腰低幅节律跳 2×10 (监控 SDI <14%) + 负重分腿弓步走 3×5/侧",
            params_badge="维持监控 · 释放主项恢复窗",
            severity="pass",
        )

    return _finalize_prescription(ratios, plan_slots, diff_cards, tier, gate_b)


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

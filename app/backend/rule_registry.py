"""
Verifiable Rule & Benchmark Registry (P1-08).
Provides a single auditable source of truth for metric formulas, units, protocols,
population scope, comparison direction, boundary inclusivity, rule purpose
(`tier_reference` | `review_trigger` | `safety_hold` | `load_adjustment`),
provenance category (`device_definition` | `external_sample` | `team_target` | `project_assumption`),
and calibration evidence status.

Important Principle:
Official device documentation (e.g. VALD ForceDecks metric definitions) supports
metric definitions and formulas, NOT project-specific tier cutoffs unless a
verifiable normative table for the exact population is cited. Project-selected
cutoffs without a verifiable external norm table are explicitly labeled
"项目参考线，待校准".
"""

from __future__ import annotations

from copy import deepcopy
import math
from typing import Any

RULE_REGISTRY_VERSION = "fp-rules-2026.12.21-v08"

VALID_PURPOSES = {"tier_reference", "review_trigger", "safety_hold", "load_adjustment"}
VALID_SOURCE_CATEGORIES = {"device_definition", "external_sample", "team_target", "project_assumption"}
VALID_EVIDENCE_STATUS = {"verified_definition", "published_sample_context", "pending_calibration"}

# V08: Explicit 5-layer reference provenance taxonomy distinguishing personal baselines,
# team percentiles, published adapted norms, coach targets, and demo/illustrative lines.
VALID_REFERENCE_LAYERS = {
    "personal_baseline": "个人基线",
    "team_percentile": "队内分位",
    "published_adapted_norm": "公开适配常模",
    "coach_target": "教练目标",
    "demo_only": "演示/示意",
}


def _infer_reference_layer(raw: dict[str, Any]) -> str:
    explicit = raw.get("reference_layer")
    if explicit in VALID_REFERENCE_LAYERS:
        return str(explicit)
    if raw.get("purpose") == "load_adjustment" and "personal" in str(raw.get("metric_id", "")):
        return "personal_baseline"
    cat = raw.get("source_category")
    if cat == "external_sample":
        return "published_adapted_norm"
    if cat == "team_target":
        return "coach_target"
    return "coach_target"


def _status_label(source_category: str, evidence_status: str) -> str:
    if source_category == "project_assumption" or evidence_status == "pending_calibration":
        return "项目参考线，待校准"
    if source_category == "team_target":
        return "队内训练目标线，待本队校准"
    if evidence_status == "published_sample_context":
        return "公开文献样本区间（特定项目样本，非通用医学常模）"
    return "标准力学定义已核实"


_RAW_RULES: list[dict[str, Any]] = [
    {
        "metric_id": "cmj_h_cm",
        "label": "CMJ 双腿叉腰反向跳高度（冲量动量法）",
        "formula": "H_imp = v_TO^2 / (2 * g), v_TO = ∫(Fz_total - BW_N) dt / m",
        "unit": "cm",
        "protocol": "双腿叉腰静立 >=0.8s 后原地反向跳，冲量-动量法主高度",
        "population": "成年/青年竞技运动员（按男女分档，缺失性别不判档）",
        "direction": "higher_is_better",
        "bounds": {
            "male_regular": [38.0, 49.0],
            "male_elite": [49.0, 62.0],
            "female_regular": [29.5, 38.0],
            "female_elite": [38.0, 50.0],
        },
        "bounds_inclusive": "普通达标: value >= regular[0]；精英达标: value >= elite[0]（含边界值）",
        "purpose": "tier_reference",
        "source_category": "project_assumption",
        "citation_or_locator": "冲量-动量法公式见 Linthorne (2001) & ForceDecks Jump Height (Impulse-Momentum) 定义；38/49 cm 与 29.5/38 cm 分档为本项目设定的两档训练参考线，无单一公开跨项目常模原表",
        "evidence_status": "pending_calibration",
        "purpose_note": "仅用于同测法（冲量法对冲量法）下的能力水平横向参考，不跨腾空法混判。",
    },
    {
        "metric_id": "cmj_h_cm_ft",
        "label": "CMJ 双腿叉腰反向跳高度（腾空时间法）",
        "formula": "H_ft = g * t_flight^2 / 8",
        "unit": "cm",
        "protocol": "双腿叉腰反向跳，腾空时间法（屈髋收腿会高估高度）",
        "population": "成年/青年竞技运动员（按男女分档，缺失性别不判档）",
        "direction": "higher_is_better",
        "bounds": {
            "male_regular": [42.0, 54.0],
            "male_elite": [54.0, 68.0],
            "female_regular": [33.0, 43.0],
            "female_elite": [43.0, 56.0],
        },
        "bounds_inclusive": "普通达标: value >= regular[0]；精英达标: value >= elite[0]（含边界值）",
        "purpose": "tier_reference",
        "source_category": "project_assumption",
        "citation_or_locator": "腾空时间法公式 H = g*FT^2/8；两档阈值为本项目参考线，待按本队同协议样本校准",
        "evidence_status": "pending_calibration",
        "purpose_note": "仅在未提供冲量法高度且明确标注腾空法时使用，禁止与冲量法 SJ 配对计算 EUR。",
    },
    {
        "metric_id": "sj_h_cm",
        "label": "SJ 叉腰静蹲跳高度",
        "formula": "H_imp = v_TO^2 / (2 * g)（起跳前静止 >=0.8s 且无 >5%BW 反向预下沉）",
        "unit": "cm",
        "protocol": "半蹲静止停顿 2 秒后纯向心蹬伸起跳",
        "population": "成年/青年竞技运动员（按男女分档，缺失性别不判档）",
        "direction": "higher_is_better",
        "bounds": {
            "male_regular": [34.0, 44.0],
            "male_elite": [44.0, 57.0],
            "female_regular": [26.5, 34.0],
            "female_elite": [34.0, 45.0],
        },
        "bounds_inclusive": "普通达标: value >= regular[0]；精英达标: value >= elite[0]（含边界值）",
        "purpose": "tier_reference",
        "source_category": "project_assumption",
        "citation_or_locator": "SJ 动作质控参考练习协议（预下沉拦截）；34/44 cm 与 26.5/34 cm 两档分界为项目参考线，待校准",
        "evidence_status": "pending_calibration",
        "purpose_note": "若检出预下沉，SJ 降级为仅供观察或待复核，不参与正式 EUR 处方。",
    },
    {
        "metric_id": "imtp_rel",
        "label": "IMTP 等长中段拉相对总峰值力",
        "formula": "IMTP_rel = PF_gross_N / (bw_kg * 9.81)（若输入为净力须先加回 1.0 BW）",
        "unit": "BW",
        "protocol": "等长肌力架大腿中段拉，含体重的总峰值力口径",
        "population": "成年/青年竞技运动员（按男女分档，仅实测 IMTP 判档，深蹲回归代理不判档）",
        "direction": "higher_is_better",
        "bounds": {
            "male_regular": [3.80, 4.80],
            "male_elite": [4.80, 6.00],
            "female_regular": [3.05, 3.85],
            "female_elite": [3.85, 4.90],
        },
        "bounds_inclusive": "普通达标: value >= regular[0]；精英达标: value >= elite[0]（含边界值）",
        "purpose": "tier_reference",
        "source_category": "project_assumption",
        "citation_or_locator": "总峰值力与净力换算见 ForceDecks IMTP Gross/Net Peak Force 说明；3.80/4.80 BW 与 3.05/3.85 BW 为项目参考线，待校准",
        "evidence_status": "pending_calibration",
        "purpose_note": "深蹲回归估算的代理 IMTP 必须标注“代理估算”，不按实测 IMTP 分档。",
    },
    {
        "metric_id": "eur",
        "label": "离心弹性利用率 EUR (CMJ / SJ)",
        "formula": "EUR = H_CMJ / H_SJ（仅限叉腰 CMJ 与质控合格叉腰 SJ，且两者测高方法严格一致）",
        "unit": "",
        "protocol": "同日同协议（叉腰、同为冲量法或同为腾空法）CMJ 与合格 SJ 配对",
        "population": "性别无关发力特征结构比值（必须同时展示 CMJ 与 SJ 绝对跳高）",
        "direction": "target_window",
        "bounds": {
            "regular": [1.08, 1.30],
            "elite": [1.12, 1.25],
        },
        "bounds_inclusive": "平衡窗口: regular[0] <= value <= regular[1]；核心区间: elite[0] <= value <= elite[1]（含端点）",
        "purpose": "tier_reference",
        "source_category": "project_assumption",
        "citation_or_locator": "比值定义见 McGuigan et al. (2006) J Strength Cond Res & VALD EUR 概念说明；1.08–1.30 / 1.12–1.25 为项目参考窗口，待按专项样本校准",
        "evidence_status": "pending_calibration",
        "purpose_note": "中性发力特征参考而非“越大越优秀”。48/40=1.20 与 24/20=1.20 比值相同但绝对弹跳能力不同，单一比值不自动决定训练处方。",
    },
    {
        "metric_id": "dsi_measured",
        "label": "动态力量动用指数 DSI（实测 IMTP 口径）",
        "formula": "DSI = PF_CMJ_gross_N / PF_IMTP_gross_N",
        "unit": "",
        "protocol": "双腿叉腰 CMJ 向心/动态总峰值力 ÷ 实测 IMTP 总峰值力",
        "population": "具备实测双腿 CMJ 与实测 IMTP 的运动员（代理 IMTP 另列，不混入本条）",
        "direction": "target_window",
        "bounds": {
            "regular": [0.60, 0.80],
            "elite": [0.60, 0.80],
        },
        "bounds_inclusive": "均衡参考区间: 0.60 <= value <= 0.80（<0.60 提示速度/弹道发力动用偏低，>0.80 提示最大力量储备空间）",
        "purpose": "tier_reference",
        "source_category": "external_sample",
        "citation_or_locator": "Sheppard et al. (2011) J Sports Sci Med 10(4):659-665 & Comfort et al. (2018) DSI 0.60–0.80 训练方向参考",
        "evidence_status": "published_sample_context",
        "purpose_note": "必须同时展示 CMJ 峰值力与 IMTP 峰值力组成值；最终专项取向由教练结合专项需求决定。",
    },
    {
        "metric_id": "cmj_asym_ecc_tier",
        "label": "CMJ 离心制动冲量左右差（两档能力参考线）",
        "formula": "|I_L - I_R| / max(I_L, I_R) * 100%（总力冲量主口径，净冲量另列）",
        "unit": "%",
        "protocol": "双独立测力台同步采集叉腰 CMJ 制动阶段（最低速度点前）",
        "population": "双侧测力台有效试次（单板或含时间缺口试次不计算）",
        "direction": "lower_is_better",
        "bounds": {
            "regular": [0.0, 9.0],
            "elite": [0.0, 6.0],
        },
        "bounds_inclusive": "普通参考档: value <= 9.0%；精英参考档: value <= 6.0%（含边界值）",
        "purpose": "tier_reference",
        "source_category": "project_assumption",
        "citation_or_locator": "项目两档对称性训练参考线（9% / 6%），无医学诊断效力，待本队同协议重测信度校准",
        "evidence_status": "pending_calibration",
        "purpose_note": "用途为日常训练均衡度分档参考，与下方 >=10.0% 现场复核触发线和 >15.0% 高负荷保护线职责不同。",
    },
    {
        "metric_id": "cmj_asym_ecc_review",
        "label": "双侧冲量不对称（现场复核与高负荷保护触发线）",
        "formula": "|I_L - I_R| / max(I_L, I_R) * 100%",
        "unit": "%",
        "protocol": "双独立测力台同步采集跳跃制动/推进冲量",
        "population": "双侧测力台全部跳跃试次",
        "direction": "lower_is_better",
        "bounds": {
            "pass_lt": 10.0,
            "review_band": [10.0, 15.0],
            "safety_hold_gt": 15.0,
        },
        "bounds_inclusive": "通过: < 10.0%；必须复核: 10.0% <= value <= 15.0%（正好 10.0% 进入复核）；保护限制: value > 15.0%",
        "purpose": "review_trigger",
        "source_category": "project_assumption",
        "citation_or_locator": "工作台统一筛查与站位/归零复核线（<10% 通过、10%–15% 复核、>15% 限制高冲击），统一对齐 standards.evaluate 与 cross_inference.symmetry",
        "evidence_status": "pending_calibration",
        "purpose_note": "正好 10.0% 在所有模块统一归入“复核”区间，先核对双板零点、站位与既往症状，不代表高值侧或低值侧确诊伤病。",
    },
    {
        "metric_id": "cmj_asym_con_tier",
        "label": "CMJ 向心推进冲量左右差（两档能力参考线）",
        "formula": "|I_con_L - I_con_R| / max(I_con_L, I_con_R) * 100%",
        "unit": "%",
        "protocol": "双独立测力台同步采集叉腰 CMJ 向心蹬伸阶段",
        "population": "双侧测力台有效试次",
        "direction": "lower_is_better",
        "bounds": {
            "regular": [0.0, 9.0],
            "elite": [0.0, 5.0],
        },
        "bounds_inclusive": "普通参考档: value <= 9.0%；精英参考档: value <= 5.0%（含边界值）",
        "purpose": "tier_reference",
        "source_category": "project_assumption",
        "citation_or_locator": "项目两档推进对称性训练参考线（9% / 5%），待本队校准",
        "evidence_status": "pending_calibration",
        "purpose_note": "用于推进期双侧均衡参考；>=10.0% 触发站位与发力复核。",
    },
    {
        "metric_id": "tts_30_ms",
        "label": "30cm 单腿落地稳定时间 TTS",
        "formula": "从触地时刻至垂直反作用力首次连续 500ms 保持在 [0.95*BW, 1.05*BW] 的耗时（双侧取较慢侧）",
        "unit": "ms",
        "protocol": "30cm 跳箱单腿跳下稳住不动，末端须满足连续 500ms 稳态",
        "population": "全部运动项目（保护线不因性别放宽）",
        "direction": "lower_is_better",
        "bounds": {
            "regular": [400.0, 1150.0],
            "elite": [400.0, 930.0],
            "safety_hold_gt": 1300.0,
            "compound_hold": {"tts_gt_ms": 1150.0, "land_pf_bw_gt": 4.50},
        },
        "bounds_inclusive": "普通达标: value <= 1150 ms；精英达标: value <= 930 ms；高冲击保护限制: value > 1300 ms（或 >1150 ms 且落地峰值 >4.50 BW）",
        "purpose": "safety_hold",
        "source_category": "project_assumption",
        "citation_or_locator": "连续 500ms ±5%BW 稳态通道法（Colby et al. / 稳态包络定义）；930/1150/1300 ms 为项目配置保护线，待校准",
        "evidence_status": "pending_calibration",
        "purpose_note": "超过 1300 ms 触发配置的高冲击训练保护提示；末端未达 500ms 稳态按无效试跳拦截补测。",
    },
    {
        "metric_id": "dj30_rsi_ft",
        "label": "30cm 跌落跳反应力量指数 RSI (FT/CT)",
        "formula": "RSI_FT = t_flight / t_contact",
        "unit": "",
        "protocol": "30cm 跳箱双腿叉腰跌落跳（腾空时间 ÷ 触地时间口径）",
        "population": "成年/青年竞技运动员（按男女分档，缺失性别不判档）",
        "direction": "higher_is_better",
        "bounds": {
            "male_regular": [1.65, 2.45],
            "male_elite": [2.45, 3.35],
            "female_regular": [1.35, 2.02],
            "female_elite": [2.02, 2.85],
        },
        "bounds_inclusive": "普通达标: value >= regular[0]；精英达标: value >= elite[0]（含边界值）",
        "purpose": "tier_reference",
        "source_category": "project_assumption",
        "citation_or_locator": "FT/CT 公式见 Flanagan & Comyns (2008)；两档分界为项目参考线，待校准（禁止与 H/CT 口径直接混比）",
        "evidence_status": "pending_calibration",
        "purpose_note": "须同时核对触地时间 CT（>235 ms 偏慢，>300 ms 脱离快速牵张反射机制）。",
    },
    {
        "metric_id": "dj30_ct_ms",
        "label": "30cm 跌落跳触地时间 CT",
        "formula": "t_takeoff - t_touchdown",
        "unit": "ms",
        "protocol": "30cm 跳箱双腿叉腰快速反弹跳",
        "population": "全部运动项目",
        "direction": "lower_is_better",
        "bounds": {
            "regular": [130.0, 235.0],
            "elite": [130.0, 190.0],
            "review_gt": 300.0,
        },
        "bounds_inclusive": "普通达标: value <= 235 ms；精英达标: value <= 190 ms；动作机制复核: value > 300 ms",
        "purpose": "review_trigger",
        "source_category": "external_sample",
        "citation_or_locator": "快速 SSC <250 ms 生理边界参考 Schmidtbleicher (1992) & Flanagan (2008)；190/235/300 ms 为工作台分层线",
        "evidence_status": "published_sample_context",
        "purpose_note": "触地超过 300 ms 时提示检查起跳策略与箱高是否超出当前承受能力。",
    },
    {
        "metric_id": "cmj_ecc_rfd_100_kg",
        "label": "CMJ 制动前100ms固定窗相对发力率",
        "formula": "(Fz(t_brake_start + 0.100s) - Fz(t_brake_start)) / 0.100 / bw_kg（端点精确插值，窗口 <100ms 或含缺口置空）",
        "unit": "N/s/kg",
        "protocol": "双腿叉腰 CMJ，固定 0–100 ms 制动时间窗（严禁由整段 EDRFD 代填）",
        "population": "成年/青年竞技运动员（按男女分档，缺失性别不判档）",
        "direction": "higher_is_better",
        "bounds": {
            "male_regular": [85.0, 135.0],
            "male_elite": [135.0, 220.0],
            "female_regular": [68.0, 108.0],
            "female_elite": [108.0, 180.0],
        },
        "bounds_inclusive": "普通达标: value >= regular[0]；精英达标: value >= elite[0]（含边界值）",
        "purpose": "tier_reference",
        "source_category": "project_assumption",
        "citation_or_locator": "固定时窗端点线性插值斜率定义；85/135 与 68/108 N/s/kg 为项目参考线，待校准",
        "evidence_status": "pending_calibration",
        "purpose_note": "与整段平均制动发力率 cmj_edrfd_n_s_kg 物理定义不同，分别建档、独立选轴。",
    },
    {
        "metric_id": "cmj_edrfd_n_s_kg",
        "label": "CMJ 制动阶段平均发力率 EDRFD",
        "formula": "ΔFz_braking / Δt_braking / bw_kg（整段离心减速期平均斜率）",
        "unit": "N/s/kg",
        "protocol": "双腿叉腰 CMJ 整段离心制动期",
        "population": "成年/青年竞技运动员（按男女分档，缺失性别不判档）",
        "direction": "higher_is_better",
        "bounds": {
            "male_regular": [80.0, 125.0],
            "male_elite": [125.0, 200.0],
            "female_regular": [64.0, 100.0],
            "female_elite": [100.0, 165.0],
        },
        "bounds_inclusive": "普通达标: value >= regular[0]；精英达标: value >= elite[0]（含边界值）",
        "purpose": "tier_reference",
        "source_category": "project_assumption",
        "citation_or_locator": "整段离心减速 RFD 定义；80/125 与 64/100 N/s/kg 为项目参考线，待校准",
        "evidence_status": "pending_calibration",
        "purpose_note": "随受试者下蹲时长变化，不可替代 0–100 ms 固定时窗 RFD。",
    },
    {
        "metric_id": "imtp_rfd_fixed_windows",
        "label": "IMTP 固定时窗相对发力率 (0–100 / 150 / 200 / 250 ms)",
        "formula": "(Fz(t_onset + W) - Fz(t_onset)) / W / bw_kg, W ∈ {0.10, 0.15, 0.20, 0.25}s",
        "unit": "N/s/kg",
        "protocol": "IMTP 静立基线后发力起点精确插值，短窗不外推长窗",
        "population": "成年/青年竞技运动员（按男女分档，缺失性别不判档）",
        "direction": "higher_is_better",
        "bounds": {
            "100ms_male": [95.0, 150.0],
            "150ms_male": [80.0, 128.0],
            "200ms_male": [68.0, 110.0],
            "250ms_male": [58.0, 95.0],
        },
        "bounds_inclusive": "普通达标: value >= regular[0]；精英达标: value >= elite[0]（含边界值）",
        "purpose": "tier_reference",
        "source_category": "project_assumption",
        "citation_or_locator": "IMTP 时间窗发力率力学定义（Comfort et al. 2019 协议要求）；各时窗分档数值为项目参考线，待校准",
        "evidence_status": "pending_calibration",
        "purpose_note": "每个时间窗仅在该时窗完整且无时间缺口时计算，教练可按专项自由勾选雷达图轴。",
    },
    {
        "metric_id": "load_adjustment_personal_mrsi",
        "label": "同协议个人基线 mRSI 波动与负荷调整参考系数",
        "formula": "drop_pct = (1 - mRSI_today / mRSI_personal_baseline) * 100%",
        "unit": "%",
        "protocol": "严格同协议（同跳法、同测高方法、无体重漂移）个人标记基线对比",
        "population": "已建立同协议个人基线的运动员",
        "direction": "lower_is_better",
        "bounds": {
            "yellow_two_session_drop_gt_pct": 5.0,
            "orange_two_session_drop_gt_pct": 10.0,
            "red_drop_gt_pct": 15.0,
            "acute_single_drop_gt_pct": 10.0,
            "suggested_volume_multipliers": {"yellow": "0.80–0.85", "red": "暂停高冲击复核"},
        },
        "bounds_inclusive": "黄色观察: 连续两场 > 5.0%；橙色调整: 连续两场 > 10.0%；红色保护: 较基线 > 15.0% 或较上场急降 > 10.0%（严格大于）",
        "purpose": "load_adjustment",
        "source_category": "project_assumption",
        "citation_or_locator": "项目纵向监测规则与建议负荷系数，非医学疲劳确诊标准，待校准",
        "evidence_status": "pending_calibration",
        "purpose_note": "未经验证的联合统计分数（马氏距离、探索性贝叶斯分数）在生产模式仅提示现场复核，不单独触发强制停训或固定减量/加量。",
    },
]


def _enrich_rule(raw: dict[str, Any]) -> dict[str, Any]:
    assert raw["purpose"] in VALID_PURPOSES, raw["metric_id"]
    assert raw["source_category"] in VALID_SOURCE_CATEGORIES, raw["metric_id"]
    assert raw["evidence_status"] in VALID_EVIDENCE_STATUS, raw["metric_id"]
    item = deepcopy(raw)
    item["version"] = RULE_REGISTRY_VERSION
    item["evidence_status_label"] = _status_label(item["source_category"], item["evidence_status"])
    ref_layer = _infer_reference_layer(raw)
    is_calibrated = item["evidence_status"] == "verified_definition"
    item["reference_layer"] = ref_layer
    item["reference_layer_label"] = VALID_REFERENCE_LAYERS[ref_layer]
    item["provenance"] = {
        "quantitative_source": item["citation_or_locator"],
        "sample_n": item.get("sample_n"),
        "age_scope": item.get("age_scope", "未限定特定年龄段（按本队/专项复核）"),
        "sex_scope": item.get("sex_scope", "男/女分别登记；缺失性别不判档" if any("male" in str(k) for k in item.get("bounds", {})) else "不分性别"),
        "sport_level": item.get("sport_level", item.get("population", "通用竞技训练")),
        "protocol": item["protocol"],
        "device_scope": item.get("device_scope", "双板垂直测力台（跨设备对比需先行一致性验证）"),
        "estimated_date": item.get("estimated_date", "2026-12-21"),
        "direction": item["direction"],
        "version": RULE_REGISTRY_VERSION,
        "applicable_scope": item.get("applicable_scope", "训练观察与现场复核参考；非医学诊断标准"),
        "approver": item.get("approver", "pending_team_lead_calibration"),
        "calibrated": is_calibrated,
    }
    # V08: Uncalibrated reference lines MUST NOT unilaterally drive forced load cuts or health labels!
    item["drives_mandatory_load_change"] = False if not is_calibrated else (item["purpose"] == "safety_hold")
    item["drives_health_label"] = False
    return item


RULE_CATALOG: list[dict[str, Any]] = [_enrich_rule(r) for r in _RAW_RULES]
RULE_MAP: dict[str, dict[str, Any]] = {r["metric_id"]: r for r in RULE_CATALOG}


def list_rules(*, purpose: str | None = None) -> list[dict[str, Any]]:
    rows = deepcopy(RULE_CATALOG)
    if purpose:
        rows = [r for r in rows if r["purpose"] == purpose]
    return rows


def get_rule(metric_id: str) -> dict[str, Any] | None:
    r = RULE_MAP.get(metric_id)
    return deepcopy(r) if r else None


def evaluate_rule_value(
    metric_id: str,
    value: float | None,
    *,
    sex: str = "male",
) -> dict[str, Any]:
    """
    Deterministic boundary evaluator for automated verification across interior,
    exact boundary, exterior, and None inputs.
    """
    rule = RULE_MAP.get(metric_id)
    if rule is None:
        raise KeyError(f"Unknown rule metric_id: {metric_id}")
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return {
            "metric_id": metric_id,
            "status": "unmeasured",
            "purpose": rule["purpose"],
            "evidence_status_label": rule["evidence_status_label"],
        }
    v = float(value)
    b = rule["bounds"]
    if metric_id == "cmj_asym_ecc_review":
        av = abs(v)
        band = "pass" if av < b["pass_lt"] else ("review" if av <= b["review_band"][1] else "safety_hold")
        return {
            "metric_id": metric_id,
            "status": band,
            "purpose": rule["purpose"],
            "evidence_status_label": rule["evidence_status_label"],
        }
    if sex not in ("male", "female") and ("male_regular" in b or "female_regular" in b):
        return {
            "metric_id": metric_id,
            "status": "ungraded_missing_sex",
            "purpose": rule["purpose"],
            "evidence_status_label": rule["evidence_status_label"],
        }
    reg = b.get(f"{sex}_regular") or b.get("regular")
    eli = b.get(f"{sex}_elite") or b.get("elite")
    direction = rule["direction"]
    if direction == "higher_is_better" and reg and eli:
        st = "elite" if v >= eli[0] else ("regular" if v >= reg[0] else "below_regular")
    elif direction == "lower_is_better" and reg and eli:
        if "safety_hold_gt" in b and v > b["safety_hold_gt"]:
            st = "safety_hold"
        elif "review_gt" in b and v > b["review_gt"]:
            st = "review"
        else:
            st = "elite" if v <= eli[1] else ("regular" if v <= reg[1] else "above_regular")
    elif direction == "target_window" and reg and eli:
        if eli[0] <= v <= eli[1]:
            st = "ideal_window"
        elif reg[0] <= v <= reg[1]:
            st = "balanced_window"
        elif v < reg[0]:
            st = "below_window"
        else:
            st = "above_window"
    else:
        st = "recorded"
    return {
        "metric_id": metric_id,
        "status": st,
        "purpose": rule["purpose"],
        "evidence_status_label": rule["evidence_status_label"],
    }


def build_rule_snapshot(*, sex: str | None = None, operating_mode: str = "production") -> dict[str, Any]:
    """Compact auditable rule snapshot embedded in diagnosis and exported reports."""
    return {
        "registry_version": RULE_REGISTRY_VERSION,
        "operating_mode": operating_mode,
        "evaluated_sex": sex or "unknown",
        "purpose_definitions": {
            "tier_reference": "日常训练两档能力参考线（普通/精英），不代表伤病确诊或停训红线",
            "review_trigger": "现场复核触发线（如不对称 >=10.0%、DJ触地 >300ms），提示核对归零、站位或补测",
            "safety_hold": "已配置的高冲击训练保护线（如不对称 >15.0%、30cm落地TTS >1300ms）",
            "load_adjustment": "同协议个人基线纵向波动调整参考",
        },
        "reference_layers": dict(VALID_REFERENCE_LAYERS),
        "rules": [
            {
                "metric_id": r["metric_id"],
                "label": r["label"],
                "formula": r["formula"],
                "unit": r["unit"],
                "direction": r["direction"],
                "bounds": r["bounds"],
                "bounds_inclusive": r["bounds_inclusive"],
                "purpose": r["purpose"],
                "source_category": r["source_category"],
                "reference_layer": r["reference_layer"],
                "reference_layer_label": r["reference_layer_label"],
                "provenance": r["provenance"],
                "drives_mandatory_load_change": r["drives_mandatory_load_change"],
                "drives_health_label": r["drives_health_label"],
                "evidence_status": r["evidence_status"],
                "evidence_status_label": r["evidence_status_label"],
            }
            for r in RULE_CATALOG
        ],
    }

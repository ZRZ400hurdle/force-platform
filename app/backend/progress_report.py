"""
Longitudinal Athlete Progress & Regression Analysis Engine.

Compares multiple imported test sessions for the same athlete chronologically,
strictly respecting test-protocol matching (akimbo vs arms, impulse vs flight time),
excluding proxy/estimated/QC-invalid values from trend statistics, and classifying
changes using sports-science-grounded noise tolerances (typical error / SWC).

All coach-facing labels and narratives use plain Chinese free of academic acronyms.
"""

from __future__ import annotations

from datetime import date
import math
from typing import Any, Callable

from .history_filter import describe_sampling_strategies, is_metric_history_comparable
from .reliability_stats import evaluate_personal_change_with_uncertainty
from .standards import get_tier_pair, get_tier_spec, normalize_sex

_EUR_IDEAL_LO, _EUR_IDEAL_HI = get_tier_spec("eur")["elite"]
_RFDI_REG, _RFDI_ELI = get_tier_pair("rfdi_pct")
_DJ_CT_REG, _DJ_CT_ELI = get_tier_pair("dj30_ct_ms")
_SDI_REG, _ = get_tier_pair("sdi_10_pct")
_ASYM_REG, _ = get_tier_pair("cmj_asym_ecc_abs")
_TTS_REG, _ = get_tier_pair("tts_30_ms")
_TTS_ASYM_REG, _ = get_tier_pair("tts_asym_abs")

_PROGRESS_TO_TIER_KEY: dict[str, str] = {
    "cmj_h_cm": "cmj_h_cm",
    "rsi_mod": "rsi_mod",
    "sj_h_cm": "sj_h_cm",
    "eur": "eur",
    "imtp_rel": "imtp_rel_measured",
    "mcp_w_kg": "mcp_w_kg",
    "sq_rel": "sq_rel",
    "dl_rel": "dl_rel",
    "pc_rel": "pc_rel",
    "eta_250": "rfdi_pct",
    "dj30_rsi_ft": "dj30_rsi_ft",
    "dj30_ct_ms": "dj30_ct_ms",
    "sdi_10_pct": "sdi_10_pct",
    "cmj_asym_ecc_abs": "cmj_asym_ecc_abs",
    "cmj_asym_con_abs": "cmj_asym_con_abs",
    "ila_rsi_pct": "ila_rsi_pct",
    "sl_cmj_asym_pct": "sl_cmj_asym_pct",
    "tts_30_ms": "tts_30_ms",
    "tts_asym_abs": "tts_asym_abs",
}


def _benchmark_hint(metric_key: str, sex: str, unit: str, digits: int) -> str | None:
    tier_key = _PROGRESS_TO_TIER_KEY.get(metric_key)
    if not tier_key:
        return None
    has_sex_diff = tier_key in (
        "cmj_h_cm", "rsi_mod", "sj_h_cm", "imtp_rel_measured", "mcp_w_kg",
        "sq_rel", "dl_rel", "pc_rel", "dj30_rsi_ft",
    )
    if has_sex_diff and sex not in ("male", "female"):
        return "未分级，需补充性别资料"
    ref_sex = sex if sex in ("male", "female") else "male"
    spec = get_tier_spec(tier_key, ref_sex)
    if not spec:
        return None
    pol = spec["polarity"]
    reg = spec["regular"]
    eli = spec["elite"]
    u = _unit_display(unit)
    sex_tag = "女参考" if sex == "female" else "男参考"
    prefix = f"{sex_tag}：" if has_sex_diff else "统一参考："
    if pol == "window":
        return f"{prefix}理想 {_fmt_num(eli[0], digits)}–{_fmt_num(eli[1], digits)}{u} · 合理 {_fmt_num(reg[0], digits)}–{_fmt_num(reg[1], digits)}{u}"
    if pol == "lower":
        return f"{prefix}普通 ≤{_fmt_num(reg[1], digits)}{u} · 精英 ≤{_fmt_num(eli[1], digits)}{u}"
    return f"{prefix}普通 ≥{_fmt_num(reg[0], digits)}{u} · 精英 ≥{_fmt_num(eli[0], digits)}{u}"


CATEGORIES: list[dict[str, str]] = [
    {"key": "jump", "label": "弹跳爆发"},
    {"key": "strength", "label": "力量与功率"},
    {"key": "rebound", "label": "反弹与刚度"},
    {"key": "balance", "label": "均衡与落地"},
]


def _finite(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _side_text(signed_val: float | None, tol: float = 0.5) -> str | None:
    if signed_val is None:
        return None
    if abs(signed_val) <= tol:
        return "左右接近"
    return "左侧偏高" if signed_val > 0 else "右侧偏高"


def _fmt_num(val: float, digits: int) -> str:
    if digits <= 0:
        return str(int(round(val)))
    rounded = round(val, digits)
    if abs(rounded) < 10 ** (-digits - 1):
        rounded = 0.0
    text = f"{rounded:.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _unit_display(unit: str) -> str:
    if not unit:
        return ""
    if unit == "%":
        return "%"
    return f" {unit}"


def _delta_unit(unit: str) -> str:
    if unit == "%":
        return " 百分点"
    if not unit:
        return ""
    return f" {unit}"


def _format_value(val: float | None, digits: int, unit: str) -> str:
    if val is None:
        return "—"
    return f"{_fmt_num(val, digits)}{_unit_display(unit)}"


def _format_delta(delta: float, digits: int, unit: str) -> str:
    sign = "+" if delta > 0 else ""
    return f"{sign}{_fmt_num(delta, digits)}{_delta_unit(unit)}"


def _protocol_label(cmj_protocol: str | None, cmj_height_method: str | None) -> str:
    proto_map = {
        "akimbo": "叉腰下蹲跳",
        "arms": "摆臂下蹲跳",
        "single": "单脚下蹲跳",
        "unspecified": "下蹲跳",
    }
    method_map = {
        "impulse": "冲量法",
        "ft": "腾空法",
        "unspecified": "默认测高",
    }
    p = proto_map.get(cmj_protocol or "akimbo", "叉腰下蹲跳")
    m = method_map.get(cmj_height_method or "unspecified", "默认测高")
    return f"{p} · {m}"


def _resolve_ref_line(spec: dict[str, Any], sex: str) -> dict[str, Any] | None:
    base = spec.get("ref_line")
    if not base:
        return None
    key = spec["key"]
    if key == "eta_250":
        _, eli = get_tier_pair("rfdi_pct", sex)
        return {"value": eli, "label": f"参考线 {eli:g}%", "kind": "good"}
    if key == "dj30_ct_ms":
        reg, _ = get_tier_pair("dj30_ct_ms", sex)
        return {"value": reg, "label": f"普通参考线 {reg:g}ms", "kind": "warn"}
    return dict(base)


# ---------------------------------------------------------------------------
# Metric Extraction Helpers (strictly real measured values, zero imputation)
# ---------------------------------------------------------------------------
def _ext_plain(key: str) -> Callable[[dict[str, Any]], tuple[float | None, str | None]]:
    def _fn(row: dict[str, Any]) -> tuple[float | None, str | None]:
        return _finite(row.get(key)), None
    return _fn


def _ext_imtp(key: str) -> Callable[[dict[str, Any]], tuple[float | None, str | None]]:
    def _fn(row: dict[str, Any]) -> tuple[float | None, str | None]:
        if row.get("imtp_is_proxy"):
            return None, None
        return _finite(row.get(key)), None
    return _fn


def _ext_mcp(row: dict[str, Any]) -> tuple[float | None, str | None]:
    if row.get("mcp_is_est"):
        return None, None
    return _finite(row.get("mcp_w_kg")), None


def _ext_sj(row: dict[str, Any]) -> tuple[float | None, str | None]:
    qc = row.get("sj_qc_status")
    if qc and qc != "valid":
        return None, None
    return _finite(row.get("sj_h_cm")), None


def _ext_eur(row: dict[str, Any]) -> tuple[float | None, str | None]:
    qc = row.get("sj_qc_status")
    if qc and qc != "valid":
        return None, None
    return _finite(row.get("eur")), None


def _ext_tts(row: dict[str, Any]) -> tuple[float | None, str | None]:
    qc = row.get("tts_qc_status")
    if qc and qc != "valid":
        return None, None
    return _finite(row.get("tts_30_ms")), None


def _ext_abs_signed(key: str) -> Callable[[dict[str, Any]], tuple[float | None, str | None]]:
    def _fn(row: dict[str, Any]) -> tuple[float | None, str | None]:
        val = _finite(row.get(key))
        if val is None:
            return None, None
        return abs(val), _side_text(val)
    return _fn


def _ext_ila_rsi(row: dict[str, Any]) -> tuple[float | None, str | None]:
    val = _finite(row.get("ila_rsi_pct"))
    if val is None:
        return None, None
    signed = _finite(row.get("ila_rsi_signed"))
    return abs(val), _side_text(signed)


def _ext_sl_cmj_asym(row: dict[str, Any]) -> tuple[float | None, str | None]:
    val = _finite(row.get("sl_cmj_asym_pct"))
    if val is None:
        return None, None
    signed = _finite(row.get("sl_cmj_signed_pct"))
    return abs(val), _side_text(signed)


# ---------------------------------------------------------------------------
# Tracked Longitudinal Metrics Catalog (Sports-Science Bounded Tolerances)
# ---------------------------------------------------------------------------
METRIC_SPECS: list[dict[str, Any]] = [
    # --- 弹跳爆发 (Jump & Explosive) ---
    {
        "key": "cmj_h_cm",
        "category": "jump",
        "label": "双脚下蹲跳高",
        "short_label": "下蹲跳高",
        "unit": "cm",
        "digits": 1,
        "direction": "higher",
        "stable_tol": 1.0,
        "strong_tol": 2.0,
        "protocol_scope": "cmj_height",
        "priority": 1,
        "safety_critical": False,
        "extractor": _ext_plain("cmj_h_cm"),
        "action_up": "纵跳高度提升，说明爆发输出有进步，同时留意起跳用时是否保持紧凑。",
        "action_down": "跳高出现回落，建议结合近一周训练量排查下肢疲劳或动作节奏变慢。",
    },
    {
        "key": "rsi_mod",
        "category": "jump",
        "label": "起跳效率",
        "short_label": "起跳效率",
        "unit": "m/s",
        "digits": 2,
        "direction": "higher",
        "stable_tol": 0.03,
        "strong_tol": 0.06,
        "protocol_scope": "cmj_height",
        "priority": 2,
        "safety_critical": False,
        "extractor": _ext_plain("rsi_mod"),
        "action_up": "同样时间内跳得更高，起跳节奏与快速发力转化向好。",
        "action_down": "起跳效率走低，往往比跳高本身更早反映神经肌肉疲劳，建议核查恢复情况。",
    },
    {
        "key": "cmj_ttt_ms",
        "category": "jump",
        "label": "起跳总用时",
        "short_label": "起跳用时",
        "unit": "ms",
        "digits": 0,
        "direction": "lower",
        "stable_tol": 25.0,
        "strong_tol": 50.0,
        "protocol_scope": "cmj_proto",
        "priority": 9,
        "safety_critical": False,
        "extractor": _ext_plain("cmj_ttt_ms"),
        "action_up": "起跳发力更干脆，动作衔接变快。",
        "action_down": "发力耗时明显拉长，可能存在靠多蹲拖时间来保跳高的代偿。",
    },
    {
        "key": "sj_h_cm",
        "category": "jump",
        "label": "停稳静蹲跳高",
        "short_label": "静蹲跳高",
        "unit": "cm",
        "digits": 1,
        "direction": "higher",
        "stable_tol": 1.0,
        "strong_tol": 2.0,
        "protocol_scope": "none",
        "priority": 10,
        "safety_critical": False,
        "extractor": _ext_sj,
        "action_up": "无借力静止启动能力增强，纯蹬伸力量基础更扎实。",
        "action_down": "静止起跳高度下滑，建议留意基础下肢蹬伸力量与赛前恢复。",
    },
    {
        "key": "eur",
        "category": "jump",
        "label": "下蹲借力比",
        "short_label": "下蹲借力比",
        "unit": "",
        "digits": 2,
        "direction": "band",
        "band": [_EUR_IDEAL_LO, _EUR_IDEAL_HI],
        "ref_band": {"low": _EUR_IDEAL_LO, "high": _EUR_IDEAL_HI, "label": f"理想平衡区间 {_EUR_IDEAL_LO:g}–{_EUR_IDEAL_HI:g}"},
        "stable_tol": 0.04,
        "strong_tol": 0.08,
        "protocol_scope": "cmj_height",
        "priority": 14,
        "safety_critical": False,
        "extractor": _ext_eur,
        "action_up": "下蹲借力与静止起跳比例更趋均衡。",
        "action_down": "借力比例偏离理想区间，需对照静蹲跳与下蹲跳各自变化判断原因。",
    },
    {
        "key": "cmja_h_cm",
        "category": "jump",
        "label": "摆臂助跳高度",
        "short_label": "摆臂跳高",
        "unit": "cm",
        "digits": 1,
        "direction": "higher",
        "stable_tol": 1.2,
        "strong_tol": 2.5,
        "protocol_scope": "none",
        "priority": 15,
        "safety_critical": False,
        "extractor": _ext_plain("cmja_h_cm"),
        "action_up": "上下肢协调摆臂助跳能力提升。",
        "action_down": "摆臂跳高度回落，可复核摆臂时机与起跳节奏。",
    },
    # --- 力量与功率 (Strength & Power) ---
    {
        "key": "imtp_rel",
        "category": "strength",
        "label": "等长拉相对峰值力",
        "short_label": "等长拉峰力",
        "unit": "倍体重",
        "digits": 2,
        "direction": "higher",
        "stable_tol": 0.12,
        "strong_tol": 0.24,
        "protocol_scope": "none",
        "priority": 3,
        "safety_critical": False,
        "extractor": _ext_imtp("imtp_rel"),
        "action_up": "最大相对力量稳步提升，为对抗与加速打下更高上限。",
        "action_down": "最大等长拉力下滑，核对测试姿势一致性的同时留意周期累积疲劳。",
    },
    {
        "key": "cmj_pf_bw",
        "category": "strength",
        "label": "起跳最大蹬地力",
        "short_label": "蹬地峰值力",
        "unit": "倍体重",
        "digits": 2,
        "direction": "higher",
        "stable_tol": 0.10,
        "strong_tol": 0.22,
        "protocol_scope": "cmj_proto",
        "priority": 7,
        "safety_critical": False,
        "extractor": _ext_plain("cmj_pf_bw"),
        "action_up": "起跳瞬间的最大推地力增强。",
        "action_down": "起跳峰值推力减弱，留意发力积极性与下肢疲劳。",
    },
    {
        "key": "mcp_w_kg",
        "category": "strength",
        "label": "起跳峰值功率",
        "short_label": "起跳峰值功率",
        "unit": "W/kg",
        "digits": 1,
        "direction": "higher",
        "stable_tol": 2.0,
        "strong_tol": 4.5,
        "protocol_scope": "cmj_proto",
        "priority": 8,
        "safety_critical": False,
        "extractor": _ext_mcp,
        "action_up": "单位体重起跳输出功率提高，爆发质量改善。",
        "action_down": "单位体重起跳功率回落，建议观察力量转化或体重变化影响。",
    },
    {
        "key": "sq_rel",
        "category": "strength",
        "label": "深蹲相对力量",
        "short_label": "深蹲相对力",
        "unit": "倍体重",
        "digits": 2,
        "direction": "higher",
        "stable_tol": 0.06,
        "strong_tol": 0.12,
        "protocol_scope": "none",
        "priority": 11,
        "safety_critical": False,
        "extractor": _ext_plain("sq_rel"),
        "action_up": "下肢基础力量储备提升，后续可推进向爆发力的转化。",
        "action_down": "相对深蹲力量下降，核对体重上升或力量维持课次不足。",
    },
    {
        "key": "dl_rel",
        "category": "strength",
        "label": "硬拉相对力量",
        "short_label": "硬拉相对力",
        "unit": "倍体重",
        "digits": 2,
        "direction": "higher",
        "stable_tol": 0.06,
        "strong_tol": 0.12,
        "protocol_scope": "none",
        "priority": 16,
        "safety_critical": False,
        "extractor": _ext_plain("dl_rel"),
        "action_up": "后链伸髋力量储备增强。",
        "action_down": "后链相对力量略有下降，注意维持后链基础力量刺激。",
    },
    {
        "key": "pc_rel",
        "category": "strength",
        "label": "高翻相对力量",
        "short_label": "高翻相对力",
        "unit": "倍体重",
        "digits": 2,
        "direction": "higher",
        "stable_tol": 0.05,
        "strong_tol": 0.10,
        "protocol_scope": "none",
        "priority": 17,
        "safety_critical": False,
        "extractor": _ext_plain("pc_rel"),
        "action_up": "快速伸髋爆发转化能力提升。",
        "action_down": "快速提拉重量回落，优先保动作速度与接杠质量。",
    },
    {
        "key": "eta_250",
        "category": "strength",
        "label": "前0.25秒发力占比",
        "short_label": "0.25秒发力率",
        "unit": "%",
        "digits": 1,
        "direction": "higher",
        "ref_line": {"value": _RFDI_ELI, "label": f"参考线 {_RFDI_ELI:g}%", "kind": "good"},
        "stable_tol": 2.5,
        "strong_tol": 5.0,
        "protocol_scope": "none",
        "priority": 12,
        "safety_critical": False,
        "extractor": _ext_imtp("eta_250"),
        "action_up": "启动瞬间调动最大力量的速度变快，实战第一步更有威胁。",
        "action_down": "早期快速发力比例下滑，建议增加短促发力与轻负荷快起练习。",
    },
    # --- 反弹与刚度 (Rebound & Stiffness) ---
    {
        "key": "dj30_rsi_ft",
        "category": "rebound",
        "label": "30厘米跳箱反弹效率",
        "short_label": "30cm反弹效率",
        "unit": "",
        "digits": 2,
        "direction": "higher",
        "stable_tol": 0.08,
        "strong_tol": 0.18,
        "protocol_scope": "none",
        "priority": 6,
        "safety_critical": False,
        "extractor": _ext_plain("dj30_rsi_ft"),
        "action_up": "落地后快速回弹能力增强，足踝与小腿弹性表现更好。",
        "action_down": "快速反弹效率下降，留意足踝刚度疲劳或触地偏久。",
    },
    {
        "key": "dj30_ct_ms",
        "category": "rebound",
        "label": "30厘米跳箱触地时间",
        "short_label": "30cm触地时间",
        "unit": "ms",
        "digits": 0,
        "direction": "lower",
        "ref_line": {"value": _DJ_CT_REG, "label": f"普通参考线 {_DJ_CT_REG:g}ms", "kind": "warn"},
        "stable_tol": 8.0,
        "strong_tol": 16.0,
        "protocol_scope": "none",
        "priority": 13,
        "safety_critical": False,
        "extractor": _ext_plain("dj30_ct_ms"),
        "action_up": "触地回弹更短促利落。",
        "action_down": "触地停留变长，落地缓冲偏软，建议先降箱高保弹性质量。",
    },
    {
        "key": "dj45_rsi_ft",
        "category": "rebound",
        "label": "45厘米跳箱反弹效率",
        "short_label": "45cm反弹效率",
        "unit": "",
        "digits": 2,
        "direction": "higher",
        "stable_tol": 0.08,
        "strong_tol": 0.18,
        "protocol_scope": "none",
        "priority": 18,
        "safety_critical": False,
        "extractor": _ext_plain("dj45_rsi_ft"),
        "action_up": "较高落差下的快速反弹承受能力提升。",
        "action_down": "高箱反弹效率下降，暂勿继续加高跳箱，优先巩固低箱质量。",
    },
    {
        "key": "sdi_10_pct",
        "category": "rebound",
        "label": "连续十跳刚度衰减",
        "short_label": "十连跳衰减",
        "unit": "%",
        "digits": 1,
        "direction": "lower",
        "ref_line": {"value": _SDI_REG, "label": f"衰减警戒线 {_SDI_REG:g}%", "kind": "warn"},
        "stable_tol": 1.5,
        "strong_tol": 3.0,
        "protocol_scope": "none",
        "priority": 11,
        "safety_critical": False,
        "extractor": _ext_plain("sdi_10_pct"),
        "action_up": "连续弹跳后段刚度保持得更稳，比赛末段弹跳耐力变好。",
        "action_down": "连续快跳后段掉档更明显，建议拆短连跳组数并加强小腿跟腱耐力。",
    },
    # --- 均衡与落地 (Symmetry & Landing) ---
    {
        "key": "cmj_asym_ecc_abs",
        "category": "balance",
        "label": "下蹲制动左右差",
        "short_label": "制动左右差",
        "unit": "%",
        "digits": 1,
        "direction": "lower",
        "ref_line": {"value": _ASYM_REG, "label": f"普通预警线 {_ASYM_REG:g}%", "kind": "warn"},
        "stable_tol": 1.8,
        "strong_tol": 3.5,
        "protocol_scope": "cmj_proto",
        "priority": 4,
        "safety_critical": True,
        "extractor": _ext_abs_signed("cmj_asym_ecc"),
        "action_up": "下蹲刹车时双腿分担更均匀，单侧代偿减轻。",
        "action_down": "下蹲制动左右差距扩大，建议优先检查弱侧发力、膝踝舒适度与动作对称性。",
    },
    {
        "key": "cmj_asym_con_abs",
        "category": "balance",
        "label": "蹬地推进左右差",
        "short_label": "推进左右差",
        "unit": "%",
        "digits": 1,
        "direction": "lower",
        "ref_line": {"value": _ASYM_REG, "label": f"普通预警线 {_ASYM_REG:g}%", "kind": "warn"},
        "stable_tol": 1.8,
        "strong_tol": 3.5,
        "protocol_scope": "cmj_proto",
        "priority": 14,
        "safety_critical": False,
        "extractor": _ext_abs_signed("cmj_asym_con"),
        "action_up": "起跳蹬地阶段左右发力更加对称。",
        "action_down": "起跳蹬伸左右差增大，留意起跳偏髋或单侧不敢发力。",
    },
    {
        "key": "ila_rsi_pct",
        "category": "balance",
        "label": "单腿反弹左右差",
        "short_label": "单腿反弹差",
        "unit": "%",
        "digits": 1,
        "direction": "lower",
        "ref_line": {"value": _ASYM_REG, "label": f"普通预警线 {_ASYM_REG:g}%", "kind": "warn"},
        "stable_tol": 2.0,
        "strong_tol": 4.0,
        "protocol_scope": "none",
        "priority": 12,
        "safety_critical": True,
        "extractor": _ext_ila_rsi,
        "action_up": "左右单腿快速反跳差距缩小，单侧支撑更均衡。",
        "action_down": "单腿反跳左右差拉大，建议优先强化弱侧单腿稳定与支撑控制。",
    },
    {
        "key": "sl_cmj_asym_pct",
        "category": "balance",
        "label": "单脚跳高左右差",
        "short_label": "单脚跳高差",
        "unit": "%",
        "digits": 1,
        "direction": "lower",
        "ref_line": {"value": _ASYM_REG, "label": f"普通预警线 {_ASYM_REG:g}%", "kind": "warn"},
        "stable_tol": 2.0,
        "strong_tol": 4.0,
        "protocol_scope": "none",
        "priority": 13,
        "safety_critical": True,
        "extractor": _ext_sl_cmj_asym,
        "action_up": "左右单脚起跳高度差距收窄。",
        "action_down": "左右单脚跳高差距扩大，建议加强弱侧单腿力量与独立蹬伸。",
    },
    {
        "key": "tts_30_ms",
        "category": "balance",
        "label": "30厘米落地站稳时间",
        "short_label": "落地站稳时间",
        "unit": "ms",
        "digits": 0,
        "direction": "lower",
        "ref_line": {"value": _TTS_REG, "label": f"普通预警线 {_TTS_REG:g}ms", "kind": "warn"},
        "stable_tol": 55.0,
        "strong_tol": 110.0,
        "protocol_scope": "none",
        "priority": 5,
        "safety_critical": True,
        "extractor": _ext_tts,
        "action_up": "落地后能更快站稳，膝踝落地控制与制动能力增强。",
        "action_down": "落地站稳时间明显变慢，急停落地稳定性下降，建议暂控高冲击跳深并练低台落地定住。",
    },
    {
        "key": "tts_asym_abs",
        "category": "balance",
        "label": "落地冲击左右差",
        "short_label": "落地冲击差",
        "unit": "%",
        "digits": 1,
        "direction": "lower",
        "ref_line": {"value": _TTS_ASYM_REG, "label": f"预警线 {_TTS_ASYM_REG:g}%", "kind": "warn"},
        "stable_tol": 2.0,
        "strong_tol": 4.0,
        "protocol_scope": "none",
        "priority": 15,
        "safety_critical": True,
        "extractor": _ext_abs_signed("tts_asym"),
        "action_up": "落地时双侧承重与缓冲分配更平衡。",
        "action_down": "落地冲击左右分担不均加重，留意单侧避痛或重心偏移。",
    },
    {
        "key": "bw_kg",
        "category": "balance",
        "label": "体重",
        "short_label": "体重",
        "unit": "kg",
        "digits": 1,
        "direction": "neutral",
        "stable_tol": 0.8,
        "strong_tol": 1.6,
        "protocol_scope": "none",
        "priority": 20,
        "safety_critical": False,
        "extractor": _ext_plain("bw_kg"),
        "action_up": "体重变化仅作中性背景参考，请结合相对力量与跳高同步评估。",
        "action_down": "体重变化仅作中性背景参考，请结合相对力量与跳高同步评估。",
    },
]


def _band_distance(val: float, band: list[float]) -> float:
    lo, hi = band[0], band[1]
    if val < lo:
        return lo - val
    if val > hi:
        return val - hi
    return 0.0


def _compare_values(
    now_val: float,
    ref_val: float,
    ref_date: str,
    ref_session_id: int,
    spec: dict[str, Any],
) -> dict[str, Any]:
    delta = now_val - ref_val
    direction = spec["direction"]
    digits = spec["digits"]
    unit = spec["unit"]
    stable_tol = float(spec["stable_tol"])
    strong_tol = float(spec["strong_tol"])

    delta_pct: float | None = None
    if unit != "%" and abs(ref_val) > 1e-9:
        delta_pct = round((delta / abs(ref_val)) * 100.0, 1)

    if direction == "neutral":
        if abs(delta) < stable_tol:
            status, status_label = "neutral", "体重平稳"
        elif delta > 0:
            status, status_label = "neutral", "体重增加"
        else:
            status, status_label = "neutral", "体重减轻"
        score = 0.0
    elif direction == "band":
        band = spec["band"]
        dist_now = _band_distance(now_val, band)
        dist_ref = _band_distance(ref_val, band)
        improvement = dist_ref - dist_now  # >0 means moved closer to ideal band
        if improvement >= strong_tol:
            status, status_label = "improved", "明显改善"
        elif improvement >= stable_tol:
            status, status_label = "slight_up", "趋向理想"
        elif improvement <= -strong_tol:
            status, status_label = "regressed", "明显偏离"
        elif improvement <= -stable_tol:
            status, status_label = "slight_down", "略有偏离"
        else:
            status, status_label = "stable", "基本稳定"
        score = round(improvement / max(strong_tol, 1e-6), 3)
    else:
        signed_gain = delta if direction == "higher" else -delta
        if signed_gain >= strong_tol:
            status, status_label = "improved", "明显进步"
        elif signed_gain >= stable_tol:
            status, status_label = "slight_up", "稳中有升"
        elif signed_gain <= -strong_tol:
            status, status_label = "regressed", "明显退步"
        elif signed_gain <= -stable_tol:
            status, status_label = "slight_down", "小幅回落"
        else:
            status, status_label = "stable", "基本稳定"
        score = round(signed_gain / max(strong_tol, 1e-6), 3)

    return {
        "ref_value": round(ref_val, max(digits + 1, 3)),
        "ref_text": _format_value(ref_val, digits, unit),
        "ref_date": ref_date,
        "ref_session_id": ref_session_id,
        "delta": round(delta, max(digits + 1, 3)),
        "delta_pct": delta_pct,
        "delta_text": _format_delta(delta, digits, unit),
        "status": status,
        "status_label": status_label,
        "score": score,
    }


def _compute_pb(points: list[dict[str, Any]], spec: dict[str, Any]) -> dict[str, Any] | None:
    direction = spec["direction"]
    if direction == "neutral" or not points:
        return None
    clean = [p for p in points if not p["qc_flag"]]
    pool = clean if clean else points
    if direction == "higher":
        best = max(pool, key=lambda p: (p["value"], p["session_id"]))
    elif direction == "lower":
        best = min(pool, key=lambda p: (p["value"], -p["session_id"]))
    else:
        band = spec["band"]
        mid = (band[0] + band[1]) / 2.0
        best = min(pool, key=lambda p: (_band_distance(p["value"], band), abs(p["value"] - mid)))

    cur = points[-1]
    digits = spec["digits"]
    unit = spec["unit"]
    eps = max(1e-6, 10 ** (-digits - 1))
    prior_pool = [p for p in pool if p["session_id"] != cur["session_id"]]
    beats_prior = False
    exact_tie_prior = False
    if prior_pool and not cur["qc_flag"]:
        if direction == "higher":
            prev_best = max(p["value"] for p in prior_pool)
            beats_prior = (cur["value"] - prev_best) >= float(spec["stable_tol"]) * 0.45
            exact_tie_prior = abs(cur["value"] - prev_best) <= eps
        elif direction == "lower":
            prev_best = min(p["value"] for p in prior_pool)
            beats_prior = (prev_best - cur["value"]) >= float(spec["stable_tol"]) * 0.45
            exact_tie_prior = abs(cur["value"] - prev_best) <= eps
        else:
            band = spec["band"]
            prev_best_dist = min(_band_distance(p["value"], band) for p in prior_pool)
            beats_prior = (prev_best_dist - _band_distance(cur["value"], band)) >= float(spec["stable_tol"]) * 0.45
            exact_tie_prior = abs(_band_distance(cur["value"], band) - prev_best_dist) <= eps
    is_current_pb = (
        len(pool) >= 2
        and not cur["qc_flag"]
        and abs(cur["value"] - best["value"]) <= eps
        and beats_prior
    )
    gap = round(cur["value"] - best["value"], max(digits + 1, 3))
    if is_current_pb:
        gap_text = "刷新个人最佳"
    elif abs(gap) <= eps:
        gap_text = "平个人最佳" if (not prior_pool or exact_tie_prior) else "接近个人最佳（正常波动内）"
    else:
        gap_text = f"距最佳 {_format_delta(gap, digits, unit)}"
    return {
        "value": best["value"],
        "text": _format_value(best["value"], digits, unit),
        "date": best["test_date"],
        "session_id": best["session_id"],
        "is_current_pb": is_current_pb,
        "gap": gap,
        "gap_text": gap_text,
    }


def _compute_trend_label(points: list[dict[str, Any]], spec: dict[str, Any]) -> str:
    if len(points) < 2:
        return "单次基线"
    if spec["direction"] == "neutral":
        diff = points[-1]["value"] - points[0]["value"]
        if abs(diff) < spec["stable_tol"]:
            return "保持平稳"
        return "呈上升趋势" if diff > 0 else "呈下降趋势"
    if len(points) == 2:
        cmp_obj = _compare_values(
            points[-1]["value"], points[0]["value"], points[0]["test_date"], points[0]["session_id"], spec
        )
        return cmp_obj["status_label"]

    # >= 3 points: inspect step-by-step monotonic tendency
    vals = [p["value"] for p in points]
    tol = float(spec["stable_tol"]) * 0.45
    step_signs: list[int] = []
    for a, b in zip(vals, vals[1:]):
        if spec["direction"] == "higher":
            gain = b - a
        elif spec["direction"] == "lower":
            gain = a - b
        else:
            gain = _band_distance(a, spec["band"]) - _band_distance(b, spec["band"])
        if gain > tol:
            step_signs.append(1)
        elif gain < -tol:
            step_signs.append(-1)
        else:
            step_signs.append(0)

    if all(s >= 0 for s in step_signs) and any(s > 0 for s in step_signs):
        return "持续改善"
    if all(s <= 0 for s in step_signs) and any(s < 0 for s in step_signs):
        return "连续回落"
    if all(s == 0 for s in step_signs):
        return "保持平稳"
    return "有升有降"


def _protocol_matches(row: dict[str, Any], current: dict[str, Any], scope: str, metric_key: str = "") -> bool:
    if metric_key:
        ok, _ = is_metric_history_comparable(metric_key, row, current)
        return ok
    if scope == "none":
        return True
    if row.get("cmj_protocol", "akimbo") != current.get("cmj_protocol", "akimbo"):
        return False
    if scope == "cmj_height":
        if row.get("cmj_height_method", "unspecified") != current.get("cmj_height_method", "unspecified"):
            return False
    return True


def _span_days(first_date: str, last_date: str) -> int | None:
    try:
        d1 = date.fromisoformat(first_date[:10])
        d2 = date.fromisoformat(last_date[:10])
        return max(0, (d2 - d1).days)
    except (TypeError, ValueError):
        return None


def _build_mode_summary(
    series_list: list[dict[str, Any]],
    mode: str,
    session_count: int,
    first_date: str,
    last_date: str,
) -> dict[str, Any]:
    cmp_key = "vs_first" if mode == "first" else "vs_prev"
    ref_label = "首次记录" if mode == "first" else "上次测试"

    counts = {
        "improved": 0,
        "slight_up": 0,
        "stable": 0,
        "slight_down": 0,
        "regressed": 0,
        "total_compared": 0,
        "new_pb": 0,
    }
    ups: list[dict[str, Any]] = []
    downs: list[dict[str, Any]] = []
    safety_regressed = 0

    for item in series_list:
        if item["direction"] == "neutral":
            continue
        cmp_obj = item.get(cmp_key)
        if not cmp_obj:
            continue
        st = cmp_obj["status"]
        if st in counts:
            counts[st] += 1
        counts["total_compared"] += 1
        if item.get("pb") and item["pb"].get("is_current_pb") and st in ("improved", "slight_up"):
            counts["new_pb"] += 1

        card = {
            "key": item["key"],
            "label": item["label"],
            "category": item["category"],
            "category_label": item["category_label"],
            "before_text": cmp_obj["ref_text"],
            "now_text": item["latest_text"],
            "delta_text": cmp_obj["delta_text"],
            "delta_pct": cmp_obj["delta_pct"],
            "status": st,
            "status_label": cmp_obj["status_label"],
            "ref_date": cmp_obj["ref_date"],
            "is_pb": bool(item.get("pb") and item["pb"].get("is_current_pb")),
            "side_note": item.get("latest_side_note"),
            "safety_critical": item["safety_critical"],
            "note": item["action_up"] if st in ("improved", "slight_up") else item["action_down"],
            "_rank_score": abs(cmp_obj["score"]) + (0.6 if item["safety_critical"] else 0.0) + (0.25 if item["priority"] <= 6 else 0.0),
        }
        if st in ("improved", "slight_up"):
            ups.append(card)
        elif st in ("regressed", "slight_down"):
            downs.append(card)
            if st == "regressed" and item["safety_critical"]:
                safety_regressed += 1

    ups.sort(key=lambda x: (0 if x["status"] == "improved" else 1, -x["_rank_score"]))
    downs.sort(key=lambda x: (0 if x["status"] == "regressed" else 1, 0 if x["safety_critical"] else 1, -x["_rank_score"]))
    for lst in (ups, downs):
        for c in lst:
            c.pop("_rank_score", None)

    up_strong = counts["improved"]
    up_mild = counts["slight_up"]
    down_strong = counts["regressed"]
    down_mild = counts["slight_down"]
    up_total = up_strong + up_mild
    down_total = down_strong + down_mild

    if session_count < 2:
        verdict_key = "single"
        verdict_label = "已建个人基线"
        headline = "当前仅有单次测试记录，待复测后自动生成变化曲线"
        narrative = "本次测试数据已作为个人起点保存。下次为该队员录入或导入同测法复测后，系统会自动对比每一项的进步与退步。"
    elif counts["total_compared"] == 0:
        verdict_key = "single"
        verdict_label = "跨项建档 · 待同项复测"
        headline = f"已录入 {session_count} 次不同测项记录，暂无同一指标复测可对比"
        narrative = "这几次导入分别记录了不同项目（如一次测跳高/落地、另一次录杠铃力量），均已合并留档。下次再导入任意同项目复测，系统会自动绘制成长折线并判断进步或退步。"
    elif safety_regressed > 0 and up_total > 0:
        verdict_key = "mixed"
        verdict_label = "部分进步，需关注退步项"
        up_names = "、".join(c["label"] for c in ups[:2])
        down_names = "、".join(c["label"] for c in downs[:2])
        headline = f"对比{ref_label}，{up_names}有所提升，但{down_names}明显走差"
        narrative = f"能力输出虽有增长，但左右均衡或落地稳定出现明显退步，建议先查下肢疲劳与单侧代偿，再决定是否加量。"
    elif down_strong >= 2 or (down_strong >= 1 and up_total == 0) or (down_total >= 3 and up_total == 0):
        verdict_key = "regressed"
        verdict_label = "出现明显退步"
        down_names = "、".join(c["label"] for c in downs[:3])
        headline = f"对比{ref_label}，{down_names}等 {down_total} 项出现回落"
        narrative = "多项核心表现较此前下降，建议先复核近期训练负荷、睡眠恢复及动作状态，必要时减量调整。"
    elif down_strong >= 1 or (down_total >= 1 and up_total >= 1):
        verdict_key = "mixed"
        verdict_label = "有升有降"
        up_names = "、".join(c["label"] for c in ups[:2])
        down_names = "、".join(c["label"] for c in downs[:2])
        headline = f"对比{ref_label}，{up_names}提升，{down_names}略有回落"
        narrative = "训练刺激已见部分成效，同时个别短板出现波动，下阶段可在保持优势项的同时针对回落项微调。"
    elif down_mild >= 1 and up_total == 0:
        verdict_key = "caution"
        verdict_label = "小幅回落"
        down_names = "、".join(c["label"] for c in downs[:2])
        headline = f"对比{ref_label}，{down_names}略有回落，其余基本稳定"
        narrative = "尚未出现大幅下滑，但个别指标已有小幅走低趋势，建议复测观察并留意近期恢复节奏。"
    elif up_strong >= 1 or up_mild >= 2:
        verdict_key = "improved"
        verdict_label = "整体稳步进步"
        up_names = "、".join(c["label"] for c in ups[:3])
        pb_text = f"，其中 {counts['new_pb']} 项创下个人新高" if counts["new_pb"] > 0 else ""
        headline = f"对比{ref_label}，{up_names}等 {up_total} 项持续提升{pb_text}"
        narrative = "阶段训练方向与负荷节奏匹配良好，未见明显退步项，可按现有节奏稳步推进。"
    elif up_mild == 1:
        verdict_key = "slight_up"
        verdict_label = "稳中有升"
        headline = f"对比{ref_label}，{ups[0]['label']}小幅提升，其余指标保持稳定"
        narrative = "整体状态扎实平稳，个别重点项已显现正向变化，可继续积累复测观察长期趋势。"
    else:
        verdict_key = "stable"
        verdict_label = "整体保持稳定"
        headline = f"对比{ref_label}（{first_date} 至 {last_date}），已测指标均在正常波动范围内"
        narrative = "各项表现稳定，没有明显退步；若本阶段以突破某项能力为目标，可结合短板分析微调刺激手段。"

    return {
        "mode": mode,
        "ref_label": ref_label,
        "verdict_key": verdict_key,
        "verdict_label": verdict_label,
        "headline": headline,
        "narrative": narrative,
        "counts": counts,
        "highlights_up": ups[:4],
        "highlights_down": downs[:4],
    }


def build_progress_report(
    athlete: dict[str, Any],
    history_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Build a complete, protocol-safe longitudinal progress & change report from
    chronologically ordered history rows (up to and including the selected session).
    """
    if not history_rows:
        return {
            "athlete_id": athlete.get("id", ""),
            "athlete_name": athlete.get("name", ""),
            "session_count": 0,
            "has_trend": False,
            "date_range_text": "暂无测试记录",
            "span_days": 0,
            "current_protocol_label": "",
            "protocol_notes": [],
            "sessions": [],
            "categories": CATEGORIES,
            "series": [],
            "default_metric_key": None,
            "comparisons": {
                "first": _build_mode_summary([], "first", 0, "", ""),
                "prev": _build_mode_summary([], "prev", 0, "", ""),
            },
        }

    current = history_rows[-1]
    resolved_sex = normalize_sex(current.get("sex") or athlete.get("sex"))
    # Resolve per-family protocol references from the latest session that actually measured that family
    # (so a weights-only or iso-only follow-up never wipes out prior CMJ or SJ curves).
    cmj_ref = next(
        (
            r for r in reversed(history_rows)
            if any(_finite(r.get(k)) is not None for k in ("cmj_h_cm", "cmj_pf_bw", "cmj_ttt_ms", "rsi_mod"))
        ),
        current,
    )
    sj_ref = next(
        (r for r in reversed(history_rows) if _finite(r.get("sj_h_cm")) is not None),
        current,
    )
    target_proto_ctx = {
        **current,
        "cmj_protocol": cmj_ref.get("cmj_protocol", current.get("cmj_protocol", "akimbo")),
        "cmj_height_method": cmj_ref.get("cmj_height_method", current.get("cmj_height_method", "unspecified")),
        "sj_height_method": sj_ref.get("sj_height_method", current.get("sj_height_method", "unspecified")),
        "sj_qc_status": sj_ref.get("sj_qc_status", current.get("sj_qc_status", "valid")),
    }
    first_date = str(history_rows[0].get("test_date") or "")
    last_date = str(current.get("test_date") or "")
    span_days = _span_days(first_date, last_date)
    proto_label = _protocol_label(cmj_ref.get("cmj_protocol"), cmj_ref.get("cmj_height_method"))

    sessions_meta: list[dict[str, Any]] = []
    proto_mismatch_count = 0
    mass_drift_count = 0
    for idx, row in enumerate(history_rows):
        tdate = str(row.get("test_date") or "")
        short_date = tdate[5:] if len(tdate) >= 10 else tdate
        has_cmj = any(_finite(row.get(k)) is not None for k in ("cmj_h_cm", "cmj_pf_bw", "cmj_ttt_ms", "rsi_mod"))
        matched = (not has_cmj) or _protocol_matches(row, cmj_ref, "cmj_height")
        drift = bool(row.get("radar_mass_drift"))
        if has_cmj and not matched:
            proto_mismatch_count += 1
        if drift:
            mass_drift_count += 1
        sessions_meta.append({
            "index": idx + 1,
            "session_id": row["session_id"],
            "test_date": tdate,
            "short_date": short_date,
            "tier": row.get("tier", ""),
            "channel": row.get("channel", "A"),
            "cmj_protocol": row.get("cmj_protocol", "akimbo"),
            "cmj_height_method": row.get("cmj_height_method", "unspecified"),
            "mass_drift": drift,
            "protocol_matched": matched,
            "is_current": idx == len(history_rows) - 1,
        })

    protocol_notes: list[str] = []
    if proto_mismatch_count > 0:
        protocol_notes.append(
            f"下蹲跳相关折线已按本次测法（{proto_label}）自动对齐，另有 {proto_mismatch_count} 场不同测法记录未混入同一折线。"
        )
    if mass_drift_count > 0:
        protocol_notes.append(
            f"有 {mass_drift_count} 场测试存在体重波动标记，趋势对比和个人最佳已优先采用校验通过的场次。"
        )

    cat_map = {c["key"]: c["label"] for c in CATEGORIES}
    series_list: list[dict[str, Any]] = []

    for spec in METRIC_SPECS:
        scope = spec["protocol_scope"]
        extractor = spec["extractor"]
        digits = spec["digits"]
        unit = spec["unit"]

        pts: list[dict[str, Any]] = []
        excluded_proto = 0
        for idx, row in enumerate(history_rows):
            val, side_note = extractor(row)
            if val is None:
                continue
            if not _protocol_matches(row, target_proto_ctx, scope, spec["key"]):
                excluded_proto += 1
                continue
            tdate = str(row.get("test_date") or "")
            pts.append({
                "session_id": row["session_id"],
                "session_index": idx + 1,
                "test_date": tdate,
                "short_date": tdate[5:] if len(tdate) >= 10 else tdate,
                "value": round(val, max(digits + 1, 3)),
                "text": _format_value(val, digits, unit),
                "side_note": side_note,
                "qc_flag": "mass_drift" if row.get("radar_mass_drift") else None,
                "is_current": idx == len(history_rows) - 1,
            })

        if not pts:
            continue

        latest_pt = pts[-1]
        prior_pts = pts[:-1]
        clean_prior = [p for p in prior_pts if not p["qc_flag"]]
        ref_pool = clean_prior if clean_prior else prior_pts

        vs_first = None
        vs_prev = None
        if ref_pool and latest_pt["is_current"]:
            first_ref = ref_pool[0]
            prev_ref = ref_pool[-1]
            vs_first = _compare_values(latest_pt["value"], first_ref["value"], first_ref["test_date"], first_ref["session_id"], spec)
            vs_prev = _compare_values(latest_pt["value"], prev_ref["value"], prev_ref["test_date"], prev_ref["session_id"], spec)
        elif len(ref_pool) >= 1 and len(pts) >= 2:
            # Metric not measured in latest session, still track historical trajectory up to its most recent point
            first_ref = ref_pool[0]
            prev_ref = ref_pool[-1]
            vs_first = _compare_values(latest_pt["value"], first_ref["value"], first_ref["test_date"], first_ref["session_id"], spec)
            vs_prev = _compare_values(latest_pt["value"], prev_ref["value"], prev_ref["test_date"], prev_ref["session_id"], spec)

        pb = _compute_pb(pts, spec)
        trend_label = _compute_trend_label(pts, spec)
        clean_vals = [p["value"] for p in pts if not p["qc_flag"]] or [p["value"] for p in pts]
        mean_val = sum(clean_vals) / len(clean_vals)
        metric_span = _span_days(pts[0]["test_date"], pts[-1]["test_date"]) if len(pts) >= 2 else 0
        pos_metric = spec["key"] not in ("cmj_asym_ecc_abs", "cmj_asym_con_abs", "ila_rsi_pct", "sl_cmj_asym_pct", "tts_asym_abs", "sdi_10_pct")
        uncertainty = evaluate_personal_change_with_uncertainty(
            current_value=latest_pt["value"],
            reference_value=(ref_pool[-1]["value"] if ref_pool else None),
            comparable_values=clean_vals,
            date_span_days=metric_span,
            baseline_caliber=f"{proto_label} · 同协议历史 (n={len(clean_vals)})",
            positive_metric=pos_metric,
            known_retest_sem=None,
            sem_source="unknown_pending_retest_study",
        )

        series_list.append({
            "key": spec["key"],
            "category": spec["category"],
            "category_label": cat_map[spec["category"]],
            "label": spec["label"],
            "short_label": spec["short_label"],
            "unit": unit,
            "digits": digits,
            "direction": spec["direction"],
            "band": spec.get("band"),
            "ref_line": _resolve_ref_line(spec, resolved_sex),
            "ref_band": spec.get("ref_band"),
            "benchmark_hint": _benchmark_hint(spec["key"], resolved_sex, unit, digits),
            "stable_tol": spec["stable_tol"],
            "strong_tol": spec["strong_tol"],
            "priority": spec["priority"],
            "safety_critical": spec["safety_critical"],
            "action_up": spec["action_up"],
            "action_down": spec["action_down"],
            "point_count": len(pts),
            "measured_in_current": latest_pt["is_current"],
            "excluded_protocol_count": excluded_proto,
            "latest_value": latest_pt["value"],
            "latest_text": latest_pt["text"],
            "latest_date": latest_pt["test_date"],
            "latest_side_note": latest_pt["side_note"],
            "mean_value": round(mean_val, max(digits + 1, 3)),
            "pb": pb,
            "trend_label": trend_label,
            "uncertainty": uncertainty,
            "vs_first": vs_first,
            "vs_prev": vs_prev,
            "points": pts,
        })

    series_list.sort(key=lambda item: (0 if item["point_count"] >= 2 else 1, item["priority"]))

    comp_first = _build_mode_summary(series_list, "first", len(history_rows), first_date, last_date)
    comp_prev = _build_mode_summary(series_list, "prev", len(history_rows), first_date, last_date)

    # Pick the most informative default focus chart:
    # prefer highest-priority metric with >=2 points that actually changed, else top priority >=2 points
    default_key = None
    multi_series = [s for s in series_list if s["point_count"] >= 2 and s["direction"] != "neutral"]
    if multi_series:
        changed = [
            s for s in multi_series
            if s["vs_first"] and s["vs_first"]["status"] in ("regressed", "improved", "slight_down", "slight_up")
        ]
        default_key = (changed[0] if changed else multi_series[0])["key"]
    elif series_list:
        default_key = series_list[0]["key"]

    if len(history_rows) == 1:
        date_range_text = f"共 1 次测试 · {last_date}"
    else:
        span_note = f"（跨度 {span_days} 天）" if span_days is not None and span_days > 0 else "（同日多次复测）"
        date_range_text = f"共 {len(history_rows)} 次测试 · {first_date} 至 {last_date}{span_note}"

    return {
        "athlete_id": athlete.get("id", ""),
        "athlete_name": athlete.get("name", ""),
        "session_count": len(history_rows),
        "has_trend": any(s["point_count"] >= 2 and s["direction"] != "neutral" for s in series_list),
        "first_date": first_date,
        "last_date": last_date,
        "span_days": span_days,
        "date_range_text": date_range_text,
        "current_protocol_label": proto_label,
        "protocol_notes": protocol_notes,
        "sessions": sessions_meta,
        "categories": CATEGORIES,
        "series": series_list,
        "metrics": series_list,
        "sampling_strategies": describe_sampling_strategies(),
        "default_metric_key": default_key,
        "comparisons": {
            "first": comp_first,
            "prev": comp_prev,
        },
    }


def summarize_squad_progress(
    athlete: dict[str, Any],
    history_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compact progress badge for squad roster display."""
    if len(history_rows) < 2:
        return {
            "session_count": len(history_rows),
            "verdict_key": "single",
            "verdict_label": "单次基线",
        }
    report = build_progress_report(athlete, history_rows)
    first_cmp = report["comparisons"]["first"]
    return {
        "session_count": report["session_count"],
        "verdict_key": first_cmp["verdict_key"],
        "verdict_label": first_cmp["verdict_label"],
        "up_count": first_cmp["counts"]["improved"] + first_cmp["counts"]["slight_up"],
        "down_count": first_cmp["counts"]["regressed"] + first_cmp["counts"]["slight_down"],
    }

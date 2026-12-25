"""Latest-session monitoring with metric-specific, like-for-like histories."""
from __future__ import annotations

import math

from .history_filter import build_comparability_key, is_metric_history_comparable

METRICS = {
    "cmj_h_cm": ("CMJ 跳高", "cm", "cmj"),
    "rsi_mod": ("CMJ 跳高 / 起跳耗时", "m/s", "mrsi"),
    "imtp_rel": ("IMTP 相对峰力", "BW", "imtp"),
    "sj_h_cm": ("SJ 跳高", "cm", "sj"),
    "cmj_pf_bw": ("CMJ 相对峰力", "BW", "cmj_pf"),
    "dj30_rsi_ft": ("30 cm 跌落跳 RSI", "FT/CT", "rsi"),
    "sq_rel": ("深蹲相对力量", "BW", "sq_rel"),
    "tts_30_ms": ("30 cm 落地稳定时间", "ms", "tts"),
    "sdi_10_pct": ("十连跳刚度衰减", "%", "sdi10"),
}
REVERSE = {"tts_30_ms", "sdi_10_pct"}


def catalog():
    return [{"key": key, "label": label, "unit": unit, "lower": key in REVERSE}
            for key, (label, unit, _) in METRICS.items()]


def protocol(row, key):
    """Use only conditions relevant to the test, not an unrelated jump method."""
    info = build_comparability_key(row, key)
    parts = []
    if key in {"cmj_h_cm", "rsi_mod", "cmj_pf_bw"}:
        if info["cmj_protocol"] != "akimbo":
            return None
        parts.append("叉腰" if info["cmj_protocol_explicit"] else "默认叉腰")
    if key in {"sj_h_cm", "cmj_h_cm", "rsi_mod"}:
        method = info["sj_height_method" if key == "sj_h_cm" else "cmj_height_method"]
        if method not in {"ft", "impulse"}:
            return None
        parts.append("腾空法" if method == "ft" else "冲量法")
    if key in {"tts_30_ms", "dj30_rsi_ft"}:
        if info["box_height_cm"] not in (None, 30):
            return None
        parts.append("30 cm")
    if key == "tts_30_ms":
        parts.append(row.get("tts_basis", "汇总"))
    if key == "imtp_rel" and row.get("imtp_is_proxy"):
        return None
    if key == "sj_h_cm" and row.get("sj_qc_status") not in (None, "", "valid"):
        return None
    if row.get("radar_mass_drift"):
        return None
    load = info["external_load_kg"]
    if load:
        parts.append(f"负重 {load:g} kg")
    parts.extend([{"body_mass": "体重", "system_mass": "系统质量"}.get(info["mass_basis"], info["mass_basis"]),
                  {"total": "总力", "net": "净力"}.get(info["force_caliber"], info["force_caliber"]),
                  info["device_model"] or "设备未记", info["algorithm_version"] or "版本未记"])
    return " · ".join(parts)


def build_monitor(overview, history):
    """Do not fill unmeasured axes with older results or estimated/alternative tests."""
    current = history[-1]
    axes = {r["key"]: r for section in ("ability", "extra_ability", "warning", "extra_warning")
            for r in overview[section]}
    results = {}
    for key, (_, _, axis) in METRICS.items():
        r = axes[axis]
        value = r["value"]
        if key == "dj30_rsi_ft" and r["protocol"] != "ft":
            value = None
        if value is None:
            continue
        group = protocol(current, key)
        points = []
        excluded = 0
        if group:
            for past in reversed(history[:-1]):
                x = past.get(key)
                if not isinstance(x, (float, int)) or not math.isfinite(x) or (x <= 0 and key != "sdi_10_pct"):
                    continue
                if (past.get("data_origin") != current.get("data_origin") or
                        past.get("source_org") != current.get("source_org") or
                        protocol(past, key) != group or
                        not is_metric_history_comparable(key, past, current)[0]):
                    excluded += 1
                    continue
                if len(points) < 5:
                    points.append({"value": x, "date": past["test_date"], "session_id": past["session_id"]})
        results[key] = {"value": value, "protocol": group, "previous": points,
                        "excluded": excluded, "reason": "" if group else "需核对测法或质控"}
    return results

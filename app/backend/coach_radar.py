"""Evidence for the coach radar. Training flags are configurable screening aids."""
from __future__ import annotations

from math import isfinite
from statistics import median

from .coach_evidence import collect_measures
from .signal_core import compute_bilateral_asymmetry
from .standards import get_tier_pair, get_tier_spec


RTP_TESTS = {
    "sl_cmj": ("单脚下蹲跳", "cm", "sl_cmj_l_h_cm", "sl_cmj_r_h_cm"),
    "seated_ankle_iso": ("坐姿踝等长峰值力", "N/kg", "rtp_seated_ankle_l", "rtp_seated_ankle_r"),
    "standing_ankle_iso": ("站姿踝等长峰值力", "N/kg", "rtp_standing_ankle_l", "rtp_standing_ankle_r"),
    "hip_iso": ("髋等长推蹬峰值力", "N/kg", "rtp_hip_l", "rtp_hip_r"),
    "posterior_iso": ("后链等长峰值力", "N/kg", "rtp_posterior_l", "rtp_posterior_r"),
}


def number(value, *, positive=False):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if isfinite(value) and (not positive or value > 0) else None


def rtp_values(payload, derived):
    entries = {}
    for key, (label, unit, left_key, right_key) in RTP_TESTS.items():
        source = derived if key == "sl_cmj" else payload
        left = number(source.get(left_key), positive=True)
        right = number(source.get(right_key), positive=True)
        if left is not None or right is not None:
            entries[key] = {"label": label, "unit": unit, "left": left, "right": right}
    return entries


def protocol_key(norm, channel):
    method = norm.get("cmj_height_method", "unspecified")
    source = "partner_best_trial" if norm.get("vendor") == "dual_plate_partner" else channel
    return [norm.get("cmj_protocol", "akimbo"), method, source]


def quality_summary(summary, trials):
    counts = summary["trial_counts"]
    return {
        "valid": counts["valid"],
        "excluded": counts["reference_only"] + counts["invalid_for_scoring"],
        "sj_predip": sum(t["qc_code"] in {"SJ_OBVIOUS_PRE_DIP", "SJ_MINOR_PRE_DIP_REF"} for t in trials),
        "opposite_touch": sum(t["qc_code"] in {"SL_OPPOSITE_PLATE_TOUCH", "TTS_OPPOSITE_TOUCH_REF"} for t in trials),
        "zero_corrected": any("已自动归零校正" in note for t in trials for note in t.get("qc_warnings", [])),
        "mass_drift": bool(summary["mass_qc"].get("drift_warnings")),
    }


def _cmj(row):
    h = number(row.get("cmj_h_cm"), positive=True)
    t = number(row.get("cmj_ttt_ms"), positive=True)
    return (h, t, h * 10 / t) if h is not None and t is not None else None


def rolling_trend(current, history, date, protocol, reliable):
    result = {"n": 0}
    if protocol[0] == "single":
        return result
    dates = set()
    prior = []
    for row in reversed(history):
        day = row["test_date"]
        if day >= date or day in dates or row.get("radar_protocol") != protocol or row.get("radar_mass_drift"):
            continue
        measured = _cmj(row)
        if measured:
            dates.add(day)
            prior.append(measured)
        if len(prior) == 6:
            break
    result["n"] = len(prior)
    measured = _cmj(current)
    if len(prior) < 4 or not measured or not reliable:
        return result
    baseline = [median(column) for column in zip(*prior)]
    result.update(zip(("height_pct", "time_pct", "rsi_pct"),
                      [round(100 * (value / ref - 1), 1) for value, ref in zip(measured, baseline)]))
    return result


def landing_window(waveform):
    """Compare the sampled peak of each board within 200 ms of measured contact."""
    if not waveform or waveform.get("source_test_type") not in (None, "CMJ", "CMJA"):
        return None
    series = waveform.get("series", {})
    start = number(waveform.get("phases_ms", {}).get("landing"))
    takeoff = number(waveform.get("phases_ms", {}).get("takeoff"))
    if start is None or takeoff is None or start <= takeoff:
        return None
    end = start + 200
    points = [(t, l, r) for t, l, r in zip(series.get("t_ms", ()), series.get("fz_l_bw", ()),
                                         series.get("fz_r_bw", ()))
              if all(number(v) is not None for v in (t, l, r)) and start <= t <= end]
    if len(points) < 8 or points[0][0] > start + 20 or points[-1][0] < end - 20:
        return None
    peak_l = max(points, key=lambda p: p[1])
    peak_r = max(points, key=lambda p: p[2])
    left, right = peak_l[1], peak_r[2]
    if min(left, right) <= 0.05:
        return None
    asym = compute_bilateral_asymmetry(left, right)
    return {"start": start, "end": end, "peak_ms": peak_l[0] if left >= right else peak_r[0],
            "pct": round(asym["signed_asym_pct"], 1) if asym["signed_asym_pct"] is not None else 0.0}


def phase_windows(waveform):
    series = waveform.get("series", {})
    phases = waveform.get("phases_ms", {})
    points = [(t, abs(left - right)) for t, left, right in
              zip(series.get("t_ms", ()), series.get("fz_l_bw", ()), series.get("fz_r_bw", ()))
              if all(number(v) is not None for v in (t, left, right))]
    if not points or points[-1][0] - points[0][0] < 200:
        return {}
    windows = {}
    for key, begin, end in (
        ("propulsion", "braking_end", "takeoff"),
        ("braking", "unweighting_end", "braking_end"),
    ):
        start, stop = number(phases.get(begin)), number(phases.get(end))
        if start is None or stop is None or stop <= start:
            continue
        candidates = [p for p in points if start <= p[0] <= stop]
        if len(candidates) < 4:
            continue
        peak, _ = max(candidates, key=lambda p: p[1])
        window_start = min(max(peak - 100, points[0][0]), points[-1][0] - 200)
        windows[key] = {"start": window_start, "end": window_start + 200, "peak_ms": peak}
    return windows


def _reason(d, gate, readiness=None, sex=None):
    rd = readiness or {}
    is_red = bool(gate["veto"] or rd.get("light") == "RED")
    if not is_red:
        return ""
    ref_sex = sex if sex in ("male", "female") else "male"
    if gate["veto"]:
        if d.get("tts_30_ms") is not None and d["tts_30_ms"] > 1300:
            return f"落地后 {d['tts_30_ms'] / 1000:.2f} 秒才站稳，今天先减少冲击。"
        checks = (
            ("tts_asym", 20, "落地冲击"),
            ("cmj_asym_ecc", 15, "下蹲制动"),
            ("ila_rsi_pct", 15, "单脚反弹"),
            ("ila_h_pct", 15, "单脚跳高"),
        )
        for key, limit, label in checks:
            if d.get(key) is not None and abs(d[key]) > limit:
                return f"{label}左右差 {abs(d[key]):.1f}%，先复查两侧出力。"
        if gate.get("mahalanobis_only_hidden"):
            return "单项差距不大，但左右差和落地指标同时偏离，先复查动作。"
        usr_danger = float(get_tier_spec("usr", ref_sex)["danger"])
        if d.get("usr") is not None and d["usr"] < usr_danger:
            return "弱侧单脚反弹跟不上双脚反弹，先复查单腿支撑。"
        return "落地冲击偏大且站稳偏慢，今天先减少冲击。"
    return "起跳或反弹状态明显回落或存在待复核项，今天先减量复核。"


def _rebound(diag, payload):
    detail = diag["hop10_detail"]
    d = diag["derived"]
    raw_sex = diag.get("normalized_input", {}).get("sex")
    ref_sex = raw_sex if raw_sex in ("male", "female") else "male"
    sdi_reg, _ = get_tier_pair("sdi_10_pct", ref_sex)
    hops = [h for h in detail.get("hops", ()) if not h.get("excluded_hop1")]
    sdi = number(d.get("sdi_10_pct"))
    out = []
    if sdi is not None or hops:
        first = detail.get("inflection_k")
        out.append({"name": "十次叉腰跳", "kind": "stiffness", "change": sdi,
                    "first": first, "count": 10, "warning": bool(first or sdi is not None and sdi > sdi_reg)})
    pogo = payload.get("radar_pogo")
    if isinstance(pogo, list) and len(pogo) == 6 and all(isinstance(row, dict) for row in pogo):
        times = [number(row.get("ct_ms"), positive=True) for row in pogo]
        if all(t is not None for t in times):
            early = median(times[:3])
            first = next((i + 1 for i, ct in enumerate(times[3:], 3) if ct > 250 or ct > early * 1.15), None)
            out.append({"name": "六次直膝跳", "kind": "contact", "change": round(100 * (median(times[3:]) / early - 1), 1),
                        "first": first, "count": 6, "warning": first is not None})
    elif number(d.get("straight10_rsi_ft"), positive=True) is not None:
        out.append({"name": "直膝连续跳", "kind": "ratio", "change": d["straight10_rsi_ft"], "warning": False})
    return out


def build_radar(diag, payload, history, date, channel, waveform=None):
    d, norm = diag["derived"], diag["normalized_input"]
    protocol = protocol_key(norm, channel)
    qc = payload.get("radar_qc")
    if not isinstance(qc, dict):
        qc = None
    mass_drift = bool(qc and qc.get("mass_drift"))
    source_type = (waveform or {}).get("source_test_type")
    wave_eligible = protocol[0] != "single" and source_type in (None, "CMJ", "CMJA")
    landing = landing_window(waveform) if wave_eligible else None
    rows = [
        ("推进", "向心净冲量", d.get("cmj_asym_con"), "propulsion"),
        ("推进", "等长推蹬峰值", _isometric_asymmetry(payload), None),
        ("制动与落地", "离心制动冲量", d.get("cmj_asym_ecc"), "braking"),
        ("制动与落地", "落地峰值" if landing else "单腿落地峰值", landing["pct"] if landing else d.get("tts_asym"), None),
    ]
    if protocol[0] == "single":
        rows = [row for row in rows if not row[3]]
    if landing and d.get("tts_asym") is not None:
        rows.append(("制动与落地", "单腿落地峰值", d["tts_asym"], None))
    rtp = rtp_values(payload, d)
    gate = diag["gates"]["safety_mahalanobis"]
    rd = diag.get("readiness") or {}
    is_red = bool(gate["veto"] or rd.get("light") == "RED")
    is_warn = bool(not is_red and (gate["warning"] or rd.get("light") == "AMBER"))
    return {
        "trend": rolling_trend(d, history, date, protocol, not mass_drift),
        "qc": qc,
        "rebound": _rebound(diag, payload),
        "sides": [{"lane": lane, "label": label, "pct": value, "phase": phase} for lane, label, value, phase in rows if number(value) is not None],
        "landing": landing,
        "phase_windows": phase_windows(waveform) if wave_eligible and waveform else {},
        "has_wave": bool(wave_eligible and (waveform or {}).get("series")),
        "safety": {"veto": is_red, "gate_a_veto": gate["veto"], "warning": is_warn,
                   "light": rd.get("light"), "reason": _reason(d, gate, rd, sex=norm.get("sex"))},
        "rtp": rtp,
        "rtp_boundary": {
            "observations_and_targets_only": True,
            "clinical_clearance_by_team": True,
            "notice": "复出跟踪仅呈现同协议多次观测与设定目标，临床复出决定由负责医疗与教练团队承担。",
        },
        "measures": collect_measures(diag, rtp, landing),
        "monitor": diag["standards"]["monitoring"].get("flag"),
        "protocol": protocol,
    }


def _isometric_asymmetry(payload):
    left = number(payload.get("rtp_hip_l"), positive=True)
    right = number(payload.get("rtp_hip_r"), positive=True)
    if left is not None and right is not None:
        asym = compute_bilateral_asymmetry(left, right)
        return round(asym["signed_asym_pct"], 1) if asym["signed_asym_pct"] is not None else None
    return None

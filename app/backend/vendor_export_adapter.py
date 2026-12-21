"""
Single-template third-party export adapter (P2-12).

Scope and honesty statement
---------------------------
* This module implements ONE long-format CSV export template ("fd_style_long_csv_v1"):
  one row per (test, trial, repetition, limb, metric). The column layout is a project
  defined *synthetic* template modelled on publicly documented concepts (tenant,
  profile, test, trial, result id, limb). It has **not** been validated against a real
  vendor export, a real tenant, or a production API. ``VALIDATION_STATUS`` states this
  explicitly and is propagated into every parse result and database payload.
* Output is routed into the existing standardised path: every athlete session becomes a
  canonical payload for ``WorkbenchService.ingest_summary`` (``normalize_vendor_payload``
  → dirty-data gate → scoped external-session idempotency/conflict handling).
* No curve is ever synthesised from summary metrics. Waveform QC is only enabled when a
  raw waveform file declares a real sampling rate and channel definitions.

Input layers
------------
``summary``  rows whose ``trial_id`` is empty (test-level vendor result)
``trial``    rows with a ``trial_id`` (per-repetition vendor result)
``waveform`` separate files starting with ``# fp_waveform_v1`` (raw force-time samples)

Columns of the long CSV template (header names are case-insensitive)::

    source_system, tenant_id, group_name, profile_id, profile_name, sex,
    session_id, test_id, trial_id, test_type, repetition,
    result_limb, action_limb, plate_side,
    recorded_utc, recorded_tz, metric_id, value, unit, scale,
    force_caliber, modified_utc

Only ``tenant_id``, ``profile_id``, ``test_id``, ``test_type``, ``recorded_utc``,
``metric_id``, ``value`` and ``unit`` are mandatory.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import math
import re
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from .constants import G_ACCEL

ADAPTER_ID = "fd_style_long_csv_v1"
ADAPTER_VERSION = "2026.12.21-v01-v02"
VALIDATION_STATUS = "synthetic_only_not_validated_with_real_export"
VALIDATION_STATUS_LABEL = "未用真实导出验证（仅本地合成样本）"
PRODUCTION_API_STATUS = "not_connected"
WAVEFORM_MARKER = "# fp_waveform_v1"

REQUIRED_COLUMNS = ("tenant_id", "profile_id", "test_id", "test_type", "recorded_utc", "metric_id", "value", "unit")
OPTIONAL_COLUMNS = (
    "source_system", "group_name", "profile_name", "sex", "session_id", "trial_id", "repetition",
    "result_limb", "action_limb", "plate_side", "recorded_tz", "scale", "force_caliber", "modified_utc",
    "cmj_protocol", "protocol", "external_load_kg", "mass_basis", "box_height_cm", "device_model",
)

# Canonical unit families. Conversion is applied exactly once, after ``scale``.
_UNIT_FACTORS: dict[str, dict[str, float]] = {
    "length_cm": {"cm": 1.0, "m": 100.0, "mm": 0.1, "in": 2.54},
    "time_ms": {"ms": 1.0, "s": 1000.0},
    "mass_kg": {"kg": 1.0, "lb": 0.45359237, "lbs": 0.45359237},
    "force_n": {"n": 1.0, "kn": 1000.0, "lbf": 4.4482216152605},
    "rsi_m_s": {"m/s": 1.0, "ratio": 1.0},
    "percent": {"%": 1.0, "pct": 1.0, "percent": 1.0},
    "stiffness_n_m": {"n/m": 1.0, "kn/m": 1000.0},
}
_CANONICAL_UNIT = {
    "length_cm": "cm", "time_ms": "ms", "mass_kg": "kg", "force_n": "N",
    "rsi_m_s": "m/s", "percent": "%", "stiffness_n_m": "N/m",
}

# Raw metric id → mapping spec. Unknown ids are retained verbatim with a warning.
METRIC_MAP: dict[str, dict[str, Any]] = {
    "BODY_WEIGHT": {"family": "mass_kg", "positive": True, "label": "体重", "targets": ["bw_kg"]},
    "JUMP_HEIGHT_IMP_MOM": {"family": "length_cm", "positive": True, "label": "跳高（冲量动量法）", "height_method": "impulse",
                            "targets": ["cmj_h_imp_cm", "cmj_h_cm", "sj_h_cm", "sl_cmj_l_h_cm", "sl_cmj_r_h_cm"]},
    "JUMP_HEIGHT_FLIGHT_TIME": {"family": "length_cm", "positive": True, "label": "跳高（腾空时间法）", "height_method": "ft",
                                "targets": ["cmj_h_ft_cm", "cmj_h_cm", "sj_h_cm", "sl_cmj_l_h_cm", "sl_cmj_r_h_cm"]},
    "CONTRACTION_TIME": {"family": "time_ms", "positive": True, "label": "起跳用时", "targets": ["cmj_ttt_ms"]},
    "RSI_MODIFIED": {"family": "rsi_m_s", "positive": True, "label": "mRSI（厂商报告值）", "targets": ["reported_rsi_mod"]},
    "CMJ_STIFFNESS": {"family": "stiffness_n_m", "positive": True, "label": "CMJ 刚度（厂商报告原值）", "targets": ["cmj_stiffness_vendor_reported"]},
    "PEAK_VERTICAL_FORCE": {"family": "force_n", "positive": True, "label": "峰值垂直力", "force": True,
                            "targets": ["imtp_pf_n (IMTP, Trial)", "cmj_pf_l_n / cmj_pf_r_n (CMJ, Left/Right, 仅 total 口径)"]},
    "ECC_BRAKING_IMPULSE_ASYM": {"family": "percent", "positive": False, "signed": True,
                                 "label": "制动冲量左右差（厂商报告值，模板约定左大为正）", "targets": ["cmj_asym_ecc"]},
    "CON_IMPULSE_ASYM": {"family": "percent", "positive": False, "signed": True,
                         "label": "向心冲量左右差（厂商报告值，模板约定左大为正）", "targets": ["cmj_asym_con"]},
}

TEST_TYPE_ALIASES = {
    "CMJ": "CMJ", "COUNTERMOVEMENT JUMP": "CMJ",
    "SJ": "SJ", "SQUAT JUMP": "SJ",
    "SLJ": "SL_CMJ", "SL_CMJ": "SL_CMJ", "SINGLE LEG CMJ": "SL_CMJ",
    "IMTP": "IMTP", "ISO MID-THIGH PULL": "IMTP",
}
LIMB_ALIASES = {
    "": "", "trial": "", "both": "", "bilateral": "", "total": "",
    "left": "L", "l": "L", "右": "R", "左": "L", "right": "R", "r": "R",
    "asym": "ASYM", "asymmetry": "ASYM",
}

_SAME_DAY_SPLIT_HOURS = 3.0


class AdapterRowError(ValueError):
    pass


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _canon_limb(value: Any) -> str:
    s = str(value or "").strip().lower()
    if s in LIMB_ALIASES:
        return LIMB_ALIASES[s]
    raise AdapterRowError(f"无法识别的侧别 {value!r}（可用 Left/Right/Both/Trial/Asym）")


def _canon_plate(value: Any) -> str:
    s = str(value or "").strip().lower()
    if s in ("dual", "dual_plate", "both", "bilateral"):
        return "DUAL"
    if s in ("plate_left",):
        return "L"
    if s in ("plate_right",):
        return "R"
    if s in LIMB_ALIASES and LIMB_ALIASES[s] in ("", "L", "R"):
        return LIMB_ALIASES[s]
    raise AdapterRowError(f"无法识别的测力板侧别 {value!r}（可用 Left/Right/Dual）")


def _parse_number(raw: str, field: str) -> float | None:
    s = str(raw if raw is not None else "").strip()
    if s == "":
        return None
    try:
        v = float(s)
    except ValueError as exc:
        raise AdapterRowError(f"{field} 不是数字：{raw!r}") from exc
    if not math.isfinite(v):
        raise AdapterRowError(f"{field} 需为有限数字：{raw!r}")
    return v


def _parse_utc(raw: str) -> datetime:
    s = str(raw or "").strip()
    if not s:
        raise AdapterRowError("recorded_utc 不能为空")
    s2 = s[:-1] + "+00:00" if s.endswith("Z") else s
    try:
        dt = datetime.fromisoformat(s2)
    except ValueError as exc:
        raise AdapterRowError(f"recorded_utc 不是 ISO 8601 时间：{raw!r}") from exc
    if dt.tzinfo is None:
        # The column is defined as UTC; a naive value is interpreted as UTC and flagged by caller.
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


_OFFSET_RE = re.compile(r"^(?:UTC)?([+-])(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE)


def _resolve_tz(raw: str) -> tuple[timezone | Any | None, str]:
    """Returns (tzinfo or None, status) where status ∈ explicit_offset / iana / unknown / unresolvable."""
    s = str(raw or "").strip()
    if not s:
        return None, "unknown"
    m = _OFFSET_RE.match(s)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        hours = int(m.group(2))
        minutes = int(m.group(3) or 0)
        if hours > 14 or minutes >= 60:
            return None, "unresolvable"
        return timezone(sign * timedelta(hours=hours, minutes=minutes)), "explicit_offset"
    try:
        from zoneinfo import ZoneInfo  # noqa: PLC0415

        return ZoneInfo(s), "iana"
    except Exception:  # pragma: no cover - depends on host tz database
        return None, "unresolvable"


def _pseudonym(salt: str, value: str, prefix: str) -> str:
    digest = hmac.new(salt.encode("utf-8"), str(value).encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{prefix}_{digest[:12]}"


def _read_rows(text: str) -> tuple[list[str], list[dict[str, str]]]:
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        return [], []
    sample = lines[0]
    delim = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO("\n".join(lines)), delimiter=delim)
    headers = [str(h or "").strip().lower() for h in (reader.fieldnames or [])]
    reader.fieldnames = headers
    rows = []
    for r in reader:
        rows.append({k: (str(v).strip() if v is not None else "") for k, v in r.items() if k})
    return headers, rows


# ---------------------------------------------------------------------------
# waveform layer (V01 verification + compact raw signal archive helpers)
# ---------------------------------------------------------------------------
def encode_raw_signal_blob(
    time_s: list[float],
    fz_l_n: list[float] | None,
    fz_r_n: list[float] | None,
    fz_tot_n: list[float],
    *,
    sample_rate_hz: float,
    channels: list[str],
) -> dict[str, Any]:
    """Losslessly packs verified raw signal arrays into a compact JSON-safe zlib+base64 payload."""
    payload = {
        "sample_rate_hz": float(sample_rate_hz),
        "channels": list(channels),
        "samples": len(time_s),
        "time_s": [round(float(x), 6) for x in time_s],
        "fz_l_n": [round(float(x), 4) for x in fz_l_n] if fz_l_n is not None else None,
        "fz_r_n": [round(float(x), 4) for x in fz_r_n] if fz_r_n is not None else None,
        "fz_tot_n": [round(float(x), 4) for x in fz_tot_n],
    }
    raw_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    comp = zlib.compress(raw_bytes, level=6)
    return {
        "encoding": "zlib+base64+json",
        "samples": len(time_s),
        "sample_rate_hz": float(sample_rate_hz),
        "channels": list(channels),
        "compressed_bytes": len(comp),
        "data_b64": base64.b64encode(comp).decode("ascii"),
    }


def decode_raw_signal_blob(blob: dict[str, Any] | None) -> dict[str, Any] | None:
    """Reconstructs raw signal arrays from `encode_raw_signal_blob` output for recomputation."""
    if not isinstance(blob, dict) or not blob.get("data_b64"):
        return None
    raw_bytes = zlib.decompress(base64.b64decode(str(blob["data_b64"]).encode("ascii")))
    obj = json.loads(raw_bytes.decode("utf-8"))
    return obj if isinstance(obj, dict) else None


def _has_flight_segment(fz_tot: list[float], fs: float, min_flight_s: float = 0.12) -> tuple[bool, int | None, int | None]:
    """Detects a sustained unloaded flight phase (Fz < 20 N for >= min_flight_s) followed by landing."""
    min_pts = max(6, int(round(min_flight_s * fs)))
    run_start: int | None = None
    for i, val in enumerate(fz_tot):
        if val < 20.0:
            if run_start is None:
                run_start = i
        else:
            if run_start is not None and (i - run_start) >= min_pts and run_start >= min_pts:
                # Require post-landing load >= 100 N
                post_peak = max(fz_tot[i : min(len(fz_tot), i + max(20, int(round(0.3 * fs))))], default=0.0)
                if post_peak >= 100.0:
                    return True, run_start, i
            run_start = None
    return False, None, None


def _detect_pseudo_resampling(fz_tot: list[float], actual_rate: float) -> tuple[bool, str | None, dict[str, Any]]:
    """
    Detects synthetic upsampling on dynamic waveforms (ptp > 50 N):
      - Zero-order hold (staircase repeated consecutive values)
      - Linear interpolation upsampling (collinear 2nd differences across active motion)
    Static constant calibration signals (ptp <= 50 N) are NOT flagged as pseudo-resampled.
    """
    n = len(fz_tot)
    if n < 30:
        return False, None, {"checked": False}
    ptp = max(fz_tot) - min(fz_tot)
    if ptp <= 50.0:
        return False, None, {"checked": True, "dynamic_range_n": round(ptp, 3), "static_segment": True}

    active_pairs = 0
    zero_diffs = 0
    for a, b in zip(fz_tot, fz_tot[1:]):
        if a > 20.0 and b > 20.0:
            active_pairs += 1
            if abs(b - a) < 1e-6:
                zero_diffs += 1
    zero_diff_ratio = (zero_diffs / active_pairs) if active_pairs else 0.0
    if active_pairs >= 20 and zero_diff_ratio > 0.45:
        return True, "WAVEFORM_PSEUDO_RESAMPLED_ZOH", {
            "checked": True,
            "zero_diff_ratio": round(zero_diff_ratio, 4),
            "dynamic_range_n": round(ptp, 3),
        }

    # Linear interpolation upsampling check (only relevant when claiming/measuring >= 400 Hz)
    lin_checked = 0
    lin_hits = 0
    if actual_rate >= 400.0:
        for i in range(1, n - 1):
            a, b, c = fz_tot[i - 1], fz_tot[i], fz_tot[i + 1]
            if a > 20.0 and b > 20.0 and c > 20.0:
                d1 = b - a
                d2 = c - b
                if abs(d1) > 1e-3 and abs(d2) > 1e-3:
                    lin_checked += 1
                    if abs(d2 - d1) < 1e-6:
                        lin_hits += 1
    lin_ratio = (lin_hits / lin_checked) if lin_checked else 0.0
    if lin_checked >= 40 and lin_ratio > 0.78:
        return True, "WAVEFORM_PSEUDO_RESAMPLED_LINEAR", {
            "checked": True,
            "linear_collinear_ratio": round(lin_ratio, 4),
            "dynamic_range_n": round(ptp, 3),
        }
    return False, None, {
        "checked": True,
        "zero_diff_ratio": round(zero_diff_ratio, 4),
        "linear_collinear_ratio": round(lin_ratio, 4),
        "dynamic_range_n": round(ptp, 3),
    }


def parse_waveform_file(name: str, text: str, *, include_arrays: bool = False) -> dict[str, Any]:
    """
    Raw force-time layer parser with explicit 4-state verification (V01):
      - format_readable: valid header, declared sample rate, matching channels, >= 100 finite rows
      - qc_passed:       rate match (<=2%), strict monotonic time, no gaps/packet loss, valid polarity,
                         no clipping/saturation, stable quiet standing, no pseudo-resampling, dual-plate sync
      - analyzable:      qc_passed AND full dynamic trial suitable for biomechanical waveform engine
      - persisted:       False until actually written & verified retrievable in SQLite
    """
    norm_text = text.lstrip("\ufeff")
    file_sha256 = hashlib.sha256(norm_text.encode("utf-8")).hexdigest()
    meta: dict[str, str] = {}
    data_lines: list[str] = []
    for ln in norm_text.splitlines():
        st = ln.strip()
        if not st:
            continue
        if st.startswith("#"):
            body = st.lstrip("#").strip()
            for part in body.split(","):
                if "=" in part:
                    k, v = part.split("=", 1)
                    meta[k.strip().lower()] = v.strip()
            continue
        data_lines.append(st)

    declared_sync = meta.get("plate_sync_verified", meta.get("clock_sync_verified", ""))
    sync_flag_false = str(declared_sync).strip().lower() in ("false", "0", "no")
    sync_flag_true = str(declared_sync).strip().lower() in ("true", "1", "yes")
    sat_limit = 20000.0
    if meta.get("saturation_n"):
        try:
            sat_val = float(meta["saturation_n"])
            if math.isfinite(sat_val) and sat_val > 500.0:
                sat_limit = sat_val
        except ValueError:
            pass

    out: dict[str, Any] = {
        "file": name,
        "file_sha256": file_sha256,
        "layer": "waveform",
        "source_system": meta.get("source_system", ""),
        "tenant_id": meta.get("tenant_id", ""),
        "profile_id": meta.get("profile_id", ""),
        "session_id": meta.get("session_id", ""),
        "test_id": meta.get("test_id", ""),
        "trial_id": meta.get("trial_id", ""),
        "recording_id": meta.get("recording_id", ""),
        "test_type": TEST_TYPE_ALIASES.get(meta.get("test_type", "").strip().upper(), meta.get("test_type", "").strip().upper()),
        "cmj_protocol": meta.get("cmj_protocol", meta.get("protocol", "")).strip().lower(),
        "declared_sample_rate_hz": None,
        "channels": [],
        "format_readable": False,
        "analyzable": False,
        "qc_passed": False,
        "persisted": False,
        "states": {
            "format_readable": False,
            "analyzable": False,
            "qc_passed": False,
            "persisted": False,
        },
        "qc_enabled": False,
        "qc": {},
        "reasons": [],
        "analyzable_reasons": [],
        "binding_status": "unbound",
        "binding_mode": None,
    }
    rate = None
    try:
        rate = float(meta.get("sample_rate_hz", "")) if meta.get("sample_rate_hz") else None
    except ValueError:
        rate = None
    channels = [c.strip().lower() for c in meta.get("channels", "").split("|") if c.strip()]
    out["declared_sample_rate_hz"] = rate
    out["channels"] = channels
    if not rate or not math.isfinite(rate) or rate <= 0:
        out["reasons"].append("WAVEFORM_SAMPLE_RATE_UNDECLARED")
    force_channels = [c for c in channels if c.startswith("fz")]
    if "time_s" not in channels or len(force_channels) < 1:
        out["reasons"].append("WAVEFORM_CHANNELS_UNDEFINED")
    if out["reasons"]:
        out["qc"] = {"status": "fail", "reasons": list(out["reasons"]), "note": "缺少采样率或通道声明，未启用波形质控。"}
        return out

    reader = csv.reader(io.StringIO("\n".join(data_lines)))
    header = [h.strip().lower() for h in next(reader, [])]
    if header != channels:
        out["reasons"].append("WAVEFORM_HEADER_CHANNEL_MISMATCH")
        out["qc"] = {"status": "fail", "reasons": list(out["reasons"]), "note": "波形列头与注释头 channels 声明不一致。"}
        return out

    idx_t = channels.index("time_s")
    idx_l = next((i for i, c in enumerate(channels) if c in ("fz_l_n", "fz_l", "fz_left_n", "fz_left")), None)
    idx_r = next((i for i, c in enumerate(channels) if c in ("fz_r_n", "fz_r", "fz_right_n", "fz_right")), None)
    idx_tot = next((i for i, c in enumerate(channels) if c in ("fz_n", "fz_tot_n", "fz_total_n", "fz")), None)
    if idx_l is None and idx_r is None and idx_tot is None:
        idx_tot = channels.index(force_channels[0])

    t: list[float] = []
    fz_l: list[float] = []
    fz_r: list[float] = []
    fz_tot: list[float] = []
    nan_count = 0
    for row in reader:
        if len(row) != len(channels):
            nan_count += 1
            continue
        try:
            vals = [float(x) for x in row]
        except ValueError:
            nan_count += 1
            continue
        if any(not math.isfinite(v) for v in vals):
            nan_count += 1
            continue
        t.append(vals[idx_t])
        if idx_l is not None and idx_r is not None:
            lv, rv = vals[idx_l], vals[idx_r]
            fz_l.append(lv)
            fz_r.append(rv)
            fz_tot.append(vals[idx_tot] if idx_tot is not None else (lv + rv))
        else:
            tv = vals[idx_tot] if idx_tot is not None else vals[idx_l if idx_l is not None else idx_r]
            fz_tot.append(tv)

    if len(t) < 100:
        out["reasons"].append("WAVEFORM_TOO_SHORT")
        out["qc"] = {"status": "fail", "samples": len(t), "reasons": list(out["reasons"]), "note": "有效采样点不足 100 个。"}
        return out

    out["format_readable"] = True
    out["states"]["format_readable"] = True

    dts = [b - a for a, b in zip(t, t[1:])]
    dup_steps = sum(1 for d in dts if d == 0.0)
    backward_steps = sum(1 for d in dts if d < 0.0)
    non_monotonic = dup_steps + backward_steps
    pos_dts = sorted(d for d in dts if d > 0.0)
    median_dt = pos_dts[len(pos_dts) // 2] if pos_dts else None
    actual_rate = (1.0 / median_dt) if median_dt else None
    duration_s = float(t[-1] - t[0])
    gap_count = sum(1 for d in dts if median_dt and d > 2.5 * median_dt)
    rate_mismatch = bool(actual_rate is None or abs(actual_rate - rate) / rate > 0.02)

    expected_samples = max(1, int(round(duration_s * rate)) + 1) if duration_s > 0 else len(t)
    packet_loss_ratio = max(0.0, (expected_samples - len(t)) / expected_samples) if (not rate_mismatch and expected_samples > 0) else 0.0

    # Channel polarity / direction check
    mean_fz = sum(fz_tot) / len(fz_tot)
    sorted_fz = sorted(fz_tot)
    med_fz = sorted_fz[len(sorted_fz) // 2]
    min_fz = min(fz_tot)
    max_fz = max(fz_tot)
    polarity_inverted = bool(
        mean_fz < -20.0
        or min_fz < -200.0
        or (med_fz < -5.0 and abs(min_fz) > abs(max_fz))
    )

    # Saturation / clipping check
    def _has_clipping(arr: list[float]) -> bool:
        if not arr:
            return False
        hi_run = 0
        for v in arr:
            if abs(v) >= sat_limit:
                hi_run += 1
                if hi_run >= 3:
                    return True
            else:
                hi_run = 0
        mx = max(arr)
        mn = min(arr)
        if mx >= 5000.0 and (mx - mn) > 500.0:
            flat_run = 0
            for v in arr:
                if abs(v - mx) < 1e-6:
                    flat_run += 1
                    if flat_run >= 5:
                        return True
                else:
                    flat_run = 0
        return False

    saturation_detected = _has_clipping(fz_tot) or _has_clipping(fz_l) or _has_clipping(fz_r)

    # Pseudo-resampling check
    pseudo_flag, pseudo_code, pseudo_detail = _detect_pseudo_resampling(fz_tot, actual_rate or rate)

    # Flight detection & dual-plate sync + quiet standing stability
    has_flight, idx_to_est, idx_land_est = _has_flight_segment(fz_tot, actual_rate or rate)
    dual_plate = bool(fz_l and fz_r)
    dual_sync_lag_ms = None
    dual_desync = False
    if dual_plate and has_flight and idx_to_est is not None and idx_land_est is not None:
        win_lo = max(0, idx_to_est - int(round(0.2 * (actual_rate or rate))))
        win_hi = min(len(t) - 1, idx_land_est + int(round(0.2 * (actual_rate or rate))))
        l_to = next((i for i in range(win_lo, idx_land_est) if fz_l[i] < 10.0), None)
        r_to = next((i for i in range(win_lo, idx_land_est) if fz_r[i] < 10.0), None)
        if l_to is not None and r_to is not None:
            dual_sync_lag_ms = round(abs(t[l_to] - t[r_to]) * 1000.0, 2)
            if dual_sync_lag_ms > 60.0:
                dual_desync = True

    # Quiet-standing stability check
    quiet_ok = True
    quiet_bw_kg = None
    quiet_sigma_n = None
    if not polarity_inverted:
        if duration_s >= 0.8:
            # Inspect pre-flight quiet window (best 0.4s window in first half or before takeoff)
            search_end = idx_to_est if (has_flight and idx_to_est is not None) else len(fz_tot)
            win_pts = max(20, int(round(0.4 * (actual_rate or rate))))
            if search_end >= win_pts:
                best_sd = None
                best_mean = None
                step_q = max(1, win_pts // 10)
                for s_i in range(0, search_end - win_pts + 1, step_q):
                    seg = fz_tot[s_i : s_i + win_pts]
                    m_seg = sum(seg) / len(seg)
                    if m_seg < 18.0 * G_ACCEL or m_seg > 190.0 * G_ACCEL:
                        continue
                    sd_seg = math.sqrt(sum((x - m_seg) ** 2 for x in seg) / len(seg))
                    if best_sd is None or sd_seg < best_sd:
                        best_sd = sd_seg
                        best_mean = m_seg
                if best_sd is None or best_mean is None:
                    quiet_ok = False
                else:
                    quiet_bw_kg = round(best_mean / G_ACCEL, 2)
                    quiet_sigma_n = round(best_sd, 3)
                    if best_sd > max(25.0, 0.04 * best_mean):
                        quiet_ok = False
            else:
                quiet_ok = False
        else:
            # Short segment (<0.8s, e.g. quiet standing calibration snippet)
            m_seg = mean_fz
            sd_seg = math.sqrt(sum((x - m_seg) ** 2 for x in fz_tot) / len(fz_tot))
            quiet_sigma_n = round(sd_seg, 3)
            quiet_bw_kg = round(m_seg / G_ACCEL, 2) if m_seg > 0 else None
            if m_seg < 100.0 or sd_seg > max(25.0, 0.04 * m_seg):
                quiet_ok = False

    qc_failures: list[str] = []
    if rate_mismatch:
        qc_failures.append("WAVEFORM_RATE_MISMATCH")
    if backward_steps > 0:
        qc_failures.append("WAVEFORM_NON_MONOTONIC_TIME")
    if dup_steps > 0:
        qc_failures.append("WAVEFORM_DUPLICATE_TIMESTAMPS")
    if gap_count > 0:
        qc_failures.append("WAVEFORM_TIMESTAMP_GAPS")
    if packet_loss_ratio > 0.01:
        qc_failures.append("WAVEFORM_PACKET_LOSS")
    if nan_count > 0:
        qc_failures.append("WAVEFORM_INVALID_ROWS")
    if polarity_inverted:
        qc_failures.append("WAVEFORM_CHANNEL_POLARITY_INVERTED")
    if saturation_detected:
        qc_failures.append("WAVEFORM_SATURATION_CLIPPING")
    if pseudo_flag and pseudo_code:
        qc_failures.append(pseudo_code)
    if sync_flag_false:
        qc_failures.append("WAVEFORM_DUAL_PLATE_SYNC_UNVERIFIED")
    if dual_desync:
        qc_failures.append("WAVEFORM_DUAL_PLATE_DESYNC")
    if not quiet_ok:
        qc_failures.append("WAVEFORM_QUIET_STANDING_UNSTABLE")

    qc_passed = len(qc_failures) == 0
    analyzable_reasons: list[str] = []
    if not qc_passed:
        analyzable_reasons.extend(qc_failures)
    else:
        if duration_s < 0.8:
            analyzable_reasons.append("WAVEFORM_NOT_FULL_TRIAL_SHORT_DURATION")
        elif quiet_bw_kg is None or not (18.0 <= quiet_bw_kg <= 190.0):
            analyzable_reasons.append("WAVEFORM_INVALID_STANDING_MASS")
        elif out["test_type"] in ("", "CMJ", "SJ", "SL_CMJ") and not has_flight:
            analyzable_reasons.append("WAVEFORM_NO_VALID_FLIGHT_PHASE")
    analyzable = qc_passed and len(analyzable_reasons) == 0

    out["reasons"] = list(qc_failures)
    out["analyzable_reasons"] = analyzable_reasons
    out["qc_passed"] = qc_passed
    out["analyzable"] = analyzable
    out["persisted"] = False
    out["states"] = {
        "format_readable": True,
        "analyzable": analyzable,
        "qc_passed": qc_passed,
        "persisted": False,
    }
    out["qc_enabled"] = bool(qc_passed)
    out["qc"] = {
        "samples": len(t),
        "duration_s": round(duration_s, 6),
        "declared_rate_hz": rate,
        "actual_median_rate_hz": round(actual_rate, 3) if actual_rate else None,
        "rate_mismatch": rate_mismatch,
        "non_monotonic_steps": non_monotonic,
        "duplicate_timestamp_steps": dup_steps,
        "backward_timestamp_steps": backward_steps,
        "gap_count": gap_count,
        "packet_loss_ratio": round(packet_loss_ratio, 4),
        "invalid_rows": nan_count,
        "polarity_inverted": polarity_inverted,
        "saturation_detected": saturation_detected,
        "pseudo_resampling_detected": pseudo_flag,
        "pseudo_resampling_detail": pseudo_detail,
        "quiet_standing_ok": quiet_ok,
        "quiet_bw_kg": quiet_bw_kg,
        "quiet_sigma_n": quiet_sigma_n,
        "dual_plate": dual_plate,
        "dual_plate_sync_lag_ms": dual_sync_lag_ms,
        "dual_plate_desync": dual_desync,
        "clock_sync_verified": sync_flag_true,
        "has_flight_phase": has_flight,
        "status": "pass" if qc_passed else "review",
        "reasons": list(qc_failures),
        "note": (
            "波形完整性与信号质控通过，可接入通道 B 解算与持久化。"
            if analyzable
            else (
                "波形格式与基础时钟质控通过，但不含完整可分析跳跃试次（未生成跳跃解算指标）。"
                if qc_passed
                else f"波形质控未通过（{', '.join(qc_failures)}），已阻止启用通道 B 解算。"
            )
        ),
    }
    if include_arrays:
        out["_raw_arrays"] = {
            "time_s": t,
            "fz_l_n": fz_l if dual_plate else None,
            "fz_r_n": fz_r if dual_plate else None,
            "fz_tot_n": fz_tot,
            "sample_rate_hz": rate,
            "channels": channels,
            "clock_sync_verified": sync_flag_true,
            "is_prefiltered": str(meta.get("is_prefiltered", "true")).strip().lower() not in ("false", "0", "no"),
        }
    return out


# ---------------------------------------------------------------------------
# main parser
# ---------------------------------------------------------------------------
VALID_TRIAL_SELECTION_MODES = ("explicit_selection", "selected_rep", "valid_mean", "best_rep")


def parse_export(
    files: Iterable[dict[str, str]],
    *,
    default_tz: str | None = None,
    athlete_id_map: dict[str, str] | None = None,
    include_waveform_arrays: bool = False,
    strict_waveform_binding: bool = False,
    trial_selection_mode: str = "explicit_selection",
    selected_trials: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Parses one or more export files (summary/trial long CSV + optional waveform files)."""
    files = list(files or [])
    if not files:
        raise ValueError("请提供至少一个导出文件（files: [{name, text}]）。")
    sel_mode = str(trial_selection_mode or "explicit_selection").strip().lower()
    if sel_mode not in VALID_TRIAL_SELECTION_MODES:
        raise ValueError(f"trial_selection_mode 须为 {' / '.join(VALID_TRIAL_SELECTION_MODES)}。")
    sel_map = {str(k).strip(): str(v).strip() for k, v in (selected_trials or {}).items() if str(k).strip() and str(v).strip()}
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    waveforms: list[dict[str, Any]] = []
    raw_records: list[dict[str, Any]] = []
    unknown_metrics: dict[str, int] = {}
    file_headers: dict[str, list[str]] = {}
    row_audit_log: list[dict[str, Any]] = []

    # Deterministic processing regardless of file order.
    for f in sorted(files, key=lambda x: (str(x.get("name", "")), hashlib.sha1(str(x.get("text", "")).encode("utf-8")).hexdigest())):
        name = str(f.get("name") or "export.csv")
        text = str(f.get("text") or "")
        if text.lstrip("\ufeff").lstrip().startswith(WAVEFORM_MARKER):
            waveforms.append(parse_waveform_file(name, text.lstrip("\ufeff"), include_arrays=include_waveform_arrays))
            continue
        headers, rows = _read_rows(text.lstrip("\ufeff"))
        file_headers[name] = list(headers)
        missing_cols = [c for c in REQUIRED_COLUMNS if c not in headers]
        if missing_cols:
            errors.append({"file": name, "line": 1, "code": "MISSING_COLUMNS", "message": f"缺少必需列：{', '.join(missing_cols)}"})
            row_audit_log.append({"file": name, "line": 1, "action": "error", "code": "MISSING_COLUMNS"})
            continue
        for idx, row in enumerate(rows, start=2):
            try:
                raw_records.append(_parse_row(row, name, idx, default_tz, warnings))
            except AdapterRowError as exc:
                errors.append({"file": name, "line": idx, "code": "ROW_INVALID", "message": str(exc)})
                row_audit_log.append({"file": name, "line": idx, "action": "error", "code": "ROW_INVALID", "detail": str(exc)})

    # Exact duplicate rows → skipped; same key with changed content → revision handling.
    by_key: dict[tuple, list[dict[str, Any]]] = {}
    for rec in raw_records:
        by_key.setdefault(rec["row_key"], []).append(rec)
    records: list[dict[str, Any]] = []
    duplicate_rows = 0
    revisions: list[dict[str, Any]] = []
    for key in sorted(by_key, key=lambda k: tuple(str(x) for x in k)):
        group = by_key[key]
        uniq: dict[str, dict[str, Any]] = {}
        for rec in group:
            if rec["content_hash"] in uniq:
                row_audit_log.append({"row_ref": rec["row_ref"], "action": "skipped_duplicate", "row_key": list(key)})
            else:
                uniq[rec["content_hash"]] = rec
        duplicate_rows += len(group) - len(uniq)
        variants = sorted(uniq.values(), key=lambda r: (r["modified_utc"] or "", r["content_hash"]))
        if len(variants) == 1:
            records.append(variants[0])
            row_audit_log.append({"row_ref": variants[0]["row_ref"], "action": "accepted", "row_key": list(key)})
            continue
        stamps = [v["modified_utc"] for v in variants]
        if stamps[-1] and stamps[-1] != stamps[-2]:
            current = dict(variants[-1])
            current["superseded_versions"] = [
                {"modified_utc": v["modified_utc"], "raw_value": v["raw_value"], "unit": v["unit"], "row_ref": v["row_ref"]}
                for v in variants[:-1]
            ]
            records.append(current)
            revisions.append({"row_key": list(key), "kept_modified_utc": stamps[-1], "superseded": len(variants) - 1})
            row_audit_log.append({"row_ref": current["row_ref"], "action": "accepted_revision", "superseded": len(variants) - 1, "row_key": list(key)})
            warnings.append({"code": "ROW_REVISED_WITHIN_IMPORT", "row_ref": current["row_ref"],
                             "message": f"同一结果键存在 {len(variants)} 个版本，按更新时间保留最新版本，旧版本保留在 superseded_versions。"})
        else:
            for v in variants:
                errors.append({"file": v["row_ref"].split(":")[0], "line": int(v["row_ref"].split(":")[-1]),
                               "code": "ROW_CONFLICT_SAME_VERSION",
                               "message": f"结果键 {list(key)} 有内容不同但更新标识相同的多行，未采用任何一行。"})
                row_audit_log.append({"row_ref": v["row_ref"], "action": "conflict_rejected", "code": "ROW_CONFLICT_SAME_VERSION", "row_key": list(key)})

    for rec in records:
        if rec["metric_id"] not in METRIC_MAP:
            unknown_metrics[rec["metric_id"]] = unknown_metrics.get(rec["metric_id"], 0) + 1
    for mid, cnt in sorted(unknown_metrics.items()):
        warnings.append({"code": "UNKNOWN_METRIC_RETAINED", "metric_id": mid,
                         "message": f"未映射的原始指标 {mid}（{cnt} 行）已原样保留，未进入标准化计算。"})

    sessions, quarantined_waveforms, dup_wf_count = _build_sessions(
        records,
        waveforms,
        athlete_id_map or {},
        warnings,
        strict_waveform_binding=strict_waveform_binding,
        trial_selection_mode=sel_mode,
        selected_trials=sel_map,
    )
    public_waveforms = [{k: v for k, v in w.items() if k != "_raw_arrays"} for w in waveforms]
    return {
        "adapter": ADAPTER_ID,
        "adapter_version": ADAPTER_VERSION,
        "validation_status": VALIDATION_STATUS,
        "validation_status_label": VALIDATION_STATUS_LABEL,
        "production_api_status": PRODUCTION_API_STATUS,
        "trial_selection_mode": sel_mode,
        "selected_trials": sel_map,
        "file_headers": file_headers,
        "row_audit_log": row_audit_log,
        "records": records,
        "sessions": sessions,
        "waveforms": public_waveforms,
        "quarantined_waveforms": quarantined_waveforms,
        "duplicate_waveforms_skipped": dup_wf_count,
        "unknown_metrics": unknown_metrics,
        "duplicate_rows_skipped": duplicate_rows,
        "revisions": revisions,
        "warnings": warnings,
        "errors": errors,
    }


def _parse_row(row: dict[str, str], fname: str, line: int, default_tz: str | None, warnings: list) -> dict[str, Any]:
    for col in ("tenant_id", "profile_id", "test_id", "metric_id"):
        if not row.get(col):
            raise AdapterRowError(f"{col} 不能为空（外部唯一标识不可由姓名或日期替代）")
    tt_raw = row.get("test_type", "")
    test_type = TEST_TYPE_ALIASES.get(tt_raw.strip().upper())
    if not test_type:
        test_type = tt_raw.strip().upper() or "UNKNOWN"
    rep_raw = row.get("repetition", "")
    repetition = None
    if rep_raw:
        rv = _parse_number(rep_raw, "repetition")
        if rv is None or rv < 1 or not float(rv).is_integer():
            raise AdapterRowError("repetition 需为正整数")
        repetition = int(rv)
    result_limb = _canon_limb(row.get("result_limb", ""))
    action_limb = _canon_limb(row.get("action_limb", ""))
    plate_side = _canon_plate(row.get("plate_side", ""))
    utc = _parse_utc(row.get("recorded_utc", ""))
    tz_raw = row.get("recorded_tz", "") or ""
    tz_info, tz_status = _resolve_tz(tz_raw)
    if tz_info is None and default_tz:
        tz_info, st2 = _resolve_tz(default_tz)
        tz_status = "assumed_default" if tz_info is not None else st2
    if tz_info is not None:
        local = utc.astimezone(tz_info)
    else:
        local = utc
    metric_id = row["metric_id"].strip().upper()
    unit = row.get("unit", "").strip()
    raw_value = row.get("value", "")
    value = _parse_number(raw_value, "value")
    scale_raw = row.get("scale", "")
    scale = _parse_number(scale_raw, "scale") if scale_raw else 1.0
    if scale is None or scale == 0:
        raise AdapterRowError("scale 不能为 0 或空白（缺省请留空列，等同 1）")
    value_state = "missing" if value is None else ("zero" if value == 0 else "measured")
    scaled = None if value is None else value * scale
    spec = METRIC_MAP.get(metric_id)
    canonical_value = None
    canonical_unit = None
    unit_status = "unmapped_metric"
    if spec:
        fam = spec["family"]
        factor = _UNIT_FACTORS[fam].get(unit.lower())
        canonical_unit = _CANONICAL_UNIT[fam]
        if factor is None:
            unit_status = "unit_unrecognised"
        else:
            unit_status = "converted"
            canonical_value = None if scaled is None else scaled * factor
    caliber = str(row.get("force_caliber", "") or "").strip().lower()
    if caliber in ("gross", "system", "total"):
        caliber = "total"
    elif caliber in ("net", "net_of_bw", "net_force"):
        caliber = "net"
    elif caliber:
        caliber = "unrecognised:" + caliber
    else:
        caliber = "unspecified"
    rec = {
        "source_system": (row.get("source_system") or "fd_style").strip() or "fd_style",
        "tenant_id": row["tenant_id"],
        "group_name": row.get("group_name", ""),
        "profile_id": row["profile_id"],
        "profile_name": row.get("profile_name", ""),
        "sex": row.get("sex", ""),
        "session_id_ext": row.get("session_id", ""),
        "test_id": row["test_id"],
        "trial_id": row.get("trial_id", ""),
        "layer": "trial" if row.get("trial_id") else "summary",
        "test_type": test_type,
        "test_type_raw": tt_raw,
        "repetition": repetition,
        "result_limb": result_limb,
        "action_limb": action_limb,
        "plate_side": plate_side,
        "recorded_utc": utc.isoformat().replace("+00:00", "Z"),
        "recorded_tz": tz_raw,
        "tz_status": tz_status,
        "local_datetime": local.isoformat(),
        "local_date": local.date().isoformat(),
        "local_time": local.strftime("%H:%M"),
        "metric_id": metric_id,
        "raw_value": raw_value,
        "value": value,
        "value_state": value_state,
        "unit": unit,
        "scale": scale,
        "scaled_value": scaled,
        "canonical_value": canonical_value,
        "canonical_unit": canonical_unit,
        "unit_status": unit_status,
        "force_caliber": caliber,
        "cmj_protocol": (row.get("cmj_protocol") or row.get("protocol") or "").strip().lower(),
        "external_load_kg": _parse_number(row.get("external_load_kg", ""), "external_load_kg") if row.get("external_load_kg") else None,
        "mass_basis": (row.get("mass_basis") or "").strip().lower(),
        "box_height_cm": _parse_number(row.get("box_height_cm", ""), "box_height_cm") if row.get("box_height_cm") else None,
        "device_model": (row.get("device_model") or "").strip(),
        "modified_utc": row.get("modified_utc", ""),
        "row_ref": f"{fname}:{line}",
    }
    rec["row_key"] = (
        rec["source_system"], rec["tenant_id"], rec["profile_id"], rec["test_id"], rec["trial_id"],
        rec["repetition"] or 0, rec["result_limb"], rec["action_limb"], metric_id,
    )
    rec["content_hash"] = hashlib.sha1(
        "|".join(str(x) for x in (raw_value, unit, scale, caliber, rec["recorded_utc"], tz_raw, rec["modified_utc"])).encode("utf-8")
    ).hexdigest()[:16]
    return rec


def _select_value(
    recs: list[dict[str, Any]],
    warnings: list,
    ctx: str,
    *,
    trial_selection_mode: str = "explicit_selection",
    selected_trials: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """
    V12 multi-rep trial selection contract:
      - Summary layer wins when present.
      - Single trial is used directly.
      - Multiple trials:
          * 'explicit_selection' (default): warns TRIAL_SELECTION_REQUIRED with available_trials (never silent mean/best!)
          * 'selected_rep': picks the exact coach-specified trial_id from selected_trials[test_id]
          * 'valid_mean': computes explicit mean over valid numeric trials and tags selection_policy='valid_mean'
          * 'best_rep': picks highest valid numeric trial and tags selection_policy='best_rep'
    """
    summary = [r for r in recs if r["layer"] == "summary"]
    pool = summary if summary else [r for r in recs if r["layer"] == "trial"]
    if not pool:
        return None
    if len(pool) == 1:
        out = dict(pool[0])
        out["selection_policy"] = "summary_layer" if summary else "single_trial"
        return out
    if summary:
        warnings.append({
            "code": "TRIAL_SELECTION_REQUIRED",
            "context": ctx,
            "available_trials": [r.get("test_id") for r in pool],
            "message": f"{ctx} 存在 {len(pool)} 条测试级汇总结果，未自动选择。",
        })
        return None

    sel_map = selected_trials or {}
    # Check explicit per-test trial selection first (applies under selected_rep OR explicit_selection if caller supplied selected_trials)
    chosen = [r for r in pool if sel_map.get(r["test_id"]) and r["trial_id"] == sel_map[r["test_id"]]]
    if len(chosen) == 1:
        out = dict(chosen[0])
        out["selection_policy"] = "selected_rep"
        out["available_trial_ids"] = [r["trial_id"] for r in pool]
        return out

    if trial_selection_mode == "valid_mean":
        valid_pool = [r for r in pool if r.get("canonical_value") is not None and r.get("value_state") == "measured"]
        if not valid_pool:
            return None
        avg_val = sum(float(r["canonical_value"]) for r in valid_pool) / len(valid_pool)
        out = dict(valid_pool[0])
        out["canonical_value"] = avg_val
        out["selection_policy"] = "valid_mean"
        out["aggregated_trial_ids"] = [r["trial_id"] for r in valid_pool]
        out["trial_count"] = len(valid_pool)
        return out

    if trial_selection_mode == "best_rep":
        valid_pool = [r for r in pool if r.get("canonical_value") is not None and r.get("value_state") == "measured"]
        if not valid_pool:
            return None
        best = max(valid_pool, key=lambda r: float(r["canonical_value"]))
        out = dict(best)
        out["selection_policy"] = "best_rep"
        out["available_trial_ids"] = [r["trial_id"] for r in valid_pool]
        return out

    warnings.append({
        "code": "TRIAL_SELECTION_REQUIRED",
        "context": ctx,
        "available_trials": [
            {"test_id": r["test_id"], "trial_id": r["trial_id"], "repetition": r["repetition"], "value": r["canonical_value"], "unit": r["canonical_unit"]}
            for r in pool
        ],
        "message": f"{ctx} 存在 {len(pool)} 个试次结果且无测试级汇总，未自动取均值或最佳值；请指定 selected_trials 或显式 trial_selection_mode（原始试次全部保留）。",
    })
    return None


def _bind_waveforms_to_sessions(
    sessions: list[dict[str, Any]],
    waveforms: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    *,
    strict_waveform_binding: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    """
    Composite-provenance waveform binding (V02):
      - Binds using (source_system, tenant_id, profile_id, session_id, test_id, trial_id / recording_id).
      - Deduplicates exact identical waveform files (same sha256 + provenance key).
      - Quarantines ambiguous matches (e.g. cross-tenant or cross-profile test_id collision),
        multi-rep ambiguity (missing trial_id/recording_id when a test has >1 trials),
        provenance mismatches, and duplicate-key conflicts (different file content claiming
        the same key — never silently overwrites).
    """
    quarantined: list[dict[str, Any]] = []
    duplicate_wf_skipped = 0

    # Prepare session lookup indexes
    sess_meta: list[tuple[int, dict[str, Any], set[str], dict[str, set[str]]]] = []
    for idx, s in enumerate(sessions):
        tids = set(s["test_ids"])
        trials_by_test: dict[str, set[str]] = {}
        for tid, tr_id in s.get("_trial_pairs", ()):
            if tr_id:
                trials_by_test.setdefault(tid, set()).add(tr_id)
        sess_meta.append((idx, s, tids, trials_by_test))

    # Deduplicate exact identical waveform files first
    seen_exact: set[tuple[str, str, str, str, str, str, str, str]] = set()
    unique_waveforms: list[dict[str, Any]] = []
    for wf in waveforms:
        ekey = (
            wf.get("file_sha256", ""),
            wf.get("source_system", ""),
            wf.get("tenant_id", ""),
            wf.get("profile_id", ""),
            wf.get("session_id", ""),
            wf.get("test_id", ""),
            wf.get("trial_id", ""),
            wf.get("recording_id", ""),
        )
        if ekey in seen_exact:
            duplicate_wf_skipped += 1
            warnings.append({
                "code": "WAVEFORM_DUPLICATE_FILE_SKIPPED",
                "file": wf.get("file"),
                "message": f"波形文件 {wf.get('file')} 与已读取波形内容和来源键完全相同，已幂等去重跳过。",
            })
            continue
        seen_exact.add(ekey)
        unique_waveforms.append(wf)

    # First pass: determine candidate binding target for each unique waveform
    # Track claims per (session_idx, test_id, trial_or_recording_key) to detect silent overwrite conflicts!
    provisional_claims: dict[tuple[int, str, str], list[dict[str, Any]]] = {}

    def _quarantine(wf: dict[str, Any], code: str, message: str, **extra: Any) -> None:
        wf["binding_status"] = "quarantined"
        wf["binding_mode"] = None
        entry = {
            "file": wf.get("file"),
            "file_sha256": wf.get("file_sha256"),
            "code": code,
            "message": message,
            "provenance": {
                "source_system": wf.get("source_system") or None,
                "tenant_id": wf.get("tenant_id") or None,
                "profile_id": wf.get("profile_id") or None,
                "session_id": wf.get("session_id") or None,
                "test_id": wf.get("test_id") or None,
                "trial_id": wf.get("trial_id") or None,
                "recording_id": wf.get("recording_id") or None,
            },
            "states": dict(wf.get("states") or {}),
            "qc_reasons": list(wf.get("reasons") or []),
            **extra,
        }
        quarantined.append(entry)
        warnings.append({"code": code, "file": wf.get("file"), "message": message, **extra})

    for wf in unique_waveforms:
        wf_tid = str(wf.get("test_id") or "").strip()
        wf_src = str(wf.get("source_system") or "").strip()
        wf_ten = str(wf.get("tenant_id") or "").strip()
        wf_pro = str(wf.get("profile_id") or "").strip()
        wf_sid = str(wf.get("session_id") or "").strip()
        wf_tri = str(wf.get("trial_id") or "").strip()
        wf_rec = str(wf.get("recording_id") or "").strip()

        if not wf_tid:
            _quarantine(wf, "WAVEFORM_MISSING_TEST_ID", f"波形文件 {wf.get('file')} 缺少 test_id，已隔离拒绝关联。")
            continue

        # Sessions that contain this test_id at all
        tid_hits = [(idx, s, trials_by_test) for idx, s, tids, trials_by_test in sess_meta if wf_tid in tids]
        if not tid_hits:
            _quarantine(
                wf,
                "WAVEFORM_UNMATCHED_TEST_ID",
                f"波形文件 {wf.get('file')} 的 test_id={wf_tid} 未匹配到任何测试场次，已隔离。",
            )
            continue

        # Filter by every supplied provenance key
        matches: list[tuple[int, dict[str, Any], dict[str, set[str]]]] = []
        for idx, s, trials_by_test in tid_hits:
            if wf_src and wf_src != s["source_system"]:
                continue
            if wf_ten and wf_ten != s["tenant_id"]:
                continue
            if wf_pro and wf_pro != s["profile_id"]:
                continue
            if wf_sid and wf_sid != s["external_session_id"]:
                continue
            if wf_tri:
                known_trials = trials_by_test.get(wf_tid, set())
                if known_trials and wf_tri not in known_trials:
                    continue
            matches.append((idx, s, trials_by_test))

        if len(matches) == 0:
            _quarantine(
                wf,
                "WAVEFORM_PROVENANCE_MISMATCH",
                f"波形文件 {wf.get('file')} 的来源键（source/tenant/profile/session/trial）与 test_id={wf_tid} 对应场次不一致，已隔离拒绝跨归属关联。",
            )
            continue

        if len(matches) > 1:
            colliding = [f"{s['source_org']}/{s['profile_id']}/{s['external_session_id']}" for _, s, _ in matches]
            missing_keys = [k for k, v in (
                ("source_system", wf_src), ("tenant_id", wf_ten), ("profile_id", wf_pro), ("session_id", wf_sid)
            ) if not v]
            _quarantine(
                wf,
                "WAVEFORM_BINDING_AMBIGUOUS",
                f"波形文件 {wf.get('file')} 在多个租户或档案间存在歧义（匹配 {len(matches)} 个场次：{', '.join(colliding)}），"
                f"缺少完整来源键（{', '.join(missing_keys) or 'trial_id'}），已隔离拒绝关联。",
                colliding_sessions=colliding,
                missing_keys=missing_keys,
            )
            continue

        idx, s, trials_by_test = matches[0]
        known_trials = trials_by_test.get(wf_tid, set())
        if len(known_trials) > 1 and not wf_tri and not wf_rec:
            _quarantine(
                wf,
                "WAVEFORM_TRIAL_AMBIGUOUS",
                f"波形文件 {wf.get('file')} 对应 test_id={wf_tid} 存在 {len(known_trials)} 个试次（{', '.join(sorted(known_trials))}），"
                "但波形头未指定 trial_id 或 recording_id，已隔离拒绝模糊绑定。",
                available_trials=sorted(known_trials),
            )
            continue

        has_full_composite = bool(wf_src and wf_ten and wf_pro and wf_tid and (not known_trials or wf_tri or wf_rec))
        if strict_waveform_binding and not has_full_composite:
            missing_keys = [k for k, v in (
                ("source_system", wf_src), ("tenant_id", wf_ten), ("profile_id", wf_pro),
                ("trial_id/recording_id", wf_tri or wf_rec if known_trials else "ok"),
            ) if not v]
            _quarantine(
                wf,
                "WAVEFORM_INCOMPLETE_PROVENANCE_KEY",
                f"严格绑定模式下，波形文件 {wf.get('file')} 缺少完整联合来源键（{', '.join(missing_keys)}），已隔离。",
                missing_keys=missing_keys,
            )
            continue

        wf["_target_session_idx"] = idx
        wf["_binding_mode"] = "composite_exact" if has_full_composite else "legacy_unique_test_id"
        if not has_full_composite:
            missing_keys = [k for k, v in (("source_system", wf_src), ("tenant_id", wf_ten), ("profile_id", wf_pro)) if not v]
            wf["_legacy_missing_keys"] = missing_keys
        claim_slot = wf_tri or wf_rec or "__test_level__"
        provisional_claims.setdefault((idx, wf_tid, claim_slot), []).append(wf)

    # Second pass: resolve conflicts where two DIFFERENT waveform files claim the exact same (session, test, trial/rec)
    bound_by_session: dict[int, list[dict[str, Any]]] = {}
    for (idx, wf_tid, claim_slot), group in provisional_claims.items():
        if len(group) > 1:
            files_list = [g.get("file") for g in group]
            for g in group:
                _quarantine(
                    g,
                    "WAVEFORM_DUPLICATE_KEY_CONFLICT",
                    f"多个内容不同的波形文件（{', '.join(str(x) for x in files_list)}）声明同一归属键 "
                    f"(test_id={wf_tid}, slot={claim_slot})，已全部隔离，未静默覆盖。",
                    conflicting_files=files_list,
                )
            continue
        wf = group[0]
        wf["binding_status"] = "bound"
        wf["binding_mode"] = wf.pop("_binding_mode", "composite_exact")
        wf.pop("_target_session_idx", None)
        missing_legacy = wf.pop("_legacy_missing_keys", None)
        if missing_legacy:
            sessions[idx]["warnings"].append({
                "code": "WAVEFORM_LEGACY_PARTIAL_BINDING",
                "file": wf.get("file"),
                "message": f"旧格式波形 {wf.get('file')} 缺少 {', '.join(missing_legacy)}，因当前批次仅唯一匹配此场次而暂行关联；建议补全完整来源键。",
            })
        bound_by_session.setdefault(idx, []).append(wf)

    # Attach bound waveforms to sessions (strip internal raw arrays from public waveform_qc, keep raw in _bound_waveforms)
    for idx, s in enumerate(sessions):
        s.pop("_trial_pairs", None)
        bound = bound_by_session.get(idx, [])
        s["_bound_waveforms"] = bound
        public_bound = [{k: v for k, v in w.items() if k != "_raw_arrays"} for w in bound]
        s["layers"]["waveform"] = len(public_bound)
        if public_bound:
            s["waveform_qc"] = public_bound
            s["has_waveform"] = any(bool(w.get("qc_passed")) for w in public_bound)
        else:
            s["has_waveform"] = False
            s["waveform_qc"] = [{
                "format_readable": False,
                "analyzable": False,
                "qc_passed": False,
                "persisted": False,
                "states": {"format_readable": False, "analyzable": False, "qc_passed": False, "persisted": False},
                "qc_enabled": False,
                "reasons": ["NO_RAW_WAVEFORM"],
                "note": "仅有概要/试次指标，未生成或推断任何力曲线。",
            }]
    return quarantined, duplicate_wf_skipped


def _build_sessions(
    records: list[dict[str, Any]],
    waveforms: list[dict[str, Any]],
    athlete_id_map: dict[str, str],
    warnings: list,
    *,
    strict_waveform_binding: bool = False,
    trial_selection_mode: str = "explicit_selection",
    selected_trials: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    # Group tests → (source, tenant, profile)
    tests: dict[tuple, dict[str, Any]] = {}
    for r in records:
        tkey = (r["source_system"], r["tenant_id"], r["profile_id"], r["test_id"])
        t = tests.setdefault(tkey, {"records": [], "utc": r["recorded_utc"], "local_dt": r["local_datetime"],
                                    "local_date": r["local_date"], "local_time": r["local_time"],
                                    "test_type": r["test_type"], "session_id_ext": r["session_id_ext"],
                                    "tz_status": r["tz_status"]})
        t["records"].append(r)
        if r["recorded_utc"] < t["utc"]:
            t.update(utc=r["recorded_utc"], local_dt=r["local_datetime"], local_date=r["local_date"],
                     local_time=r["local_time"], tz_status=r["tz_status"])
        if r["session_id_ext"] and not t["session_id_ext"]:
            t["session_id_ext"] = r["session_id_ext"]

    by_person: dict[tuple, list[tuple[tuple, dict[str, Any]]]] = {}
    for tkey, t in tests.items():
        by_person.setdefault(tkey[:3], []).append((tkey, t))

    sessions: list[dict[str, Any]] = []
    for pkey in sorted(by_person):
        source, tenant, profile = pkey
        items = sorted(by_person[pkey], key=lambda kv: (kv[1]["utc"], kv[0][3]))
        # 1) explicit vendor session id wins; 2) otherwise local date with time-gap split
        groups: dict[str, list[tuple[tuple, dict[str, Any]]]] = {}
        ambiguous_dates: set[str] = set()
        for tkey, t in items:
            if t["session_id_ext"]:
                gk = "sid:" + t["session_id_ext"]
            else:
                gk = "date:" + t["local_date"]
            groups.setdefault(gk, []).append((tkey, t))
        final_groups: list[tuple[str, list[tuple[tuple, dict[str, Any]]], bool]] = []
        for gk, gitems in groups.items():
            if gk.startswith("sid:"):
                final_groups.append((gk, gitems, False))
                continue
            cluster: list[tuple[tuple, dict[str, Any]]] = []
            last_dt = None
            clusters = []
            for tkey, t in gitems:
                dt = datetime.fromisoformat(t["utc"].replace("Z", "+00:00"))
                if last_dt is not None and (dt - last_dt).total_seconds() > _SAME_DAY_SPLIT_HOURS * 3600:
                    clusters.append(cluster)
                    cluster = []
                cluster.append((tkey, t))
                last_dt = dt
            clusters.append(cluster)
            amb = len(clusters) > 1
            if amb:
                ambiguous_dates.add(gk[5:])
            for c in clusters:
                final_groups.append((gk, c, amb))

        for gk, gitems, amb in final_groups:
            test_ids = sorted(k[3] for k, _ in gitems)
            if gk.startswith("sid:"):
                ext_sid = gk[4:]
            else:
                ext_sid = "tests-" + hashlib.sha1("|".join(test_ids).encode("utf-8")).hexdigest()[:16]
            first = min((t for _, t in gitems), key=lambda t: t["utc"])
            sess_warn: list[dict[str, Any]] = []
            if amb:
                sess_warn.append({"code": "SAME_DAY_AMBIGUOUS_SESSIONS",
                                  "message": f"{first['local_date']} 同日测试间隔超过 {_SAME_DAY_SPLIT_HOURS:g} 小时且缺少外部场次编号，已按时段拆分，请复核。"})
            tz_states = {t["tz_status"] for _, t in gitems}
            if "unknown" in tz_states or "unresolvable" in tz_states:
                sess_warn.append({"code": "TIMEZONE_UNKNOWN",
                                  "message": "缺少可解析的时区，日期按 UTC 计算，跨日归属需复核。"})
            elif "assumed_default" in tz_states:
                sess_warn.append({"code": "TIMEZONE_ASSUMED", "message": "导出未带时区，按调用方指定的默认时区换算日期。"})
            payload, meta, map_warn = _canonical_payload(
                gitems,
                trial_selection_mode=trial_selection_mode,
                selected_trials=selected_trials,
            )
            sess_warn.extend(map_warn)
            sess_records = [r for _, t in gitems for r in t["records"]]
            any_rec = sess_records[0]
            local_aid = athlete_id_map.get(profile) or f"{source}:{tenant}:{profile}"
            sex_vals = {r["sex"].strip() for r in sess_records if r["sex"].strip()}
            trial_pairs = sorted({(r["test_id"], r["trial_id"]) for r in sess_records if r["trial_id"]})
            session = {
                "athlete_id": local_aid,
                "athlete_name": any_rec["profile_name"] or profile,
                "source_system": source,
                "tenant_id": tenant,
                "profile_id": profile,
                "source_org": f"{source}:{tenant}",
                "external_session_id": ext_sid,
                "local_date": first["local_date"],
                "session_time": first["local_time"],
                "test_ids": test_ids,
                "trial_ids": sorted({tr for _, tr in trial_pairs}),
                "test_types": sorted({t["test_type"] for _, t in gitems}),
                "layers": {
                    "summary": sum(1 for r in sess_records if r["layer"] == "summary"),
                    "trial": sum(1 for r in sess_records if r["layer"] == "trial"),
                    "waveform": 0,
                },
                "has_waveform": False,
                "waveform_qc": [],
                "record_count": len(sess_records),
                "repetitions": sorted({(r["test_id"], r["repetition"] or 0, r["result_limb"]) for r in sess_records}),
                "metric_meta": meta,
                "warnings": sess_warn,
                "payload": payload,
                "_trial_pairs": trial_pairs,
            }
            payload.update({
                "athlete_id": local_aid,
                "athlete_name": session["athlete_name"],
                "source_org": session["source_org"],
                "external_session_id": ext_sid,
                "test_date": first["local_date"],
                "session_time": first["local_time"],
                "vendor": source,
            })
            if any_rec["group_name"]:
                payload["team"] = any_rec["group_name"]
            if len(sex_vals) == 1:
                payload["sex"] = next(iter(sex_vals))
            elif len(sex_vals) > 1:
                sess_warn.append({"code": "SEX_CONFLICT_IN_EXPORT", "message": "同一队员导出中性别不一致，未传递性别。"})
            if amb:
                payload["same_day_ambiguous_sessions"] = True
            sessions.append(session)

    quarantined_wf, dup_wf = _bind_waveforms_to_sessions(
        sessions, waveforms, warnings, strict_waveform_binding=strict_waveform_binding
    )
    return sessions, quarantined_wf, dup_wf


def _canonical_payload(
    gitems: list[tuple[tuple, dict[str, Any]]],
    *,
    trial_selection_mode: str = "explicit_selection",
    selected_trials: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list]:
    warn: list[dict[str, Any]] = []
    payload: dict[str, Any] = {
        "score_origin": "vendor_export",
        "vendor_adapter": ADAPTER_ID,
        "vendor_adapter_version": ADAPTER_VERSION,
        "vendor_validation_status": VALIDATION_STATUS,
        "trial_selection_mode": trial_selection_mode,
        "imtp_is_net_force": False,  # force values handed over are already total force
    }
    meta: dict[str, Any] = {}

    def meta_for(rec: dict[str, Any], key: str, value: Any, **extra) -> None:
        meta[key] = {
            "source": "vendor_export",
            "adapter": ADAPTER_ID,
            "raw_metric_id": rec["metric_id"],
            "raw_value": rec["raw_value"],
            "raw_unit": rec["unit"],
            "scale": rec["scale"],
            "canonical_value": value,
            "test_id": rec["test_id"],
            "trial_id": rec["trial_id"] or None,
            "repetition": rec["repetition"],
            "layer": rec["layer"],
            "selection_policy": rec.get("selection_policy"),
            "aggregated_trial_ids": rec.get("aggregated_trial_ids"),
            "result_limb": rec["result_limb"] or None,
            "action_limb": rec["action_limb"] or None,
            "plate_side": rec["plate_side"] or None,
            "status": "valid",
            **extra,
        }

    def usable(rec: dict[str, Any] | None, ctx: str) -> float | None:
        if rec is None:
            return None
        if rec["value_state"] == "missing":
            warn.append({"code": "VALUE_MISSING", "context": ctx, "message": f"{ctx} 原始值为空，按缺测处理（不等同于 0）。"})
            return None
        if rec["unit_status"] == "unit_unrecognised":
            warn.append({"code": "UNIT_UNRECOGNISED", "context": ctx, "message": f"{ctx} 单位 {rec['unit']!r} 无法识别，未换算。"})
            return None
        spec = METRIC_MAP[rec["metric_id"]]
        if rec["value_state"] == "zero" and spec.get("positive"):
            warn.append({"code": "ZERO_INVALID_FOR_METRIC", "context": ctx,
                         "message": f"{ctx} 原始值为 0，该指标必须为正数；原始 0 已保留，未进入计算。"})
            return None
        if rec["canonical_value"] is not None and rec["canonical_value"] < 0 and spec.get("positive"):
            warn.append({"code": "NEGATIVE_INVALID_FOR_METRIC", "context": ctx, "message": f"{ctx} 为负值，未进入计算。"})
            return None
        return rec["canonical_value"]

    by_type: dict[str, list[dict[str, Any]]] = {}
    for _, t in gitems:
        by_type.setdefault(t["test_type"], []).extend(t["records"])

    def pick(test_type: str, metric_id: str, *, limb: str = "", action_limb: str | None = None) -> dict[str, Any] | None:
        recs = [
            r for r in by_type.get(test_type, [])
            if r["metric_id"] == metric_id and r["result_limb"] == limb
            and (action_limb is None or r["action_limb"] == action_limb)
        ]
        return _select_value(
            recs,
            warn,
            f"{test_type}/{metric_id}{('/' + (action_limb or limb)) if (action_limb or limb) else ''}",
            trial_selection_mode=trial_selection_mode,
            selected_trials=selected_trials,
        )

    # Body weight: any test in the session (summary preferred), but different values must agree.
    bw_recs = [r for recs in by_type.values() for r in recs if r["metric_id"] == "BODY_WEIGHT" and r["result_limb"] == ""]
    bw_vals = []
    for r in bw_recs:
        v = usable(r, "BODY_WEIGHT")
        if v is not None:
            bw_vals.append((v, r))
    bw_kg = None
    if bw_vals:
        vs = [v for v, _ in bw_vals]
        if max(vs) - min(vs) > 1.0:
            warn.append({"code": "BODY_WEIGHT_INCONSISTENT", "message": f"同场次体重记录相差 {max(vs) - min(vs):.2f} kg，未自动选择。"})
        else:
            rec0 = sorted(bw_vals, key=lambda p: (p[1]["layer"] != "summary", p[1]["recorded_utc"]))[0][1]
            bw_kg = sum(vs) / len(vs)
            payload["bw_kg"] = bw_kg
            meta_for(rec0, "bw_kg", bw_kg, unit="kg", n_records=len(vs))

    # CMJ heights (both methods kept), contraction time, vendor mRSI
    cmj_imp_rec = pick("CMJ", "JUMP_HEIGHT_IMP_MOM")
    cmj_ft_rec = pick("CMJ", "JUMP_HEIGHT_FLIGHT_TIME")
    cmj_imp = usable(cmj_imp_rec, "CMJ/JUMP_HEIGHT_IMP_MOM")
    cmj_ft = usable(cmj_ft_rec, "CMJ/JUMP_HEIGHT_FLIGHT_TIME")
    cmj_method = None
    cmj_h_trial_id = None
    if cmj_imp is not None and cmj_imp_rec is not None:
        payload["cmj_h_imp_cm"] = cmj_imp
        payload["cmj_h_cm"] = cmj_imp
        cmj_method = "impulse"
        cmj_h_trial_id = cmj_imp_rec.get("trial_id") or None
        meta_for(cmj_imp_rec, "cmj_h_imp_cm", cmj_imp, unit="cm", method="impulse")
    if cmj_ft is not None and cmj_ft_rec is not None:
        payload["cmj_h_ft_cm"] = cmj_ft
        meta_for(cmj_ft_rec, "cmj_h_ft_cm", cmj_ft, unit="cm", method="ft")
        if cmj_method is None:
            payload["cmj_h_cm"] = cmj_ft
            cmj_method = "ft"
            cmj_h_trial_id = cmj_ft_rec.get("trial_id") or None
    if cmj_method:
        payload["cmj_height_method"] = cmj_method
        cmj_protos = {r["cmj_protocol"] for r in by_type.get("CMJ", []) if r.get("cmj_protocol")}
        if len(cmj_protos) == 1:
            proto_val = next(iter(cmj_protos))
            payload["cmj_protocol"] = proto_val
            payload["cmj_protocol_explicit"] = proto_val not in ("unspecified", "unknown")
        elif len(cmj_protos) > 1:
            payload["cmj_protocol"] = "unspecified"
            payload["cmj_protocol_explicit"] = False
            warn.append({"code": "CMJ_PROTOCOL_CONFLICT_IN_EXPORT", "message": f"同一场次 CMJ 协议存在冲突（{sorted(cmj_protos)}），已标记为 unspecified 暂停正式比较。"})
        else:
            payload["cmj_protocol"] = "akimbo"
            payload["cmj_protocol_explicit"] = False
    ext_loads = {r["external_load_kg"] for recs in by_type.values() for r in recs if r.get("external_load_kg") is not None}
    if len(ext_loads) == 1:
        payload["external_load_kg"] = next(iter(ext_loads))
    elif len(ext_loads) > 1:
        warn.append({"code": "EXTERNAL_LOAD_CONFLICT", "message": f"同场次存在不同外负荷记录（{sorted(ext_loads)} kg），请分开建场或复核。"})
    mass_bases = {r["mass_basis"] for recs in by_type.values() for r in recs if r.get("mass_basis")}
    if len(mass_bases) == 1:
        payload["mass_basis"] = next(iter(mass_bases))
    dev_models = {r["device_model"] for recs in by_type.values() for r in recs if r.get("device_model")}
    if len(dev_models) == 1:
        payload["device_model"] = next(iter(dev_models))
    ttt_rec = pick("CMJ", "CONTRACTION_TIME")
    ttt = usable(ttt_rec, "CMJ/CONTRACTION_TIME")
    if ttt is not None and ttt_rec is not None:
        ttt_tid = ttt_rec.get("trial_id") or None
        if cmj_h_trial_id and ttt_tid and cmj_h_trial_id != ttt_tid:
            warn.append({
                "code": "CROSS_TRIAL_RATIO_MISMATCH",
                "context": "CMJ/mRSI",
                "message": f"CMJ 跳高来自试次 {cmj_h_trial_id}，而起跳耗时来自试次 {ttt_tid}；禁止跨试次拼接计算 mRSI，已挂起 cmj_ttt_ms。",
            })
        else:
            payload["cmj_ttt_ms"] = ttt
            meta_for(ttt_rec, "cmj_ttt_ms", ttt, unit="ms")
    rsi = usable(pick("CMJ", "RSI_MODIFIED"), "CMJ/RSI_MODIFIED")
    if rsi is not None:
        payload["reported_rsi_mod"] = rsi
        meta_for(pick("CMJ", "RSI_MODIFIED"), "reported_rsi_mod", rsi, unit="m/s", note="厂商报告值，仅作来源记录")
    stiff_rec = pick("CMJ", "CMJ_STIFFNESS")
    stiff_v = usable(stiff_rec, "CMJ/CMJ_STIFFNESS")
    if stiff_v is not None and stiff_rec is not None:
        payload["cmj_stiffness_vendor_reported"] = stiff_v
        meta_for(stiff_rec, "cmj_stiffness_vendor_reported", stiff_v, unit="N/m", note="厂商报告刚度原值，与本地复算分开保留")

    # Vendor-reported impulse asymmetries: signed, a measured 0.0 % is a valid value (not missing).
    for metric_id, key in (("ECC_BRAKING_IMPULSE_ASYM", "cmj_asym_ecc"), ("CON_IMPULSE_ASYM", "cmj_asym_con")):
        rec = pick("CMJ", metric_id, limb="ASYM") or pick("CMJ", metric_id)
        v = usable(rec, f"CMJ/{metric_id}")
        if v is not None:
            payload[key] = v
            meta_for(rec, key, v, unit="%", method="vendor_reported",
                     sign_convention="template: 100×(L−R)/max(L,R), left larger positive — unverified for real exports")
            warn.append({"code": "VENDOR_ASYM_METHOD_UNVERIFIED", "context": key,
                         "message": f"{key} 取自厂商报告的冲量侧差，计算方法与符号约定未经真实导出核对；与本地波形复算值不可直接互换。"})

    # Bilateral CMJ per-plate peak force: only explicit total-force values (per-side BW split would be a guess).
    for side, key in (("L", "cmj_pf_l_n"), ("R", "cmj_pf_r_n")):
        rec = pick("CMJ", "PEAK_VERTICAL_FORCE", limb=side)
        v = usable(rec, f"CMJ/PEAK_VERTICAL_FORCE/{side}")
        if v is None or rec is None:
            continue
        if rec["force_caliber"] != "total":
            warn.append({"code": "FORCE_CALIBER_UNKNOWN", "context": key,
                         "message": f"{key} 口径为 {rec['force_caliber']!r}；分侧力只接受明确的总力（total），未按体重平分换算。"})
            continue
        payload[key] = v
        meta_for(rec, key, v, unit="N", force_caliber="total", note="双板 CMJ 分侧峰值力（结果侧别）")

    # SJ height: prefer the CMJ method so pairing can be same-method; never invent a method.
    sj_imp = usable(pick("SJ", "JUMP_HEIGHT_IMP_MOM"), "SJ/JUMP_HEIGHT_IMP_MOM")
    sj_ft = usable(pick("SJ", "JUMP_HEIGHT_FLIGHT_TIME"), "SJ/JUMP_HEIGHT_FLIGHT_TIME")
    sj_choice = None
    if cmj_method == "ft" and sj_ft is not None:
        sj_choice = ("ft", sj_ft, "JUMP_HEIGHT_FLIGHT_TIME")
    elif sj_imp is not None:
        sj_choice = ("impulse", sj_imp, "JUMP_HEIGHT_IMP_MOM")
    elif sj_ft is not None:
        sj_choice = ("ft", sj_ft, "JUMP_HEIGHT_FLIGHT_TIME")
    if sj_choice:
        payload["sj_h_cm"] = sj_choice[1]
        payload["sj_height_method"] = sj_choice[0]
        meta_for(pick("SJ", sj_choice[2]), "sj_h_cm", sj_choice[1], unit="cm", method=sj_choice[0])

    # Single-leg CMJ: mapped by ACTION limb (performed leg), never by result limb or plate side.
    for side, key in (("L", "sl_cmj_l_h_cm"), ("R", "sl_cmj_r_h_cm")):
        rec = None
        for mid in ("JUMP_HEIGHT_IMP_MOM", "JUMP_HEIGHT_FLIGHT_TIME"):
            # result limb may be blank/Trial or equal to the performed leg; never the plate side
            rec = pick("SL_CMJ", mid, action_limb=side) or pick("SL_CMJ", mid, limb=side, action_limb=side)
            if rec is not None:
                break
        v = usable(rec, f"SL_CMJ/{side}")
        if v is not None:
            payload[key] = v
            meta_for(rec, key, v, unit="cm", method=METRIC_MAP[rec["metric_id"]].get("height_method"))

    # IMTP peak force with explicit force caliber.
    pf_rec = pick("IMTP", "PEAK_VERTICAL_FORCE")
    pf = usable(pf_rec, "IMTP/PEAK_VERTICAL_FORCE")
    if pf is not None and pf_rec is not None:
        cal = pf_rec["force_caliber"]
        if cal == "total":
            payload["imtp_pf_n"] = pf
            meta_for(pf_rec, "imtp_pf_n", pf, unit="N", force_caliber="total", bw_added=False)
        elif cal == "net":
            if bw_kg is None:
                warn.append({"code": "NET_FORCE_WITHOUT_BODY_WEIGHT",
                             "message": "IMTP 峰值力标注为净力但缺少同场次体重，无法换算总力，未进入计算。"})
            else:
                bw_n = bw_kg * G_ACCEL
                total = pf + bw_n
                payload["imtp_pf_n"] = total
                meta_for(pf_rec, "imtp_pf_n", total, unit="N", force_caliber="net", bw_added=True,
                         bw_n=bw_n, raw_net_n=pf)
        else:
            warn.append({"code": "FORCE_CALIBER_UNKNOWN",
                         "message": f"IMTP 峰值力口径为 {cal!r}，无法确定是净力还是总力；未按品牌猜测，需人工复核后再导入。"})
    return payload, meta, warn


# ---------------------------------------------------------------------------
# field catalogue (documentation contract of the single supported template)
# ---------------------------------------------------------------------------
def field_catalog() -> dict[str, Any]:
    return {
        "adapter": ADAPTER_ID,
        "adapter_version": ADAPTER_VERSION,
        "validation_status": VALIDATION_STATUS,
        "validation_status_label": VALIDATION_STATUS_LABEL,
        "production_api_status": PRODUCTION_API_STATUS,
        "required_columns": list(REQUIRED_COLUMNS),
        "optional_columns": list(OPTIONAL_COLUMNS),
        "layers": {
            "summary": "trial_id 为空的测试级结果",
            "trial": "带 trial_id 的单次试次结果（多个试次且无汇总时不自动取均值/最佳）",
            "waveform": f"以 '{WAVEFORM_MARKER}' 开头的原始力-时间文件；仅声明采样率与通道时启用波形质控",
        },
        "units": {fam: sorted(units) for fam, units in _UNIT_FACTORS.items()},
        "force_caliber": {
            "net": "净力：按同场次体重 ×9.81 加回一次，转为总力",
            "total": "总力（gross/system 同义）：不再加体重",
            "unspecified/其他": "不进入计算，提示人工复核；不按品牌或来源系统猜测",
        },
        "limbs": {
            "result_limb": "结果侧别（Left/Right/Trial/Asym）",
            "action_limb": "动作侧别（单腿动作实际执行腿，决定 sl_cmj_l/r 映射）",
            "plate_side": "物理测力板侧别（仅记录，不用于映射）",
        },
        "supported_metrics": [
            {"metric_id": mid, "label": spec["label"], "unit_family": spec["family"],
             "canonical_unit": _CANONICAL_UNIT[spec["family"]], "targets": spec.get("targets", []),
             "positive_only": bool(spec.get("positive"))}
            for mid, spec in METRIC_MAP.items()
        ],
        "identity": "athlete_id = source_system:tenant_id:profile_id；source_org = source_system:tenant_id；外部唯一标识不可由姓名或日期替代",
        "session_grouping": "优先使用 session_id；缺失时按本地日期合并，同日间隔超过 3 小时拆分并标记复核",
    }


# ---------------------------------------------------------------------------
# de-identified export (no names, contacts or full waveforms)
# ---------------------------------------------------------------------------
def deidentified_records(parsed: dict[str, Any], salt: str) -> dict[str, Any]:
    if not salt or len(str(salt)) < 8:
        raise ValueError("脱敏导出需要至少 8 位的本地盐值 salt，以保证同一批次内假名稳定。")
    out = []
    for r in parsed.get("records", []):
        out.append({
            "tenant": _pseudonym(salt, r["tenant_id"], "org"),
            "athlete": _pseudonym(salt, f"{r['tenant_id']}:{r['profile_id']}", "ath"),
            "test": _pseudonym(salt, r["test_id"], "test"),
            "trial": _pseudonym(salt, r["trial_id"], "trial") if r["trial_id"] else None,
            "test_type": r["test_type"],
            "repetition": r["repetition"],
            "result_limb": r["result_limb"] or None,
            "action_limb": r["action_limb"] or None,
            "plate_side": r["plate_side"] or None,
            "local_date": r["local_date"],
            "metric_id": r["metric_id"],
            "value_state": r["value_state"],
            "canonical_value": r["canonical_value"],
            "canonical_unit": r["canonical_unit"],
            "layer": r["layer"],
        })
    return {
        "adapter": ADAPTER_ID,
        "validation_status": VALIDATION_STATUS,
        "pseudonymisation": "HMAC-SHA256(本地盐值)；不含姓名、联系方式、性别与完整波形",
        "records": out,
    }

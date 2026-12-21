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

import csv
import hashlib
import hmac
import io
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from .constants import G_ACCEL

ADAPTER_ID = "fd_style_long_csv_v1"
ADAPTER_VERSION = "2026.12.21-p2.12"
VALIDATION_STATUS = "synthetic_only_not_validated_with_real_export"
VALIDATION_STATUS_LABEL = "未用真实导出验证（仅本地合成样本）"
PRODUCTION_API_STATUS = "not_connected"
WAVEFORM_MARKER = "# fp_waveform_v1"

REQUIRED_COLUMNS = ("tenant_id", "profile_id", "test_id", "test_type", "recorded_utc", "metric_id", "value", "unit")
OPTIONAL_COLUMNS = (
    "source_system", "group_name", "profile_name", "sex", "session_id", "trial_id", "repetition",
    "result_limb", "action_limb", "plate_side", "recorded_tz", "scale", "force_caliber", "modified_utc",
)

# Canonical unit families. Conversion is applied exactly once, after ``scale``.
_UNIT_FACTORS: dict[str, dict[str, float]] = {
    "length_cm": {"cm": 1.0, "m": 100.0, "mm": 0.1, "in": 2.54},
    "time_ms": {"ms": 1.0, "s": 1000.0},
    "mass_kg": {"kg": 1.0, "lb": 0.45359237, "lbs": 0.45359237},
    "force_n": {"n": 1.0, "kn": 1000.0, "lbf": 4.4482216152605},
    "rsi_m_s": {"m/s": 1.0, "ratio": 1.0},
    "percent": {"%": 1.0, "pct": 1.0, "percent": 1.0},
}
_CANONICAL_UNIT = {"length_cm": "cm", "time_ms": "ms", "mass_kg": "kg", "force_n": "N", "rsi_m_s": "m/s", "percent": "%"}

# Raw metric id → mapping spec. Unknown ids are retained verbatim with a warning.
METRIC_MAP: dict[str, dict[str, Any]] = {
    "BODY_WEIGHT": {"family": "mass_kg", "positive": True, "label": "体重", "targets": ["bw_kg"]},
    "JUMP_HEIGHT_IMP_MOM": {"family": "length_cm", "positive": True, "label": "跳高（冲量动量法）", "height_method": "impulse",
                            "targets": ["cmj_h_imp_cm", "cmj_h_cm", "sj_h_cm", "sl_cmj_l_h_cm", "sl_cmj_r_h_cm"]},
    "JUMP_HEIGHT_FLIGHT_TIME": {"family": "length_cm", "positive": True, "label": "跳高（腾空时间法）", "height_method": "ft",
                                "targets": ["cmj_h_ft_cm", "cmj_h_cm", "sj_h_cm", "sl_cmj_l_h_cm", "sl_cmj_r_h_cm"]},
    "CONTRACTION_TIME": {"family": "time_ms", "positive": True, "label": "起跳用时", "targets": ["cmj_ttt_ms"]},
    "RSI_MODIFIED": {"family": "rsi_m_s", "positive": True, "label": "mRSI（厂商报告值）", "targets": ["reported_rsi_mod"]},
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
# waveform layer
# ---------------------------------------------------------------------------
def parse_waveform_file(name: str, text: str) -> dict[str, Any]:
    """Raw force-time layer. QC is enabled only with a declared rate and channel definitions."""
    meta: dict[str, str] = {}
    data_lines: list[str] = []
    for ln in text.splitlines():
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
    out: dict[str, Any] = {
        "file": name,
        "layer": "waveform",
        "test_id": meta.get("test_id", ""),
        "trial_id": meta.get("trial_id", ""),
        "tenant_id": meta.get("tenant_id", ""),
        "declared_sample_rate_hz": None,
        "channels": [],
        "qc_enabled": False,
        "qc": {},
        "reasons": [],
    }
    rate = None
    try:
        rate = float(meta.get("sample_rate_hz", "")) if meta.get("sample_rate_hz") else None
    except ValueError:
        rate = None
    channels = [c.strip().lower() for c in meta.get("channels", "").split("|") if c.strip()]
    out["declared_sample_rate_hz"] = rate
    out["channels"] = channels
    if not rate or rate <= 0:
        out["reasons"].append("WAVEFORM_SAMPLE_RATE_UNDECLARED")
    force_channels = [c for c in channels if c.startswith("fz")]
    if "time_s" not in channels or len(force_channels) < 1:
        out["reasons"].append("WAVEFORM_CHANNELS_UNDEFINED")
    if out["reasons"]:
        return out
    reader = csv.reader(io.StringIO("\n".join(data_lines)))
    header = [h.strip().lower() for h in next(reader, [])]
    if header != channels:
        out["reasons"].append("WAVEFORM_HEADER_CHANNEL_MISMATCH")
        return out
    t: list[float] = []
    nan_count = 0
    for row in reader:
        try:
            vals = [float(x) for x in row]
        except ValueError:
            nan_count += 1
            continue
        if any(not math.isfinite(v) for v in vals) or len(vals) != len(channels):
            nan_count += 1
            continue
        t.append(vals[0])
    if len(t) < 100:
        out["reasons"].append("WAVEFORM_TOO_SHORT")
        return out
    dts = [b - a for a, b in zip(t, t[1:])]
    non_monotonic = sum(1 for d in dts if d <= 0)
    sorted_dts = sorted(d for d in dts if d > 0)
    median_dt = sorted_dts[len(sorted_dts) // 2] if sorted_dts else None
    actual_rate = (1.0 / median_dt) if median_dt else None
    gap_count = sum(1 for d in dts if median_dt and d > 2.5 * median_dt)
    rate_mismatch = bool(actual_rate and abs(actual_rate - rate) / rate > 0.02)
    out["qc_enabled"] = True
    out["qc"] = {
        "samples": len(t),
        "duration_s": round(t[-1] - t[0], 6),
        "actual_median_rate_hz": round(actual_rate, 3) if actual_rate else None,
        "rate_mismatch": rate_mismatch,
        "non_monotonic_steps": non_monotonic,
        "gap_count": gap_count,
        "invalid_rows": nan_count,
        "status": "review" if (rate_mismatch or non_monotonic or gap_count or nan_count) else "pass",
        "note": "仅为原始波形完整性质控；未接入通道 B 解算，不据此生成实测指标。",
    }
    return out


# ---------------------------------------------------------------------------
# main parser
# ---------------------------------------------------------------------------
def parse_export(
    files: Iterable[dict[str, str]],
    *,
    default_tz: str | None = None,
    athlete_id_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Parses one or more export files (summary/trial long CSV + optional waveform files)."""
    files = list(files or [])
    if not files:
        raise ValueError("请提供至少一个导出文件（files: [{name, text}]）。")
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    waveforms: list[dict[str, Any]] = []
    raw_records: list[dict[str, Any]] = []
    unknown_metrics: dict[str, int] = {}

    # Deterministic processing regardless of file order.
    for f in sorted(files, key=lambda x: (str(x.get("name", "")), hashlib.sha1(str(x.get("text", "")).encode("utf-8")).hexdigest())):
        name = str(f.get("name") or "export.csv")
        text = str(f.get("text") or "")
        if text.lstrip("\ufeff").lstrip().startswith(WAVEFORM_MARKER):
            waveforms.append(parse_waveform_file(name, text.lstrip("\ufeff")))
            continue
        headers, rows = _read_rows(text.lstrip("\ufeff"))
        missing_cols = [c for c in REQUIRED_COLUMNS if c not in headers]
        if missing_cols:
            errors.append({"file": name, "line": 1, "code": "MISSING_COLUMNS", "message": f"缺少必需列：{', '.join(missing_cols)}"})
            continue
        for idx, row in enumerate(rows, start=2):
            try:
                raw_records.append(_parse_row(row, name, idx, default_tz, warnings))
            except AdapterRowError as exc:
                errors.append({"file": name, "line": idx, "code": "ROW_INVALID", "message": str(exc)})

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
            uniq.setdefault(rec["content_hash"], rec)
        duplicate_rows += len(group) - len(uniq)
        variants = sorted(uniq.values(), key=lambda r: (r["modified_utc"] or "", r["content_hash"]))
        if len(variants) == 1:
            records.append(variants[0])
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
            warnings.append({"code": "ROW_REVISED_WITHIN_IMPORT", "row_ref": current["row_ref"],
                             "message": f"同一结果键存在 {len(variants)} 个版本，按更新时间保留最新版本，旧版本保留在 superseded_versions。"})
        else:
            for v in variants:
                errors.append({"file": v["row_ref"].split(":")[0], "line": int(v["row_ref"].split(":")[-1]),
                               "code": "ROW_CONFLICT_SAME_VERSION",
                               "message": f"结果键 {list(key)} 有内容不同但更新标识相同的多行，未采用任何一行。"})

    for rec in records:
        if rec["metric_id"] not in METRIC_MAP:
            unknown_metrics[rec["metric_id"]] = unknown_metrics.get(rec["metric_id"], 0) + 1
    for mid, cnt in sorted(unknown_metrics.items()):
        warnings.append({"code": "UNKNOWN_METRIC_RETAINED", "metric_id": mid,
                         "message": f"未映射的原始指标 {mid}（{cnt} 行）已原样保留，未进入标准化计算。"})

    sessions = _build_sessions(records, waveforms, athlete_id_map or {}, warnings)
    return {
        "adapter": ADAPTER_ID,
        "adapter_version": ADAPTER_VERSION,
        "validation_status": VALIDATION_STATUS,
        "validation_status_label": VALIDATION_STATUS_LABEL,
        "production_api_status": PRODUCTION_API_STATUS,
        "records": records,
        "sessions": sessions,
        "waveforms": waveforms,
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


def _select_value(recs: list[dict[str, Any]], warnings: list, ctx: str) -> dict[str, Any] | None:
    """Summary layer wins; a single trial is used directly; several trials require explicit selection."""
    summary = [r for r in recs if r["layer"] == "summary"]
    pool = summary if summary else [r for r in recs if r["layer"] == "trial"]
    if not pool:
        return None
    if len(pool) > 1:
        warnings.append({"code": "TRIAL_SELECTION_REQUIRED", "context": ctx,
                         "message": f"{ctx} 存在 {len(pool)} 个试次结果且无测试级汇总，未自动取均值或最佳值；原始试次全部保留。"})
        return None
    return pool[0]


def _build_sessions(records: list[dict[str, Any]], waveforms: list[dict[str, Any]],
                    athlete_id_map: dict[str, str], warnings: list) -> list[dict[str, Any]]:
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
            payload, meta, map_warn = _canonical_payload(gitems)
            sess_warn.extend(map_warn)
            sess_records = [r for _, t in gitems for r in t["records"]]
            any_rec = sess_records[0]
            local_aid = athlete_id_map.get(profile) or f"{source}:{tenant}:{profile}"
            wf_layers = [w for w in waveforms if w["test_id"] in test_ids]
            sex_vals = {r["sex"].strip() for r in sess_records if r["sex"].strip()}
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
                "test_types": sorted({t["test_type"] for _, t in gitems}),
                "layers": {
                    "summary": sum(1 for r in sess_records if r["layer"] == "summary"),
                    "trial": sum(1 for r in sess_records if r["layer"] == "trial"),
                    "waveform": len(wf_layers),
                },
                "waveform_qc": wf_layers or [{"qc_enabled": False, "reasons": ["NO_RAW_WAVEFORM"],
                                              "note": "仅有概要/试次指标，未生成或推断任何力曲线。"}],
                "record_count": len(sess_records),
                "repetitions": sorted({(r["test_id"], r["repetition"] or 0, r["result_limb"]) for r in sess_records}),
                "metric_meta": meta,
                "warnings": sess_warn,
                "payload": payload,
            }
            payload.update({
                "athlete_id": local_aid,
                "athlete_name": session["athlete_name"],
                "source_org": session["source_org"],
                "external_session_id": ext_sid,
                "test_date": first["local_date"],
                "session_time": first["local_time"],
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
    return sessions


def _canonical_payload(gitems: list[tuple[tuple, dict[str, Any]]]) -> tuple[dict[str, Any], dict[str, Any], list]:
    warn: list[dict[str, Any]] = []
    payload: dict[str, Any] = {
        "score_origin": "vendor_export",
        "vendor_adapter": ADAPTER_ID,
        "vendor_adapter_version": ADAPTER_VERSION,
        "vendor_validation_status": VALIDATION_STATUS,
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
        return _select_value(recs, warn, f"{test_type}/{metric_id}{('/' + (action_limb or limb)) if (action_limb or limb) else ''}")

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
    cmj_imp = usable(pick("CMJ", "JUMP_HEIGHT_IMP_MOM"), "CMJ/JUMP_HEIGHT_IMP_MOM")
    cmj_ft = usable(pick("CMJ", "JUMP_HEIGHT_FLIGHT_TIME"), "CMJ/JUMP_HEIGHT_FLIGHT_TIME")
    cmj_method = None
    if cmj_imp is not None:
        payload["cmj_h_imp_cm"] = cmj_imp
        payload["cmj_h_cm"] = cmj_imp
        cmj_method = "impulse"
        meta_for(pick("CMJ", "JUMP_HEIGHT_IMP_MOM"), "cmj_h_imp_cm", cmj_imp, unit="cm", method="impulse")
    if cmj_ft is not None:
        payload["cmj_h_ft_cm"] = cmj_ft
        meta_for(pick("CMJ", "JUMP_HEIGHT_FLIGHT_TIME"), "cmj_h_ft_cm", cmj_ft, unit="cm", method="ft")
        if cmj_method is None:
            payload["cmj_h_cm"] = cmj_ft
            cmj_method = "ft"
    if cmj_method:
        payload["cmj_height_method"] = cmj_method
        payload["cmj_protocol"] = "akimbo"
    ttt = usable(pick("CMJ", "CONTRACTION_TIME"), "CMJ/CONTRACTION_TIME")
    if ttt is not None:
        payload["cmj_ttt_ms"] = ttt
        meta_for(pick("CMJ", "CONTRACTION_TIME"), "cmj_ttt_ms", ttt, unit="ms")
    rsi = usable(pick("CMJ", "RSI_MODIFIED"), "CMJ/RSI_MODIFIED")
    if rsi is not None:
        payload["reported_rsi_mod"] = rsi
        meta_for(pick("CMJ", "RSI_MODIFIED"), "reported_rsi_mod", rsi, unit="m/s", note="厂商报告值，仅作来源记录")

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

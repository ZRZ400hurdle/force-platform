"""
Partner Dual-Plate Force-Platform CSV Ingestion Adapter, Trial-Level Signal QC,
Core Kinetics Engine, and Coach Dashboard Aggregation Mapper.

Key capabilities:
1. Multi-encoding (UTF-8, UTF-8-BOM, UTF-16, GBK/GB18030) & fault-tolerant header/metadata/filename parsing.
2. Left-plate master time-axis alignment & strict valid-overlap intersection total force (F_total = F_left + F_right).
3. Prefiltered stream guard (`is_prefiltered=True` by default for tablet 6-pt median + 1st-order filtered data)
   to prevent secondary low-pass phase lag and preserve RFD & landing impact peaks.
4. Physical active-plate auto-detection for single-leg tests (never hardcodes Right leg = Right plate).
5. Trial-level QC gating (`VALID` / `REFERENCE_ONLY` / `INVALID_FOR_SCORING`), cross-trial mass backfill & drift
   alerts, strict null preservation (never zero-imputing missing/unscored metrics), and full-precision ratios.
"""

from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from typing import Any

import numpy as np
from scipy.integrate import trapezoid

from .biomechanics_engine import parse_flexible_date
from .constants import G_ACCEL
from .signal_core import (
    auto_tare_dual_plate,
    compute_bilateral_asymmetry,
    compute_fixed_window_rfd,
    compute_tts_stability,
    compute_window_impulses,
    cumulative_integrate,
    detect_cmj_action_cues,
    detect_opposite_plate_touch,
    integrate_series,
    runs_bool,
)
from .waveform_engine import compute_bilateral_mfdxa

QC_VALID = "VALID"
QC_REFERENCE = "REFERENCE_ONLY"
QC_INVALID = "INVALID_FOR_SCORING"

ISO_TYPES = ("IMTP", "SL_IMTP", "HIP_ISO", "ANKLE_ISO", "ASH_I")
CANONICAL_TEST_TYPES = ("SJ", "CMJ", "CMJA", "SL_CMJ", "POGO", "TTS", "DJ", "SJA", "SL_SJ", "POGO_FREE", *ISO_TYPES)


def decode_partner_csv_bytes(raw: bytes | str) -> tuple[str, str]:
    """Decode CSV bytes or string seamlessly across UTF-8, UTF-8-BOM, UTF-16, and GBK/GB18030."""
    if isinstance(raw, str):
        has_bom = raw.startswith("\ufeff")
        return raw.lstrip("\ufeff"), ("utf-8-sig" if has_bom else "utf-8")
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError("CSV 输入必须为字节流或文本字符串。")
    data = bytes(raw)
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), "utf-8-sig"
    if data.startswith(b"\xff\xfe"):
        return data.decode("utf-16").lstrip("\ufeff"), "utf-16-le"
    if data.startswith(b"\xfe\xff"):
        return data.decode("utf-16").lstrip("\ufeff"), "utf-16-be"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        try:
            return data.decode("gbk"), "gbk"
        except UnicodeDecodeError:
            try:
                return data.decode("gb18030"), "gb18030"
            except UnicodeDecodeError as exc:
                raise ValueError("无法识别 CSV 文件编码，请使用 UTF-8、UTF-8-BOM 或 GBK 编码保存。") from exc


def _clean_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        f = float(val)
        return f if math.isfinite(f) else None
    s = str(val).strip()
    if not s or s in ("—", "-", "--", "N/A", "n/a", "NA", "null", "None", "NaN", "nan"):
        return None
    try:
        f = float(s)
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def _r_or_none(val: float | None, ndigits: int = 2) -> float | None:
    if val is None or not math.isfinite(val):
        return None
    return round(float(val), ndigits)


def bilateral_asymmetry(left_val: float | None, right_val: float | None) -> dict[str, float | None]:
    """
    Unified dual-plate bilateral asymmetry & LSI formula (single source of truth in signal_core):
      Asymmetry (%) = |L - R| / max(L, R) * 100%
      Signed (%)    = (L - R) / max(L, R) * 100%  (+ means Left > Right / Right weaker)
      LSI (%)       = min(L, R) / max(L, R) * 100% (strictly LSI + Asymmetry == 100%)
      Left share    = L / (L + R) * 100%
      Right share   = R / (L + R) * 100%
    """
    return compute_bilateral_asymmetry(left_val, right_val)


def parse_leg_label(raw_leg: Any) -> str | None:
    if raw_leg is None:
        return None
    s = str(raw_leg).strip().upper()
    if not s:
        return None
    if s in ("L", "LEFT", "左", "左腿", "左脚", "左侧", "L_LEG", "LEFT_LEG"):
        return "L"
    if s in ("R", "RIGHT", "右", "右腿", "右脚", "右侧", "R_LEG", "RIGHT_LEG"):
        return "R"
    if "左" in s or re.search(r"(?:^|[-_.\s])(?:LEFT|L)(?:$|[-_.\s])", s):
        return "L"
    if "右" in s or re.search(r"(?:^|[-_.\s])(?:RIGHT|R)(?:$|[-_.\s])", s):
        return "R"
    return None


def normalize_partner_test_type(
    raw_type: Any,
    hand_hint: Any = None,
    leg_hint: Any = None,
) -> tuple[str | None, str | None, float | None, int | None]:
    """
    Normalize vendor/Chinese/English test type strings into:
      (canonical_type, detected_leg, detected_drop_cm, target_rebounds)
    See CANONICAL_TEST_TYPES for the supported jump and isometric protocols.
    """
    leg = parse_leg_label(leg_hint)
    if raw_type is None:
        return None, leg, None, None
    orig = str(raw_type).strip()
    if not orig:
        return None, leg, None, None

    s = orig.upper().replace(" ", "").replace("·", "_")
    hand_str = str(hand_hint or "").strip().upper()
    has_arms = ("摆臂" in orig) or ("摆臂" in hand_str) or hand_str in ("ARMS", "ARM", "FREE", "SWING", "CMJA")

    if leg is None:
        if any(tok in orig for tok in ("左腿", "左脚", "左侧")) or re.search(r"(?:^|[-_])(LEFT|L)(?:$|[-_])", s):
            leg = "L"
        elif any(tok in orig for tok in ("右腿", "右脚", "右侧")) or re.search(r"(?:^|[-_])(RIGHT|R)(?:$|[-_])", s):
            leg = "R"

    drop_cm: float | None = None
    m_drop = re.search(r"(\d{2,3})\s*CM", s)
    if m_drop:
        drop_cm = float(m_drop.group(1))
    elif m_inline_drop := re.search(r"(?:DJ|TTS)[-_]?(\d{2,3})(?!\d)", s):
        drop_cm = float(m_inline_drop.group(1))

    if "IMTP" in s or "大腿中段拉" in s:
        explicit_bilat = any(t in orig for t in ("双腿", "双脚", "双侧")) or "DL_" in s or "DL-" in s
        single = (not explicit_bilat) and bool(
            leg or any(t in s for t in ("单腿", "单脚", "SL_", "SL-", "SLIMTP", "SINGLE"))
        )
        return "SL_IMTP" if single else "IMTP", (leg if single else None), None, None
    for kind, codes in (
        ("HIP_ISO", ("HIPISO", "ISOHIP", "髋伸等长", "等长伸髋", "髋等长推蹬")),
        ("ANKLE_ISO", ("ANKLEISO", "ISOANKLE", "踝伸等长", "等长踝伸", "踝等长推蹬")),
        ("ASH_I", ("ASHI", "SHOULDERISOI", "PRONEPRESS", "俯卧手压")),
    ):
        if any(code in s.replace("-", "").replace("_", "") for code in codes):
            return kind, leg, None, None

    # These variants must never compete with a bilateral hands-on-hips SJ.
    if any(code in s for code in ("SL_SJ", "SL-SJ", "SLSJ", "单腿静蹲", "单脚静蹲", "左腿静蹲", "右腿静蹲")):
        return "SL_SJ", leg, None, None
    if "SJA" in s or ("SJ" in s or "静蹲" in s) and has_arms:
        return "SJA", leg, None, None
    if "POGO_FREE" in s or "POGO-FREE" in s or ("自由" in s and "跳" in s):
        return "POGO_FREE", leg, None, None

    # 1. TTS / Single-leg landing stability
    if any(k in s for k in ("TTS", "LANDING", "落地稳定", "单腿落地", "站稳")):
        return "TTS", leg, (drop_cm or 30.0), None

    # 2. POGO / Continuous hops (5, 6, or 10 valid rebounds)
    if any(k in s for k in ("POGO", "连续", "HOP", "REBOUND", "5跳", "五跳", "6跳", "六跳", "六次", "6次", "十跳", "10跳")):
        if "10" in s or "十" in s:
            target = 10
        elif re.search(r"(?:POGO|HOPS?|REBOUND)[-_]?6(?!\d)|6(?:次|跳)|六(?:次|跳)", s):
            target = 6
        else:
            target = 5
        return "POGO", leg, drop_cm, target

    # 3. DJ / Drop Jump
    if any(k in s for k in ("DJ", "落台反跳", "跳深", "跌落跳", "DROPJUMP", "DROP_JUMP")):
        return "DJ", leg, (drop_cm or 30.0), None

    # 4. Single-Leg CMJ
    if any(k in s for k in ("SL_CMJ", "SL-CMJ", "SLCMJ", "单腿CMJ", "单腿纵跳", "单腿反向", "单脚跳", "单脚CMJ")) or (
        ("CMJ" in s or "反向" in s or "纵跳" in s) and ("单腿" in s or "单脚" in s or s.startswith("SL"))
    ):
        return "SL_CMJ", leg, None, None

    # 5. SJ / Squat Jump
    if any(k in s for k in ("SJ", "静蹲跳", "SQUATJUMP", "SQUAT_JUMP")):
        return "SJ", leg, None, None

    # 6. CMJA vs CMJ
    if "CMJA" in s or "CMJ-A" in s or "CMJ_A" in s or ("CMJ" in s and has_arms) or ("反向" in s and has_arms):
        return "CMJA", leg, None, None

    if any(k in s for k in ("CMJ", "DL-CMJ", "DL_CMJ", "反向纵跳", "反向跳", "纵跳")):
        return ("CMJA" if has_arms else "CMJ"), leg, None, None

    return None, leg, drop_cm, None


def parse_filename_metadata(filename: str | None) -> dict[str, Any]:
    """Extract athlete_id/name, test_type, leg, trial_index, and test_date from a CSV filename."""
    if not filename:
        return {}
    stem = Path(filename).stem.strip()
    if not stem:
        return {}

    out: dict[str, Any] = {}
    # Extract date YYYY-MM-DD, YYYY.MM.DD, or YYYYMMDD
    m_date = re.search(r"(20\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])", stem)
    cleaned_stem = stem
    if m_date:
        out["test_date"] = f"{m_date.group(1)}-{m_date.group(2)}-{m_date.group(3)}"
        cleaned_stem = cleaned_stem[: m_date.start()] + "_" + cleaned_stem[m_date.end() :]

    # Normalize multi-token test names before splitting
    norm_check = cleaned_stem
    for pattern, canonical in (
        (r"SL[_-]?SJ[_-]?(?:LEFT|RIGHT|L|R)?|POGO[_-]FREE|ASH[_-]I[_-][LR]", "EXT"),
        (r"SL[_-]?IMTP[_-]?(?:LEFT|RIGHT|L|R)?", "SL_IMTP"),
        (r"(?:HIP|ANKLE)[_-]?ISO|ASH[_-]I", "ISO"),
        (r"SL[_-]?CMJ[_-]?(?:LEFT|RIGHT|L|R)?", "SL_CMJ"),
        (r"(?:DJ|TTS)[_-]?\d{2,3}(?:\s*cm)?", "DROP"),
        (r"单腿\s*CMJ", "SL_CMJ"),
        (r"单腿落地稳定性|单腿落地稳定", "TTS"),
        (r"连续\s*(?:5|6|10)\s*(?:跳|次)|连续(?:五|六|十)(?:跳|次)", "POGO"),
        (r"(?:\d{2,3}\s*cm\s*)?落台反跳", "DJ"),
        (r"摆臂反向纵跳|摆臂反向跳|摆臂\s*CMJA?", "CMJA"),
        (r"叉腰反向纵跳|叉腰反向跳|双腿\s*CMJ", "CMJ"),
        (r"摆臂静蹲跳|摆臂\s*SJA?", "SJA"),
        (r"叉腰静蹲跳|静蹲跳", "SJ"),
    ):
        m_p = re.search(pattern, norm_check, flags=re.IGNORECASE)
        if m_p:
            tt, lg, dc, trg = normalize_partner_test_type(m_p.group(0))
            if tt:
                out["test_type"] = tt
            if lg:
                out["leg"] = lg
            if dc:
                out["drop_cm"] = dc
            if trg:
                out["target_rebounds"] = trg
            norm_check = norm_check[: m_p.start()] + "_" + norm_check[m_p.end() :]
            break

    tokens = [tok.strip() for tok in re.split(r"[_\-\s/]+", norm_check) if tok.strip()]
    remaining: list[str] = []
    for tok in tokens:
        if "test_type" not in out:
            tt, lg, dc, trg = normalize_partner_test_type(tok)
            if tt:
                out["test_type"] = tt
                if lg and "leg" not in out:
                    out["leg"] = lg
                if dc and "drop_cm" not in out:
                    out["drop_cm"] = dc
                if trg and "target_rebounds" not in out:
                    out["target_rebounds"] = trg
                continue
        if "leg" not in out:
            lg = parse_leg_label(tok)
            if lg and len(tok) <= 5:
                out["leg"] = lg
                continue
        m_tr = re.match(r"^(?:trial|rep|t|第)?0*(\d{1,3})(?:次|跳)?$", tok, flags=re.IGNORECASE)
        if m_tr and "trial_index" not in out:
            out["trial_index"] = int(m_tr.group(1))
            continue
        if tok.lower() in ("csv", "raw", "filtered", "force", "plate", "data", "export"):
            continue
        remaining.append(tok)

    if len(remaining) >= 2 and re.match(r"^[A-Za-z0-9]{1,12}$", remaining[0]):
        out["athlete_id"] = remaining[0]
        out["athlete_name"] = remaining[1]
    elif len(remaining) >= 1:
        out["athlete_id"] = remaining[0]
        out["athlete_name"] = remaining[0]
    return out


def align_dual_plate_streams(
    t_left_raw: list[float | None] | np.ndarray,
    fz_left_raw: list[float | None] | np.ndarray,
    t_right_raw: list[float | None] | np.ndarray,
    fz_right_raw: list[float | None] | np.ndarray,
) -> dict[str, Any]:
    """
    Align dual-plate vertical force streams strictly onto the Left-plate time axis (`t_left`),
    computing `F_total = F_left + F_right` ONLY over the valid intersection interval where
    both plates have finite data (zero extrapolation, interior dropout masking).
    """
    if len(t_left_raw) != len(fz_left_raw) or len(t_right_raw) != len(fz_right_raw):
        raise ValueError("单侧板时间序列与力值序列长度不一致。")

    tl_list, fl_list = [], []
    for t_v, f_v in zip(t_left_raw, fz_left_raw):
        if t_v is not None and f_v is not None and math.isfinite(t_v) and math.isfinite(f_v):
            tl_list.append(float(t_v))
            fl_list.append(float(f_v))

    tr_list, fr_list = [], []
    for t_v, f_v in zip(t_right_raw, fz_right_raw):
        if t_v is not None and f_v is not None and math.isfinite(t_v) and math.isfinite(f_v):
            tr_list.append(float(t_v))
            fr_list.append(float(f_v))

    if len(tl_list) < 20 or len(tr_list) < 20:
        raise ValueError("左右板有效采样点不足（单侧至少需 20 个有效采样点）。")

    tl = np.asarray(tl_list, dtype=np.float64)
    fl = np.asarray(fl_list, dtype=np.float64)
    tr = np.asarray(tr_list, dtype=np.float64)
    fr = np.asarray(fr_list, dtype=np.float64)

    # Deduplicate exact timestamp repeats while requiring non-decreasing time per trial
    if np.any(np.diff(tl) < -1e-7) or np.any(np.diff(tr) < -1e-7):
        raise ValueError("单次试跳内时间轴必须单调递增。")
    _, idx_ul = np.unique(tl, return_index=True)
    _, idx_ur = np.unique(tr, return_index=True)
    tl, fl = tl[idx_ul], fl[idx_ul]
    tr, fr = tr[idx_ur], fr[idx_ur]

    if tl.size < 20 or tr.size < 20:
        raise ValueError("去重后左右板有效采样点不足。")

    dt_l = float(np.median(np.diff(tl)))
    dt_r = float(np.median(np.diff(tr)))
    if dt_l <= 0 or dt_r <= 0:
        raise ValueError("时间采样步长异常。")

    overlap_start = max(float(tl[0]), float(tr[0]))
    overlap_end = min(float(tl[-1]), float(tr[-1]))
    if overlap_end - overlap_start < 15.0 * dt_l:
        raise ValueError("左右板时间轴无有效交集区间或交集过短。")

    # Master reference: Left plate timestamps strictly inside [overlap_start, overlap_end]
    eps = 1e-9
    mask_l = (tl >= overlap_start) & (tl <= overlap_end)

    # Also mask out any t_left falling inside an interior missing-data gap on Right plate (> 2.5 * max(dt_l, dt_r))
    gap_thresh = 2.5 * max(dt_l, dt_r)
    dr = np.diff(tr)
    gap_indices = np.flatnonzero(dr > gap_thresh)
    if gap_indices.size > 0:
        for gi in gap_indices:
            g_start, g_end = float(tr[gi]), float(tr[gi + 1])
            mask_l &= ~((tl > g_start + eps) & (tl < g_end - eps))

    t_aligned = tl[mask_l]
    f_left = fl[mask_l]
    if t_aligned.size < 20:
        raise ValueError("左右板交集区间有效点数不足。")

    # Estimate micro time offset using true nearest right-plate timestamp (left or right neighbor)
    idx_hi = np.clip(np.searchsorted(tr, t_aligned), 0, tr.size - 1)
    idx_lo = np.clip(idx_hi - 1, 0, tr.size - 1)
    idx_near = np.where(np.abs(tr[idx_lo] - t_aligned) <= np.abs(tr[idx_hi] - t_aligned), idx_lo, idx_hi)
    nearest_diff_ms = float(np.median(tr[idx_near] - t_aligned) * 1000.0)

    exact_tol = min(1e-5, 0.02 * min(dt_l, dt_r))
    if tr.size == t_aligned.size and np.allclose(tr, t_aligned, rtol=0.0, atol=exact_tol):
        f_right = fr.copy()
        interpolated = False
    elif np.allclose(tr[idx_near], t_aligned, rtol=0.0, atol=exact_tol) and len(np.unique(idx_near)) == t_aligned.size:
        f_right = fr[idx_near].copy()
        interpolated = False
    else:
        f_right = np.interp(t_aligned, tr, fr)
        interpolated = True

    f_total = f_left + f_right
    dt_aligned = float(np.median(np.diff(t_aligned)))
    if not (math.isfinite(dt_aligned) and dt_aligned > 0):
        raise ValueError("对齐后时间步长异常。")
    fs_raw = 1.0 / dt_aligned
    if not (0.5 <= fs_raw <= 20000.0):
        raise ValueError("对齐后采样频率超出有效物理范围 (0.5–20000 Hz)。")
    fs = round(fs_raw, 4)

    return {
        "t_s": t_aligned,
        "fz_left": f_left,
        "fz_right": f_right,
        "fz_total": f_total,
        "fs": fs,
        "alignment": {
            "reference_axis": "left_plate",
            "left_raw_samples": int(len(tl_list)),
            "right_raw_samples": int(len(tr_list)),
            "aligned_samples": int(t_aligned.size),
            "trimmed_left_samples": int(len(tl_list) - t_aligned.size),
            "trimmed_right_samples": int(len(tr_list) - t_aligned.size),
            "overlap_start_s": round(float(t_aligned[0]), 6),
            "overlap_end_s": round(float(t_aligned[-1]), 6),
            "duration_s": round(float(t_aligned[-1] - t_aligned[0]), 6),
            "interpolated_right": interpolated,
            "estimated_offset_ms": round(nearest_diff_ms, 4),
        },
    }


def detect_single_leg_channel(
    fz_left: np.ndarray,
    fz_right: np.ndarray,
    explicit_leg: str | None = None,
    ref_bw_n: float | None = None,
    fs: float = 1000.0,
) -> dict[str, Any]:
    """
    Automatically detect physical active plate ('left' | 'right' | 'both' | 'none')
    for single-leg tests (SL_CMJ, TTS) without hardcoding 'Right leg = Right plate'.
    Binds tested_leg ('L' | 'R') from explicit test label first, falling back to active plate only if unlabelled.
    """
    p95_l = float(np.percentile(fz_left, 95)) if fz_left.size else 0.0
    p95_r = float(np.percentile(fz_right, 95)) if fz_right.size else 0.0
    max_l = float(np.max(fz_left)) if fz_left.size else 0.0
    max_r = float(np.max(fz_right)) if fz_right.size else 0.0

    # Active-plate detection using dynamic load share
    sig_l = max(p95_l, 0.5 * max_l)
    sig_r = max(p95_r, 0.5 * max_r)
    if sig_l >= 100.0 and sig_r < max(45.0, 0.15 * sig_l):
        active_plate = "left"
    elif sig_r >= 100.0 and sig_l < max(45.0, 0.15 * sig_r):
        active_plate = "right"
    elif sig_l >= 100.0 and sig_r >= 100.0:
        # Check which plate carries primary load (> 75% of total positive impulse)
        imp_l = float(np.sum(np.maximum(0.0, fz_left)))
        imp_r = float(np.sum(np.maximum(0.0, fz_right)))
        tot_imp = imp_l + imp_r
        if tot_imp > 0 and imp_l / tot_imp >= 0.82:
            active_plate = "left"
        elif tot_imp > 0 and imp_r / tot_imp >= 0.82:
            active_plate = "right"
        else:
            active_plate = "both"
    else:
        active_plate = "none"

    parsed_leg = parse_leg_label(explicit_leg)
    leg_inferred_from_plate = False
    if parsed_leg in ("L", "R"):
        tested_leg = parsed_leg
    elif active_plate == "left":
        tested_leg = "L"
        leg_inferred_from_plate = True
    elif active_plate == "right":
        tested_leg = "R"
        leg_inferred_from_plate = True
    else:
        tested_leg = None

    # Check opposite-plate touchdown interference
    opposite_touch = False
    if active_plate in ("left", "right"):
        free_sig = fz_right if active_plate == "left" else fz_left
        thresh = max(45.0, 0.08 * (ref_bw_n or max(sig_l, sig_r, 500.0)))
        min_pts = max(3, int(round(0.015 * fs)))
        edges = np.diff(np.r_[0, (free_sig > thresh).astype(int), 0])
        starts = np.flatnonzero(edges == 1)
        ends = np.flatnonzero(edges == -1)
        if any((b - a) >= min_pts for a, b in zip(starts, ends)):
            opposite_touch = True
    elif active_plate == "both":
        opposite_touch = True

    return {
        "active_plate": active_plate,
        "tested_leg": tested_leg,
        "leg_source": "inferred_from_active_plate" if leg_inferred_from_plate else ("label" if parsed_leg else "unknown"),
        "opposite_plate_touch": opposite_touch,
        "p95_left_n": round(p95_l, 2),
        "p95_right_n": round(p95_r, 2),
    }


# Column header alias lookup tables
_TIME_SHARED_COLS = {
    "time_s", "t_s", "time_sec", "time", "t", "timestamp_s", "时间", "时间(s)", "时间_s", "试次时间", "试次时间(s)",
    "time_ms", "t_ms", "时间(ms)", "时间_ms",
}
_TIME_LEFT_COLS = {
    "time_left_s", "t_left_s", "time_l_s", "t_l_s", "time_left", "t_left", "t_l",
    "左板时间", "左板时间(s)", "左时间", "左时间(s)",
    "time_left_ms", "t_left_ms", "time_l_ms", "左板时间(ms)",
}
_TIME_RIGHT_COLS = {
    "time_right_s", "t_right_s", "time_r_s", "t_r_s", "time_right", "t_right", "t_r",
    "右板时间", "右板时间(s)", "右时间", "右时间(s)",
    "time_right_ms", "t_right_ms", "time_r_ms", "右板时间(ms)",
}
_FORCE_LEFT_COLS = {
    "fz_left", "fz_left_n", "fz_l", "fz_l_n", "f_left", "f_left_n", "f_l", "left_n", "left_fz", "plate_l_n",
    "左板", "左板(n)", "左板力", "左板力(n)", "左板垂直力", "左板垂直力(n)", "左垂直力", "左垂直力(n)",
}
_FORCE_RIGHT_COLS = {
    "fz_right", "fz_right_n", "fz_r", "fz_r_n", "f_right", "f_right_n", "f_r", "right_n", "right_fz", "plate_r_n",
    "右板", "右板(n)", "右板力", "右板力(n)", "右板垂直力", "右板垂直力(n)", "右垂直力", "右垂直力(n)",
}
_FORCE_TOTAL_COLS = {
    "fz", "fz_total", "fz_total_n", "f_total", "f_total_n", "force_n", "total_n", "合力", "合力(n)", "总力", "总力(n)", "垂直力(n)",
}

_META_KEY_MAP = {
    "athlete_id": "athlete_id", "athleteid": "athlete_id", "athlete_code": "athlete_id",
    "id": "athlete_id", "编号": "athlete_id", "测试者编号": "athlete_id", "受试者编号": "athlete_id", "队员编号": "athlete_id",
    "athlete_name": "athlete_name", "athletename": "athlete_name", "name": "athlete_name",
    "测试者": "athlete_name", "受试者": "athlete_name", "姓名": "athlete_name", "队员": "athlete_name",
    "test_type": "test_type", "testtype": "test_type", "slot": "test_type", "project": "test_type", "item": "test_type",
    "项目": "test_type", "测试项目": "test_type", "动作": "test_type", "动作类型": "test_type",
    "trial_index": "trial_index", "trial": "trial_index", "trial_no": "trial_index", "order": "trial_index", "rep": "trial_index",
    "项目内次序": "trial_index", "次序": "trial_index", "序号": "trial_index", "试次": "trial_index",
    "leg": "leg", "side": "leg", "limb": "leg", "腿侧": "leg", "落地脚": "leg", "测试腿": "leg", "左右腿": "leg",
    "hand_position": "hand_position", "protocol": "hand_position", "cmj_protocol": "hand_position",
    "手位": "hand_position", "姿势": "hand_position", "摆臂": "hand_position",
    "test_date": "test_date", "testdate": "test_date", "date": "test_date", "测试日期": "test_date", "日期": "test_date",
    "test_time": "test_time", "time_of_day": "test_time", "测试时间": "test_time",
    "bw_kg": "bw_kg", "mass_kg": "bw_kg", "masskg": "bw_kg", "body_mass_kg": "bw_kg",
    "体质量": "bw_kg", "体质量(kg)": "bw_kg", "参考体重": "bw_kg", "参考体重(kg)": "bw_kg", "体重": "bw_kg", "体重(kg)": "bw_kg",
    "drop_cm": "drop_cm", "dropcm": "drop_cm", "box_height_cm": "drop_cm", "箱高": "drop_cm", "箱高(cm)": "drop_cm",
    "fs": "fs", "fs_hz": "fs", "sample_rate": "fs", "sampling_rate": "fs", "采样率": "fs", "采样率(hz)": "fs",
    "is_prefiltered": "is_prefiltered", "prefiltered": "is_prefiltered", "已滤波": "is_prefiltered", "滤波": "is_prefiltered",
    "sport_position": "sport_position", "sportposition": "sport_position", "position": "sport_position", "专项": "sport_position",
    "team": "team", "team_name": "team", "队伍": "team",
    "sex": "sex", "gender": "sex", "性别": "sex",
    "external_session_id": "external_session_id", "session_id": "external_session_id", "external_test_id": "external_session_id",
    "组测场次": "external_session_id", "场次编号": "external_session_id", "外部场次id": "external_session_id",
    "batch_id": "batch_id", "batch": "batch_id", "批次": "batch_id", "批次编号": "batch_id",
    "source_org": "source_org", "org_id": "source_org", "organization": "source_org", "机构": "source_org", "来源机构": "source_org",
}


def _norm_col_key(raw: str) -> str:
    return raw.strip().lower().replace("（", "(").replace("）", ")").replace(" ", "")


def _detect_delimiter(line: str) -> str:
    if "\t" in line and "," not in line:
        return "\t"
    if ";" in line and "," not in line:
        return ";"
    return ","


def is_partner_waveform_csv(raw_input: bytes | str) -> bool:
    """
    Fast heuristic detector: returns True when the CSV contains force-time waveform columns
    (dual-plate Fz_left/Fz_right or Chinese equivalents), distinguishing it from Channel A scalar summary CSVs.
    """
    try:
        text, _ = decode_partner_csv_bytes(raw_input)
    except ValueError:
        return False
    for line in text.splitlines()[:35]:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        delim = _detect_delimiter(s)
        cells = [_norm_col_key(c) for c in next(csv.reader([s], delimiter=delim), []) if c.strip()]
        has_fl = any(c in _FORCE_LEFT_COLS for c in cells)
        has_fr = any(c in _FORCE_RIGHT_COLS for c in cells)
        if has_fl and has_fr:
            return True
    return False


def _parse_bool_flag(val: Any, default: bool = True) -> bool:
    if val is None or str(val).strip() == "":
        return default
    s = str(val).strip().lower()
    if s in ("false", "0", "no", "raw", "unfiltered", "未滤波", "原始"):
        return False
    if s in ("true", "1", "yes", "filtered", "prefiltered", "已滤波") or "滤波" in s:
        return True
    return default


def parse_partner_csv(
    raw_input: bytes | str,
    *,
    filename: str | None = None,
    default_is_prefiltered: bool = True,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Parse a partner dual-plate CSV (single-trial or multi-trial / multi-athlete) into
    time-aligned dual-plate trial records.
    """
    text, encoding = decode_partner_csv_bytes(raw_input)
    overrides = dict(overrides or {})
    fn_meta = parse_filename_metadata(filename)
    file_meta: dict[str, Any] = {}

    lines = text.splitlines()
    header_line_idx: int | None = None
    delim = ","
    raw_headers: list[str] = []

    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            comment_body = stripped.lstrip("#").strip()
            for part in re.split(r"[;；|]", comment_body):
                sep_positions = [(part.find(sp), sp) for sp in (":", "=", "：") if sp in part]
                if sep_positions:
                    _, sep = min(sep_positions, key=lambda x: x[0])
                    k_raw, v_raw = part.split(sep, 1)
                    mk = _META_KEY_MAP.get(_norm_col_key(k_raw))
                    if mk and v_raw.strip():
                        file_meta[mk] = v_raw.strip()
                elif any(w in part for w in ("中值", "一阶滤波", "滤波后")):
                    file_meta["is_prefiltered"] = "true"
            continue

        cand_delim = _detect_delimiter(line)
        cells = [c.strip() for c in next(csv.reader([line], delimiter=cand_delim), [])]
        while cells and cells[-1] == "":
            cells.pop()
        if not cells:
            continue
        norm_cells = [_norm_col_key(c) for c in cells]
        if any(c in _FORCE_LEFT_COLS for c in norm_cells) and any(c in _FORCE_RIGHT_COLS for c in norm_cells):
            header_line_idx = idx
            delim = cand_delim
            raw_headers = norm_cells
            break
        # Harvest 2-column or key-value preamble metadata rows preceding the waveform table
        if len(cells) >= 2:
            for j in range(0, len(cells) - 1, 2):
                mk = _META_KEY_MAP.get(_norm_col_key(cells[j]))
                if mk and cells[j + 1]:
                    file_meta[mk] = cells[j + 1]

    if header_line_idx is None:
        raise ValueError("未在 CSV 中找到双板力值表头（需包含左板与右板垂直力列，如 fz_left_n / fz_right_n 或 左板 / 右板）。")

    col_idx: dict[str, int] = {}
    for i, h in enumerate(raw_headers):
        if h in col_idx:
            raise ValueError(f"CSV 存在重复列名: {h}")
        col_idx[h] = i

    def _find_col(candidates: set[str]) -> str | None:
        return next((c for c in raw_headers if c in candidates), None)

    c_t_shared = _find_col(_TIME_SHARED_COLS)
    c_t_left = _find_col(_TIME_LEFT_COLS)
    c_t_right = _find_col(_TIME_RIGHT_COLS)
    c_f_left = _find_col(_FORCE_LEFT_COLS)
    c_f_right = _find_col(_FORCE_RIGHT_COLS)
    if c_f_left is None or c_f_right is None:
        raise ValueError("CSV 缺少左板或右板垂直力数据列。")

    def _explicit_sec(col_name: str | None) -> bool:
        return bool(col_name and (col_name.endswith("_s") or "(s)" in col_name or "sec" in col_name))

    u_shared = 0.001 if (c_t_shared and "ms" in c_t_shared) else 1.0
    u_left = 0.001 if (c_t_left and "ms" in c_t_left) else 1.0
    u_right = 0.001 if (c_t_right and "ms" in c_t_right) else 1.0
    bare_shared = bool(c_t_shared) and (u_shared == 1.0) and not _explicit_sec(c_t_shared)
    bare_left_col = bool(c_t_left) and (u_left == 1.0) and not _explicit_sec(c_t_left)
    bare_right_col = bool(c_t_right) and (u_right == 1.0) and not _explicit_sec(c_t_right)

    meta_col_indices: dict[str, int] = {}
    for h, i in col_idx.items():
        mapped = _META_KEY_MAP.get(h)
        if mapped and mapped not in meta_col_indices:
            meta_col_indices[mapped] = i

    # Group rows into individual trials (with per-file lookup caches for fast 1000Hz multi-trial parsing)
    trial_buckets: dict[tuple[str, str, str, int, int], dict[str, Any]] = {}
    trial_order: list[tuple[str, str, str, int, int]] = []
    auto_split_counter: dict[tuple[str, str, str, int], int] = {}
    last_time_by_base: dict[tuple[str, str, str, int], float] = {}
    fallback_fs = _clean_float(overrides.get("fs") or file_meta.get("fs")) or 1000.0
    synthetic_sample_idx: dict[tuple[str, str, str, int, int], int] = {}
    tt_cache: dict[tuple[Any, Any, Any], tuple[str | None, str | None, float | None, int | None]] = {}
    date_cache: dict[Any, str] = {}

    for line_no in range(header_line_idx + 1, len(lines)):
        line_str = lines[line_no].strip()
        if not line_str or line_str.startswith("#"):
            continue
        row = next(csv.reader([lines[line_no]], delimiter=delim), [])
        if not row or all(not c.strip() for c in row):
            continue

        def _cell(idx_opt: int | None) -> str:
            if idx_opt is None or idx_opt >= len(row):
                return ""
            return row[idx_opt].strip()

        row_meta: dict[str, str] = {}
        for m_key, m_i in meta_col_indices.items():
            val_s = _cell(m_i)
            if val_s:
                row_meta[m_key] = val_s

        aid = str(
            overrides.get("athlete_id")
            or row_meta.get("athlete_id")
            or file_meta.get("athlete_id")
            or fn_meta.get("athlete_id")
            or row_meta.get("athlete_name")
            or file_meta.get("athlete_name")
            or fn_meta.get("athlete_name")
            or "ATH_PARTNER"
        ).strip()
        aname = str(
            overrides.get("athlete_name")
            or row_meta.get("athlete_name")
            or file_meta.get("athlete_name")
            or fn_meta.get("athlete_name")
            or aid
        ).strip()

        raw_tt = (
            overrides.get("test_type")
            or row_meta.get("test_type")
            or file_meta.get("test_type")
            or fn_meta.get("test_type")
            or "CMJ"
        )
        raw_hand = overrides.get("hand_position") or row_meta.get("hand_position") or file_meta.get("hand_position")
        raw_leg = overrides.get("leg") or row_meta.get("leg") or file_meta.get("leg") or fn_meta.get("leg")
        tt_key = (raw_tt, raw_hand, raw_leg)
        cached_tt = tt_cache.get(tt_key)
        if cached_tt is None:
            cached_tt = normalize_partner_test_type(raw_tt, raw_hand, raw_leg)
            tt_cache[tt_key] = cached_tt
        tt_canon, leg_canon, drop_from_tt, target_reb = cached_tt
        if tt_canon is None:
            raise ValueError(f"第 {line_no + 1} 行存在未识别的测试项目类型: {raw_tt}")

        raw_t_idx = (
            overrides.get("trial_index")
            or row_meta.get("trial_index")
            or file_meta.get("trial_index")
            or fn_meta.get("trial_index")
            or 1
        )
        m_ti = re.search(r"\d+", str(raw_t_idx))
        t_idx = int(m_ti.group(0)) if m_ti else 1

        raw_date = (
            overrides.get("test_date")
            or row_meta.get("test_date")
            or file_meta.get("test_date")
            or fn_meta.get("test_date")
        )
        if raw_date not in date_cache:
            date_cache[raw_date] = parse_flexible_date(raw_date).isoformat()
        t_date = date_cache[raw_date]

        fl_v = _clean_float(_cell(col_idx[c_f_left]))
        fr_v = _clean_float(_cell(col_idx[c_f_right]))
        used_bare_l = False
        used_bare_r = False
        if c_t_left is not None or c_t_right is not None:
            tl_raw = _clean_float(_cell(col_idx[c_t_left])) if c_t_left is not None else None
            tr_raw = _clean_float(_cell(col_idx[c_t_right])) if c_t_right is not None else None
            ts_raw = _clean_float(_cell(col_idx[c_t_shared])) if c_t_shared is not None else None
            if tl_raw is not None:
                tl_v = tl_raw * u_left
                used_bare_l = bare_left_col
            elif ts_raw is not None and fl_v is not None:
                tl_v = ts_raw * u_shared
                used_bare_l = bare_shared
            else:
                tl_v = None
            if tr_raw is not None:
                tr_v = tr_raw * u_right
                used_bare_r = bare_right_col
            elif ts_raw is not None and fr_v is not None:
                tr_v = ts_raw * u_shared
                used_bare_r = bare_shared
            else:
                tr_v = None
        elif c_t_shared is not None:
            ts_raw = _clean_float(_cell(col_idx[c_t_shared]))
            ts_v = ts_raw * u_shared if ts_raw is not None else None
            tl_v = ts_v if fl_v is not None else None
            tr_v = ts_v if fr_v is not None else None
            used_bare_l = bare_shared and (tl_v is not None)
            used_bare_r = bare_shared and (tr_v is not None)
        else:
            tl_v = None
            tr_v = None

        drop_val = next(
            (
                v
                for v in (
                    _clean_float(overrides.get("drop_cm")),
                    _clean_float(row_meta.get("drop_cm")),
                    _clean_float(file_meta.get("drop_cm")),
                    fn_meta.get("drop_cm"),
                    drop_from_tt,
                )
                if v is not None
            ),
            None,
        )
        eff_drop_for_key = round(float(drop_val), 2) if drop_val is not None else (30.0 if tt_canon in ("DJ", "TTS") else 0.0)
        eff_reb_for_key = int(target_reb or (5 if tt_canon == "POGO" else 0))
        ext_sess_val = str(overrides.get("external_session_id") or row_meta.get("external_session_id") or file_meta.get("external_session_id") or "").strip()
        batch_val = str(overrides.get("batch_id") or row_meta.get("batch_id") or file_meta.get("batch_id") or "").strip()
        org_val = str(overrides.get("source_org") or row_meta.get("source_org") or file_meta.get("source_org") or "").strip()
        time_val = str(row_meta.get("test_time") or file_meta.get("test_time") or "").strip()
        sess_discrim = ext_sess_val or batch_val or time_val[:5]

        base_key = (aid, t_date, f"{org_val}|{sess_discrim}|{tt_canon}:{leg_canon or ''}:{eff_drop_for_key:g}:{eff_reb_for_key}", t_idx)
        cur_t_check = tl_v if tl_v is not None else tr_v
        if cur_t_check is not None and base_key in last_time_by_base:
            if cur_t_check < last_time_by_base[base_key] - 1e-4:
                auto_split_counter[base_key] = auto_split_counter.get(base_key, 0) + 1
        if cur_t_check is not None:
            last_time_by_base[base_key] = cur_t_check

        split_sub = auto_split_counter.get(base_key, 0)
        full_key = (*base_key, split_sub)

        if full_key not in trial_buckets:
            pref_raw = (
                overrides.get("is_prefiltered")
                if "is_prefiltered" in overrides
                else (row_meta.get("is_prefiltered") or file_meta.get("is_prefiltered"))
            )
            is_pref = _parse_bool_flag(pref_raw, default=default_is_prefiltered)
            bw_val = (
                _clean_float(overrides.get("bw_kg"))
                or _clean_float(row_meta.get("bw_kg"))
                or _clean_float(file_meta.get("bw_kg"))
            )
            trial_buckets[full_key] = {
                "athlete_id": aid,
                "athlete_name": aname,
                "test_date": t_date,
                "test_time": row_meta.get("test_time") or file_meta.get("test_time") or "",
                "test_type": tt_canon,
                "source_type": str(raw_tt).strip(),
                "trial_index": t_idx + split_sub,
                "leg_label": leg_canon,
                "drop_cm": drop_val if drop_val is not None else (30.0 if tt_canon in ("DJ", "TTS") else None),
                "explicit_bw_kg": bw_val,
                "is_prefiltered": is_pref,
                "target_rebounds": target_reb or (5 if tt_canon == "POGO" else None),
                "sport_position": (
                    overrides.get("sport_position")
                    or row_meta.get("sport_position")
                    or file_meta.get("sport_position")
                    or "general"
                ),
                "team": overrides.get("team") or row_meta.get("team") or file_meta.get("team") or "",
                "sex": overrides.get("sex") or row_meta.get("sex") or file_meta.get("sex") or None,
                "external_session_id": ext_sess_val or None,
                "batch_id": batch_val or None,
                "source_org": org_val,
                "bare_time_left": False,
                "bare_time_right": False,
                "t_left": [],
                "fz_left": [],
                "t_right": [],
                "fz_right": [],
            }
            trial_order.append(full_key)
            synthetic_sample_idx[full_key] = 0

        if c_t_shared is None and c_t_left is None and c_t_right is None:
            k_i = synthetic_sample_idx[full_key]
            synthetic_sample_idx[full_key] = k_i + 1
            synth_t = k_i / fallback_fs
            tl_v = synth_t if fl_v is not None else None
            tr_v = synth_t if fr_v is not None else None

        b = trial_buckets[full_key]
        b["sample_rows"] = b.get("sample_rows", 0) + 1
        if tl_v is not None and fl_v is not None:
            b["t_left"].append(tl_v)
            b["fz_left"].append(fl_v)
            if used_bare_l:
                b["bare_time_left"] = True
        if tr_v is not None and fr_v is not None:
            b["t_right"].append(tr_v)
            b["fz_right"].append(fr_v)
            if used_bare_r:
                b["bare_time_right"] = True

    if not trial_order:
        raise ValueError("CSV 未包含任何有效的力台采样数据行。")

    aligned_trials: list[dict[str, Any]] = []
    for key in trial_order:
        b = trial_buckets[key]
        # Auto-guard: bare unitless `time` / `时间` columns sometimes contain milliseconds (e.g. 0, 1, 2, ...).
        if b.get("bare_time_left") and len(b["t_left"]) >= 20:
            dt_med_l = float(np.median(np.diff(b["t_left"])))
            if 0.15 <= dt_med_l <= 25.0:
                b["t_left"] = [x * 0.001 for x in b["t_left"]]
        if b.get("bare_time_right") and len(b["t_right"]) >= 20:
            dt_med_r = float(np.median(np.diff(b["t_right"])))
            if 0.15 <= dt_med_r <= 25.0:
                b["t_right"] = [x * 0.001 for x in b["t_right"]]
        try:
            aligned = align_dual_plate_streams(b["t_left"], b["fz_left"], b["t_right"], b["fz_right"])
            b["aligned"] = aligned
            b["alignment_error"] = None
        except ValueError as exc:
            b["aligned"] = None
            b["alignment_error"] = str(exc)
        aligned_trials.append(b)

    return {
        "encoding": encoding,
        "delimiter": delim,
        "file_metadata": {**fn_meta, **file_meta},
        "trial_count": len(aligned_trials),
        "trials": aligned_trials,
    }


def _light_zero_phase_smooth(arr: np.ndarray) -> np.ndarray:
    """Optional ultra-light 3-point symmetric [0.25, 0.5, 0.25] kernel (zero phase lag)."""
    if arr.size < 5:
        return arr.copy()
    out = arr.copy()
    out[1:-1] = 0.25 * arr[:-2] + 0.50 * arr[1:-1] + 0.25 * arr[2:]
    return out


def _runs_bool(mask: np.ndarray, min_len: int) -> list[tuple[int, int]]:
    return runs_bool(mask, min_len)


def _auto_tare_dual(
    fz_l: np.ndarray,
    fz_r: np.ndarray,
    fs: float,
    min_unloaded_s: float = 0.08,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float, float]:
    """Per-plate independent auto-tare handling both large (>20N) and subtle/opposite-sign (±1.5..65N) drifts."""
    return auto_tare_dual_plate(fz_l, fz_r, fs, min_unloaded_s=min_unloaded_s, min_corr_n=1.5)


def _find_primary_flight(fz_tot: np.ndarray, fs: float, min_flight_s: float = 0.10) -> tuple[int, int] | None:
    """Locate primary takeoff->landing flight interval bounded by ground contact on both sides."""
    min_pts = max(8, int(round(min_flight_s * fs)))
    contact_min = max(5, int(round(0.020 * fs)))
    candidates = _runs_bool(fz_tot < 20.0, min_pts)
    valid_flights: list[tuple[int, int]] = []
    for a, b in candidates:
        if a < contact_min or b >= fz_tot.size - contact_min:
            continue
        # Must have genuine load before takeoff and landing contact after flight
        pre_max = float(np.max(fz_tot[max(0, a - int(round(0.30 * fs))) : a]))
        post_max = float(np.max(fz_tot[b : min(fz_tot.size, b + int(round(0.20 * fs)))]))
        if pre_max >= 150.0 and post_max >= 80.0:
            valid_flights.append((a, b))
    if not valid_flights:
        return None
    return max(valid_flights, key=lambda pair: pair[1] - pair[0])


def _calibrate_quiet_standing(
    fz_tot: np.ndarray,
    fs: float,
    limit_idx: int,
) -> dict[str, float | int] | None:
    """Find steady quiet-standing window before movement onset and compute body mass."""
    win = min(int(round(0.35 * fs)), max(30, limit_idx // 4))
    if limit_idx < win + 10:
        return None
    # Prefer initial window if already quiet, else quietest 300ms sliding window prior to takeoff
    first_seg = fz_tot[:win]
    first_mean = float(np.mean(first_seg))
    first_sd = float(np.std(first_seg, ddof=1)) if win > 1 else 2.0
    if 180.0 <= first_mean <= 1900.0 and first_sd <= 12.0:
        q_start, q_end = 0, win
    else:
        win_s = min(int(round(0.30 * fs)), max(30, limit_idx // 4))
        stride = max(1, int(round(0.015 * fs)))
        best_sd = float("inf")
        q_start, q_end = -1, -1
        for s in range(0, limit_idx - win_s + 1, stride):
            seg = fz_tot[s : s + win_s]
            m = float(np.mean(seg))
            if not (180.0 <= m <= 1900.0):
                continue
            sd = float(np.std(seg, ddof=1))
            if sd < best_sd:
                best_sd = sd
                q_start, q_end = s, s + win_s
        if q_start < 0:
            return None
        cand_mean = float(np.mean(fz_tot[q_start:q_end]))
        if best_sd > max(25.0, 0.035 * cand_mean):
            return None

    q_seg = fz_tot[q_start:q_end]
    bw_n = float(np.mean(q_seg))
    bw_kg = bw_n / G_ACCEL
    if not (18.0 <= bw_kg <= 195.0):
        return None
    sigma = float(np.std(q_seg, ddof=1)) if q_seg.size > 1 else 1.5
    return {
        "q_start": q_start,
        "q_end": q_end,
        "bw_n": bw_n,
        "bw_kg": bw_kg,
        "sigma_n": sigma,
    }


def _segmented_rfd(
    fz_tot: np.ndarray,
    start_idx: int,
    end_idx: int,
    fs: float,
    t_s: np.ndarray | None = None,
) -> dict[str, float | None]:
    """Compute 0-50ms, 0-100ms, 0-150ms average RFD (N/s) via shared signal_core fixed-window interpolator."""
    res = compute_fixed_window_rfd(fz_tot, start_idx, end_idx, fs, windows_ms=(50, 100, 150), t_s=t_s)
    return {f"rfd_0_{w_ms}_n_s": res.get(f"rfd_0_{w_ms}_n_s") for w_ms in (50, 100, 150)}


def _build_downsampled_series(
    t_s: np.ndarray,
    fz_tot: np.ndarray,
    fz_l: np.ndarray,
    fz_r: np.ndarray,
    vel_full: np.ndarray | None,
    ref_bw_n: float | None,
    anchor_idx: int = 0,
    max_points: int = 280,
) -> dict[str, Any]:
    n = t_s.size
    step = max(1, n // max_points)
    v_idx = np.arange(0, n, step)
    t_anchor = float(t_s[min(max(0, anchor_idx), n - 1)])
    t_rel_ms = (t_s[v_idx] - t_anchor) * 1000.0
    scale_n = ref_bw_n if (ref_bw_n and ref_bw_n > 50.0) else G_ACCEL * 75.0
    return {
        "t_s": [round(float(x), 4) for x in t_s[v_idx]],
        "t_ms": [round(float(x), 1) for x in t_rel_ms],
        "fz_n": [round(float(x), 1) for x in fz_tot[v_idx]],
        "fz_l_n": [round(float(x), 1) for x in fz_l[v_idx]],
        "fz_r_n": [round(float(x), 1) for x in fz_r[v_idx]],
        "fz_bw": [round(float(x / scale_n), 3) for x in fz_tot[v_idx]],
        "fz_l_bw": [round(float(x / scale_n), 3) for x in fz_l[v_idx]],
        "fz_r_bw": [round(float(x / scale_n), 3) for x in fz_r[v_idx]],
        "vel_ms": [round(float(vel_full[i]), 3) for i in v_idx] if vel_full is not None else [0.0] * len(v_idx),
    }


def _analyze_single_trial(
    raw_trial: dict[str, Any],
    *,
    ref_bw_kg: float | None,
    mass_source: str,
    mass_drift_warning: str | None,
    allow_light_smooth: bool,
    sj_min_quiet_s: float,
) -> dict[str, Any]:
    """Execute deterministic biomechanics & trial-level QC on one aligned dual-plate trial."""
    tt = raw_trial["test_type"]
    t_idx = raw_trial["trial_index"]

    if raw_trial.get("aligned") is None:
        return {
            "athlete_id": raw_trial["athlete_id"],
            "athlete_name": raw_trial["athlete_name"],
            "test_date": raw_trial["test_date"],
            "test_time": raw_trial["test_time"],
            "test_type": tt,
            "trial_index": t_idx,
            "qc_status": QC_INVALID,
            "qc_code": "ALIGNMENT_FAILED",
            "qc_reason": raw_trial.get("alignment_error") or "双板时间轴对齐失败",
            "qc_warnings": [],
            "is_prefiltered": raw_trial["is_prefiltered"],
            "filter_applied": "none",
            "metrics": {},
            "series": None,
        }

    al = raw_trial["aligned"]
    t_s: np.ndarray = al["t_s"]
    fs: float = float(al["fs"])
    dt = 1.0 / fs
    fz_l = al["fz_left"].copy()
    fz_r = al["fz_right"].copy()

    # Filtering policy: skip strong low-pass when is_prefiltered=True
    if not raw_trial["is_prefiltered"] and allow_light_smooth:
        fz_l = _light_zero_phase_smooth(fz_l)
        fz_r = _light_zero_phase_smooth(fz_r)
        filter_applied = "light_3pt_zero_phase"
    else:
        filter_applied = "none_prefiltered" if raw_trial["is_prefiltered"] else "none_raw"

    min_unloaded = 0.04 if tt in ("POGO", "POGO_FREE") else 0.08
    if tt in ISO_TYPES:
        # The initial support load is real (not an empty plate or flight).
        fz_tot, zero_off_n, zero_off_l, zero_off_r = fz_l + fz_r, 0.0, 0.0, 0.0
    else:
        fz_l, fz_r, fz_tot, zero_off_n, zero_off_l, zero_off_r = _auto_tare_dual(
            fz_l, fz_r, fs, min_unloaded_s=min_unloaded
        )
    n = fz_tot.size

    qc_warnings: list[str] = []
    if max(abs(zero_off_n), abs(zero_off_l), abs(zero_off_r)) >= 5.0:
        qc_warnings.append(
            f"检测到空载零偏（总 {zero_off_n:+.1f} N，左 {zero_off_l:+.1f} N / 右 {zero_off_r:+.1f} N），已自动归零校正。"
        )
    if mass_drift_warning:
        qc_warnings.append(mass_drift_warning)

    # Single-leg active plate & leg binding (final opposite-plate touch check is window-scoped per protocol below!)
    channel_info: dict[str, Any] | None = None
    tested_leg = raw_trial.get("leg_label")
    if tt in ("SL_CMJ", "SL_SJ", "TTS", "SL_IMTP"):
        channel_info = detect_single_leg_channel(
            fz_l,
            fz_r,
            explicit_leg=tested_leg,
            ref_bw_n=(ref_bw_kg * G_ACCEL if ref_bw_kg else None),
            fs=fs,
        )
        tested_leg = channel_info["tested_leg"]
        if channel_info["leg_source"] == "inferred_from_active_plate":
            qc_warnings.append(f"单腿项目未显式标注腿侧，已按物理活跃板 ({channel_info['active_plate']}) 自动绑定为 {tested_leg}。")

    def _check_sl_touch(win_start: int, win_end: int, bw_n_ref: float | None) -> bool:
        """Check opposite-plate touchdown strictly inside the active movement window."""
        if not channel_info:
            return False
        ap = channel_info.get("active_plate")
        if ap == "both":
            channel_info["opposite_plate_touch"] = True
            return True
        if ap not in ("left", "right"):
            channel_info["opposite_plate_touch"] = False
            return False
        free_sig = fz_r if ap == "left" else fz_l
        touched, max_free = detect_opposite_plate_touch(free_sig, win_start, win_end, bw_n_ref, fs)
        channel_info["opposite_plate_touch"] = touched
        channel_info["opposite_plate_max_n"] = max_free
        if touched and not any("非测试板" in w for w in qc_warnings):
            qc_warnings.append(f"检测到动作期间另一块非测试板存在额外受力触碰（峰值 {max_free:.0f} N）。")
        return touched

    # Base empty metrics dict (strict None defaults — never 0!)
    metrics: dict[str, Any] = {
        "bw_kg": _r_or_none(ref_bw_kg, 3),
        "bw_n": _r_or_none(ref_bw_kg * G_ACCEL if ref_bw_kg else None, 2),
        "mass_source": mass_source,
        "zero_offset_n": zero_off_n,
        "zero_offset_l_n": zero_off_l,
        "zero_offset_r_n": zero_off_r,
        "h_imp_cm": None,
        "h_ft_cm": None,
        "h_imp_cm_raw": None,
        "h_ft_cm_raw": None,
        "takeoff_vel_m_s": None,
        "net_impulse_ns": None,
        "pf_n": None,
        "pf_bw": None,
        "mean_f_n": None,
        "mean_f_bw": None,
        "peak_power_w_kg": None,
        "unweighting_ms": None,
        "braking_ms": None,
        "propulsive_ms": None,
        "ttt_ms": None,
        "flight_ms": None,
        "gct_ms": None,
        "rsi_mod": None,
        "rsi_mod_imp": None,
        "rsi_mod_ft": None,
        "rsi_jh": None,
        "ft_gct": None,
        "tts_s": None,
        "tts_ms": None,
        "landing_pf_n": None,
        "landing_pf_bw": None,
        "sj_pre_dip_cm": None,
        "sj_pre_dip_vel_m_s": None,
        "sj_pre_dip_pct_bw": None,
        "sj_quiet_duration_s": None,
        "rfd_braking": {"rfd_0_50_n_s": None, "rfd_0_100_n_s": None, "rfd_0_150_n_s": None},
        "rfd_propulsive": {"rfd_0_50_n_s": None, "rfd_0_100_n_s": None, "rfd_0_150_n_s": None},
        "quiet_standing_balance": bilateral_asymmetry(None, None),
        "bilateral": {
            "braking_impulse": bilateral_asymmetry(None, None),
            "braking_peak_force": bilateral_asymmetry(None, None),
            "propulsive_peak_power": bilateral_asymmetry(None, None),
            "concentric_impulse": bilateral_asymmetry(None, None),
            "concentric_net_impulse": bilateral_asymmetry(None, None),
            "contact_total_impulse": bilateral_asymmetry(None, None),
        },
        "events_s": {"onset_s": None, "takeoff_s": None, "landing_s": None},
    }

    phases_ms: dict[str, float | None] = {
        "onset": None,
        "unweighting_end": None,
        "braking_end": None,
        "takeoff": None,
        "landing": None,
        "unweighting_dur": None,
        "braking_dur": None,
        "propulsive_dur": None,
        "flight_dur": None,
    }

    # =========================================================================
    if tt in ISO_TYPES:
        # Shoulder trials may include setup and repositioning before the scoring origin (relative to waveform start).
        if tt == "ASH_I" and raw_trial.get("scoring_origin_s") is not None:
            start = float(raw_trial["scoring_origin_s"])
            clip_dur_s = float(t_s[-1] - t_s[0]) if t_s.size >= 2 else 0.0
            if not (0.0 <= start < clip_dur_s):
                raise ValueError("肩等长评分原点超出波形时间范围。")
            origin_abs = float(t_s[0]) + start
            idx0 = int(np.searchsorted(t_s, origin_abs))
            t_s = t_s[idx0:]
            fz_l = fz_l[idx0:]
            fz_r = fz_r[idx0:]
            fz_tot = fz_tot[idx0:]
            n = fz_tot.size
            metrics["scoring_origin_s"] = start
        rest = max(3, round(fs * .4))
        span = max(2, round(fs * .04))
        if n < rest + span:
            reason = "保留至少 0.4 秒稳定起始段后再施力"
            baseline = float(np.median(fz_tot)) if n > 0 else 0.0
            noise = 0.0
            runs = []
            motion = fz_tot[rest:]
        else:
            baseline = float(np.median(fz_tot[:rest]))
            motion = fz_tot[rest:]
            noise = float(np.std(fz_tot[:rest]))
            threshold = baseline + max(15, 5 * noise)
            runs = _runs_bool(motion > threshold, span)
            reason = ""
        if tt == "SL_IMTP" and runs and channel_info:
            pull_start = rest + runs[0][0]
            pull_end = rest + runs[-1][1]
            _check_sl_touch(pull_start, pull_end, ref_bw_kg * G_ACCEL if ref_bw_kg else None)
        if not reason:
            if noise > max(10, abs(baseline) * .05):
                reason = "保留至少 0.4 秒稳定起始段后再施力"
            elif not runs:
                reason = "未检测到持续施力，峰值不计分"
            elif not ref_bw_kg:
                reason = "缺少运动员体重，不能换算相对力"
            elif tt == "SL_IMTP" and (tested_leg not in ("L", "R") or channel_info["opposite_plate_touch"]
                                      or channel_info["active_plate"] not in ("left", "right")):
                reason = "单腿拉力测试侧不明确或双板同时受力"
            elif tt == "HIP_ISO" and baseline <= 0:
                reason = "桥式髋伸须保留起始支撑力"
        if not reason:
            peak = max(float(np.max(motion[a:b])) for a, b in runs)
            force = peak - baseline if tt == "ASH_I" else peak
            metrics.update(pf_n=round(force, 3), pf_bw=round(force / (ref_bw_kg * G_ACCEL), 5),
                           support_n=round(baseline, 3))
            if tt == "IMTP":
                onset_idx = rest + runs[0][0]
                t_seg = t_s[onset_idx:]
                f_seg = fz_tot[onset_idx:]
                if t_seg.size >= 2:
                    t0 = float(t_seg[0])
                    dur_iso = float(t_seg[-1] - t0)
                    seg_dt = np.diff(t_seg)
                    max_gap_s = max(0.025, 2.5 / fs)
                    metrics["imtp_start_n"] = round(baseline, 2)
                    for w_ms in (100, 150, 200, 250):
                        w_s = w_ms / 1000.0
                        if dur_iso + 1e-9 < w_s:
                            continue
                        t_target = t0 + w_s
                        hi = int(np.searchsorted(t_seg, t_target, side="right"))
                        if hi > 1 and np.any(seg_dt[: min(hi, seg_dt.size)] > max_gap_s):
                            continue
                        fw = float(np.interp(t_target, t_seg, f_seg))
                        metrics[f"imtp_f{w_ms}_n"] = round(fw, 2)
                        metrics[f"imtp_rfd_{w_ms}"] = round((fw - baseline) / w_s, 1)
        return {
            **{k: raw_trial[k] for k in ("athlete_id", "athlete_name", "test_date", "test_time", "test_type",
                                         "trial_index", "is_prefiltered")},
            "tested_leg": tested_leg, "channel": channel_info, "alignment": al["alignment"],
            "filter_applied": filter_applied, "qc_status": QC_INVALID if reason else QC_VALID,
            "qc_code": "ISO_INVALID" if reason else "OK", "qc_reason": reason, "qc_warnings": qc_warnings,
            "phases_ms": phases_ms, "metrics": metrics, "series": None,
        }

    # Branch 1: Standing Jumps (SJ, CMJ, CMJA, SL_CMJ)
    # =========================================================================
    if tt in ("SJ", "SJA", "SL_SJ", "CMJ", "CMJA", "SL_CMJ"):
        min_fl_s = 0.08 if tt in ("SL_CMJ", "SL_SJ") else 0.10
        fl_pair = _find_primary_flight(fz_tot, fs, min_flight_s=min_fl_s)
        cal = raw_trial.get("_standing_cal")
        if fl_pair is None or cal is None:
            reason = "未识别出有效的起跳离地事件或静站体质量基线，保留原始曲线。"
            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": tested_leg,
                "channel": channel_info,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": QC_INVALID,
                "qc_code": "MISSING_TAKEOFF_OR_BASELINE",
                "qc_reason": reason,
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, ref_bw_kg * G_ACCEL if ref_bw_kg else None),
            }

        idx_to, idx_land = fl_pair
        bw_n = float(cal["bw_n"])
        bw_kg = float(cal["bw_kg"])
        sigma_q = float(cal["sigma_n"])
        q_start, q_end = int(cal["q_start"]), int(cal["q_end"])
        metrics["bw_kg"] = round(bw_kg, 3)
        metrics["bw_n"] = round(bw_n, 2)

        flight_s = float(t_s[idx_land] - t_s[idx_to])
        flight_ms = flight_s * 1000.0
        h_ft_cm_raw = (G_ACCEL * (flight_s ** 2) / 8.0) * 100.0
        metrics["flight_ms"] = round(flight_ms, 2)
        metrics["h_ft_cm_raw"] = h_ft_cm_raw
        metrics["h_ft_cm"] = round(h_ft_cm_raw, 2)
        metrics["events_s"]["takeoff_s"] = round(float(t_s[idx_to]), 4)
        metrics["events_s"]["landing_s"] = round(float(t_s[idx_land]), 4)
        if tt not in ("SL_CMJ", "SL_SJ"):
            metrics["quiet_standing_balance"] = bilateral_asymmetry(
                float(np.mean(fz_l[q_start:q_end])), float(np.mean(fz_r[q_start:q_end]))
            )

        # Landing peak force in first 200ms after landing
        w_land_200 = min(n - idx_land, max(1, int(round(0.200 * fs))))
        if w_land_200 > 0:
            l_pf = float(np.max(fz_tot[idx_land : idx_land + w_land_200]))
            metrics["landing_pf_n"] = round(l_pf, 1)
            metrics["landing_pf_bw"] = round(l_pf / bw_n, 2)

        # ---- Special strict QC for SJ (Squat Jump) ----
        if tt in ("SJ", "SJA", "SL_SJ"):
            # 1) Locate propulsion/movement onset going backward from takeoff or forward from quiet baseline
            thresh = max(15.0, 5.0 * sigma_q)
            # Check continuous stable posture segment prior to movement before idx_to
            pre_to = fz_tot[:idx_to]
            quiet_band = max(32.0, 0.045 * bw_n, 5.5 * sigma_q)
            stable_mask = np.abs(pre_to - bw_n) <= quiet_band
            stable_runs = _runs_bool(stable_mask, max(10, int(round(0.25 * fs))))
            # Find the last stable run ending shortly before takeoff (within 1.4s before idx_to)
            near_runs = [r for r in stable_runs if (idx_to - r[1]) <= int(round(1.40 * fs))]
            best_quiet_run = max(near_runs, key=lambda r: r[1] - r[0]) if near_runs else (
                max(stable_runs, key=lambda r: r[1] - r[0]) if stable_runs else (q_start, q_end)
            )
            quiet_dur_s = float(t_s[min(n - 1, best_quiet_run[1])] - t_s[best_quiet_run[0]])
            metrics["sj_quiet_duration_s"] = round(quiet_dur_s, 3)

            if quiet_dur_s + 1e-6 < sj_min_quiet_s:
                phases_ms.update(takeoff=0.0, landing=round(flight_ms, 1), flight_dur=round(flight_ms, 1))
                return {
                    "athlete_id": raw_trial["athlete_id"],
                    "athlete_name": raw_trial["athlete_name"],
                    "test_date": raw_trial["test_date"],
                    "test_time": raw_trial["test_time"],
                    "test_type": tt,
                    "trial_index": t_idx,
                    "tested_leg": tested_leg if tt == "SL_SJ" else None,
                    "channel": channel_info if tt == "SL_SJ" else None,
                    "alignment": al["alignment"],
                    "is_prefiltered": raw_trial["is_prefiltered"],
                    "filter_applied": filter_applied,
                    "qc_status": QC_INVALID,
                    "qc_code": "SJ_INSUFFICIENT_QUIET",
                    "qc_reason": f"静止起点不足（离地前连续稳定姿势仅 {quiet_dur_s:.2f} s，不足 {sj_min_quiet_s:.1f} s）",
                    "qc_warnings": qc_warnings,
                    "phases_ms": phases_ms,
                    "metrics": metrics,
                    "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, bw_n, anchor_idx=idx_to),
                }
            if quiet_dur_s < 1.2:
                qc_warnings.append(f"静蹲停顿约 {quiet_dur_s:.2f} s（已达标计分，建议下次静停 1.2–1.5 s 更稳）。")

            # Local baseline on the verified quiet hold immediately preceding movement
            hold_s = max(best_quiet_run[0], best_quiet_run[1] - int(round(min(1.0, quiet_dur_s) * fs)))
            hold_seg = fz_tot[hold_s : best_quiet_run[1]]
            if hold_seg.size >= 20:
                bw_n = float(np.mean(hold_seg))
                bw_kg = bw_n / G_ACCEL
                sigma_q = float(np.std(hold_seg, ddof=1))
                metrics["bw_kg"] = round(bw_kg, 3)
                metrics["bw_n"] = round(bw_n, 2)

            thresh = max(14.0, 4.5 * sigma_q)
            search_s = max(best_quiet_run[0] + int(round(0.35 * fs)), best_quiet_run[1] - int(round(0.15 * fs)))
            win_sus = max(8, int(round(0.015 * fs)))
            idx_onset = best_quiet_run[1]
            for i in range(search_s, max(search_s, idx_to - int(round(0.06 * fs)) - win_sus + 1)):
                if np.all(np.abs(fz_tot[i : i + win_sus] - bw_n) > thresh):
                    idx_onset = max(best_quiet_run[0], i - int(round(0.020 * fs)))
                    break

            t_seg = t_s[idx_onset : idx_to + 1]
            seg_f = fz_tot[idx_onset : idx_to + 1]
            acc = (seg_f - bw_n) / bw_kg
            vel = cumulative_integrate(acc, t_s=t_seg, dt=dt)
            disp = cumulative_integrate(vel, t_s=t_seg, dt=dt)

            pre_dip_cm = abs(min(0.0, float(np.min(disp)))) * 100.0
            pre_dip_vel = abs(min(0.0, float(np.min(vel))))
            drive_idx = np.flatnonzero(seg_f > bw_n + thresh)
            pre_drive_slice = seg_f[: int(drive_idx[0]) + 1] if drive_idx.size else seg_f
            pre_dip_n = max(0.0, bw_n - float(np.min(pre_drive_slice)))
            pre_dip_pct_bw = (pre_dip_n / bw_n) * 100.0

            metrics["sj_pre_dip_cm"] = round(pre_dip_cm, 2)
            metrics["sj_pre_dip_vel_m_s"] = round(pre_dip_vel, 3)
            metrics["sj_pre_dip_pct_bw"] = round(pre_dip_pct_bw, 2)

            # 3-Tier SJ Grading:
            #   VALID (标准): pre_dip_cm <= 0.60 and pre_dip_vel <= 0.065 and pre_dip_pct_bw <= 4.5
            #   REFERENCE_ONLY (仅参考 / 轻微预下沉): pre_dip_cm <= 2.00 and pre_dip_vel <= 0.165 and pre_dip_pct_bw <= 10.0
            #   INVALID_FOR_SCORING (明显预下沉): exceeds reference bounds -> impulse height & EUR strictly excluded!
            if pre_dip_cm > 2.00 or pre_dip_vel > 0.165 or pre_dip_pct_bw > 10.0:
                vel_full = np.zeros(n, dtype=np.float64)
                phases_ms.update(takeoff=0.0, landing=round(flight_ms, 1), flight_dur=round(flight_ms, 1))
                return {
                    "athlete_id": raw_trial["athlete_id"],
                    "athlete_name": raw_trial["athlete_name"],
                    "test_date": raw_trial["test_date"],
                    "test_time": raw_trial["test_time"],
                    "test_type": tt,
                    "trial_index": t_idx,
                    "tested_leg": tested_leg if tt == "SL_SJ" else None,
                    "channel": channel_info if tt == "SL_SJ" else None,
                    "alignment": al["alignment"],
                    "is_prefiltered": raw_trial["is_prefiltered"],
                    "filter_applied": filter_applied,
                    "qc_status": QC_INVALID,
                    "qc_code": "SJ_OBVIOUS_PRE_DIP",
                    "qc_reason": f"明显预下沉（预下沉 {pre_dip_cm:.2f} cm，下行速度 {pre_dip_vel:.3f} m/s），禁止计入冲量法与 EUR",
                    "qc_warnings": qc_warnings,
                    "phases_ms": phases_ms,
                    "metrics": metrics,
                    "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, vel_full, bw_n, anchor_idx=idx_to),
                }

            is_standard = pre_dip_cm <= 0.60 and pre_dip_vel <= 0.065 and pre_dip_pct_bw <= 4.5
            qc_status = QC_VALID if is_standard else QC_REFERENCE
            qc_code = "SJ_STANDARD" if is_standard else "SJ_MINOR_PRE_DIP_REF"
            qc_reason = (
                f"标准静蹲跳（预下沉 {pre_dip_cm:.2f} cm，下行速度 {pre_dip_vel:.3f} m/s）"
                if is_standard
                else f"轻微预下沉 · 仅供参考（预下沉 {pre_dip_cm:.2f} cm，下行速度 {pre_dip_vel:.3f} m/s，不混入标准对比与 EUR）"
            )

            # Propulsion start index for SJ
            idx_prop_start = idx_onset + int(np.argmin(disp)) if not is_standard else idx_onset
            ttt_s = float(t_s[idx_to] - t_s[idx_onset])
            prop_s = float(t_s[idx_to] - t_s[idx_prop_start])
            net_imp = integrate_series(seg_f - bw_n, t_s=t_seg, dt=dt)
            v_to = net_imp / bw_kg
            h_imp_cm_raw = ((v_to ** 2) / (2.0 * G_ACCEL) * 100.0) if v_to > 0 else None
            if h_imp_cm_raw is None or ttt_s <= 0.05:
                return {
                    "athlete_id": raw_trial["athlete_id"],
                    "athlete_name": raw_trial["athlete_name"],
                    "test_date": raw_trial["test_date"],
                    "test_time": raw_trial["test_time"],
                    "test_type": tt,
                    "trial_index": t_idx,
                    "tested_leg": tested_leg if tt == "SL_SJ" else None,
                    "channel": channel_info if tt == "SL_SJ" else None,
                    "alignment": al["alignment"],
                    "is_prefiltered": raw_trial["is_prefiltered"],
                    "filter_applied": filter_applied,
                    "qc_status": QC_INVALID,
                    "qc_code": "SJ_INVALID_IMPULSE",
                    "qc_reason": "静蹲跳起跳净冲量异常，未计分",
                    "qc_warnings": qc_warnings,
                    "phases_ms": phases_ms,
                    "metrics": metrics,
                    "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, bw_n, anchor_idx=idx_onset),
                }

            prop_f = fz_tot[idx_prop_start : idx_to + 1]
            prop_v = vel[(idx_prop_start - idx_onset) :]
            t_prop = t_s[idx_prop_start : idx_to + 1]
            pf_n = float(np.max(prop_f))
            mean_f_n = float(np.mean(prop_f))
            pp_w_kg = float(np.max(prop_f * prop_v)) / bw_kg
            rfd_sj = _segmented_rfd(fz_tot, idx_prop_start, idx_to, fs, t_s=t_s)

            # Compute gross and net per-plate propulsive impulse independently (never copy gross into net!)
            sj_imp = compute_window_impulses(
                fz_l, fz_r, idx_prop_start, idx_to, t_s=t_s, dt=dt, bw_n=bw_n, q_start=q_start, q_end=q_end
            )
            con_asym_sj = bilateral_asymmetry(sj_imp["gross"]["left"], sj_imp["gross"]["right"])
            con_net_asym_sj = bilateral_asymmetry(
                sj_imp["net_equal_half_bw"]["left"], sj_imp["net_equal_half_bw"]["right"]
            )

            if tt == "SL_SJ" and channel_info:
                if _check_sl_touch(idx_onset - int(round(0.20 * fs)), idx_land + int(round(0.50 * fs)), bw_n):
                    if qc_status == QC_VALID:
                        qc_status = QC_REFERENCE
                        qc_code = "SL_OPPOSITE_PLATE_TOUCH"
                        qc_reason = "单腿静蹲起跳/落地期间另一侧板检测到触碰借力，列为仅参考试次"

            metrics.update(
                h_imp_cm_raw=h_imp_cm_raw,
                h_imp_cm=round(h_imp_cm_raw, 2),
                takeoff_vel_m_s=round(v_to, 3),
                net_impulse_ns=round(net_imp, 2),
                pf_n=round(pf_n, 1),
                pf_bw=round(pf_n / bw_n, 3),
                mean_f_n=round(mean_f_n, 1),
                mean_f_bw=round(mean_f_n / bw_n, 3),
                peak_power_w_kg=round(pp_w_kg, 2),
                unweighting_ms=0.0,
                braking_ms=0.0,
                propulsive_ms=round(prop_s * 1000.0, 1),
                ttt_ms=round(ttt_s * 1000.0, 1),
                rsi_mod=round((h_imp_cm_raw / 100.0) / ttt_s, 4),
                rsi_mod_imp=round((h_imp_cm_raw / 100.0) / ttt_s, 4),
                rsi_mod_ft=round((h_ft_cm_raw / 100.0) / ttt_s, 4),
                rfd_propulsive={k: _r_or_none(v, 1) for k, v in rfd_sj.items()},
            )
            metrics["events_s"]["onset_s"] = round(float(t_s[idx_onset]), 4)
            if tt != "SL_SJ":
                metrics["bilateral"]["concentric_impulse"] = con_asym_sj
                metrics["bilateral"]["concentric_net_impulse"] = con_net_asym_sj

            phases_ms.update(
                onset=0.0,
                unweighting_end=0.0,
                braking_end=0.0,
                takeoff=round(ttt_s * 1000.0, 1),
                landing=round(float(t_s[idx_land] - t_s[idx_onset]) * 1000.0, 1),
                unweighting_dur=0.0,
                braking_dur=0.0,
                propulsive_dur=round(prop_s * 1000.0, 1),
                flight_dur=round(flight_ms, 1),
            )
            vel_full = np.zeros(n, dtype=np.float64)
            vel_full[idx_onset : idx_to + 1] = vel
            vel_full[idx_to:idx_land] = v_to - G_ACCEL * (t_s[idx_to:idx_land] - t_s[idx_to])

            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": tested_leg if tt == "SL_SJ" else None,
                "channel": channel_info if tt == "SL_SJ" else None,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": qc_status,
                "qc_code": qc_code,
                "qc_reason": qc_reason,
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, vel_full, bw_n, anchor_idx=idx_onset),
            }

        # ---- Countermovement Jumps: CMJ, CMJA, SL_CMJ ----
        thresh = max(15.0, 5.0 * sigma_q)
        search_start = q_end if q_start == 0 else (q_start + (q_end - q_start) // 2)
        # A postural adjustment followed by a new quiet plateau is not jump onset.
        # Only advance when there is a distinct second standing plateau starting after q_end.
        stable = _runs_bool(np.abs(fz_tot[:idx_to] - bw_n) <= max(32, .045 * bw_n), round(.35 * fs))
        if len(stable) >= 2 and stable[-1][0] > q_end:
            a, b = stable[-1]
            search_start = max(search_start, a + (b - a) // 2)
        search_end = max(search_start + 1, idx_to - int(round(0.08 * fs)))
        win_sus = max(5, int(round(0.020 * fs)))
        idx_onset = None
        for i in range(search_start, max(search_start, search_end - win_sus + 1)):
            if np.all(np.abs(fz_tot[i : i + win_sus] - bw_n) > thresh):
                idx_onset = max(q_start + (q_end - q_start) // 2, i - int(round(0.025 * fs)))
                break
        if idx_onset is None:
            soft_thresh = max(10.0, 3.0 * sigma_q)
            for i in range(search_start, max(search_start, idx_to - win_sus + 1)):
                if np.all(np.abs(fz_tot[i : i + win_sus] - bw_n) > soft_thresh):
                    idx_onset = max(q_start + (q_end - q_start) // 2, i - int(round(0.025 * fs)))
                    break

        if idx_onset is None or (idx_to - idx_onset) < int(round(0.12 * fs)):
            metrics["h_ft_cm"] = None
            metrics["h_ft_cm_raw"] = None
            metrics["flight_ms"] = None
            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": tested_leg,
                "channel": channel_info,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": QC_INVALID,
                "qc_code": "CMJ_ONSET_NOT_FOUND",
                "qc_reason": "未识别出有效的反向跳起跳启动点，动力学指标已置空。",
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, bw_n),
            }

        t_seg = t_s[idx_onset : idx_to + 1]
        seg_f = fz_tot[idx_onset : idx_to + 1]
        acc = (seg_f - bw_n) / bw_kg
        vel = cumulative_integrate(acc, t_s=t_seg, dt=dt)
        disp = cumulative_integrate(vel, t_s=t_seg, dt=dt)

        rel_min_v = int(np.argmin(vel))
        rel_brake_end = int(np.argmin(disp))
        net_imp = integrate_series(seg_f - bw_n, t_s=t_seg, dt=dt)
        v_to = net_imp / bw_kg

        if rel_min_v <= 0 or rel_brake_end <= rel_min_v or rel_brake_end >= len(vel) - 2 or v_to <= 0.3:
            metrics["h_ft_cm"] = None
            metrics["h_ft_cm_raw"] = None
            metrics["flight_ms"] = None
            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": tested_leg,
                "channel": channel_info,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": QC_INVALID,
                "qc_code": "CMJ_PHASE_INVALID",
                "qc_reason": "反向跳减重/制动/推进分期异常，未计分。",
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, bw_n),
            }

        idx_unw_end = idx_onset + rel_min_v
        idx_brake_end = idx_onset + rel_brake_end
        unw_ms = float(t_s[idx_unw_end] - t_s[idx_onset]) * 1000.0
        brake_ms = float(t_s[idx_brake_end] - t_s[idx_unw_end]) * 1000.0
        prop_ms = float(t_s[idx_to] - t_s[idx_brake_end]) * 1000.0
        ttt_s = float(t_s[idx_to] - t_s[idx_onset])
        ttt_ms = ttt_s * 1000.0

        h_imp_cm_raw = (v_to ** 2) / (2.0 * G_ACCEL) * 100.0

        prop_f = fz_tot[idx_brake_end : idx_to + 1]
        prop_v = vel[rel_brake_end:]
        t_brake = t_s[idx_unw_end : idx_brake_end + 1]
        t_prop = t_s[idx_brake_end : idx_to + 1]
        prop_p = prop_f * prop_v
        pf_n = float(np.max(prop_f))
        mean_f_n = float(np.mean(prop_f))
        idx_pp_rel = int(np.argmax(prop_p))
        pp_w_kg = float(prop_p[idx_pp_rel]) / bw_kg

        rfd_br = _segmented_rfd(fz_tot, idx_unw_end, idx_brake_end, fs, t_s=t_s)
        rfd_pr = _segmented_rfd(fz_tot, idx_brake_end, idx_to, fs, t_s=t_s)

        # Bilateral suite for bilateral CMJ / CMJA:
        #   - Braking & Concentric asymmetries use TOTAL per-plate impulse (no 0.5*BW bias, immune to micro phase lag)
        #   - Braking Peak Force & Propulsive Peak Power use INDEPENDENT per-plate phase peaks
        if tt in ("CMJ", "CMJA"):
            metrics["cmj_pf_l_n"] = round(float(np.max(fz_l[idx_brake_end:idx_to + 1])), 2)
            metrics["cmj_pf_r_n"] = round(float(np.max(fz_r[idx_brake_end:idx_to + 1])), 2)
            br_imp = compute_window_impulses(
                fz_l, fz_r, idx_unw_end, idx_brake_end, t_s=t_s, dt=dt, bw_n=bw_n, q_start=q_start, q_end=q_end
            )
            metrics["bilateral"]["braking_impulse"] = bilateral_asymmetry(
                br_imp["gross"]["left"], br_imp["gross"]["right"]
            )
            metrics["bilateral"]["braking_net_impulse"] = bilateral_asymmetry(
                br_imp["net_equal_half_bw"]["left"], br_imp["net_equal_half_bw"]["right"]
            )
            metrics["bilateral"]["braking_peak_force"] = bilateral_asymmetry(
                float(np.max(fz_l[idx_unw_end : idx_brake_end + 1])),
                float(np.max(fz_r[idx_unw_end : idx_brake_end + 1])),
            )
            prop_v_pos = np.maximum(0.0, prop_v)
            metrics["bilateral"]["propulsive_peak_power"] = bilateral_asymmetry(
                float(np.max(fz_l[idx_brake_end : idx_to + 1] * prop_v_pos)),
                float(np.max(fz_r[idx_brake_end : idx_to + 1] * prop_v_pos)),
            )
            con_imp = compute_window_impulses(
                fz_l, fz_r, idx_brake_end, idx_to, t_s=t_s, dt=dt, bw_n=bw_n, q_start=q_start, q_end=q_end
            )
            metrics["bilateral"]["concentric_impulse"] = bilateral_asymmetry(
                con_imp["gross"]["left"], con_imp["gross"]["right"]
            )
            metrics["bilateral"]["concentric_net_impulse"] = bilateral_asymmetry(
                con_imp["net_equal_half_bw"]["left"], con_imp["net_equal_half_bw"]["right"]
            )

        # Extra CMJ biomechanical detail for Channel B compatibility
        concentric_net_arr = seg_f[rel_brake_end:] - bw_n
        con_t_rel = t_prop - t_prop[0]

        def _imp_sub_t(end_s: float) -> float:
            if con_t_rel.size < 2 or end_s <= 0.0:
                return 0.0
            mask_in = con_t_rel < end_s
            ts_sub = np.append(con_t_rel[mask_in], end_s)
            ys_sub = np.interp(ts_sub, con_t_rel, concentric_net_arr)
            return float(trapezoid(ys_sub, x=ts_sub))

        con_total_ns = integrate_series(concentric_net_arr, t_s=t_prop, dt=dt)
        p1_ns = _imp_sub_t(float(con_t_rel[-1]) / 2.0) if con_t_rel.size > 2 else con_total_ns * 0.5
        ecc_seg = seg_f[: rel_brake_end + 1]
        depth_cm = abs(float(np.min(disp))) * 100.0
        fv0_n = float(seg_f[rel_brake_end])

        ft_imp_diff = h_ft_cm_raw - h_imp_cm_raw
        action_cues = detect_cmj_action_cues(
            fz_tot, fz_l, fz_r, bw_n, fs,
            idx_onset=idx_onset, idx_unw_end=idx_unw_end, idx_brake_end=idx_brake_end,
            idx_to=idx_to, idx_land=idx_land,
            h_imp_cm=h_imp_cm_raw, h_ft_cm=h_ft_cm_raw,
            t_s=t_s, is_single_leg=(tt == "SL_CMJ"),
        )
        if ft_imp_diff > 5.0:
            qc_warnings.append(
                f"腾空法跳高 ({h_ft_cm_raw:.1f} cm) 比冲量法 ({h_imp_cm_raw:.1f} cm) 高出 {ft_imp_diff:.1f} cm，疑似落地屈膝收腿，已采用冲量法主成绩。"
            )

        depth_m_val = depth_cm / 100.0
        ecc_range_stiff_val = round(float(np.ptp(ecc_seg)) / depth_m_val, 2) if depth_m_val > 0 else None
        vald_stiff_val = round(float(pf_n) / depth_m_val, 2) if depth_m_val > 0 else None
        metrics.update(
            h_imp_cm_raw=h_imp_cm_raw,
            h_imp_cm=round(h_imp_cm_raw, 2),
            ft_imp_diff_cm=round(ft_imp_diff, 2),
            knee_tuck_suspected=bool(ft_imp_diff > 5.0),
            takeoff_vel_m_s=round(v_to, 3),
            net_impulse_ns=round(net_imp, 2),
            pf_n=round(pf_n, 1),
            pf_bw=round(pf_n / bw_n, 3),
            mean_f_n=round(mean_f_n, 1),
            mean_f_bw=round(mean_f_n / bw_n, 3),
            peak_power_w_kg=round(pp_w_kg, 2),
            unweighting_ms=round(unw_ms, 1),
            braking_ms=round(brake_ms, 1),
            propulsive_ms=round(prop_ms, 1),
            ttt_ms=round(ttt_ms, 1),
            rsi_mod=round((h_imp_cm_raw / 100.0) / ttt_s, 4),
            rsi_mod_imp=round((h_imp_cm_raw / 100.0) / ttt_s, 4),
            rsi_mod_ft=round((h_ft_cm_raw / 100.0) / ttt_s, 4),
            rfd_braking={k: _r_or_none(v, 1) for k, v in rfd_br.items()},
            rfd_propulsive={k: _r_or_none(v, 1) for k, v in rfd_pr.items()},
            cmj_depth_cm=round(depth_cm, 2),
            cmj_stiffness_n_m=ecc_range_stiff_val,
            cmj_ecc_range_stiffness_n_m=ecc_range_stiff_val,
            cmj_vald_stiffness_n_m=vald_stiff_val,
            cmj_epf_bw=round(float(np.max(ecc_seg)) / bw_n, 3),
            cmj_p1_ns=round(p1_ns, 4),
            cmj_p2_ns=round(con_total_ns - p1_ns, 4),
            cmj_con_impulse_ns=round(con_total_ns, 4),
            cmj_con_impulse_100ms_ns=round(_imp_sub_t(0.10), 4) if prop_ms + 1e-6 >= 100.0 else None,
            cmj_fv0_n_kg=round(fv0_n / bw_kg, 3),
            cmj_edrfd_n_s_kg=round((fv0_n - float(seg_f[rel_min_v])) / max(1e-4, brake_ms / 1000.0) / bw_kg, 2),
            cmj_ecc_peak_power_w_kg=round(float(np.max(np.abs(ecc_seg * vel[: rel_brake_end + 1]))) / bw_kg, 2),
        )
        metrics["events_s"]["onset_s"] = round(float(t_s[idx_onset]), 4)

        phases_ms.update(
            onset=0.0,
            unweighting_end=round(unw_ms, 1),
            braking_end=round(unw_ms + brake_ms, 1),
            takeoff=round(ttt_ms, 1),
            landing=round(float(t_s[idx_land] - t_s[idx_onset]) * 1000.0, 1),
            unweighting_dur=round(unw_ms, 1),
            braking_dur=round(brake_ms, 1),
            propulsive_dur=round(prop_ms, 1),
            flight_dur=round(flight_ms, 1),
        )

        vel_full = np.zeros(n, dtype=np.float64)
        vel_full[idx_onset : idx_to + 1] = vel
        vel_full[idx_to:idx_land] = v_to - G_ACCEL * (t_s[idx_to:idx_land] - t_s[idx_to])

        qc_status = QC_VALID
        qc_code = "VALID"
        qc_reason = "有效计分试次"
        if tt == "SL_CMJ" and channel_info:
            if _check_sl_touch(idx_onset - int(round(0.20 * fs)), idx_land + int(round(0.50 * fs)), bw_n):
                qc_status = QC_REFERENCE
                qc_code = "SL_OPPOSITE_PLATE_TOUCH"
                qc_reason = "单腿起跳/落地期间另一侧板检测到触碰借力，列为仅参考试次"

        mf = compute_bilateral_mfdxa(fz_l[idx_onset:idx_to], fz_r[idx_onset:idx_to], fs=int(round(fs))) if tt in ("CMJ", "CMJA") else {"available": False}

        return {
            "athlete_id": raw_trial["athlete_id"],
            "athlete_name": raw_trial["athlete_name"],
            "test_date": raw_trial["test_date"],
            "test_time": raw_trial["test_time"],
            "test_type": tt,
            "trial_index": t_idx,
            "tested_leg": tested_leg,
            "channel": channel_info,
            "alignment": al["alignment"],
            "is_prefiltered": raw_trial["is_prefiltered"],
            "filter_applied": filter_applied,
            "qc_status": qc_status,
            "qc_code": qc_code,
            "qc_reason": qc_reason,
            "qc_warnings": qc_warnings,
            "action_cues": action_cues,
            "phases_ms": phases_ms,
            "metrics": metrics,
            "multifractal": mf,
            "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, vel_full, bw_n, anchor_idx=idx_onset),
        }

    # =========================================================================
    # Branch 2: POGO Continuous Jumps (Strip Initiation Jump, <40ms & >1000ms QC)
    # =========================================================================
    if tt in ("POGO", "POGO_FREE"):
        target_hops = int(raw_trial.get("target_rebounds") or 5)
        low_runs = _runs_bool(fz_tot < 20.0, max(2, int(round(0.008 * fs))))
        pseudo_flights: list[dict[str, float]] = []
        pseudo_flight_bounds: list[tuple[float, float]] = []
        true_flights: list[tuple[int, int]] = []
        min_contact = max(4, int(round(0.025 * fs)))

        for a, b in low_runs:
            # Ignore unloaded edges at beginning/end of recording
            if a < min_contact or b > n - min_contact:
                continue
            pre_peak = float(np.max(fz_tot[max(0, a - int(round(0.25 * fs))) : a]))
            post_peak = float(np.max(fz_tot[b : min(n, b + int(round(0.25 * fs)))]))
            if pre_peak < 120.0 or post_peak < 120.0:
                continue
            t_a = float(t_s[a])
            t_b = float(t_s[min(n - 1, b)])
            dur_ms = (t_b - t_a) * 1000.0
            if dur_ms < 40.0:
                pseudo_flights.append({"start_s": round(t_a, 4), "duration_ms": round(dur_ms, 1)})
                pseudo_flight_bounds.append((t_a, t_b))
            else:
                true_flights.append((a, b))

        for pf_item in pseudo_flights:
            qc_warnings.append(f"拦截短于 40 ms 的伪腾空低力段（时长 {pf_item['duration_ms']:.1f} ms）。")

        # Strip initiation jump (`true_flights[0]` is initiation jump from standing into Rebound #1!)
        # Rebound k (1-indexed) = Contact [true_flights[k-1][1], true_flights[k][0]] + Flight true_flights[k]
        raw_rebounds: list[dict[str, Any]] = []
        for k in range(1, len(true_flights)):
            c_start = true_flights[k - 1][1]
            c_end = true_flights[k][0]
            f_start, f_end = true_flights[k]
            gct_s = float(t_s[c_end] - t_s[c_start])
            fl_s = float(t_s[f_end] - t_s[f_start])
            gct_ms = gct_s * 1000.0
            fl_ms = fl_s * 1000.0
            # Check if contact had a pseudo-flight break or standing pause (> 750 ms)
            tc0, tc1 = float(t_s[c_start]), float(t_s[c_end])
            has_pseudo_inside = any(tc0 <= pf_a and pf_b <= tc1 for pf_a, pf_b in pseudo_flight_bounds)
            if gct_ms > 750.0 or gct_ms < 50.0 or has_pseudo_inside:
                break
            h_cm = (G_ACCEL * (fl_s ** 2) / 8.0) * 100.0
            rsi_jh = (h_cm / 100.0) / gct_s
            ft_gct = fl_s / gct_s
            t_c = t_s[c_start : c_end + 1]
            jl = integrate_series(fz_l[c_start : c_end + 1], t_s=t_c, dt=dt)
            jr = integrate_series(fz_r[c_start : c_end + 1], t_s=t_c, dt=dt)
            asym_c = bilateral_asymmetry(jl, jr)
            pf_hop = float(np.max(fz_tot[c_start : c_end + 1]))

            hard_anom = fl_ms > 1000.0 or h_cm > 122.0
            raw_rebounds.append({
                "hop_index": len(raw_rebounds) + 1,
                "gct_ms": round(gct_ms, 2),
                "flight_ms": round(fl_ms, 2),
                "height_cm": round(h_cm, 2),
                "height_cm_raw": h_cm,
                "rsi_jh": round(rsi_jh, 4),
                "rsi_jh_raw": rsi_jh,
                "ft_gct": round(ft_gct, 4),
                "ft_gct_raw": ft_gct,
                "peak_force_n": round(pf_hop, 1),
                "contact_impulse_asymmetry": asym_c,
                "valid_for_scoring": not hard_anom,
                "anomaly_reason": (f"腾空 {fl_ms:.1f} ms (>1000 ms 物理失真上限)" if hard_anom else None),
            })

        # Second pass: intra-trial outlier height check against leave-one-out median of non-hard-anomaly hops
        prelim_valid = [h for h in raw_rebounds if h["valid_for_scoring"]]
        if len(prelim_valid) >= 3:
            for h in prelim_valid:
                others = [o["height_cm_raw"] for o in prelim_valid if o["hop_index"] != h["hop_index"]]
                med_h = float(np.median(others))
                if med_h > 0 and (
                    (h["height_cm_raw"] > 2.0 * med_h and (h["height_cm_raw"] - med_h) > 22.0)
                    or (h["height_cm_raw"] < 0.35 * med_h and (med_h - h["height_cm_raw"]) > 20.0)
                ):
                    h["valid_for_scoring"] = False
                    h["anomaly_reason"] = f"单跳高度 {h['height_cm']:.1f} cm 异常偏离同组均值/中位数 ({med_h:.1f} cm)"

        for h in raw_rebounds:
            if not h["valid_for_scoring"] and h["anomaly_reason"]:
                qc_warnings.append(f"第 {h['hop_index']} 跳已拦截不计入最佳值：{h['anomaly_reason']}。")

        valid_hops = [h for h in raw_rebounds if h["valid_for_scoring"]]
        metrics["pogo_rebounds_all"] = raw_rebounds
        metrics["pogo_valid_count"] = len(valid_hops)
        metrics["pogo_pseudo_flights"] = pseudo_flights

        if not valid_hops:
            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": None,
                "channel": None,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": QC_INVALID,
                "qc_code": "POGO_NO_VALID_REBOUNDS",
                "qc_reason": "剥离启动跳并过滤伪腾空后，未检出有效连续反弹跳。",
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, ref_bw_kg * G_ACCEL if ref_bw_kg else None),
            }

        if tt == "POGO_FREE":
            target_hops = min(10, max(3, len(valid_hops)))
        scored_hops = valid_hops[:target_hops] if len(valid_hops) == target_hops else valid_hops
        best_hop = max(scored_hops, key=lambda x: x["rsi_jh_raw"])
        mean_rsi_jh = float(np.mean([x["rsi_jh_raw"] for x in scored_hops]))
        mean_ft_gct = float(np.mean([x["ft_gct_raw"] for x in scored_hops]))
        mean_gct = float(np.mean([x["gct_ms"] for x in scored_hops]))
        mean_h = float(np.mean([x["height_cm_raw"] for x in scored_hops]))
        tot_jl = sum(
            x["contact_impulse_asymmetry"]["left"]
            for x in scored_hops
            if x["contact_impulse_asymmetry"]["left"] is not None
            and x["contact_impulse_asymmetry"]["right"] is not None
        )
        tot_jr = sum(
            x["contact_impulse_asymmetry"]["right"]
            for x in scored_hops
            if x["contact_impulse_asymmetry"]["left"] is not None
            and x["contact_impulse_asymmetry"]["right"] is not None
        )
        pogo_bil = bilateral_asymmetry(tot_jl, tot_jr) if (tot_jl > 0 and tot_jr > 0) else bilateral_asymmetry(None, None)
        rep_signed_asym = pogo_bil["signed_asym_pct"]

        metrics.update(
            h_ft_cm_raw=mean_h,
            h_ft_cm=round(mean_h, 2),
            gct_ms=round(mean_gct, 2),
            rsi_jh=round(mean_rsi_jh, 4),
            rsi_jh_raw=mean_rsi_jh,
            ft_gct=round(mean_ft_gct, 4),
            ft_gct_raw=mean_ft_gct,
            pogo_best_rsi_jh=round(best_hop["rsi_jh_raw"], 4),
            pogo_best_height_cm=round(max(x["height_cm_raw"] for x in scored_hops), 2),
            pogo_mean_signed_asym_pct=_r_or_none(rep_signed_asym, 2),
        )
        metrics["bilateral"]["contact_total_impulse"] = pogo_bil

        any_anom = any(not h["valid_for_scoring"] for h in raw_rebounds)
        if len(valid_hops) == target_hops and not any_anom and not pseudo_flights:
            qc_status = QC_VALID
            qc_code = "POGO_VALID"
            qc_reason = f"完成 {target_hops} 次有效连续反弹（已剥离启动跳）"
        else:
            qc_status = QC_REFERENCE
            qc_code = "POGO_REFERENCE_COUNT_OR_ANOMALY"
            reasons = []
            if len(valid_hops) < target_hops:
                reasons.append(f"有效反弹 {len(valid_hops)} 次（少于规定 {target_hops} 次）")
            elif len(valid_hops) > target_hops:
                reasons.append(f"有效反弹 {len(valid_hops)} 次（多于规定 {target_hops} 次，未强制截断）")
            if pseudo_flights:
                reasons.append("含短于 40 ms 伪腾空段")
            if any_anom:
                reasons.append("已剔除异常失真腾空跳")
            qc_reason = "；".join(reasons)

        return {
            "athlete_id": raw_trial["athlete_id"],
            "athlete_name": raw_trial["athlete_name"],
            "test_date": raw_trial["test_date"],
            "test_time": raw_trial["test_time"],
            "test_type": tt,
            "trial_index": t_idx,
            "tested_leg": None,
            "channel": None,
            "alignment": al["alignment"],
            "is_prefiltered": raw_trial["is_prefiltered"],
            "filter_applied": filter_applied,
            "qc_status": qc_status,
            "qc_code": qc_code,
            "qc_reason": qc_reason,
            "qc_warnings": qc_warnings,
            "phases_ms": phases_ms,
            "metrics": metrics,
            "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, ref_bw_kg * G_ACCEL if ref_bw_kg else None),
        }

    # =========================================================================
    # Branch 3: DJ Drop Jump (Mass Backfill + Extra Jump / Step-Off Interception)
    # =========================================================================
    if tt == "DJ":
        raw_drop_val = raw_trial.get("drop_cm")
        drop_cm = 30.0 if raw_drop_val is None else float(raw_drop_val)
        if not (math.isfinite(drop_cm) and 0.0 < drop_cm <= 300.0):
            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": None,
                "channel": None,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": QC_INVALID,
                "qc_code": "DJ_INVALID_DROP_HEIGHT",
                "qc_reason": f"落台箱高参数异常 ({raw_drop_val})，未计分",
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, ref_bw_kg * G_ACCEL if ref_bw_kg else None),
            }
        contacts = _runs_bool(fz_tot >= 20.0, max(5, int(round(0.035 * fs))))
        # Drop any pre-drop standing segment if recording started with athlete briefly touching plate at t=0
        if len(contacts) >= 2 and contacts[0][0] == 0 and (contacts[0][1] - contacts[0][0]) > int(round(0.50 * fs)):
            contacts = contacts[1:]

        flights_between: list[tuple[int, int, int, int]] = []
        for (a1, b1), (a2, b2) in zip(contacts, contacts[1:]):
            gap_ms = float(t_s[a2] - t_s[b1]) * 1000.0
            if gap_ms >= 45.0:
                flights_between.append((a1, b1, a2, b2))

        # Check for extra jump OR stepping off plate and returning (>1 rebound flight, or post-landing leave-THEN-return)
        extra_jump_or_return = len(flights_between) > 1
        if len(flights_between) == 1:
            _, _, land2_start, land2_end = flights_between[0]
            # If after second landing there is an unloaded interval >= 80ms FOLLOWED by sustained force >= 40N -> left & returned
            if land2_end < n - int(round(0.08 * fs)):
                tail_after = fz_tot[land2_end:]
                unloaded_after = _runs_bool(tail_after < 20.0, max(5, int(round(0.08 * fs))))
                if unloaded_after:
                    first_unload_end = unloaded_after[0][1]
                    if first_unload_end < tail_after.size and _runs_bool(
                        tail_after[first_unload_end:] >= 40.0, max(3, int(round(0.015 * fs)))
                    ):
                        extra_jump_or_return = True

        if not flights_between or extra_jump_or_return:
            code = "DJ_EXTRA_JUMP_OR_RETURN" if extra_jump_or_return else "DJ_NO_REBOUND"
            reason = (
                "识别到额外完整跳跃或离台后返回，未计分（仅保留原始曲线与阶段时点）"
                if extra_jump_or_return
                else "未识别到完整的落台触地与反跳腾空事件，未计分"
            )
            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": None,
                "channel": None,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": QC_INVALID,
                "qc_code": code,
                "qc_reason": reason,
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, ref_bw_kg * G_ACCEL if ref_bw_kg else None),
            }

        c1_s, c1_e, c2_s, _ = flights_between[0]
        gct_s = float(t_s[c1_e] - t_s[c1_s])
        fl_s = float(t_s[c2_s] - t_s[c1_e])
        gct_ms = gct_s * 1000.0
        fl_ms = fl_s * 1000.0

        if not (80.0 - 1e-6 <= gct_ms <= 680.0 + 1e-6) or not (80.0 - 1e-6 <= fl_ms <= 1000.0 + 1e-6):
            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": None,
                "channel": None,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": QC_INVALID,
                "qc_code": "DJ_TIMING_OUT_OF_RANGE",
                "qc_reason": f"落台反跳触地 ({gct_ms:.0f} ms) 或腾空 ({fl_ms:.0f} ms) 超出有效生理范围，未计分",
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, ref_bw_kg * G_ACCEL if ref_bw_kg else None),
            }

        h_ft_cm_raw = (G_ACCEL * (fl_s ** 2) / 8.0) * 100.0
        rsi_jh = (h_ft_cm_raw / 100.0) / gct_s
        ft_gct = fl_s / gct_s
        t_c1 = t_s[c1_s : c1_e + 1]
        jl = integrate_series(fz_l[c1_s : c1_e + 1], t_s=t_c1, dt=dt)
        jr = integrate_series(fz_r[c1_s : c1_e + 1], t_s=t_c1, dt=dt)
        contact_asym = bilateral_asymmetry(jl, jr)
        contact_pf_n = float(np.max(fz_tot[c1_s : c1_e + 1]))

        metrics.update(
            drop_cm=drop_cm,
            primary_height_method="flight_time",
            gct_ms=round(gct_ms, 2),
            flight_ms=round(fl_ms, 2),
            h_ft_cm_raw=h_ft_cm_raw,
            h_ft_cm=round(h_ft_cm_raw, 2),
            rsi_jh=round(rsi_jh, 4),
            rsi_jh_raw=rsi_jh,
            ft_gct=round(ft_gct, 4),
            ft_gct_raw=ft_gct,
            contact_pf_n=round(contact_pf_n, 1),
        )
        metrics["bilateral"]["contact_total_impulse"] = contact_asym
        metrics["events_s"].update(
            onset_s=round(float(t_s[c1_s]), 4),
            takeoff_s=round(float(t_s[c1_e]), 4),
            landing_s=round(float(t_s[c2_s]), 4),
        )

        # Theoretical box-height impulse estimate (flight-time remains primary for DJ due to step-off drop variance)
        if ref_bw_kg is not None and ref_bw_kg > 0:
            ref_bw_n = ref_bw_kg * G_ACCEL
            seg_c = fz_tot[c1_s : c1_e + 1]
            net_c_imp = integrate_series(seg_c - ref_bw_n, t_s=t_c1, dt=dt)
            v_impact = math.sqrt(2.0 * G_ACCEL * (drop_cm / 100.0))
            acc_c = (seg_c - ref_bw_n) / ref_bw_kg
            vel_c = -v_impact + cumulative_integrate(acc_c, t_s=t_c1, dt=dt)
            disp_c = cumulative_integrate(vel_c, t_s=t_c1, dt=dt)

            v_to = net_c_imp / ref_bw_kg - v_impact
            h_imp_raw = ((v_to ** 2) / (2.0 * G_ACCEL) * 100.0) if v_to > 0 else None
            drop_dev = (
                h_imp_raw is None
                or abs(h_imp_raw - h_ft_cm_raw) > max(8.0, 0.30 * h_ft_cm_raw)
            )
            if drop_dev:
                qc_warnings.append(
                    f"下箱实际下落高度可能偏离标称箱高 {drop_cm:g} cm（理论冲量估算与腾空法差异较大），DJ 跳高与 RSI 已按腾空法为主口径。"
                )
            rel_turn = int(np.argmin(disp_c))
            prop_f = seg_c[rel_turn:] if rel_turn < seg_c.size - 1 else seg_c
            prop_v = np.maximum(0.0, vel_c[rel_turn:] if rel_turn < vel_c.size - 1 else vel_c)
            pf_prop_n = float(np.max(prop_f))
            mean_prop_n = float(np.mean(prop_f))
            pp_w_kg = float(np.max(prop_f * prop_v)) / ref_bw_kg if prop_v.size else None

            metrics.update(
                h_imp_cm_raw=h_imp_raw,
                h_imp_cm=_r_or_none(h_imp_raw, 2),
                drop_height_deviation_suspected=bool(drop_dev),
                takeoff_vel_m_s=_r_or_none(v_to if v_to > 0 else None, 3),
                net_impulse_ns=round(net_c_imp, 2),
                pf_n=round(pf_prop_n, 1),
                pf_bw=round(pf_prop_n / ref_bw_n, 3),
                mean_f_n=round(mean_prop_n, 1),
                mean_f_bw=round(mean_prop_n / ref_bw_n, 3),
                peak_power_w_kg=_r_or_none(pp_w_kg, 2),
            )
            turn_ms = float(t_c1[rel_turn] - t_c1[0]) * 1000.0
            phases_ms.update(
                onset=0.0,
                unweighting_end=0.0,
                braking_end=round(turn_ms, 1),
                takeoff=round(gct_ms, 1),
                landing=round(float(t_s[c2_s] - t_s[c1_s]) * 1000.0, 1),
                braking_dur=round(turn_ms, 1),
                propulsive_dur=round(max(0.0, gct_ms - turn_ms), 1),
                flight_dur=round(fl_ms, 1),
            )
        else:
            qc_warnings.append("当日缺少静站试次且未手动传入参考体重，落台反跳冲量法跳高与相对功率保持为空。")
            phases_ms.update(
                onset=0.0,
                takeoff=round(gct_ms, 1),
                landing=round(float(t_s[c2_s] - t_s[c1_s]) * 1000.0, 1),
                flight_dur=round(fl_ms, 1),
            )

        return {
            "athlete_id": raw_trial["athlete_id"],
            "athlete_name": raw_trial["athlete_name"],
            "test_date": raw_trial["test_date"],
            "test_time": raw_trial["test_time"],
            "test_type": tt,
            "trial_index": t_idx,
            "tested_leg": None,
            "channel": None,
            "alignment": al["alignment"],
            "is_prefiltered": raw_trial["is_prefiltered"],
            "filter_applied": filter_applied,
            "qc_status": QC_VALID,
            "qc_code": "DJ_VALID",
            "qc_reason": "有效落台反跳计分试次",
            "qc_warnings": qc_warnings,
            "phases_ms": phases_ms,
            "metrics": metrics,
            "series": _build_downsampled_series(
                t_s, fz_tot, fz_l, fz_r, None, ref_bw_kg * G_ACCEL if ref_bw_kg else None, anchor_idx=c1_s
            ),
        }

    # =========================================================================
    # Branch 4: TTS Single-Leg Landing Stability (BW_ref ±5% for 1.00s + Re-leave Gate)
    # =========================================================================
    if tt == "TTS":
        metrics["drop_cm"] = raw_trial.get("drop_cm") or 30.0
        active_plate = (channel_info or {}).get("active_plate", "both")
        f_active = fz_l if active_plate == "left" else (fz_r if active_plate == "right" else fz_tot)

        contacts = _runs_bool(f_active >= 20.0, max(5, int(round(0.025 * fs))))
        # Skip initial standing if athlete started on plate before jumping/dropping
        if len(contacts) >= 2 and contacts[0][0] == 0:
            idx_touch = contacts[1][0]
        elif contacts:
            idx_touch = contacts[0][0]
        else:
            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": tested_leg,
                "channel": channel_info,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": QC_INVALID,
                "qc_code": "TTS_NO_TOUCHDOWN",
                "qc_reason": "未识别到有效的单腿落地触地事件",
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, ref_bw_kg * G_ACCEL if ref_bw_kg else None),
            }

        # Fallback terminal steady mass ONLY if no session/override mass exists
        eff_bw_kg = ref_bw_kg
        if eff_bw_kg is None:
            win_tail = int(round(1.20 * fs))
            if n - idx_touch > win_tail + int(round(0.4 * fs)):
                tail_seg = f_active[-win_tail:]
                t_med = float(np.median(tail_seg))
                if 200.0 <= t_med <= 1900.0 and float(np.std(tail_seg)) <= 12.0:
                    eff_bw_kg = t_med / G_ACCEL
                    metrics["bw_kg"] = round(eff_bw_kg, 3)
                    metrics["bw_n"] = round(t_med, 2)
                    metrics["mass_source"] = "tts_terminal_steady_fallback"

        obs = f_active[idx_touch:]
        obs_dur_s = float(t_s[-1] - t_s[idx_touch]) if idx_touch < t_s.size else obs.size * dt
        w_200 = min(obs.size, max(1, int(round(0.200 * fs))))
        land_pf_n = float(np.max(obs[:w_200]))
        metrics["landing_pf_n"] = round(land_pf_n, 1)
        metrics["tts_observation_s"] = round(obs_dur_s, 2)
        metrics["events_s"]["landing_s"] = round(float(t_s[idx_touch]), 4)

        if eff_bw_kg is None or eff_bw_kg <= 0:
            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": tested_leg,
                "channel": channel_info,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": QC_INVALID,
                "qc_code": "TTS_MISSING_REF_MASS",
                "qc_reason": "缺少当日静站参考体重且无法标定判稳区间，未取得稳定时间",
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, None, anchor_idx=idx_touch),
            }

        ref_bw_n = eff_bw_kg * G_ACCEL
        metrics["landing_pf_bw"] = round(land_pf_n / ref_bw_n, 3)

        lo_band = 0.95 * ref_bw_n
        hi_band = 1.05 * ref_bw_n
        obs_t_s = t_s[idx_touch:]
        rel_stable_start, tts_s_val, win_hold = compute_tts_stability(
            obs, ref_bw_n, fs, hold_s=0.50, t_s=obs_t_s
        )

        # Check if test foot left the plate (<20N for >=15ms) BEFORE stabilization was achieved
        check_end = (rel_stable_start + win_hold) if rel_stable_start is not None else obs.size
        leave_runs = _runs_bool(obs[:check_end] < 20.0, max(3, int(round(0.015 * fs))))
        if leave_runs:
            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": tested_leg,
                "channel": channel_info,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": QC_INVALID,
                "qc_code": "TTS_RELEFT_PLATE",
                "qc_reason": "判稳前再次离板，未取得稳定时间",
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, ref_bw_n, anchor_idx=idx_touch),
            }

        if rel_stable_start is None or tts_s_val is None:
            return {
                "athlete_id": raw_trial["athlete_id"],
                "athlete_name": raw_trial["athlete_name"],
                "test_date": raw_trial["test_date"],
                "test_time": raw_trial["test_time"],
                "test_type": tt,
                "trial_index": t_idx,
                "tested_leg": tested_leg,
                "channel": channel_info,
                "alignment": al["alignment"],
                "is_prefiltered": raw_trial["is_prefiltered"],
                "filter_applied": filter_applied,
                "qc_status": QC_INVALID,
                "qc_code": "TTS_UNSTABLE_WINDOW",
                "qc_reason": "未取得稳定时间（观察期内未连续 0.50 s 保持在参考体重 ±5% 区间）",
                "qc_warnings": qc_warnings,
                "phases_ms": phases_ms,
                "metrics": metrics,
                "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, ref_bw_n, anchor_idx=idx_touch),
            }

        tts_s = tts_s_val
        tts_ms = tts_s * 1000.0
        confirm_idx = min(n - 1, idx_touch + rel_stable_start + max(0, win_hold - 1))
        metrics["tts_s"] = round(tts_s, 3)
        metrics["tts_ms"] = round(tts_ms, 1)
        metrics["tts_stable_start_s"] = round(float(t_s[idx_touch + rel_stable_start]), 4)
        metrics["tts_stable_confirm_s"] = round(float(t_s[confirm_idx]), 4)
        phases_ms.update(landing=0.0)

        qc_status = QC_VALID
        qc_code = "TTS_VALID"
        qc_reason = f"连续 0.50 s 保持于参考体重 ±5% ({lo_band:.0f}–{hi_band:.0f} N)，稳定时间 {tts_s:.3f} s"
        if channel_info:
            if _check_sl_touch(idx_touch, confirm_idx, ref_bw_n):
                qc_status = QC_REFERENCE
                qc_code = "TTS_OPPOSITE_TOUCH_REF"
                qc_reason = "落地判稳期间另一侧板检测到受力，稳定时间列为仅参考"

        return {
            "athlete_id": raw_trial["athlete_id"],
            "athlete_name": raw_trial["athlete_name"],
            "test_date": raw_trial["test_date"],
            "test_time": raw_trial["test_time"],
            "test_type": tt,
            "trial_index": t_idx,
            "tested_leg": tested_leg,
            "channel": channel_info,
            "alignment": al["alignment"],
            "is_prefiltered": raw_trial["is_prefiltered"],
            "filter_applied": filter_applied,
            "qc_status": qc_status,
            "qc_code": qc_code,
            "qc_reason": qc_reason,
            "qc_warnings": qc_warnings,
            "phases_ms": phases_ms,
            "metrics": metrics,
            "series": _build_downsampled_series(t_s, fz_tot, fz_l, fz_r, None, ref_bw_n, anchor_idx=idx_touch),
        }

    raise ValueError(f"不支持的测试类型: {tt}")


def isometric_channels(kind, left, right, fs, bw_kg, leg=None):
    """The direct JSON endpoint uses the same trial QC as a dual-plate CSV."""
    if not (left.ndim == right.ndim == 1 and left.size == right.size and left.size > 0
            and np.isfinite(left).all() and np.isfinite(right).all()):
        raise ValueError("左右力序列应为等长、非空的有限数字数组。")
    if not bw_kg or not 20 <= bw_kg <= 180:
        raise ValueError("等长波形需要实测体重 bw_kg（20–180 kg）。")
    trial = _analyze_single_trial(
        dict(athlete_id="", athlete_name="", test_date="", test_time="", test_type=kind, trial_index=1,
             is_prefiltered=True, leg_label=parse_leg_label(leg),
             aligned=dict(t_s=np.arange(left.size) / fs, fs=fs, fz_left=left, fz_right=right, alignment={})),
        ref_bw_kg=bw_kg, mass_source="manual_override", mass_drift_warning=None, allow_light_smooth=False,
        sj_min_quiet_s=0.8)
    if trial["qc_status"] != QC_VALID:
        raise ValueError(trial["qc_reason"])
    return trial


ISO_FIELDS = (
    ("IMTP", "imtp_pf_n", None), ("SL_IMTP", "sl_imtp_l_n", "L"),
    ("SL_IMTP", "sl_imtp_r_n", "R"), ("HIP_ISO", "hip_ext_iso_n", None),
    ("ANKLE_ISO", "ankle_ext_iso_n", None), ("ASH_I", "prone_press_peak_n", None),
)


def iso_peaks(trials):
    payload = {}
    for kind, name, side in ISO_FIELDS:
        candidates = [t["metrics"] for t in trials if t["test_type"] == kind and t["qc_status"] == QC_VALID
                      and (not side or side == t.get("tested_leg"))]
        if candidates:
            winner = max(candidates, key=lambda m: m["pf_n"])
            payload[name] = winner["pf_n"]
            if kind == "HIP_ISO":
                payload["hip_system_weight_n"] = winner["support_n"]
            if kind == "IMTP":
                for extra_k in (
                    "imtp_start_n", "imtp_f100_n", "imtp_f150_n", "imtp_f200_n", "imtp_f250_n",
                    "imtp_rfd_100", "imtp_rfd_150", "imtp_rfd_200", "imtp_rfd_250",
                ):
                    if winner.get(extra_k) is not None:
                        payload[extra_k] = winner[extra_k]
    return payload


def _aggregate_athlete_day(
    athlete_id: str,
    athlete_name: str,
    test_date: str,
    trials: list[dict[str, Any]],
    ref_bw_kg: float | None,
    mass_qc: dict[str, Any],
    fallback_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Aggregate all QC-tagged trials of one athlete on one date into:
      1. `summary_metrics`: full-precision dual-caliber jump heights, EUR & FT-fallback EUR,
         arm-swing gain, 3-item CMJ/CMJA bilateral asymmetry, LSI, DJ, Pogo, TTS, and QC ledger.
      2. `workbench_payload`: canonical dict ready for `WorkbenchService` / `run_full_diagnosis` / `coach_brief`.
      3. `primary_waveform`: Channel-B compatible waveform object for frontend curves & phase bands.
    Strictly preserves `None` (`null`) for any missing/unscored metric — zero 0-imputation!
    """
    meta_sources = [*trials, *( [fallback_meta] if fallback_meta else [] )]
    resolved_sex = next((m.get("sex") for m in meta_sources if m and m.get("sex")), None)
    resolved_team = next((m.get("team") for m in meta_sources if m and m.get("team")), "")
    resolved_sport = next(
        (m.get("sport_position") for m in meta_sources if m and m.get("sport_position") and m.get("sport_position") != "general"),
        next((m.get("sport_position") for m in meta_sources if m and m.get("sport_position")), "general"),
    )
    by_type: dict[str, list[dict[str, Any]]] = {k: [] for k in CANONICAL_TEST_TYPES}
    for tr in trials:
        if tr["test_type"] in by_type:
            by_type[tr["test_type"]].append(tr)

    # 1. SJ Aggregation & Pre-Dip Degradation Logic
    sj_all = by_type["SJ"]
    sj_valid = [t for t in sj_all if t["qc_status"] == QC_VALID and t["metrics"].get("h_imp_cm_raw") is not None]
    sj_ref = [t for t in sj_all if t["qc_status"] == QC_REFERENCE and t["metrics"].get("h_imp_cm_raw") is not None]
    best_sj = max(sj_valid, key=lambda t: t["metrics"]["h_imp_cm_raw"]) if sj_valid else None
    best_sj_ref = max(sj_ref, key=lambda t: t["metrics"]["h_imp_cm_raw"]) if sj_ref else None
    sj_ft_candidates = [t for t in sj_all if t["metrics"].get("h_ft_cm_raw") is not None]
    best_sj_ft = max(sj_ft_candidates, key=lambda t: t["metrics"]["h_ft_cm_raw"]) if sj_ft_candidates else None

    if best_sj is not None:
        sj_qc_status = "valid"
    elif sj_all:
        codes = {t.get("qc_code") for t in sj_all}
        if "SJ_OBVIOUS_PRE_DIP" in codes or "SJ_MINOR_PRE_DIP_REF" in codes:
            sj_qc_status = "all_pre_dip"
        elif "SJ_INSUFFICIENT_QUIET" in codes:
            sj_qc_status = "insufficient_quiet"
        else:
            sj_qc_status = "unscored"
    else:
        sj_qc_status = "unmeasured"

    # 2. CMJ & CMJA Aggregation (Impulse-Momentum primary)
    cmj_all = by_type["CMJ"]
    cmj_valid = [t for t in cmj_all if t["qc_status"] == QC_VALID and t["metrics"].get("h_imp_cm_raw") is not None]
    best_cmj = max(cmj_valid, key=lambda t: t["metrics"]["h_imp_cm_raw"]) if cmj_valid else None
    cmj_ft_candidates = [t for t in cmj_all if t["metrics"].get("h_ft_cm_raw") is not None]
    best_cmj_ft = max(cmj_ft_candidates, key=lambda t: t["metrics"]["h_ft_cm_raw"]) if cmj_ft_candidates else None

    cmja_all = by_type["CMJA"]
    cmja_valid = [t for t in cmja_all if t["qc_status"] == QC_VALID and t["metrics"].get("h_imp_cm_raw") is not None]
    best_cmja = max(cmja_valid, key=lambda t: t["metrics"]["h_imp_cm_raw"]) if cmja_valid else None

    # 3. EUR (Full Pre-Rounding Precision) & Flight-Time Fallback Reference EUR
    eur_raw: float | None = None
    eur_ft_ref_raw: float | None = None
    if best_cmj is not None and best_sj is not None and best_sj["metrics"]["h_imp_cm_raw"] > 0:
        eur_raw = best_cmj["metrics"]["h_imp_cm_raw"] / best_sj["metrics"]["h_imp_cm_raw"]
    elif best_cmj_ft is not None and best_sj_ft is not None and best_sj_ft["metrics"]["h_ft_cm_raw"] > 0:
        # Fallback flight-time reference EUR when standard impulse SJ is unavailable (e.g., all pre-dip)
        eur_ft_ref_raw = best_cmj_ft["metrics"]["h_ft_cm_raw"] / best_sj_ft["metrics"]["h_ft_cm_raw"]

    # 4. Arm-Swing Gain (Full Pre-Rounding Precision)
    arm_gain_cm_raw: float | None = None
    arm_gain_pct_raw: float | None = None
    if best_cmja is not None and best_cmj is not None and best_cmj["metrics"]["h_imp_cm_raw"] > 0:
        c_a = best_cmja["metrics"]["h_imp_cm_raw"]
        c_0 = best_cmj["metrics"]["h_imp_cm_raw"]
        arm_gain_cm_raw = c_a - c_0
        arm_gain_pct_raw = ((c_a - c_0) / c_0) * 100.0

    # 5. Single-Leg CMJ Aggregation (Active-Plate Agnostic, Bound by Leg Label)
    sl_all = by_type["SL_CMJ"]
    sl_l_valid = [t for t in sl_all if t["qc_status"] == QC_VALID and t.get("tested_leg") == "L" and t["metrics"].get("h_imp_cm_raw") is not None]
    sl_r_valid = [t for t in sl_all if t["qc_status"] == QC_VALID and t.get("tested_leg") == "R" and t["metrics"].get("h_imp_cm_raw") is not None]
    best_sl_l = max(sl_l_valid, key=lambda t: t["metrics"]["h_imp_cm_raw"]) if sl_l_valid else None
    best_sl_r = max(sl_r_valid, key=lambda t: t["metrics"]["h_imp_cm_raw"]) if sl_r_valid else None

    sl_lsi_min_max_pct: float | None = None
    sl_lsi_r_over_l_pct: float | None = None
    sl_bilateral_asym: dict[str, float | None] = bilateral_asymmetry(None, None)
    if best_sl_l is not None and best_sl_r is not None:
        hl = best_sl_l["metrics"]["h_imp_cm_raw"]
        hr = best_sl_r["metrics"]["h_imp_cm_raw"]
        if max(hl, hr) > 0 and hl > 0:
            sl_lsi_min_max_pct = (min(hl, hr) / max(hl, hr)) * 100.0
            sl_lsi_r_over_l_pct = (hr / hl) * 100.0
            sl_bilateral_asym = bilateral_asymmetry(hl, hr)

    # 6. DJ Aggregation (Best Valid Height-RSI)
    dj_all = by_type["DJ"]
    dj_valid = [t for t in dj_all if t["qc_status"] == QC_VALID and t["metrics"].get("rsi_jh_raw") is not None]
    best_dj = max(dj_valid, key=lambda t: t["metrics"]["rsi_jh_raw"]) if dj_valid else None

    # 7. POGO Aggregation (Valid or Clean-Hop Reference)
    pogo_all = by_type["POGO"]
    pogo_valid = [t for t in pogo_all if t["qc_status"] == QC_VALID]
    pogo_ref = [t for t in pogo_all if t["qc_status"] == QC_REFERENCE and (t["metrics"].get("pogo_valid_count") or 0) >= 3]
    best_pogo = (
        max(pogo_valid, key=lambda t: t["metrics"].get("rsi_jh_raw") or t["metrics"].get("rsi_jh") or 0.0)
        if pogo_valid
        else (max(pogo_ref, key=lambda t: t["metrics"].get("rsi_jh_raw") or t["metrics"].get("rsi_jh") or 0.0) if pogo_ref else None)
    )

    # 8. TTS Single-Leg Landing Stability Aggregation
    tts_all = [t for t in by_type["TTS"] if t["metrics"].get("drop_cm", 30) == 30]
    tts_l_valid = [t for t in tts_all if t["qc_status"] == QC_VALID and t.get("tested_leg") == "L" and t["metrics"].get("tts_s") is not None]
    tts_r_valid = [t for t in tts_all if t["qc_status"] == QC_VALID and t.get("tested_leg") == "R" and t["metrics"].get("tts_s") is not None]
    tts_any_valid = [t for t in tts_all if t["qc_status"] == QC_VALID and t["metrics"].get("tts_s") is not None]

    tts_l_med_s = float(np.median([t["metrics"]["tts_s"] for t in tts_l_valid])) if tts_l_valid else None
    tts_r_med_s = float(np.median([t["metrics"]["tts_s"] for t in tts_r_valid])) if tts_r_valid else None
    tts_l_min_s = min((t["metrics"]["tts_s"] for t in tts_l_valid), default=None)
    tts_r_min_s = min((t["metrics"]["tts_s"] for t in tts_r_valid), default=None)

    if tts_any_valid:
        tts_qc_status = "valid"
    elif tts_all:
        tts_codes = {t.get("qc_code") for t in tts_all}
        tts_qc_status = "releft_plate" if "TTS_RELEFT_PLATE" in tts_codes else "unscored"
    else:
        tts_qc_status = "unmeasured"

    # Representative body mass for workbench payload
    eff_bw_kg = (
        ref_bw_kg
        or (best_cmj["metrics"]["bw_kg"] if best_cmj else None)
        or (best_sj["metrics"]["bw_kg"] if best_sj else None)
        or (best_cmja["metrics"]["bw_kg"] if best_cmja else None)
    )

    # Primary CMJ trial to map into workbench (prefer akimbo CMJ; fall back to CMJA with protocol='arms' only if CMJ absent)
    primary_cmj = best_cmj if best_cmj is not None else best_cmja
    cmj_protocol = "akimbo" if best_cmj is not None else ("arms" if best_cmja is not None else "akimbo")

    payload: dict[str, Any] = {
        "vendor": "dual_plate_partner",
        "athlete_id": athlete_id,
        "athlete_name": athlete_name,
        "test_date": test_date,
        "sport_position": resolved_sport or "general",
        "team": resolved_team or "",
        **({"sex": resolved_sex} if resolved_sex else {}),
        "bw_kg": round(eff_bw_kg, 2) if eff_bw_kg is not None else None,
        "cmj_protocol": cmj_protocol,
        "cmj_height_method": "impulse" if primary_cmj is not None else "unspecified",
        "sj_height_method": "impulse" if best_sj is not None else "unspecified",
        "sj_qc_status": sj_qc_status,
        "tts_qc_status": tts_qc_status,
    }

    if primary_cmj is not None:
        m_c = primary_cmj["metrics"]
        bil_c = m_c["bilateral"]
        payload.update(
            cmj_h_m=m_c["h_imp_cm_raw"] / 100.0,
            cmj_h_cm=round(m_c["h_imp_cm_raw"], 2),
            cmj_h_imp_cm=round(m_c["h_imp_cm_raw"], 4),
            cmj_h_ft_cm=round(m_c["h_ft_cm_raw"], 4) if m_c.get("h_ft_cm_raw") is not None else None,
            cmj_ttt_ms=m_c["ttt_ms"],
            reported_rsi_mod=m_c["rsi_mod"],
            cmj_pf_n=m_c["pf_n"],
            cmj_pf_l_n=m_c.get("cmj_pf_l_n"),
            cmj_pf_r_n=m_c.get("cmj_pf_r_n"),
            cmj_pf_bw=m_c["pf_bw"],
            cmj_peak_power_w_kg=m_c["peak_power_w_kg"],
            cmj_con_impulse_ns=m_c.get("cmj_con_impulse_ns"),
            cmj_con_impulse_100ms_ns=m_c.get("cmj_con_impulse_100ms_ns"),
            cmj_p1_ns=m_c.get("cmj_p1_ns"),
            cmj_p2_ns=m_c.get("cmj_p2_ns"),
            cmj_epf_bw=m_c.get("cmj_epf_bw"),
            cmj_depth_cm=m_c.get("cmj_depth_cm"),
            cmj_stiffness_n_m=m_c.get("cmj_stiffness_n_m"),
            cmj_ecc_range_stiffness_n_m=m_c.get("cmj_ecc_range_stiffness_n_m"),
            cmj_vald_stiffness_n_m=m_c.get("cmj_vald_stiffness_n_m"),
            cmj_edrfd_n_s_kg=m_c.get("cmj_edrfd_n_s_kg"),
            cmj_ecc_peak_power_w_kg=m_c.get("cmj_ecc_peak_power_w_kg"),
            cmj_landing_peak_n_kg=(
                round(m_c["landing_pf_n"] / m_c["bw_kg"], 2)
                if m_c.get("landing_pf_n") is not None and m_c.get("bw_kg")
                else None
            ),
            cmj_asym_ecc=_r_or_none(bil_c["braking_impulse"]["signed_asym_pct"], 4),
            cmj_asym_power=_r_or_none(bil_c["propulsive_peak_power"]["signed_asym_pct"], 4),
            cmj_asym_con=_r_or_none(bil_c["concentric_impulse"]["signed_asym_pct"], 4),
            cmj_con_rfd_100_n_s=(
                round(m_c["rfd_propulsive"]["rfd_0_100_n_s"], 1)
                if (m_c.get("rfd_propulsive", {}).get("rfd_0_100_n_s") or 0) > 0
                else None
            ),
            cmj_ecc_rfd_100_n_s=(
                round(m_c["rfd_braking"]["rfd_0_100_n_s"], 1)
                if (m_c.get("rfd_braking", {}).get("rfd_0_100_n_s") or 0) > 0
                else None
            ),
        )

    if best_cmja is not None:
        payload["cmja_h_cm"] = round(best_cmja["metrics"]["h_imp_cm_raw"], 2)
    if arm_gain_cm_raw is not None and arm_gain_pct_raw is not None:
        payload["arm_swing_gain_cm"] = round(arm_gain_cm_raw, 2)
        payload["arm_swing_gain_pct"] = round(arm_gain_pct_raw, 2)

    if best_sj is not None:
        m_s = best_sj["metrics"]
        rfd_150 = m_s["rfd_propulsive"].get("rfd_0_150_n_s")
        rfd_100 = m_s["rfd_propulsive"].get("rfd_0_100_n_s")
        payload.update(
            sj_h_m=m_s["h_imp_cm_raw"] / 100.0,
            sj_h_cm=round(m_s["h_imp_cm_raw"], 2),
            sj_pf_n=m_s["pf_n"],
            sj_rfd=rfd_150 if rfd_150 is not None else rfd_100,
            sj_pre_dip_pct=min(4.5, m_s.get("sj_pre_dip_pct_bw") or 0.0),
        )
    else:
        if best_sj_ref is not None:
            payload["sj_ref_h_cm"] = round(best_sj_ref["metrics"]["h_imp_cm_raw"], 2)
        if eur_ft_ref_raw is not None:
            payload["eur_ft_ref"] = round(eur_ft_ref_raw, 3)

    if best_sl_l is not None:
        payload["sl_cmj_l_h_cm"] = round(best_sl_l["metrics"]["h_imp_cm_raw"], 2)
    if best_sl_r is not None:
        payload["sl_cmj_r_h_cm"] = round(best_sl_r["metrics"]["h_imp_cm_raw"], 2)
    if sl_lsi_min_max_pct is not None:
        payload["sl_cmj_lsi_pct"] = round(sl_lsi_min_max_pct, 2)

    for height in (30, 45):
        candidates = [t["metrics"] for t in dj_valid if t["metrics"].get("drop_cm") == height]
        if not candidates:
            continue
        m_d = max(candidates, key=lambda m: m["rsi_jh_raw"])
        prefix = f"dj{height}"
        payload[f"{prefix}_ct_ms"] = m_d["gct_ms"]
        payload[f"{prefix}_ft_ms"] = m_d["flight_ms"]
        payload[f"{prefix}_rsi_ft"] = round(m_d["ft_gct_raw"], 4)
        payload[f"{prefix}_rsi_jh"] = round(m_d["rsi_jh_raw"], 4)
        if height == 30:
            payload["dj30_asym_pct"] = _r_or_none(m_d["bilateral"]["contact_total_impulse"]["signed_asym_pct"], 4)

    if best_pogo is not None and best_pogo["qc_status"] == QC_VALID:
        m_p = best_pogo["metrics"]
        payload["straight10_rsi_ft"] = m_p["ft_gct"]
        payload["hop10_asym_pct"] = m_p.get("pogo_mean_signed_asym_pct")
    elif best_pogo is not None and best_pogo["metrics"].get("pogo_mean_signed_asym_pct") is not None:
        payload["hop10_asym_pct"] = best_pogo["metrics"]["pogo_mean_signed_asym_pct"]

    if tts_any_valid:
        side_medians = [v for v in (tts_l_med_s, tts_r_med_s) if v is not None]
        rep_tts_s = max(side_medians) if side_medians else float(np.median([t["metrics"]["tts_s"] for t in tts_any_valid]))
        payload["tts_30_ms"] = round(rep_tts_s * 1000.0, 1)
        payload["tts_stable_end"] = True
        pfs = [t["metrics"]["landing_pf_bw"] for t in tts_any_valid if t["metrics"].get("landing_pf_bw") is not None]
        if pfs:
            payload["land_pf_bw"] = round(max(pfs), 2)
        if len(tts_l_valid) >= 1 and len(tts_r_valid) >= 1:
            l_pfs = [t["metrics"]["landing_pf_n"] for t in tts_l_valid if t["metrics"].get("landing_pf_n") is not None]
            r_pfs = [t["metrics"]["landing_pf_n"] for t in tts_r_valid if t["metrics"].get("landing_pf_n") is not None]
            if l_pfs and r_pfs:
                l_pf_med = float(np.median(l_pfs))
                r_pf_med = float(np.median(r_pfs))
                payload["tts_asym"] = _r_or_none(bilateral_asymmetry(l_pf_med, r_pf_med)["signed_asym_pct"], 2)
    if tts_l_med_s is not None:
        payload["tts_l_ms"] = round(tts_l_med_s * 1000.0, 1)
    if tts_r_med_s is not None:
        payload["tts_r_ms"] = round(tts_r_med_s * 1000.0, 1)

    payload.update(iso_peaks(trials))
    # Separate legs and protocols even when both were tested on the same plate.
    for kind, leg, key, field in (
        ("SL_SJ", "L", "sl_sj_l_h_cm", "h_imp_cm_raw"), ("SL_SJ", "R", "sl_sj_r_h_cm", "h_imp_cm_raw"),
        ("SJA", None, "sja_h_cm", "h_imp_cm_raw"), ("ASH_I", "L", "ash_i_l_n", "pf_n"),
        ("ASH_I", "R", "ash_i_r_n", "pf_n"), ("POGO_FREE", None, "pogo_free_rsr", "ft_gct"),
    ):
        values = [t["metrics"][field] for t in by_type[kind] if t["qc_status"] == QC_VALID
                  and (not leg or t.get("tested_leg") == leg) and t["metrics"].get(field) is not None]
        if values:
            payload[key] = max(values)

    # Remove None values from workbench_payload so optional unmeasured fields remain genuinely absent/null
    clean_payload = {k: v for k, v in payload.items() if v is not None}

    # Build Channel-B compatible primary waveform for workbench curves & phase highlights
    rep_wf_trial = (
        primary_cmj
        or best_sj
        or best_dj
        or best_sl_l
        or best_sl_r
        or next((t for t in trials if t.get("series") is not None), None)
    )
    primary_waveform = None
    if rep_wf_trial is not None and rep_wf_trial.get("series") is not None:
        rm = rep_wf_trial["metrics"]
        rb = rm["bilateral"]
        primary_waveform = {
            "fs": int(round(1000.0 if not rep_wf_trial.get("alignment") else (
                (rep_wf_trial["alignment"]["aligned_samples"] - 1)
                / max(1e-6, rep_wf_trial["alignment"]["duration_s"])
            ))),
            "source_test_type": rep_wf_trial["test_type"],
            "source_trial_index": rep_wf_trial["trial_index"],
            "is_prefiltered": rep_wf_trial["is_prefiltered"],
            "alignment": rep_wf_trial.get("alignment"),
            "calibration": {
                "bw_kg": _r_or_none(rm.get("bw_kg") or eff_bw_kg, 2),
                "bw_n": _r_or_none(rm.get("bw_n") or (eff_bw_kg * G_ACCEL if eff_bw_kg else None), 1),
                "sigma_quiet_n": 1.5,
                "onset_threshold_n": 15.0,
                "zero_offset_n": rm.get("zero_offset_n", 0.0),
                "zero_offset_l_n": rm.get("zero_offset_l_n", 0.0),
                "zero_offset_r_n": rm.get("zero_offset_r_n", 0.0),
                "standing_left_pct": _r_or_none((rm.get("quiet_standing_balance") or {}).get("left_pct"), 1),
                "standing_right_pct": _r_or_none((rm.get("quiet_standing_balance") or {}).get("right_pct"), 1),
            },
            "action_cues": rep_wf_trial.get("action_cues", []),
            "phases_ms": rep_wf_trial["phases_ms"],
            "extracted_metrics": {
                "cmj_h_cm": rm.get("h_imp_cm"),
                "cmj_h_imp_cm": rm.get("h_imp_cm"),
                "cmj_h_ft_cm": rm.get("h_ft_cm"),
                "cmj_pf_n": rm.get("pf_n"),
                "cmj_pf_bw": rm.get("pf_bw"),
                "cmj_ttt_ms": rm.get("ttt_ms"),
                "cmj_p1_ns": rm.get("cmj_p1_ns"),
                "cmj_p2_ns": rm.get("cmj_p2_ns"),
                "cmj_con_impulse_ns": rm.get("cmj_con_impulse_ns"),
                "cmj_con_impulse_100ms_ns": rm.get("cmj_con_impulse_100ms_ns"),
                "cmj_epf_bw": rm.get("cmj_epf_bw"),
                "cmj_peak_power_w_kg": rm.get("peak_power_w_kg"),
                "cmj_ecc_peak_power_w_kg": rm.get("cmj_ecc_peak_power_w_kg"),
                "cmj_rsi_mod": rm.get("rsi_mod"),
                "cmj_rsi_mod_imp": rm.get("rsi_mod_imp"),
                "cmj_rsi_mod_ft": rm.get("rsi_mod_ft"),
                "cmj_depth_cm": rm.get("cmj_depth_cm"),
                "cmj_stiffness_n_m": rm.get("cmj_stiffness_n_m"),
                "cmj_ecc_range_stiffness_n_m": rm.get("cmj_ecc_range_stiffness_n_m"),
                "cmj_vald_stiffness_n_m": rm.get("cmj_vald_stiffness_n_m"),
                "cmj_asym_ecc_pct": _r_or_none(rb["braking_impulse"]["signed_asym_pct"], 2),
                "cmj_asym_power_pct": _r_or_none(rb["propulsive_peak_power"]["signed_asym_pct"], 2),
                "cmj_asym_con_pct": _r_or_none(rb["concentric_impulse"]["signed_asym_pct"], 2),
                "land_asym_pct": None,
                "land_pf_bw": rm.get("landing_pf_bw"),
                "tts_30_ms": clean_payload.get("tts_30_ms"),
                "tts_stable_end": bool(tts_any_valid) if tts_all else True,
                "braking_impulse_ns": None,
                "propulsive_impulse_ns": rm.get("cmj_con_impulse_ns"),
            },
            "dirty_data_checks": {
                "sj_pre_dip_pct_bw": best_sj["metrics"].get("sj_pre_dip_pct_bw") if best_sj else None,
                "sj_cheat_flag": False,
                "sj_qc_status": sj_qc_status,
                "tts_stable_end": bool(tts_any_valid) if tts_all else True,
            },
            "multifractal": rep_wf_trial.get("multifractal") or {"available": False},
            "series": rep_wf_trial["series"],
        }

    summary = {
        "athlete_id": athlete_id,
        "athlete_name": athlete_name,
        "test_date": test_date,
        "reference_bw_kg": _r_or_none(eff_bw_kg, 3),
        "isometric_only": bool(trials) and all(t["test_type"] in ISO_TYPES for t in trials),
        "mass_qc": mass_qc,
        "trial_counts": {
            "total": len(trials),
            "valid": sum(1 for t in trials if t["qc_status"] == QC_VALID),
            "reference_only": sum(1 for t in trials if t["qc_status"] == QC_REFERENCE),
            "invalid_for_scoring": sum(1 for t in trials if t["qc_status"] == QC_INVALID),
        },
        "best_jumps": {
            "sj_imp_cm": _r_or_none(best_sj["metrics"]["h_imp_cm_raw"], 2) if best_sj else None,
            "sj_ft_cm": _r_or_none(best_sj["metrics"]["h_ft_cm_raw"], 2) if best_sj else (
                _r_or_none(best_sj_ft["metrics"]["h_ft_cm_raw"], 2) if best_sj_ft else None
            ),
            "sj_ref_imp_cm": _r_or_none(best_sj_ref["metrics"]["h_imp_cm_raw"], 2) if best_sj_ref else None,
            "sj_qc_status": sj_qc_status,
            "cmj_imp_cm": _r_or_none(best_cmj["metrics"]["h_imp_cm_raw"], 2) if best_cmj else None,
            "cmj_ft_cm": _r_or_none(best_cmj["metrics"]["h_ft_cm_raw"], 2) if best_cmj else None,
            "cmja_imp_cm": _r_or_none(best_cmja["metrics"]["h_imp_cm_raw"], 2) if best_cmja else None,
            "cmja_ft_cm": _r_or_none(best_cmja["metrics"]["h_ft_cm_raw"], 2) if best_cmja else None,
        },
        "eur": {
            "standard_impulse_eur": _r_or_none(eur_raw, 3),
            "flight_time_reference_eur": _r_or_none(eur_ft_ref_raw, 2),
            "flight_time_reference_label": "腾空法参考 EUR（仅供参考）" if eur_ft_ref_raw is not None else None,
        },
        "arm_swing_gain": {
            "gain_cm": _r_or_none(arm_gain_cm_raw, 2),
            "gain_pct": _r_or_none(arm_gain_pct_raw, 1),
        },
        "bilateral_cmj": (
            {
                k: {
                    mk: (_r_or_none(mv, 1 if mk.endswith("_pct") else 2) if (mv is None or (isinstance(mv, (int, float)) and not isinstance(mv, bool))) else mv)
                    for mk, mv in best_cmj["metrics"]["bilateral"][k].items()
                }
                for k in ("braking_impulse", "braking_peak_force", "propulsive_peak_power", "concentric_impulse", "concentric_net_impulse")
            }
            if best_cmj is not None
            else None
        ),
        "bilateral_cmja": (
            {
                k: {
                    mk: (_r_or_none(mv, 1 if mk.endswith("_pct") else 2) if (mv is None or (isinstance(mv, (int, float)) and not isinstance(mv, bool))) else mv)
                    for mk, mv in best_cmja["metrics"]["bilateral"][k].items()
                }
                for k in ("braking_impulse", "braking_peak_force", "propulsive_peak_power", "concentric_impulse", "concentric_net_impulse")
            }
            if best_cmja is not None
            else None
        ),
        "primary_cmj_source": (
            {"test_type": primary_cmj["test_type"], "trial_index": primary_cmj["trial_index"]}
            if primary_cmj is not None
            else None
        ),
        "action_cues": primary_cmj.get("action_cues", []) if primary_cmj is not None else [],
        "single_leg_cmj": {
            "left_imp_cm": _r_or_none(best_sl_l["metrics"]["h_imp_cm_raw"], 2) if best_sl_l else None,
            "right_imp_cm": _r_or_none(best_sl_r["metrics"]["h_imp_cm_raw"], 2) if best_sl_r else None,
            "lsi_min_max_pct": _r_or_none(sl_lsi_min_max_pct, 1),
            "lsi_r_over_l_pct": _r_or_none(sl_lsi_r_over_l_pct, 1),
            "asymmetry_pct": _r_or_none(sl_bilateral_asym["asym_pct"], 1),
            "left_active_plate": best_sl_l["channel"]["active_plate"] if best_sl_l and best_sl_l.get("channel") else None,
            "right_active_plate": best_sl_r["channel"]["active_plate"] if best_sl_r and best_sl_r.get("channel") else None,
        },
        "drop_jump": (
            {
                "best_trial_index": best_dj["trial_index"],
                "rsi_jh_m_s": _r_or_none(best_dj["metrics"]["rsi_jh_raw"], 2),
                "ft_gct": _r_or_none(best_dj["metrics"]["ft_gct_raw"], 2),
                "gct_ms": best_dj["metrics"]["gct_ms"],
                "flight_ms": best_dj["metrics"]["flight_ms"],
                "h_ft_cm": best_dj["metrics"]["h_ft_cm"],
                "h_imp_cm": best_dj["metrics"]["h_imp_cm"],
                "contact_impulse_asym_pct": _r_or_none(
                    best_dj["metrics"]["bilateral"]["contact_total_impulse"]["asym_pct"], 1
                ),
            }
            if best_dj is not None
            else None
        ),
        "tts_landing": {
            "status": tts_qc_status,
            "left_median_s": _r_or_none(tts_l_med_s, 3),
            "right_median_s": _r_or_none(tts_r_med_s, 3),
            "left_min_s": _r_or_none(tts_l_min_s, 3),
            "right_min_s": _r_or_none(tts_r_min_s, 3),
            "left_valid_count": len(tts_l_valid),
            "right_valid_count": len(tts_r_valid),
        },
    }

    six_trial = next((trial for trial in by_type["POGO"]
                      if trial["qc_status"] == QC_VALID and trial["metrics"].get("pogo_valid_count") == 6), None)
    six_pogo = ([{"ct_ms": hop["gct_ms"]} for hop in six_trial["metrics"]["pogo_rebounds_all"]]
                if six_trial is not None else None)
    return {
        "athlete_id": athlete_id,
        "athlete_name": athlete_name,
        "test_date": test_date,
        "summary": summary,
        "scored_six_pogo": six_pogo,
        "workbench_payload": clean_payload,
        "primary_waveform": primary_waveform,
        "trials": trials,
    }


def process_partner_csv(
    raw_input: bytes | str,
    *,
    filename: str | None = None,
    bw_kg_override: float | None = None,
    default_is_prefiltered: bool = True,
    allow_light_smooth: bool = False,
    sj_min_quiet_s: float = 0.8,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    End-to-end Partner Dual-Plate CSV Pipeline:
      Parse & Align -> Pass 1 Standing Mass & Drift QC -> Pass 2 Trial Kinetics & QC -> Pass 3 Athlete-Day Aggregation.
    """
    ov = dict(overrides or {})
    if bw_kg_override is not None:
        ov["bw_kg"] = float(bw_kg_override)

    parsed = parse_partner_csv(
        raw_input,
        filename=filename,
        default_is_prefiltered=default_is_prefiltered,
        overrides=ov,
    )
    return process_trials(parsed, bw_kg_override=bw_kg_override, allow_light_smooth=allow_light_smooth,
                          sj_min_quiet_s=sj_min_quiet_s)


def _parse_clock_minutes(raw_time: Any) -> float | None:
    s = str(raw_time or "").strip()
    if not s:
        return None
    m = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    if not m:
        return None
    hh, mm, ss = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
        return None
    return hh * 60.0 + mm + ss / 60.0


def _assign_session_buckets(
    raw_trials: list[dict[str, Any]],
) -> tuple[dict[tuple[str, str, str], list[dict[str, Any]]], list[tuple[str, str, str]], set[tuple[str, str, str]]]:
    """
    Group raw trials into group-test sessions without opening one session per movement
    and without merging morning and evening training on the same date.
    """
    untagged_by_day: dict[tuple[str, str, str], list[tuple[float, int]]] = {}
    for idx_rt, rt in enumerate(raw_trials):
        ext = str(rt.get("external_session_id") or "").strip()
        bat = str(rt.get("batch_id") or "").strip()
        if ext or bat:
            continue
        org = str(rt.get("source_org") or "").strip()
        mins = _parse_clock_minutes(rt.get("test_time"))
        if mins is not None:
            untagged_by_day.setdefault((org, rt["athlete_id"], rt["test_date"]), []).append((mins, idx_rt))

    trial_window_tag: dict[int, str] = {}
    ambiguous_keys: set[tuple[str, str, str]] = set()
    for (org, aid, tdate), timed_list in untagged_by_day.items():
        if len(timed_list) < 2:
            continue
        ordered = sorted(timed_list, key=lambda x: x[0])
        cluster_id = 0
        clusters: list[tuple[int, int]] = [(cluster_id, ordered[0][1])]
        for prev_t, cur_t in zip(ordered, ordered[1:]):
            if cur_t[0] - prev_t[0] >= 180.0:
                cluster_id += 1
            clusters.append((cluster_id, cur_t[1]))
        if cluster_id > 0:
            for cid, orig_idx in clusters:
                tag = f"{org}|win:{cid}"
                trial_window_tag[orig_idx] = tag
                ambiguous_keys.add((aid, tdate, tag))

    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    group_order: list[tuple[str, str, str]] = []
    indexed_trials = list(enumerate(raw_trials))
    indexed_trials.sort(key=lambda pair: (
        str(pair[1].get("source_org") or ""),
        pair[1]["athlete_id"],
        pair[1]["test_date"],
        str(pair[1].get("external_session_id") or ""),
        str(pair[1].get("batch_id") or ""),
        str(pair[1].get("test_time") or ""),
        pair[1]["test_type"],
        str(pair[1].get("leg_label") or ""),
        int(pair[1]["trial_index"]),
        pair[0],
    ))
    for orig_idx, rt in indexed_trials:
        org = str(rt.get("source_org") or "").strip()
        ext = str(rt.get("external_session_id") or "").strip()
        bat = str(rt.get("batch_id") or "").strip()
        if ext:
            s_tag = f"{org}|ext:{ext}"
        elif bat:
            s_tag = f"{org}|batch:{bat}"
        elif orig_idx in trial_window_tag:
            s_tag = trial_window_tag[orig_idx]
        else:
            s_tag = f"{org}|day"
        g_key = (rt["athlete_id"], rt["test_date"], s_tag)
        if g_key not in groups:
            groups[g_key] = []
            group_order.append(g_key)
        groups[g_key].append(rt)
    return groups, group_order, ambiguous_keys


def process_trials(parsed, *, bw_kg_override=None, allow_light_smooth=False, sj_min_quiet_s=0.8):
    """Pool compatible files before mass calibration and trial selection."""
    raw_trials = parsed["trials"]
    groups, group_order, ambiguous_keys = _assign_session_buckets(raw_trials)

    athlete_sessions: list[dict[str, Any]] = []

    for g_key in group_order:
        aid, t_date, s_tag = g_key
        g_trials = groups[g_key]

        # Pass 1: Calibrate standing body mass on standing-start jump trials
        standing_entries: list[tuple[int, str, float]] = []
        for i, rt in enumerate(g_trials):
            al = rt.get("aligned")
            if al is None:
                continue
            tt = rt["test_type"]
            if tt in ("SJ", "SJA", "SL_SJ", "CMJ", "CMJA", "SL_CMJ"):
                fz_l, fz_r, fz_tot, *_ = _auto_tare_dual(al["fz_left"], al["fz_right"], al["fs"])
                fl = _find_primary_flight(fz_tot, al["fs"], min_flight_s=0.08 if tt in ("SL_CMJ", "SL_SJ") else 0.10)
                lim = fl[0] if fl is not None else int(fz_tot.size * 0.6)
                cal = _calibrate_quiet_standing(fz_tot, al["fs"], lim)
                rt["_standing_cal"] = cal
                if cal is not None and rt.get("index_row", {}).get("原组测状态") != "未计分":
                    standing_entries.append((i, tt, float(cal["bw_kg"])))

        # Compute median standing mass & detect intra-day drift (>2.0 kg or >2.5%)
        drift_warnings_by_idx: dict[int, str] = {}
        session_mass_warnings: list[str] = []
        clean_cmj_sj_masses: list[float] = []
        clean_all_masses: list[float] = []

        if standing_entries:
            all_m = [m for _, _, m in standing_entries]
            med_mass = float(np.median(all_m))
            for idx_i, tt_i, m_i in standing_entries:
                diff_kg = m_i - med_mass
                diff_pct = (abs(diff_kg) / med_mass) * 100.0 if med_mass > 0 else 0.0
                if len(standing_entries) >= 2 and (abs(diff_kg) > 2.0 or diff_pct > 2.5):
                    w_msg = (
                        f"体质量漂移告警：试次 #{g_trials[idx_i]['trial_index']} ({tt_i}) 静站体质量 {m_i:.1f} kg "
                        f"偏离当日中位数 {med_mass:.1f} kg ({diff_kg:+.1f} kg / {diff_pct:.1f}%)，已保留原值供核对。"
                    )
                    drift_warnings_by_idx[idx_i] = w_msg
                    session_mass_warnings.append(w_msg)
                else:
                    clean_all_masses.append(m_i)
                    if tt_i in ("CMJ", "SJ"):
                        clean_cmj_sj_masses.append(m_i)
        else:
            med_mass = None

        # Reference mass selection for DJ / TTS backfill (manual override > clean CMJ/SJ median > clean standing median > all standing median)
        if bw_kg_override is not None:
            backfill_bw_kg = float(bw_kg_override)
            backfill_source = "manual_override"
        elif clean_cmj_sj_masses:
            backfill_bw_kg = float(np.median(clean_cmj_sj_masses))
            backfill_source = "same_day_cmj_sj_backfill"
        elif clean_all_masses:
            backfill_bw_kg = float(np.median(clean_all_masses))
            backfill_source = "same_day_standing_backfill"
        elif med_mass is not None:
            backfill_bw_kg = med_mass
            backfill_source = "same_day_median_fallback"
        else:
            backfill_bw_kg = None
            backfill_source = "unavailable"

        if backfill_bw_kg is None:
            explicit = [t["explicit_bw_kg"] for t in g_trials if t.get("explicit_bw_kg")
                        and t.get("index_row", {}).get("原组测状态") != "未计分"]
            if explicit:
                backfill_bw_kg, backfill_source = float(np.median(explicit)), "trial_metadata"

        # Pass 2: Trial-by-trial kinetics & QC
        analyzed_trials: list[dict[str, Any]] = []
        for i, rt in enumerate(g_trials):
            if bw_kg_override is not None:
                trial_ref_kg = float(bw_kg_override)
                m_src = "manual_override"
                if rt.get("_standing_cal") is not None:
                    rt["_standing_cal"] = {
                        **rt["_standing_cal"],
                        "bw_kg": trial_ref_kg,
                        "bw_n": trial_ref_kg * G_ACCEL,
                    }
            elif rt.get("explicit_bw_kg") is not None:
                trial_ref_kg = float(rt["explicit_bw_kg"])
                m_src = "trial_metadata"
            elif rt.get("_standing_cal") is not None:
                # Retain original standing mass per Requirement 2.3 (even when drift warning is emitted)
                trial_ref_kg = float(rt["_standing_cal"]["bw_kg"])
                m_src = "trial_quiet_standing"
            else:
                trial_ref_kg = backfill_bw_kg
                m_src = backfill_source

            tr_res = _analyze_single_trial(
                rt,
                ref_bw_kg=trial_ref_kg,
                mass_source=m_src,
                mass_drift_warning=drift_warnings_by_idx.get(i),
                allow_light_smooth=allow_light_smooth,
                sj_min_quiet_s=sj_min_quiet_s,
            )
            if rt["test_type"] == "SL_SJ":
                tr_res["tested_leg"] = rt.get("leg_label") or tr_res.get("tested_leg")
            tr_res["source_type"] = rt.get("source_type", rt["test_type"])
            tr_res["sex"] = rt.get("sex")
            tr_res["team"] = rt.get("team")
            tr_res["sport_position"] = rt.get("sport_position")
            tr_res["sample_rows"] = rt.get("sample_rows", 0)
            tr_res["sample_counts"] = [len(rt["t_left"]), len(rt["t_right"])]
            if "index_row" in rt:
                tr_res["index_row"] = rt["index_row"]
                tr_res["index_side"] = rt["leg_label"]
            analyzed_trials.append(tr_res)

        mass_qc = {
            "median_standing_bw_kg": _r_or_none(med_mass, 3),
            "backfill_reference_bw_kg": _r_or_none(backfill_bw_kg, 3),
            "backfill_source": backfill_source,
            "drift_warnings": session_mass_warnings,
        }

        has_index = any("index_row" in t for t in analyzed_trials)
        selected = [t for t in analyzed_trials if t.get("index_row", {}).get("原组测状态", "已采用") == "已采用"]
        agg = _aggregate_athlete_day(
            athlete_id=aid,
            athlete_name=g_trials[0]["athlete_name"],
            test_date=t_date,
            trials=selected if has_index else analyzed_trials,
            ref_bw_kg=backfill_bw_kg,
            mass_qc=mass_qc,
            fallback_meta=g_trials[0],
        )
        agg["trials"] = analyzed_trials
        times_valid = sorted(str(t.get("test_time") or "").strip() for t in g_trials if str(t.get("test_time") or "").strip())
        first_time = times_valid[0] if times_valid else ""
        ext_id = next((str(t["external_session_id"]).strip() for t in g_trials if t.get("external_session_id")), None)
        bat_id = next((str(t["batch_id"]).strip() for t in g_trials if t.get("batch_id")), None)
        src_org = next((str(t["source_org"]).strip() for t in g_trials if t.get("source_org")), "")
        agg["session_key"] = s_tag
        agg["session_time"] = first_time
        agg["external_session_id"] = ext_id
        agg["batch_id"] = bat_id
        agg["source_org"] = src_org
        agg["same_day_ambiguous_sessions"] = g_key in ambiguous_keys
        if first_time:
            agg["workbench_payload"]["session_time"] = first_time
        if ext_id:
            agg["workbench_payload"]["external_session_id"] = ext_id
        if bat_id:
            agg["workbench_payload"]["batch_id"] = bat_id
        if src_org:
            agg["workbench_payload"]["source_org"] = src_org
        if g_key in ambiguous_keys:
            agg["workbench_payload"]["same_day_ambiguous_sessions"] = True
        athlete_sessions.append(agg)

    return {
        "encoding": parsed["encoding"],
        "delimiter": parsed["delimiter"],
        "file_metadata": parsed["file_metadata"],
        "total_trials": parsed["trial_count"],
        "athlete_sessions": athlete_sessions,
    }

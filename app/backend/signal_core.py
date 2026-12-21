"""
Unified Force-Plate Signal Processing & Biomechanical Math Primitives (Single Source of Truth).

Shared by:
  - partner_csv.py (dual-plate partner CSV / group archive pipeline)
  - waveform_engine.py (Channel B CMJ waveform + multifractal analysis)
  - metrics.py (real-time interactive marker gateway)
  - coach_radar.py (landing & isometric bilateral checks)

Key guarantees:
  1. Single bilateral asymmetry formula across the entire platform:
       asym_pct        = |L - R| / max(L, R) * 100%
       signed_asym_pct = (L - R) / max(L, R) * 100%   (+ Left > Right, - Right > Left)
       lsi_pct         = min(L, R) / max(L, R) * 100% (strictly lsi_pct + asym_pct == 100%)
       left_pct        = L / (L + R) * 100%
       right_pct       = R / (L + R) * 100%
  2. Per-plate independent auto-taring that corrects BOTH large zero offsets (>20N) AND
     subtle/opposite-sign budget load-cell drifts (±1.5N..±65N, e.g. L=+12N, R=-10N).
  3. Time-aware trapezoidal integration & velocity/displacement accumulation supporting
     non-uniform timestamps and wireless BLE/Wi-Fi packet dropout gaps.
  4. Noise-tolerant 500 ms Time-To-Stabilization (TTS) immune to 1–5 ms sensor spikes.
  5. Window-scoped opposite-plate touchdown detection (ignores pre-test step-on and
     post-test step-off on single-leg trials).
  6. Coach-readable automatic action cues (knee-tuck flight inflation, hard landing,
     bilateral split/lag, mid-push drop-off).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy.integrate import trapezoid
from scipy.ndimage import median_filter, uniform_filter1d
from scipy.signal import find_peaks


def runs_bool(mask: np.ndarray, min_len: int) -> list[tuple[int, int]]:
    """Return contiguous [start, end) index runs where `mask` is True for >= `min_len` samples."""
    if mask.size == 0:
        return []
    edges = np.diff(np.r_[0, mask.astype(np.int8), 0])
    starts = np.flatnonzero(edges == 1)
    ends = np.flatnonzero(edges == -1)
    min_k = max(1, int(min_len))
    return [(int(a), int(b)) for a, b in zip(starts, ends) if (b - a) >= min_k]


def compute_bilateral_asymmetry(
    left_val: float | None,
    right_val: float | None,
    *,
    min_denominator: float = 1e-6,
    plate_side_left: str = "L",
    plate_side_right: str = "R",
    action_limb_left: str = "L",
    action_limb_right: str = "R",
) -> dict[str, Any]:
    """
    Unified max-normalized bilateral asymmetry & Limb Symmetry Index (LSI) (V05/V06):
      asym_pct        = |L - R| / max(L, R) * 100%
      signed_asym_pct = (L - R) / max(L, R) * 100%  (+ means Left > Right / Right weaker)
      lsi_pct         = min(L, R) / max(L, R) * 100%
      left_pct        = L / (L + R) * 100%
      right_pct       = R / (L + R) * 100%

    Guards zero, both-zero, negative, non-finite, and low-denominator inputs with explicit
    `status` and `reason` codes, and tracks physical plate vs anatomical action-limb semantics.
    Strictly preserves `lsi_pct + asym_pct == 100.0`.
    """
    plate_semantics = {
        "left_plate_side": plate_side_left,
        "right_plate_side": plate_side_right,
        "left_action_limb": action_limb_left,
        "right_action_limb": action_limb_right,
        "plate_swapped": (plate_side_left != action_limb_left) or (plate_side_right != action_limb_right),
    }
    empty: dict[str, Any] = {
        "left": None,
        "right": None,
        "left_pct": None,
        "right_pct": None,
        "asym_pct": None,
        "signed_asym_pct": None,
        "lsi_pct": None,
        "dominant_side": None,
        "direction_label": None,
        "status": "missing",
        "reason": "MISSING_SIDE",
        "plate_semantics": plate_semantics,
    }
    if left_val is None or right_val is None:
        return empty
    l_f = float(left_val)
    r_f = float(right_val)
    if not (math.isfinite(l_f) and math.isfinite(r_f)):
        return {**empty, "status": "invalid", "reason": "NON_FINITE"}
    if l_f < 0.0 or r_f < 0.0:
        return {
            **empty,
            "left": round(l_f, 4),
            "right": round(r_f, 4),
            "status": "invalid",
            "reason": "NEGATIVE_VALUE",
        }
    hi = max(l_f, r_f)
    lo = min(l_f, r_f)
    if hi <= 1e-12:
        return {
            **empty,
            "left": round(l_f, 4),
            "right": round(r_f, 4),
            "status": "invalid",
            "reason": "BOTH_ZERO",
        }
    floor = max(1e-12, float(min_denominator))
    if hi < floor:
        return {
            **empty,
            "left": round(l_f, 4),
            "right": round(r_f, 4),
            "status": "invalid",
            "reason": "LOW_DENOMINATOR",
        }
    # Normalize by max before summing so large magnitudes (e.g. 1e308) never overflow l_f + r_f
    l_norm = l_f / hi
    r_norm = r_f / hi
    norm_sum = l_norm + r_norm
    left_pct = (l_norm / norm_sum) * 100.0
    right_pct = (r_norm / norm_sum) * 100.0
    signed_pct = (l_norm - r_norm) * 100.0
    asym_pct = abs(signed_pct)
    lsi_pct = (lo / hi) * 100.0
    if math.isclose(l_f, r_f, rel_tol=1e-9, abs_tol=1e-9):
        dom, dir_lbl = "equal", "双侧均衡"
    elif l_f > r_f:
        dom, dir_lbl = "L", "左 > 右"
    else:
        dom, dir_lbl = "R", "右 > 左"
    return {
        "left": l_f,
        "right": r_f,
        "left_pct": left_pct,
        "right_pct": right_pct,
        "asym_pct": asym_pct,
        "signed_asym_pct": signed_pct,
        "lsi_pct": lsi_pct,
        "dominant_side": dom,
        "direction_label": dir_lbl,
        "status": "valid",
        "reason": None,
        "plate_semantics": plate_semantics,
    }


def check_imtp_pretension(
    fz_tot: np.ndarray,
    fs: float,
    bw_n: float,
    *,
    quiet_window_s: float = 1.0,
    max_pretension_n: float = 50.0,
    max_pretension_pct_bw: float = 10.0,
    max_pre_dip_n: float = 50.0,
) -> dict[str, Any]:
    """
    V06 IMTP Pre-Tension / Countermovement Quality Gate.
    Checks that the pre-pull quiet baseline (~1.0 s) is stable around body weight
    without pre-pulling (> +50 N or +10% BW above quiet BW) or countermovement unloading.
    """
    arr = np.asarray(fz_tot, dtype=np.float64).ravel()
    if arr.size < max(20, int(round(0.3 * fs))) or not (math.isfinite(bw_n) and bw_n > 0) or not (math.isfinite(fs) and fs > 0):
        return {"valid": False, "reason": "IMTP_SIGNAL_TOO_SHORT", "pretension_n": None, "pre_dip_n": None}
    onset_thresh = bw_n + max(max_pretension_n, 5.0 * 10.0)
    pull_hits = np.flatnonzero(arr > bw_n + max(150.0, 0.25 * bw_n))
    if pull_hits.size == 0:
        return {"valid": False, "reason": "IMTP_NO_PULL_DETECTED", "pretension_n": None, "pre_dip_n": None}
    idx_pull = int(pull_hits[0])
    q_len = max(20, int(round(quiet_window_s * fs)))
    if idx_pull < max(15, int(round(0.5 * fs))):
        return {"valid": False, "reason": "IMTP_INSUFFICIENT_QUIET_BASELINE", "pretension_n": None, "pre_dip_n": None}
    pre_start = max(0, idx_pull - q_len)
    pre_seg = arr[pre_start:idx_pull]
    # Check the first half (standing) vs late pre-pull window (last 300ms before threshold crossing)
    early_seg = pre_seg[: max(10, pre_seg.size // 2)]
    early_med = float(np.median(early_seg))
    late_n = min(pre_seg.size, max(10, int(round(0.3 * fs))))
    late_seg = pre_seg[-late_n:]
    pretension_n = float(np.median(late_seg) - bw_n)
    pretension_pct = (pretension_n / bw_n) * 100.0
    pre_dip_n = float(early_med - np.min(pre_seg))
    baseline_drift = abs(early_med - bw_n)
    max_allow = max(max_pretension_n, bw_n * (max_pretension_pct_bw / 100.0))
    if baseline_drift > max_allow or pretension_n > max_allow:
        return {
            "valid": False,
            "reason": "IMTP_PRETENSION_EXCESSIVE",
            "pretension_n": round(pretension_n, 2),
            "pretension_pct_bw": round(pretension_pct, 2),
            "pre_dip_n": round(pre_dip_n, 2),
            "early_median_n": round(early_med, 2),
        }
    if pre_dip_n > max_pre_dip_n:
        return {
            "valid": False,
            "reason": "IMTP_COUNTERMOVEMENT_DIP",
            "pretension_n": round(pretension_n, 2),
            "pretension_pct_bw": round(pretension_pct, 2),
            "pre_dip_n": round(pre_dip_n, 2),
            "early_median_n": round(early_med, 2),
        }
    return {
        "valid": True,
        "reason": None,
        "pretension_n": round(pretension_n, 2),
        "pretension_pct_bw": round(pretension_pct, 2),
        "pre_dip_n": round(pre_dip_n, 2),
        "early_median_n": round(early_med, 2),
        "pull_onset_idx": idx_pull,
        "onset_threshold_n": round(onset_thresh, 2),
    }


def _validate_integration_inputs(
    y: np.ndarray,
    t_s: np.ndarray | None,
    dt: float,
) -> tuple[np.ndarray, np.ndarray | None]:
    arr = np.asarray(y, dtype=np.float64)
    if arr.ndim != 1:
        arr = arr.ravel()
    if arr.size >= 2 and not np.all(np.isfinite(arr)):
        raise ValueError("待积分信号包含 NaN 或无穷大。")
    if t_s is not None:
        ts = np.asarray(t_s, dtype=np.float64)
        if ts.ndim != 1 or ts.size != arr.size:
            raise ValueError(f"积分时间轴长度 ({ts.size}) 与信号长度 ({arr.size}) 不一致。")
        if arr.size >= 2:
            if not np.all(np.isfinite(ts)):
                raise ValueError("积分时间轴包含 NaN 或无穷大。")
            if np.any(np.diff(ts) < 0.0):
                raise ValueError("积分时间轴存在倒退时间戳。")
        return arr, ts
    if not (math.isfinite(dt) and dt > 0.0):
        raise ValueError("采样步长 dt 必须为有限正数。")
    return arr, None


def integrate_series(y: np.ndarray, t_s: np.ndarray | None = None, dt: float = 0.001) -> float:
    """Trapezoidal integral using exact timestamp array `t_s` when available."""
    arr, ts = _validate_integration_inputs(y, t_s, dt)
    if arr.size < 2:
        return 0.0
    if ts is not None:
        return float(trapezoid(arr, x=ts))
    return float(trapezoid(arr, dx=dt))


def cumulative_integrate(y: np.ndarray, t_s: np.ndarray | None = None, dt: float = 0.001) -> np.ndarray:
    """Cumulative trapezoidal integral starting at 0, exact across non-uniform timestamps/gaps."""
    arr, ts = _validate_integration_inputs(y, t_s, dt)
    out = np.zeros(arr.size, dtype=np.float64)
    if arr.size < 2:
        return out
    if ts is not None:
        dts = np.diff(ts)
    else:
        dts = np.full(arr.size - 1, dt, dtype=np.float64)
    out[1:] = np.cumsum(0.5 * (arr[:-1] + arr[1:]) * dts)
    return out


def auto_tare_dual_plate(
    fz_l: np.ndarray,
    fz_r: np.ndarray,
    fs: float,
    min_unloaded_s: float = 0.08,
    min_corr_n: float = 1.5,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float, float]:
    """
    Per-plate independent zero-offset removal on dynamic trials (jumps / DJ / Pogo / TTS).

    Handles BOTH:
      1. Large offsets (>20N) that prevent flight/unloaded detection.
      2. Subtle offsets (1.5..20N) or opposite-sign offsets (e.g. L=+12N, R=-10N where
         F_total=+2N < 20N) common on budget strain-gauge dual plates.

    Returns:
      (fz_l_corr, fz_r_corr, fz_tot_corr, total_offset_n, left_offset_n, right_offset_n)
    """
    fz_l = np.asarray(fz_l, dtype=np.float64).ravel()
    fz_r = np.asarray(fz_r, dtype=np.float64).ravel()
    if fz_l.size != fz_r.size:
        raise ValueError("左右板力值序列长度不一致。")
    fz_tot = fz_l + fz_r
    n = fz_tot.size
    if n < 20 or not (math.isfinite(fs) and fs > 0):
        return fz_l, fz_r, fz_tot, 0.0, 0.0, 0.0

    peak_tot = float(np.max(fz_tot))
    if peak_tot < 100.0:
        return fz_l, fz_r, fz_tot, 0.0, 0.0, 0.0

    min_pts = max(10, int(round(min_unloaded_s * fs)))
    low_runs = runs_bool(fz_tot < 20.0, min_pts)

    best_sl: slice | None = None
    is_large_offset = False

    if low_runs:
        # Case A: An unloaded/flight run already falls below 20N.
        # Inspect the quiet interior of the longest valid unloaded run to catch subtle or opposite-sign drift.
        valid_cands: list[tuple[int, int, slice]] = []
        for a, b in low_runs:
            span = b - a
            margin = min(max(2, int(round(0.018 * fs))), span // 4)
            ia = a + margin
            ib = b - margin
            if ib - ia < max(6, min_pts // 2):
                ia, ib = a, b
            seg_t = fz_tot[ia:ib]
            seg_l = fz_l[ia:ib]
            seg_r = fz_r[ia:ib]
            if float(np.std(seg_t)) < 6.0 and float(np.std(seg_l)) < 4.5 and float(np.std(seg_r)) < 4.5:
                med_t = float(np.median(seg_t))
                if -45.0 <= med_t <= 20.0 and med_t < 0.25 * peak_tot:
                    valid_cands.append((ib - ia, ia, slice(ia, ib)))
        if valid_cands:
            _, _, best_sl = max(valid_cands, key=lambda x: x[0])
    else:
        # Case B: No run below 20N -> search for a steady unloaded floor shifted upward/downward (-35..+65N)
        win = max(12, int(round(0.08 * fs)))
        if n >= win * 3:
            stride = max(1, win // 4)
            best_med: float | None = None
            for i in range(0, n - win + 1, stride):
                seg = fz_tot[i : i + win]
                med = float(np.median(seg))
                if (
                    float(np.std(seg)) < 6.0
                    and -35.0 <= med <= 65.0
                    and abs(med) >= 5.0
                    and med < 0.30 * peak_tot
                ):
                    if best_med is None or med < best_med:
                        best_med = med
                        best_sl = slice(i, i + win)
            is_large_offset = best_sl is not None

    if best_sl is None:
        return fz_l, fz_r, fz_tot, 0.0, 0.0, 0.0

    l_off = float(np.median(fz_l[best_sl]))
    r_off = float(np.median(fz_r[best_sl]))
    tot_off = l_off + r_off

    # Guard against mistaking a real partial load for drift
    if not (-45.0 <= l_off <= 65.0 and -45.0 <= r_off <= 65.0 and -45.0 <= tot_off <= 65.0):
        return fz_l, fz_r, fz_tot, 0.0, 0.0, 0.0
    if abs(l_off) < min_corr_n and abs(r_off) < min_corr_n and abs(tot_off) < min_corr_n:
        return fz_l, fz_r, fz_tot, 0.0, 0.0, 0.0

    l_corr = fz_l - l_off
    r_corr = fz_r - r_off
    tot_corr = l_corr + r_corr

    if is_large_offset and not runs_bool(tot_corr < 20.0, min_pts):
        return fz_l, fz_r, fz_tot, 0.0, 0.0, 0.0

    return l_corr, r_corr, tot_corr, round(tot_off, 2), round(l_off, 2), round(r_off, 2)


def auto_tare_single_or_dual(
    f: np.ndarray,
    l: np.ndarray | None,
    r: np.ndarray | None,
    fs: float,
    min_unloaded_s: float = 0.08,
    min_corr_n: float = 1.5,
) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None, float, float, float]:
    """Unified auto-tare wrapper supporting both dual-plate and single total-force streams."""
    f = np.asarray(f, dtype=np.float64).ravel()
    if l is not None:
        l = np.asarray(l, dtype=np.float64).ravel()
    if r is not None:
        r = np.asarray(r, dtype=np.float64).ravel()
    if l is not None and r is not None and l.size == f.size and r.size == f.size:
        lc, rc, tc, tot_off, l_off, r_off = auto_tare_dual_plate(
            l, r, fs, min_unloaded_s=min_unloaded_s, min_corr_n=min_corr_n
        )
        return tc, lc, rc, tot_off, l_off, r_off

    # Single-channel Fz fallback
    n = f.size
    if n < 20 or not (math.isfinite(fs) and fs > 0):
        return f, l, r, 0.0, 0.0, 0.0
    peak_tot = float(np.max(f))
    if peak_tot < 100.0:
        return f, l, r, 0.0, 0.0, 0.0
    min_pts = max(10, int(round(min_unloaded_s * fs)))
    low_runs = runs_bool(f < 20.0, min_pts)
    off = 0.0
    is_large = False
    if low_runs:
        best_len = 0
        for a, b in low_runs:
            span = b - a
            margin = min(max(2, int(round(0.018 * fs))), span // 4)
            ia, ib = (a + margin, b - margin) if (b - a - 2 * margin) >= max(6, min_pts // 2) else (a, b)
            seg = f[ia:ib]
            if float(np.std(seg)) < 6.0 and (ib - ia) > best_len:
                med = float(np.median(seg))
                if -45.0 <= med <= 20.0 and med < 0.25 * peak_tot:
                    best_len = ib - ia
                    off = med
    else:
        win = max(12, int(round(0.08 * fs)))
        if n >= win * 3:
            stride = max(1, win // 4)
            best_med = None
            for i in range(0, n - win + 1, stride):
                seg = f[i : i + win]
                med = float(np.median(seg))
                if float(np.std(seg)) < 6.0 and -35.0 <= med <= 65.0 and abs(med) >= 5.0 and med < 0.30 * peak_tot:
                    if best_med is None or med < best_med:
                        best_med = med
            if best_med is not None:
                off = best_med
                is_large = True
    if abs(off) < min_corr_n:
        return f, l, r, 0.0, 0.0, 0.0
    f_corr = f - off
    if is_large and not runs_bool(f_corr < 20.0, min_pts):
        return f, l, r, 0.0, 0.0, 0.0
    l_corr = (l - off) if (l is not None and r is None and l.size == f.size) else l
    r_corr = (r - off) if (r is not None and l is None and r.size == f.size) else r
    l_off = round(off, 2) if l_corr is not l else 0.0
    r_off = round(off, 2) if r_corr is not r else 0.0
    return f_corr, l_corr, r_corr, round(off, 2), l_off, r_off


def compute_tts_stability(
    obs: np.ndarray,
    bw_n: float,
    fs: float,
    hold_s: float = 0.50,
    t_s: np.ndarray | None = None,
) -> tuple[int | None, float | None, int]:
    """
    Noise-tolerant Time-To-Stabilization (TTS) over a continuous `hold_s` window (default 500 ms).

    Requires:
      1. A lightly de-spiked 15 ms median+mean envelope stays 100% inside [0.95*BW, 1.05*BW].
      2. Raw samples inside that window are >=96% inside [0.95*BW, 1.05*BW] AND never exceed
         ±12% BW (blocks real balance loss while remaining immune to 1–5 ms budget load-cell spikes).

    Returns:
      (rel_stable_start_idx, tts_seconds, win_samples)
    """
    obs = np.asarray(obs, dtype=np.float64).ravel()
    if obs.size == 0 or not (math.isfinite(bw_n) and bw_n > 0) or not (math.isfinite(fs) and fs > 0):
        return None, None, 0

    win_pts = max(10, int(round(hold_s * fs)))
    if obs.size < win_pts:
        return None, None, win_pts

    lo_band = 0.95 * bw_n
    hi_band = 1.05 * bw_n
    lo_hard = 0.88 * bw_n
    hi_hard = 1.12 * bw_n

    # 15 ms zero-phase spike-resistant envelope (only for stability detection; peak force stays raw)
    med_k = max(3, int(round(0.011 * fs)))
    if med_k % 2 == 0:
        med_k += 1
    mean_k = max(3, int(round(0.015 * fs)))
    if obs.size >= max(med_k, mean_k) + 2:
        env = uniform_filter1d(median_filter(obs, size=med_k, mode="nearest"), size=mean_k, mode="nearest")
    else:
        env = obs

    env_ok = (env >= lo_band) & (env <= hi_band)
    raw_ok = (obs >= lo_band) & (obs <= hi_band)
    raw_safe = (obs >= lo_hard) & (obs <= hi_hard)

    cs_env = np.concatenate([[0], np.cumsum(env_ok.astype(np.int32))])
    cs_raw = np.concatenate([[0], np.cumsum(raw_ok.astype(np.int32))])
    cs_safe = np.concatenate([[0], np.cumsum(raw_safe.astype(np.int32))])

    min_raw_in = int(math.ceil(0.96 * win_pts))
    ok_mask = (
        ((cs_env[win_pts:] - cs_env[:-win_pts]) == win_pts)
        & ((cs_safe[win_pts:] - cs_safe[:-win_pts]) == win_pts)
        & ((cs_raw[win_pts:] - cs_raw[:-win_pts]) >= min_raw_in)
    )
    ok_idxs = np.flatnonzero(ok_mask)
    if ok_idxs.size == 0:
        return None, None, win_pts

    if t_s is not None and t_s.size == obs.size:
        ts = np.asarray(t_s, dtype=np.float64).ravel()
        if not np.all(np.isfinite(ts)) or np.any(np.diff(ts) < 0.0):
            return None, None, win_pts
        max_gap_s = max(0.025, 3.0 / fs)
        min_span_s = max(0.0, hold_s - 1.5 / fs)
        rel_idx: int | None = None
        for cand in ok_idxs:
            c = int(cand)
            seg_t = ts[c : c + win_pts]
            if seg_t[-1] - seg_t[0] >= min_span_s and (seg_t.size < 2 or float(np.max(np.diff(seg_t))) <= max_gap_s):
                rel_idx = c
                break
        if rel_idx is None:
            return None, None, win_pts
        tts_s = float(ts[rel_idx] - ts[0])
    else:
        rel_idx = int(ok_idxs[0])
        tts_s = rel_idx / fs
    return rel_idx, max(0.0, tts_s), win_pts


def detect_opposite_plate_touch(
    fz_free: np.ndarray,
    start_idx: int,
    end_idx: int,
    ref_bw_n: float | None,
    fs: float,
    min_touch_s: float = 0.015,
) -> tuple[bool, float]:
    """
    Detect non-test-plate touchdown strictly within the active movement window [start_idx, end_idx].
    Avoids false positives when an athlete steps onto both plates before lifting the free leg
    or puts the free foot down after finishing landing stabilization.

    Returns (touched: bool, max_free_force_n: float).
    """
    n = fz_free.size
    a = max(0, int(start_idx))
    b = min(n, int(end_idx) + 1)
    if b <= a + 2:
        return False, 0.0
    seg = fz_free[a:b]
    thresh = max(45.0, 0.08 * (ref_bw_n if (ref_bw_n and ref_bw_n > 150.0) else 650.0))
    min_pts = max(3, int(round(min_touch_s * fs)))
    touched = bool(runs_bool(seg > thresh, min_pts))
    return touched, round(float(np.max(seg)), 1)


def detect_cmj_action_cues(
    fz_tot: np.ndarray,
    fz_l: np.ndarray | None,
    fz_r: np.ndarray | None,
    bw_n: float,
    fs: float,
    *,
    idx_onset: int,
    idx_unw_end: int,
    idx_brake_end: int,
    idx_to: int,
    idx_land: int,
    h_imp_cm: float | None,
    h_ft_cm: float | None,
    t_s: np.ndarray | None = None,
    is_single_leg: bool = False,
) -> list[dict[str, Any]]:
    """
    Generate coach-readable, deterministic biomechanical action observation cues for a CMJ trial:
      - tuck:   suspected mid-air knee tuck inflating flight-time jump height (>5.0 cm over impulse)
      - impact: hard landing spike (>3.0 BW and >2.0 BW rise within 50 ms of touchdown)
      - double: bimodal force drop during propulsion (>=0.25 BW dip between peaks)
      - split:  bilateral force separation >15% sustained >=30 ms during push
      - lag:    left/right force peaks desynchronized by >25 ms during push
    """
    cues: list[dict[str, Any]] = []
    n = fz_tot.size
    if bw_n <= 0 or fs <= 0 or n < 10:
        return cues

    def _ms(idx: int) -> float:
        i = max(0, min(n - 1, int(idx)))
        if t_s is not None and t_s.size == n:
            return round(float((t_s[i] - t_s[idx_onset]) * 1000.0), 1)
        return round((i - idx_onset) * 1000.0 / fs, 1)

    # 1. Flight-time vs Impulse knee-tuck inflation check
    if h_imp_cm is not None and h_ft_cm is not None and (h_ft_cm - h_imp_cm) > 5.0:
        diff_cm = round(h_ft_cm - h_imp_cm, 1)
        cues.append({
            "code": "tuck",
            "severity": "warn",
            "label": "疑似空中屈膝收腿，腾空跳高虚高",
            "detail": f"腾空法 ({h_ft_cm:.1f} cm) 比冲量法 ({h_imp_cm:.1f} cm) 高出 {diff_cm:.1f} cm，已采用更准确的冲量法成绩。",
            "start_ms": _ms(idx_to),
            "end_ms": _ms(idx_land),
        })

    # 2. Mid-propulsion force drop-off (bimodal push)
    prop = fz_tot[idx_brake_end : idx_to + 1]
    if prop.size > max(12, int(round(0.06 * fs))):
        sm = uniform_filter1d(prop, size=max(1, int(round(0.014 * fs))))
        peaks, _ = find_peaks(
            sm,
            distance=max(1, int(round(0.055 * fs))),
            prominence=0.16 * bw_n,
            height=1.10 * bw_n,
        )
        for p1, p2 in zip(peaks, peaks[1:]):
            if min(sm[p1], sm[p2]) - float(np.min(sm[p1:p2])) >= 0.25 * bw_n:
                cues.append({
                    "code": "double",
                    "severity": "warn",
                    "label": "起跳发力脱节，中途有泄力",
                    "detail": "蹬伸推进阶段出现明显双峰跌落，建议检查髋膝踝伸展连贯性。",
                    "start_ms": _ms(idx_brake_end + int(p1)),
                    "end_ms": _ms(idx_brake_end + int(p2)),
                })
                break

    # 3. Bilateral split / peak lag during propulsion (bilateral jumps only)
    if not is_single_leg and fz_l is not None and fz_r is not None and (idx_to - idx_brake_end) > int(round(0.04 * fs)):
        fl_p = fz_l[idx_brake_end:idx_to]
        fr_p = fz_r[idx_brake_end:idx_to]
        active = (fl_p + fr_p) > 0.60 * bw_n
        separated = active & (np.abs(fl_p - fr_p) > 0.15 * np.maximum(fl_p, fr_p))
        zones = runs_bool(separated, max(3, int(round(0.030 * fs))))
        if t_s is not None and t_s.size == n and zones:
            zones = [
                (lo, hi)
                for lo, hi in zones
                if (t_s[min(n - 1, idx_brake_end + hi - 1)] - t_s[min(n - 1, idx_brake_end + lo)]) * 1000.0 >= 28.0
            ]
        if zones:
            lo, hi = max(zones, key=lambda z: z[1] - z[0])
            cues.append({
                "code": "split",
                "severity": "warn",
                "label": "蹬地时两脚用力分开，注意单侧代偿",
                "detail": "推进期持续超过 30 ms 出现 >15% 左右力值分离。",
                "start_ms": _ms(idx_brake_end + lo),
                "end_ms": _ms(idx_brake_end + hi),
            })
        else:
            sm_w = max(1, int(round(0.012 * fs)))
            lp = int(np.argmax(uniform_filter1d(fl_p, size=sm_w)))
            rp = int(np.argmax(uniform_filter1d(fr_p, size=sm_w)))
            if t_s is not None and t_s.size == n:
                lag_ms = abs(float(t_s[min(n - 1, idx_brake_end + lp)] - t_s[min(n - 1, idx_brake_end + rp)])) * 1000.0
            else:
                lag_ms = abs(lp - rp) * 1000.0 / fs
            if lag_ms > 25.0 and min(float(np.ptp(fl_p)), float(np.ptp(fr_p))) > 0.30 * bw_n:
                earlier = "左脚" if lp < rp else "右脚"
                cues.append({
                    "code": "lag",
                    "severity": "info",
                    "label": "两脚发力高峰不同步",
                    "detail": f"{earlier}比对侧提前约 {lag_ms:.0f} ms 达到蹬地力峰。",
                    "start_ms": _ms(idx_brake_end + min(lp, rp)),
                    "end_ms": _ms(idx_brake_end + max(lp, rp)),
                })

    # 4. Hard landing impact spike within 50 ms of touchdown
    land_w = fz_tot[idx_land : min(n, idx_land + max(3, int(round(0.050 * fs))) + 1)]
    if land_w.size >= 3:
        pk_val = float(np.max(land_w))
        if pk_val > 3.0 * bw_n and (pk_val - min(float(land_w[0]), bw_n)) > 2.0 * bw_n:
            cues.append({
                "code": "impact",
                "severity": "warn",
                "label": "落地硬砸，膝踝缓冲不足",
                "detail": f"触地 50 ms 内冲击峰达 {pk_val / bw_n:.2f} 倍体重，注意落地屈膝屈髋缓冲。",
                "start_ms": _ms(idx_land),
                "end_ms": _ms(min(n - 1, idx_land + int(round(0.050 * fs)))),
            })

    return cues


SIGNAL_ALGORITHM_VERSION = "fp-signal-v2"


def detect_timestamp_gaps(
    t_s: np.ndarray | None,
    fs: float,
    start_idx: int = 0,
    end_idx: int | None = None,
) -> dict[str, Any]:
    """Detect wireless/USB timestamp dropout gaps inside [start_idx, end_idx]."""
    if t_s is None or not (math.isfinite(fs) and fs > 0):
        return {"has_gap": False, "max_gap_s": 0.0, "gap_count": 0}
    ts = np.asarray(t_s, dtype=np.float64).ravel()
    if ts.size < 2:
        return {"has_gap": False, "max_gap_s": 0.0, "gap_count": 0}
    lo = max(0, int(start_idx))
    hi = ts.size - 1 if end_idx is None else min(ts.size - 1, int(end_idx))
    if hi <= lo:
        return {"has_gap": False, "max_gap_s": 0.0, "gap_count": 0}
    dts = np.diff(ts[lo : hi + 1])
    expected_dt = 1.0 / fs
    gap_thresh_s = max(0.025, 3.0 * expected_dt)
    bad = dts > gap_thresh_s
    return {
        "has_gap": bool(np.any(bad)),
        "max_gap_s": float(np.max(dts)) if dts.size else 0.0,
        "gap_count": int(np.sum(bad)),
        "threshold_s": gap_thresh_s,
    }


def compute_window_impulses(
    fz_l: np.ndarray | None,
    fz_r: np.ndarray | None,
    start_idx: int,
    end_idx: int,
    *,
    t_s: np.ndarray | None = None,
    dt: float = 0.001,
    bw_n: float | None = None,
    q_start: int = 0,
    q_end: int = 0,
) -> dict[str, Any]:
    """
    Compute per-plate impulses and bilateral asymmetries over inclusive [start_idx, end_idx]
    with explicit separation of:
      - gross:               J = ∫ F_side(t) dt  (project primary display default)
      - net_equal_half_bw:   J_net = ∫ (F_side(t) - 0.5 * BW) dt
      - net_plate_quiet_mean: J_net_q = ∫ (F_side(t) - mean(F_side[q_start:q_end])) dt

    Never fabricates 0.0% symmetry when net impulse is negative, zero, single-sided, or gapped.
    """
    empty_side = compute_bilateral_asymmetry(None, None)
    if fz_l is None or fz_r is None:
        return {
            "status": "single_channel_or_missing",
            "reason": "MISSING_DUAL_CHANNELS",
            "algorithm_version": SIGNAL_ALGORITHM_VERSION,
            "gross": dict(empty_side, baseline_mode="zero"),
            "net_equal_half_bw": dict(empty_side, baseline_mode="equal_half_bw"),
            "net_plate_quiet_mean": dict(empty_side, baseline_mode="plate_quiet_mean"),
        }
    l_arr = np.asarray(fz_l, dtype=np.float64).ravel()
    r_arr = np.asarray(fz_r, dtype=np.float64).ravel()
    if l_arr.size != r_arr.size:
        raise ValueError("左右板力值序列长度不一致。")
    a = int(start_idx)
    b = int(end_idx)
    if a < 0 or b >= l_arr.size or (b - a) < 1:
        return {
            "status": "invalid_window",
            "reason": "WINDOW_TOO_SHORT_OR_OUT_OF_RANGE",
            "algorithm_version": SIGNAL_ALGORITHM_VERSION,
            "gross": dict(empty_side, baseline_mode="zero"),
            "net_equal_half_bw": dict(empty_side, baseline_mode="equal_half_bw"),
            "net_plate_quiet_mean": dict(empty_side, baseline_mode="plate_quiet_mean"),
        }

    fs_est = (1.0 / dt) if (math.isfinite(dt) and dt > 0) else 1000.0
    t_win = None
    if t_s is not None:
        ts_full = np.asarray(t_s, dtype=np.float64).ravel()
        if ts_full.size != l_arr.size:
            raise ValueError("积分时间轴长度与力值序列不一致。")
        gap_info = detect_timestamp_gaps(ts_full, fs_est, a, b)
        t_win = ts_full[a : b + 1]
    else:
        gap_info = {"has_gap": False, "max_gap_s": 0.0, "gap_count": 0}

    l_seg = l_arr[a : b + 1]
    r_seg = r_arr[a : b + 1]

    j_gross_l = integrate_series(l_seg, t_s=t_win, dt=dt)
    j_gross_r = integrate_series(r_seg, t_s=t_win, dt=dt)

    if bw_n is not None and math.isfinite(bw_n) and bw_n > 0:
        half_bw = 0.5 * float(bw_n)
        j_eq_l = integrate_series(l_seg - half_bw, t_s=t_win, dt=dt)
        j_eq_r = integrate_series(r_seg - half_bw, t_s=t_win, dt=dt)
    else:
        half_bw = None
        j_eq_l = None
        j_eq_r = None

    if 0 <= q_start < q_end <= l_arr.size and (q_end - q_start) >= 5:
        base_ql = float(np.mean(l_arr[q_start:q_end]))
        base_qr = float(np.mean(r_arr[q_start:q_end]))
        j_q_l = integrate_series(l_seg - base_ql, t_s=t_win, dt=dt)
        j_q_r = integrate_series(r_seg - base_qr, t_s=t_win, dt=dt)
    else:
        base_ql = None
        base_qr = None
        j_q_l = None
        j_q_r = None

    if gap_info["has_gap"]:
        def _gap_wrap(jl: float | None, jr: float | None, mode: str) -> dict[str, Any]:
            return {
                **empty_side,
                "left": jl,
                "right": jr,
                "baseline_mode": mode,
                "status": "gap_review",
                "reason": "TIMESTAMP_GAP_IN_WINDOW",
            }
        return {
            "status": "gap_review",
            "reason": "TIMESTAMP_GAP_IN_WINDOW",
            "max_gap_s": gap_info["max_gap_s"],
            "algorithm_version": SIGNAL_ALGORITHM_VERSION,
            "gross": _gap_wrap(j_gross_l, j_gross_r, "zero"),
            "net_equal_half_bw": _gap_wrap(j_eq_l, j_eq_r, "equal_half_bw"),
            "net_plate_quiet_mean": _gap_wrap(j_q_l, j_q_r, "plate_quiet_mean"),
        }

    def _pack(jl: float | None, jr: float | None, mode: str, b_l: float | None, b_r: float | None) -> dict[str, Any]:
        asym = compute_bilateral_asymmetry(jl, jr)
        reason = None
        st = "valid"
        if jl is None or jr is None:
            st, reason = "unavailable", "MISSING_BASELINE"
        elif asym["asym_pct"] is None:
            if jl < 0 or jr < 0:
                st, reason = "ungraded_negative_net", "NEGATIVE_NET_IMPULSE"
            else:
                st, reason = "ungraded_near_zero", "NEAR_ZERO_DENOMINATOR"
        return {
            **asym,
            "baseline_mode": mode,
            "baseline_left_n": b_l,
            "baseline_right_n": b_r,
            "status": st,
            "reason": reason,
        }

    return {
        "status": "valid",
        "reason": None,
        "algorithm_version": SIGNAL_ALGORITHM_VERSION,
        "gross": _pack(j_gross_l, j_gross_r, "zero", 0.0, 0.0),
        "net_equal_half_bw": _pack(j_eq_l, j_eq_r, "equal_half_bw", half_bw, half_bw),
        "net_plate_quiet_mean": _pack(j_q_l, j_q_r, "plate_quiet_mean", base_ql, base_qr),
    }


def compute_fixed_window_rfd(
    fz_tot: np.ndarray,
    start_idx: int,
    end_idx: int,
    fs: float,
    *,
    windows_ms: tuple[int, ...] = (50, 100, 150),
    t_s: np.ndarray | None = None,
) -> dict[str, Any]:
    """
    Compute fixed-window average RFD (F(t0 + w) - F(t0)) / w using exact timestamp interpolation.
    Returns None (never extrapolated from shorter windows or full-phase averages) when phase duration
    is shorter than w or an interior timestamp gap (> max(25 ms, 2.5/fs)) occurs within [t0, t0 + w].
    """
    f_arr = np.asarray(fz_tot, dtype=np.float64).ravel()
    out: dict[str, Any] = {f"rfd_0_{w}_n_s": None for w in windows_ms}
    reasons: dict[str, str | None] = {f"rfd_0_{w}_n_s": None for w in windows_ms}
    if end_idx <= start_idx or start_idx < 0 or end_idx >= f_arr.size or not (math.isfinite(fs) and fs > 0):
        for k in reasons:
            reasons[k] = "INVALID_PHASE_BOUNDS"
        out["reasons"] = reasons
        return out

    if t_s is not None:
        ts_full = np.asarray(t_s, dtype=np.float64).ravel()
        if ts_full.size != f_arr.size:
            raise ValueError("RFD 时间轴长度与力序列不一致。")
        seg_t = ts_full[start_idx : end_idx + 1]
    else:
        seg_t = np.arange(end_idx - start_idx + 1, dtype=np.float64) / float(fs)
    seg_f = f_arr[start_idx : end_idx + 1]
    t0 = float(seg_t[0])
    f0 = float(seg_f[0])
    dur_s = float(seg_t[-1] - t0)
    seg_dt = np.diff(seg_t)
    max_gap_s = max(0.025, 2.5 / float(fs))

    for w_ms in windows_ms:
        w_s = float(w_ms) / 1000.0
        key = f"rfd_0_{w_ms}_n_s"
        if dur_s + 1e-9 < w_s:
            out[key] = None
            reasons[key] = "WINDOW_TOO_SHORT"
            continue
        t_target = t0 + w_s
        hi = int(np.searchsorted(seg_t, t_target, side="right"))
        if hi > 1 and np.any(seg_dt[: min(hi, seg_dt.size)] > max_gap_s):
            out[key] = None
            reasons[key] = "TIMESTAMP_GAP_IN_WINDOW"
            continue
        fw = float(np.interp(t_target, seg_t, seg_f))
        out[key] = (fw - f0) / w_s
        out[f"force_at_{w_ms}ms_n"] = fw
        reasons[key] = None
    out["reasons"] = reasons
    return out


def classify_asymmetry_review_band(
    asym_pct: float | None,
    *,
    method: str = "gross_impulse",
) -> dict[str, Any]:
    """
    Single unified screening boundary for gross impulse bilateral asymmetry across
    Standards, Quick Gateway (cross_inference), Coach Cards, and Exports:
      - |asym| < 10.0%        -> screen='通过', quick_level='green', purpose='within_regular'
      - 10.0% <= |asym| <= 15.0% -> screen='复核', quick_level='yellow', purpose='training_review'
      - |asym| > 15.0%        -> screen='限制', quick_level='red', purpose='protective_hold'
    """
    if asym_pct is None or not math.isfinite(float(asym_pct)):
        return {
            "screen": "缺测",
            "quick_level": "unknown",
            "purpose": "unmeasured",
            "method": method,
            "review_threshold_pct": 10.0,
            "hold_threshold_pct": 15.0,
        }
    gap = abs(float(asym_pct))
    if gap > 15.0:
        return {
            "screen": "限制",
            "quick_level": "red",
            "purpose": "protective_hold",
            "method": method,
            "review_threshold_pct": 10.0,
            "hold_threshold_pct": 15.0,
        }
    if gap >= 10.0:
        return {
            "screen": "复核",
            "quick_level": "yellow",
            "purpose": "training_review",
            "method": method,
            "review_threshold_pct": 10.0,
            "hold_threshold_pct": 15.0,
        }
    return {
        "screen": "通过",
        "quick_level": "green",
        "purpose": "within_regular",
        "method": method,
        "review_threshold_pct": 10.0,
        "hold_threshold_pct": 15.0,
    }


def auto_segment_jump(
    fz_tot: np.ndarray,
    fs: float,
    *,
    t_s: np.ndarray | None = None,
    proto_kind: str = "CMJ",
    bw_override_n: float | None = None,
    min_flight_s: float = 0.12,
    g_accel: float = 9.80665,
) -> dict[str, Any]:
    """
    Unified deterministic automatic jump event segmentation shared by Lab (waveform_engine)
    and Quick Gateway (Trial) when operating on the same preprocessed force stream.
    """
    f_arr = np.asarray(fz_tot, dtype=np.float64).ravel()
    n = f_arr.size
    dt = 1.0 / float(fs)
    ts = np.asarray(t_s, dtype=np.float64).ravel() if t_s is not None else (np.arange(n, dtype=np.float64) * dt)

    min_fl_pts = max(8, int(round(min_flight_s * fs)))
    closed_flights = [(a, b) for a, b in runs_bool(f_arr < 20.0, min_fl_pts) if b < n]
    if closed_flights:
        idx_to, idx_land = max(closed_flights, key=lambda pair: pair[1] - pair[0])
        flight_found = True
    else:
        idx_to, idx_land = int(0.5 * n), int(0.8 * n)
        flight_found = False

    quiet_n = min(int(round(0.35 * fs)), max(25, n // 6))
    q_start, q_end = 0, min(n, quiet_n)
    first_seg = f_arr[q_start:q_end]
    first_sd = float(np.std(first_seg, ddof=1)) if first_seg.size > 1 else 1.5
    if (first_sd > 12.0 or float(np.mean(first_seg)) < 180.0) and idx_to > quiet_n + 20:
        win_q = min(int(round(0.30 * fs)), max(25, idx_to // 3))
        stride_q = max(1, int(round(0.01 * fs)))
        best_sd = float("inf")
        for s in range(0, idx_to - win_q + 1, stride_q):
            seg = f_arr[s : s + win_q]
            if float(np.mean(seg)) < 180.0:
                continue
            sd = float(np.std(seg, ddof=1)) if seg.size > 1 else 0.0
            if sd < best_sd:
                best_sd = sd
                q_start, q_end = s, s + win_q
        quiet_n = q_end - q_start

    quiet_seg = f_arr[q_start:q_end]
    rest_n = float(np.mean(quiet_seg)) if quiet_seg.size else 0.0
    sigma_quiet = float(np.std(quiet_seg, ddof=1)) if quiet_seg.size > 1 else 1.5
    bw_n = float(bw_override_n) if (bw_override_n is not None and bw_override_n > 0) else rest_n

    thresh = max(15.0, 5.0 * sigma_quiet)
    search_start = q_end if q_start == 0 else (q_start + quiet_n // 2)
    stable = runs_bool(np.abs(f_arr[:idx_to] - rest_n) <= max(32.0, 0.045 * max(rest_n, 1.0)), max(10, int(round(0.35 * fs))))
    if len(stable) >= 2 and stable[-1][0] > q_end:
        sa, sb = stable[-1]
        search_start = max(search_start, sa + (sb - sa) // 2)

    search_end = max(search_start + 1, idx_to - int(round(0.08 * fs)))
    win_sus = max(5, int(round(0.020 * fs)))
    found_onset = False
    raw_cross_idx = search_start
    for i in range(search_start, max(search_start, search_end - win_sus + 1)):
        if np.all(np.abs(f_arr[i : i + win_sus] - rest_n) > thresh):
            raw_cross_idx = i
            found_onset = True
            break
    if not found_onset:
        soft_thresh = max(10.0, 3.0 * sigma_quiet)
        for i in range(search_start, max(search_start, idx_to - win_sus + 1)):
            if np.all(np.abs(f_arr[i : i + win_sus] - rest_n) > soft_thresh):
                raw_cross_idx = i
                found_onset = True
                break
    backtrack_pts = int(round(0.025 * fs))
    min_onset = max(1, q_start + quiet_n // 2) if flight_found else 1
    idx_onset = max(min_onset, raw_cross_idx - backtrack_pts) if found_onset else max(1, idx_to // 3)

    if proto_kind == "SJ" or idx_to <= idx_onset + 3 or bw_n <= 0:
        idx_unw_end = idx_onset
        idx_brake_end = idx_onset
        vel = np.zeros(max(1, idx_to - idx_onset + 1), dtype=np.float64)
        disp = np.zeros_like(vel)
    else:
        bw_kg = bw_n / g_accel
        seg_f = f_arr[idx_onset : idx_to + 1]
        seg_t = ts[idx_onset : idx_to + 1]
        acc = (seg_f - bw_n) / bw_kg
        vel = cumulative_integrate(acc, t_s=seg_t, dt=dt)
        disp = cumulative_integrate(vel, t_s=seg_t, dt=dt)
        rel_min_v = int(np.argmin(vel))
        rel_brake_end = int(np.argmin(disp))
        if rel_min_v < 1 or rel_min_v >= len(vel) - 2:
            rel_min_v = max(1, len(vel) // 3)
        if rel_brake_end <= rel_min_v or rel_brake_end >= len(vel) - 1:
            cross = np.flatnonzero(vel[rel_min_v + 1 :] >= 0.0)
            rel_brake_end = (rel_min_v + 1 + int(cross[0])) if cross.size else min(len(vel) - 2, (len(vel) + rel_min_v) // 2)
        idx_unw_end = idx_onset + rel_min_v
        idx_brake_end = idx_onset + rel_brake_end

    gap_active = detect_timestamp_gaps(ts if t_s is not None else None, fs, idx_onset, idx_land)
    return {
        "flight_found": flight_found,
        "found_onset": found_onset,
        "q_start": int(q_start),
        "q_end": int(q_end),
        "rest_n": rest_n,
        "bw_n": bw_n,
        "sigma_quiet_n": sigma_quiet,
        "onset_threshold_n": thresh,
        "idx_onset": int(idx_onset),
        "idx_unw_end": int(idx_unw_end),
        "idx_brake_end": int(idx_brake_end),
        "idx_to": int(idx_to),
        "idx_land": int(idx_land),
        "vel": vel,
        "disp": disp,
        "gap_info": gap_active,
        "algorithm_version": SIGNAL_ALGORITHM_VERSION,
    }

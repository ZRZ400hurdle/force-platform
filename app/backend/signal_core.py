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
) -> dict[str, float | None]:
    """
    Unified max-normalized bilateral asymmetry & Limb Symmetry Index (LSI):
      asym_pct        = |L - R| / max(L, R) * 100%
      signed_asym_pct = (L - R) / max(L, R) * 100%  (+ means Left > Right / Right weaker)
      lsi_pct         = min(L, R) / max(L, R) * 100%
      left_pct        = L / (L + R) * 100%
      right_pct       = R / (L + R) * 100%

    Strictly preserves `lsi_pct + asym_pct == 100.0` so coach cards, radar charts, and
    lab tables never contradict each other.
    """
    empty: dict[str, float | None] = {
        "left": None,
        "right": None,
        "left_pct": None,
        "right_pct": None,
        "asym_pct": None,
        "signed_asym_pct": None,
        "lsi_pct": None,
    }
    if left_val is None or right_val is None:
        return empty
    l_f = float(left_val)
    r_f = float(right_val)
    if not (math.isfinite(l_f) and math.isfinite(r_f)):
        return empty
    hi = max(l_f, r_f)
    lo = min(l_f, r_f)
    if hi <= 1e-9 or l_f < 0.0 or r_f < 0.0:
        return {
            **empty,
            "left": round(l_f, 4) if math.isfinite(l_f) else None,
            "right": round(r_f, 4) if math.isfinite(r_f) else None,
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
    return {
        "left": l_f,
        "right": r_f,
        "left_pct": left_pct,
        "right_pct": right_pct,
        "asym_pct": asym_pct,
        "signed_asym_pct": signed_pct,
        "lsi_pct": lsi_pct,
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

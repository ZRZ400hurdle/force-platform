"""
Channel B: 1000Hz Dual-Plate Vertical Ground Reaction Force Fz(t) Engine.
Provides:
1. Quiet-standing baseline calibration (BW_N & sigma_quiet)
2. Exact biomechanical phase segmentation (Quiet -> Unweighting -> Braking -> Propulsive -> Flight -> Landing/TTS)
3. Impulse-momentum integration for center-of-mass velocity v(t) and jump height H_imp
4. Dirty-data waveform checks (SJ pre-dip cheat detection, TTS 500ms stability verification)
5. Lab Pro: Bilateral Multifractal Cross-Correlation & Asymmetry (RB-YMFDXA / MBDI) using true NumPy/SciPy detrended fluctuation cross-analysis
6. Biomechanically realistic synthetic 1000Hz dual-plate waveform generator for offline calibration & PB comparison
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy.integrate import trapezoid

from .constants import G_ACCEL
from .reliability_stats import build_model_governance
from .signal_core import (
    SIGNAL_ALGORITHM_VERSION,
    auto_segment_jump,
    auto_tare_dual_plate,
    compute_bilateral_asymmetry,
    compute_fixed_window_rfd,
    compute_tts_stability,
    compute_window_impulses,
    cumulative_integrate,
    detect_cmj_action_cues,
    detect_timestamp_gaps,
    integrate_series,
    runs_bool,
)


def _moving_average(arr: np.ndarray, window: int) -> np.ndarray:
    if window <= 1 or len(arr) < window:
        return arr.copy()
    kernel = np.ones(window, dtype=np.float64) / window
    return np.convolve(arr, kernel, mode="same")


def generate_synthetic_cmj_waveform(
    bw_kg: float,
    cmj_h_cm: float,
    cmj_pf_bw: float,
    cmj_ttt_ms: float,
    asym_ecc_pct: float = 4.0,
    asym_con_pct: float = 3.0,
    tts_ms: float = 950.0,
    land_pf_bw: float = 3.6,
    micro_phase_lag_ms: float = 0.0,
    fs: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """
    Generate a physically consistent 1000Hz dual-plate CMJ + Landing Fz_L(t), Fz_R(t) sequence.
    Impulse conservation is enforced so net propulsive + braking impulse equals m * v_to,
    where v_to = sqrt(2 * g * H).
    """
    rng = np.random.default_rng(seed)
    bw_n = bw_kg * G_ACCEL
    h_m = max(0.15, cmj_h_cm / 100.0)
    v_to = math.sqrt(2.0 * G_ACCEL * h_m)
    flight_s = 2.0 * v_to / G_ACCEL
    ttt_s = max(0.45, cmj_ttt_ms / 1000.0)

    quiet_s = 0.60
    landing_s = max(1.80, (tts_ms / 1000.0) + 0.65)
    total_s = quiet_s + ttt_s + flight_s + landing_s
    n_samples = int(round(total_s * fs))
    t = np.arange(n_samples, dtype=np.float64) / fs

    fz = np.full(n_samples, bw_n, dtype=np.float64)

    # Phase boundaries relative to quiet_s
    t_onset = quiet_s
    t_unw_end = t_onset + 0.34 * ttt_s
    t_brake_end = t_onset + 0.64 * ttt_s
    t_to = t_onset + ttt_s
    t_land = t_to + flight_s

    # 1. Unweighting trough (negative net force)
    idx_unw = (t >= t_onset) & (t < t_unw_end)
    tau_u = (t[idx_unw] - t_onset) / max(1e-6, t_unw_end - t_onset)
    unw_depth = min(0.58, 0.32 + 0.00025 * cmj_ttt_ms) * bw_n
    fz[idx_unw] = bw_n - unw_depth * np.sin(np.pi * tau_u) ** 1.35

    # Compute exact unweighting negative impulse so braking cancels downward velocity
    dt = 1.0 / fs
    imp_unw = float(np.sum((fz[idx_unw] - bw_n) * dt))  # negative
    # Target net impulse over (braking + propulsive) = -imp_unw + bw_kg * v_to
    target_pos_imp = (-imp_unw) + bw_kg * v_to

    # 2. Braking + Propulsive smooth bimodal force profile, strictly conserving takeoff velocity
    idx_bp = (t >= t_unw_end) & (t < t_to)
    bp_indices = np.where(idx_bp)[0]
    tau_bp = (t[idx_bp] - t_unw_end) / max(1e-6, t_to - t_unw_end)
    peak_ecc = np.exp(-0.5 * ((tau_bp - 0.34) / 0.19) ** 2)
    peak_con = np.exp(-0.5 * ((tau_bp - 0.72) / 0.17) ** 2)
    shape_bp = 0.85 * peak_ecc + 1.05 * peak_con
    taper_end = np.clip((1.0 - tau_bp) / 0.10, 0.0, 1.0) ** 0.8
    taper_start = np.clip(tau_bp / 0.07, 0.0, 1.0) ** 0.75
    net_shape = shape_bp * taper_end * taper_start

    # Pre-account for final 14ms smooth ramp from BW_N down to 0N at exact takeoff
    n_drop = min(14, bp_indices.size)
    base_curve = np.full(bp_indices.size, bw_n, dtype=np.float64)
    if n_drop > 3:
        base_curve[-n_drop:] = bw_n * np.linspace(1.0, 0.02, n_drop)
        net_shape[-n_drop:] = 0.0
    # Negative impulse lost during the final 14ms unloading below BW_N
    tail_loss_imp = float(np.sum((base_curve - bw_n) * dt))  # negative
    required_net_imp = target_pos_imp - tail_loss_imp

    raw_imp = float(np.sum(net_shape * dt))
    if raw_imp > 1e-6:
        scale = required_net_imp / raw_imp
        fz_bp = base_curve + net_shape * scale
        desired_pf = max(1.7, cmj_pf_bw) * bw_n
        cur_pf = float(np.max(fz_bp))
        if cur_pf > bw_n:
            # Blend exponent power to tune peak-to-mean ratio while keeping exact impulse conservation
            gamma_pow = np.clip((desired_pf - bw_n) / max(1e-3, cur_pf - bw_n), 0.75, 1.45)
            shaped = np.power(np.maximum(0.0, net_shape), gamma_pow)
            shaped_imp = float(np.sum(shaped * dt))
            if shaped_imp > 1e-6:
                fz_bp = base_curve + shaped * (required_net_imp / shaped_imp)
        fz[idx_bp] = fz_bp

    # 3. Flight phase (zero force + tiny sensor floor)
    idx_fl = (t >= t_to) & (t < t_land)
    fz[idx_fl] = 0.0

    # 4. Landing impact spike + damped oscillation converging within tts_ms
    idx_ld = t >= t_land
    tau_ld = t[idx_ld] - t_land
    impact_peak = max(2.2, land_pf_bw) * bw_n
    # Sharp forefoot/heel impact transient (first 70ms)
    impact_pulse = (impact_peak - bw_n) * np.exp(-0.5 * ((tau_ld - 0.042) / 0.024) ** 2)
    # Damped postural sway whose envelope enters +/- 5% BW right around tts_ms
    tts_s = max(0.45, tts_ms / 1000.0)
    # Solve decay constant k so 0.42 * exp(-k * tts_s) = 0.045 -> k = ln(0.42/0.045)/tts_s
    decay_k = math.log(0.42 / 0.045) / tts_s
    sway = 0.42 * bw_n * np.exp(-decay_k * tau_ld) * np.cos(2.0 * np.pi * 4.2 * tau_ld - 0.6)
    fz[idx_ld] = np.maximum(0.0, bw_n + impact_pulse + sway)

    # Split into Left and Right plates with phase-specific asymmetry + independent dual-plate sensor noise
    split_left = np.full(n_samples, 0.50, dtype=np.float64)
    ecc_shift = np.clip(asym_ecc_pct / 200.0, -0.22, 0.22)
    con_shift = np.clip(asym_con_pct / 200.0, -0.22, 0.22)

    idx_ecc_part = (t >= t_unw_end) & (t < t_brake_end)
    idx_con_part = (t >= t_brake_end) & (t < t_to)
    split_left[idx_ecc_part] = 0.50 + ecc_shift
    split_left[idx_con_part] = 0.50 + con_shift
    split_left[idx_ld] = 0.50 + 0.85 * ecc_shift * np.exp(-1.5 * tau_ld)
    split_left = _moving_average(split_left, 35)

    fz_l = fz * split_left
    fz_r = fz * (1.0 - split_left)

    # Inject subtle cross-scale neuromuscular micro-lag & multifractal tremor when requested
    if abs(micro_phase_lag_ms) > 0.5:
        lag_samples = int(round(micro_phase_lag_ms * fs / 1000.0))
        if lag_samples != 0:
            shifted = np.roll(fz_r, lag_samples)
            if lag_samples > 0:
                shifted[:lag_samples] = fz_r[0]
            else:
                shifted[lag_samples:] = fz_r[-1]
            active_mask = ((t >= t_onset) & (t < t_to)) | (t >= t_land)
            fz_r[active_mask] = shifted[active_mask]
            # Add high-frequency bilateral tremor burst (18-32 Hz) on weak leg during braking
            burst = 0.036 * bw_n * np.sin(2.0 * np.pi * 24.0 * t) * np.sin(2.0 * np.pi * 6.5 * t)
            fz_r[idx_ecc_part] = np.maximum(0.0, fz_r[idx_ecc_part] + burst[idx_ecc_part])
            fz_l[idx_ecc_part] = np.maximum(0.0, fz_l[idx_ecc_part] - 0.3 * burst[idx_ecc_part])

    # Independent load-cell sensor noise per plate (~1.1 N std in quiet, ~0.2 N in flight)
    noise_l = rng.normal(0.0, 1.1, size=n_samples)
    noise_r = rng.normal(0.0, 1.1, size=n_samples)
    noise_l[idx_fl] = rng.normal(0.0, 0.2, size=int(np.sum(idx_fl)))
    noise_r[idx_fl] = rng.normal(0.0, 0.2, size=int(np.sum(idx_fl)))
    fz_l = np.maximum(0.0, fz_l + noise_l)
    fz_r = np.maximum(0.0, fz_r + noise_r)

    return {
        "fs": fs,
        "t": t,
        "fz_l": fz_l,
        "fz_r": fz_r,
        "fz_total": fz_l + fz_r,
    }


def analyze_cmj_waveform(
    fz_l: np.ndarray,
    fz_r: np.ndarray,
    fs: int | float = 1000,
    test_type: str = "CMJ",
    is_prefiltered: bool = True,
    t_s: np.ndarray | None = None,
    clock_sync_verified: bool = False,
) -> dict[str, Any]:
    """
    Channel B deterministic signal processing on dual-plate vertical GRF:
    - Quiet-standing baseline calibration (first 350ms or auto-quietest 300ms window)
    - Unified onset detection (first sustained 20ms deviation > max(5*sigma_quiet, 15N) + 25ms backtrack)
    - Center-of-mass acceleration a(t) = (Fz - BW)/m -> trapezoidal v(t) & displacement s(t)
    - Exact phase slicing: Quiet, Unweighting, Eccentric Braking, Concentric Propulsive, Flight, Landing/TTS
    - Bilateral phase-specific impulse asymmetry (gross primary + explicit net equal-BW & plate-quiet)
    - RB-YMFDXA / MBDI bilateral multifractal cross-correlation diagnostics
    """
    fz_l = np.asarray(fz_l, dtype=np.float64)
    fz_r = np.asarray(fz_r, dtype=np.float64)
    if not (math.isfinite(fs) and fs >= 50) or fz_l.ndim != 1 or fz_r.ndim != 1 or not np.isfinite(fz_l).all() or not np.isfinite(fz_r).all():
        raise ValueError("波形必须为有限数值的一维数组，采样率须 ≥ 50 Hz。")
    if fz_l.size != fz_r.size or fz_l.size < max(64, int(0.8 * fs)):
        raise ValueError("双侧力台波形长度不一致或采样时长不足 0.8s。")
    tt_norm = str(test_type or "CMJ").strip().upper().replace("_", "-")
    if tt_norm in ("CMJ", "DL-CMJ", "CMJA"):
        proto_kind = "CMJ"
    elif tt_norm in ("SJ", "SJA"):
        proto_kind = "SJ"
    else:
        raise ValueError(f"通道 B 跳跃波形解析不支持动作类型 {test_type!r}。")

    n = fz_l.size
    dt = 1.0 / float(fs)
    if t_s is not None:
        t = np.asarray(t_s, dtype=np.float64).ravel()
        if t.size != n or not np.isfinite(t).all() or np.any(np.diff(t) <= 0.0):
            raise ValueError("波形时间轴长度不匹配或未严格递增。")
        has_explicit_t = True
    else:
        t = np.arange(n, dtype=np.float64) * dt
        has_explicit_t = False

    min_fl_samples = int(round(0.12 * fs))
    fz_l, fz_r, fz_tot, zero_offset_n, zero_offset_l_n, zero_offset_r_n = auto_tare_dual_plate(
        fz_l, fz_r, float(fs), min_unloaded_s=0.12, min_corr_n=1.5
    )

    seg = auto_segment_jump(
        fz_tot,
        float(fs),
        t_s=t if has_explicit_t else None,
        proto_kind=proto_kind,
        min_flight_s=0.12,
        g_accel=G_ACCEL,
    )
    q_start, q_end = seg["q_start"], seg["q_end"]
    bw_n = seg["bw_n"]
    sigma_quiet = seg["sigma_quiet_n"]
    thresh = seg["onset_threshold_n"]
    bw_kg = bw_n / G_ACCEL
    if bw_kg < 18.0 or bw_kg > 190.0:
        raise ValueError(f"静立基线校准体重异常 ({bw_kg:.1f} kg)，请检查传感器归零或单位是否为牛顿(N)。")

    idx_to = seg["idx_to"]
    idx_land = seg["idx_land"]
    quiet_n = q_end - q_start
    if not seg["flight_found"] or idx_to < q_start + quiet_n // 2 or (idx_land - idx_to) < min_fl_samples:
        raise ValueError("未检测到有效腾空阶段（连续 Fz < 20N 时长需 ≥ 120ms）。")
    if not seg["found_onset"]:
        raise ValueError("未检测到有效起跳发力起点，请核对静立基线与起跳段。")

    idx_onset = seg["idx_onset"]
    flight_time_s = float(t[idx_land] - t[idx_to])

    # SJ Pre-Dip Dirty Data Check
    initial = fz_tot[idx_onset:idx_to]
    drive = np.flatnonzero(initial > bw_n + thresh)
    pre_dip_slice = initial[: int(drive[0]) + 1] if drive.size else initial
    dip_runs = runs_bool(pre_dip_slice < (bw_n - max(5.0 * sigma_quiet, 0.05 * bw_n)), max(3, int(round(0.008 * fs))))
    pre_dip_n = float(bw_n - np.min(pre_dip_slice)) if pre_dip_slice.size else 0.0
    pre_dip_pct_bw = max(0.0, (pre_dip_n / bw_n) * 100.0)
    sj_cheat_flag = (proto_kind == "SJ") and (pre_dip_pct_bw > 5.0 or bool(dip_runs))

    # 4. Impulse-Momentum integration from idx_onset to idx_to using real timestamps
    seg_fz = fz_tot[idx_onset : idx_to + 1]
    seg_t = t[idx_onset : idx_to + 1]
    acc = (seg_fz - bw_n) / bw_kg
    vel = cumulative_integrate(acc, t_s=seg_t if has_explicit_t else None, dt=dt)
    disp = cumulative_integrate(vel, t_s=seg_t if has_explicit_t else None, dt=dt)

    v_takeoff = float(vel[-1])
    h_imp_m = max(0.0, (v_takeoff ** 2) / (2.0 * G_ACCEL)) if v_takeoff > 0 else 0.0
    h_ft_m = (G_ACCEL * (flight_time_s ** 2)) / 8.0
    gap_info = seg["gap_info"]
    if gap_info["has_gap"]:
        primary_h_method = "ft"
        height_fallback_reason = "TIMESTAMP_GAP_IN_CONTACT"
        h_cmj_m = h_ft_m
    elif 0.5 * h_ft_m <= h_imp_m <= 1.35 * h_ft_m:
        primary_h_method = "impulse"
        height_fallback_reason = None
        h_cmj_m = h_imp_m
    else:
        primary_h_method = "ft"
        height_fallback_reason = "IMPULSE_DRIFT_OUTSIDE_FLIGHT_BOUNDS"
        h_cmj_m = h_ft_m

    # 5. Exact biomechanical phase boundaries
    rel_min_v = int(np.argmin(vel))
    idx_unw_end = idx_onset + rel_min_v
    rel_brake_end = int(np.argmin(disp))
    if proto_kind == "CMJ" and (rel_min_v == 0 or rel_brake_end <= rel_min_v or rel_brake_end >= len(vel) - 1):
        raise ValueError("无法确定 CMJ 减速与向心分界，检查静立基线和动作类型。")
    if proto_kind == "SJ":
        rel_brake_end = rel_min_v = 0
        idx_unw_end = idx_onset
    idx_brake_end = idx_onset + rel_brake_end
    if idx_brake_end >= idx_to:
        raise ValueError("向心推进阶段为空，请核对动作波形。")

    ttt_s = float(t[idx_to] - t[idx_onset])
    unw_ms = float(t[idx_unw_end] - t[idx_onset]) * 1000.0
    brake_ms = float(t[idx_brake_end] - t[idx_unw_end]) * 1000.0
    prop_ms = float(t[idx_to] - t[idx_brake_end]) * 1000.0

    # Peak force & Eccentric braking mean power
    pf_total = float(np.max(fz_tot[idx_brake_end:idx_to]))
    pf_rel_bw = pf_total / bw_n
    brake_slice = slice(rel_min_v, max(rel_min_v + 1, rel_brake_end))
    ecc_power_w = np.abs(seg_fz[brake_slice] * vel[brake_slice])
    ecc_mean_power_w_kg = float(np.mean(ecc_power_w) / bw_kg) if ecc_power_w.size else 0.0
    cmj_depth_cm = abs(float(np.min(disp))) * 100.0

    # Braking & Propulsive impulses (Gross primary + explicit Net Equal-BW & Net Plate-Quiet)
    t_opt = t if has_explicit_t else None
    brake_imp = (
        compute_window_impulses(
            fz_l, fz_r, idx_unw_end, idx_brake_end, t_s=t_opt, dt=dt, bw_n=bw_n, q_start=q_start, q_end=q_end
        )
        if proto_kind == "CMJ"
        else compute_window_impulses(None, None, 0, 0)
    )
    prop_imp = compute_window_impulses(
        fz_l, fz_r, idx_brake_end, idx_to, t_s=t_opt, dt=dt, bw_n=bw_n, q_start=q_start, q_end=q_end
    )
    imp_brake_net_q_l = brake_imp["net_plate_quiet_mean"]["left"] or 0.0
    imp_brake_net_q_r = brake_imp["net_plate_quiet_mean"]["right"] or 0.0

    # Signed integrals include the sub-BW force just before takeoff. Interpolate
    # fractional sample boundaries to keep P1 + P2 equal to the whole phase.
    concentric = seg_fz[rel_brake_end:] - bw_n
    con_t_rel = t[idx_brake_end : idx_to + 1] - t[idx_brake_end]
    power = seg_fz * vel / bw_kg
    con_power = power[rel_brake_end:]

    def impulse_to_s(end_s: float) -> float:
        if con_t_rel.size < 2 or end_s <= 0.0:
            return 0.0
        mask_in = con_t_rel < end_s
        ts_sub = np.append(con_t_rel[mask_in], end_s)
        ys_sub = np.interp(ts_sub, con_t_rel, concentric)
        return float(trapezoid(ys_sub, x=ts_sub))

    total = integrate_series(concentric, t_s=t[idx_brake_end : idx_to + 1] if has_explicit_t else None, dt=dt)
    p1 = impulse_to_s(float(con_t_rel[-1]) / 2.0) if con_t_rel.size >= 2 else total * 0.5
    fv0 = float(seg_fz[rel_brake_end])
    ecc = seg_fz[: rel_brake_end + 1]
    net_brake = imp_brake_net_q_l + imp_brake_net_q_r

    rfd_br = compute_fixed_window_rfd(fz_tot, idx_unw_end, idx_brake_end, float(fs), windows_ms=(50, 100, 150), t_s=t_opt)
    rfd_pr = compute_fixed_window_rfd(fz_tot, idx_brake_end, idx_to, float(fs), windows_ms=(50, 100, 150), t_s=t_opt)

    cmj_metrics = {}
    if proto_kind == "CMJ":
        con_100_ok = (prop_ms + 1e-9 >= 100.0) and (rfd_pr["reasons"].get("rfd_0_100_n_s") != "TIMESTAMP_GAP_IN_WINDOW")
        depth_m = (cmj_depth_cm / 100.0) if cmj_depth_cm else 0.0
        ecc_range_stiff = (float(np.ptp(ecc)) / depth_m) if depth_m > 0 else None
        vald_stiff = (float(pf_total) / depth_m) if depth_m > 0 else None
        cmj_metrics = {
            "cmj_p1_ns": round(p1, 5),
            "cmj_p2_ns": round(total - p1, 5),
            "cmj_con_impulse_ns": round(total, 5),
            "cmj_braking_net_ns": round(net_brake, 5),
            "cmj_con_impulse_100ms_ns": round(impulse_to_s(0.10), 5) if con_100_ok else None,
            "cmj_con_rpd_100ms_w_s_kg": (
                float((np.interp(0.10, con_t_rel, con_power) - con_power[0]) / 0.10)
                if con_100_ok and con_t_rel.size >= 2
                else None
            ),
            "cmj_fv0_n": fv0,
            "cmj_fv0_n_kg": fv0 / bw_kg,
            "cmj_epf_bw": float(np.max(ecc)) / bw_n,
            "cmj_peak_power_w_kg": float(np.max(con_power)),
            "cmj_ecc_peak_power_w_kg": float(np.max(np.abs(power[: rel_brake_end + 1]))),
            "cmj_edrfd_n_s_kg": float((fv0 - seg_fz[rel_min_v]) / (brake_ms / 1000.0) / bw_kg) if brake_ms > 0 else None,
            "cmj_ecc_rfd_50_n_s": round(rfd_br["rfd_0_50_n_s"], 1) if rfd_br.get("rfd_0_50_n_s") is not None else None,
            "cmj_ecc_rfd_100_n_s": round(rfd_br["rfd_0_100_n_s"], 1) if rfd_br["rfd_0_100_n_s"] is not None else None,
            "cmj_ecc_rfd_150_n_s": round(rfd_br["rfd_0_150_n_s"], 1) if rfd_br.get("rfd_0_150_n_s") is not None else None,
            "cmj_con_rfd_50_n_s": round(rfd_pr["rfd_0_50_n_s"], 1) if rfd_pr.get("rfd_0_50_n_s") is not None else None,
            "cmj_con_rfd_100_n_s": round(rfd_pr["rfd_0_100_n_s"], 1) if rfd_pr["rfd_0_100_n_s"] is not None else None,
            "cmj_con_rfd_150_n_s": round(rfd_pr["rfd_0_150_n_s"], 1) if rfd_pr.get("rfd_0_150_n_s") is not None else None,
            "cmj_ecc_rfd_100_reason": rfd_br["reasons"].get("rfd_0_100_n_s"),
            "cmj_con_rfd_100_reason": rfd_pr["reasons"].get("rfd_0_100_n_s"),
            "cmj_ecc_duration_s": float(t[idx_brake_end] - t[idx_onset]),
            "cmj_ecc_peak_velocity_m_s": abs(float(vel[rel_min_v])),
            "cmj_ecc_mean_force_n": float(np.mean(ecc)),
            # V05: Preserve legacy project eccentric-range stiffness under dedicated name + alias,
            # AND provide distinct VALD ForceDecks Technical Glossary v2.0 stiffness (Concentric PF / depth).
            "cmj_stiffness_n_m": ecc_range_stiff,
            "cmj_ecc_range_stiffness_n_m": ecc_range_stiff,
            "cmj_vald_stiffness_n_m": vald_stiff,
        }

    brake_asym_obj = brake_imp["gross"]
    prop_asym_obj = prop_imp["gross"]
    brake_net_eq_obj = brake_imp["net_equal_half_bw"]
    brake_net_q_obj = brake_imp["net_plate_quiet_mean"]
    prop_net_eq_obj = prop_imp["net_equal_half_bw"]
    prop_net_q_obj = prop_imp["net_plate_quiet_mean"]

    asym_ecc_signed = float(brake_asym_obj["signed_asym_pct"]) if brake_asym_obj["signed_asym_pct"] is not None else None
    asym_con_signed = float(prop_asym_obj["signed_asym_pct"]) if prop_asym_obj["signed_asym_pct"] is not None else None
    asym_ecc_net_eq = float(brake_net_eq_obj["signed_asym_pct"]) if brake_net_eq_obj["signed_asym_pct"] is not None else None
    asym_ecc_net_q = float(brake_net_q_obj["signed_asym_pct"]) if brake_net_q_obj["signed_asym_pct"] is not None else None
    asym_con_net_eq = float(prop_net_eq_obj["signed_asym_pct"]) if prop_net_eq_obj["signed_asym_pct"] is not None else None

    def _fmt_bil(obj: dict[str, Any]) -> dict[str, Any]:
        return {
            "left": round(obj["left"], 4) if obj.get("left") is not None else None,
            "right": round(obj["right"], 4) if obj.get("right") is not None else None,
            "left_pct": round(obj["left_pct"], 1) if obj.get("left_pct") is not None else None,
            "right_pct": round(obj["right_pct"], 1) if obj.get("right_pct") is not None else None,
            "asym_pct": round(obj["asym_pct"], 1) if obj.get("asym_pct") is not None else None,
            "signed_asym_pct": round(obj["signed_asym_pct"], 2) if obj.get("signed_asym_pct") is not None else None,
            "lsi_pct": round(obj["lsi_pct"], 1) if obj.get("lsi_pct") is not None else None,
            "baseline_mode": obj.get("baseline_mode"),
            "status": obj.get("status", "valid"),
            "reason": obj.get("reason"),
        }

    # Independent per-plate peaks in braking & propulsion (immune to 5-15 ms micro phase lag)
    bpf_l = float(np.max(fz_l[idx_unw_end : idx_brake_end + 1]))
    bpf_r = float(np.max(fz_r[idx_unw_end : idx_brake_end + 1]))
    vel_prop = np.maximum(0.0, vel[rel_brake_end:])
    pp_l = float(np.max(fz_l[idx_brake_end : idx_to + 1] * vel_prop))
    pp_r = float(np.max(fz_r[idx_brake_end : idx_to + 1] * vel_prop))
    quiet_bal = compute_bilateral_asymmetry(float(np.mean(fz_l[q_start:q_end])), float(np.mean(fz_r[q_start:q_end])))

    bilateral_partner = {
        "braking_impulse": _fmt_bil(brake_asym_obj),
        "braking_net_impulse": _fmt_bil(brake_net_eq_obj),
        "braking_net_plate_quiet_impulse": _fmt_bil(brake_net_q_obj),
        "braking_peak_force": _fmt_bil(compute_bilateral_asymmetry(bpf_l, bpf_r)),
        "propulsive_peak_power": _fmt_bil(compute_bilateral_asymmetry(pp_l, pp_r)),
        "concentric_impulse": _fmt_bil(prop_asym_obj),
        "concentric_net_impulse": _fmt_bil(prop_net_eq_obj),
        "concentric_net_plate_quiet_impulse": _fmt_bil(prop_net_q_obj),
        "quiet_standing": _fmt_bil(quiet_bal),
    }

    # 6. Landing Impact & Noise-Tolerant TTS Stabilization ([0.95*BW, 1.05*BW] sustained for 500ms)
    land_seg = fz_tot[idx_land:]
    land_l = fz_l[idx_land:]
    land_r = fz_r[idx_land:]
    land_pf = float(np.max(land_seg[: min(int(round(0.4 * fs)) + 1, land_seg.size)])) if land_seg.size else None
    land_pf_bw = (land_pf / bw_n) if land_pf is not None else None
    imp_land_w = min(int(round(0.25 * fs)) + 1, land_seg.size)
    if imp_land_w > 1:
        imp_land_l = float(trapezoid(land_l[:imp_land_w], dx=dt))
        imp_land_r = float(trapezoid(land_r[:imp_land_w], dx=dt))
        asym_land_signed = compute_bilateral_asymmetry(imp_land_l, imp_land_r)["signed_asym_pct"]
    else:
        asym_land_signed = None

    rel_tts_idx, tts_s_val, _ = compute_tts_stability(land_seg, bw_n, fs, hold_s=0.50)
    if rel_tts_idx is not None and tts_s_val is not None:
        tts_ms: float | None = float(tts_s_val * 1000.0)
        tts_stable_end = True
    else:
        tts_ms = None
        tts_stable_end = False

    action_cues = (
        detect_cmj_action_cues(
            fz_tot, fz_l, fz_r, bw_n, fs,
            idx_onset=idx_onset, idx_unw_end=idx_unw_end, idx_brake_end=idx_brake_end,
            idx_to=idx_to, idx_land=idx_land,
            h_imp_cm=h_imp_m * 100.0, h_ft_cm=h_ft_m * 100.0,
        )
        if proto_kind == "CMJ"
        else []
    )

    # 7. Lab Pro: Bilateral Multifractal Detrended Cross-Correlation (RB-YMFDXA / MBDI)
    active_l = fz_l[idx_onset:idx_to]
    active_r = fz_r[idx_onset:idx_to]
    mf_result = compute_bilateral_mfdxa(active_l, active_r, fs=int(round(fs)), clock_sync_verified=clock_sync_verified)

    # Downsample aligned waveform to ~220 points for fast crisp frontend rendering
    t_aligned_ms = (t - t[idx_onset]) * 1000.0
    # Window from -150ms before onset to +min(1600ms after landing, end)
    view_start = max(0, idx_onset - int(0.15 * fs))
    view_end = min(n, idx_land + int(1.40 * fs))
    step = max(1, (view_end - view_start) // 260)
    v_idx = np.arange(view_start, view_end, step)

    # Full-length velocity array (0 before onset, ballistic during flight, 0 after land for plotting)
    vel_full = np.zeros(n, dtype=np.float64)
    vel_full[idx_onset : idx_to + 1] = vel
    if idx_land > idx_to:
        fl_t = t[idx_to:idx_land] - t[idx_to]
        vel_full[idx_to:idx_land] = v_takeoff - G_ACCEL * fl_t

    return {
        "fs": fs,
        "is_prefiltered": bool(is_prefiltered),
        "algorithm_version": SIGNAL_ALGORITHM_VERSION,
        "segmentation": {
            "source": "auto",
            "has_explicit_timestamps": has_explicit_t,
            "quiet_indices": [int(q_start), int(q_end)],
            "onset_idx": int(idx_onset),
            "braking_start_idx": int(idx_unw_end),
            "braking_end_idx": int(idx_brake_end),
            "takeoff_idx": int(idx_to),
            "landing_idx": int(idx_land),
            "gap_info": gap_info,
        },
        "bilateral_partner": bilateral_partner,
        "calibration": {
            "bw_kg": round(bw_kg, 2),
            "bw_n": round(bw_n, 1),
            "sigma_quiet_n": round(sigma_quiet, 2),
            "onset_threshold_n": round(thresh, 2),
            "zero_offset_n": zero_offset_n,
            "zero_offset_l_n": zero_offset_l_n,
            "zero_offset_r_n": zero_offset_r_n,
            "standing_left_pct": round(quiet_bal["left_pct"], 1) if quiet_bal["left_pct"] is not None else None,
            "standing_right_pct": round(quiet_bal["right_pct"], 1) if quiet_bal["right_pct"] is not None else None,
        },
        "action_cues": action_cues,
        "phases_ms": {
            "onset": 0.0,
            "unweighting_end": round(unw_ms, 1),
            "braking_end": round(unw_ms + brake_ms, 1),
            "takeoff": round(ttt_s * 1000.0, 1),
            "landing": round(float(t[idx_land] - t[idx_onset]) * 1000.0, 1),
            "unweighting_dur": round(unw_ms, 1),
            "braking_dur": round(brake_ms, 1),
            "propulsive_dur": round(prop_ms, 1),
            "flight_dur": round(flight_time_s * 1000.0, 1),
        },
        "extracted_metrics": {
            "cmj_height_method": primary_h_method,
            "cmj_height_fallback_reason": height_fallback_reason,
            "cmj_h_cm": round(h_cmj_m * 100.0, 2),
            "cmj_h_imp_cm": round(h_imp_m * 100.0, 2),
            "cmj_h_ft_cm": h_ft_m * 100.0,
            "cmj_pf_n": round(pf_total, 1),
            "cmj_pf_l_n": round(float(np.max(fz_l[idx_brake_end : idx_to + 1])), 2),
            "cmj_pf_r_n": round(float(np.max(fz_r[idx_brake_end : idx_to + 1])), 2),
            "cmj_pf_bw": round(pf_rel_bw, 2),
            "cmj_ttt_ms": ttt_s * 1000.0,
            **cmj_metrics,
            "cmj_landing_peak_n_kg": (land_pf / bw_kg) if land_pf is not None else None,
            "cmj_rsi_mod": h_cmj_m / ttt_s,
            "cmj_rsi_mod_imp": h_imp_m / ttt_s,
            "cmj_rsi_mod_ft": h_ft_m / ttt_s,
            "cmj_depth_cm": cmj_depth_cm,
            "cmj_ecc_power_w_kg": round(ecc_mean_power_w_kg, 2),
            "cmj_asym_ecc_pct": asym_ecc_signed,
            "cmj_asym_ecc_net_equal_bw_pct": asym_ecc_net_eq,
            "cmj_asym_ecc_net_plate_quiet_pct": asym_ecc_net_q,
            "cmj_asym_con_pct": round(asym_con_signed, 2) if asym_con_signed is not None else None,
            "cmj_asym_con_net_equal_bw_pct": round(asym_con_net_eq, 2) if asym_con_net_eq is not None else None,
            "land_asym_pct": round(asym_land_signed, 2) if asym_land_signed is not None else None,
            "land_pf_bw": round(land_pf_bw, 2) if land_pf_bw is not None else None,
            "tts_30_ms": round(tts_ms, 1) if tts_ms is not None else None,
            "tts_stable_end": tts_stable_end,
            "braking_impulse_ns": round(net_brake, 5),
            "braking_gross_impulse_ns": (
                round((brake_asym_obj["left"] or 0.0) + (brake_asym_obj["right"] or 0.0), 5)
                if brake_asym_obj.get("left") is not None and brake_asym_obj.get("right") is not None
                else None
            ),
            "braking_net_equal_bw_impulse_ns": (
                round((brake_net_eq_obj["left"] or 0.0) + (brake_net_eq_obj["right"] or 0.0), 5)
                if brake_net_eq_obj.get("left") is not None and brake_net_eq_obj.get("right") is not None
                else None
            ),
            "propulsive_impulse_ns": round(total, 5),
            "propulsive_gross_impulse_ns": (
                round((prop_asym_obj["left"] or 0.0) + (prop_asym_obj["right"] or 0.0), 5)
                if prop_asym_obj.get("left") is not None and prop_asym_obj.get("right") is not None
                else None
            ),
        },
        "metric_meta": {
            "cmj_h_cm": {
                "unit": "cm",
                "method": primary_h_method,
                "fallback_reason": height_fallback_reason,
                "source": "waveform",
                "status": "valid" if not gap_info["has_gap"] else "degraded_flight_time",
                "algorithm_version": SIGNAL_ALGORITHM_VERSION,
            },
            "cmj_ecc_range_stiffness_n_m": {
                "contract_id": "cmj_ecc_range_stiffness_n_m",
                "legacy_alias": "cmj_stiffness_n_m",
                "unit": "N/m",
                "formula": "ptp(Fz_ecc) / abs(eccentric_displacement_m)",
                "source": "waveform",
                "algorithm_version": SIGNAL_ALGORITHM_VERSION,
            },
            "cmj_vald_stiffness_n_m": {
                "contract_id": "cmj_vald_stiffness_n_m",
                "unit": "N/m",
                "formula": "concentric_peak_vertical_force_n / abs(eccentric_displacement_m)",
                "source": "waveform",
                "vald_glossary": "ForceDecks Technical Glossary v2.0",
                "algorithm_version": SIGNAL_ALGORITHM_VERSION,
            },
            "cmj_asym_ecc_pct": {
                "unit": "%",
                "method": "gross_impulse",
                "baseline_mode": "zero",
                "phase": "braking",
                "source": "waveform",
                "status": brake_asym_obj.get("status", "valid"),
                "reason": brake_asym_obj.get("reason"),
                "algorithm_version": SIGNAL_ALGORITHM_VERSION,
            },
            "cmj_asym_ecc_net_equal_bw_pct": {
                "unit": "%",
                "method": "net_impulse",
                "baseline_mode": "equal_half_bw",
                "phase": "braking",
                "source": "waveform",
                "status": brake_net_eq_obj.get("status", "valid"),
                "reason": brake_net_eq_obj.get("reason"),
                "algorithm_version": SIGNAL_ALGORITHM_VERSION,
            },
        },
        "dirty_data_checks": {
            "sj_pre_dip_pct_bw": round(pre_dip_pct_bw, 2),
            "sj_cheat_flag": bool(sj_cheat_flag),
            "tts_stable_end": bool(tts_stable_end),
        },
        "multifractal": mf_result,
        "series": {
            "t_ms": [round(float(x), 1) for x in t_aligned_ms[v_idx]],
            "fz_bw": [round(float(x / bw_n), 3) for x in fz_tot[v_idx]],
            "fz_l_bw": [round(float(x / bw_n), 3) for x in fz_l[v_idx]],
            "fz_r_bw": [round(float(x / bw_n), 3) for x in fz_r[v_idx]],
            "vel_ms": [round(float(x), 3) for x in vel_full[v_idx]],
        },
    }


def compute_bilateral_mfdxa(
    fz_l: np.ndarray,
    fz_r: np.ndarray,
    fs: int = 1000,
    *,
    clock_sync_verified: bool = False,
    preprocessing: str = "first_diff_cumsum_linear_detrend",
) -> dict[str, Any]:
    """
    Lab Pro Mathematical Moat:
    Bilateral Multifractal Detrended Cross-Correlation Analysis (RB-YMFDXA / MBDI)
    on dual-plate 1000Hz vertical GRF signals.
    Computes:
      - Scale-dependent detrended cross-correlation coefficient rho_DCCA(s) across micro (<50ms) to macro (>150ms) scales
      - Generalized cross-Hurst exponent H_xy(q) for q in [-4, 4]
      - Multifractal spectrum width Delta_alpha = alpha_max - alpha_min
      - Bilateral Directional Asymmetry Index (MBDI) & Hidden Desynchronization Risk Index (0..100)
    """
    if not (math.isfinite(fs) and fs > 0):
        return {
            "available": False,
            "reason": "采样率无效，无法执行多尺度去趋势互相关分解。",
        }
    x = np.asarray(fz_l, dtype=np.float64)
    y = np.asarray(fz_r, dtype=np.float64)
    if x.ndim != 1 or y.ndim != 1 or x.size != y.size or not (np.all(np.isfinite(x)) and np.all(np.isfinite(y))):
        return {
            "available": False,
            "reason": "双侧波形长度不一致或含非有限数值，跳过多尺度分解。",
        }
    n = x.size
    if n < max(48, int(round(0.12 * fs))):
        return {
            "available": False,
            "reason": "有效主动发力窗口不足 120ms，无法执行多尺度去趋势互相关分解。",
        }

    # First-difference increments (removes deterministic macro-bell trend to expose neuromuscular force fluctuations)
    dx = np.diff(x)
    dy = np.diff(y)
    if float(np.std(dx)) < 1e-6 or float(np.std(dy)) < 1e-6:
        return {
            "available": False,
            "reason": "双侧信号无有效动态力值波动，跳过多重分形分解。",
        }
    # Integrate zero-mean profiles
    prof_x = np.cumsum(dx - np.mean(dx))
    prof_y = np.cumsum(dy - np.mean(dy))
    m = prof_x.size

    # Log-spaced scales from 8ms to min(m//4, 220ms), scaled to actual sampling rate fs
    s_min = max(4, int(round(8.0 * fs / 1000.0)))
    s_cap = max(s_min * 3, int(round(220.0 * fs / 1000.0)))
    s_max = min(m // 2, max(s_min * 2, min(m // 4, s_cap)))
    if s_max <= s_min:
        return {
            "available": False,
            "reason": "有效尺度范围不足，无法拟合广义 Hurst 指数。",
        }
    scales = np.unique(np.round(np.geomspace(s_min, s_max, 12)).astype(int))
    scales = scales[(scales >= s_min) & ((m // scales) >= 2)]
    if scales.size < 4:
        return {
            "available": False,
            "reason": "有效时间尺度不足 4 档，无法稳定拟合多重分形谱。",
        }
    q_vals = np.array([-4.0, -2.0, -1.0, 0.0, 1.0, 2.0, 4.0], dtype=np.float64)

    fq_xy = np.zeros((q_vals.size, scales.size), dtype=np.float64)
    fq_xx = np.zeros((q_vals.size, scales.size), dtype=np.float64)
    fq_yy = np.zeros((q_vals.size, scales.size), dtype=np.float64)
    rho_dcca = np.zeros(scales.size, dtype=np.float64)

    for si, s in enumerate(scales):
        n_seg = m // s
        if n_seg < 2:
            rho_dcca[si] = 1.0
            continue
        t_seg = np.arange(s, dtype=np.float64)
        # Precompute linear detrending projection matrix for speed
        a_mat = np.vstack([t_seg, np.ones(s)]).T
        pinv_a = np.linalg.pinv(a_mat)

        f2_xy_list = []
        f2_xx_list = []
        f2_yy_list = []
        cov_signed_list = []

        # Forward and backward segments for unbiased coverage
        for direction in (0, 1):
            for v in range(n_seg):
                start = v * s if direction == 0 else m - (v + 1) * s
                seg_x = prof_x[start : start + s]
                seg_y = prof_y[start : start + s]
                fit_x = a_mat @ (pinv_a @ seg_x)
                fit_y = a_mat @ (pinv_a @ seg_y)
                rx = seg_x - fit_x
                ry = seg_y - fit_y
                f2_xx = float(np.mean(rx * rx)) + 1e-12
                f2_yy = float(np.mean(ry * ry)) + 1e-12
                cov_xy = float(np.mean(rx * ry))
                f2_xx_list.append(f2_xx)
                f2_yy_list.append(f2_yy)
                f2_xy_list.append(abs(cov_xy) + 1e-12)
                cov_signed_list.append(cov_xy)

        arr_xx = np.array(f2_xx_list)
        arr_yy = np.array(f2_yy_list)
        arr_xy = np.array(f2_xy_list)
        mean_cov = float(np.mean(cov_signed_list))
        rho_dcca[si] = float(
            np.clip(mean_cov / math.sqrt(float(np.mean(arr_xx)) * float(np.mean(arr_yy))), -1.0, 1.0)
        )

        for qi, q in enumerate(q_vals):
            if abs(q) < 1e-9:
                fq_xy[qi, si] = math.exp(0.5 * float(np.mean(np.log(arr_xy))))
                fq_xx[qi, si] = math.exp(0.5 * float(np.mean(np.log(arr_xx))))
                fq_yy[qi, si] = math.exp(0.5 * float(np.mean(np.log(arr_yy))))
            else:
                fq_xy[qi, si] = (float(np.mean(arr_xy ** (q / 2.0)))) ** (1.0 / q)
                fq_xx[qi, si] = (float(np.mean(arr_xx ** (q / 2.0)))) ** (1.0 / q)
                fq_yy[qi, si] = (float(np.mean(arr_yy ** (q / 2.0)))) ** (1.0 / q)

    log_s = np.log(scales.astype(np.float64))

    def _fit_hurst(fq_mat: np.ndarray) -> np.ndarray:
        h = np.zeros(q_vals.size, dtype=np.float64)
        for qi in range(q_vals.size):
            y_log = np.log(np.maximum(fq_mat[qi], 1e-12))
            slope, _ = np.polyfit(log_s, y_log, 1)
            h[qi] = float(slope)
        return h

    h_xy = _fit_hurst(fq_xy)
    h_xx = _fit_hurst(fq_xx)
    h_yy = _fit_hurst(fq_yy)

    # Legendre transform approximation for multifractal spectrum width Delta_alpha
    tau_q = q_vals * h_xy - 1.0
    alpha = np.gradient(tau_q, q_vals)
    delta_alpha = float(np.max(alpha) - np.min(alpha))

    # Micro-scale (<45ms) vs Macro-scale (>=60ms) cross-correlation drop (in true ms)
    scales_in_ms = scales * (1000.0 / fs)
    micro_mask = scales_in_ms <= 45.0
    macro_mask = scales_in_ms >= 60.0
    rho_micro = float(np.mean(rho_dcca[micro_mask])) if np.any(micro_mask) else float(rho_dcca[0])
    rho_macro = float(np.mean(rho_dcca[macro_mask])) if np.any(macro_mask) else float(rho_dcca[-1])

    # Cross-correlation lag peak between smoothed force-rate dFz_L/dt and dFz_R/dt (within +/- 25ms)
    max_lag = min(max(1, int(round(25.0 * fs / 1000.0))), n // 10)
    smooth_win = max(3, int(round(9.0 * fs / 1000.0)))
    dx_s = _moving_average(dx, smooth_win)
    dy_s = _moving_average(dy, smooth_win)
    best_lag_samples = 0
    best_corr = -2.0
    for lag in range(-max_lag, max_lag + 1):
        if lag < 0:
            sx, sy = dx_s[:lag], dy_s[-lag:]
        elif lag > 0:
            sx, sy = dx_s[lag:], dy_s[:-lag]
        else:
            sx, sy = dx_s, dy_s
        if sx.size < 8:
            continue
        sd_x = float(np.std(sx))
        sd_y = float(np.std(sy))
        if sd_x < 1e-8 or sd_y < 1e-8:
            continue
        c = float(np.mean(((sx - float(np.mean(sx))) / sd_x) * ((sy - float(np.mean(sy))) / sd_y)))
        if c > best_corr + 1e-9 or (abs(c - best_corr) <= 1e-9 and abs(lag) < abs(best_lag_samples)):
            best_corr = c
            best_lag_samples = lag
    best_lag_ms = int(round(best_lag_samples * 1000.0 / fs))

    # MBDI: Multifractal Bilateral Desynchronization Index (combines H_xx vs H_yy divergence + micro rho_DCCA loss + lag)
    h_asym_l2 = float(np.sqrt(np.mean((h_xx - h_yy) ** 2)))
    mbdi = float(
        np.clip(
            0.45 * (1.0 - max(0.0, rho_micro)) * 100.0
            + 0.30 * min(100.0, h_asym_l2 * 180.0)
            + 0.25 * min(100.0, abs(best_lag_ms) * 7.5),
            0.0,
            100.0,
        )
    )
    risk_level = "HIGH" if mbdi >= 42.0 else ("MODERATE" if mbdi >= 24.0 else "LOW")

    sync_status = "clock_sync_verified" if clock_sync_verified else "clock_sync_unverified"
    if clock_sync_verified:
        summary_txt = (
            f"微尺度(<45ms)双侧去趋势互相关 ρ_DCCA={rho_micro:.2f}，已核实双板同步下双侧发力微时序差 {abs(best_lag_ms)}ms，"
            f"多重分形谱宽 Δα={delta_alpha:.2f}，多尺度非对称探索分 MBDI={mbdi:.1f}/100 ({risk_level})。"
        )
    else:
        summary_txt = (
            f"微尺度(<45ms)双侧去趋势互相关 ρ_DCCA={rho_micro:.2f}，两路信号观测时差 {abs(best_lag_ms)}ms，"
            f"多重分形谱宽 Δα={delta_alpha:.2f}，多尺度非对称探索分 MBDI={mbdi:.1f}/100。"
            "时间差来源待核对（未提供双板独立硬件时钟同步证据，保留原始时差，不作病因推断）。"
        )

    return {
        "available": True,
        "algorithm_version": "rb-ymfdxa-v2",
        "fs_hz": int(fs),
        "preprocessing": preprocessing,
        "clock_sync_verified": bool(clock_sync_verified),
        "sync_attribution_status": sync_status,
        "scales_ms": [int(s * 1000 / fs) for s in scales],
        "rho_dcca": [round(float(r), 3) for r in rho_dcca],
        "q_values": [float(q) for q in q_vals],
        "h_xy": [round(float(v), 3) for v in h_xy],
        "h_left": [round(float(v), 3) for v in h_xx],
        "h_right": [round(float(v), 3) for v in h_yy],
        "delta_alpha": round(delta_alpha, 3),
        "rho_micro": round(rho_micro, 3),
        "rho_macro": round(rho_macro, 3),
        "micro_lag_ms": int(best_lag_ms),
        "mbdi_score": round(mbdi, 1),
        "risk_level": risk_level if clock_sync_verified else "UNVERIFIED_SYNC",
        "exploratory_risk_level": risk_level,
        "summary": summary_txt,
        "model_governance": build_model_governance(
            model_id="rb_ymfdxa_bilateral_multifractal",
            model_name_zh="双侧多重分形去趋势互相关 (RB-YMFDXA / MBDI)",
            assumptions=[
                "需双板独立硬件时钟严格同步；未验证时钟同步时观测时差可能含采集链路偏差",
                "MBDI 权重 (0.45/0.30/0.25) 与 24/42 分界为科研探索配置，尚未开展前瞻性伤病效度验证",
            ],
            parameter_source="单次双板主动发力段垂直力波形 (1000 Hz 标称)",
            sample_n=1,
            validation_status="unvalidated_exploratory",
            intended_use="research_and_onsite_review_only",
            coach_notice="仅用于双板信号科研分析与同步排查，不用于伤病预测、负荷保证或复出许可。",
        ),
    }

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
    fs: int = 1000,
    test_type: str = "CMJ",
    is_prefiltered: bool = True,
) -> dict[str, Any]:
    """
    Channel B deterministic signal processing on 1000Hz dual-plate vertical GRF:
    - Quiet-standing baseline calibration (first 350ms or auto-quietest 300ms window)
    - Onset detection (first sustained deviation > 5 * sigma_quiet from BW)
    - Center-of-mass acceleration a(t) = (Fz - BW)/m -> trapezoidal v(t) & displacement s(t)
    - Exact phase slicing: Quiet, Unweighting, Eccentric Braking, Concentric Propulsive, Flight, Landing/TTS
    - Bilateral phase-specific impulse asymmetry & SJ pre-dip dirty data check
    - RB-YMFDXA / MBDI bilateral multifractal cross-correlation diagnostics
    """
    fz_l = np.asarray(fz_l, dtype=np.float64)
    fz_r = np.asarray(fz_r, dtype=np.float64)
    if fs <= 0 or fz_l.ndim != 1 or fz_r.ndim != 1 or not np.isfinite(fz_l).all() or not np.isfinite(fz_r).all():
        raise ValueError("波形必须为有限数值的一维数组，采样率必须为正。")
    if fz_l.size != fz_r.size or fz_l.size < int(0.8 * fs):
        raise ValueError("双侧力台波形长度不一致或采样时长不足 0.8s。")

    fz_tot = fz_l + fz_r
    n = fz_tot.size
    dt = 1.0 / fs
    t = np.arange(n, dtype=np.float64) * dt

    # #8: Auto-tare flight floor if small hardware zero-offset drift (-35N..+65N) shifted flight above 20N
    def _find_flight(sig: np.ndarray) -> tuple[int, int]:
        mask = sig < 20.0
        bs, be, cs = -1, -1, -1
        for i, fl in enumerate(mask):
            if fl and cs == -1:
                cs = i
            elif not fl and cs != -1:
                if (i - cs) > (be - bs):
                    bs, be = cs, i
                cs = -1
        if cs != -1 and (n - cs) > (be - bs):
            bs, be = cs, n
        return bs, be

    zero_offset_n = 0.0
    best_fl_start, best_fl_end = _find_flight(fz_tot)
    min_fl_samples = int(0.12 * fs)
    if (best_fl_end - best_fl_start) < min_fl_samples:
        win_tare = max(12, int(0.10 * fs))
        stride_t = max(1, win_tare // 4)
        peak_tot = float(np.max(fz_tot))
        cand_med, cand_slice = None, None
        for i in range(0, n - win_tare + 1, stride_t):
            seg = fz_tot[i : i + win_tare]
            med = float(np.median(seg))
            if float(np.std(seg)) < 6.0 and -35.0 <= med <= 65.0 and abs(med) >= 6.0 and med < 0.35 * peak_tot:
                if cand_med is None or med < cand_med:
                    cand_med = med
                    cand_slice = slice(i, i + win_tare)
        if cand_med is not None and cand_slice is not None:
            l_off = float(np.median(fz_l[cand_slice]))
            r_off = cand_med - l_off
            trial_tot = fz_tot - cand_med
            ts, te = _find_flight(trial_tot)
            if (te - ts) >= min_fl_samples:
                fz_l = fz_l - l_off
                fz_r = fz_r - r_off
                fz_tot = trial_tot
                best_fl_start, best_fl_end = ts, te
                zero_offset_n = round(cand_med, 2)

    # #9: Quiet-standing calibration (first 350ms if steady, otherwise auto-quietest 300ms window before takeoff)
    quiet_n = min(int(0.35 * fs), max(50, n // 6))
    q_start, q_end = 0, quiet_n
    first_seg = fz_tot[:quiet_n]
    first_sd = float(np.std(first_seg, ddof=1)) if quiet_n > 1 else 1.5
    if first_sd > 12.0 and best_fl_start > quiet_n + 20:
        win_q = min(int(0.30 * fs), max(50, best_fl_start // 3))
        stride_q = max(1, int(0.01 * fs))
        best_sd = float("inf")
        for s in range(0, best_fl_start - win_q + 1, stride_q):
            seg = fz_tot[s : s + win_q]
            if float(np.mean(seg)) < 180.0:
                continue
            sd = float(np.std(seg, ddof=1))
            if sd < best_sd:
                best_sd = sd
                q_start, q_end = s, s + win_q
        quiet_n = q_end - q_start

    quiet_seg = fz_tot[q_start:q_end]
    bw_n = float(np.mean(quiet_seg))
    sigma_quiet = float(np.std(quiet_seg, ddof=1)) if quiet_seg.size > 1 else 1.5
    bw_kg = bw_n / G_ACCEL
    if bw_kg < 18.0 or bw_kg > 190.0:
        raise ValueError(f"静立基线校准体重异常 ({bw_kg:.1f} kg)，请检查传感器归零或单位是否为牛顿(N)。")

    if best_fl_start < q_start + quiet_n // 2 or (best_fl_end - best_fl_start) < min_fl_samples:
        raise ValueError("未检测到有效腾空阶段（连续 Fz < 20N 时长需 ≥ 120ms）。")

    idx_to = best_fl_start
    idx_land = best_fl_end
    flight_time_s = (idx_land - idx_to) * dt

    # 3. Movement onset detection starting from the calibrated quiet window
    thresh = max(5.0 * sigma_quiet, 15.0)
    search_start = q_end if q_start == 0 else (q_start + quiet_n // 2)
    idx_onset = search_start
    search_end = max(search_start + 1, idx_to - int(0.10 * fs))
    win_sus = max(10, int(0.020 * fs))
    for i in range(search_start, max(search_start, search_end - win_sus)):
        if np.all(np.abs(fz_tot[i : i + win_sus] - bw_n) > thresh):
            idx_onset = i
            break

    # Backtrack 25ms before threshold crossing to capture true mechanical start
    idx_onset = max(q_start + quiet_n // 2, idx_onset - int(0.025 * fs))

    # SJ Pre-Dip Dirty Data Check
    # The fall in force immediately before take-off is not a pre-dip.
    initial = fz_tot[idx_onset:idx_to]
    drive = np.flatnonzero(initial > bw_n + thresh)
    pre_dip_n = float(bw_n - np.min(initial[:int(drive[0]) + 1] if drive.size else initial))
    pre_dip_pct_bw = (pre_dip_n / bw_n) * 100.0
    sj_cheat_flag = (test_type.upper() == "SJ") and (pre_dip_pct_bw > 5.0 or pre_dip_n > 5.0 * sigma_quiet)

    # 4. Impulse-Momentum integration from idx_onset to idx_to
    seg_fz = fz_tot[idx_onset : idx_to + 1]
    acc = (seg_fz - bw_n) / bw_kg
    vel = np.zeros_like(acc)
    if acc.size > 1:
        vel[1:] = np.cumsum(0.5 * (acc[:-1] + acc[1:]) * dt)
    disp = np.zeros_like(vel)
    if vel.size > 1:
        disp[1:] = np.cumsum(0.5 * (vel[:-1] + vel[1:]) * dt)

    v_takeoff = float(vel[-1])
    h_imp_m = max(0.0, (v_takeoff ** 2) / (2.0 * G_ACCEL)) if v_takeoff > 0 else 0.0
    h_ft_m = (G_ACCEL * (flight_time_s ** 2)) / 8.0
    # Use impulse-momentum primarily when physically consistent; guard drift
    h_cmj_m = h_imp_m if (0.5 * h_ft_m <= h_imp_m <= 1.35 * h_ft_m) else h_ft_m

    # 5. Exact biomechanical phase boundaries
    # Min velocity marks transition from Unweighting -> Eccentric Braking
    rel_min_v = int(np.argmin(vel))
    idx_unw_end = idx_onset + rel_min_v

    # Zero-crossing of velocity after min_v (or lowest displacement) marks Braking -> Propulsive
    rel_brake_end = int(np.argmin(disp))
    if test_type.upper() == "CMJ" and (rel_min_v == 0 or rel_brake_end <= rel_min_v or rel_brake_end >= len(vel) - 1):
        raise ValueError("无法确定 CMJ 减速与向心分界，检查静立基线和动作类型。")
    if test_type.upper() == "SJ":
        rel_brake_end = rel_min_v = 0
        idx_unw_end = idx_onset
    idx_brake_end = idx_onset + rel_brake_end

    ttt_s = (idx_to - idx_onset) * dt
    unw_ms = (idx_unw_end - idx_onset) * dt * 1000.0
    brake_ms = (idx_brake_end - idx_unw_end) * dt * 1000.0
    prop_ms = (idx_to - idx_brake_end) * dt * 1000.0

    # Peak force & Eccentric braking mean power
    pf_total = float(np.max(fz_tot[idx_brake_end:idx_to]))
    pf_rel_bw = pf_total / bw_n
    brake_slice = slice(rel_min_v, max(rel_min_v + 1, rel_brake_end))
    ecc_power_w = np.abs(seg_fz[brake_slice] * vel[brake_slice])
    ecc_mean_power_w_kg = float(np.mean(ecc_power_w) / bw_kg) if ecc_power_w.size else 0.0
    cmj_depth_cm = abs(float(np.min(disp))) * 100.0

    # Braking & Propulsive impulses (Left vs Right)
    def _asym_pct(left_val: float, right_val: float) -> tuple[float, str]:
        denom = max(abs(left_val), abs(right_val), 1e-6)
        pct = ((left_val - right_val) / denom) * 100.0  # +Left, -Right
        side = "L" if pct >= 0 else "R"
        return pct, side

    def side_net(force, start, end):
        return float(trapezoid(force[start:end + 1] - np.mean(force[q_start:q_end]), dx=dt))

    imp_brake_l = side_net(fz_l, idx_unw_end, idx_brake_end)
    imp_brake_r = side_net(fz_r, idx_unw_end, idx_brake_end)
    # Legacy propulsion asymmetry is based on absolute impulse, separate from net P1/P2.
    imp_prop_l = float(trapezoid(fz_l[idx_brake_end:idx_to + 1], dx=dt))
    imp_prop_r = float(trapezoid(fz_r[idx_brake_end:idx_to + 1], dx=dt))

    # Signed integrals include the sub-BW force just before takeoff. Interpolate
    # fractional sample boundaries to keep P1 + P2 equal to the whole phase.
    concentric = seg_fz[rel_brake_end:] - bw_n
    power = seg_fz * vel / bw_kg
    con_power = power[rel_brake_end:]
    samples = np.arange(len(concentric))
    def impulse_to(end):
        indices = np.append(np.arange(0, end), end)
        return float(trapezoid(np.interp(indices, samples, concentric), x=indices * dt))

    total = float(trapezoid(concentric, dx=dt))
    p1 = impulse_to(samples[-1] / 2)
    fv0 = float(seg_fz[rel_brake_end])
    ecc = seg_fz[:rel_brake_end + 1]
    net_brake = imp_brake_l + imp_brake_r
    cmj_metrics = {}
    if test_type.upper() == "CMJ":
        cmj_metrics = {
            "cmj_p1_ns": round(p1, 5), "cmj_p2_ns": round(total - p1, 5),
            "cmj_con_impulse_ns": round(total, 5), "cmj_braking_net_ns": round(net_brake, 5),
            "cmj_con_impulse_100ms_ns": round(impulse_to(fs * .1), 5) if prop_ms >= 100 else None,
            "cmj_con_rpd_100ms_w_s_kg": float((np.interp(fs * .1, samples, con_power) - con_power[0]) / .1)
            if prop_ms >= 100 else None,
            "cmj_fv0_n": fv0, "cmj_fv0_n_kg": fv0 / bw_kg,
            "cmj_epf_bw": float(np.max(ecc)) / bw_n,
            "cmj_peak_power_w_kg": float(np.max(con_power)),
            "cmj_ecc_peak_power_w_kg": float(np.max(np.abs(power[:rel_brake_end + 1]))),
            "cmj_edrfd_n_s_kg": float((fv0 - seg_fz[rel_min_v]) / (brake_ms / 1000) / bw_kg),
            "cmj_ecc_duration_s": rel_brake_end * dt,
            "cmj_ecc_peak_velocity_m_s": abs(float(vel[rel_min_v])),
            "cmj_ecc_mean_force_n": float(np.mean(ecc)),
            "cmj_stiffness_n_m": float(np.ptp(ecc)) / (cmj_depth_cm / 100) if cmj_depth_cm else None,
        }

    asym_ecc_signed, _ = _asym_pct(imp_brake_l, imp_brake_r)
    asym_con_signed, _ = _asym_pct(imp_prop_l, imp_prop_r)

    # Partner dual-plate 3-metric bilateral contributions using |L - R| / ((L + R) / 2) * 100%
    def _mean_asym(lv: float, rv: float) -> dict[str, float | None]:
        tot_lr = lv + rv
        if tot_lr <= 1e-9 or lv < 0.0 or rv < 0.0:
            return {"left_pct": None, "right_pct": None, "asym_pct": None, "signed_asym_pct": None}
        s_pct = ((lv - rv) / (tot_lr / 2.0)) * 100.0
        return {
            "left_pct": round(lv / tot_lr * 100.0, 1),
            "right_pct": round(rv / tot_lr * 100.0, 1),
            "asym_pct": round(abs(s_pct), 1),
            "signed_asym_pct": round(s_pct, 2),
        }

    idx_bpf_abs = idx_unw_end + int(np.argmax(fz_tot[idx_unw_end : idx_brake_end + 1]))
    prop_power_tot = fz_tot[idx_brake_end : idx_to + 1] * vel[rel_brake_end:]
    idx_pp_abs = idx_brake_end + int(np.argmax(prop_power_tot))
    v_pp_val = max(1e-6, float(vel[idx_pp_abs - idx_onset]))
    j_con_half_l = float(trapezoid(fz_l[idx_brake_end : idx_to + 1] - 0.5 * bw_n, dx=dt))
    j_con_half_r = float(trapezoid(fz_r[idx_brake_end : idx_to + 1] - 0.5 * bw_n, dx=dt))
    bilateral_partner = {
        "braking_peak_force": _mean_asym(float(fz_l[idx_bpf_abs]), float(fz_r[idx_bpf_abs])),
        "propulsive_peak_power": _mean_asym(float(fz_l[idx_pp_abs]) * v_pp_val, float(fz_r[idx_pp_abs]) * v_pp_val),
        "concentric_net_impulse": _mean_asym(j_con_half_l, j_con_half_r),
    }

    # 6. Landing Impact & TTS Stabilization ([0.95*BW, 1.05*BW] sustained for 500ms)
    land_seg = fz_tot[idx_land:]
    land_l = fz_l[idx_land:]
    land_r = fz_r[idx_land:]
    land_pf = float(np.max(land_seg[: min(int(0.4 * fs), land_seg.size)])) if land_seg.size else bw_n
    land_pf_bw = land_pf / bw_n
    imp_land_w = min(int(0.25 * fs), land_seg.size)
    imp_land_l = float(trapezoid(land_l[:imp_land_w], dx=dt)) if imp_land_w > 1 else 1.0
    imp_land_r = float(trapezoid(land_r[:imp_land_w], dx=dt)) if imp_land_w > 1 else 1.0
    asym_land_signed, _ = _asym_pct(imp_land_l, imp_land_r)

    win_500 = int(0.500 * fs)
    in_band = (land_seg >= 0.95 * bw_n) & (land_seg <= 1.05 * bw_n)
    tts_ms = None
    tts_stable_end = False
    if land_seg.size >= win_500:
        # Running sum of booleans to find earliest index where next 500ms are all inside band
        csum = np.concatenate([[0], np.cumsum(in_band.astype(np.int32))])
        window_ok = (csum[win_500:] - csum[:-win_500]) == win_500
        ok_indices = np.where(window_ok)[0]
        if ok_indices.size > 0:
            tts_ms = float(ok_indices[0] * dt * 1000.0)
            tts_stable_end = True
        else:
            # Check last 300ms tolerance
            tts_ms = float(land_seg.size * dt * 1000.0)
            tts_stable_end = False
    else:
        tts_ms = float(land_seg.size * dt * 1000.0)
        tts_stable_end = False

    # 7. Lab Pro: Bilateral Multifractal Detrended Cross-Correlation (RB-YMFDXA / MBDI)
    active_l = fz_l[idx_onset:idx_to]
    active_r = fz_r[idx_onset:idx_to]
    mf_result = compute_bilateral_mfdxa(active_l, active_r, fs=fs)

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
        fl_t = (np.arange(idx_land - idx_to) * dt)
        vel_full[idx_to:idx_land] = v_takeoff - G_ACCEL * fl_t

    return {
        "fs": fs,
        "is_prefiltered": bool(is_prefiltered),
        "bilateral_partner": bilateral_partner,
        "calibration": {
            "bw_kg": round(bw_kg, 2),
            "bw_n": round(bw_n, 1),
            "sigma_quiet_n": round(sigma_quiet, 2),
            "onset_threshold_n": round(thresh, 2),
            "zero_offset_n": zero_offset_n,
        },
        "phases_ms": {
            "onset": 0.0,
            "unweighting_end": round(unw_ms, 1),
            "braking_end": round(unw_ms + brake_ms, 1),
            "takeoff": round(ttt_s * 1000.0, 1),
            "landing": round((idx_land - idx_onset) * dt * 1000.0, 1),
            "unweighting_dur": round(unw_ms, 1),
            "braking_dur": round(brake_ms, 1),
            "propulsive_dur": round(prop_ms, 1),
            "flight_dur": round(flight_time_s * 1000.0, 1),
        },
        "extracted_metrics": {
            "cmj_h_cm": round(h_cmj_m * 100.0, 2),
            "cmj_h_imp_cm": round(h_imp_m * 100.0, 2),
            "cmj_h_ft_cm": h_ft_m * 100.0,
            "cmj_pf_n": round(pf_total, 1),
            "cmj_pf_l_n": round(float(np.max(fz_l[idx_brake_end:idx_to + 1])), 2),
            "cmj_pf_r_n": round(float(np.max(fz_r[idx_brake_end:idx_to + 1])), 2),
            "cmj_pf_bw": round(pf_rel_bw, 2),
            "cmj_ttt_ms": ttt_s * 1000.0,
            **cmj_metrics,
            "cmj_landing_peak_n_kg": land_pf / bw_kg if land_seg.size else None,
            "cmj_rsi_mod": h_ft_m / ttt_s,
            "cmj_rsi_mod_imp": h_imp_m / ttt_s,
            "cmj_depth_cm": cmj_depth_cm,
            "cmj_ecc_power_w_kg": round(ecc_mean_power_w_kg, 2),
            "cmj_asym_ecc_pct": asym_ecc_signed,
            "cmj_asym_con_pct": round(asym_con_signed, 2),
            "land_asym_pct": round(asym_land_signed, 2),
            "land_pf_bw": round(land_pf_bw, 2),
            "tts_30_ms": round(tts_ms, 1) if tts_ms is not None else None,
            "tts_stable_end": tts_stable_end,
            "braking_impulse_ns": round(net_brake, 5),
            "propulsive_impulse_ns": round(total, 5),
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


def compute_bilateral_mfdxa(fz_l: np.ndarray, fz_r: np.ndarray, fs: int = 1000) -> dict[str, Any]:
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
    x = np.asarray(fz_l, dtype=np.float64)
    y = np.asarray(fz_r, dtype=np.float64)
    n = min(x.size, y.size)
    if n < 120:
        return {
            "available": False,
            "reason": "有效主动发力窗口不足 120ms，无法执行多尺度去趋势互相关分解。",
        }
    x = x[:n]
    y = y[:n]

    # First-difference increments (removes deterministic macro-bell trend to expose neuromuscular force fluctuations)
    dx = np.diff(x)
    dy = np.diff(y)
    # Integrate zero-mean profiles
    prof_x = np.cumsum(dx - np.mean(dx))
    prof_y = np.cumsum(dy - np.mean(dy))
    m = prof_x.size

    # Log-spaced scales from 8ms to min(m//4, 220ms), scaled to actual sampling rate fs
    s_min = max(4, int(round(8.0 * fs / 1000.0)))
    s_cap = max(s_min * 3, int(round(220.0 * fs / 1000.0)))
    s_max = max(s_min * 3, min(m // 4, s_cap))
    scales = np.unique(np.round(np.geomspace(s_min, s_max, 12)).astype(int))
    scales = scales[scales >= s_min]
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
    dx_z = (dx_s - np.mean(dx_s)) / (np.std(dx_s) + 1e-9)
    dy_z = (dy_s - np.mean(dy_s)) / (np.std(dy_s) + 1e-9)
    best_lag_samples = 0
    best_corr = -2.0
    for lag in range(-max_lag, max_lag + 1):
        if lag < 0:
            c = float(np.mean(dx_z[:lag] * dy_z[-lag:]))
        elif lag > 0:
            c = float(np.mean(dx_z[lag:] * dy_z[:-lag]))
        else:
            c = float(np.mean(dx_z * dy_z))
        if c > best_corr:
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

    return {
        "available": True,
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
        "risk_level": risk_level,
        "summary": (
            f"微尺度(<45ms)双侧去趋势互相关 ρ_DCCA={rho_micro:.2f}，双侧发力微时序延迟 {abs(best_lag_ms)}ms，"
            f"多重分形谱宽 Δα={delta_alpha:.2f}，综合非对称协同风险 MBDI={mbdi:.1f}/100 ({risk_level})。"
        ),
    }

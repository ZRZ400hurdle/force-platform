"""
Comprehensive v4 Core Logic, Physics Integrity & Budget-Hardware Robustness Tests.

Validates every P0/P1 fix:
  1. Per-plate independent auto-taring for small (<20N) & opposite-sign (L=+12N, R=-10N) zero drifts.
  2. Total-impulse bilateral asymmetry (immune to 0.5*BW bias, negative distortion & micro phase lag).
  3. 100% unified max-normalized asymmetry algebra (LSI + Asym == 100%) across all backend modules.
  4. Time-aware integration & timing exactness across wireless BLE/Wi-Fi packet dropout gaps.
  5. Bare unitless `time` column millisecond auto-scaling & fast multi-trial parsing.
  6. Strict `mRSI == displayed_H / TTT` consistency across impulse & flight-time methods.
  7. CMJ knee-tuck detection & coach-readable action cues in partner dual-plate pipeline.
  8. DJ flight-time primary height & drop-height deviation warning when step-off diverges from box height.
  9. Group CSV register protection against cross-trial kinetic Frankenstein mixing & unit inference.
 10. Window-scoped single-leg opposite-plate touch (allows pre-test step-on & post-test step-off).
 11. Noise-tolerant 500 ms TTS (immune to 1-5 ms sensor spikes while rejecting real balance loss).
 12. Practical SJ 0.8s quiet-hold gating & SL_SJ leg/channel preservation.
 13. Soft warnings vs hard blocks (rehab/beginner/grip-limited/waveform-verified athletes preserved),
     GREEN readiness light on clean partial tests, and Bayesian min-3-session guard.
 14. Fuzz/stress reliability across messy real-world CSV shapes with zero NaN/Infinity or crashes.
"""

from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from scipy.integrate import trapezoid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from backend.biomechanics_engine import normalize_vendor_payload, run_full_diagnosis, validate_dirty_data
from backend.constants import G_ACCEL
from backend.group_csv import parse_files
from backend.metrics import G as METRICS_G, Trial
from backend.partner_csv import (
    QC_INVALID,
    QC_REFERENCE,
    QC_VALID,
    bilateral_asymmetry,
    process_partner_csv,
)
from backend.server import WorkbenchService
from backend.signal_core import (
    auto_tare_dual_plate,
    compute_bilateral_asymmetry,
    compute_tts_stability,
)
from backend.waveform_engine import analyze_cmj_waveform, generate_synthetic_cmj_waveform


def _pack_csv(rows_spec: list[tuple], header: str | None = None) -> str:
    hdr = header or (
        "athlete_id,athlete_name,test_date,test_time,test_type,trial_index,"
        "leg,hand_position,drop_cm,bw_kg,is_prefiltered,time_left_s,fz_left_n,time_right_s,fz_right_n"
    )
    lines = [hdr]
    for aid, aname, dt_s, tm_s, tt, tidx, leg, hand, drop, bw, pref, tl, fl, tr, fr in rows_spec:
        for i in range(max(len(tl), len(tr))):
            tlv = f"{tl[i]:.5f}" if i < len(tl) else ""
            flv = f"{fl[i]:.3f}" if i < len(fl) else ""
            trv = f"{tr[i]:.5f}" if i < len(tr) else ""
            frv = f"{fr[i]:.3f}" if i < len(fr) else ""
            lines.append(f"{aid},{aname},{dt_s},{tm_s},{tt},{tidx},{leg},{hand},{drop},{bw},{pref},{tlv},{flv},{trv},{frv}")
    return "\n".join(lines) + "\n"


def _synth_sj(bw_kg=80.0, h_cm=42.0, fs=500, quiet_s=1.15, dip_n=0.0):
    bw_n = bw_kg * G_ACCEL
    dt = 1.0 / fs
    v_to = math.sqrt(2.0 * G_ACCEL * (h_cm / 100.0))
    fl_s = 2.0 * v_to / G_ACCEL
    prop_s = 0.28
    land_s = 0.90
    n = int(round((quiet_s + prop_s + fl_s + land_s) * fs))
    t = np.arange(n, dtype=np.float64) * dt
    f = np.full(n, bw_n, dtype=np.float64)
    tp0 = quiet_s
    tto = tp0 + prop_s
    m_p = (t >= tp0) & (t < tto)
    tau = (t[m_p] - tp0) / prop_s
    bell = np.sin(np.pi * tau) ** 1.1
    base_p = np.full(bell.size, bw_n, dtype=np.float64)
    kt = min(5, bell.size // 4)
    base_p[-kt:] = bw_n * np.linspace(1.0, 0.02, kt)
    bell[-kt:] = 0.0
    tail_loss = float(np.sum((base_p - bw_n) * dt))
    f[m_p] = base_p + bell * ((bw_kg * v_to - tail_loss) / max(1e-6, float(np.sum(bell * dt))))
    tl = tto + fl_s
    f[(t >= tto) & (t < tl)] = 0.0
    ml = t >= tl
    taul = t[ml] - tl
    f[ml] = bw_n + 1.6 * bw_n * np.exp(-0.5 * ((taul - 0.04) / 0.02) ** 2)
    return t, f * 0.5, f * 0.5


class TestCoreLogicV4(unittest.TestCase):
    def test_01_gravity_and_asymmetry_algebra_unified(self):
        self.assertEqual(METRICS_G, G_ACCEL)
        res = compute_bilateral_asymmetry(100.0, 86.0)
        self.assertAlmostEqual(res["asym_pct"], 14.0, places=6)
        self.assertAlmostEqual(res["lsi_pct"], 86.0, places=6)
        self.assertAlmostEqual(res["asym_pct"] + res["lsi_pct"], 100.0, places=6)
        self.assertEqual(bilateral_asymmetry(100.0, 86.0), res)

    def test_02_per_plate_small_and_opposite_sign_zero_drift_auto_tare(self):
        # Budget strain-gauge dual plate: Left drifts +12N, Right drifts -10N -> Total offset is only +2N (<20N!)
        syn = generate_synthetic_cmj_waveform(
            bw_kg=76.0, cmj_h_cm=46.0, cmj_pf_bw=3.0, cmj_ttt_ms=720.0,
            asym_ecc_pct=0.0, asym_con_pct=0.0, fs=500, seed=11,
        )
        t = syn["t"]
        fl_drifted = syn["fz_l"] + 12.0
        fr_drifted = syn["fz_r"] - 10.0

        # 1) Direct signal_core check
        lc, rc, tc, tot_off, l_off, r_off = auto_tare_dual_plate(fl_drifted, fr_drifted, 500.0)
        self.assertAlmostEqual(l_off, 12.0, delta=0.5)
        self.assertAlmostEqual(r_off, -10.0, delta=0.5)
        self.assertAlmostEqual(tot_off, 2.0, delta=0.5)

        # 2) Partner CSV pipeline check: restored mass & low asymmetry + warning emitted
        csv_txt = _pack_csv([
            ("TARE_1", "漂移校正", "2026-12-20", "10:00:00", "CMJ", 1, "", "叉腰", "", "", "true", t, fl_drifted, t, fr_drifted)
        ])
        out = process_partner_csv(csv_txt)
        tr = out["athlete_sessions"][0]["trials"][0]
        self.assertEqual(tr["qc_status"], QC_VALID)
        self.assertAlmostEqual(tr["metrics"]["bw_kg"], 76.0, delta=0.4)
        self.assertLess(tr["metrics"]["bilateral"]["concentric_impulse"]["asym_pct"], 3.0)
        self.assertTrue(any("已自动归零校正" in w for w in tr["qc_warnings"]))

        # 3) Channel B waveform_engine check
        wf = analyze_cmj_waveform(fl_drifted, fr_drifted, fs=500)
        self.assertAlmostEqual(wf["calibration"]["zero_offset_l_n"], 12.0, delta=0.6)
        self.assertAlmostEqual(wf["calibration"]["zero_offset_r_n"], -10.0, delta=0.6)
        self.assertLess(abs(wf["extracted_metrics"]["cmj_asym_con_pct"]), 3.0)

        # 4) Gateway Trial check with small same-sign offset (+8N + +7N = +15N < 20N)
        fl_sm = syn["fz_l"] + 8.0
        fr_sm = syn["fz_r"] + 7.0
        trial = Trial({"slot": "DL-CMJ", "fs": 500, "Fz": (fl_sm + fr_sm).tolist(),
                       "Fz_left": fl_sm.tolist(), "Fz_right": fr_sm.tolist()}).measure()
        self.assertAlmostEqual(trial.bw / G_ACCEL, 76.0, delta=0.6)

    def test_03_total_impulse_asymmetry_no_half_bw_distortion_and_phase_lag_immunity(self):
        # Symmetric force magnitude but 10ms micro phase lag between left and right plates
        syn = generate_synthetic_cmj_waveform(
            bw_kg=80.0, cmj_h_cm=48.0, cmj_pf_bw=3.1, cmj_ttt_ms=740.0,
            asym_ecc_pct=2.0, asym_con_pct=2.0, micro_phase_lag_ms=10.0, fs=1000, seed=7,
        )
        csv_txt = _pack_csv([
            ("LAG_1", "微异步测试", "2026-12-20", "10:05:00", "CMJ", 1, "", "叉腰", "", "", "true",
             syn["t"], syn["fz_l"], syn["t"], syn["fz_r"])
        ])
        res = process_partner_csv(csv_txt)
        sess = res["athlete_sessions"][0]
        p = sess["workbench_payload"]
        # Braking total impulse asymmetry remains small (NOT falsely spiked >15% RED veto by 10ms single-point lag!)
        self.assertLess(abs(p["cmj_asym_ecc"]), 8.0)
        self.assertLess(abs(p["cmj_asym_con"]), 8.0)

        # Mild realistic 52/48 propulsion bias (~7.7% max-norm diff) must NOT inflate to 18%+ via 0.5*BW subtraction!
        syn_sym = generate_synthetic_cmj_waveform(
            bw_kg=85.0, cmj_h_cm=38.0, cmj_pf_bw=2.3, cmj_ttt_ms=780.0,
            asym_ecc_pct=0.0, asym_con_pct=0.0, fs=500, seed=12,
        )
        ftot = syn_sym["fz_l"] + syn_sym["fz_r"]
        csv_52 = _pack_csv([
            ("BIAS_52", "轻偏载测试", "2026-12-20", "10:06:00", "CMJ", 1, "", "叉腰", "", "", "true",
             syn_sym["t"], ftot * 0.52, syn_sym["t"], ftot * 0.48)
        ])
        tr52 = process_partner_csv(csv_52)["athlete_sessions"][0]["trials"][0]
        # True ratio 48/52 => asym = (52-48)/52 = 7.69%
        self.assertAlmostEqual(tr52["metrics"]["bilateral"]["concentric_impulse"]["asym_pct"], 7.69, delta=0.5)
        self.assertAlmostEqual(tr52["metrics"]["bilateral"]["braking_impulse"]["asym_pct"], 7.69, delta=0.5)
        self.assertAlmostEqual(tr52["metrics"]["quiet_standing_balance"]["left_pct"], 52.0, delta=0.5)

    def test_04_wireless_packet_dropout_gap_exact_timestamps(self):
        syn = generate_synthetic_cmj_waveform(
            bw_kg=78.0, cmj_h_cm=48.0, cmj_pf_bw=3.1, cmj_ttt_ms=720.0, fs=500, seed=21,
        )
        t = syn["t"]
        fl, fr = syn["fz_l"], syn["fz_r"]
        # Clean baseline
        base_tr = process_partner_csv(_pack_csv([
            ("GAP_0", "基线", "2026-12-20", "10:10:00", "CMJ", 1, "", "叉腰", "", "", "true", t, fl, t, fr)
        ]))["athlete_sessions"][0]["trials"][0]

        # Drop 24 ms of right-plate packets right in the middle of flight!
        flight_mid_s = 0.5 * (base_tr["metrics"]["events_s"]["takeoff_s"] + base_tr["metrics"]["events_s"]["landing_s"])
        keep_r = ~((t > flight_mid_s - 0.012) & (t < flight_mid_s + 0.012))
        gap_tr = process_partner_csv(_pack_csv([
            ("GAP_1", "丢包测试", "2026-12-20", "10:10:00", "CMJ", 1, "", "叉腰", "", "", "true",
             t, fl, t[keep_r], fr[keep_r])
        ]))["athlete_sessions"][0]["trials"][0]

        self.assertEqual(gap_tr["qc_status"], QC_VALID)
        # With exact t_s timestamps, flight_ms and h_ft_cm remain accurate within 2ms / 0.3cm (old code lost 24ms / ~3cm!)
        self.assertAlmostEqual(gap_tr["metrics"]["flight_ms"], base_tr["metrics"]["flight_ms"], delta=2.5)
        self.assertAlmostEqual(gap_tr["metrics"]["h_ft_cm"], base_tr["metrics"]["h_ft_cm"], delta=0.4)
        self.assertAlmostEqual(gap_tr["metrics"]["h_imp_cm"], base_tr["metrics"]["h_imp_cm"], delta=0.4)

    def test_05_bare_time_column_millisecond_autoscale_and_mrsi_consistency(self):
        syn = generate_synthetic_cmj_waveform(
            bw_kg=75.0, cmj_h_cm=45.0, cmj_pf_bw=3.0, cmj_ttt_ms=750.0, fs=500, seed=31,
        )
        # Hardware exports bare unitless `time` column in milliseconds (0, 2, 4, ...)
        lines = ["time,fz_left_n,fz_right_n"]
        for tv, lv, rv in zip(syn["t"], syn["fz_l"], syn["fz_r"]):
            lines.append(f"{tv * 1000.0:.2f},{lv:.2f},{rv:.2f}")
        res = process_partner_csv("\n".join(lines), filename="MS_01_毫秒列_CMJ_01_20261220.csv")
        sess = res["athlete_sessions"][0]
        tr = sess["trials"][0]
        self.assertEqual(tr["qc_status"], QC_VALID)
        self.assertAlmostEqual(tr["metrics"]["h_imp_cm"], 45.0, delta=2.0)

        # Verify strict mRSI == displayed H_m / TTT_s across pipeline -> run_full_diagnosis
        diag = run_full_diagnosis(sess["workbench_payload"])
        d = diag["derived"]
        expected_mrsi = (d["cmj_h_cm"] / 100.0) / (d["cmj_ttt_ms"] / 1000.0)
        self.assertAlmostEqual(d["rsi_mod"], expected_mrsi, delta=0.005)
        self.assertAlmostEqual(tr["metrics"]["rsi_mod"], tr["metrics"]["rsi_mod_imp"], places=4)

    def test_06_cmj_knee_tuck_and_action_cues_in_partner_pipeline(self):
        syn = generate_synthetic_cmj_waveform(
            bw_kg=75.0, cmj_h_cm=40.0, cmj_pf_bw=2.9, cmj_ttt_ms=720.0, fs=500, seed=41,
        )
        # Artificially extend flight by +80ms to simulate mid-air knee tuck landing
        fl, fr = syn["fz_l"], syn["fz_r"]
        ftot = fl + fr
        zeros = np.flatnonzero(ftot < 20.0)
        mid_z = int(zeros[len(zeros) // 2])
        pad = np.zeros(40, dtype=np.float64)  # 80ms at 500Hz
        fl2 = np.concatenate([fl[:mid_z], pad, fl[mid_z:]])
        fr2 = np.concatenate([fr[:mid_z], pad, fr[mid_z:]])
        t2 = np.arange(fl2.size, dtype=np.float64) / 500.0

        res = process_partner_csv(_pack_csv([
            ("TUCK_1", "收腿测试", "2026-12-20", "10:15:00", "CMJ", 1, "", "叉腰", "", "", "true", t2, fl2, t2, fr2)
        ]))
        tr = res["athlete_sessions"][0]["trials"][0]
        self.assertTrue(tr["metrics"]["knee_tuck_suspected"])
        self.assertGreater(tr["metrics"]["ft_imp_diff_cm"], 5.0)
        self.assertTrue(any(c["code"] == "tuck" for c in tr["action_cues"]))
        # Primary impulse height stays truthful (~40cm), not inflated flight height (~52cm)
        self.assertAlmostEqual(tr["metrics"]["h_imp_cm"], 40.0, delta=2.0)

    def test_07_dj_drop_height_deviation_warning_and_flight_primary(self):
        fs = 500
        dt = 1.0 / fs
        bw_ref = 75.0
        bw_n = bw_ref * G_ACCEL
        # Nominal box is 30cm, but athlete steps UP so actual drop is 50cm -> large impulse discrepancy!
        v_imp_actual = math.sqrt(2.0 * G_ACCEL * 0.50)
        v_to = math.sqrt(2.0 * G_ACCEL * 0.35)
        gct_s = 0.21
        gct_n = int(round(gct_s * fs))
        fl_n = int(round((2.0 * v_to / G_ACCEL) * fs))
        shape = np.sin(np.linspace(0.05, np.pi - 0.05, gct_n)) ** 0.85
        c_wave = shape * ((bw_ref * (v_to + v_imp_actual) + bw_n * gct_s) / float(trapezoid(shape, dx=dt)))
        tail = np.full(int(0.8 * fs), bw_n)
        f_dj = np.concatenate([np.zeros(int(0.3 * fs)), c_wave, np.zeros(fl_n), tail])
        t_dj = np.arange(f_dj.size, dtype=np.float64) * dt

        res = process_partner_csv(_pack_csv([
            ("DJ_DEV", "跨步跳深", "2026-12-20", "10:20:00", "DJ", 1, "", "叉腰", "30", "75", "true",
             t_dj, f_dj * 0.5, t_dj, f_dj * 0.5)
        ]))
        tr = res["athlete_sessions"][0]["trials"][0]
        self.assertEqual(tr["qc_status"], QC_VALID)
        self.assertEqual(tr["metrics"]["primary_height_method"], "flight_time")
        self.assertTrue(tr["metrics"]["drop_height_deviation_suspected"])
        self.assertAlmostEqual(tr["metrics"]["h_ft_cm"], 35.0, delta=1.5)
        self.assertTrue(any("偏离标称箱高" in w for w in tr["qc_warnings"]))

    def test_08_group_csv_prevents_cross_trial_mixing_and_infers_ft_unit(self):
        # Device register adopts CMJ #1 using Flight-Time unit whose local waveform is invalid (flatline),
        # while CMJA #1 has a valid waveform -> primary_cmj falls back to CMJA #1 locally.
        # `_import_scores` MUST infer `ft`, adopt CMJ #1 height, and NEVER leak CMJA #1 kinetics into CMJ!
        syn = generate_synthetic_cmj_waveform(bw_kg=75.0, cmj_h_cm=54.0, cmj_pf_bw=3.3, cmj_ttt_ms=700.0, fs=500, seed=5)
        t_bad = np.arange(400, dtype=np.float64) / 500.0
        f_bad = np.full_like(t_bad, 75.0 * G_ACCEL * 0.5)
        wf_csv = _pack_csv([
            ("MIX_1", "防混拼", "2026-12-20", "10:00:00", "CMJ", 1, "", "叉腰", "", "", "true", t_bad, f_bad, t_bad, f_bad),
            ("MIX_1", "防混拼", "2026-12-20", "10:02:00", "CMJA", 1, "", "摆臂", "", "", "true",
             syn["t"], syn["fz_l"], syn["t"], syn["fz_r"]),
        ])
        reg_csv = (
            "athlete_id,队员,日期,test_type,trial_index,腿侧,原组测状态,原指标及单位,原合格成绩,落地稳定测试参考体重 (kg)\n"
            "MIX_1,防混拼,2026-12-20,CMJ,1,,已采用,腾空法 (cm),46.5,75\n"
            "MIX_1,防混拼,2026-12-20,CMJA,1,,已采用,冲量法 (cm),54.0,75\n"
        )
        parsed = parse_files([
            {"name": "register.csv", "text": reg_csv},
            {"name": "waveforms.csv", "text": wf_csv},
        ])
        p = parsed["athlete_sessions"][0]["workbench_payload"]
        self.assertEqual(p["cmj_h_cm"], 46.5)
        self.assertEqual(p["cmj_height_method"], "ft")
        # CMJA kinetics must NOT leak into CMJ fields!
        self.assertNotIn("cmj_ttt_ms", p)
        self.assertNotIn("cmj_asym_ecc", p)
        self.assertTrue(any("避免混拼" in n for n in p["csv_results"]["notes"]))

    def test_09_single_leg_window_scoped_touch_allows_step_on_and_step_off(self):
        # Single-leg CMJ on left plate: athlete steps on BOTH plates initially (0..0.15s), lifts right foot,
        # performs a completely clean left-leg jump, stabilizes after landing, then puts right foot down to step off!
        syn = generate_synthetic_cmj_waveform(bw_kg=74.0, cmj_h_cm=22.0, cmj_pf_bw=2.2, cmj_ttt_ms=700.0, fs=500, seed=9)
        t = syn["t"]
        ftot = syn["fz_l"] + syn["fz_r"]
        n = t.size
        # Add 0.6s extra pre-step-on (two feet) and 0.8s post-step-off (two feet)
        bw_n = 74.0 * G_ACCEL
        pre_l = np.full(150, 0.5 * bw_n)
        pre_r = np.full(150, 0.5 * bw_n)
        # Transition to left leg for 0.6s quiet standing on left plate alone
        post_l = np.full(250, 0.5 * bw_n)
        post_r = np.full(250, 0.5 * bw_n)
        fl = np.concatenate([pre_l, ftot, post_l])
        fr = np.concatenate([pre_r, np.zeros(n), post_r])
        t_full = np.arange(fl.size, dtype=np.float64) / 500.0

        res_clean = process_partner_csv(_pack_csv([
            ("SL_WIN", "上下板不误杀", "2026-12-20", "10:30:00", "SL_CMJ", 1, "L", "叉腰", "", "", "true", t_full, fl, t_full, fr)
        ]))
        tr_clean = res_clean["athlete_sessions"][0]["trials"][0]
        self.assertEqual(tr_clean["qc_status"], QC_VALID, tr_clean["qc_reason"])
        self.assertFalse(tr_clean["channel"]["opposite_plate_touch"])

        # Now inject a genuine mid-takeoff opposite-plate tap (120N for 40ms during push) -> MUST be caught!
        fr_cheat = fr.copy()
        to_idx = int(round(tr_clean["metrics"]["events_s"]["takeoff_s"] * 500))
        fr_cheat[to_idx - 60 : to_idx - 40] = 120.0
        res_cheat = process_partner_csv(_pack_csv([
            ("SL_WIN2", "起跳偷踩抓拍", "2026-12-20", "10:31:00", "SL_CMJ", 1, "L", "叉腰", "", "", "true", t_full, fl, t_full, fr_cheat)
        ]))
        tr_cheat = res_cheat["athlete_sessions"][0]["trials"][0]
        self.assertEqual(tr_cheat["qc_code"], "SL_OPPOSITE_PLATE_TOUCH")
        self.assertEqual(tr_cheat["qc_status"], QC_REFERENCE)

    def test_10_noise_tolerant_500ms_tts_and_post_stabilization_step_off(self):
        fs = 500
        bw_n = 75.0 * G_ACCEL
        obs_t = np.arange(int(2.2 * fs), dtype=np.float64) / fs
        # Genuine >10% sway until 0.55s, then steady inside ±1.2% BW
        obs = bw_n + 1.8 * bw_n * np.exp(-0.5 * ((obs_t - 0.03) / 0.02) ** 2) + 0.35 * bw_n * np.exp(-1.5 * obs_t) * np.cos(2 * np.pi * 5 * obs_t)
        lock = int(0.55 * fs)
        obs[lock:] = bw_n * (1.0 + 0.012 * np.sin(2 * np.pi * 2 * obs_t[lock:]))
        # Inject three 2ms budget-sensor noise spikes (+7.5% BW) inside the steady 500ms window!
        obs[lock + 60 : lock + 61] = bw_n * 1.075
        obs[lock + 140 : lock + 141] = bw_n * 0.925
        obs[lock + 210 : lock + 211] = bw_n * 1.070

        rel_idx, tts_s, _ = compute_tts_stability(obs, bw_n, fs, hold_s=0.50)
        self.assertIsNotNone(rel_idx)
        self.assertTrue(0.50 <= tts_s <= 0.62, f"Unexpected TTS with 2ms spikes: {tts_s}")

        # A real 40ms balance loss (+16% BW) at 0.70s MUST push TTS past 0.74s!
        obs_sway = obs.copy()
        obs_sway[int(0.70 * fs) : int(0.74 * fs)] = bw_n * 1.16
        _, tts_sway, _ = compute_tts_stability(obs_sway, bw_n, fs, hold_s=0.50)
        self.assertIsNotNone(tts_sway)
        self.assertGreaterEqual(tts_sway, 0.73)

        # Full partner_csv TTS trial where free foot steps down AFTER stabilization (>1.4s) -> MUST remain VALID!
        f_l = np.concatenate([np.zeros(120), obs])
        f_r = np.zeros_like(f_l)
        f_r[120 + int(1.6 * fs):] = 0.45 * bw_n  # Put right foot down after finishing hold!
        t_tts = np.arange(f_l.size, dtype=np.float64) / fs
        res = process_partner_csv(_pack_csv([
            ("TTS_NOISE", "抗噪落地", "2026-12-20", "10:35:00", "TTS", 1, "L", "叉腰", "30", "75", "true", t_tts, f_l, t_tts, f_r)
        ]))
        tr = res["athlete_sessions"][0]["trials"][0]
        self.assertEqual(tr["qc_code"], "TTS_VALID", tr["qc_reason"])
        self.assertEqual(tr["qc_status"], QC_VALID)

    def test_11_sj_practical_hold_and_sl_sj_leg_preserved(self):
        # 1.15s quiet hold passes VALID (with gentle coaching note), 0.45s fails SJ_INSUFFICIENT_QUIET
        t_ok, fl_ok, fr_ok = _synth_sj(bw_kg=78.0, h_cm=42.0, fs=500, quiet_s=1.15)
        t_sl, fl_sl, fr_sl = _synth_sj(bw_kg=78.0, h_cm=21.0, fs=500, quiet_s=1.25)
        res = process_partner_csv(_pack_csv([
            ("SJ_PRAC", "实用静蹲", "2026-12-20", "10:40:00", "SJ", 1, "", "叉腰", "", "", "true", t_ok, fl_ok, t_ok, fr_ok),
            ("SJ_PRAC", "实用静蹲", "2026-12-20", "10:41:00", "SL_SJ", 1, "R", "叉腰", "", "", "true",
             t_sl, fl_sl + fr_sl, t_sl, np.zeros_like(t_sl)),
        ]))
        trs = res["athlete_sessions"][0]["trials"]
        self.assertEqual(trs[0]["qc_code"], "SJ_STANDARD")
        self.assertEqual(trs[0]["qc_status"], QC_VALID)
        self.assertTrue(any("静蹲停顿" in w for w in trs[0]["qc_warnings"]))
        # SL_SJ preserves tested_leg & channel even when tested on physical left plate!
        self.assertEqual(trs[1]["tested_leg"], "R")
        self.assertEqual(trs[1]["channel"]["active_plate"], "left")
        self.assertEqual(trs[1]["qc_status"], QC_VALID)

    def test_12_soft_warnings_clean_partial_green_light_and_bayes_min3(self):
        # 1) Rehab / beginner athlete (CMJ PF 1.22 BW, DJ30 CT 680ms, grip-limited IMTP) -> ALLOWED with warnings!
        rehab = run_full_diagnosis({
            "bw_kg": 68.0, "sq_1rm": 120.0, "imtp_pf_n": 1650.0,
            "cmj_h_cm": 24.0, "cmj_pf_bw": 1.22, "cmj_ttt_ms": 960,
            "dj30_ct_ms": 680.0, "dj30_rsi_ft": 0.65,
        })
        self.assertTrue(rehab["dirty_data_gate"]["passed"], rehab["dirty_data_gate"]["errors"])
        w_codes = {w["code"] for w in rehab["dirty_data_gate"]["warnings"]}
        self.assertIn("WARN_IMTP_BELOW_SQ_BOUND", w_codes)
        self.assertIn("WARN_CMJ_PF_LOW", w_codes)
        self.assertIn("WARN_DJ30_CT_SLOW", w_codes)

        # 2) Physically impossible IMTP below BW -> MUST still hard-block!
        bad_imtp = validate_dirty_data(normalize_vendor_payload({"bw_kg": 80.0, "imtp_pf_n": 650.0})[0])
        self.assertFalse(bad_imtp["passed"])
        self.assertTrue(any(e["code"] == "GATE_IMTP_BELOW_BW" for e in bad_imtp["errors"]))

        # 3) Clean single CMJ (no 4D safety suite) -> GREEN light, NOT alarming AMBER!
        clean_cmj = run_full_diagnosis({"bw_kg": 75.0, "cmj_h_cm": 48.0, "cmj_pf_bw": 2.9, "cmj_ttt_ms": 740, "cmj_asym_ecc": 3.5})
        self.assertEqual(clean_cmj["readiness"]["light"], "GREEN")

        # 4) Only 2 history sessions -> Bayesian fatigue gate stays unavailable (requires >=3)
        two_hist = [{"rsi_mod": 0.62}, {"rsi_mod": 0.63}]
        diag_2h = run_full_diagnosis({"bw_kg": 75.0, "cmj_h_cm": 38.0, "cmj_ttt_ms": 880}, history_sessions=two_hist)
        self.assertFalse(diag_2h["gates"]["bayesian_fatigue"]["rsimod_bayes"]["available"])
        self.assertFalse(diag_2h["gates"]["bayesian_fatigue"]["triggered"])

    def test_13_real_world_fuzz_reliability_zero_crashes_or_nan(self):
        # Heavy 115kg athlete with 28N sway, light 26kg youth, 200Hz/500Hz/1000Hz, flatline, short clip
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "fuzz.db")
            scenarios = [
                ("HEAVY", 115.0, 38.0, 500, 14.0),
                ("YOUTH", 26.0, 26.0, 500, 1.0),
                ("FS200", 72.0, 44.0, 200, 2.0),
                ("FS1000", 80.0, 50.0, 1000, 2.0),
            ]
            rng = np.random.default_rng(123)
            for aid, mass, h, fs, noise_sd in scenarios:
                syn = generate_synthetic_cmj_waveform(bw_kg=mass, cmj_h_cm=h, cmj_pf_bw=2.8, cmj_ttt_ms=740.0, fs=fs, seed=99)
                fl = syn["fz_l"] + rng.normal(0.0, noise_sd, syn["fz_l"].size)
                fr = syn["fz_r"] + rng.normal(0.0, noise_sd, syn["fz_r"].size)
                csv_s = _pack_csv([(aid, aid, "2026-12-20", "11:00:00", "CMJ", 1, "", "叉腰", "", "", "true", syn["t"], fl, syn["t"], fr)])
                out = svc.ingest_csv_batch(csv_s, filename=f"{aid}.csv")
                self.assertEqual(out["imported"], 1, f"Failed on scenario {aid}: {out}")
                analysis = svc.get_athlete_analysis(aid)
                dumped = json.dumps(analysis, ensure_ascii=False, allow_nan=False)
                self.assertGreater(len(dumped), 500)

            # Degenerate flatline & short clip must fail gracefully (QC_INVALID, never unhandled exception)
            t_flat = np.arange(300, dtype=np.float64) / 500.0
            res_flat = process_partner_csv(_pack_csv([
                ("FLAT", "空载异常", "2026-12-20", "11:05:00", "CMJ", 1, "", "叉腰", "", "", "true",
                 t_flat, np.zeros_like(t_flat), t_flat, np.zeros_like(t_flat))
            ]))
            self.assertEqual(res_flat["athlete_sessions"][0]["trials"][0]["qc_status"], QC_INVALID)
            json.dumps(res_flat, allow_nan=False)


if __name__ == "__main__":
    unittest.main(verbosity=2)

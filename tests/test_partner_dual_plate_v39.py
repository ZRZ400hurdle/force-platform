"""
Comprehensive Unit & Regression Tests for Partner Dual-Plate CSV Ingestion Adapter,
Trial-Level Signal QC, Core Biomechanical Kinetics Alignment, and Coach Decision Engine Mapping.

Covers all 5 mandatory modules:
1. Multi-encoding (UTF-8 / UTF-8-BOM / GBK), metadata/filename fault-tolerance, Left-plate time-axis
   intersection alignment, `is_prefiltered` RFD/peak preservation, and single-leg physical Left-plate detection.
2. Trial-level QC (`VALID` / `REFERENCE_ONLY` / `INVALID_FOR_SCORING`): SJ >=2s baseline & 3-tier pre-dip,
   unidentifiable takeoff interception, Pogo initiation-jump stripping + <40ms pseudo-flight + >1000ms/outlier
   hop exclusion, DJ extra-jump/return interception, TTS re-leave-plate interception & ±5% BW 1.00s stability,
   cross-trial CMJ/SJ->DJ/TTS mass backfill + >2kg/>2.5% drift alert, and strict zero-0-imputation (`None`/`null`).
3. Full-precision kinetics: Impulse vs Flight-Time dual jump heights, EUR & flight-time fallback reference EUR,
   arm-swing gain (cm & %), unified bilateral asymmetry `|L-R|/((L+R)/2)*100%` on CMJ/CMJA 3 core metrics,
   SL_CMJ LSI, DJ/Pogo contact total impulse asymmetry, and segmented RFD (0-50/100/150ms null windowing).
4. Workbench & Coach Decision Engine integration (regular & elite tiers, complete data + SJ-all-pre-dip /
   CMJ-only graceful degradation with zero `FORBIDDEN_JARGON` and zero false "low elasticity" misdiagnosis).
5. Validation of `sample_data/template_empty.csv`, `sample_data/sample_valid.csv`, HTTP `/api/v1/ingest/csv`
   & `/api/v1/ingest/partner_csv` endpoints, and legacy Channel A / Channel B backward compatibility.
"""

from __future__ import annotations

import json
import math
import re
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np
from scipy.integrate import trapezoid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from backend.constants import G_ACCEL
from backend.partner_csv import (
    QC_INVALID,
    QC_REFERENCE,
    QC_VALID,
    align_dual_plate_streams,
    bilateral_asymmetry,
    detect_single_leg_channel,
    process_partner_csv,
)
from backend.server import WorkbenchService, make_handler
from backend.waveform_engine import analyze_cmj_waveform, generate_synthetic_cmj_waveform

FORBIDDEN_JARGON = re.compile(
    r"CMJ|SJ|DJ|IMTP|mRSI|RSI|RFDI|RFD|MCP|EUR|DSI|BCR|PCR|APR|USR|UBR|ILA|SDI|TTS|VBT|1RM|RPE|马氏|D_M|贝叶斯|净冲量|离心|向心|×"
)


def _synth_sj(bw_kg: float = 80.0, h_cm: float = 44.0, fs: int = 500, quiet_s: float = 2.25, dip_n: float = 0.0, prop_s: float = 0.30):
    bw_n = bw_kg * G_ACCEL
    dt = 1.0 / fs
    v_to = math.sqrt(2.0 * G_ACCEL * (h_cm / 100.0))
    fl_s = 2.0 * v_to / G_ACCEL
    dip_s = 0.17 if dip_n > 0.5 else 0.0
    land_s = 1.10
    n = int(round((quiet_s + dip_s + prop_s + fl_s + land_s) * fs))
    t = np.arange(n, dtype=np.float64) * dt
    f = np.full(n, bw_n, dtype=np.float64)
    t0 = quiet_s
    if dip_s > 0:
        m_d = (t >= t0) & (t < t0 + dip_s)
        f[m_d] = bw_n - dip_n * np.sin(np.pi * (t[m_d] - t0) / dip_s)
    tp0 = t0 + dip_s
    tto = tp0 + prop_s
    dip_loss = float(np.sum((f[(t >= t0) & (t < tp0)] - bw_n) * dt)) if dip_s > 0 else 0.0
    req_imp = -dip_loss + bw_kg * v_to
    m_p = (t >= tp0) & (t < tto)
    tau = (t[m_p] - tp0) / prop_s
    bell = np.sin(np.pi * tau) ** 1.12
    base_p = np.full(bell.size, bw_n, dtype=np.float64)
    kt = min(5, bell.size // 4)
    if kt > 1:
        base_p[-kt:] = bw_n * np.linspace(1.0, 0.02, kt)
        bell[-kt:] = 0.0
    tail_loss = float(np.sum((base_p - bw_n) * dt))
    f[m_p] = base_p + bell * ((req_imp - tail_loss) / max(1e-6, float(np.sum(bell * dt))))
    tl = tto + fl_s
    f[(t >= tto) & (t < tl)] = 0.0
    ml = t >= tl
    taul = t[ml] - tl
    f[ml] = bw_n + 1.7 * bw_n * np.exp(-0.5 * ((taul - 0.04) / 0.022) ** 2)
    return t, f * 0.49, f * 0.51


def _synth_cmj(bw_kg: float = 80.0, h_cm: float = 54.0, fs: int = 500, asym_ecc: float = 3.0, asym_con: float = 2.0):
    syn = generate_synthetic_cmj_waveform(
        bw_kg=bw_kg,
        cmj_h_cm=h_cm,
        cmj_pf_bw=2.95,
        cmj_ttt_ms=710.0,
        asym_ecc_pct=asym_ecc,
        asym_con_pct=asym_con,
        tts_ms=760.0,
        land_pf_bw=3.3,
        fs=fs,
        seed=42,
    )
    return syn["t"], syn["fz_l"], syn["fz_r"]


def _to_csv_lines(rows_spec: list[tuple], header: str | None = None) -> str:
    hdr = header or (
        "athlete_id,athlete_name,test_date,test_time,test_type,trial_index,"
        "leg,hand_position,drop_cm,bw_kg,is_prefiltered,time_left_s,fz_left_n,time_right_s,fz_right_n"
    )
    lines = [hdr]
    for aid, aname, dt_s, tm_s, tt, tidx, leg, hand, drop, bw, pref, tl, fl, tr, fr in rows_spec:
        max_len = max(len(tl), len(tr))
        for i in range(max_len):
            tlv = f"{tl[i]:.5f}" if i < len(tl) and tl[i] is not None else ""
            flv = f"{fl[i]:.3f}" if i < len(fl) and fl[i] is not None else ""
            trv = f"{tr[i]:.5f}" if i < len(tr) and tr[i] is not None else ""
            frv = f"{fr[i]:.3f}" if i < len(fr) and fr[i] is not None else ""
            lines.append(f"{aid},{aname},{dt_s},{tm_s},{tt},{tidx},{leg},{hand},{drop},{bw},{pref},{tlv},{flv},{trv},{frv}")
    return "\n".join(lines) + "\n"


def _walk_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _walk_strings(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk_strings(item)


class TestPartnerDualPlateUpgrade(unittest.TestCase):
    # =========================================================================
    # Module 1: Ingestion Adapter (Encodings, Left-Axis Intersection, No Double Filter, Active Plate)
    # =========================================================================
    def test_multi_encoding_gbk_utf8_bom_and_filename_metadata(self):
        t, fl, fr = _synth_cmj(bw_kg=75.0, h_cm=48.0, fs=500)
        # Single-trial CSV with Chinese column headers and zero athlete/project columns -> parsed from filename + GBK
        lines = ["左板时间(s),左板垂直力(N),右板时间(s),右板垂直力(N)"]
        for tv, lv, rv in zip(t, fl, fr):
            lines.append(f"{tv:.4f},{lv:.2f},{tv:.4f},{rv:.2f}")
        csv_str = "\n".join(lines) + "\n"

        # 1) GBK encoded bytes + Chinese filename metadata
        gbk_bytes = csv_str.encode("gbk")
        res_gbk = process_partner_csv(gbk_bytes, filename="ATH09_王测试_双腿CMJ_02_20261215.csv")
        self.assertEqual(res_gbk["encoding"], "gbk")
        self.assertEqual(res_gbk["total_trials"], 1)
        s0 = res_gbk["athlete_sessions"][0]
        self.assertEqual(s0["athlete_id"], "ATH09")
        self.assertEqual(s0["athlete_name"], "王测试")
        self.assertEqual(s0["test_date"], "2026-12-15")
        self.assertEqual(s0["trials"][0]["test_type"], "CMJ")
        self.assertEqual(s0["trials"][0]["trial_index"], 2)
        self.assertEqual(s0["trials"][0]["qc_status"], QC_VALID)

        # 2) UTF-8-BOM encoded bytes + preamble `# key: value` metadata
        bom_csv = (
            "# 测试者编号: ATH10\n"
            "# 姓名: 赵潜能\n"
            "# 项目: 摆臂反向纵跳\n"
            "# 次序: 3\n"
            "# 测试日期: 2026-12-16\n"
            + csv_str
        ).encode("utf-8-sig")
        res_bom = process_partner_csv(bom_csv)
        self.assertEqual(res_bom["encoding"], "utf-8-sig")
        sb = res_bom["athlete_sessions"][0]
        self.assertEqual(sb["athlete_id"], "ATH10")
        self.assertEqual(sb["trials"][0]["test_type"], "CMJA")
        self.assertEqual(sb["trials"][0]["trial_index"], 3)

    def test_dual_plate_left_axis_alignment_unequal_length_offset_and_gap(self):
        # Left plate: 0.000 .. 2.500s at 500 Hz (1251 samples)
        # Right plate: starts late at 0.0408s (+0.8ms micro-offset), ends early at 2.3808s, AND has a 20ms interior dropout gap!
        tl = np.arange(0, 1251, dtype=np.float64) * 0.002
        fl = 400.0 + 50.0 * np.sin(2.0 * np.pi * 1.5 * tl)

        tr_full = np.arange(20, 1191, dtype=np.float64) * 0.002 + 0.0008
        # Drop interior samples around 1.000s..1.020s (gap > 2.5 * dt)
        keep_r = ~((tr_full > 1.000) & (tr_full < 1.020))
        tr = tr_full[keep_r]
        fr = 380.0 + 40.0 * np.cos(2.0 * np.pi * 1.5 * tr)

        aligned = align_dual_plate_streams(tl, fl, tr, fr)
        meta = aligned["alignment"]
        self.assertEqual(meta["reference_axis"], "left_plate")
        self.assertTrue(meta["interpolated_right"])
        # Strictly inside valid intersection [0.0408, 2.3808]
        self.assertGreaterEqual(aligned["t_s"][0], tr[0] - 1e-9)
        self.assertLessEqual(aligned["t_s"][-1], tr[-1] + 1e-9)
        # Every aligned timestamp MUST come verbatim from Left plate's time axis `tl`
        self.assertTrue(np.all(np.isin(np.round(aligned["t_s"], 6), np.round(tl, 6))))
        # Interior gap (1.002..1.018s) must be excluded rather than extrapolated/bridged across missing right-plate data
        self.assertEqual(np.sum((aligned["t_s"] > 1.001) & (aligned["t_s"] < 1.019)), 0)
        # Exact F_total = F_left + F_right on aligned intersection
        np.testing.assert_allclose(aligned["fz_total"], aligned["fz_left"] + aligned["fz_right"], rtol=1e-12, atol=1e-12)

    def test_prefiltered_flag_prevents_secondary_lowpass_peak_and_rfd_blunting(self):
        t, fl, fr = _synth_sj(bw_kg=80.0, h_cm=45.0, fs=1000, quiet_s=2.2, dip_n=0.0, prop_s=0.12)
        # Inject realistic sharp landing impact spike & steep propulsion onset edge
        land_peak_idx = int(np.argmax(fl + fr))
        fl[land_peak_idx] += 420.0
        fr[land_peak_idx] += 420.0
        raw_peak_total = float(np.max(fl + fr))

        csv_pref = _to_csv_lines([
            ("ATH_PF", "滤波校验", "2026-12-16", "10:00:00", "SJ", 1, "", "叉腰", "", "", "true", t, fl, t, fr)
        ])
        res = process_partner_csv(csv_pref)
        tr = res["athlete_sessions"][0]["trials"][0]
        self.assertTrue(tr["is_prefiltered"])
        self.assertEqual(tr["filter_applied"], "none_prefiltered")
        # Peak force preserved without Butterworth 50Hz attenuation
        self.assertAlmostEqual(
            max(tr["metrics"]["pf_n"], tr["metrics"]["landing_pf_n"]),
            round(raw_peak_total, 1),
            delta=1.5,
        )
        # Because prop_s = 0.12s (120 ms < 150 ms), 0-50ms and 0-100ms RFD are populated while 0-150ms RFD is strictly None!
        rfd_p = tr["metrics"]["rfd_propulsive"]
        self.assertIsNotNone(rfd_p["rfd_0_50_n_s"])
        self.assertIsNotNone(rfd_p["rfd_0_100_n_s"])
        self.assertIsNone(rfd_p["rfd_0_150_n_s"])

        # Also verify waveform_engine.analyze_cmj_waveform supports is_prefiltered=True without blunting
        t_c, fl_c, fr_c = _synth_cmj(bw_kg=80.0, h_cm=50.0, fs=1000)
        wf_pref = analyze_cmj_waveform(fl_c, fr_c, fs=1000, is_prefiltered=True)
        self.assertTrue(wf_pref["is_prefiltered"])

    def test_single_leg_cmj_both_legs_on_physical_left_plate_and_tts_channels(self):
        # Real-world hardware behavior from PDF 2:
        # Both Left-leg SL_CMJ (21.4 cm) and Right-leg SL_CMJ (20.6 cm) are performed on the PHYSICAL LEFT PLATE!
        t_l, fl_1, fr_1 = _synth_cmj(bw_kg=85.0, h_cm=21.4, fs=500)
        t_r, fl_2, fr_2 = _synth_cmj(bw_kg=85.0, h_cm=20.6, fs=500)
        idle_l = np.full_like(t_l, 0.35)
        idle_r = np.full_like(t_r, 0.40)

        # Unidentifiable takeoff SL_CMJ trial (#3): athlete stands & sways slightly without ever leaving plate
        t_fail = np.arange(1500, dtype=np.float64) * 0.002
        f_fail_l = 85.0 * G_ACCEL + 35.0 * np.sin(2.0 * np.pi * 1.2 * t_fail)
        f_fail_r = np.full_like(t_fail, 0.30)

        csv_txt = _to_csv_lines([
            ("ATH_SL", "单腿左板测试者", "2026-12-16", "15:00:00", "单腿CMJ", 1, "左腿", "叉腰", "", "", "true", t_l, fl_1 + fr_1, t_l, idle_l),
            ("ATH_SL", "单腿左板测试者", "2026-12-16", "15:02:00", "单腿CMJ", 2, "右腿", "叉腰", "", "", "true", t_r, fl_2 + fr_2, t_r, idle_r),
            ("ATH_SL", "单腿左板测试者", "2026-12-16", "15:04:00", "单腿CMJ", 3, "右腿", "叉腰", "", "", "true", t_fail, f_fail_l, t_fail, f_fail_r),
        ])
        res = process_partner_csv(csv_txt)
        sess = res["athlete_sessions"][0]
        sl = sess["summary"]["single_leg_cmj"]

        # Both trials detected physical active_plate == 'left', yet bound accurately to Left & Right legs!
        self.assertEqual(sl["left_active_plate"], "left")
        self.assertEqual(sl["right_active_plate"], "left")
        self.assertIsNotNone(sl["left_imp_cm"])
        self.assertIsNotNone(sl["right_imp_cm"])
        self.assertGreater(sl["left_imp_cm"], sl["right_imp_cm"])
        self.assertAlmostEqual(sl["lsi_min_max_pct"], 96.3, delta=1.5)

        # Failed trial #3 kept raw curve series, while all kinetic metrics are strictly None (not 0)
        tr_fail = sess["trials"][2]
        self.assertEqual(tr_fail["qc_status"], QC_INVALID)
        self.assertIsNotNone(tr_fail["series"])
        self.assertIsNone(tr_fail["metrics"]["h_imp_cm"])
        self.assertIsNone(tr_fail["metrics"]["h_ft_cm"])
        self.assertIsNone(tr_fail["metrics"]["pf_n"])

    # =========================================================================
    # Module 2 & 3: Trial-Level QC, Mass Backfill/Drift, Kinetics & Non-Zero-Imputation
    # =========================================================================
    def test_sj_quiet_baseline_and_three_tier_predip_grading(self):
        # Trial 1: Quiet start < 0.8s (only 0.45s) -> SJ_INSUFFICIENT_QUIET (INVALID_FOR_SCORING)
        t1, fl1, fr1 = _synth_sj(bw_kg=80.0, h_cm=44.0, fs=500, quiet_s=0.45, dip_n=0.0)
        # Trial 2: Minor pre-dip (~1.3 cm / ~0.11 m/s) -> SJ_MINOR_PRE_DIP_REF (REFERENCE_ONLY, excluded from EUR!)
        t2, fl2, fr2 = _synth_sj(bw_kg=80.0, h_cm=45.0, fs=500, quiet_s=2.25, dip_n=68.0)
        # Trial 3: Obvious pre-dip (~3.4 cm / ~0.27 m/s) -> SJ_OBVIOUS_PRE_DIP (INVALID_FOR_SCORING, h_imp=None, h_ft kept!)
        t3, fl3, fr3 = _synth_sj(bw_kg=80.0, h_cm=47.0, fs=500, quiet_s=2.25, dip_n=185.0)
        # Trial 4: Standard clean SJ (0.0 cm pre-dip, >=2.2s quiet) -> SJ_STANDARD (VALID, 43.5 cm)
        t4, fl4, fr4 = _synth_sj(bw_kg=80.0, h_cm=43.5, fs=500, quiet_s=2.25, dip_n=0.0)
        # Trial 5: Valid CMJ (54.0 cm) & Trial 6: Valid CMJA (63.5 cm)
        t5, fl5, fr5 = _synth_cmj(bw_kg=80.0, h_cm=54.0, fs=500, asym_ecc=4.0, asym_con=-3.0)
        t6, fl6, fr6 = _synth_cmj(bw_kg=80.0, h_cm=63.5, fs=500, asym_ecc=2.0, asym_con=1.5)

        csv_txt = _to_csv_lines([
            ("ATH_QC", "李质控", "2026-12-16", "09:01:00", "SJ", 1, "", "叉腰", "", "", "true", t1, fl1, t1, fr1),
            ("ATH_QC", "李质控", "2026-12-16", "09:03:00", "SJ", 2, "", "叉腰", "", "", "true", t2, fl2, t2, fr2),
            ("ATH_QC", "李质控", "2026-12-16", "09:05:00", "SJ", 3, "", "叉腰", "", "", "true", t3, fl3, t3, fr3),
            ("ATH_QC", "李质控", "2026-12-16", "09:07:00", "SJ", 4, "", "叉腰", "", "", "true", t4, fl4, t4, fr4),
            ("ATH_QC", "李质控", "2026-12-16", "09:10:00", "CMJ", 1, "", "叉腰", "", "", "true", t5, fl5, t5, fr5),
            ("ATH_QC", "李质控", "2026-12-16", "09:13:00", "CMJA", 1, "", "摆臂", "", "", "true", t6, fl6, t6, fr6),
        ])
        res = process_partner_csv(csv_txt)
        sess = res["athlete_sessions"][0]
        trs = sess["trials"]

        # Verify 4 SJ trial statuses
        self.assertEqual(trs[0]["qc_code"], "SJ_INSUFFICIENT_QUIET")
        self.assertEqual(trs[0]["qc_status"], QC_INVALID)
        self.assertIsNone(trs[0]["metrics"]["h_imp_cm"])

        self.assertEqual(trs[1]["qc_code"], "SJ_MINOR_PRE_DIP_REF")
        self.assertEqual(trs[1]["qc_status"], QC_REFERENCE)
        self.assertIsNotNone(trs[1]["metrics"]["h_imp_cm"])

        self.assertEqual(trs[2]["qc_code"], "SJ_OBVIOUS_PRE_DIP")
        self.assertEqual(trs[2]["qc_status"], QC_INVALID)
        self.assertIsNone(trs[2]["metrics"]["h_imp_cm"])
        self.assertIsNotNone(trs[2]["metrics"]["h_ft_cm"])  # Flight-time retained for replay only!
        self.assertIsNotNone(trs[2]["metrics"]["events_s"]["takeoff_s"])

        self.assertEqual(trs[3]["qc_code"], "SJ_STANDARD")
        self.assertEqual(trs[3]["qc_status"], QC_VALID)

        # Standard EUR must use ONLY Trial 4 (VALID SJ ~43.5 cm), NOT Trial 2 (REFERENCE 45.0 cm) or Trial 3 (OBVIOUS PRE-DIP 47.0 cm)
        sj_raw = trs[3]["metrics"]["h_imp_cm_raw"]
        cmj_raw = trs[4]["metrics"]["h_imp_cm_raw"]
        cmja_raw = trs[5]["metrics"]["h_imp_cm_raw"]
        self.assertAlmostEqual(sess["summary"]["eur"]["standard_impulse_eur"], round(cmj_raw / sj_raw, 3), places=3)

        # Arm-swing gain: CMJA - CMJ (cm) and (CMJA - CMJ) / CMJ * 100% using full pre-rounding precision
        self.assertAlmostEqual(sess["summary"]["arm_swing_gain"]["gain_cm"], round(cmja_raw - cmj_raw, 2), places=2)
        self.assertAlmostEqual(
            sess["summary"]["arm_swing_gain"]["gain_pct"],
            round((cmja_raw - cmj_raw) / cmj_raw * 100.0, 1),
            places=1,
        )

        # Verify unified max-normalized bilateral asymmetry algebra on CMJ metrics: |L - R| / max(L, R) * 100%
        bil = sess["summary"]["bilateral_cmj"]
        for key in ("braking_impulse", "braking_peak_force", "propulsive_peak_power", "concentric_impulse", "concentric_net_impulse"):
            m = trs[4]["metrics"]["bilateral"][key]
            l_v, r_v = m["left"], m["right"]
            expected_asym = abs(l_v - r_v) / max(l_v, r_v) * 100.0
            self.assertAlmostEqual(m["asym_pct"], expected_asym, places=6)
            self.assertAlmostEqual(m["asym_pct"] + m["lsi_pct"], 100.0, places=6)
            self.assertAlmostEqual(m["left_pct"] + m["right_pct"], 100.0, places=6)
            self.assertIsNotNone(bil[key]["asym_pct"])

    def test_pogo_initiation_strip_pseudo_flight_and_abnormal_hop_interception(self):
        # Construct Pogo trial with:
        #   - Initiation jump (410 ms flight) -> MUST be stripped
        #   - Rebound #1: normal (190 ms GCT, 520 ms flight -> ~33.2 cm)
        #   - Rebound #2: normal (192 ms GCT, 524 ms flight -> ~33.7 cm)
        #   - Pseudo-flight glitch of 20 ms (< 40 ms) before Rebound #3
        #   - Rebound #3: distorted abnormal flight 1290 ms (> 1000 ms, ~204 cm) -> MUST be intercepted & excluded from PB!
        #   - Rebound #4: normal (188 ms GCT, 518 ms flight -> ~32.9 cm)
        #   - Rebound #5: normal (190 ms GCT, 522 ms flight -> ~33.4 cm)
        fs = 500
        dt = 1.0 / fs
        bw_n = 78.0 * G_ACCEL
        segs = [
            np.full(int(0.45 * fs), bw_n),
            bw_n + 1.4 * bw_n * np.sin(np.linspace(0, np.pi, int(0.22 * fs))),
            np.zeros(int(0.41 * fs)),  # Initiation flight (stripped!)
        ]

        def _c(ms):
            k = int(round((ms / 1000.0) * fs))
            return 3.5 * bw_n * (np.sin(np.linspace(0.04, np.pi - 0.04, k)) ** 0.85)

        # Rebound 1 & 2
        segs.extend([_c(190), np.zeros(int(0.520 * fs))])
        segs.extend([_c(192), np.zeros(int(0.524 * fs))])
        # Contact 3 followed by 1290ms distorted flight (>1000ms)
        segs.extend([_c(195), np.zeros(int(1.290 * fs))])
        # Rebound 4 & 5
        segs.extend([_c(188), np.zeros(int(0.518 * fs))])
        segs.extend([_c(190), np.zeros(int(0.522 * fs))])
        # Final landing with a 20ms (<40ms) pseudo-flight bounce right after landing
        segs.extend([_c(90), np.zeros(int(0.020 * fs)), np.full(int(0.80 * fs), bw_n)])

        f_tot = np.concatenate(segs)
        t = np.arange(f_tot.size, dtype=np.float64) * dt
        csv_txt = _to_csv_lines([
            ("ATH_PG", "连续跳受试者", "2026-12-16", "11:00:00", "连续5跳", 1, "", "叉腰", "", "78.0", "true", t, f_tot * 0.52, t, f_tot * 0.48)
        ])
        res = process_partner_csv(csv_txt)
        tr = res["athlete_sessions"][0]["trials"][0]
        m = tr["metrics"]

        # Initiation jump was stripped -> 5 rebound hops analyzed, 1 distorted (>1000ms) excluded -> 4 valid scored hops
        self.assertEqual(len(m["pogo_rebounds_all"]), 5)
        self.assertEqual(m["pogo_valid_count"], 4)
        self.assertGreaterEqual(len(m["pogo_pseudo_flights"]), 1)
        # Best height must be ~33.7 cm (from valid hops), NEVER 204 cm from the 1290ms distorted hop!
        self.assertLess(m["pogo_best_height_cm"], 40.0)
        self.assertGreater(m["pogo_best_height_cm"], 30.0)
        self.assertEqual(tr["qc_status"], QC_REFERENCE)

    def test_dj_mass_backfill_extra_jump_interception_tts_releave_and_mass_drift_warning(self):
        fs = 500
        dt = 1.0 / fs
        # 1) Two clean CMJ trials at 85.0 kg + one drifted SJ trial at 88.4 kg (+3.4 kg / +4.0% > 2kg & 2.5% threshold!)
        t_c1, fl_c1, fr_c1 = _synth_cmj(bw_kg=85.0, h_cm=50.0, fs=fs)
        t_c2, fl_c2, fr_c2 = _synth_cmj(bw_kg=85.1, h_cm=51.0, fs=fs)
        t_s_drift, fl_sd, fr_sd = _synth_sj(bw_kg=88.4, h_cm=43.0, fs=fs, quiet_s=2.2, dip_n=0.0)

        # 2) Valid DJ (30cm box, no quiet standing, bw_kg column empty -> must backfill ~85.05 kg from clean CMJ!)
        bw_ref = 85.0
        bw_n = bw_ref * G_ACCEL
        v_imp = math.sqrt(2.0 * G_ACCEL * 0.30)
        v_to = math.sqrt(2.0 * G_ACCEL * 0.46)
        gct_s = 0.23
        gct_n = int(round(gct_s * fs))
        fl_n = int(round((2.0 * v_to / G_ACCEL) * fs))
        shape = np.sin(np.linspace(0.05, np.pi - 0.05, gct_n)) ** 0.8
        c_wave = shape * ((bw_ref * (v_to + v_imp) + bw_n * gct_s) / float(trapezoid(shape, dx=dt)))
        tail_t = np.arange(int(0.95 * fs)) * dt
        tail_f = bw_n + 1.8 * bw_n * np.exp(-0.5 * ((tail_t - 0.04) / 0.025) ** 2)
        f_dj_ok = np.concatenate([np.zeros(int(0.35 * fs)), c_wave, np.zeros(fl_n), tail_f])
        t_dj_ok = np.arange(f_dj_ok.size, dtype=np.float64) * dt

        # 3) Invalid DJ with extra jump / leave-and-return after landing
        f_dj_extra = np.concatenate([f_dj_ok, np.zeros(int(0.25 * fs)), tail_f])
        t_dj_extra = np.arange(f_dj_extra.size, dtype=np.float64) * dt

        # 4) TTS Trial 1: re-leaves plate (<20N for 60ms) before achieving 1.00s stability -> TTS_RELEFT_PLATE
        obs_t = np.arange(int(2.3 * fs), dtype=np.float64) * dt
        tts_f_bad = np.full(obs_t.size, bw_n, dtype=np.float64)
        tts_f_bad[: int(0.08 * fs)] = 2.4 * bw_n
        tts_f_bad[int(0.35 * fs) : int(0.42 * fs)] = 0.0  # Re-left plate!
        f_tts_bad_l = np.concatenate([np.zeros(int(0.35 * fs)), tts_f_bad])
        t_tts_bad = np.arange(f_tts_bad_l.size, dtype=np.float64) * dt

        # 5) TTS Trial 2: Right foot lands on Right plate, stabilizes at 0.55s and holds within ±5% BW for >=1.00s
        tts_f_ok = bw_n + 1.9 * bw_n * np.exp(-0.5 * ((obs_t - 0.035) / 0.02) ** 2) + 0.35 * bw_n * np.exp(-4.2 * obs_t) * np.cos(2 * np.pi * 3.5 * obs_t)
        lock_i = int(0.55 * fs)
        tts_f_ok[lock_i:] = bw_n * (1.0 + 0.015 * np.sin(2.0 * np.pi * 1.8 * obs_t[lock_i:]))
        f_tts_ok_r = np.concatenate([np.zeros(int(0.35 * fs)), tts_f_ok])
        t_tts_ok = np.arange(f_tts_ok_r.size, dtype=np.float64) * dt

        csv_txt = _to_csv_lines([
            ("ATH_BF", "回填受试者", "2026-12-16", "15:10:00", "CMJ", 1, "", "叉腰", "", "", "true", t_c1, fl_c1, t_c1, fr_c1),
            ("ATH_BF", "回填受试者", "2026-12-16", "15:12:00", "CMJ", 2, "", "叉腰", "", "", "true", t_c2, fl_c2, t_c2, fr_c2),
            ("ATH_BF", "回填受试者", "2026-12-16", "15:15:00", "SJ", 1, "", "叉腰", "", "", "true", t_s_drift, fl_sd, t_s_drift, fr_sd),
            ("ATH_BF", "回填受试者", "2026-12-16", "15:20:00", "30cm落台反跳", 1, "", "叉腰", "30", "", "true", t_dj_extra, f_dj_extra * 0.5, t_dj_extra, f_dj_extra * 0.5),
            ("ATH_BF", "回填受试者", "2026-12-16", "15:22:00", "30cm落台反跳", 2, "", "叉腰", "30", "", "true", t_dj_ok, f_dj_ok * 0.52, t_dj_ok, f_dj_ok * 0.48),
            ("ATH_BF", "回填受试者", "2026-12-16", "15:25:00", "单腿落地稳定性", 1, "左腿", "叉腰", "30", "", "true", t_tts_bad, f_tts_bad_l, t_tts_bad, np.full_like(t_tts_bad, 0.2)),
            ("ATH_BF", "回填受试者", "2026-12-16", "15:27:00", "单腿落地稳定性", 2, "右腿", "叉腰", "30", "", "true", t_tts_ok, np.full_like(t_tts_ok, 0.2), t_tts_ok, f_tts_ok_r),
        ])

        res = process_partner_csv(csv_txt)
        sess = res["athlete_sessions"][0]
        trs = sess["trials"]

        # Mass drift alert triggered on SJ trial (#3) AND original mass (~88.4 kg) preserved on that trial!
        self.assertEqual(len(sess["summary"]["mass_qc"]["drift_warnings"]), 1)
        self.assertAlmostEqual(trs[2]["metrics"]["bw_kg"], 88.4, delta=0.25)
        # Backfill reference mass used clean CMJ trials (~85.05 kg), unaffected by the 88.4 kg drifted trial
        self.assertAlmostEqual(sess["summary"]["mass_qc"]["backfill_reference_bw_kg"], 85.05, delta=0.25)

        # DJ #1 intercepted as extra jump / leave-and-return; DJ #2 valid with backfilled mass & impulse height ~46 cm
        self.assertEqual(trs[3]["qc_code"], "DJ_EXTRA_JUMP_OR_RETURN")
        self.assertEqual(trs[3]["qc_status"], QC_INVALID)
        self.assertIsNone(trs[3]["metrics"]["h_imp_cm"])

        self.assertEqual(trs[4]["qc_code"], "DJ_VALID")
        self.assertEqual(trs[4]["metrics"]["mass_source"], "same_day_cmj_sj_backfill")
        self.assertAlmostEqual(trs[4]["metrics"]["h_imp_cm"], 46.0, delta=1.5)
        self.assertIsNotNone(trs[4]["metrics"]["rsi_jh"])
        self.assertIsNotNone(trs[4]["metrics"]["ft_gct"])

        # TTS #1 intercepted for re-leaving plate before stabilization; TTS #2 valid on right plate (~0.55 s)
        self.assertEqual(trs[5]["qc_code"], "TTS_RELEFT_PLATE")
        self.assertIsNone(trs[5]["metrics"]["tts_s"])
        self.assertIn("未取得稳定时间", trs[5]["qc_reason"])

        self.assertEqual(trs[6]["qc_code"], "TTS_VALID")
        self.assertEqual(trs[6]["channel"]["active_plate"], "right")
        self.assertEqual(trs[6]["tested_leg"], "R")
        self.assertTrue(0.40 <= trs[6]["metrics"]["tts_s"] <= 0.58)

        # Also verify manual bw_kg_override overrides DJ mass cleanly
        res_ov = process_partner_csv(csv_txt, bw_kg_override=82.0)
        self.assertAlmostEqual(res_ov["athlete_sessions"][0]["trials"][4]["metrics"]["bw_kg"], 82.0, places=2)

    # =========================================================================
    # Module 4 & 5: Coach Decision Engine Graceful Degradation & Standard Templates
    # =========================================================================
    def test_sj_all_predip_and_cmj_only_graceful_degradation_in_coach_engine(self):
        # Athlete B scenario from PDF 1: CMJ is valid (44.0 cm), ALL SJ trials have obvious pre-dip!
        t_c, fl_c, fr_c = _synth_cmj(bw_kg=62.5, h_cm=44.0, fs=500, asym_ecc=5.5, asym_con=3.0)
        t_s1, fl_s1, fr_s1 = _synth_sj(bw_kg=62.5, h_cm=41.5, fs=500, quiet_s=2.2, dip_n=175.0)
        t_s2, fl_s2, fr_s2 = _synth_sj(bw_kg=62.5, h_cm=42.5, fs=500, quiet_s=2.2, dip_n=195.0)

        csv_predip = _to_csv_lines([
            ("ATH_WEI", "魏降级测试", "2026-12-16", "14:00:00", "CMJ", 1, "", "叉腰", "", "", "true", t_c, fl_c, t_c, fr_c),
            ("ATH_WEI", "魏降级测试", "2026-12-16", "14:03:00", "SJ", 1, "", "叉腰", "", "", "true", t_s1, fl_s1, t_s1, fr_s1),
            ("ATH_WEI", "魏降级测试", "2026-12-16", "14:05:00", "SJ", 2, "", "叉腰", "", "", "true", t_s2, fl_s2, t_s2, fr_s2),
        ])

        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "qc_test.db")
            out = svc.ingest_csv_batch(csv_predip, filename="魏降级测试_20261216.csv")
            self.assertEqual(out["imported"], 1)
            rep = out["athlete_reports"][0]
            self.assertTrue(rep["accepted"])

            # 1) Standard EUR is strictly None (not 0, not NaN!), while flight-time fallback EUR is populated
            eur_box = rep["summary"]["eur"]
            self.assertIsNone(eur_box["standard_impulse_eur"])
            self.assertIsNotNone(eur_box["flight_time_reference_eur"])
            self.assertEqual(eur_box["flight_time_reference_label"], "腾空法参考 EUR（仅供参考）")

            # Verify full JSON serialization has zero NaN/Infinity tokens
            analysis = svc.get_athlete_analysis("ATH_WEI")
            serialized = json.dumps(analysis, ensure_ascii=False, allow_nan=False)
            self.assertTrue(len(serialized) > 500)

            diag = analysis["diagnosis"]
            brief = analysis["coach_brief"]
            self.assertIsNone(diag["derived"]["eur"])
            self.assertIsNotNone(diag["derived"]["eur_ft_ref"])

            # 2) Asymmetry evaluates normally from CMJ; Strength reports CMJ peak force & power while prompting for barbell/IMTP!
            dims_reg = {d["key"]: d for d in brief["tiers"]["regular"]["dimensions"]}
            dims_eli = {d["key"]: d for d in brief["tiers"]["elite"]["dimensions"]}
            valid_levels = ("elite", "good", "mild", "moderate", "severe")
            self.assertIn(dims_reg["asymmetry"]["level"], valid_levels)
            self.assertIn(dims_eli["asymmetry"]["level"], valid_levels)
            self.assertEqual(dims_reg["strength"]["level"], "missing")
            self.assertIn("蹬地峰值力", dims_reg["strength"]["summary"])
            self.assertIn("爆发功率", dims_reg["strength"]["summary"])

            # 3) Elasticity gracefully degrades EUR without misjudging as low elasticity, surfacing direct 2s hold retest cue!
            el_card = dims_reg["elasticity"]
            self.assertFalse(el_card["is_shortcoming"])
            self.assertIn("静蹲跳均存在明显预下沉，暂不评估弹性利用率", el_card["summary"])
            self.assertIn("2 秒", el_card["summary"])
            self.assertIn("2 秒", json.dumps(el_card["coach_advice"], ensure_ascii=False))
            self.assertNotIn("弹性利用率极低", serialized)
            self.assertNotIn("下蹲没借上皮筋回弹劲", serialized)

            # 4) Strict Zero-Jargon Gate check across the entire coach_brief!
            for text in _walk_strings(brief):
                m = FORBIDDEN_JARGON.search(text)
                self.assertIsNone(m, f"Forbidden jargon {m.group(0) if m else ''} leaked in coach_brief: {text}")

            # 5) Also test CMJ-only partial upload (zero SJ trials): missing sex stays ungraded on sex-dependent elasticity,
            #    then recalculates to a graded tier once coach confirms sex on the profile!
            csv_cmj_only = _to_csv_lines([
                ("ATH_CMJ_ONLY", "仅测反向跳队员", "2026-12-16", "16:00:00", "CMJ", 1, "", "叉腰", "", "", "true", t_c, fl_c, t_c, fr_c),
            ])
            out2 = svc.ingest_csv_batch(csv_cmj_only)
            self.assertEqual(out2["imported"], 1)
            an2 = svc.get_athlete_analysis("ATH_CMJ_ONLY")
            b2 = an2["coach_brief"]
            dims2 = {d["key"]: d for d in b2["tiers"]["regular"]["dimensions"]}
            self.assertIn(dims2["asymmetry"]["level"], valid_levels)
            self.assertEqual(dims2["elasticity"]["level"], "ungraded")
            self.assertIn("蹬地峰值力", dims2["strength"]["summary"])
            for text in _walk_strings(b2):
                self.assertIsNone(FORBIDDEN_JARGON.search(text))
            svc.db.upsert_athlete({"id": "ATH_CMJ_ONLY", "sex": "male"})
            an2_confirmed = svc.get_athlete_analysis("ATH_CMJ_ONLY")
            dims2_conf = {d["key"]: d for d in an2_confirmed["coach_brief"]["tiers"]["regular"]["dimensions"]}
            self.assertIn(dims2_conf["elasticity"]["level"], valid_levels)

    def test_standardized_templates_and_http_api_end_to_end(self):
        tpl_empty = ROOT / "sample_data" / "template_empty.csv"
        tpl_valid = ROOT / "sample_data" / "sample_valid.csv"
        spec_doc = ROOT / "PARTNER_CSV_SPEC.md"
        self.assertTrue(tpl_empty.is_file(), "Missing sample_data/template_empty.csv")
        self.assertTrue(tpl_valid.is_file(), "Missing sample_data/sample_valid.csv")
        self.assertTrue(spec_doc.is_file(), "Missing PARTNER_CSV_SPEC.md")

        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "http_e2e.db")
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(svc))
            port = server.server_address[1]
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            try:
                # POST sample_valid.csv directly to /api/v1/ingest/csv (auto-detects partner dual-plate stream)
                req_body = json.dumps({
                    "csv_text": tpl_valid.read_text(encoding="utf-8"),
                    "filename": "sample_valid.csv",
                    "deduplicate": True,
                }).encode("utf-8")
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/v1/ingest/csv",
                    data=req_body,
                    headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    self.assertEqual(resp.status, 200)
                    data = json.loads(resp.read().decode("utf-8"))

                self.assertEqual(data["mode"], "partner_dual_plate_waveform")
                self.assertEqual(data["total_trials"], 9)
                self.assertEqual(data["imported"], 1)

                # Fetch full workbench analysis JSON via GET /api/v1/athletes/ATH_SAMPLE_01/analysis
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/athletes/ATH_SAMPLE_01/analysis", timeout=10) as r2:
                    self.assertEqual(r2.status, 200)
                    analysis = json.loads(r2.read().decode("utf-8"))

                self.assertEqual(analysis["waveforms"]["source"], "channel_b_raw")
                self.assertIsNotNone(analysis["waveforms"]["current"]["series"]["fz_l_n"])
                self.assertIsNotNone(analysis["diagnosis"]["derived"]["eur"])
                self.assertIsNotNone(analysis["diagnosis"]["derived"]["arm_swing_gain_cm"])
                self.assertIsNotNone(analysis["diagnosis"]["derived"]["cmj_asym_power"])
                for text in _walk_strings(analysis["coach_brief"]):
                    self.assertIsNone(FORBIDDEN_JARGON.search(text))
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()

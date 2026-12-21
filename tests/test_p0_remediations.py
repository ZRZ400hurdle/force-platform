"""
P0 Remediation Regression Suite (Items 01–05).

Covers:
  01. Dual-plate CMJ unification across Lab (waveform_engine), Quick (Trial / cross_inference),
      and Partner/Group CSV, plus strict separation of gross vs net (equal-BW & plate-quiet) impulses
      and independent concentric_net_impulse integration.
  02. Blocking mixed / partially-unspecified height-method official EUR while preserving independent
      uniform_eur, legacy unspecified reference isolation, and SJ local-waveform pre-dip conflict states.
  03. Preserving measured scores while suspending sex-dependent grading when sex is missing or 'unknown',
      without silent 'male' fallback, while keeping confirmed profile sex inheritance and rejecting invalid enums.
  04. Three-state separation of system proposal ('pending'), coach confirmation ('accepted' / 'rejected'),
      and executed weekly plan (proposed_weekly_plan vs confirmed_weekly_plan), strict session/rule validation,
      idempotent repeat decisions, staleness detection, and actionable adoption-rate denominators.
  05. Strict separation of fixed 0–100 ms braking RFD (cmj_ecc_rfd_100_kg) from full-braking-phase
      average deceleration RFD (cmj_edrfd_n_s_kg), exact endpoint interpolation, and gap/short-window guards.
"""

from __future__ import annotations

import json
import math
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tests")]

from backend import signal_core, standards
from backend.biomechanics_engine import run_full_diagnosis
from backend.coach import coach_brief
from backend.constants import G_ACCEL
from backend.cross_inference import diagnose as quick_diagnose
from backend.group_csv import parse_files
from backend.metrics import Trial
from backend.partner_csv import process_partner_csv
from backend.prescription_engine import generate_prescription_diff
from backend.report_exporter import generate_latex_report, generate_printable_html_report
from backend.server import WorkbenchService, make_handler
from backend.waveform_engine import analyze_cmj_waveform
from test_group_csv import files as make_register_files
from test_partner_dual_plate_v39 import _synth_cmj, _synth_sj, _to_csv_lines


RAW_DEMO_CSV = (ROOT / "sample_data" / "raw_waveform_1000hz_demo.csv").read_text(encoding="utf-8-sig")


class TestP001DualPlateCmjUnification(unittest.TestCase):
    def test_fixed_window_886_1059_gross_and_net_impulse_exact(self):
        trial = Trial({"csv_text": RAW_DEMO_CSV, "slot": "DL-CMJ"})
        res = signal_core.compute_window_impulses(
            trial.l,
            trial.r,
            886,
            1059,
            dt=0.001,
            bw_n=784.84,
            q_start=trial.q_start,
            q_end=trial.q_end,
        )
        gross = res["gross"]
        net_eq = res["net_equal_half_bw"]
        self.assertAlmostEqual(gross["left"], 106.839675, delta=0.001)
        self.assertAlmostEqual(gross["right"], 93.549355, delta=0.001)
        self.assertAlmostEqual(gross["signed_asym_pct"], 12.4395, delta=0.01)

        self.assertAlmostEqual(net_eq["left"], 38.951015, delta=0.001)
        self.assertAlmostEqual(net_eq["right"], 25.660695, delta=0.001)
        self.assertAlmostEqual(net_eq["signed_asym_pct"], 34.1206, delta=0.01)

    def test_lab_quick_and_partner_cmj_auto_segmentation_and_gross_vs_net_separation(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "p0_01.db")
            lab = svc.ingest_waveform({"csv_text": RAW_DEMO_CSV, "test_type": "CMJ", "save_to_session": False})
            em = lab["waveform"]["extracted_metrics"]
            bil = lab["waveform"]["bilateral_partner"]

            src = {"csv_text": RAW_DEMO_CSV, "slot": "DL-CMJ"}
            trial = Trial(src).measure()
            q_rep = quick_diagnose(src)

            # 1) Same automatic segmentation: time-to-takeoff within 1 sample (1 ms at 1000 Hz)
            self.assertAlmostEqual(em["cmj_ttt_ms"], trial.metrics["takeoffMs"], delta=1.0)
            # 2) Same primary jump height method ('impulse') & value (~51.33 cm)
            self.assertEqual(trial.metrics["primaryHeightMethod"], "impulse")
            self.assertAlmostEqual(em["cmj_h_cm"], trial.metrics["heightCm"], delta=0.05)
            self.assertAlmostEqual(em["cmj_h_ft_cm"], trial.metrics["flightHeightCm"], delta=0.05)
            # mRSI matches active height method / takeoff duration
            self.assertAlmostEqual(
                trial.metrics["rsiMod"],
                (trial.metrics["heightCm"] / 100.0) / (trial.metrics["takeoffMs"] / 1000.0),
                places=4,
            )

            # 3) Gross braking asymmetry is primary project default (~12.44%), net equal-BW (~34.12%) kept separate
            self.assertAlmostEqual(em["cmj_asym_ecc_pct"], trial.metrics["brakeGrossAsymPct"], delta=0.05)
            self.assertAlmostEqual(
                em["cmj_asym_ecc_net_equal_bw_pct"],
                trial.metrics["brakeNetEqualBwAsymPct"],
                delta=0.05,
            )
            # Legacy brakeAsymPct retains explicit net-equal-BW semantics while cross_inference reads gross
            self.assertAlmostEqual(trial.metrics["brakeAsymPct"], trial.metrics["brakeNetEqualBwAsymPct"], places=4)
            self.assertEqual(lab["standards"]["screen"], "复核")
            self.assertEqual(q_rep["risk"], "yellow")

            # 4) concentric_net_impulse is computed independently, NEVER copied from concentric_impulse!
            self.assertNotEqual(
                bil["concentric_impulse"]["signed_asym_pct"],
                bil["concentric_net_impulse"]["signed_asym_pct"],
            )

            # 5) Partner CSV pipeline also computes concentric_net_impulse independently
            arr = np.loadtxt(RAW_DEMO_CSV.splitlines(), delimiter=",", skiprows=1)
            partner_text = _to_csv_lines([
                (
                    "P01", "测试队员", "2026-12-01", "09:00:00", "CMJ", 1,
                    "", "akimbo", "", "", 1,
                    arr[:, 0], arr[:, 1], arr[:, 0], arr[:, 2],
                )
            ])
            p_res = process_partner_csv(partner_text)
            p_trial = p_res["athlete_sessions"][0]["trials"][0]
            p_bil = p_trial["metrics"]["bilateral"]
            self.assertAlmostEqual(p_trial["metrics"]["ttt_ms"], em["cmj_ttt_ms"], delta=1.5)
            self.assertAlmostEqual(p_trial["metrics"]["h_imp_cm"], em["cmj_h_cm"], delta=0.05)
            self.assertNotEqual(
                p_bil["concentric_impulse"]["signed_asym_pct"],
                p_bil["concentric_net_impulse"]["signed_asym_pct"],
            )

    def test_manual_marker_override_recomputes_live_and_records_provenance(self):
        base = Trial({"csv_text": RAW_DEMO_CSV, "slot": "DL-CMJ"}).measure()
        pub = base.public()
        shifted_markers = dict(pub["markers"])
        shifted_markers["brakeMs"] = round(shifted_markers["brakeMs"] + 25.0, 3)
        shifted_markers["takeoffMs"] = round(shifted_markers["takeoffMs"] - 15.0, 3)
        edited = Trial({**pub, "markers": shifted_markers}).measure()
        self.assertEqual(edited.metrics["markerSource"], "manual")
        self.assertIn("brakeMs", edited.metrics["manualMarkerDiffMs"])
        self.assertNotEqual(edited.metrics["brakeGrossAsymPct"], base.metrics["brakeGrossAsymPct"])
        self.assertNotEqual(edited.metrics["heightCm"], base.metrics["heightCm"])

    def test_bilateral_symmetry_invariants_swap_zero_negative_single_gap_and_multifs(self):
        arr = np.loadtxt(RAW_DEMO_CSV.splitlines(), delimiter=",", skiprows=1)
        l_ch, r_ch = arr[:, 1], arr[:, 2]

        # Left/Right swap flips sign, preserves magnitude
        w_orig = analyze_cmj_waveform(l_ch, r_ch, fs=1000, test_type="CMJ")
        w_swap = analyze_cmj_waveform(r_ch, l_ch, fs=1000, test_type="CMJ")
        self.assertAlmostEqual(
            w_orig["extracted_metrics"]["cmj_asym_ecc_pct"],
            -w_swap["extracted_metrics"]["cmj_asym_ecc_pct"],
            places=5,
        )

        # Perfectly symmetric signal -> 0.0%
        mid = 0.5 * (l_ch + r_ch)
        w_sym = analyze_cmj_waveform(mid, mid, fs=1000, test_type="CMJ")
        self.assertAlmostEqual(w_sym["extracted_metrics"]["cmj_asym_ecc_pct"], 0.0, places=6)

        # Negative net impulse, dual-zero, and missing side return None (never 0.0 fake symmetry!)
        neg_res = signal_core.compute_window_impulses(
            np.full(100, 150.0), np.full(100, 420.0), 0, 99, dt=0.001, bw_n=800.0
        )
        self.assertLess(neg_res["net_equal_half_bw"]["left"], 0.0)
        self.assertIsNone(neg_res["net_equal_half_bw"]["asym_pct"])
        self.assertIsNone(neg_res["net_equal_half_bw"]["signed_asym_pct"])

        zero_res = signal_core.compute_window_impulses(np.zeros(50), np.zeros(50), 0, 49, dt=0.001)
        self.assertIsNone(zero_res["gross"]["asym_pct"])

        # Timestamp gap crossing active window invalidates asymmetry grading and flags review
        t_gapped = np.arange(l_ch.size, dtype=float) * 0.001
        t_gapped[950:] += 0.085  # 85 ms wireless packet dropout inside braking window!
        gap_imp = signal_core.compute_window_impulses(l_ch, r_ch, 886, 1059, t_s=t_gapped, dt=0.001, bw_n=784.84)
        self.assertEqual(gap_imp["status"], "gap_review")
        self.assertIsNone(gap_imp["gross"]["asym_pct"])

        # Analytic continuous CMJ function F_L(t), F_R(t) evaluated at 250 / 500 / 1000 Hz agrees consistently
        def _analytic_cmj_at_fs(fs_hz: int):
            bw_kg = 78.0
            bw_n = bw_kg * 9.81
            v_to = math.sqrt(2.0 * 9.81 * 0.44)
            fl_dur = 2.0 * v_to / 9.81
            t = np.arange(0.0, 2.80, 1.0 / fs_hz, dtype=np.float64)
            f_tot = np.full_like(t, bw_n)
            # Smooth unweighting [0.70, 0.92] s: -A * sin(pi * tau)
            a_unw = 0.62 * bw_n
            m_u = (t >= 0.70) & (t < 0.92)
            f_tot[m_u] = bw_n - a_unw * np.sin(np.pi * (t[m_u] - 0.70) / 0.22)
            # Braking + propulsion [0.92, 1.38] s: exact impulse balance -> J_net = m * v_to
            # Analytic integral of A * sin(pi * tau) over width W is A * 2 * W / pi
            j_unw_loss = a_unw * 2.0 * 0.22 / math.pi
            req_pos_j = j_unw_loss + bw_kg * v_to
            a_push = req_pos_j * math.pi / (2.0 * 0.46)
            m_p = (t >= 0.92) & (t < 1.38)
            f_tot[m_p] = bw_n + a_push * np.sin(np.pi * (t[m_p] - 0.92) / 0.46)
            # Flight [1.38, 1.38 + fl_dur] s
            t_land = 1.38 + fl_dur
            f_tot[(t >= 1.38) & (t < t_land)] = 0.0
            # Landing + quiet stabilization
            m_l = t >= t_land
            tau_l = t[m_l] - t_land
            f_tot[m_l] = bw_n + 1.8 * bw_n * np.exp(-0.5 * ((tau_l - 0.045) / 0.025) ** 2) - 0.35 * bw_n * np.exp(-0.5 * ((tau_l - 0.14) / 0.045) ** 2)
            # Deterministic smooth bilateral split (54% left / 46% right during braking, 51% / 49% elsewhere)
            share_l = np.full_like(t, 0.50)
            share_l[(t >= 0.92) & (t < 1.15)] = 0.535
            share_l[(t >= 1.15) & (t < 1.38)] = 0.510
            return f_tot * share_l, f_tot * (1.0 - share_l)

        heights_by_fs = {}
        asym_by_fs = {}
        for fs in (250, 500, 1000):
            fl, fr = _analytic_cmj_at_fs(fs)
            wf = analyze_cmj_waveform(fl, fr, fs=fs, test_type="CMJ")
            heights_by_fs[fs] = wf["extracted_metrics"]["cmj_h_cm"]
            asym_by_fs[fs] = abs(wf["extracted_metrics"]["cmj_asym_ecc_pct"])
        self.assertAlmostEqual(heights_by_fs[250], heights_by_fs[1000], delta=0.5)
        self.assertAlmostEqual(heights_by_fs[500], heights_by_fs[1000], delta=0.25)
        self.assertAlmostEqual(asym_by_fs[250], asym_by_fs[1000], delta=0.35)

        # Exact boundary consistency at 9.99%, 10.0%, 15.0%, 15.01%
        for gap, exp_screen, exp_quick_level in (
            (9.99, "通过", "green"),
            (10.0, "复核", "yellow"),
            (15.0, "复核", "yellow"),
            (15.01, "限制", "red"),
        ):
            d = run_full_diagnosis({"bw_kg": 75.0, "sex": "male", "cmj_h_cm": 42.0, "cmj_asym_ecc": gap})
            self.assertEqual(d["standards"]["screen"], exp_screen)
            self.assertEqual(signal_core.classify_asymmetry_review_band(gap)["quick_level"], exp_quick_level)


class TestP002BlockMixedHeightMethodEur(unittest.TestCase):
    def test_same_and_mixed_height_method_eur_combinations(self):
        # 1) Impulse 45 / Impulse 38 -> official EUR = 45/38, standard_impulse_eur = 45/38
        s_imp = parse_files(make_register_files([
            "CMJ,1,,已采用,冲量法 (cm),45,47,,",
            "SJ,2,,已采用,冲量法 (cm),38,40,,",
            "TTS,1,L,已采用,稳定 (s),0.81,,80,",
        ]))["athlete_sessions"][0]
        d_imp = run_full_diagnosis(s_imp["workbench_payload"])
        self.assertAlmostEqual(s_imp["summary"]["eur"]["standard_impulse_eur"], 45 / 38, places=7)
        self.assertAlmostEqual(d_imp["derived"]["eur"], 45 / 38, places=7)

        # 2) Impulse 45 / Flight-time 38 -> official EUR is None, HEIGHT_METHOD_MISMATCH, uniform_eur=1.175 preserved
        s_mix = parse_files(make_register_files([
            "CMJ,1,,已采用,冲量法 (cm),45,47,,",
            "SJ,2,,已采用,腾空法 (cm),38,40,,",
            "TTS,1,L,已采用,稳定 (s),0.81,,80,",
        ]))["athlete_sessions"][0]
        d_mix = run_full_diagnosis(s_mix["workbench_payload"])
        self.assertIsNone(s_mix["summary"]["eur"]["standard_impulse_eur"])
        self.assertIsNone(d_mix["derived"]["eur"])
        self.assertEqual(d_mix["metric_meta"]["eur"]["status"], "not_comparable")
        self.assertEqual(d_mix["metric_meta"]["eur"]["reason"], "HEIGHT_METHOD_MISMATCH")
        ratios_mix = {r["key"]: r["value"] for r in d_mix["ratios"]}
        self.assertNotIn("eur", ratios_mix)
        self.assertAlmostEqual(ratios_mix["uniform_eur"], 1.175, places=6)
        self.assertTrue(any("EUR" in w["message"] or "测高" in w["message"] for w in d_mix["dirty_data_gate"]["warnings"]))

        # 3) Flight-time 45 / Flight-time 38 -> FT EUR valid, standard_impulse_eur is None
        s_ft = parse_files(make_register_files([
            "CMJ,1,,已采用,腾空法 (cm),45,47,,",
            "SJ,2,,已采用,腾空法 (cm),38,40,,",
            "TTS,1,L,已采用,稳定 (s),0.81,,80,",
        ]))["athlete_sessions"][0]
        d_ft = run_full_diagnosis(s_ft["workbench_payload"])
        self.assertIsNone(s_ft["summary"]["eur"]["standard_impulse_eur"])
        self.assertAlmostEqual(d_ft["derived"]["eur"], 45 / 38, places=7)
        self.assertEqual(d_ft["metric_meta"]["eur"]["method"], "ft")

        # 4) Impulse 45 / Unspecified ('跳高 (cm)') 38 -> official EUR is None, HEIGHT_METHOD_UNSPECIFIED
        s_unsp = parse_files(make_register_files([
            "CMJ,1,,已采用,冲量法 (cm),45,47,,",
            "SJ,2,,已采用,跳高 (cm),38,40,,",
            "TTS,1,L,已采用,稳定 (s),0.81,,80,",
        ]))["athlete_sessions"][0]
        d_unsp = run_full_diagnosis(s_unsp["workbench_payload"])
        self.assertIsNone(s_unsp["summary"]["eur"]["standard_impulse_eur"])
        self.assertIsNone(d_unsp["derived"]["eur"])
        self.assertEqual(d_unsp["metric_meta"]["eur"]["reason"], "HEIGHT_METHOD_UNSPECIFIED")

        # 5) SJ-only register does NOT mutate cmj_height_method to 'impulse'
        s_sj_only = parse_files(make_register_files([
            "SJ,1,,已采用,冲量法 (cm),38,40,,",
            "TTS,1,L,已采用,稳定 (s),0.81,,80,",
        ]))["athlete_sessions"][0]
        self.assertNotEqual(s_sj_only["workbench_payload"].get("cmj_height_method"), "impulse")
        self.assertEqual(s_sj_only["workbench_payload"].get("sj_height_method"), "impulse")

        # 6) Legacy summary with BOTH methods unspecified: keeps eur_legacy_ref, excludes from grading & prescription
        d_leg = run_full_diagnosis({
            "bw_kg": 75.0,
            "sex": "male",
            "cmj_h_cm": 54.0,
            "sj_h_cm": 40.0,  # 1.35 -> would trigger above_window & P2_MICRO_PARAMS if treated as official EUR!
            "reported_eur": 1.35,
            "cmja_h_cm": 60.0,
            "sja_h_cm": 45.0,
        })
        self.assertIsNone(d_leg["derived"]["eur"])
        self.assertAlmostEqual(d_leg["derived"]["eur_legacy_ref"], 54.0 / 40.0, places=6)
        self.assertEqual(d_leg["metric_meta"]["eur"]["status"], "legacy_reference_only")
        self.assertFalse(d_leg["metric_meta"]["eur"]["eligible_for_grading"])
        eur_tb = next(x for x in d_leg["standards"]["tier_benchmarks"] if x["key"] == "eur")
        self.assertNotIn(eur_tb["grade"], ("elite", "regular", "below_regular", "above_window"))
        presc_leg = generate_prescription_diff(d_leg)
        self.assertNotIn("P2_MICRO_PARAMS", [c["rule_id"] for c in presc_leg["diff_cards"]])

    def test_device_adopted_sj_with_local_predip_conflict_and_adopted_vs_backup_selection(self):
        # Device register marked SJ as '已采用', but companion waveform has obvious pre-dip!
        t_c, lc, rc = _synth_cmj(h_cm=45.0)
        t_s, ls, rs = _synth_sj(h_cm=38.0, dip_n=95.0)  # Obvious pre-dip > 5% BW
        wave_csv = _to_csv_lines([
            ("P_CONF", "冲突队员", "2026-01-01", "09:00:01", "CMJ", 1, "", "akimbo", "", 80, 1, t_c, lc, t_c, rc),
            ("P_CONF", "冲突队员", "2026-01-01", "09:02:01", "SJ", 1, "", "akimbo", "", 80, 1, t_s, ls, t_s, rs),
        ])
        reg_header = (
            "athlete_id,队员,日期,test_type,trial_index,腿侧,原组测状态,原指标及单位,"
            "原合格成绩,统一复算冲量跳高 (cm),落地稳定测试参考体重 (kg),直腿跳现场选中序号\n"
        )
        reg_text = "\ufeff" + reg_header + "\n".join([
            "P_CONF,冲突队员,2026-01-01,CMJ,1,,已采用,冲量法 (cm),45,,80,",
            "P_CONF,冲突队员,2026-01-01,SJ,1,,已采用,冲量法 (cm),38,,80,",
        ])
        parsed = parse_files([
            {"name": "index.csv", "text": reg_text},
            {"name": "waves.csv", "text": wave_csv},
        ])
        wp = parsed["athlete_sessions"][0]["workbench_payload"]
        self.assertEqual(wp["sj_h_cm"], 38.0)  # Device raw score preserved
        self.assertNotEqual(wp["sj_qc_status"], "valid")  # Must NOT overwrite pre-dip conflict with 'valid'!
        diag = run_full_diagnosis(wp)
        self.assertIsNone(diag["derived"]["eur"])
        self.assertEqual(diag["metric_meta"]["eur"]["status"], "qc_conflict_pending_review")

        # Positive guard: Adopted 42 cm vs Backup 55 cm preserves 42 cm, trial #1 waveform, and skips duplicate
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "p0_02_sel.db")
            samples = []
            for i, h in ((1, 42), (2, 55)):
                t, l, r = _synth_cmj(h_cm=h)
                samples.append(("P", "测试员", "2026-01-01", f"09:00:0{i}", "CMJ", i, "", "akimbo", "", 80, 1, t, l, t, r))
            batch = make_register_files([
                "CMJ,1,,已采用,冲量法 (cm),42,42,,",
                "CMJ,2,,合格备选,冲量法 (cm),55,55,,",
            ])
            batch.append({"name": "waves.csv", "text": _to_csv_lines(samples)})
            self.assertEqual(svc.ingest_group(batch)["imported"], 1)
            saved = svc.get_athlete_analysis("P")
            self.assertEqual(saved["diagnosis"]["derived"]["cmj_h_cm"], 42.0)
            self.assertEqual(saved["waveforms"]["current"]["source_trial_index"], 1)
            self.assertEqual(svc.ingest_group(batch)["skipped_duplicates"], 1)


class TestP003MissingSexUngradedPreservation(unittest.TestCase):
    def test_missing_and_unknown_sex_preserve_measurements_without_male_fallback(self):
        for sex_input in (None, "unknown", "未知"):
            payload = {
                "bw_kg": 70.0,
                "cmj_h_cm": 35.0,
                "cmj_ttt_ms": 650.0,
                "cmj_height_method": "impulse",
                "tts_30_ms": 920.0,
                "cmj_asym_ecc": 4.5,
            }
            if sex_input is not None:
                payload["sex"] = sex_input
            diag = run_full_diagnosis(payload)
            self.assertEqual(diag["normalized_input"]["sex"], "unknown")
            tb = {x["key"]: x for x in diag["standards"]["tier_benchmarks"]}
            # Sex-dependent metric preserves raw value 35.0 cm, returns ungraded_missing_sex (NOT below_regular!)
            self.assertEqual(tb["cmj_h_cm"]["value"], 35.0)
            self.assertEqual(tb["cmj_h_cm"]["grade"], "ungraded_missing_sex")
            self.assertIn("补充", tb["cmj_h_cm"]["grade_label"])
            # Sex-independent metrics continue grading normally!
            self.assertIn(tb["tts_30_ms"]["grade"], ("regular", "elite"))
            self.assertIn(tb["cmj_asym_ecc_abs"]["grade"], ("regular", "elite"))
            # Overview sex-dependent axes withhold male limits while keeping value
            ov_pool = {r["key"]: r for r in diag["overview"]["ability"] + diag["overview"]["extra_ability"]}
            self.assertEqual(ov_pool["cmj"]["value"], 35.0)
            self.assertIsNone(ov_pool["cmj"]["limits"])
            # Coach brief does NOT misclassify 35 cm as a male strength/jump shortcoming!
            brief = coach_brief(diag)
            for tier_mode in ("regular", "elite"):
                st_dim = next(x for x in brief["tiers"][tier_mode]["dimensions"] if x["key"] == "strength")
                self.assertFalse(st_dim["is_shortcoming"])

    def test_sex_persistence_explicit_unknown_no_overwrite_and_invalid_enum_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "p0_03.db")
            # 1) New athlete created without sex defaults to 'unknown' (NOT 'male'!)
            r_new = svc.ingest_summary({
                "athlete_id": "NEW_NO_SEX",
                "athlete_name": "未填性别队员",
                "test_date": "2026-12-01",
                "bw_kg": 70.0,
                "cmj_h_cm": 35.0,
                "cmj_ttt_ms": 650.0,
                "cmj_height_method": "impulse",
            })
            self.assertTrue(r_new["accepted"])
            self.assertEqual(svc.db.get_athlete("NEW_NO_SEX")["sex"], "unknown")
            ana_new = svc.get_athlete_analysis("NEW_NO_SEX")
            cmj_tb = next(x for x in ana_new["diagnosis"]["standards"]["tier_benchmarks"] if x["key"] == "cmj_h_cm")
            self.assertEqual(cmj_tb["grade"], "ungraded_missing_sex")

            # 2) Confirmed female athlete: follow-up omitting sex inherits 'female';
            #    explicit 'unknown' does NOT overwrite stored confirmed 'female' in DB!
            svc.db.upsert_athlete({"id": "FEM_01", "name": "女队员", "sex": "female"})
            svc.ingest_summary({
                "athlete_id": "FEM_01",
                "test_date": "2026-12-05",
                "bw_kg": 62.0,
                "cmj_h_cm": 35.0,
                "cmj_height_method": "impulse",
            })
            ana_fem = svc.get_athlete_analysis("FEM_01")
            fem_tb = next(x for x in ana_fem["diagnosis"]["standards"]["tier_benchmarks"] if x["key"] == "cmj_h_cm")
            self.assertEqual(fem_tb["grade"], "regular")  # Female 35 cm >= 30 cm regular!

            svc.db.upsert_athlete({"id": "FEM_01", "sex": "unknown"})
            self.assertEqual(svc.db.get_athlete("FEM_01")["sex"], "female")

            # 3) Invalid sex value rejected
            with self.assertRaises(ValueError):
                standards.normalize_sex("alien_gender")
            with self.assertRaises(ValueError):
                svc.db.upsert_athlete({"id": "BAD_SEX", "sex": "invalid_xyz"})


class TestP004CoachDecisionThreeStateSeparation(unittest.TestCase):
    def test_unclicked_prescription_defaults_to_pending_with_zero_accepted(self):
        # L3 case from Appendix A
        diag_l3 = run_full_diagnosis({
            "bw_kg": 70.0,
            "sex": "male",
            "cmj_h_cm": 35.0,
            "cmj_ttt_ms": 650.0,
            "cmj_height_method": "impulse",
        })
        presc_l3 = generate_prescription_diff(diag_l3)
        self.assertEqual(presc_l3["summary_counts"]["accepted"], 0)
        self.assertGreaterEqual(presc_l3["summary_counts"]["pending"], 1)
        self.assertTrue(all(c["coach_decision"] == "pending" for c in presc_l3["diff_cards"]))

        # Actionable L2 override: proposed_weekly_plan previews override, confirmed/final_weekly_plan stays unapplied until accepted
        diag_l2 = run_full_diagnosis({
            "sex": "male",
            "bw_kg": 78.0,
            "sq_1rm": 150.0,
            "cmj_h_cm": 44.0,
            "cmj_height_method": "impulse",
            "sj_h_cm": 39.0,
            "sj_height_method": "impulse",
            "sldj_l_h_cm": 22.0,
            "sldj_l_ct_ms": 220.0,
            "sldj_r_h_cm": 19.5,
            "sldj_r_ct_ms": 230.0,
        })
        p_pending = generate_prescription_diff(diag_l2)
        self.assertEqual(p_pending["summary_counts"]["accepted"], 0)
        prop_s2 = next(s for s in p_pending["proposed_weekly_plan"] if s["id"] == "S2_UNILAT")
        conf_s2 = next(s for s in p_pending["confirmed_weekly_plan"] if s["id"] == "S2_UNILAT")
        self.assertIn("+1组", prop_s2.get("override_note", ""))
        self.assertNotIn("+1组", conf_s2.get("override_note", ""))
        self.assertEqual(p_pending["final_weekly_plan"], p_pending["confirmed_weekly_plan"])

        p_accepted = generate_prescription_diff(
            diag_l2,
            coach_decisions={"P3_ASYM_WARN_COMP": {"status": "accepted"}},
        )
        self.assertEqual(p_accepted["summary_counts"]["accepted"], 1)
        conf_s2_acc = next(s for s in p_accepted["confirmed_weekly_plan"] if s["id"] == "S2_UNILAT")
        self.assertIn("+1组", conf_s2_acc.get("override_note", ""))

        # Mandatory P0 safety protection cannot be bypassed by rejecting normal cards
        diag_veto = run_full_diagnosis({
            "sex": "male",
            "bw_kg": 78.0,
            "sq_1rm": 150.0,
            "cmj_h_cm": 44.0,
            "cmj_height_method": "impulse",
            "tts_30_ms": 1580.0,
        })
        p_veto = generate_prescription_diff(
            diag_veto,
            coach_decisions={"P0_SAFETY_VETO": {"status": "rejected"}},
        )
        self.assertTrue(all(s["sets"] == 0 for s in p_veto["confirmed_weekly_plan"]))

    def test_decision_validation_no_null_session_idempotency_staleness_and_adoption_denominator(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "p0_04.db")
            r1 = svc.ingest_summary({
                "athlete_id": "DEC_A",
                "athlete_name": "决策测试A",
                "sex": "male",
                "test_date": "2026-12-10",
                "bw_kg": 78.0,
                "sq_1rm": 150.0,
                "cmj_h_cm": 44.0,
                "cmj_height_method": "impulse",
                "sj_h_cm": 39.0,
                "sj_height_method": "impulse",
                "sldj_l_h_cm": 22.0,
                "sldj_l_ct_ms": 220.0,
                "sldj_r_h_cm": 19.5,
                "sldj_r_ct_ms": 230.0,
            })
            sid_a = r1["session_id"]
            r2 = svc.ingest_summary({
                "athlete_id": "DEC_B",
                "athlete_name": "决策测试B",
                "sex": "male",
                "test_date": "2026-12-10",
                "bw_kg": 76.0,
                "cmj_h_cm": 42.0,
                "cmj_height_method": "impulse",
            })
            sid_b = r2["session_id"]

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(svc))
            th = threading.Thread(target=httpd.serve_forever, daemon=True)
            th.start()
            try:
                def post(path: str, payload: dict):
                    conn = HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
                    conn.request("POST", path, body=json.dumps(payload), headers={"Content-Type": "application/json"})
                    resp = conn.getresponse()
                    data = json.loads(resp.read().decode("utf-8"))
                    conn.close()
                    return resp.status, data

                # Reject NULL session_id, boolean session_id, non-positive session_id, foreign session_id, unknown rule_id
                for bad in (
                    {"athlete_id": "DEC_A", "session_id": None, "rule_id": "P3_ASYM_WARN_COMP", "status": "accepted"},
                    {"athlete_id": "DEC_A", "session_id": True, "rule_id": "P3_ASYM_WARN_COMP", "status": "accepted"},
                    {"athlete_id": "DEC_A", "session_id": 0, "rule_id": "P3_ASYM_WARN_COMP", "status": "accepted"},
                    {"athlete_id": "DEC_A", "session_id": sid_b, "rule_id": "P3_ASYM_WARN_COMP", "status": "accepted"},
                    {"athlete_id": "NO_SUCH", "session_id": sid_a, "rule_id": "P3_ASYM_WARN_COMP", "status": "accepted"},
                    {"athlete_id": "DEC_A", "session_id": sid_a, "rule_id": "NON_EXISTENT_RULE", "status": "accepted"},
                ):
                    code, _ = post("/api/v1/prescription/decision", bad)
                    self.assertIn(code, (400, 404, 422), f"Expected rejection for {bad}, got {code}")

                # Read-only exports before decision never write decisions and show 待确认
                ana0 = svc.get_athlete_analysis("DEC_A", session_id=sid_a)
                self.assertEqual(ana0["prescription"]["summary_counts"]["accepted"], 0)
                html_rep = generate_printable_html_report(ana0["athlete"], ana0["diagnosis"], ana0["prescription"])
                tex_rep = generate_latex_report(ana0["athlete"], ana0["diagnosis"], ana0["prescription"])
                self.assertIn("待确认", html_rep)
                self.assertIn("待确认", tex_rep)
                self.assertEqual(len(svc.db.list_override_audit()), 0)

                # Valid accept + duplicate identical accept stays accepted=1 (no duplicate audit inflation!)
                c1, _ = post("/api/v1/prescription/decision", {
                    "athlete_id": "DEC_A",
                    "session_id": sid_a,
                    "rule_id": "P3_ASYM_WARN_COMP",
                    "status": "accepted",
                    "reason": "同意弱侧补强",
                })
                c2, _ = post("/api/v1/prescription/decision", {
                    "athlete_id": "DEC_A",
                    "session_id": sid_a,
                    "rule_id": "P3_ASYM_WARN_COMP",
                    "status": "accepted",
                    "reason": "同意弱侧补强",
                })
                self.assertEqual(c1, 200)
                self.assertEqual(c2, 200)
                ana1 = svc.get_athlete_analysis("DEC_A", session_id=sid_a)
                self.assertEqual(ana1["prescription"]["summary_counts"]["accepted"], 1)
                self.assertEqual(len(svc.db.list_override_audit()), 1)

                # Substantive session payload change marks old decision stale -> reverts to pending review!
                sess_row = svc.db.get_sessions("DEC_A")[0]
                updated_pay = {**sess_row["payload"], "sldj_r_h_cm": 19.8}
                svc.db.attach_waveform_to_session(sid_a, sess_row["tier"], updated_pay, sess_row["waveform"] or {})
                ana_stale = svc.get_athlete_analysis("DEC_A", session_id=sid_a)
                self.assertEqual(ana_stale["prescription"]["summary_counts"]["accepted"], 0)
                card_stale = next(c for c in ana_stale["prescription"]["diff_cards"] if c["rule_id"] == "P3_ASYM_WARN_COMP")
                self.assertEqual(card_stale["coach_decision"], "pending")
                self.assertTrue(card_stale.get("stale_prior_decision"))
            finally:
                httpd.shutdown()
                httpd.server_close()


class TestP005SeparateFixed100msRfdFromFullPhaseEdrfd(unittest.TestCase):
    def test_edrfd_never_populates_fixed_100ms_ecc_rfd(self):
        # 1) Only full-phase cmj_edrfd_n_s_kg=120 -> fixed 100 ms cmj_ecc_rfd_100_kg MUST be None!
        d_only_edrfd = run_full_diagnosis({
            "bw_kg": 70.0,
            "sex": "male",
            "cmj_h_cm": 45.0,
            "cmj_ttt_ms": 680.0,
            "cmj_edrfd_n_s_kg": 120.0,
        })
        self.assertIsNone(d_only_edrfd["derived"]["cmj_ecc_rfd_100_kg"])
        self.assertIsNone(d_only_edrfd["derived"]["cmj_ecc_rfd_source"])
        self.assertEqual(d_only_edrfd["derived"]["cmj_edrfd_n_s_kg"], 120.0)
        ov_extra = {r["key"]: r for r in d_only_edrfd["overview"]["extra_ability"]}
        self.assertIsNone(ov_extra["ecc_rfd100"]["value"])
        self.assertEqual(ov_extra["edrfd"]["value"], 120.0)

        # 2) Only fixed 100 ms 8400 N/s at 70 kg -> 120.0 N/s/kg
        d_only_100 = run_full_diagnosis({
            "bw_kg": 70.0,
            "sex": "male",
            "cmj_h_cm": 45.0,
            "cmj_ttt_ms": 680.0,
            "cmj_ecc_rfd_100_n_s": 8400.0,
        })
        self.assertEqual(d_only_100["derived"]["cmj_ecc_rfd_100_kg"], 120.0)
        self.assertEqual(d_only_100["derived"]["cmj_ecc_rfd_source"], "braking_100ms")
        self.assertIsNone(d_only_100["derived"]["cmj_edrfd_n_s_kg"])

        # 3) Both present (edrfd=100, ecc_rfd_100=8400) -> both preserved independently
        d_both = run_full_diagnosis({
            "bw_kg": 70.0,
            "sex": "male",
            "cmj_h_cm": 45.0,
            "cmj_ttt_ms": 680.0,
            "cmj_edrfd_n_s_kg": 100.0,
            "cmj_ecc_rfd_100_n_s": 8400.0,
        })
        self.assertEqual(d_both["derived"]["cmj_edrfd_n_s_kg"], 100.0)
        self.assertEqual(d_both["derived"]["cmj_ecc_rfd_100_kg"], 120.0)
        ov_both = {r["key"]: r for r in d_both["overview"]["extra_ability"]}
        self.assertEqual(ov_both["edrfd"]["value"], 100.0)
        self.assertEqual(ov_both["ecc_rfd100"]["value"], 120.0)

    def test_fixed_window_99ms_100ms_101ms_timestamp_gap_and_multifs_interpolation(self):
        # Analytic quadratic force ramp F(t) = 500 + 8000*t + 20000*t^2 -> exact 0–100 ms slope = (F(0.1)-F(0))/0.1 = 10000 N/s
        for dur_ms, expect_valid in ((99, False), (100, True), (101, True)):
            t_s = np.arange(0, dur_ms + 1, dtype=float) * 0.001
            f_n = 500.0 + 8000.0 * t_s + 20000.0 * (t_s ** 2)
            rfd = signal_core.compute_fixed_window_rfd(f_n, 0, f_n.size - 1, fs=1000.0, t_s=t_s)
            if not expect_valid:
                self.assertIsNone(rfd["rfd_0_100_n_s"])
            else:
                self.assertAlmostEqual(rfd["rfd_0_100_n_s"], 10000.0, delta=0.5)

        # Interior timestamp dropout gap (> 25 ms) invalidates 0–100 ms fixed window
        t_gap = np.array([0.0, 0.02, 0.08, 0.10, 0.12], dtype=float)
        f_gap = 500.0 + 10000.0 * t_gap
        rfd_gap = signal_core.compute_fixed_window_rfd(f_gap, 0, f_gap.size - 1, fs=1000.0, t_s=t_gap)
        self.assertIsNone(rfd_gap["rfd_0_100_n_s"])

        # Non-integer-divisor sampling rate (333 Hz) interpolates exact t0 + 0.100 s endpoint
        fs_odd = 333.0
        t_odd = np.arange(0, 60, dtype=float) / fs_odd
        f_odd = 600.0 + 9500.0 * t_odd  # Linear ramp -> exact slope 9500.0 N/s at every fs!
        rfd_odd = signal_core.compute_fixed_window_rfd(f_odd, 0, f_odd.size - 1, fs=fs_odd, t_s=t_odd)
        self.assertAlmostEqual(rfd_odd["rfd_0_100_n_s"], 9500.0, places=4)


if __name__ == "__main__":
    unittest.main(verbosity=2)

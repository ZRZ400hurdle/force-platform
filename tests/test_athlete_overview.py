import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from backend.biomechanics_engine import run_full_diagnosis
from backend.partner_csv import process_partner_csv
from backend.server import WorkbenchService
from backend.waveform_engine import generate_synthetic_cmj_waveform, analyze_cmj_waveform


def profile(data, wave=None):
    result = run_full_diagnosis({"bw_kg": 80, **data}, waveform_data=wave)["overview"]
    return {r["key"]: r for r in result["ability"] + result["warning"]}


def iso_csv(samples):
    lines = ["athlete_id,test_date,test_type,trial_index,leg,bw_kg,time_s,fz_left_n,fz_right_n"]
    for kind, leg, start, peak in samples:
        for i in range(600):
            f = peak if 300 <= i < 480 else start
            left, right = (0, f) if leg == "R" else (f, 0)
            lines.append(f"ISO,2026-12-19,{kind},1,{leg},80,{i / 500},{left},{right}")
    return "\n".join(lines)


class TestAthleteOverview(unittest.TestCase):
    def test_named_cohorts_are_optional_protocol_specific_and_sex_specific(self):
        def overview(**fields):
            inputs = dict(sex="male", bw_kg=80, cmj_height_method="impulse", sj_height_method="impulse",
                          cmj_h_cm=37.999, sj_h_cm=34, hip_system_weight_n=196.2, hip_ext_iso_n=490.5,
                          cmj_peak_power_w_kg=57, ankle_ext_iso_bw=3.2, dj30_rsi_jh=1.3)
            data = run_full_diagnosis({**inputs, **fields})["overview"]
            return {x["key"]: x for group in ("ability", "warning", "extra_ability", "extra_warning")
                    for x in data[group]}

        male = overview()
        self.assertEqual(len(male), 28)
        self.assertEqual(male["cmj"]["limits"], [38, 49])
        self.assertEqual(male["cmj"]["reference_layer"], "coach_target")
        for key, nfl, ncaa in (("cmj", [36.3, 49.1], [36.5, 45.7]), ("sj", [33.3, 45.8], [33.2, 42.7]),
                              ("eur", [1, 1.16], [1.03, 1.19])):
            self.assertEqual(male[key]["comparisons"]["NFL"]["limits"], nfl)
            self.assertEqual(male[key]["comparisons"]["NCAA"]["limits"], ncaa)
        self.assertEqual(male["power"]["comparisons"]["NFL"]["limits"], [57, 73])
        self.assertEqual(male["hip"]["comparisons"]["RSIT"]["limits"], [.55, .625])
        self.assertEqual(male["ankle"]["comparisons"]["RSIT"]["limits"], [3.1, 3.3])
        self.assertTrue(male["rsi"]["provisional"])
        female = overview(sex="female")
        self.assertEqual(female["hip"]["comparisons"]["RSIT"]["limits"], [.4875, .5375])
        self.assertEqual(female["ankle"]["comparisons"]["RSIT"]["limits"], [2.75, 2.9])
        for group in (female, overview(external_load_kg=10), overview(sex="unknown")):
            for key in ("cmj", "sj", "eur", "power"):
                self.assertNotIn("comparisons", group[key])
        unverified = overview(hip_system_weight_n=None, ankle_ext_iso_bw=None, calf_iso_bw=1.7,
                              cmj_peak_power_w_kg=None, cmj_pf_bw=2.8, sj_height_method="ft")
        for key in ("hip", "ankle", "power", "eur"):
            self.assertNotIn("comparisons", unverified[key])
        self.assertTrue(unverified["ankle"]["provisional"])

    def test_unrounded_boundary_and_signed_or_zero_observations(self):
        result = run_full_diagnosis(dict(sex="male", bw_kg=80, cmj_h_cm=37.999, imtp_pf_bw=4,
                                         cmj_pf_bw=2.8, sdi_10_pct=-2.5, cmj_asym_ecc=100,
                                         tts_30_ms=1150.00001, imtp_rfd_100=41.99999 * 80))
        data = result["overview"]
        rows = {x["key"]: x for group in ("warning", "extra_ability", "extra_warning") for x in data[group]}
        self.assertEqual(rows["cmj"]["value"], 37.999)
        self.assertEqual(rows["sdi10"]["value"], -2.5)
        self.assertEqual(rows["brake_lsi"]["value"], 0)
        self.assertEqual(rows["tts"]["value"], 1150.00001)
        self.assertEqual(rows["rfd100"]["value"], 41.99999)
        grades = {x["key"]: x for x in result["standards"]["tier_benchmarks"]}
        self.assertIs(grades["cmj_h_cm"]["meets_regular"], False)
        self.assertIsNone(grades["dsi_measured"]["meets_elite"])

    def test_snapshot_bounds_match_radar_for_both_sexes_and_all_rfd_windows(self):
        from backend import rule_registry

        for sex in ("male", "female"):
            d = run_full_diagnosis(dict(sex=sex, bw_kg=80, dj30_rsi_ft=2.04))
            rows = {x["key"]: x for group in ("ability", "warning", "extra_ability")
                    for x in d["overview"][group]}
            snapshot = {x["metric_id"]: x["bounds"] for x in d["rule_snapshot"]["rules"]}
            for axis, metric in (("cmj", "cmj_h_cm"), ("cmj", "cmj_h_cm_ft"), ("sj", "sj_h_cm"),
                                 ("imtp", "imtp_rel"), ("rsi", "dj30_rsi_ft"),
                                 ("ecc_rfd100", "cmj_ecc_rfd_100_kg"), ("edrfd", "cmj_edrfd_n_s_kg")):
                self.assertEqual(rows[axis]["limits"],
                                 [snapshot[metric][sex+"_"+g][0] for g in ("regular", "elite")])
            self.assertEqual(rows["tts"]["limits"], [snapshot["tts_30_ms"][g][1] for g in ("regular", "elite")])
            for ms in (100, 150, 200, 250):
                self.assertEqual(snapshot["imtp_rfd_fixed_windows"][f"{ms}ms_{sex}"], rows[f"rfd{ms}"]["limits"])
        self.assertEqual(rule_registry.evaluate_rule_value("dsi_measured", .7)["status"], "balanced_window")

    def test_empty_and_partial_measurements_keep_all_axes(self):
        only = profile({"sq_1rm": 140})
        self.assertEqual(len(only), 12)
        self.assertNotIn("dsi", only)
        self.assertTrue(all(r["value"] is None for r in only.values()))
        partial = profile({"cmj_h_cm": 40, "sl_cmj_l_h_cm": 20, "sl_imtp_l_n": 2230,
                           "sj_qc_status": "all_pre_dip", "sj_h_cm": 35, "cmj_asym_con": 18})
        self.assertEqual(partial["single"]["value"], 50)
        for key in ("height", "pull", "push", "sj", "eur"):
            self.assertIsNone(partial[key]["value"])
        self.assertIsNone(profile({"cmj_protocol": "arms", "cmj_h_cm": 43, "sl_cmj_l_h_cm": 23})["single"]["value"])

    def test_real_pairs_units_and_source(self):
        m = profile(dict(sex="male", hip_ext_iso_n=490.5, ankle_ext_iso_bw=3.2, prone_press_peak_n=141,
                         hip_system_weight_n=196.2, sl_imtp_l_n=1200, sl_imtp_r_n=1500,
                         cmj_pf_l_n=1200, cmj_pf_r_n=1080, sl_cmj_l_h_cm=19, sl_cmj_r_h_cm=20,
                         cmj_h_cm=40, cmj_height_method="impulse", sj_h_cm=36, sj_height_method="impulse",
                         tts_l_ms=840, tts_r_ms=1120, imtp_pf_bw=4.6,
                         dj30_rsi_jh=1.89))
        self.assertTrue(all(r["value"] is not None for r in m.values()))
        self.assertEqual([m[k]["value"] for k in ("pull", "push", "height", "single")], [80, 90, 95, 47.5])
        self.assertEqual(m["tts"]["value"], 1120)
        self.assertEqual(m["hip"]["value"], .625)
        self.assertEqual(m["hip"]["limits"], [.59, .68])
        self.assertFalse(m["hip"]["provisional"])
        self.assertAlmostEqual(m["eur"]["value"], 40 / 36, places=4)
        self.assertIn("左侧较低", m["pull"]["basis"])
        self.assertEqual(m["press"]["unit"], "N")
        self.assertEqual(m["press"]["limits"], [118.0, 145.0])
        # Heavier and lighter male athletes share the exact same Newton scale on ASH-I prone press,
        # while missing sex preserves value with limits=None (ungraded).
        light = run_full_diagnosis({"sex": "male", "bw_kg": 75.9, "prone_press_peak_n": 133.8})["overview"]
        heavy = run_full_diagnosis({"sex": "male", "bw_kg": 93.1, "prone_press_peak_n": 147.6})["overview"]
        no_sex = run_full_diagnosis({"bw_kg": 75.9, "prone_press_peak_n": 133.8})["overview"]
        self.assertEqual(light["ability"][-1]["limits"], [118.0, 145.0])
        self.assertEqual(heavy["ability"][-1]["limits"], [118.0, 145.0])
        self.assertIsNone(no_sex["ability"][-1]["limits"])
        self.assertEqual(no_sex["ability"][-1]["ungraded_reason"], "未分级，需补充性别资料")
        self.assertEqual(m["rsi"]["unit"], "m/s")
        self.assertEqual(profile({"dj30_rsi_ft": 1.81})["rsi"]["unit"], "FT/CT")
        self.assertAlmostEqual(profile({"rtp_standing_ankle_l": 19.62})["ankle"]["value"], 2)

    def test_measured_trace_only_uses_concentric_peaks(self):
        wave = dict(source_test_type="CMJ", phases_ms={"braking_end": 100, "takeoff": 200},
                    series={"t_ms": list(range(0, 301, 10)), "fz_l_bw": [.8] * 31, "fz_r_bw": [1.] * 31})
        wave["series"]["fz_l_bw"][29] = 7
        self.assertEqual(profile({}, wave)["push"]["value"], 80)
        self.assertIsNone(profile({}, dict(wave, source_test_type="SJ"))["push"]["value"])
        synthetic = generate_synthetic_cmj_waveform(bw_kg=80,cmj_h_cm=48,cmj_pf_bw=3.4,cmj_ttt_ms=780,
                                                    asym_ecc_pct=4,asym_con_pct=8,tts_ms=920)
        em = analyze_cmj_waveform(synthetic["fz_l"], synthetic["fz_r"], fs=1000)["extracted_metrics"]
        self.assertGreater(em["cmj_pf_l_n"],0)
        self.assertGreater(em["cmj_pf_r_n"],0)

    def test_summary_csv_roundtrip_and_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            service = WorkbenchService(Path(temp) / "test.db")
            csv = "athlete_id,bw_kg,test_date,hip_ext_iso_bw,prone_press_peak_n,cmj_pf_lsi_pct\nS,80,2026-12-17,0.55,120,89"
            self.assertEqual(service.ingest_csv_batch(csv, deduplicate=True)["imported"], 1)
            self.assertEqual(service.ingest_csv_batch(csv, deduplicate=True)["imported"], 0)
            self.assertEqual(service.ingest_csv_batch(csv.replace(",120,", ",140,"), deduplicate=True)["imported"], 1)
            record = service.get_athlete_analysis("S")["diagnosis"]["overview"]
            self.assertEqual(record["ability"][-1]["value"], 140)
            self.assertEqual(record["warning"][2]["value"], 89)
            for bad in (dict(hip_ext_iso_bw=.7,hip_ext_iso_n=1100),dict(sl_imtp_lsi_pct=101),
                        dict(ankle_ext_iso_n=-4),dict(prone_press_peak_n=0)):
                self.assertFalse(service.ingest_summary(dict(athlete_id="invalid",bw_kg=80,**bad))["accepted"])

    def test_direct_iso_waveform_input(self):
        with tempfile.TemporaryDirectory() as temp:
            service = WorkbenchService(Path(temp) / "test.db")
            raw = dict(bw_kg=80, test_type="ASH_I", fs=500, fz_l=[15]*300 + [165]*300, fz_r=[0]*600)
            result = service.ingest_waveform(raw)
            self.assertEqual(result["waveform"]["extracted_metrics"]["prone_press_peak_n"], 150)
            self.assertIsNone(result["saved_session_id"])
            with self.assertRaises(ValueError):
                service.ingest_waveform(dict(raw, fz_l=[15]*300 + [165] + [15]*299))
            with self.assertRaises(ValueError):
                service.ingest_waveform(dict(raw, fz_l=[100]))

    def test_raw_iso_trials_net_hand_force_and_independent_legs(self):
        raw = iso_csv([("SL_IMTP","L",784,2500), ("SL_IMTP","R",784,2300), ("IMTP","",784,3500),
                       ("HIP_ISO","",200,545), ("ANKLE_ISO","",784,2430), ("ASH_I","",15,165)])
        session = process_partner_csv(raw)["athlete_sessions"][0]
        self.assertEqual(session["summary"]["trial_counts"]["valid"], 6)
        m = profile(session["workbench_payload"])
        self.assertEqual(m["pull"]["value"], 92)
        self.assertEqual(m["press"]["value"], 150)
        self.assertAlmostEqual(m["hip"]["value"], 545 / (80 * 9.81), places=4)
        self.assertIsNone(m["push"]["value"])
        fail = process_partner_csv(iso_csv([("ASH_I", "", 18, 18)]))["athlete_sessions"][0]
        self.assertNotIn("prone_press_peak_n", fail["workbench_payload"])
        self.assertEqual(fail["summary"]["trial_counts"]["valid"], 0)

    def test_custom_radar_extended_pool_rfd_windows_and_dsi(self):
        # Verify IMTP RFD 100/150/200/250ms, CMJ concentric/eccentric 100ms RFD, DSI, and SDI=0
        diag = run_full_diagnosis({
            "bw_kg": 80.0,
            "sex": "male",
            "imtp_pf_bw": 4.8,
            "imtp_start_n": 800.0,
            "imtp_f100_n": 1360.0,
            "imtp_f150_n": 1760.0,
            "imtp_f200_n": 2120.0,
            "imtp_f250_n": 2400.0,
            "cmj_h_cm": 48.0,
            "cmj_pf_bw": 3.1,
            "cmj_peak_power_w_kg": 64.0,
            "cmj_con_rfd_100_n_s": 6800.0,
            "cmj_ecc_rfd_100_n_s": 8800.0,
            "sj_h_cm": 40.0,
            "cmj_asym_ecc": 4.5,
            "sdi_10_pct": 0.0,
        })
        ov = diag["overview"]
        # Default fixed 8 + 4 axes stay untouched for backwards compatibility
        self.assertEqual(len(ov["ability"]), 8)
        self.assertEqual(len(ov["warning"]), 4)
        extra_a = {r["key"]: r for r in ov["extra_ability"]}
        extra_w = {r["key"]: r for r in ov["extra_warning"]}
        self.assertAlmostEqual(extra_a["dsi"]["value"], 3.1 / 4.8, places=3)
        self.assertAlmostEqual(extra_a["rfd100"]["value"], (1360.0 - 800.0) / 0.10 / 80.0, places=2)
        self.assertAlmostEqual(extra_a["rfd150"]["value"], (1760.0 - 800.0) / 0.15 / 80.0, places=2)
        self.assertAlmostEqual(extra_a["rfd200"]["value"], (2120.0 - 800.0) / 0.20 / 80.0, places=2)
        self.assertAlmostEqual(extra_a["rfd250"]["value"], (2400.0 - 800.0) / 0.25 / 80.0, places=2)
        self.assertAlmostEqual(extra_a["con_rfd100"]["value"], 6800.0 / 80.0, places=2)
        self.assertAlmostEqual(extra_a["ecc_rfd100"]["value"], 8800.0 / 80.0, places=2)
        self.assertEqual(extra_w["sdi10"]["value"], 0.0)
        self.assertAlmostEqual(extra_w["brake_lsi"]["value"], 95.5, places=2)

        # IMTP dual-plate CSV automatically extracts 100/150/200/250 ms RFD windows
        imtp_lines = ["athlete_id,test_date,test_type,trial_index,bw_kg,time_s,fz_left_n,fz_right_n"]
        for i in range(600):
            t_s = i / 500.0
            # Quiet 0..0.5s at 800 N total, then linear ramp +8000 N/s from 0.50s to 0.85s
            tot = 800.0 if t_s < 0.50 else min(3600.0, 800.0 + 8000.0 * (t_s - 0.50))
            imtp_lines.append(f"RFD_ATH,2026-12-20,IMTP,1,80,{t_s:.4f},{tot/2:.2f},{tot/2:.2f}")
        sess = process_partner_csv("\n".join(imtp_lines))["athlete_sessions"][0]
        wp = sess["workbench_payload"]
        for w_ms in (100, 150, 200, 250):
            self.assertAlmostEqual(wp[f"imtp_rfd_{w_ms}"], 8000.0, delta=250.0)

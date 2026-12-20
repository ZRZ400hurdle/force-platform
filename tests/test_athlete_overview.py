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
        m = profile(dict(hip_ext_iso_n=490.5, ankle_ext_iso_bw=3.2, prone_press_peak_n=141,
                         hip_system_weight_n=196.2, sl_imtp_l_n=1200, sl_imtp_r_n=1500,
                         cmj_pf_l_n=1200, cmj_pf_r_n=1080, sl_cmj_l_h_cm=19, sl_cmj_r_h_cm=20,
                         cmj_h_cm=40, sj_h_cm=36, tts_l_ms=840, tts_r_ms=1120, imtp_pf_bw=4.6,
                         dj30_rsi_jh=1.89))
        self.assertTrue(all(r["value"] is not None for r in m.values()))
        self.assertEqual([m[k]["value"] for k in ("pull", "push", "height", "single")], [80, 90, 95, 47.5])
        self.assertEqual(m["tts"]["value"], 1120)
        self.assertEqual(m["hip"]["value"], .625)
        self.assertEqual(m["hip"]["limits"], [.55, .625])
        self.assertFalse(m["hip"]["provisional"])
        self.assertAlmostEqual(m["eur"]["value"], 40 / 36, places=4)
        self.assertIn("左侧较低", m["pull"]["basis"])
        self.assertEqual(m["press"]["unit"], "N")
        self.assertEqual(m["press"]["limits"], [110.0, 140.0])
        # Heavier and lighter male athletes share the exact same Newton scale on ASH-I prone press
        light = run_full_diagnosis({"bw_kg": 75.9, "prone_press_peak_n": 133.8})["overview"]
        heavy = run_full_diagnosis({"bw_kg": 93.1, "prone_press_peak_n": 147.6})["overview"]
        self.assertEqual(light["ability"][-1]["limits"], [110.0, 140.0])
        self.assertEqual(heavy["ability"][-1]["limits"], [110.0, 140.0])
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

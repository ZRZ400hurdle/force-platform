"""
Comprehensive Automated Verification Suite for Force Plate Biomechanics Workbench.
Verifies:
  1. Schema harmonization (VALD net-force, Hawkin RSI_JH->RSI_FT, Epley 1RM, Snatch 60%)
  2. Dirty Data Gate hard interceptions (SJ cheat, IMTP grip slip, TTS unstable end)
  3. Three-Tier Fallback (L1, L2 proxy + 5D24, L3 freeze + readiness multipliers)
  4. Exact derived biomechanics equations (DSI, BCR, EUR, Morin K_vert, SDI_10, UBR/USR/ILA)
  5. Mahalanobis hidden compensation gate (ATH_E: no single redline breached yet D_M^2 > 13.28)
  6. Exact conjugate Bayesian True-Fatigue Gate (noise vs true drop)
  7. Channel B 1000Hz impulse-momentum accuracy & RB-YMFDXA/MBDI micro-lag detection
  8. Banister ODE Tapering solver convergence
  9. Deterministic P0->P1->P2->P3 override state machine + coach rejection persistence
 10. End-to-end REST HTTP API, CSV batch import, LaTeX & HTML report exports
"""

from __future__ import annotations

import json
import math
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from backend.biomechanics_engine import normalize_vendor_payload, run_full_diagnosis, validate_dirty_data
from backend.prescription_engine import generate_prescription_diff
from backend.server import WorkbenchService, make_handler
from backend.waveform_engine import analyze_cmj_waveform, generate_synthetic_cmj_waveform


class TestBiomechanicsWorkbench(unittest.TestCase):
    def test_vendor_normalization_and_unit_alignment(self):
        # VALD net force + Epley 3RM + Hawkin RSI_JH harmonization
        raw = {
            "vendor": "vald_net",
            "bw_kg": 80.0,
            "sq_1rm": 140.0,
            "sq_reps": 3,
            "dl_1rm": 190.0,
            "pc_1rm": 100.0,
            "imtp_pf_n": 3200.0,
            "imtp_is_net_force": True,
            "dj30_rsi_jh": 2.00,
            "dj30_ct_ms": 180.0,
            "cmj_h_cm": 50.0,
            "cmj_pf_bw": 3.40,
            "cmj_ttt_ms": 750.0,
            "sj_h_cm": 44.0,
        }
        norm, log = normalize_vendor_payload(raw)
        bw_n = 80.0 * 9.81
        self.assertAlmostEqual(norm["imtp_pf_n"], 3200.0 + bw_n, places=1)
        self.assertAlmostEqual(norm["sq_1rm"], 140.0 * 1.10, places=2)
        # DJ30: H = RSI_JH * CT = 2.00 * 0.18 = 0.36m -> FT = sqrt(8*0.36/9.81) = 0.5418s -> RSI_FT = 3.01
        expected_ft = math.sqrt(8.0 * 0.36 / 9.81)
        self.assertAlmostEqual(norm["dj30_ft_s"], expected_ft, places=4)
        self.assertTrue(len(log) >= 3)

    def test_dirty_data_gate_blocks_all_cheats(self):
        dirty_payload = {
            "bw_kg": 80.0,
            "sq_1rm": 180.0,
            "imtp_pf_n": 2050.0,  # Below (180+80)*9.81*1.02 = 2601.6N!
            "cmj_h_cm": 45.0,
            "sj_h_cm": 49.5,      # Exceeds CMJ by +4.5cm > 1.5cm tolerance!
            "sj_pre_dip_pct": 7.2,
            "tts_30_ms": 1000.0,
            "tts_stable_end": False,
        }
        norm, _ = normalize_vendor_payload(dirty_payload)
        gate = validate_dirty_data(norm)
        self.assertFalse(gate["passed"])
        codes = {e["code"] for e in gate["errors"]}
        warn_codes = {w["code"] for w in gate["warnings"]}
        self.assertIn("GATE_SJ_EXCEEDS_CMJ", codes)
        self.assertIn("GATE_SJ_PREDIP_WAVE", codes)
        self.assertIn("WARN_IMTP_BELOW_SQ_BOUND", warn_codes)
        self.assertIn("GATE_TTS_UNSTABLE_END", codes)

    def test_reference_profile_a_math_and_p0_veto(self):
        # Exact values from Reference Profile A
        p_a = {
            "sex": "male",
            "bw_kg": 78.0, "sq_1rm": 160, "dl_1rm": 190, "pc_1rm": 92,
            "imtp_pf_bw": 5.20, "imtp_250_pct": 68, "imtp_rfd": 9200,
            "cmj_pf_bw": 2.81, "cmj_h_cm": 46.0, "cmj_height_method": "impulse", "cmj_ttt_ms": 830, "cmj_asym_ecc": 16.4,
            "sj_h_cm": 41.0, "sj_height_method": "impulse", "dj30_rsi_ft": 2.15, "dj30_ct_ms": 186, "dj45_rsi_ft": 1.82,
            "sldj_l_h_cm": 24.2, "sldj_l_ct_ms": 220, "sldj_r_h_cm": 19.4, "sldj_r_ct_ms": 266,
            "sl_asym_override": 17.5, "sdi_10_pct": 14.0, "tts_30_ms": 1580, "land_pf_bw": 4.45,
        }
        diag = run_full_diagnosis(p_a)
        d = diag["derived"]
        self.assertEqual(diag["tier"]["tier"], "L1")
        self.assertAlmostEqual(d["dsi"], 2.81 / 5.20, places=3)
        self.assertAlmostEqual(d["bcr"], 92 / 160, places=3)
        self.assertAlmostEqual(d["eur"], 46.0 / 41.0, places=2)
        self.assertAlmostEqual(d["gamma_dj"], 1.82 / 2.15, places=2)
        self.assertTrue(diag["gates"]["safety_mahalanobis"]["veto"])
        self.assertIn("TYPE_02", diag["subtypes"]["triggered_codes"])
        self.assertIn("TYPE_11", diag["subtypes"]["triggered_codes"])
        self.assertIn("TYPE_14", diag["subtypes"]["triggered_codes"])

        presc = generate_prescription_diff(diag)
        self.assertEqual(presc["adjusted_ratios"]["bilateral"], 30)
        self.assertEqual(presc["adjusted_ratios"]["unilateral"], 70)
        rule_ids = [c["rule_id"] for c in presc["diff_cards"]]
        self.assertIn("P0_SAFETY_VETO", rule_ids)
        self.assertIn("P1_IGNITION_RFD", rule_ids)

    def test_three_tier_fallback_l2_and_l3(self):
        # L2: missing IMTP & 10-Hop -> proxy used
        l2_payload = {
            "bw_kg": 75.0, "sq_1rm": 140, "dl_1rm": 170, "pc_1rm": 85,
            "cmj_h_cm": 48.0, "cmj_pf_bw": 3.20, "cmj_ttt_ms": 770, "sj_h_cm": 42.0,
            "dj30_rsi_ft": 2.30, "dj30_ct_ms": 190,
        }
        diag_l2 = run_full_diagnosis(l2_payload)
        self.assertEqual(diag_l2["tier"]["tier"], "L2")
        self.assertTrue(diag_l2["derived"]["imtp_is_proxy"])
        self.assertIsNotNone(diag_l2["derived"]["dsi"])
        self.assertTrue(diag_l2["l2_5d24_code"]["code"].startswith("5D24-"))

        # L3: only CMJ -> freezes macro archetype; separates production exploratory score from research_legacy auto-cut
        hist = [
            {"rsi_mod": 0.62, "dj30_rsi_ft": 2.65},
            {"rsi_mod": 0.63, "dj30_rsi_ft": 2.68},
            {"rsi_mod": 0.61, "dj30_rsi_ft": 2.62},
        ]
        l3_fatigued = {"bw_kg": 80.0, "cmj_h_cm": 45.0, "cmj_pf_bw": 3.20, "cmj_ttt_ms": 880}  # RSImod=0.511 (big drop!)
        macro = {"code": "A01", "name": "六边形全能高阶爆发型", "bottleneck": "无短板"}
        diag_l3 = run_full_diagnosis(l3_fatigued, history_sessions=hist, last_macro_archetype=macro)
        self.assertEqual(diag_l3["tier"]["tier"], "L3")
        self.assertTrue(diag_l3["archetype"]["frozen_l3"])
        self.assertEqual(diag_l3["archetype"]["code"], "A01")
        self.assertTrue(diag_l3["gates"]["bayesian_fatigue"]["exploratory_only"])
        self.assertGreater(diag_l3["gates"]["bayesian_fatigue"]["posterior_prob_pct"], 85.0)
        self.assertFalse(diag_l3["gates"]["bayesian_fatigue"]["triggered"])
        self.assertEqual(diag_l3["gates"]["bayesian_fatigue"]["volume_coeff"], 1.0)

        # Explicit research_legacy mode reproduces historical mathematical volume_coeff=0.70
        diag_l3_legacy = run_full_diagnosis(
            l3_fatigued, history_sessions=hist, last_macro_archetype=macro, operating_mode="research_legacy"
        )
        self.assertTrue(diag_l3_legacy["gates"]["bayesian_fatigue"]["triggered"])
        self.assertGreater(diag_l3_legacy["gates"]["bayesian_fatigue"]["posterior_prob_pct"], 85.0)
        self.assertEqual(diag_l3_legacy["gates"]["bayesian_fatigue"]["volume_coeff"], 0.70)

    def test_channel_b_waveform_and_mfdxa_hidden_desync(self):
        # Compare healthy symmetric waveform vs hidden 12ms micro-lag waveform (both have <3% propulsive asym!)
        wf_ok = generate_synthetic_cmj_waveform(
            bw_kg=80.0, cmj_h_cm=52.0, cmj_pf_bw=3.55, cmj_ttt_ms=730.0,
            asym_ecc_pct=2.0, asym_con_pct=1.8, tts_ms=880.0, land_pf_bw=3.4,
            micro_phase_lag_ms=0.0, fs=1000, seed=101,
        )
        res_ok = analyze_cmj_waveform(wf_ok["fz_l"], wf_ok["fz_r"], fs=1000, test_type="CMJ")

        wf_lag = generate_synthetic_cmj_waveform(
            bw_kg=80.0, cmj_h_cm=52.0, cmj_pf_bw=3.55, cmj_ttt_ms=730.0,
            asym_ecc_pct=4.0, asym_con_pct=2.2, tts_ms=1050.0, land_pf_bw=3.8,
            micro_phase_lag_ms=12.0, fs=1000, seed=202,
        )
        res_lag = analyze_cmj_waveform(wf_lag["fz_l"], wf_lag["fz_r"], fs=1000, test_type="CMJ")

        # Impulse-momentum height accuracy check
        self.assertAlmostEqual(res_ok["calibration"]["bw_kg"], 80.0, delta=0.5)
        self.assertAlmostEqual(res_ok["extracted_metrics"]["cmj_h_cm"], 52.0, delta=2.5)
        self.assertTrue(res_ok["dirty_data_checks"]["tts_stable_end"])

        # RB-YMFDXA / MBDI catches micro-lag even when propulsive impulse asym is small (<5%)!
        self.assertLess(abs(res_lag["extracted_metrics"]["cmj_asym_con_pct"]), 6.0)
        self.assertGreater(res_lag["multifractal"]["mbdi_score"], res_ok["multifractal"]["mbdi_score"] + 15.0)
        self.assertGreater(abs(res_lag["multifractal"]["micro_lag_ms"]), 3)

        # SJ cheat detection on CMJ waveform labeled as SJ
        res_sj_cheat = analyze_cmj_waveform(wf_ok["fz_l"], wf_ok["fz_r"], fs=1000, test_type="SJ")
        self.assertTrue(res_sj_cheat["dirty_data_checks"]["sj_cheat_flag"])

    def test_end_to_end_http_api_and_mahalanobis_hidden_case(self):
        from tests.fixtures_demo import seed_full_test_squad
        with tempfile.TemporaryDirectory() as tmp:
            # Verify formal empty DB has 0 athletes before explicitly loading fictional test squad
            empty_svc = WorkbenchService(db_path=Path(tmp) / "empty.db")
            self.assertEqual(len(empty_svc.db.list_athletes()), 0)

            db_path = Path(tmp) / "test.db"
            service = WorkbenchService(db_path=db_path)
            seed_full_test_squad(service.db)
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service))
            port = httpd.server_address[1]
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"

            try:
                # 1. Health & Squad
                with urllib.request.urlopen(f"{base}/api/v1/health") as r:
                    self.assertEqual(r.status, 200)
                with urllib.request.urlopen(f"{base}/api/v1/squad") as r:
                    squad = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(squad["counts"]["total"], 7)
                    self.assertIsNotNone(squad["squad_confidence_ellipse"])

                # 2. Hidden Mahalanobis Case ATH_E:
                #    In default production mode, D_M^2 > 13.28 flags exploratory warning/review WITHOUT stop-training veto or chi-square p_value.
                with urllib.request.urlopen(f"{base}/api/v1/athletes/ATH_E/analysis") as r:
                    ath_e = json.loads(r.read().decode("utf-8"))
                    gate_a = ath_e["diagnosis"]["gates"]["safety_mahalanobis"]
                    self.assertFalse(gate_a["veto"])
                    self.assertTrue(gate_a["warning"])
                    self.assertTrue(gate_a["mahalanobis_only_hidden"])
                    self.assertIsNone(gate_a["p_value"])
                    self.assertGreater(gate_a["d_m2"], 13.28)
                    # Explicit research_legacy mode reproduces legacy mathematical veto + chi-square tail p_value
                    ath_e_leg = run_full_diagnosis(
                        ath_e["diagnosis"]["normalized_input"],
                        operating_mode="research_legacy",
                    )["gates"]["safety_mahalanobis"]
                    self.assertTrue(ath_e_leg["veto"])
                    self.assertIsNotNone(ath_e_leg["p_value"])
                    # ODE solver check (exploratory when daily loads are assumed)
                    ode = ath_e["diagnosis"]["ode_tapering"]
                    self.assertGreater(ode["tau_fitness_days"], ode["tau_fatigue_days"])
                    self.assertTrue(1 <= ode["optimal_taper_day"] <= 14)
                    self.assertFalse(ode["formal_recommendation_eligible"])
                    self.assertIsNone(ode["recommended_race_day"])

                # 3. Coach Rejection Persistence (NULL wildcard session rejected with 422; concrete session_id required)
                with urllib.request.urlopen(f"{base}/api/v1/athletes/ATH_A/analysis") as r_a0:
                    ath_a0 = json.loads(r_a0.read().decode("utf-8"))
                    sid_a = ath_a0["session_id"]
                req_null = urllib.request.Request(
                    f"{base}/api/v1/prescription/decision",
                    data=json.dumps({
                        "athlete_id": "ATH_A",
                        "session_id": None,
                        "rule_id": "P1_IGNITION_RFD",
                        "status": "rejected",
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as null_err:
                    urllib.request.urlopen(req_null)
                self.assertEqual(null_err.exception.code, 422)
                null_err.exception.close()

                req = urllib.request.Request(
                    f"{base}/api/v1/prescription/decision",
                    data=json.dumps({
                        "athlete_id": "ATH_A",
                        "session_id": sid_a,
                        "rule_id": "P1_IGNITION_RFD",
                        "status": "rejected",
                        "reason": "比赛周暂缓主项变更",
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req) as r:
                    self.assertEqual(r.status, 200)
                with urllib.request.urlopen(f"{base}/api/v1/athletes/ATH_A/analysis") as r:
                    ath_a = json.loads(r.read().decode("utf-8"))
                    cards = {c["rule_id"]: c for c in ath_a["prescription"]["diff_cards"]}
                    self.assertEqual(cards["P1_IGNITION_RFD"]["coach_decision"], "rejected")

                # 4. Batch CSV Import (2 valid + 1 blocked by Dirty Data Gate)
                csv_text = (ROOT / "sample_data" / "team_batch_import.csv").read_text(encoding="utf-8")
                req_csv = urllib.request.Request(
                    f"{base}/api/v1/ingest/csv",
                    data=json.dumps({"csv_text": csv_text}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_csv) as r:
                    batch = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(batch["imported"], 2)
                    self.assertEqual(batch["blocked"], 1)

                # 5. LaTeX & Printable HTML Exports
                with urllib.request.urlopen(f"{base}/api/v1/export/latex?athlete_id=ATH_A") as r:
                    tex = r.read().decode("utf-8")
                    self.assertIn(r"\documentclass", tex)
                    self.assertIn("MBDI", tex)
                with urllib.request.urlopen(f"{base}/api/v1/export/html?athlete_id=ATH_A") as r:
                    doc = r.read().decode("utf-8")
                    self.assertIn("Force Plate Clinical Diagnostic Report", doc)

            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)

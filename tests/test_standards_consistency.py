"""
Cross-Module VALD / Guanneng Unified Standards & Formula Consistency Audit Suite.

Enforces single-source-of-truth invariants across:
  - standards.py (tier_benchmarks + reference_rows)
  - athlete_overview.py (12-axis radar)
  - coach.py (three-shortcoming gauges, meters & tier grades)
  - coach_evidence.py & coach_radar.py (risk radar & isometric bilateral asymmetry)
  - cross_inference.py (real-time gateway inference)
  - progress_report.py (longitudinal reference bands)
  - database.py / server.py (female sex persistence across multi-session imports)
"""

from __future__ import annotations

import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from backend.biomechanics_engine import run_full_diagnosis
from backend.coach import coach_brief
from backend.coach_radar import build_radar
from backend.constants import G_ACCEL
from backend.prescription_engine import generate_prescription_diff
from backend.progress_report import METRIC_SPECS
from backend.server import WorkbenchService
from backend.standards import dj30_rsi_jh_limits, get_tier_pair, get_tier_spec


class TestUnifiedVALDStandardsConsistency(unittest.TestCase):
    def _analyze(self, payload: dict) -> dict:
        diag = run_full_diagnosis(payload)
        presc = generate_prescription_diff(diag)
        brief = coach_brief(diag, presc)
        radar = build_radar(diag, payload, [], payload.get("test_date", "2026-12-20"), "A", None)
        return {"diag": diag, "presc": presc, "brief": brief, "radar": radar}

    def test_eur_120_ideal_vs_132_above_window_identical_everywhere(self):
        """
        Directly verifies the user-reported EUR discrepancy:
          - EUR = 1.20 (inside 1.10-1.25) -> Ideal/Elite across ALL views for both sexes.
          - EUR = 1.32 (> 1.30)           -> Above-Window / Out-of-Balance across ALL views (NOT elite!).
        """
        for sex in ("male", "female"):
            sj = 40.0 if sex == "male" else 30.0
            res_120 = self._analyze({
                "bw_kg": 75.0 if sex == "male" else 60.0,
                "sex": sex,
                "cmj_h_cm": round(sj * 1.20, 2),
                "cmj_height_method": "impulse",
                "sj_h_cm": sj,
                "sj_height_method": "impulse",
            })
            res_132 = self._analyze({
                "bw_kg": 75.0 if sex == "male" else 60.0,
                "sex": sex,
                "cmj_h_cm": round(sj * 1.32, 2),
                "cmj_height_method": "impulse",
                "sj_h_cm": sj,
                "sj_height_method": "impulse",
            })
            res_mixed = self._analyze({
                "bw_kg": 75.0 if sex == "male" else 60.0,
                "sex": sex,
                "cmj_h_cm": round(sj * 1.20, 2),
                "cmj_height_method": "impulse",
                "sj_h_cm": sj,
                "sj_height_method": "ft",
            })
            tb_mixed = {r["key"]: r for r in res_mixed["diag"]["standards"]["tier_benchmarks"]}
            self.assertEqual(tb_mixed["eur"]["grade"], "unmeasured")
            self.assertIsNone(res_mixed["diag"]["derived"]["eur"])
            self.assertEqual(res_mixed["diag"]["derived"]["eur_status"], "HEIGHT_METHOD_MISMATCH")

            for label, res, exp_tb, exp_row, exp_meets_reg, exp_meets_eli in (
                ("EUR=1.20", res_120, "elite", "区间内", True, True),
                ("EUR=1.32", res_132, "above_window", "偏高", False, False),
            ):
                tb = {r["key"]: r for r in res["diag"]["standards"]["tier_benchmarks"]}
                rows = {r["key"]: r for r in res["diag"]["standards"]["rows"]}
                ov = {r["key"]: r for r in res["diag"]["overview"]["ability"] + res["diag"]["overview"]["warning"]}

                self.assertEqual(tb["eur"]["grade"], exp_tb, f"{sex} {label} tier_benchmarks")
                self.assertEqual(tb["eur"]["meets_regular"], exp_meets_reg)
                self.assertEqual(tb["eur"]["meets_elite"], exp_meets_eli)
                self.assertEqual(rows["eur"]["result"], exp_row, f"{sex} {label} reference_rows")
                self.assertEqual(ov["eur"]["limits"], [[1.08, 1.30], [1.12, 1.25]])

                # Coach brief meters must also agree on EUR=1.20 (elite) vs EUR=1.32 (below/high)
                for tier_key in ("regular", "elite"):
                    el = next(d for d in res["brief"]["tiers"][tier_key]["dimensions"] if d["key"] == "elasticity")
                    eur_meter = next(m for m in el["visual"]["meters"] if "借力" in m["label"])
                    if label == "EUR=1.20":
                        self.assertEqual(eur_meter["zone"], "elite", f"{sex} {tier_key} EUR=1.20")
                        self.assertFalse(el["is_shortcoming"], f"{sex} {tier_key} EUR=1.20 should not trigger shortcoming")
                    else:
                        self.assertEqual(eur_meter["zone"], "below", f"{sex} {tier_key} EUR=1.32")
                        self.assertIn("偏高", eur_meter["note"])
                        self.assertTrue(el["is_shortcoming"], f"{sex} {tier_key} EUR=1.32 must flag out-of-window")

        # Progress report EUR ideal band matches TIER_SPECS elite window exactly
        eur_spec = next(m for m in METRIC_SPECS if m["key"] == "eur")
        self.assertEqual(eur_spec["band"], list(get_tier_spec("eur")["elite"]))

    def test_sj_and_dj30_rsi_grades_identical_between_overview_and_standards(self):
        """
        SJ height and DJ30 RSI (JH/CT vs FT/CT) must NEVER contradict each other across
        Overview Radar and Standards Table for either sex at any contact time.
        """
        cases = [
            # (sex, sj_cm, dj_ct_ms, dj_rsi_ft, expected_sj_grade, expected_dj_grade)
            ("male", 45.0, 168.0, 2.55, "elite", "elite"),
            ("male", 38.0, 192.0, 2.10, "regular", "regular"),
            ("male", 31.0, 240.0, 1.45, "below_regular", "below_regular"),
            ("male", 44.1, 348.0, 1.93, "elite", "regular"),  # ATH_XIONG slow-CT case!
            ("female", 35.0, 175.0, 2.10, "elite", "elite"),
            ("female", 29.0, 200.0, 1.65, "regular", "regular"),
            ("female", 24.0, 230.0, 1.15, "below_regular", "below_regular"),
        ]
        for sex, sj_cm, ct_ms, rsi_ft, exp_sj, exp_dj in cases:
            res = self._analyze({
                "bw_kg": 76.0 if sex == "male" else 58.0,
                "sex": sex,
                "sj_h_cm": sj_cm,
                "cmj_h_cm": round(sj_cm * 1.16, 2),
                "dj30_ct_ms": ct_ms,
                "dj30_rsi_ft": rsi_ft,
            })
            tb = {r["key"]: r for r in res["diag"]["standards"]["tier_benchmarks"]}
            ov = {r["key"]: r for r in res["diag"]["overview"]["ability"] + res["diag"]["overview"]["warning"]}

            # 1) SJ limits in Overview == Standards exactly
            self.assertEqual(ov["sj"]["limits"], [tb["sj_h_cm"]["regular_bounds"][0], tb["sj_h_cm"]["elite_bounds"][0]])
            self.assertEqual(tb["sj_h_cm"]["grade"], exp_sj)

            # 2) DJ30 RSI in Overview uses fixed FT/CT scale matching Standards 1:1 (zero ct_s moving goalposts)
            self.assertEqual(tb["dj30_rsi_ft"]["grade"], exp_dj)
            ft_reg, ft_eli = ov["rsi"]["limits"]
            self.assertEqual(ov["rsi"]["limits"], list(get_tier_pair("dj30_rsi_ft", sex)))
            self.assertFalse(ov["rsi"]["provisional"])
            ov_dj_grade = "elite" if ov["rsi"]["value"] >= ft_eli - 1e-6 else ("regular" if ov["rsi"]["value"] >= ft_reg - 1e-6 else "below_regular")
            self.assertEqual(ov_dj_grade, exp_dj)

    def test_female_elite_athlete_passes_both_standards_and_coach_gauges(self):
        """Female athlete hitting female-elite VALD benchmarks must get Elite in Standards AND Coach gauges."""
        female_elite = {
            "bw_kg": 60.0,
            "sex": "female",
            "cmj_height_method": "impulse",
            "cmj_h_cm": 41.5,
            "sj_h_cm": 35.5,
            "cmj_ttt_ms": 690.0,
            "cmj_peak_power_w_kg": 53.0,
            "sq_1rm": 102.0,    # 1.70 BW (>= 1.65 female elite)
            "dl_1rm": 120.0,    # 2.00 BW (>= 1.95 female elite)
            "pc_1rm": 67.5,     # 1.125 BW (>= 1.08 female elite; BCR=0.662 >= 0.65)
            "imtp_pf_bw": 4.20, # >= 4.05 female elite
            "imtp_250_pct": 85.0,
            "imtp_rfd": 8400.0, # 14.27 BW/s (>= 13.2 female elite)
            "cmj_pf_bw": 2.95,  # DSI = 0.702 (optimal window)
            "dj30_rsi_ft": 2.10,
            "dj30_ct_ms": 182.0,
            "cmj_asym_ecc": 4.0,
            "cmj_asym_con": 3.0,
            "tts_30_ms": 860.0,
        }
        res = self._analyze(female_elite)
        tb = {r["key"]: r for r in res["diag"]["standards"]["tier_benchmarks"]}
        for k in ("cmj_h_cm", "sj_h_cm", "sq_rel", "dl_rel", "pc_rel", "imtp_rel_measured", "rfd_bw_s", "mcp_w_kg", "rsi_mod", "dj30_rsi_ft"):
            self.assertEqual(tb[k]["grade"], "elite", f"Female elite {k} expected elite, got {tb[k]}")

        eli_bundle = res["brief"]["tiers"]["elite"]
        self.assertEqual(eli_bundle["shortcoming_count"], 0, f"Female elite had unexpected shortcomings: {eli_bundle['shortcoming_keys']}")
        str_dim = next(d for d in eli_bundle["dimensions"] if d["key"] == "strength")
        for g in str_dim["visual"]["gauges"]:
            self.assertEqual(g["zone"], "elite", f"Female elite gauge {g['label']} failed: {g}")
            self.assertNotIn("差 ", g["note"])

    def test_bilateral_symmetry_lsi_and_isometric_asymmetry_formula_unified(self):
        """
        1) coach_evidence.py uses (L-R)/max(L,R)*100 (NOT 200*(L-R)/(L+R)).
        2) Overview LSI limits strictly complement TIER_SPECS asymmetry limits (LSI + Asym == 100%).
        3) TTS = 1150 ms passes Regular (<=1200 ms) everywhere without conflicting 1100 ms warning.
        """
        payload = {
            "bw_kg": 80.0,
            "cmj_h_cm": 44.0,
            "sj_h_cm": 38.0,
            "cmj_pf_l_n": 1000.0,
            "cmj_pf_r_n": 920.0,
            "sl_imtp_l_n": 1500.0,
            "sl_imtp_r_n": 1380.0,
            "sl_cmj_l_h_cm": 22.0,
            "sl_cmj_r_h_cm": 20.5,
            "rtp_hip_l": 100.0,
            "rtp_hip_r": 90.0,
            "tts_30_ms": 1120.0,
        }
        res = self._analyze(payload)
        ov = {r["key"]: r for r in res["diag"]["overview"]["ability"] + res["diag"]["overview"]["warning"]}
        # LSI [91, 95] for push (asym 9/5) and [91, 94] for pull & height (asym 9/6)
        self.assertEqual(ov["push"]["limits"], [91.0, 95.0])
        self.assertEqual(ov["pull"]["limits"], [91.0, 94.0])
        self.assertEqual(ov["height"]["limits"], [91.0, 94.0])
        # Isometric hip asymmetry must be exactly 10.0% = (100-90)/100*100, NOT 10.53% = 200*10/190!
        hip_measure = next(m for m in res["radar"]["measures"] if m["key"] == "hip_iso")
        self.assertAlmostEqual(hip_measure["value"], 10.0, places=3)
        # TTS 1120ms must NOT trigger safety warning (regular <= 1150ms)
        self.assertFalse(res["diag"]["gates"]["safety_mahalanobis"]["warning"])
        self.assertEqual(next(r for r in res["diag"]["standards"]["tier_benchmarks"] if r["key"] == "tts_30_ms")["grade"], "regular")

    def test_estimated_mcp_never_graded_as_official_tier(self):
        """Force-velocity estimated peak power must be tagged 'estimated' and never graded elite/below."""
        res = self._analyze({"bw_kg": 80.0, "cmj_h_cm": 48.0, "cmj_pf_bw": 3.2})
        tb = {r["key"]: r for r in res["diag"]["standards"]["tier_benchmarks"]}
        self.assertTrue(res["diag"]["derived"]["mcp_is_est"])
        self.assertEqual(tb["mcp_w_kg"]["grade"], "estimated")
        self.assertIsNone(tb["mcp_w_kg"]["meets_regular"])
        self.assertIsNone(tb["mcp_w_kg"]["meets_elite"])

    def test_female_sex_persists_across_subsequent_sessions_without_sex_column(self):
        """Uploading a follow-up session without 'sex' must inherit the athlete's stored 'female' sex."""
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "sex_persist.db")
            r1 = svc.ingest_summary({
                "athlete_id": "FEM_01", "athlete_name": "女队员测试", "sex": "female",
                "bw_kg": 58.0, "test_date": "2026-12-01", "cmj_h_cm": 38.5, "sj_h_cm": 34.0,
            })
            self.assertTrue(r1["accepted"])
            # Second session omits 'sex' completely
            r2 = svc.ingest_summary({
                "athlete_id": "FEM_01", "bw_kg": 58.0, "test_date": "2026-12-10",
                "cmj_h_cm": 39.2, "sj_h_cm": 34.5,
            })
            self.assertTrue(r2["accepted"])
            analysis = svc.get_athlete_analysis("FEM_01")
            self.assertEqual(analysis["athlete"]["sex"], "female")
            self.assertEqual(analysis["diagnosis"]["normalized_input"]["sex"], "female")
            self.assertEqual(analysis["diagnosis"]["overview"]["sex"], "female")
            tb = {r["key"]: r for r in analysis["diagnosis"]["standards"]["tier_benchmarks"]}
            self.assertEqual(tb["cmj_h_cm"]["grade"], "elite")  # 39.2 >= 38 female elite!
            self.assertEqual(tb["sj_h_cm"]["grade"], "elite")   # 34.5 >= 34 female elite!


if __name__ == "__main__":
    unittest.main()

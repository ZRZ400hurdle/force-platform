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
            res_120 = self._analyze({"bw_kg": 75.0 if sex == "male" else 60.0, "sex": sex, "cmj_h_cm": round(sj * 1.20, 2), "sj_h_cm": sj})
            res_132 = self._analyze({"bw_kg": 75.0 if sex == "male" else 60.0, "sex": sex, "cmj_h_cm": round(sj * 1.32, 2), "sj_h_cm": sj})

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
                self.assertEqual(ov["eur"]["limits"], [[1.05, 1.30], [1.10, 1.25]])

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
            ("male", 44.0, 168.0, 2.55, "elite", "elite"),
            ("male", 38.0, 192.0, 2.10, "regular", "regular"),
            ("male", 29.0, 240.0, 1.35, "below_regular", "below_regular"),
            ("male", 44.1, 348.0, 1.93, "elite", "regular"),  # ATH_XIONG slow-CT case!
            ("female", 33.5, 175.0, 2.05, "elite", "elite"),
            ("female", 28.0, 200.0, 1.55, "regular", "regular"),
            ("female", 22.0, 230.0, 1.05, "below_regular", "below_regular"),
        ]
        for sex, sj_cm, ct_ms, rsi_ft, exp_sj, exp_dj in cases:
            ct_s = ct_ms / 1000.0
            ft_s = rsi_ft * ct_s
            h_m = (G_ACCEL * ft_s * ft_s) / 8.0
            rsi_jh = h_m / ct_s
            res = self._analyze({
                "bw_kg": 76.0 if sex == "male" else 58.0,
                "sex": sex,
                "sj_h_cm": sj_cm,
                "cmj_h_cm": round(sj_cm * 1.15, 2),
                "dj30_ct_ms": ct_ms,
                "dj30_rsi_ft": rsi_ft,
            })
            tb = {r["key"]: r for r in res["diag"]["standards"]["tier_benchmarks"]}
            ov = {r["key"]: r for r in res["diag"]["overview"]["ability"] + res["diag"]["overview"]["warning"]}

            # 1) SJ limits in Overview == Standards exactly
            self.assertEqual(ov["sj"]["limits"], [tb["sj_h_cm"]["regular_bounds"][0], tb["sj_h_cm"]["elite_bounds"][0]])
            self.assertEqual(tb["sj_h_cm"]["grade"], exp_sj)

            # 2) DJ30 RSI_JH in Overview produces EXACT same grade as RSI_FT in Standards
            self.assertEqual(tb["dj30_rsi_ft"]["grade"], exp_dj)
            jh_reg, jh_eli = ov["rsi"]["limits"]
            self.assertEqual(ov["rsi"]["limits"], dj30_rsi_jh_limits(ct_s, sex))
            self.assertFalse(ov["rsi"]["provisional"])
            ov_dj_grade = "elite" if rsi_jh >= jh_eli - 1e-6 else ("regular" if rsi_jh >= jh_reg - 1e-6 else "below_regular")
            self.assertEqual(ov_dj_grade, exp_dj, f"{sex} CT={ct_ms} RSI_FT={rsi_ft} RSI_JH={rsi_jh:.3f} lim={ov['rsi']['limits']}")

    def test_female_elite_athlete_passes_both_standards_and_coach_gauges(self):
        """Female athlete hitting female-elite VALD benchmarks must get Elite in Standards AND Coach gauges."""
        female_elite = {
            "bw_kg": 60.0,
            "sex": "female",
            "cmj_height_method": "impulse",
            "cmj_h_cm": 40.5,
            "sj_h_cm": 34.5,
            "cmj_ttt_ms": 700.0,
            "cmj_peak_power_w_kg": 52.0,
            "sq_1rm": 99.0,     # 1.65 BW (>= 1.60 female elite)
            "dl_1rm": 117.0,    # 1.95 BW (>= 1.85 female elite)
            "pc_1rm": 66.0,     # 1.10 BW (>= 1.05 female elite; BCR=0.667 >= 0.65)
            "imtp_pf_bw": 4.10, # >= 3.90 female elite
            "imtp_250_pct": 84.0,
            "imtp_rfd": 8200.0, # 13.9 BW/s (>= 12.5 female elite)
            "cmj_pf_bw": 2.90,  # DSI = 0.707 (optimal window)
            "dj30_rsi_ft": 2.05,
            "dj30_ct_ms": 185.0,
            "cmj_asym_ecc": 4.0,
            "cmj_asym_con": 3.0,
            "tts_30_ms": 910.0,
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
            "cmj_pf_r_n": 900.0,
            "sl_imtp_l_n": 1500.0,
            "sl_imtp_r_n": 1350.0,
            "sl_cmj_l_h_cm": 22.0,
            "sl_cmj_r_h_cm": 20.0,
            "rtp_hip_l": 100.0,
            "rtp_hip_r": 90.0,
            "tts_30_ms": 1150.0,
        }
        res = self._analyze(payload)
        ov = {r["key"]: r for r in res["diag"]["overview"]["ability"] + res["diag"]["overview"]["warning"]}
        # LSI [90, 94] for push (asym 10/6) and [90, 92] for pull & height (asym 10/8)
        self.assertEqual(ov["push"]["limits"], [90.0, 94.0])
        self.assertEqual(ov["pull"]["limits"], [90.0, 92.0])
        self.assertEqual(ov["height"]["limits"], [90.0, 92.0])
        # Isometric hip asymmetry must be exactly 10.0% = (100-90)/100*100, NOT 10.53% = 200*10/190!
        hip_measure = next(m for m in res["radar"]["measures"] if m["key"] == "hip_iso")
        self.assertAlmostEqual(hip_measure["value"], 10.0, places=3)
        # TTS 1150ms must NOT trigger safety warning (regular <= 1200ms)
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
                "bw_kg": 58.0, "test_date": "2026-12-01", "cmj_h_cm": 36.5, "sj_h_cm": 32.5,
            })
            self.assertTrue(r1["accepted"])
            # Second session omits 'sex' completely
            r2 = svc.ingest_summary({
                "athlete_id": "FEM_01", "bw_kg": 58.0, "test_date": "2026-12-10",
                "cmj_h_cm": 37.0, "sj_h_cm": 33.0,
            })
            self.assertTrue(r2["accepted"])
            analysis = svc.get_athlete_analysis("FEM_01")
            self.assertEqual(analysis["athlete"]["sex"], "female")
            self.assertEqual(analysis["diagnosis"]["normalized_input"]["sex"], "female")
            self.assertEqual(analysis["diagnosis"]["overview"]["sex"], "female")
            tb = {r["key"]: r for r in analysis["diagnosis"]["standards"]["tier_benchmarks"]}
            self.assertEqual(tb["cmj_h_cm"]["grade"], "elite")  # 37 >= 36 female elite!
            self.assertEqual(tb["sj_h_cm"]["grade"], "elite")   # 33 >= 32 female elite!


if __name__ == "__main__":
    unittest.main()

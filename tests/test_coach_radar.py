import sys
from pathlib import Path
import unittest
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from backend.coach_radar import landing_window, quality_summary, rolling_trend
from backend.partner_csv import normalize_partner_test_type
from backend.server import WorkbenchService


class CoachRadarTest(unittest.TestCase):
    def test_rollup_uses_prior_distinct_matching_dates_and_median(self):
        protocol = ["akimbo", "impulse", "A"]
        base = [dict(test_date=f"2026-11-{i:02}", radar_protocol=protocol, cmj_h_cm=50, cmj_ttt_ms=800)
                for i in range(1, 10)]
        base.extend([
            dict(test_date="2026-11-09", radar_protocol=protocol, cmj_h_cm=51, cmj_ttt_ms=800),
            dict(test_date="2026-11-10", radar_protocol=["arms", "impulse", "A"], cmj_h_cm=70, cmj_ttt_ms=640),
            dict(test_date="2026-11-11", radar_protocol=protocol, radar_mass_drift=True, cmj_h_cm=100, cmj_ttt_ms=1200),
        ])
        current = dict(cmj_h_cm=49.5, cmj_ttt_ms=912)
        observed = rolling_trend(current, base, "2026-11-12", protocol, True)
        self.assertEqual(observed, dict(n=6, height_pct=-1.0, time_pct=14.0, rsi_pct=-13.2))
        self.assertEqual(rolling_trend(current, base[:3], "2026-11-12", protocol, True), {"n": 3})
        self.assertEqual(rolling_trend(current, base, "2026-11-12", protocol, False), {"n": 6})

    def test_only_a_verified_two_board_landing_yields_a_window(self):
        t = list(range(-100, 1310, 10))
        left = [2.4 if v == 1150 else 1.0 for v in t]
        right = [2.0 if v == 1140 else 1.0 for v in t]
        waveform = {"source_test_type": "CMJ", "series": {"t_ms": t, "fz_l_bw": left, "fz_r_bw": right},
                    "phases_ms": {"takeoff": 700, "landing": 1000}}
        self.assertEqual(landing_window(waveform),
                         {"start": 1000, "end": 1200, "peak_ms": 1150, "pct": 18.2})
        self.assertIsNone(landing_window({**waveform, "source_test_type": "SL_CMJ"}))
        self.assertIsNone(landing_window({**waveform, "series": {"t_ms": t[:120], "fz_l_bw": left, "fz_r_bw": right}}))

    def test_partner_qc_and_six_rebound_protocol(self):
        counts = dict(valid=3, reference_only=1, invalid_for_scoring=1)
        trials = [{"qc_code": "SJ_OBVIOUS_PRE_DIP"}, {"qc_code": "SL_OPPOSITE_PLATE_TOUCH",
                  "qc_warnings": ["检测到空载零偏，已自动归零校正。"]}]
        qc = quality_summary({"trial_counts": counts, "mass_qc": {"drift_warnings": ["波动"]}}, trials)
        self.assertEqual(qc, dict(valid=3, excluded=2, sj_predip=1, opposite_touch=1, zero_corrected=True, mass_drift=True))
        for label in ("直膝连续六次跳", "POGO_6", "6次直膝跳", "HOPS-6"):
            self.assertEqual(normalize_partner_test_type(label)[-1], 6)
        self.assertEqual(normalize_partner_test_type("POGO_10")[-1], 10)

    def test_saved_history_rtp_and_squad_use_the_same_radar(self):
        with tempfile.TemporaryDirectory() as temp:
            service = WorkbenchService(Path(temp) / "test.db")
            body = dict(athlete_id="radar-test", athlete_name="模拟雷达", bw_kg=80, cmj_h_cm=50, cmj_ttt_ms=800,
                        cmj_height_method="impulse", rtp_hip_l=20, rtp_hip_r=21)
            for day in range(1, 6):
                self.assertTrue(service.ingest_summary({**body, "test_date": f"2026-11-{day:02}"})["accepted"])
            latest = service.ingest_summary({**body, "test_date": "2026-11-06", "cmj_h_cm": 49.5,
                                            "cmj_ttt_ms": 912, "rtp_hip_l": 17.6, "radar_qc": {"valid": 99}})
            detail = service.get_athlete_analysis("radar-test")
            earlier = service.get_athlete_analysis("radar-test", session_id=detail["rtp_history"][0]["id"])
            row = next(row for row in service.get_squad_overview()["roster"] if row["athlete"]["id"] == "radar-test")
            self.assertEqual(detail["session_id"], latest["session_id"])
            self.assertEqual(detail["risk_radar"]["trend"], row["risk_radar"]["trend"])
            self.assertEqual(detail["risk_radar"]["trend"]["n"], 5)
            self.assertEqual(earlier["risk_radar"]["trend"], {"n": 0})
            self.assertIsNone(detail["risk_radar"]["qc"])
            self.assertEqual(detail["risk_radar"]["rtp"]["hip_iso"]["left"], 17.6)
            self.assertEqual(detail["rtp_history"][0]["metrics"]["hip_iso"]["left"], 20)

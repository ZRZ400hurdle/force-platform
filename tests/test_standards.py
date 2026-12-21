"""Regression cases for photo thresholds, monitoring and dual-plate integration."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from backend.biomechanics_engine import run_full_diagnosis
from backend.prescription_engine import generate_prescription_diff
from backend.server import WorkbenchService
from backend.report_exporter import generate_latex_report, generate_printable_html_report


def assess(history=None, **values):
    raw = dict(bw_kg=80, sport_position="basketball_guard", cmj_asym_ecc=4,
               cmj_epf_bw=2.6, cmj_peak_power_w_kg=68, cmj_rsi_mod=.70)
    return run_full_diagnosis({**raw, **values}, history_sessions=history)


def row(diag, key):
    return next(v for v in diag["standards"]["rows"] if v["key"] == key)


class StandardCases(unittest.TestCase):
    def test_reference_csv_roster_and_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = WorkbenchService(Path(tmp) / "test.db")
            csv_data = (ROOT / "sample_data/cmj_standards.csv").read_text(encoding="utf-8")
            self.assertEqual(s.ingest_csv_batch(csv_data)["imported"], 4)
            squad = {a["athlete"]["id"]: a for a in s.get_squad_overview()["roster"]}
            self.assertEqual(squad["DEMO_G"]["cmj_group"], "金组")
            self.assertEqual(squad["DEMO_G"]["readiness"]["light"], "AMBER")
            self.assertEqual(squad["DEMO_C"]["readiness"]["light"], "RED")
            center = s.get_athlete_analysis("DEMO_C")
            for fn in (generate_latex_report, generate_printable_html_report):
                report = fn(center["athlete"], center["diagnosis"], center["prescription"])
                self.assertNotIn("None", report)
                self.assertIn("未测", report)
            a = s.get_athlete_analysis("DEMO_G")
            self.assertEqual(a["prescription"]["summary_counts"]["accepted"], 0)
            prop_slots = a["prescription"]["proposed_weekly_plan"]
            self.assertEqual(sum(i["sets"] for i in prop_slots if i["is_high_neural"]), 10)
            unconfirmed_slots = a["prescription"]["final_weekly_plan"]
            self.assertEqual(sum(i["sets"] for i in unconfirmed_slots if i["is_high_neural"]), 12)
            s.record_prescription_decision({
                "athlete_id": "DEMO_G",
                "session_id": a["session_id"],
                "rule_id": "CMJ_FRAMEWORK",
                "status": "accepted",
                "reason": "确认按0.85容量执行",
            })
            a_confirmed = s.get_athlete_analysis("DEMO_G")
            slots = a_confirmed["prescription"]["final_weekly_plan"]
            self.assertEqual(sum(i["sets"] for i in slots if i["is_high_neural"]), 10)
            for fn in (generate_latex_report, generate_printable_html_report):
                rep = fn(a_confirmed["athlete"], a_confirmed["diagnosis"], a_confirmed["prescription"])
                for token in ("YELLOW", "前段偏低", "金组", "0.85", "当日调整后的训练计划"):
                    self.assertIn(token, rep)
                self.assertNotIn("None", rep)

    def test_units_preload_and_missing_fields(self):
        diag = assess(cmj_fv0_n=1920, imtp_start_n=900, imtp_f100_n=1300,
                      dj45_h_cm=46, dj45_ct_ms=200, cmj_h_cm=2, cmj_ttt_ms=600)
        self.assertEqual(diag["derived"]["cmj_fv0_n_kg"], 24)
        self.assertAlmostEqual(diag["derived"]["imtp_rfd_100"], 4000)
        self.assertEqual(diag["derived"]["dj45_rsi_jh"], 2.3)
        self.assertEqual(diag["normalized_input"]["cmj_h_m"], .02)
        self.assertIsNone(diag["sensitivity"]["mass_scenarios"][1]["sq_rel"])
        self.assertIsNone(diag["gates"]["safety_mahalanobis"]["d_m2"])
        self.assertTrue(diag["ode_tapering"]["illustrative"])
        bad = assess(dj45_rsi_ft=2.4, dj45_rsi_jh=3.2, dj45_ct_ms=210)
        self.assertFalse(bad["dirty_data_gate"]["passed"])
        self.assertFalse(generate_prescription_diff(bad)["final_weekly_plan"])

    def test_non_basketball_drop_is_only_review(self):
        diag = assess([{"rsi_mod": .70}], sport_position="track_jumps", baseline_rsi_mod=.7, cmj_rsi_mod=.55)
        self.assertEqual(diag["standards"]["today"], "NA")
        self.assertEqual(diag["standards"]["monitoring"]["flag"], "REVIEW")

    def test_group_boundaries_are_not_percentile_bands(self):
        for sport, low, mid, high in (("basketball_guard", .60, .69, .80), ("basketball_center", .55, .65, .75)):
            for x, expected in [(low-.0001, "WHITE"), (low, "PURPLE"), (mid-.0001, "PURPLE"),
                                (mid, "GOLD"), (high, "GOLD"), (high+.0001, "GOLD")]:
                f = assess(sport_position=sport, cmj_rsi_mod=x)["standards"]
                self.assertEqual(f["group"], expected)
                if x == high:
                    self.assertEqual(f["signal"], "有条件金组")
        self.assertEqual(assess(cmj_epf_bw=2.5)["standards"]["group"], "PURPLE")
        self.assertEqual(assess(cmj_epf_bw=None)["standards"]["group"], "PENDING")
        diag = assess(cmj_peak_power_w_kg=66)
        self.assertEqual(row(diag, "cmj_peak_power_w_kg")["result"], "金")
        self.assertEqual(diag["standards"]["group"], "PURPLE")
        self.assertEqual(row(assess(cmj_edrfd_n_s_kg=137), "cmj_edrfd_n_s_kg")["result"], "金")
        self.assertEqual(row(assess(cmj_ecc_peak_power_w_kg=-17), "cmj_ecc_peak_power_w_kg")["result"], "紫")

    def test_asymmetry_precedes_outputs_including_l3(self):
        for val, screen in ((9.99, "通过"), (-10, "复核"), (15, "复核"), (-15.01, "限制")):
            diag = assess(cmj_asym_ecc=val)
            self.assertEqual(diag["standards"]["screen"], screen)
            if screen == "限制":
                self.assertEqual(diag["standards"]["group"], "WHITE")
                self.assertEqual(diag["readiness"]["light"], "RED")
                self.assertTrue(all(s["sets"] == 0 for s in generate_prescription_diff(diag)["final_weekly_plan"]))
            if screen == "复核":
                self.assertFalse(diag["gates"]["safety_mahalanobis"]["veto"])
        diag = assess(cmj_asym_ecc=None, cmj_asym_con=3)
        self.assertEqual(diag["standards"]["group"], "PENDING")
        self.assertIsNone(diag["derived"]["cmj_asym_ecc"])

    def test_scope(self):
        for pos in ("track_jumps", "football", "volleyball", "unknown", "general"):
            f = assess(sport_position=pos)["standards"]
            self.assertEqual(f["group"], "NA")
            self.assertFalse(f["basketball"])
        self.assertEqual(assess(sport_position="basketball_forward")["standards"]["group"], "NA")
        self.assertFalse(assess(cmj_protocol="arms")["standards"]["basketball"])
        self.assertFalse(run_full_diagnosis({"bw_kg": 80})["standards"]["basketball"])

    def test_athlete_baseline_and_strict_limits(self):
        for last, now, expected in [(.95, .95, "NORMAL"), (.94, .94, "YELLOW"), (.90, .90, "YELLOW"),
                                    (.89, .88, "ORANGE"), (.86, .85, "ORANGE"), (.86, .8499, "RED"),
                                    (1, .8999, "RED"), (1, .90, "NORMAL")]:
            diag = assess([{"rsi_mod": last}], baseline_rsi_mod=1, cmj_rsi_mod=now)
            self.assertEqual(diag["standards"]["monitoring"]["flag"], expected)
            if expected == "YELLOW":
                self.assertEqual(generate_prescription_diff(diag)["readiness_multipliers"]["volume_coeff"], .85)
            if expected == "ORANGE":
                self.assertEqual(diag["standards"]["today"], "PURPLE")
        m = assess(baseline_asym_pct=2, cmj_asym_ecc=-8)["standards"]["monitoring"]
        self.assertTrue(m["asym_alert"])
        self.assertEqual(m["asym_change_pp"], 6)

    def test_p1_p2_quartile_and_medians(self):
        for total, band in ((179,None),(180,"Q1"),(248,"Q2"),(274,"Q3"),(295,"Q4"),(392,"Q4"),(393,None)):
            p = assess(cmj_con_impulse_ns=total)["standards"]["phase"]
            self.assertEqual(p["quartile"], band)
            self.assertIsNone(p["quadrant"])
        for a,b,label in [(150,130,"前段偏低"), (140,145,"后段偏低"), (140,140,"均衡"), (150,145,"两段偏低")]:
            p = assess(cmj_p1_ns=140, cmj_p2_ns=140, quartile_p1_median_ns=a,
                       quartile_p2_median_ns=b)["standards"]["phase"]
            self.assertEqual(p["quadrant"], label)
            self.assertEqual(p["total"],280)
        p = assess(cmj_p1_ns=140,cmj_p2_ns=120,cmj_con_impulse_ns=280,quartile_p1_median_ns=150,
                   quartile_p2_median_ns=125)["standards"]["phase"]
        self.assertIsNone(p["quadrant"])

    def test_eur_dsi_and_jump_cohorts(self):
        for height, expected in [(43.19, "偏低"), (43.2, "区间内"), (52, "区间内"), (52.01, "偏高")]:
            self.assertEqual(
                row(assess(cmj_h_cm=height, cmj_height_method="impulse", sj_h_cm=40, sj_height_method="impulse"), "eur")["result"],
                expected,
            )
        self.assertEqual(row(assess(cmj_h_cm=48, cmj_height_method="unspecified", sj_h_cm=40, sj_height_method="unspecified"), "eur")["result"], "未测")
        for pf in (3,4):
            self.assertEqual(row(assess(cmj_pf_bw=pf, imtp_pf_bw=5), "dsi")["result"], "区间内")
        diag = assess(floor_clean_kg=116, pc_1rm=106, straight10_rsi_ft=2.15,
                      straight10_stiffness_n_m=55100, keiser_squat_w_kg=45, dj45_rsi_ft=2.8)
        for k in ("floor_clean_rel","pc_rel","keiser_squat_w_kg"):
            self.assertEqual(row(diag,k)["result"],"区间内")
        for k in ("straight10_rsi_ft","straight10_stiffness_n_m"):
            self.assertEqual(row(diag,k)["result"],"原图未分档")
        self.assertIsNone(diag["derived"]["dj45_rsi_jh"])

    def test_dj_hop_and_net_force(self):
        diag = assess(dj45_rsi_jh=2.5, dj45_ct_ms=160, dj30_ct_ms=190, dj30_rsi_ft=2.1,
                      sdi_10_pct=22, imtp_pf_n=3200, imtp_is_net_force="false", imtp_rfd=12000)
        self.assertAlmostEqual(diag["derived"]["dj45_rsi_jh"], 2.5)
        self.assertNotEqual(diag["derived"]["dj45_rsi_ft"], 2.5)
        self.assertEqual(diag["derived"]["imtp_pf_n"], 3200)
        self.assertIsNone(diag["derived"]["imtp_f100_n"])
        self.assertIsNone(diag["derived"]["rsi_10_5"])
        self.assertEqual(len(diag["box_curve"]["points"]),2)
        diag = assess(dj30_ct_ms=185, dj30_rsi_ft=2.3, dj45_rsi_ft=2.2, imtp_pf_n=3200,
                      imtp_is_net_force=True, imtp_f100_n=1000, imtp_f250_n=3000)
        self.assertIsNone(diag["derived"]["dj45_ct_ms"])
        self.assertIsNone(diag["box_curve"]["optimal_box_cm"])
        self.assertAlmostEqual(diag["derived"]["imtp_rfd_100"],10000)
        self.assertAlmostEqual(diag["derived"]["imtp_f250_n"],3784.8)
        for count in (4,5,10):
            hops = [{"ct_ms":200 if i<count else 250,"ft_ms":500} for i in range(10)]
            h = assess(hop10_hops=hops)["hop10_detail"]
            self.assertEqual(h["rsi_10_5"], 2.5 if count >=5 else None)
            if count>=5:
                self.assertAlmostEqual(h["rsi_10_5_jh"],1.5328125)

    def test_saved_baseline_and_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = WorkbenchService(Path(tmp)/"test.db")
            for day, x in enumerate([.80,.75,.74],1):
                payload = dict(athlete_id="case", sport_position="basketball_guard", bw_kg=80,
                               cmj_asym_ecc=7, cmj_h_ft_cm=x*60, cmj_ttt_ms=600,
                               baseline_session=day==1, test_date=f"2026-12-0{day}")
                self.assertTrue(s.ingest_summary(payload)["accepted"])
            a = s.get_athlete_analysis("case")
            self.assertEqual(a["diagnosis"]["standards"]["monitoring"]["flag"],"YELLOW")
            for fn in (generate_latex_report,generate_printable_html_report):
                report = fn(a["athlete"],a["diagnosis"],a["prescription"])
                self.assertIn("YELLOW",report)
                self.assertIn("数据标准",report)
            self.assertEqual(s.run_stateless_diagnose(dict(athlete_id="case", bw_kg=80,
                cmj_height_method="impulse",cmj_h_cm=30,cmj_ttt_ms=700))["diagnosis"]["standards"]["monitoring"]["flag"], "INSUFFICIENT")

    def test_waveform_signed_integral_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = WorkbenchService(Path(tmp)/"test.db", seed_demo=True)
            data = (ROOT/"sample_data/raw_waveform_1000hz_demo.csv").read_text(encoding="utf-8-sig")
            res = s.ingest_waveform(dict(csv_text=data, athlete_id="ATH_A", save_to_session=True,test_date="2027-01-01"))
            self.assertIsNotNone(res["saved_session_id"])
            em = res["waveform"]["extracted_metrics"]
            self.assertAlmostEqual(em["cmj_p1_ns"] + em["cmj_p2_ns"], em["cmj_con_impulse_ns"], places=4)
            self.assertNotAlmostEqual(em["cmj_p1_ns"], em["cmj_con_impulse_100ms_ns"], places=1)
            self.assertGreater(em["cmj_peak_power_w_kg"],0)
            diag = s.get_athlete_analysis("ATH_A")["diagnosis"]
            self.assertAlmostEqual(diag["derived"]["cmj_epf_bw"], em["cmj_epf_bw"])
            self.assertIsNone(diag["derived"]["tts_30_ms"])
            self.assertIsNone(diag["derived"]["imtp_rel"])
            json.dumps(diag, allow_nan=False)

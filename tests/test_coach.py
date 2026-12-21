"""Automated verification for the reshaped Three-Shortcoming Coach Dashboard & Two-Tier Standards."""
import json
import re
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from backend import APP_VERSION
from backend.server import WorkbenchService

FORBIDDEN_JARGON = re.compile(
    r"CMJ|SJ|DJ|IMTP|mRSI|RSI|RFDI|RFD|MCP|EUR|DSI|BCR|PCR|APR|USR|UBR|ILA|SDI|TTS|VBT|1RM|RPE|马氏|D_M|贝叶斯|净冲量|离心|向心|×"
)


def _collect_user_strings(brief: dict) -> list[str]:
    """Extracts all human-facing display text from coach_brief (ignoring internal dict keys/IDs)."""
    texts = [brief.get("headline", ""), brief.get("action", "")]
    for k, v in brief.get("facts", []):
        texts.extend([k, v])
    for bundle in (brief.get("tiers") or {}).values():
        texts.extend([bundle["tier_label"], bundle["headline"], bundle["priority_advice"]])
        for dim in bundle["dimensions"]:
            texts.extend([dim["title"], dim["short_action"], dim["level_label"], dim["summary"]])
            texts.extend(dim["why_lines"])
            texts.extend(dim["coaching_tips"])
            vis = dim["visual"]
            for bar in vis.get("bars", []):
                texts.extend([bar["label"], bar["weaker_side"], bar["detail"]])
            for g in vis.get("gauges", []):
                texts.extend([g["label"], g["current"], g["regular_ref"], g["elite_ref"], g["note"]])
            for m in vis.get("meters", []):
                texts.extend([m["label"], m["current"], m["regular_ref"], m["elite_ref"], m["note"]])
        for ch in bundle["choices"]:
            texts.extend([ch["badge"], ch["button_label"], ch["title"], ch["level_label"], ch["reason_short"]])
            p = ch["plan"]
            texts.extend([p["focus_title"], p["coach_quote"], p["retest_goal"]])
            for day in p["days"]:
                texts.extend([day["day"], day["name"], day["purpose"], day["cue"], day.get("auto_kg", "")])
    return [t for t in texts if t]


class CoachCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.fixtures_demo import seed_full_test_squad
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.service = WorkbenchService(Path(cls.tmp.name) / "test.db")
        seed_full_test_squad(cls.service.db)
        cls.service.ingest_csv_batch((ROOT / "sample_data/cmj_standards.csv").read_text("utf-8"))
        cls.roster = {r["athlete"]["id"]: r for r in cls.service.get_squad_overview()["roster"]}

    def test_zero_scientific_jargon_across_entire_squad(self):
        for aid in self.roster:
            brief = self.service.get_athlete_analysis(aid)["coach_brief"]
            joined = "\n".join(_collect_user_strings(brief))
            match = FORBIDDEN_JARGON.search(joined)
            self.assertIsNone(match, f"Forbidden jargon '{match.group(0) if match else ''}' leaked in {aid}:\n{joined}")

    def test_two_tier_benchmarks_sync_between_lab_and_coach(self):
        # ATH_F meets widened Regular benchmarks, while Elite benchmarks flag shortcomings
        rec_f = self.service.get_athlete_analysis("ATH_F")
        tb = rec_f["diagnosis"]["standards"]["tier_benchmarks"]
        self.assertGreaterEqual(len(tb), 25)
        self.assertEqual({r["domain"] for r in tb}, {"asymmetry", "strength", "elasticity"})

        reg_f = rec_f["coach_brief"]["tiers"]["regular"]
        eli_f = rec_f["coach_brief"]["tiers"]["elite"]
        self.assertEqual(reg_f["primary_status"], "balanced")
        self.assertEqual(reg_f["shortcoming_count"], 0)
        self.assertGreaterEqual(eli_f["shortcoming_count"], 2)

        # ATH_D squats >= 2x body weight but jumps < 60 cm -> strength-to-jump conversion is only average
        rec_d = self.service.get_athlete_analysis("ATH_D")
        for tier in ("regular", "elite"):
            t = rec_d["coach_brief"]["tiers"][tier]
            self.assertEqual(t["primary_status"], "elasticity")
            el = next(d for d in t["dimensions"] if d["key"] == "elasticity")
            self.assertIn("力量转化一般", el["summary"])

    def test_decision_uses_matching_training_and_retest_across_input_sets(self):
        from backend.report_exporter import coach_lines

        cases = (
            ({"cmj_h_cm": 49}, "已记录双脚下蹲跳 49 厘米", "补记同一次下蹲跳"),
            ({"sq_1rm": 88}, "88 公斤", "约为 120 公斤"),
            ({"sq_1rm": 165, "cmj_h_cm": 52, "cmj_ttt_ms": 720, "sj_h_cm": 45}, "距队内 60 厘米目标", "720 毫秒"),
            ({"dj30_rsi_ft": 1.40, "dj30_ct_ms": 295}, "295 毫秒", "235 毫秒以内"),
            ({"sdi_10_pct": 25}, "25%", "16% 以内"),
            ({"sl_cmj_l_h_cm": 31, "sl_cmj_r_h_cm": 35}, "单脚原地跳高度左右相差", "9% 以内"),
            ({"tts_30_ms": 1520, "sq_1rm": 160, "cmj_h_cm": 46}, "1520 毫秒", "1300 毫秒以内"),
        )
        for data, evidence, target in cases:
            result = self.service.run_stateless_diagnose(dict(sex="male", bw_kg=80, **data))
            brief = result["coach_brief"]
            regular = brief["tiers"]["regular"]
            for bundle in brief["tiers"].values():
                for choice in bundle["choices"]:
                    sections = choice["decision"]
                    self.assertEqual([s["title"] for s in sections],
                                     ["为什么这么判", "今天怎么安排", "现场观察", "下次复测"])
                    self.assertTrue(all(s["lines"] and all(s["lines"]) for s in sections))
            sections = regular["choices"][0]["decision"]
            self.assertIn(evidence, " ".join(sections[0]["lines"]))
            self.assertIn(target, " ".join(sections[-1]["lines"]))
            report = "\n".join(coach_lines(result["diagnosis"], result["prescription"], brief))
            self.assertIn(evidence, report)
            self.assertIn(target, report)
            if regular["review"] == "stop":
                self.assertIn("暂停高冲击", regular["choices"][0]["action"])
                self.assertFalse(regular["choices"][0]["plan"]["days"])

    def test_conversion_is_a_detail_not_an_extra_penalty(self):
        for height, grade in [(46.9, "力量转化差"), (47, "力量转化一般"),
                              (59.9, "力量转化一般"), (60, "达到转化目标")]:
            result = self.service.run_stateless_diagnose(dict(sex="male", bw_kg=75, sq_1rm=150, cmj_h_cm=height, cmj_height_method="ft"))
            for bundle in result["coach_brief"]["tiers"].values():
                self.assertEqual(bundle["conversion"]["grade"], grade)
                self.assertEqual(len(bundle["dimensions"]), 3)
                self.assertEqual(bundle["shortcoming_keys"].count("elasticity"), int(height < 60))
        for data, grade in [({"sex": "male", "cmj_h_cm": 38}, "待补测"),
                            ({"sex": "male", "sq_1rm": 149, "cmj_h_cm": 38}, "暂不分档"),
                            ({"sex": "male", "sq_1rm": 155, "cmj_h_cm": 24, "cmj_protocol": "single"}, "待补双脚跳"),
                            ({"sq_1rm": 155, "cmj_h_cm": 44}, "未分级，需补充资料")]:
            brief = self.service.run_stateless_diagnose(dict(bw_kg=75, **data))["coach_brief"]
            self.assertEqual(brief["tiers"]["regular"]["conversion"]["grade"], grade)

    def test_strength_to_jump_conversion_rule(self):
        from backend.coach import conversion_check
        self.assertIsNone(conversion_check(1.95, 45.0, 40.0, sex="male"))   # squat below 2x body weight
        self.assertIsNone(conversion_check(2.10, 60.0, 52.0, sex="male"))   # jump reaches 60 cm
        self.assertIsNone(conversion_check(None, 45.0, sex="male"))
        self.assertIsNone(conversion_check(2.20, 44.0, 40.0, sex="unknown"))  # missing sex never falls back to male
        avg = conversion_check(2.05, 55.0, 49.0, sex="male")
        self.assertEqual(avg["grade"], "力量转化一般")
        self.assertTrue(38.0 <= avg["penalty"] < 70.0)
        poor = conversion_check(2.20, 44.0, 40.0, sex="male")
        self.assertEqual(poor["grade"], "力量转化差")
        self.assertGreaterEqual(poor["penalty"], 70.0)
        self.assertGreater(poor["penalty"], avg["penalty"])

    def test_shortcoming_1_bilateral_asymmetry_single_leg_and_continuous_hop(self):
        # Single-leg drop jump + braking asymmetry on ATH_A
        rec_a = self.service.get_athlete_analysis("ATH_A")
        reg_a = rec_a["coach_brief"]["tiers"]["regular"]
        self.assertEqual(reg_a["primary_status"], "asymmetry")
        asym_dim = next(d for d in reg_a["dimensions"] if d["key"] == "asymmetry")
        self.assertTrue(asym_dim["is_shortcoming"])
        self.assertEqual(asym_dim["weak_leg"], "右腿")
        self.assertTrue(len(asym_dim["visual"]["bars"]) >= 3)
        self.assertIn("右腿", asym_dim["plan"]["focus_title"])

        # Continuous 10-hop bilateral asymmetry alone also triggers bilateral shortcoming
        res_hop = self.service.run_stateless_diagnose({
            "bw_kg": 76, "hop10_asym_pct": -16.2, "sq_1rm": 135, "cmj_h_cm": 43, "sj_h_cm": 38,
        })
        reg_hop = res_hop["coach_brief"]["tiers"]["regular"]
        self.assertEqual(reg_hop["primary_status"], "asymmetry")
        asym_hop = next(d for d in reg_hop["dimensions"] if d["key"] == "asymmetry")
        self.assertEqual(asym_hop["weak_leg"], "左腿")
        self.assertTrue(any("连续快跳" in b["label"] for b in asym_hop["visual"]["bars"]))

    def test_shortcoming_2_high_jump_weak_squat_clean_mismatch(self):
        # ATH_B: Elite jump (54cm / 44cm), weak squat (102kg = 1.40BW) & weak clean (55kg = 0.75BW)
        rec_b = self.service.get_athlete_analysis("ATH_B")
        reg_b = rec_b["coach_brief"]["tiers"]["regular"]
        self.assertEqual(reg_b["primary_status"], "strength")
        str_dim = next(d for d in reg_b["dimensions"] if d["key"] == "strength")
        self.assertTrue(str_dim["is_shortcoming"])
        self.assertTrue(str_dim["mismatch_flag"])
        self.assertIn("弹跳", str_dim["summary"])
        self.assertTrue(len(str_dim["visual"]["gauges"]) >= 5)
        # Auto-calculated barbell kg hint present on squat prescription
        self.assertIn("公斤", str_dim["plan"]["days"][0]["auto_kg"])
        self.assertEqual(str_dim["plan"]["days"][0]["percentages"], [85, 90])

    def test_shortcoming_3_strong_force_low_elastic_utilization(self):
        # Strong squat/pull, symmetric legs, but low CMJ/SJ ratio (41.5/39.5=1.05), low RSI (1.36, CT 248ms), low 250ms (65%)
        res_elas = self.service.run_stateless_diagnose({
            "sex": "male",
            "bw_kg": 80, "sq_1rm": 168, "dl_1rm": 205, "pc_1rm": 88,
            "imtp_pf_bw": 5.15, "imtp_250_pct": 65, "imtp_rfd": 8600,
            "cmj_pf_bw": 2.75, "cmj_h_cm": 41.5, "cmj_height_method": "impulse", "cmj_ttt_ms": 845, "cmj_asym_ecc": 3.2,
            "sj_h_cm": 39.5, "sj_height_method": "impulse", "dj30_rsi_ft": 1.36, "dj30_ct_ms": 248,
            "sldj_l_h_cm": 23.0, "sldj_l_ct_ms": 215, "sldj_r_h_cm": 22.4, "sldj_r_ct_ms": 219,
            "sdi_10_pct": 21.5, "tts_30_ms": 940,
        })
        reg = res_elas["coach_brief"]["tiers"]["regular"]
        self.assertEqual(reg["primary_status"], "elasticity")
        self.assertEqual(reg["shortcoming_keys"], ["elasticity"])
        elas_dim = next(d for d in reg["dimensions"] if d["key"] == "elasticity")
        self.assertTrue(elas_dim["is_shortcoming"])
        self.assertTrue(elas_dim["has_strong_base"])
        self.assertIsNotNone(elas_dim["visual"]["jump_compare"])
        self.assertTrue(len(elas_dim["visual"]["meters"]) >= 4)

    def test_multi_shortcoming_priority_ranking_and_selectable_choices(self):
        # Trigger all 3 shortcomings simultaneously with distinct severities:
        #   asymmetry severe (21% gap) > strength moderate-high (jump 48cm, sq 92kg/1.15BW) > elasticity moderate (CT 242ms, DJ RSI 1.42)
        res_all3 = self.service.run_stateless_diagnose({
            "sex": "male",
            "bw_kg": 80, "sq_1rm": 92, "pc_1rm": 62,
            "cmj_h_cm": 48.0, "cmj_height_method": "impulse", "sj_h_cm": 45.2, "sj_height_method": "impulse", "cmj_asym_ecc": 21.0,
            "dj30_rsi_ft": 1.42, "dj30_ct_ms": 242,
        })
        reg = res_all3["coach_brief"]["tiers"]["regular"]
        self.assertEqual(reg["shortcoming_count"], 3)
        # Ranked strictly descending by severity_score, plus combo option = 4 selectable choices!
        main_choices = [c for c in reg["choices"] if c["choice_id"] != "combo"]
        self.assertEqual(len(main_choices), 3)
        scores = [c["severity_score"] for c in main_choices]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertTrue(main_choices[0]["recommended"])
        self.assertTrue(any(c["choice_id"] == "combo" for c in reg["choices"]))
        # Every choice carries its own distinct focus_title and 4-day actionable schedule
        titles = {c["plan"]["focus_title"] for c in reg["choices"]}
        self.assertEqual(len(titles), 4)

    def test_weight_only_and_dirty_data_gates(self):
        only_bw = self.service.run_stateless_diagnose({"bw_kg": 75})
        self.assertFalse(only_bw["coach_brief"]["valid"])
        self.assertIn("补测", only_bw["coach_brief"]["headline"])

        dirty = self.service.run_stateless_diagnose({"bw_kg": 80, "cmj_h_cm": 42, "sj_h_cm": 48})
        self.assertFalse(dirty["coach_brief"]["valid"])
        self.assertEqual(dirty["coach_brief"]["status"], "hold")

    def test_web_shortcut_opens_browser_and_reuses_local_version(self):
        launcher = runpy.run_path(str(ROOT / "app/launcher.pyw"))
        scope = launcher["start_backend_if_needed"].__globals__
        with patch("socket.socket") as sock, patch.dict(scope, service_version=lambda: APP_VERSION), \
                patch("subprocess.Popen") as start, patch("webbrowser.open_new_tab") as browser, \
                patch.object(sys, "argv", ["launcher.pyw", "--web", "--coach"]):
            sock.return_value.__enter__.return_value.connect_ex.return_value = 0
            launcher["start_backend_if_needed"]()
            launcher["launch_desktop_window"]()
            start.assert_not_called()
            browser.assert_called_once_with("http://127.0.0.1:18767/?view=overview")

    def test_shortcut_skips_running_legacy_builds(self):
        launcher = runpy.run_path(str(ROOT / "app/launcher.pyw"))
        scope = launcher["start_backend_if_needed"].__globals__
        with patch("socket.socket") as sock, patch.dict(scope, service_version=lambda:
                APP_VERSION if scope["PORT"] == 18767 else "3.1.0"), patch("subprocess.Popen") as start:
            sock.return_value.__enter__.return_value.connect_ex.return_value = 0
            launcher["start_backend_if_needed"]()
            start.assert_not_called()
            with patch.dict(scope, find_chromium_app_browser=lambda: None), patch("webbrowser.open") as show:
                with patch.object(sys, "argv", ["launcher.pyw", "--coach"]):
                    launcher["launch_desktop_window"]()
                    show.assert_called_once_with("http://127.0.0.1:18767/?view=overview")



    def test_imported_xiong_coach_20261215(self):
        # Sanitized fictional single-session fixture (ATH_SINGLE) replacing personal name while preserving full numeric scenario
        rec = self.service.get_athlete_analysis("ATH_SINGLE")
        self.assertEqual(rec["athlete"]["name"], "模拟单场队员")
        self.assertEqual(rec["test_date"], "2026-12-15")
        d = rec["diagnosis"]["derived"]
        self.assertAlmostEqual(d["cmj_h_cm"], 52.9, places=1)
        self.assertAlmostEqual(d["sj_h_cm"], 44.1, places=1)
        self.assertAlmostEqual(d["eur"], 52.9 / 44.1, places=2)
        self.assertAlmostEqual(d["sl_cmj_asym_pct"], 3.74, places=1)
        self.assertAlmostEqual(d["sl_dl_ratio"], 20.6 / 52.9, places=2)
        self.assertEqual(rec["diagnosis"]["tier"]["tier"], "L2")

        cb = rec["coach_brief"]
        reg = cb["tiers"]["regular"]
        eli = cb["tiers"]["elite"]
        self.assertEqual(reg["shortcoming_keys"], ["elasticity", "asymmetry"])
        self.assertEqual(eli["shortcoming_keys"], ["asymmetry", "elasticity"])
        dims_reg = {x["key"]: x for x in reg["dimensions"]}
        self.assertFalse(dims_reg["strength"]["measurable"])
        self.assertEqual(dims_reg["asymmetry"]["weak_leg"], "左腿")
        self.assertGreaterEqual(len(reg["choices"]), 3)

        csv_text = (ROOT / "sample_data" / "xiong_coach_20261215.csv").read_text(encoding="utf-8")
        batch = self.service.ingest_csv_batch(csv_text)
        self.assertEqual(batch["imported"], 1)
        self.assertEqual(batch["blocked"], 0)


if __name__ == "__main__":
    unittest.main()

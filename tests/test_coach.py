"""Exercise the plain-language decisions with an isolated database and no GUI."""
import json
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


class CoachCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.service = WorkbenchService(Path(cls.tmp.name) / "test.db")
        cls.service.ingest_csv_batch((ROOT / "sample_data/cmj_standards.csv").read_text("utf-8"))
        cls.roster = {r["athlete"]["id"]: r for r in cls.service.get_squad_overview()["roster"]}

    def test_protection_suppresses_every_exercise(self):
        for key in ("DEMO_C", "ATH_A", "ATH_E"):
            record = self.service.get_athlete_analysis(key)
            brief = record["coach_brief"]
            self.assertEqual(brief["week"], [])
            self.assertEqual(brief["status"], "hold")
            self.assertEqual(self.roster[key]["coach_status"], "hold")
            self.assertTrue(all(slot["sets"] == 0 for slot in record["prescription"]["final_weekly_plan"]))
            self.assertNotRegex(json.dumps(brief, ensure_ascii=False), "马氏|D_M|CMJ|P0|系数")

    def test_sets_are_already_reduced_and_match_the_plan(self):
        record = self.service.get_athlete_analysis("DEMO_G")
        brief = record["coach_brief"]
        self.assertEqual(brief["status"], "review")
        self.assertIn("12 组改为 10 组", brief["action"])
        self.assertIn("48 小时", brief["retest"])
        self.assertEqual(record["diagnosis"]["standards"]["group"], "GOLD")
        self.assertEqual(sum(r["held"] for r in brief["week"]), 2)
        self.assertIn("7.5%", "".join(brief["reasons"]))
        self.assertNotRegex(json.dumps(brief, ensure_ascii=False), "1RM|VBT|CMJ|RPE|mRSI|IMTP|×")
        for cue, slot in zip(brief["week"], record["prescription"]["final_weekly_plan"]):
            self.assertEqual(cue["day"], slot["day"])
            if slot["sets"]:
                self.assertIn(f"{slot['sets']} 组", cue["cue"])

    def test_partial_and_override_prescriptions(self):
        record = self.service.get_athlete_analysis("ATH_B")
        self.assertEqual(record["prescription"]["final_weekly_plan"][0]["sets"], 5)
        self.assertIn("5 组，每组 3 次", record["coach_brief"]["week"][0]["cue"])
        self.assertIn("休息 4 分钟", record["coach_brief"]["week"][0]["cue"])
        self.assertEqual(self.roster["ATH_F"]["readiness"]["light"], "GREEN")
        self.assertEqual(self.roster["ATH_F"]["coach_status"], "review")

    def test_stateless_preview_preserves_professional_sections(self):
        record = self.service.run_stateless_diagnose(dict(bw_kg=80, cmj_h_cm=44, cmj_ttt_ms=630,
                    cmj_asym_ecc=-16, sport_position="basketball_guard"))
        self.assertIn("standards", record["diagnosis"])
        self.assertIn("diff_cards", record["prescription"])
        self.assertIn("右侧较大", record["coach_brief"]["facts"][-1][1])
        self.assertIn("48 小时", record["coach_brief"]["retest"])

    def test_weight_alone_does_not_issue_a_coach_plan(self):
        result = self.service.run_stateless_diagnose(dict(bw_kg=75))
        self.assertFalse(result["coach_brief"]["week"])
        self.assertIn("补测", result["coach_brief"]["headline"])

    def test_conversion_ignores_effort_and_time(self):
        rows = self.service.get_athlete_analysis("ATH_B")["coach_brief"]["week"]
        self.assertEqual(rows[0]["percentages"], [85, 92])
        self.assertEqual(rows[3]["percentages"], [84])
        self.assertFalse(rows[4]["percentages"])
        self.assertNotIn("percentages", rows[2])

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
            browser.assert_called_once_with("http://127.0.0.1:18767/?view=coach")

    def test_shortcut_skips_running_legacy_builds(self):
        launcher = runpy.run_path(str(ROOT / "app/launcher.pyw"))
        scope = launcher["start_backend_if_needed"].__globals__
        with patch("socket.socket") as sock, patch.dict(scope, service_version=lambda:
                APP_VERSION if scope["PORT"] == 18767 else "2.1.0"), patch("subprocess.Popen") as start:
            sock.return_value.__enter__.return_value.connect_ex.return_value = 0
            launcher["start_backend_if_needed"]()
            start.assert_not_called()
            with patch.dict(scope, find_chromium_app_browser=lambda: None), patch("webbrowser.open") as show:
                with patch.object(sys, "argv", ["launcher.pyw", "--coach"]):
                    launcher["launch_desktop_window"]()
                    show.assert_called_once_with("http://127.0.0.1:18767/?view=coach")


if __name__ == "__main__":
    unittest.main()

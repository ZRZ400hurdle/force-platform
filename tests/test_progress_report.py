import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import urlopen

from app.backend import APP_VERSION, standards
from app.backend.server import WorkbenchService, make_handler
from http.server import ThreadingHTTPServer
from tests.test_coach import FORBIDDEN_JARGON


class TestProgressReport(unittest.TestCase):
    def setUp(self) -> None:
        from tests.fixtures_demo import seed_full_test_squad
        self._td = tempfile.TemporaryDirectory()
        self.db_path = Path(self._td.name) / "progress_test.db"
        self.svc = WorkbenchService(db_path=self.db_path)
        seed_full_test_squad(self.svc.db)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_01_seeded_athletes_verdicts_and_zero_jargon(self) -> None:
        # ATH_D improves across 3 sessions with zero regressions
        d_rep = self.svc.get_athlete_analysis("ATH_D")["progress_report"]
        self.assertEqual(d_rep["session_count"], 3)
        self.assertTrue(d_rep["has_trend"])
        self.assertEqual(d_rep["comparisons"]["first"]["verdict_key"], "improved")
        self.assertEqual(len(d_rep["comparisons"]["first"]["highlights_down"]), 0)
        self.assertGreaterEqual(d_rep["comparisons"]["first"]["counts"]["new_pb"], 3)

        # ATH_A gains strength but regresses on braking asymmetry & landing TTS
        a_rep = self.svc.get_athlete_analysis("ATH_A")["progress_report"]
        self.assertEqual(a_rep["comparisons"]["first"]["verdict_key"], "mixed")
        down_keys = [x["key"] for x in a_rep["comparisons"]["first"]["highlights_down"]]
        self.assertIn("tts_30_ms", down_keys)
        self.assertIn("cmj_asym_ecc_abs", down_keys)

        # ATH_E regresses across 2 sessions
        e_rep = self.svc.get_athlete_analysis("ATH_E")["progress_report"]
        self.assertEqual(e_rep["comparisons"]["first"]["verdict_key"], "regressed")

        # ATH_F stays within noise tolerance -> stable (no false alarm)
        f_rep = self.svc.get_athlete_analysis("ATH_F")["progress_report"]
        self.assertEqual(f_rep["comparisons"]["first"]["verdict_key"], "stable")

        # ATH_SINGLE has 1 session -> graceful baseline state
        x_rep = self.svc.get_athlete_analysis("ATH_SINGLE")["progress_report"]
        self.assertEqual(x_rep["session_count"], 1)
        self.assertFalse(x_rep["has_trend"])
        self.assertEqual(x_rep["comparisons"]["first"]["verdict_key"], "single")

        # Zero forbidden jargon in all coach-facing strings + strict JSON (no NaN)
        for aid in ("ATH_A", "ATH_B", "ATH_C", "ATH_D", "ATH_E", "ATH_F", "ATH_SINGLE"):
            rep = self.svc.get_athlete_analysis(aid)["progress_report"]
            json.dumps(rep, ensure_ascii=False, allow_nan=False)
            copy_parts = [rep["date_range_text"], *rep["protocol_notes"]]
            for mode in ("first", "prev"):
                cmp_m = rep["comparisons"][mode]
                copy_parts.extend([cmp_m["verdict_label"], cmp_m["headline"], cmp_m["narrative"]])
                for card in cmp_m["highlights_up"] + cmp_m["highlights_down"]:
                    copy_parts.extend([card["label"], card["status_label"], card["note"]])
            for s in rep["series"]:
                copy_parts.extend([s["label"], s["short_label"], s["action_up"], s["action_down"], s["trend_label"]])
                if s.get("benchmark_hint"):
                    copy_parts.append(s["benchmark_hint"])
            joined = " ".join(copy_parts)
            bad = [m.group(0) for m in FORBIDDEN_JARGON.finditer(joined)]
            self.assertEqual(bad, [], f"Forbidden jargon in {aid} progress_report: {bad}")

    def test_02_historical_session_isolation_never_leaks_future(self) -> None:
        latest_res = self.svc.get_athlete_analysis("ATH_D")
        s_list = latest_res["sessions_list"]
        self.assertEqual(len(s_list), 3)
        mid_sid = s_list[1]["id"]
        mid_date = s_list[1]["test_date"]
        future_date = s_list[2]["test_date"]

        hist_res = self.svc.get_athlete_analysis("ATH_D", session_id=mid_sid)
        rep = hist_res["progress_report"]
        self.assertEqual(rep["session_count"], 2)
        self.assertEqual(rep["last_date"], mid_date)
        self.assertNotIn(future_date, [s["test_date"] for s in rep["sessions"]])

        # Dedicated progress service method matches exactly
        rep2 = self.svc.get_athlete_progress("ATH_D", session_id=mid_sid)
        self.assertEqual(rep2["session_count"], 2)
        self.assertEqual(rep2["last_date"], mid_date)

    def test_03_protocol_separation_and_proxy_imtp_exclusion(self) -> None:
        aid = "ATH_PROTO_TEST"
        # Session 1: arms + ft CMJ 55 cm (different protocol!)
        r1 = self.svc.ingest_summary({
            "athlete_id": aid, "athlete_name": "协议隔离测试", "test_date": "2026-10-01",
            "bw_kg": 75, "sq_1rm": 135, "cmj_protocol": "arms", "cmj_height_method": "ft",
            "cmj_h_cm": 55.0, "cmj_ttt_ms": 740,
        })
        self.assertTrue(r1["accepted"])
        # Session 2: akimbo + impulse CMJ 42 cm (no measured IMTP -> proxy only)
        r2 = self.svc.ingest_summary({
            "athlete_id": aid, "athlete_name": "协议隔离测试", "test_date": "2026-10-15",
            "bw_kg": 75, "sq_1rm": 138, "cmj_protocol": "akimbo", "cmj_height_method": "impulse",
            "cmj_h_cm": 42.0, "cmj_ttt_ms": 780,
        })
        self.assertTrue(r2["accepted"])
        # Session 3: akimbo + impulse CMJ 45.5 cm
        r3 = self.svc.ingest_summary({
            "athlete_id": aid, "athlete_name": "协议隔离测试", "test_date": "2026-11-01",
            "bw_kg": 75, "sq_1rm": 144, "cmj_protocol": "akimbo", "cmj_height_method": "impulse",
            "cmj_h_cm": 45.5, "cmj_ttt_ms": 750,
        })
        self.assertTrue(r3["accepted"])

        rep = self.svc.get_athlete_progress(aid)
        self.assertEqual(rep["session_count"], 3)
        self.assertTrue(any("不同测法" in n for n in rep["protocol_notes"]))

        by_key = {s["key"]: s for s in rep["series"]}
        cmj = by_key["cmj_h_cm"]
        self.assertEqual(cmj["point_count"], 2)
        self.assertEqual(cmj["excluded_protocol_count"], 1)
        self.assertAlmostEqual(cmj["vs_first"]["delta"], 3.5, places=1)
        self.assertEqual(cmj["vs_first"]["status"], "improved")

        # Proxy IMTP must NOT appear as a measured IMTP trend series
        self.assertNotIn("imtp_rel", by_key)

    def test_04_vs_first_vs_prev_and_pb_tracking(self) -> None:
        aid = "ATH_PEAK_DROP"
        for dt, h in (("2026-10-01", 44.0), ("2026-10-15", 48.2), ("2026-11-01", 45.6)):
            res = self.svc.ingest_summary({
                "athlete_id": aid, "athlete_name": "起伏验证", "test_date": dt,
                "bw_kg": 78, "cmj_protocol": "akimbo", "cmj_height_method": "impulse",
                "cmj_h_cm": h, "cmj_ttt_ms": 760,
            })
            self.assertTrue(res["accepted"])

        rep = self.svc.get_athlete_progress(aid)
        cmj = next(s for s in rep["series"] if s["key"] == "cmj_h_cm")
        self.assertEqual(cmj["vs_first"]["status"], "slight_up")
        self.assertAlmostEqual(cmj["vs_first"]["delta"], 1.6, places=1)
        self.assertEqual(cmj["vs_prev"]["status"], "regressed")
        self.assertAlmostEqual(cmj["vs_prev"]["delta"], -2.6, places=1)
        self.assertEqual(cmj["pb"]["date"], "2026-10-15")
        self.assertAlmostEqual(cmj["pb"]["value"], 48.2, places=1)
        self.assertFalse(cmj["pb"]["is_current_pb"])
        self.assertEqual(cmj["trend_label"], "有升有降")

    def test_05_http_progress_endpoint(self) -> None:
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.svc))
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            with urlopen(f"http://127.0.0.1:{port}/api/v1/athletes/ATH_A/progress", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(body["athlete_id"], "ATH_A")
                self.assertEqual(body["session_count"], 3)
                self.assertEqual(body["comparisons"]["first"]["verdict_key"], "mixed")
            with urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=5) as resp:
                health = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(health["version"], APP_VERSION)
                self.assertTrue(health["has_progress_report"])
                self.assertEqual(health["standards_version"], standards.VERSION)
            with urlopen(f"http://127.0.0.1:{port}/index.html", timeout=5) as resp:
                cc = resp.headers.get("Cache-Control", "")
                self.assertIn("no-store", cc)
            with urlopen(f"http://127.0.0.1:{port}/api/v1/squad", timeout=5) as resp:
                squad = json.loads(resp.read().decode("utf-8"))
                by_id = {r["athlete"]["id"]: r for r in squad["roster"]}
                self.assertEqual(by_id["ATH_D"]["progress_summary"]["verdict_key"], "improved")
                self.assertEqual(by_id["ATH_D"]["progress_summary"]["session_count"], 3)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_06_non_overlapping_multisession_and_sex_benchmarks(self) -> None:
        aid = "ATH_SPLIT_FEMALE"
        r1 = self.svc.ingest_summary({
            "athlete_id": aid, "athlete_name": "分项女队员", "sex": "female", "test_date": "2026-12-10",
            "bw_kg": 62.0, "cmj_protocol": "akimbo", "cmj_height_method": "impulse",
            "cmj_h_cm": 37.5, "cmj_ttt_ms": 740,
        })
        self.assertTrue(r1["accepted"])
        r2 = self.svc.ingest_summary({
            "athlete_id": aid, "athlete_name": "分项女队员", "sex": "female", "test_date": "2026-12-12",
            "bw_kg": 62.2, "sq_1rm": 95, "dl_1rm": 115,
        })
        self.assertTrue(r2["accepted"])

        rep = self.svc.get_athlete_progress(aid)
        self.assertEqual(rep["session_count"], 2)
        self.assertFalse(rep["has_trend"])
        self.assertEqual(rep["comparisons"]["first"]["verdict_key"], "single")
        self.assertIn("跨项建档", rep["comparisons"]["first"]["verdict_label"])
        cmj = next(s for s in rep["series"] if s["key"] == "cmj_h_cm")
        self.assertIn("女参考", cmj["benchmark_hint"])
        self.assertIn("30", cmj["benchmark_hint"])
        self.assertIn("38", cmj["benchmark_hint"])


if __name__ == "__main__":
    unittest.main()

"""Regression checks for first visits, inconsistent imports, exports and repeat sessions."""
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote, urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from backend.server import WorkbenchService, make_handler, generate_synthetic_cmj_waveform


class NewAthlete(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = WorkbenchService(Path(temp.name) / "test.db")

    def save(self, aid="a", **metrics):
        result = self.service.ingest_summary(dict(athlete_id=aid, bw_kg=75, **metrics))
        self.assertTrue(result["accepted"], result)
        return self.service.get_athlete_analysis(aid)

    def http(self, path, payload=None, status=200):
        # Use the actual HTTP parser and serializer with no network listener.
        body = json.dumps(payload, ensure_ascii=False).encode() if payload else b""
        method = "POST" if payload else "GET"
        request = f"{method} {path} HTTP/1.0\r\nHost: localhost:80\r\nContent-Length: {len(body)}\r\n\r\n"
        result = io.BytesIO()

        class Stream:
            server_port = 80
            def makefile(self, *args):
                return io.BytesIO(request.encode() + body)

            def sendall(self, data):
                result.write(data)

        make_handler(self.service)(Stream(), ("127.0.0.1", 0), Stream())
        headers, response = result.getvalue().split(b"\r\n\r\n", 1)
        self.assertEqual(int(headers.split()[1]), status, response[:200])
        return headers.decode("ascii"), response.decode()

    def test_manual_input_multilingual_identity_and_session_bound_exports(self):
        aid = "测试 乙/01# &+%"
        data = dict(athlete_id=aid, athlete_name="示例<&>", bw_kg="76", cmj_h_cm="49",
                    cmj_height_method="unspecified", cmj_protocol="akimbo", test_date="2026-12-16")
        _, response = self.http("/api/v1/ingest/summary", data)
        sid = json.loads(response)["session_id"]
        _, content = self.http("/api/v1/athletes/" + quote(aid, safe="") + "/analysis")
        rec = json.loads(content)
        self.assertEqual(rec["athlete"]["id"], aid)
        self.assertEqual(rec["session_id"], sid)
        self.assertIsNone(rec["waveforms"]["current"])
        self.assertIsNone(rec["waveforms"]["pb_baseline"])
        self.assertEqual(rec["coach_brief"]["status"], "partial")
        self.assertFalse(rec["coach_brief"]["comparison"]["pairs"])
        self.assertFalse(rec["prescription"]["final_weekly_plan"])
        q = "?" + urlencode(dict(athlete_id=aid, session=sid, tier="elite"))
        headers, tex = self.http("/api/v1/export/latex" + q)
        self.assertIn("filename*=UTF-8''", headers)
        self.assertIn("精英高水平组", tex)
        _, html = self.http("/api/v1/export/html" + q)
        self.assertIn("示例&lt;&amp;&gt;", html)
        self.assertIn("已记录成绩", html)
        self.assertNotIn("三大核心能力均达标", html)
        self.http("/api/v1/ingest/summary", dict(data, cmj_h_cm=51))
        self.http("/api/v1/export/html" + q, status=409)

    def test_identity_checks_and_csv_errors_are_row_scoped(self):
        batch = self.service.ingest_csv_batch(
            "\ufeffathlete_id,athlete_name,bw_kg,cmj_h_cm,test_date\n"
            "A,甲,73,48,2026/12/15\nA,乙,79,51,2026-12-16\n"
            ",丙,73,44,2026-12-15\nB,乙,73,NaN,2026-12-15\n"
            "C,丙,73,55,2026-02-30\nD,丁,73,50cm,2026-12-15\n"
            "E,戊,73,52,2026-12-15,extra\nF,己,72,44,2026-12-15")
        self.assertEqual((batch["imported"], batch["blocked"]), (2, 6))
        self.assertEqual(len(self.service.db.get_sessions("A")), 1)
        self.assertEqual(self.service.db.get_sessions("A")[0]["test_date"], "2026-12-15")
        self.assertIsNone(self.service.db.get_athlete("B"))
        self.assertIsNotNone(self.service.db.get_athlete("F"))
        for fields in (dict(sq_1rm=0), dict(sl_cmj_l_h_cm=-2), dict(cmj_h_cm=5000),
                       dict(tts_30_ms=-1), dict(cmj_ttt_ms=0), dict(cmj_ttt_ms=.75), dict(imtp_pf_bw=3800), dict(sq_reps=1.5)):
            self.http("/api/v1/ingest/summary", dict(athlete_id="invalid", bw_kg="76", **fields), 422)
        self.assertIsNone(self.service.db.get_athlete("invalid"))

    def test_review_overrides_progression_in_both_tiers(self):
        rec = self.save(tts_30_ms=1500)
        self.assertEqual(rec["diagnosis"]["readiness"]["light"], "RED")
        for tier in rec["coach_brief"]["tiers"].values():
            self.assertEqual(tier["review"], "stop")
            self.assertIn("1.5 秒", tier["headline"])
            self.assertTrue(all(not c["plan"]["days"] for c in tier["choices"]))
        self.assertTrue(all(row["sets"] == 0 for row in rec["prescription"]["final_weekly_plan"]))
        rec = self.save(sex="male", cmj_asym_ecc=19, sq_1rm=160, cmj_h_cm=42, cmj_height_method="impulse", sj_h_cm=40, sj_height_method="impulse")
        for tier in rec["coach_brief"]["tiers"].values():
            self.assertGreater(len(tier["choices"]), 1)
            self.assertTrue(all("暂停" in c["action"] and not c["plan"]["days"] for c in tier["choices"]))

    def test_retest_uses_matching_visits_and_no_other_athlete(self):
        self.save(test_date="2026-12-01", cmj_h_cm=41, cmj_height_method="ft", cmj_asym_ecc=-8)
        self.save(test_date="2026-12-02", cmj_h_cm=56, cmj_height_method="impulse")
        self.save(test_date="2026-12-03", cmj_h_cm=54, cmj_height_method="ft", cmj_protocol="arms")
        self.save("other", test_date="2026-12-04", cmj_h_cm=60, cmj_height_method="ft")
        rec = self.save(test_date="2026-12-05", cmj_h_cm=45, cmj_height_method="ft", cmj_asym_ecc=6)
        comparison = rec["coach_brief"]["comparison"]
        self.assertEqual(comparison["date"], "2026-12-01")
        self.assertEqual([p["change"] for p in comparison["pairs"]], ["+4厘米", "-2个百分点"])
        _, report = self.http("/api/v1/export/html?athlete_id=a")
        self.assertIn("+4厘米", report)
        self.assertNotIn("None", report)

    def test_primary_height_method_is_not_silently_changed(self):
        fields = dict(cmj_h_ft_cm=46, cmj_h_imp_cm=42, cmj_h_cm=42, cmj_ttt_ms=800)
        for method, height in (("ft", 46), ("impulse", 42)):
            rec = self.save(cmj_height_method=method, **fields)
            self.assertEqual(rec["diagnosis"]["derived"]["cmj_h_cm"], height)
            self.assertEqual(rec["diagnosis"]["normalized_input"]["cmj_height_method"], method)
            self.assertFalse(rec["coach_brief"]["comparison"]["pairs"])

    def test_sparse_dimensions_zero_and_direction(self):
        for fields, side in ((dict(sl_cmj_l_h_cm=15, sl_cmj_r_h_cm=21), "左腿"),
                             (dict(cmj_asym_con=17), "右腿"), (dict(sldj_l_h_cm=18, sldj_r_h_cm=12), "右腿")):
            result = self.save(**fields)["coach_brief"]["tiers"]["regular"]
            self.assertEqual(result["measured_count"], 1)
            self.assertEqual(result["dimensions"][0]["weak_leg"], side)
            self.assertEqual(result["primary_status"], "asymmetry")
        regular = self.save(cmj_asym_ecc=0)["coach_brief"]["tiers"]["regular"]
        self.assertEqual(regular["primary_status"], "partial")
        self.assertTrue(regular["dimensions"][0]["measurable"])
        self.assertFalse(regular["dimensions"][1]["measurable"])

    def test_protocol_and_proxy_do_not_create_new_measurements(self):
        rec = self.save(cmj_protocol="single", cmj_h_cm=22, sq_1rm=160, imtp_rfd=5000)
        self.assertIsNone(rec["diagnosis"]["derived"]["rfdi_pct"])
        self.assertNotIn("60 厘米", rec["coach_brief"]["tiers"]["regular"]["dimensions"][1]["summary"])
        self.assertIn("单脚下蹲跳", str(rec["coach_brief"]["facts"]))
        self.http("/api/v1/export/html", status=400)

    def test_real_waveforms_only(self):
        self.save(cmj_h_cm=60, test_date="2026-12-01")
        for day in (2, 3):
            raw = generate_synthetic_cmj_waveform(bw_kg=75, cmj_h_cm=48, cmj_pf_bw=3.25, cmj_ttt_ms=740, seed=day)
            result = self.service.ingest_waveform(dict(athlete_id="a", test_date=f"2026-12-0{day}",
                                                     save_to_session=True, **raw))
            self.assertIsNotNone(result["saved_session_id"])
            waves = self.service.get_athlete_analysis("a")["waveforms"]
            self.assertEqual(waves["source"], "channel_b_raw")
            self.assertEqual(waves["pb_date"], None if day == 2 else "2026-12-02")

    @unittest.skipUnless(shutil.which("node"), "Node required for Canvas contract checks")
    def test_all_charts_with_partial_inputs(self):
        from tests.fixtures_demo import seed_full_test_squad
        seed_full_test_squad(self.service.db)
        tests = [{}, dict(cmj_h_cm=42), dict(sq_1rm=120), dict(dj30_rsi_ft=1.2), dict(cmj_asym_ecc=0),
                 dict(tts_30_ms=1600), dict(sl_cmj_l_h_cm=22, sl_cmj_r_h_cm=16), dict(sdi_10_pct=17),
                 dict(cmj_h_cm=47, sj_h_cm=41, sq_1rm=165), dict(imtp_pf_bw=4.2, cmj_pf_bw=2.7)]
        records = [self.save(str(i), **fields) for i, fields in enumerate(tests)]
        records += [self.service.get_athlete_analysis(a) for a in ("ATH_A", "ATH_F", "ATH_SINGLE")]
        for seed in (2, 3):
            sample = generate_synthetic_cmj_waveform(bw_kg=75, cmj_h_cm=48, cmj_pf_bw=3.25, cmj_ttt_ms=740, seed=seed)
            self.service.ingest_waveform(dict(athlete_id="0", save_to_session=True, **sample))
            records.append(self.service.get_athlete_analysis("0"))
        points = self.service.get_squad_overview()["squad_dsi_points"]
        for rec in records:
            rec["points"] = points
        subprocess.run(["node", str(ROOT / "tests/chart_smoke.js")], check=True,
                       input=json.dumps(records, allow_nan=False).encode(), timeout=20)

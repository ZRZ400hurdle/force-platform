"""Contract tests for the coach workflow. All files and profiles are synthetic."""
import base64
import hashlib
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from backend.server import GateError, WorkbenchService
from backend.release_guard import verify_release_tree
from tools.build_partner import stage_backend
from tests.test_group_csv import files, register


class ProductFlowTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.service = WorkbenchService(Path(folder.name) / "test.db")

    def preview(self, **body):
        return self.service.reviewed_import(dict(body, action="preview"))

    def test_preview_checks_earlier_rows_but_does_not_create_profiles(self):
        csv = ("athlete_id,athlete_name,bw_kg,cmj_h_cm,test_date,session_time\n"
               "a,甲,77,41,2026-01-01,10:05\na,甲,77,41,2026-01-01,10:05\n"
               "a,乙,75,36,2026-01-02,11:00\nb,丙,70,420,,\nc,丁,72,,,")
        p = self.preview(csv_text=csv)
        self.assertEqual([p[k] for k in ("total_rows", "imported", "eligible", "skipped_duplicates", "blocked")],
                         [5, 0, 1, 1, 3])
        self.assertTrue(all("session_id" not in r for r in p["rows"]))
        self.assertEqual(p["rows"][0]["test_date"], "2026-01-01")
        self.assertEqual(p["rows"][0]["session_time"], "10:05")
        self.assertIn("测法未记", str(p["rows"][0]["alignment_notes"]))
        self.assertIn("实测成绩", str(p["rows"][-1]["errors"]))
        self.assertEqual(self.service.db.list_athletes(), [])
        saved = self.service.reviewed_import(dict(action="commit", receipt=p["receipt"], csv_text=csv))
        self.assertEqual(saved["imported"], 1)
        self.assertEqual(self.service.get_squad_overview()["roster"][0]["session_count"], 1)
        self.assertEqual(self.preview(csv_text=csv)["eligible"], 0)

    def test_metadata_only_is_not_a_measurement_and_zero_asymmetry_is_valid(self):
        p = self.preview(csv_text="athlete_id,bw_kg,external_load_kg,h_cmm\nx,70,10,43")
        self.assertEqual(p["blocked"], 1)
        p = self.preview(csv_text="athlete_id,bw_kg,cmj_asym_con\nx,70,0")
        self.assertEqual(p["eligible"], 1, p)
        self.assertTrue(p["rows"][0]["test_date"])
        self.assertIn("当天日期", str(p["rows"][0]["alignment_notes"]))

    def test_changed_input_or_interleaving_rolls_back_entire_confirmation(self):
        csv = "athlete_id,bw_kg,cmj_h_cm,test_date\na,70,41,2026-11-01\nb,71,42,2026-11-01"
        receipt = self.preview(csv_text=csv)["receipt"]
        attempt = dict(action="commit", receipt=receipt, csv_text=csv)
        for change in ({"deduplicate": False}, {"csv_text": csv.replace("41", "40")}, {"receipt": ""}):
            with self.assertRaises(GateError) as error:
                self.service.reviewed_import({**attempt, **change})
            self.assertEqual(error.exception.status, 409)
            self.assertEqual(self.service.db.list_athletes(), [])
        self.service.ingest_summary(dict(athlete_id="b", bw_kg=71, cmj_h_cm=42, test_date="2026-11-01"))
        with self.assertRaises(GateError):
            self.service.reviewed_import(attempt)
        self.assertIsNone(self.service.db.get_athlete("a"))
        self.assertEqual(len(self.service.db.list_athletes()), 1)

    def test_zip_preview_and_commit_use_the_same_trial_selection(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as z:
            z.writestr("tests/04.csv", register().encode())
        archive = base64.b64encode(stream.getvalue()).decode()
        p = self.preview(archive=archive)
        self.assertEqual(p["total_trials"], 14)
        self.assertNotIn("athlete_reports", p)
        self.assertEqual(self.service.db.list_athletes(), [])
        saved = self.service.reviewed_import(dict(action="commit", receipt=p["receipt"], archive=archive))
        self.assertEqual(saved["imported"], 1)
        self.assertEqual(self.preview(files=files())["skipped_duplicates"], 1)
        m = self.service.get_squad_overview()["roster"][0]["monitor_metrics"]
        self.assertAlmostEqual(m["cmj_h_cm"]["value"], 45.127548)
        self.assertEqual(m["tts_30_ms"]["value"], 900)

    def test_monitor_respects_method_device_load_and_no_backfill(self):
        base = dict(athlete_id="x", bw_kg=72, sex="male", cmj_protocol="akimbo",
                    cmj_height_method="ft", device_model="D1", algorithm_version="1.0")
        changes = [{}, {"cmj_height_method": "impulse"}, {"device_model": "D2"}, {"external_load_kg": 10},
                   {"algorithm_version": "2.0"}, {}]
        for i, change in enumerate(changes, 1):
            self.service.ingest_summary({**base, **change, "cmj_h_cm": 40+i, "test_date": f"2026-12-{i:02}"})
        m = self.service.get_squad_overview()["roster"][0]["monitor_metrics"]["cmj_h_cm"]
        self.assertEqual(m["value"], 46)
        self.assertEqual([p["value"] for p in m["previous"]], [41])
        self.assertEqual(m["excluded"], 4)
        self.service.ingest_summary({**base, "test_date": "2026-12-07", "sq_1rm": 130})
        metrics = self.service.get_squad_overview()["roster"][0]["monitor_metrics"]
        self.assertNotIn("cmj_h_cm", metrics)
        self.assertNotIn("imtp_rel", metrics)
        self.assertIn("sq_rel", metrics)

    def test_demo_and_retest_do_not_create_production_results(self):
        base = dict(athlete_id="d", bw_kg=75, cmj_h_cm=40)
        self.service.ingest_summary({**base, "data_origin": "demo", "test_date": "2026-11-01"})
        self.service.ingest_summary({**base, "test_date": "2026-11-02"})
        self.assertEqual([s["data_origin"] for s in self.service.db.get_sessions("d")], ["demo", "demo"])
        self.service.ingest_summary({**base, "athlete_id": "live"})
        with self.assertRaisesRegex(ValueError, "独立编号"):
            self.service.ingest_summary({**base, "athlete_id": "live", "data_origin": "demo"})

    def test_history_never_merges_demo_and_production(self):
        base = dict(athlete_id="a", bw_kg=72, sex="female", cmj_protocol="akimbo",
                    cmj_height_method="ft", cmj_h_cm=40)
        for day in (1, 2):
            self.service.ingest_summary({**base, "test_date": f"2026-10-0{day}"})
        with self.service.db._conn() as db:
            db.execute("UPDATE test_sessions SET data_origin='demo' WHERE id=1")
        m = self.service.get_squad_overview()["roster"][0]["monitor_metrics"]["cmj_h_cm"]
        self.assertEqual(m["previous"], [])
        self.assertEqual(self.service.get_athlete_analysis("a", session_id=1)["data_origin"], "demo")

    def test_runtime_staging_excludes_the_build_only_denylist(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage_backend(Path(tmp))
            self.assertFalse(Path(tmp, "backend", "release_guard.py").exists())
            self.assertTrue(Path(tmp, "backend", "team_monitor.py").is_file())
            self.assertTrue(Path(tmp, "launcher.py").is_file())

    def test_release_contacts_require_matching_license_path_and_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            notice = Path(tmp, "_internal", "notices", "upstream.txt")
            notice.parent.mkdir(parents=True)
            notice.write_text("Author <test@invalid.test>", encoding="utf8")
            digest = hashlib.sha256(notice.read_bytes()).hexdigest()
            allowed = {"_internal/notices/upstream.txt": digest, "report.txt": digest}
            self.assertFalse(verify_release_tree(tmp)["passed"])
            self.assertTrue(verify_release_tree(tmp, license_digests=allowed)["passed"])
            report = Path(tmp, "report.txt")
            report.write_bytes(notice.read_bytes())
            self.assertFalse(verify_release_tree(tmp, license_digests=allowed)["passed"])
            report.unlink()
            notice.write_text("Unexpected change", encoding="utf8")
            checked = verify_release_tree(tmp, license_digests=allowed)
            self.assertEqual(checked["violations"][0]["code"], "LICENSE_MISMATCH")

    def test_scope_is_part_of_squad_cache_and_import(self):
        for org in ("A", "B"):
            self.service.ingest_summary(dict(athlete_id=org, source_org=org, bw_kg=70, cmj_h_cm=35))
        for scope in ("A", "B", "", "B"):
            squad = self.service.get_squad_overview(tenant_scope=scope)
            self.assertEqual({r["athlete"]["id"] for r in squad["roster"]}, {scope} if scope else {"A", "B"})
        with self.assertRaises(GateError) as error:
            self.service.reviewed_import(
                dict(action="preview", csv_text="athlete_id,source_org,bw_kg,cmj_h_cm\nB,A,70,38"),
                tenant_scope="A")
        self.assertEqual(error.exception.status, 403)


if __name__ == "__main__":
    unittest.main()

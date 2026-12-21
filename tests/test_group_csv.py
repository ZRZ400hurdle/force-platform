import base64
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from backend.group_csv import from_archive, parse_files
from backend.biomechanics_engine import run_full_diagnosis
from backend.server import WorkbenchService


HEADER = ("athlete_id,队员,日期,test_type,trial_index,腿侧,原组测状态,原指标及单位,"
          "原合格成绩,统一复算冲量跳高 (cm),落地稳定测试参考体重 (kg),直腿跳现场选中序号")
DATA = [
    "CMJ,1,,已采用,冲量法 (cm),45.127548,47,,",
    "CMJ,2,,合格备选,冲量法 (cm),49,50,,",
    "SJ,1,,未计分,冲量法 (cm),,,,",
    "SJ,2,,已采用,冲量法 (cm),39.100001,40,,",
    "SL_CMJ,1,L,已采用,跳高 (cm),20,20,,",
    "SL_CMJ,2,R,已采用,跳高 (cm),25,25,,",
    "SL_SJ,1,L,已采用,跳高 (cm),16,16,,",
    "CMJA,1,,已采用,跳高 (cm),52,52,,",
    "SJA,1,,已采用,跳高 (cm),44,44,,",
    "TTS,1,L,已采用,稳定 (s),0.81,,80,",
    "TTS,2,R,已采用,稳定 (ms),900,,80,",
    "ASH_I_L,1,,已采用,净峰力 (N),120,,,",
    "ASH_I_R,1,,已采用,净峰力 (N),150,,,",
    "POGO_FREE,3,,已采用,RSR,2.32,,,2、5、6、8",
]


def register(rows=DATA):
    return "\ufeff" + HEADER + "\n" + "\n".join("P,测试员,2026-01-01,"+r for r in rows)


def files(rows=DATA):
    return [dict(name="04.csv", text=register(rows))]


class GroupCsvTest(unittest.TestCase):
    def test_archive_register_and_duplicate_submission(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as z:
            z.writestr("tests/04.csv", register().encode())
            z.writestr("tests/readme.txt", "notes")
        with tempfile.TemporaryDirectory() as tmp:
            service = WorkbenchService(Path(tmp) / "db.sqlite")
            res = service.ingest_group(from_archive(base64.b64encode(stream.getvalue())))
            self.assertEqual(res["imported"], 1, res["rows"])
            self.assertEqual(service.ingest_group(files())["skipped_duplicates"], 1)
            diag = service.get_athlete_analysis("P")["diagnosis"]
            self.assertEqual(diag["csv_results"]["counts"], dict(已采用=12,合格备选=1,未计分=1,total=14,measured=0))
            self.assertIsNone(diag["csv_results"]["trials"][2]["score"])
            self.assertEqual(diag["csv_results"]["trials"][-1]["hops"], [2,5,6,8])
            ratios = {r["key"]:r["value"] for r in diag["ratios"]}
            self.assertAlmostEqual(diag["derived"]["eur"], 45.127548/39.100001, places=9)
            self.assertAlmostEqual(ratios["eur"], 45.127548/39.100001, places=8)
            self.assertEqual(ratios["uniform_eur"], 47/40)
            self.assertEqual(ratios["sl_eur_l"], 1.25)
            self.assertNotIn("sl_eur_r", ratios)
            self.assertEqual(ratios["sl_cmj_lsi_pct"], 80)
            self.assertEqual(ratios["tts_lsi_pct"], 90)
            self.assertEqual(ratios["ash_lsi_pct"], 80)
            self.assertAlmostEqual(ratios["arm_eur"], 52/44)
            self.assertAlmostEqual(ratios["arm_gain"], (52/45.127548-1)*100)
            self.assertAlmostEqual(ratios["sl_dl_l"], 2000/45.127548)
            self.assertEqual(diag["normalized_input"]["prone_press_peak_n"],120)
            self.assertIsNone(diag["derived"]["dj30_rsi_ft"])

    def test_no_cross_protocol_or_missing_denominator(self):
        for extra in (dict(sj_h_cm=40,cmj_protocol="arms"), dict(sj_h_cm=40,sj_qc_status="all_pre_dip"),
                      dict(sja_h_cm=38),dict(sl_sj_l_h_cm=22)):
            diag = run_full_diagnosis(dict(bw_kg=70,cmj_h_cm=50,reported_eur=1.99,**extra))
            self.assertIsNone(diag["derived"]["eur"])
            self.assertNotIn("eur", [r["key"] for r in diag["ratios"]])
            self.assertIsNone(next(r["value"] for r in diag["overview"]["ability"] if r["key"]=="eur"))

    def test_ambiguous_or_invalid_results_never_enter_scores(self):
        for bad in (DATA+[DATA[0]], DATA+["SJ,3,,已采用,跳高 (cm),60,60,,"],
                    DATA+["SL_SJ,2,,已采用,跳高 (cm),18,18,,"],
                    DATA+["SJ,3,,合格备选,跳高 (cm),NaN,,,"],
                    DATA+["SJ,3,,合格备选,跳高 (m),0.6,,,"]):
            with self.assertRaises(ValueError):
                parse_files(files(bad))
        with self.assertRaises(ValueError):
            parse_files([dict(name="03_Unscored_Filtered.csv",text="")])

    def test_shoulder_side_follows_code_not_physical_plate(self):
        wave = ["athlete_id,test_date,test_type,trial_index,bw_kg,time_s,fz_left_n,fz_right_n"]
        for side, peak in (("L",145),("R",175)):
            for i in range(600):
                force = peak if 300 <= i < 480 else 25
                wave.append(f"P,2026-01-01,ASH_I_{side},1,80,{i/500},{force},0")
        group = files(DATA[11:13])+[dict(name="wave.csv",text="\n".join(wave))]
        p = parse_files(group)["athlete_sessions"][0]["workbench_payload"]
        self.assertEqual([p["ash_i_l_n"],p["ash_i_r_n"]],[120,150])
        records = p["csv_results"]["trials"]
        self.assertEqual([(r["side"], r["samples"]) for r in records],[("L",600),("R",600)])
        self.assertEqual([r["metrics"]["pf_n"] for r in records],[120,150])
        with self.assertRaises(ValueError):
            parse_files(group+[dict(name="copy.csv",text="\n".join(wave))])

    def test_eur_method_combinations_persistence_reopen_and_reports_no_backfill(self):
        from backend.report_exporter import generate_latex_report, generate_printable_html_report

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "eur_combo.sqlite"
            svc = WorkbenchService(db_path)

            # 1) Mixed method: CMJ impulse 45 / SJ flight-time 38 + uniform impulse 47/40
            mixed_rows = [
                "CMJ,1,,已采用,冲量法 (cm),45,47,,",
                "SJ,1,,已采用,腾空法 (cm),38,40,,",
                "CMJA,1,,已采用,冲量法 (cm),52,52,,",
                "SJA,1,,已采用,冲量法 (cm),44,44,,",
                "TTS,1,L,已采用,稳定 (ms),920,,75,",
                "TTS,2,R,已采用,稳定 (ms),940,,75,",
            ]
            parsed_pre = parse_files(files(mixed_rows))["athlete_sessions"][0]
            self.assertIsNone(parsed_pre["summary"]["eur"]["standard_impulse_eur"])
            res = svc.ingest_group(files(mixed_rows))
            self.assertEqual(res["imported"], 1)

            # Reopen database from scratch to confirm zero side-channel backfill on reload
            svc_reopened = WorkbenchService(db_path)
            ana = svc_reopened.get_athlete_analysis("P")
            diag = ana["diagnosis"]
            ratios = {r["key"]: r["value"] for r in diag["ratios"]}
            ov_ab = {r["key"]: r for r in diag["overview"]["ability"]}
            self.assertIsNone(diag["derived"]["eur"])
            self.assertEqual(diag["derived"]["eur_status"], "HEIGHT_METHOD_MISMATCH")
            self.assertNotIn("eur", ratios)
            self.assertAlmostEqual(ratios["uniform_eur"], 47.0 / 40.0, places=6)
            self.assertIsNone(ov_ab["eur"]["value"])
            # Coach brief & prescription must NOT backfill arm_eur (52/44) or uniform_eur into formal EUR shortcoming
            for bundle in ana["coach_brief"]["tiers"].values():
                el_dim = next(d for d in bundle["dimensions"] if d["key"] == "elasticity")
                self.assertIsNone(el_dim["visual"]["jump_compare"])
                self.assertFalse(el_dim["is_shortcoming"])
            self.assertFalse(any(c["rule_id"] == "P2_MICRO_PARAMS" for c in ana["prescription"]["diff_cards"]))
            html_doc = generate_printable_html_report(ana["athlete"], diag, ana["prescription"], brief=ana["coach_brief"])
            tex_doc = generate_latex_report(ana["athlete"], diag, ana["prescription"], brief=ana["coach_brief"])
            self.assertIn("45.0 cm / 38.0 cm (未测)", html_doc)
            self.assertNotIn("1.1842", html_doc)
            self.assertNotIn("1.1842", tex_doc)

            # 2) Both flight-time (45 / 38): standard_impulse_eur is None, flight-time primary EUR = 45/38
            ft_rows = "\ufeff" + HEADER + "\n" + "\n".join(
                "P_FT,测试乙,2026-01-02," + r for r in [
                    "CMJ,1,,已采用,腾空法 (cm),45,,,",
                    "SJ,1,,已采用,腾空法 (cm),38,,,",
                    "TTS,1,L,已采用,稳定 (ms),910,,75,",
                ]
            )
            parsed_ft = parse_files([dict(name="04.csv", text=ft_rows)])["athlete_sessions"][0]
            self.assertIsNone(parsed_ft["summary"]["eur"]["standard_impulse_eur"])
            svc_reopened.ingest_group([dict(name="04.csv", text=ft_rows)])
            ana_ft = WorkbenchService(db_path).get_athlete_analysis("P_FT")
            self.assertAlmostEqual(ana_ft["diagnosis"]["derived"]["eur"], 45.0 / 38.0, places=6)
            self.assertEqual(ana_ft["diagnosis"]["derived"]["eur_method"], "ft")
            self.assertIsNone(ana_ft["diagnosis"]["derived"]["standard_impulse_eur"])

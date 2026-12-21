"""
Failing-first regression suite for P2 remediations (Items 12-13) from
ForcePlatform_Agent_整改与回归验收任务书.md:
  - Item 12 (`vendor_export_adapter` & `/api/v1/ingest/vendor_export`):
    Single-template ForceDecks-style long CSV + raw waveform export adapter
    (3-layer summary/trial/waveform separation, 80kg+2000N net -> 2784.8N gross once,
    2784.8N gross unchanged, unknown caliber flagged without brand guessing,
    action_limb vs result_limb vs plate_side separation, valid 0.0% asymmetry vs
    invalid 0cm jump height vs blank missing, cross-midnight timezone, duplicate
    athlete names, idempotent re-import, same-ID revision conflict, unknown metric
    retention, de-identified export, field catalog, and '未用真实导出验证').
  - Item 13 (`pilot_eval` & `/api/v1/pilot/review`, `/api/v1/pilot/export`):
    Local-only de-identified pilot evaluation export (PII/team/contact/waveform
    stripping, per-20-athlete review time, alerts, false alarms, denominators,
    missing counts, missed-review refusal when unalerted sample is unaudited,
    two-coach independent review + adjudicator tie-break, and strict separation
    between coach adoption rate and system judgment accuracy).
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from backend import pilot_eval, vendor_export_adapter as vea
from backend.biomechanics_engine import normalize_vendor_payload
from backend.server import WorkbenchService, make_handler

CSV_HEADER = (
    "source_system,tenant_id,group_name,profile_id,profile_name,sex,"
    "session_id,test_id,trial_id,test_type,repetition,result_limb,action_limb,plate_side,"
    "recorded_utc,recorded_tz,metric_id,value,unit,scale,force_caliber,modified_utc"
)


def _make_csv(rows: list[str]) -> str:
    return "\n".join([CSV_HEADER, *rows]) + "\n"


class TestP2ValdAdapterAndPilotEvaluation(unittest.TestCase):
    # ------------------------------------------------------------------
    # P2-12: Vendor Export Adapter — Layers, Units, Caliber & Sides
    # ------------------------------------------------------------------
    def test_p2_12_layers_force_caliber_single_scaling_sides_and_field_catalog(self):
        # 1. Explicit synthetic-only status & field catalog
        self.assertEqual(vea.VALIDATION_STATUS, "synthetic_only_not_validated_with_real_export")
        self.assertIn("未用真实导出验证", vea.VALIDATION_STATUS_LABEL)
        catalog = vea.field_catalog()
        self.assertEqual(catalog["validation_status"], vea.VALIDATION_STATUS)
        self.assertIn("未用真实导出验证", catalog["validation_status_label"])
        self.assertGreaterEqual(len(catalog["required_columns"]), 8)
        self.assertGreaterEqual(len(catalog["supported_metrics"]), 7)

        # 2. 80 kg, g=9.81, net 2000 N (2.000 kN * scale 1 -> 2000 N net) => 2784.8 N gross (applied ONCE!)
        #    Plus cross-midnight UTC 2026-06-15T23:30:00Z at +08:00 => local_date 2026-06-16
        #    Plus unknown metric CUSTOM_FD_INDEX retained with warning
        #    Plus SL_CMJ right leg performed on physical Left plate (action_limb=Right, plate_side=Left)
        #    Plus CMJ Left/Right PEAK_VERTICAL_FORCE preserved separately
        csv_net = _make_csv([
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9001,T-IMTP-1,,IMTP,,,,Dual,2026-06-15T23:30:00Z,+08:00,BODY_WEIGHT,80.0,kg,,,2026-06-15T23:35:00Z",
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9001,T-IMTP-1,,IMTP,,Trial,,Dual,2026-06-15T23:30:00Z,+08:00,PEAK_VERTICAL_FORCE,2.000,kN,1.0,net,2026-06-15T23:35:00Z",
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9001,T-CMJ-1,TR-C1,CMJ,1,Trial,,Dual,2026-06-15T23:32:00Z,+08:00,JUMP_HEIGHT_IMP_MOM,0.445,m,1.0,,2026-06-15T23:35:00Z",
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9001,T-CMJ-1,TR-C1,CMJ,1,Left,,Left,2026-06-15T23:32:00Z,+08:00,PEAK_VERTICAL_FORCE,1180,N,1.0,total,2026-06-15T23:35:00Z",
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9001,T-CMJ-1,TR-C1,CMJ,1,Right,,Right,2026-06-15T23:32:00Z,+08:00,PEAK_VERTICAL_FORCE,1140,N,1.0,total,2026-06-15T23:35:00Z",
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9001,T-CMJ-1,TR-C1,CMJ,1,Asym,,Dual,2026-06-15T23:32:00Z,+08:00,ECC_BRAKING_IMPULSE_ASYM,0.0,%,1.0,,2026-06-15T23:35:00Z",
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9001,T-SJ-1,,SJ,,Trial,,Dual,2026-06-15T23:33:00Z,+08:00,JUMP_HEIGHT_IMP_MOM,,cm,1.0,,2026-06-15T23:35:00Z",
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9001,T-SL-L,TR-SL1,SL_CMJ,1,Left,Left,Left,2026-06-15T23:34:00Z,+08:00,JUMP_HEIGHT_IMP_MOM,0.225,m,1.0,,2026-06-15T23:35:00Z",
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9001,T-SL-R,TR-SR1,SL_CMJ,1,Right,Right,Left,2026-06-15T23:34:30Z,+08:00,JUMP_HEIGHT_IMP_MOM,0.240,m,1.0,,2026-06-15T23:35:00Z",
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9001,T-CMJ-1,TR-C1,CMJ,1,Trial,,Dual,2026-06-15T23:32:00Z,+08:00,CUSTOM_FD_INDEX,42.7,arb,1.0,,2026-06-15T23:35:00Z",
        ])
        parsed = vea.parse_export([{"name": "net_export.csv", "text": csv_net}])
        self.assertEqual(parsed["errors"], [])
        self.assertEqual(len(parsed["sessions"]), 1)
        sess = parsed["sessions"][0]
        pay = sess["payload"]

        # Summary + Trial layers present, 0 raw waveforms -> waveform QC disabled, never synthesized!
        self.assertGreater(sess["layers"]["summary"], 0)
        self.assertGreater(sess["layers"]["trial"], 0)
        self.assertEqual(sess["layers"]["waveform"], 0)
        self.assertFalse(sess["waveform_qc"][0]["qc_enabled"])

        # Cross-midnight timezone resolution
        self.assertEqual(sess["local_date"], "2026-06-16")
        self.assertEqual(pay["test_date"], "2026-06-16")

        # Net 2000 N + 80*9.81 (784.8 N) = 2784.8 N gross, applied once even after normalize_vendor_payload!
        self.assertAlmostEqual(pay["imtp_pf_n"], 2784.8, places=2)
        self.assertFalse(pay["imtp_is_net_force"])
        norm_after, _ = normalize_vendor_payload(pay)
        self.assertAlmostEqual(norm_after["imtp_pf_n"], 2784.8, places=2)

        # Scaling applied once (0.445 m -> 44.5 cm; 0.225 m -> 22.5 cm; 0.240 m -> 24.0 cm)
        self.assertAlmostEqual(pay["cmj_h_cm"], 44.5, places=2)
        self.assertAlmostEqual(pay["sl_cmj_l_h_cm"], 22.5, places=2)
        self.assertAlmostEqual(pay["sl_cmj_r_h_cm"], 24.0, places=2)
        self.assertEqual(sess["metric_meta"]["sl_cmj_r_h_cm"]["action_limb"], "R")
        self.assertEqual(sess["metric_meta"]["sl_cmj_r_h_cm"]["plate_side"], "L")

        # Left/Right CMJ peak vertical forces preserved
        self.assertAlmostEqual(pay["cmj_pf_l_n"], 1180.0, places=1)
        self.assertAlmostEqual(pay["cmj_pf_r_n"], 1140.0, places=1)

        # Valid 0.0% asymmetry preserved as 0.0; blank SJ height kept missing (not 0)
        self.assertEqual(pay["cmj_asym_ecc"], 0.0)
        self.assertNotIn("sj_h_cm", pay)

        # Unknown metric retained with warning
        self.assertIn("CUSTOM_FD_INDEX", parsed["unknown_metrics"])
        self.assertTrue(any(w["code"] == "UNKNOWN_METRIC_RETAINED" for w in parsed["warnings"]))

        # 3. Already-gross 2784.8 N stays 2784.8 N (never adds BW again)
        csv_gross = _make_csv([
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9002,T-IMTP-2,,IMTP,,,,Dual,2026-06-16T02:00:00Z,+08:00,BODY_WEIGHT,80.0,kg,,,",
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9002,T-IMTP-2,,IMTP,,Trial,,Dual,2026-06-16T02:00:00Z,+08:00,PEAK_VERTICAL_FORCE,2784.8,N,1.0,gross,",
        ])
        pay_gross = vea.parse_export([{"name": "gross.csv", "text": csv_gross}])["sessions"][0]["payload"]
        self.assertAlmostEqual(pay_gross["imtp_pf_n"], 2784.8, places=2)

        # 4. Unknown force caliber -> flagged FORCE_CALIBER_UNKNOWN, never guessed from source_system="vald_forcedecks"!
        csv_unk_cal = _make_csv([
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9003,T-IMTP-3,,IMTP,,,,Dual,2026-06-16T03:00:00Z,+08:00,BODY_WEIGHT,80.0,kg,,,",
            "vald_forcedecks,ORG-01,甲队,ATH-101,模拟张伟,male,SES-9003,T-IMTP-3,,IMTP,,Trial,,Dual,2026-06-16T03:00:00Z,+08:00,PEAK_VERTICAL_FORCE,2000.0,N,1.0,,",
        ])
        sess_unk = vea.parse_export([{"name": "unk.csv", "text": csv_unk_cal}])["sessions"][0]
        self.assertNotIn("imtp_pf_n", sess_unk["payload"])
        self.assertTrue(any(w["code"] == "FORCE_CALIBER_UNKNOWN" for w in sess_unk["warnings"]))

        # 5. Raw waveform layer: QC enabled ONLY when declared sample_rate_hz AND channel definitions exist
        wf_no_fs = "# fp_waveform_v1, test_id=T-CMJ-1, channels=time_s|fz_l_n|fz_r_n\ntime_s,fz_l_n,fz_r_n\n0.0,400,400\n"
        self.assertFalse(vea.parse_waveform_file("no_fs.csv", wf_no_fs)["qc_enabled"])
        wf_lines = ["# fp_waveform_v1, test_id=T-CMJ-1, sample_rate_hz=1000, channels=time_s|fz_l_n|fz_r_n", "time_s,fz_l_n,fz_r_n"]
        wf_lines.extend(f"{i * 0.001:.4f},392.4,392.4" for i in range(150))
        wf_ok = vea.parse_waveform_file("ok_wf.csv", "\n".join(wf_lines))
        self.assertTrue(wf_ok["qc_enabled"])
        self.assertEqual(wf_ok["qc"]["status"], "pass")

    def test_p2_12_idempotency_revision_conflict_duplicate_names_invalid_zero_and_deidentification(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "p2_vendor.db")

            # Missing external IDs rejected (cannot substitute name or date)
            bad_no_id = _make_csv([
                "fd_style,ORG-01,甲队,,无编号队员,male,SES-1,T-1,,CMJ,,Trial,,,2026-06-16T01:00:00Z,+08:00,BODY_WEIGHT,75,kg,,,",
            ])
            res_bad = vea.parse_export([{"name": "bad.csv", "text": bad_no_id}])
            self.assertEqual(len(res_bad["errors"]), 1)

            # Duplicate athlete names ("模拟李明") with distinct profile_id + invalid zero jump height on 3rd metric
            csv_two_same_name = _make_csv([
                "fd_style,ORG-01,甲队,P-101,模拟李明,male,SES-A1,T-A1,,CMJ,,Trial,,,2026-06-16T01:00:00Z,+08:00,BODY_WEIGHT,75.0,kg,,,2026-06-16T01:05:00Z",
                "fd_style,ORG-01,甲队,P-101,模拟李明,male,SES-A1,T-A1,,CMJ,,Trial,,,2026-06-16T01:00:00Z,+08:00,JUMP_HEIGHT_IMP_MOM,44.0,cm,,,2026-06-16T01:05:00Z",
                "fd_style,ORG-01,甲队,P-101,模拟李明,male,SES-A1,T-SJ1,,SJ,,Trial,,,2026-06-16T01:02:00Z,+08:00,JUMP_HEIGHT_IMP_MOM,0,cm,,,2026-06-16T01:05:00Z",
                "fd_style,ORG-01,甲队,P-102,模拟李明,male,SES-B1,T-B1,,CMJ,,Trial,,,2026-06-16T01:10:00Z,+08:00,BODY_WEIGHT,82.0,kg,,,2026-06-16T01:15:00Z",
                "fd_style,ORG-01,甲队,P-102,模拟李明,male,SES-B1,T-B1,,CMJ,,Trial,,,2026-06-16T01:10:00Z,+08:00,JUMP_HEIGHT_IMP_MOM,50.5,cm,,,2026-06-16T01:15:00Z",
            ])
            ing1 = svc.ingest_vendor_export([{"name": "batch1.csv", "text": csv_two_same_name}])
            self.assertEqual(ing1["counts"]["imported"], 2)
            self.assertEqual(len(svc.db.list_athletes()), 2)
            # Invalid 0 cm SJ height warned and excluded from derived sj_h_cm
            a101 = svc.get_athlete_analysis("fd_style:ORG-01:P-101")
            self.assertIsNone(a101["diagnosis"]["derived"]["sj_h_cm"])

            # Re-importing exact same file -> idempotent duplicate (0 new sessions)
            ing_dup = svc.ingest_vendor_export([{"name": "batch1.csv", "text": csv_two_same_name}])
            self.assertEqual(ing_dup["counts"]["imported"], 0)
            self.assertEqual(ing_dup["counts"]["duplicates"], 2)

            # Updating same external session SES-A1 with revised jump height -> revision_conflict (no silent overwrite)
            csv_rev = csv_two_same_name.replace("JUMP_HEIGHT_IMP_MOM,44.0,cm", "JUMP_HEIGHT_IMP_MOM,46.2,cm")
            ing_rev = svc.ingest_vendor_export([{"name": "batch1_rev.csv", "text": csv_rev}])
            self.assertEqual(ing_rev["counts"]["revision_conflicts"], 1)
            self.assertAlmostEqual(
                svc.get_athlete_analysis("fd_style:ORG-01:P-101")["diagnosis"]["derived"]["cmj_h_cm"],
                44.0,
                places=2,
            )

            # Also verify repository sample file parses and validates cleanly
            sample_csv = (ROOT / "sample_data" / "synthetic_vendor_export_fd_style.csv").read_text(encoding="utf-8")
            parsed_sample = vea.parse_export([{"name": "synthetic_vendor_export_fd_style.csv", "text": sample_csv}])
            self.assertEqual(parsed_sample["errors"], [])
            deid = vea.deidentified_records(parsed_sample, salt="local-pilot-salt-2026")
            dumped = json.dumps(deid, ensure_ascii=False)
            self.assertNotIn("示例队员甲", dumped)
            self.assertNotIn("示例队", dumped)

    # ------------------------------------------------------------------
    # P2-13: Local De-Identified Pilot Evaluation & HTTP Endpoints
    # ------------------------------------------------------------------
    def test_p2_13_pilot_evaluation_privacy_unalerted_gate_and_adoption_vs_accuracy(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "pilot.db")
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(svc, mode="local_research"))
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{httpd.server_address[1]}"
            try:
                def post_json(ep: str, obj: dict) -> dict:
                    req = urllib.request.Request(
                        f"{base}{ep}",
                        data=json.dumps(obj).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req) as resp:
                        self.assertEqual(resp.status, 200)
                        return json.loads(resp.read().decode("utf-8"))

                # Create 4 fictional pilot sessions:
                #   S1: TTS=1480 (>1300 -> high review alert), coach accepts P0/P1 rule; true positive
                #   S2: cmj_asym_ecc=12.5% (10-15% -> medium review alert), coach accepts P3 rule; false positive!
                #   S3: clean balanced session (no review alert), missing review timing
                #   S4: clean balanced session (no review alert), coach rejects P1 rule with PII/phone/team in reason!
                s1 = svc.ingest_summary({
                    "athlete_id": "PILOT_A1", "athlete_name": "敏感姓名甲", "jersey": "#11", "team": "机密测试队",
                    "sex": "male", "bw_kg": 78.0, "test_date": "2026-06-01",
                    "cmj_h_cm": 44.0, "cmj_height_method": "impulse", "cmj_ttt_ms": 760.0, "tts_30_ms": 1480.0,
                })["session_id"]
                s2 = svc.ingest_summary({
                    "athlete_id": "PILOT_A2", "athlete_name": "敏感姓名乙", "jersey": "#12", "team": "机密测试队",
                    "sex": "male", "bw_kg": 80.0, "test_date": "2026-06-01",
                    "cmj_h_cm": 45.0, "cmj_height_method": "impulse", "cmj_ttt_ms": 750.0, "cmj_asym_ecc": 12.5,
                })["session_id"]
                s3 = svc.ingest_summary({
                    "athlete_id": "PILOT_A3", "athlete_name": "敏感姓名丙", "jersey": "#13", "team": "机密测试队",
                    "sex": "male", "bw_kg": 76.0, "test_date": "2026-06-02",
                    "sq_1rm": 155.0, "cmj_h_cm": 50.0, "cmj_height_method": "impulse", "cmj_ttt_ms": 700.0,
                    "sj_h_cm": 43.0, "sj_height_method": "impulse", "cmj_asym_ecc": 3.0, "tts_30_ms": 920.0,
                })["session_id"]
                s4 = svc.ingest_summary({
                    "athlete_id": "PILOT_A4", "athlete_name": "敏感姓名丁", "jersey": "#14", "team": "机密测试队",
                    "sex": "male", "bw_kg": 78.0, "test_date": "2026-06-02",
                    "sq_1rm": 150.0, "cmj_h_cm": 44.0, "cmj_height_method": "impulse",
                    "sj_h_cm": 39.0, "sj_height_method": "impulse",
                    # moderate single-leg asymmetry → actionable (overridable) P3 suggestion, no high/medium review alert
                    "sldj_l_h_cm": 22.0, "sldj_l_ct_ms": 220.0, "sldj_r_h_cm": 19.5, "sldj_r_ct_ms": 230.0,
                })["session_id"]

                # Record coach prescription decisions (2 accepted, 1 rejected with PII/phone/team text)
                cards_s2 = svc.get_athlete_analysis("PILOT_A2", session_id=s2)["prescription"]["diff_cards"]
                act_s2 = next(c["rule_id"] for c in cards_s2 if c["actionable"])
                svc.record_prescription_decision({
                    "athlete_id": "PILOT_A2", "session_id": s2, "rule_id": act_s2,
                    "status": "accepted", "reason": "教练直接采纳",
                })
                cards_s4 = svc.get_athlete_analysis("PILOT_A4", session_id=s4)["prescription"]["diff_cards"]
                act_s4 = next(c["rule_id"] for c in cards_s4 if c["actionable"])
                svc.record_prescription_decision({
                    "athlete_id": "PILOT_A4", "session_id": s4, "rule_id": act_s4,
                    "status": "rejected",
                    "reason": "敏感姓名丁（机密测试队 #14 电话 13800138000）明日比赛暂不加练深蹲",
                })

                # Stage 1: Only review alerted sessions (sample_frame='alerted') -> missed MUST be not_estimable!
                # S1: coach_a & coach_b agree True (90s = 1.5 min)
                post_json("/api/v1/pilot/review", {
                    "pilot_id": "PILOT_2026_Q2", "athlete_id": "PILOT_A1", "session_id": s1,
                    "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "alerted",
                    "review_started_at": "2026-06-01T10:00:00+08:00", "review_ended_at": "2026-06-01T10:01:30+08:00",
                    "needs_review": True, "retest_performed": True,
                })
                post_json("/api/v1/pilot/review", {
                    "pilot_id": "PILOT_2026_Q2", "athlete_id": "PILOT_A1", "session_id": s1,
                    "arm": "assisted_workflow", "reviewer_role": "coach_b", "sample_frame": "alerted",
                    "review_started_at": "2026-06-01T10:02:00+08:00", "review_ended_at": "2026-06-01T10:03:30+08:00",
                    "needs_review": True,
                })
                # S2: coach_a True vs coach_b False -> adjudicator resolves False (False Alarm! 60s = 1.0 min)
                post_json("/api/v1/pilot/review", {
                    "pilot_id": "PILOT_2026_Q2", "athlete_id": "PILOT_A2", "session_id": s2,
                    "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "alerted",
                    "review_started_at": "2026-06-01T10:05:00+08:00", "review_ended_at": "2026-06-01T10:06:00+08:00",
                    "needs_review": True,
                })
                post_json("/api/v1/pilot/review", {
                    "pilot_id": "PILOT_2026_Q2", "athlete_id": "PILOT_A2", "session_id": s2,
                    "arm": "assisted_workflow", "reviewer_role": "coach_b", "sample_frame": "alerted",
                    "review_started_at": "2026-06-01T10:06:00+08:00", "review_ended_at": "2026-06-01T10:07:00+08:00",
                    "needs_review": False,
                })
                post_json("/api/v1/pilot/review", {
                    "pilot_id": "PILOT_2026_Q2", "athlete_id": "PILOT_A2", "session_id": s2,
                    "arm": "assisted_workflow", "reviewer_role": "adjudicator", "sample_frame": "alerted",
                    "needs_review": False,
                })
                # S3 & S4 logged in pilot without unalerted independent audit yet (S3 missing timing, S4 timed 30s)
                post_json("/api/v1/pilot/review", {
                    "pilot_id": "PILOT_2026_Q2", "athlete_id": "PILOT_A3", "session_id": s3,
                    "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "alerted",
                    "needs_review": None,
                })
                post_json("/api/v1/pilot/review", {
                    "pilot_id": "PILOT_2026_Q2", "athlete_id": "PILOT_A4", "session_id": s4,
                    "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "alerted",
                    "review_started_at": "2026-06-02T10:00:00+08:00", "review_ended_at": "2026-06-02T10:00:30+08:00",
                    "needs_review": None,
                })

                exp1 = post_json("/api/v1/pilot/export", {"pilot_id": "PILOT_2026_Q2", "salt": "pilot-salt-2026"})
                dumped1 = json.dumps(exp1, ensure_ascii=False)
                for pii in ("敏感姓名", "13800138000", "机密测试队", "#14"):
                    self.assertNotIn(pii, dumped1)
                self.assertTrue(exp1["local_only"])
                self.assertFalse(exp1["uploaded"])

                ov1 = exp1["summary"]["overall"]
                self.assertEqual(ov1["confusion"]["missed_status"], "not_estimable")
                self.assertIsNone(ov1["confusion"]["missed"])
                self.assertEqual(ov1["confusion"]["true_positive"], 1)
                self.assertEqual(ov1["confusion"]["false_positive"], 1)
                self.assertEqual(ov1["missing"]["sessions_missing_timing"], 1)
                # 3 timed athletes total 1.5 + 1.0 + 0.5 = 3.0 min -> 20.0 min per 20 athletes
                self.assertAlmostEqual(ov1["review_time"]["minutes_per_20_athletes"], 20.0, places=2)
                # Adoption rate != judgment accuracy / PPV
                self.assertIsNotNone(ov1["adoption"]["adoption_rate"]["value_pct"])
                self.assertEqual(ov1["correctness_ppv"]["value_pct"], 50.0)
                self.assertIn("judgment_accuracy", ov1)

                # Stage 2: Audit unalerted sessions under spot_check_unalerted / full_sample -> missed becomes estimable!
                for sid_u, aid_u, verdict in ((s3, "PILOT_A3", False), (s4, "PILOT_A4", True)):
                    for role in ("coach_a", "coach_b"):
                        post_json("/api/v1/pilot/review", {
                            "pilot_id": "PILOT_2026_Q2", "athlete_id": aid_u, "session_id": sid_u,
                            "arm": "assisted_workflow", "reviewer_role": role, "sample_frame": "full_sample",
                            "needs_review": verdict,
                        })
                exp2 = post_json("/api/v1/pilot/export", {"pilot_id": "PILOT_2026_Q2", "salt": "pilot-salt-2026"})
                ov2 = exp2["summary"]["overall"]
                self.assertEqual(ov2["confusion"]["missed_status"], "complete")
                self.assertEqual(ov2["confusion"]["missed"], 1)
                # Overall judgment accuracy across 4 audited sessions: (1 TP + 1 TN) / 4 = 50.0%
                self.assertEqual(ov2["judgment_accuracy"]["value_pct"], 50.0)
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()

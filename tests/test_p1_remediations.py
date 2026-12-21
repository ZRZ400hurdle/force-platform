"""
Failing-first regression suite for P1 remediations (Items 06-11) from
ForcePlatform_Agent_整改与回归验收任务书.md.
Uses only synthetic fixtures and temporary SQLite files; never touches data/workbench.db.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from backend.biomechanics_engine import run_full_diagnosis
from backend.database import WorkbenchDB
from backend.group_csv import parse_files
from backend.server import WorkbenchService, make_handler
from backend.waveform_engine import compute_bilateral_mfdxa
from test_group_csv import files as make_register_files
from test_partner_dual_plate_v39 import _synth_cmj, _synth_sj, _to_csv_lines


class TestP1Remediations(unittest.TestCase):
    # ------------------------------------------------------------------
    # P1-06: Formal Empty DB, Explicit Demo Seeds & Consistent Migration
    # ------------------------------------------------------------------
    def test_p1_06_empty_formal_db_explicit_demo_seed_and_backup_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)

            # 1. Formal new DB must default to 0 athletes and 0 matrix candidates
            formal_db = tmp_dir / "formal.db"
            svc_formal = WorkbenchService(formal_db)
            self.assertEqual(len(svc_formal.db.list_athletes()), 0)
            self.assertEqual(len(svc_formal._collect_team_healthy_matrix()), 0)

            # 2. Demo DB explicitly loads 6 fictional athletes without ATH_XIONG / 熊教练
            demo_db = tmp_dir / "demo.db"
            svc_demo = WorkbenchService(demo_db, seed_demo=True)
            demo_athletes = svc_demo.db.list_athletes()
            self.assertEqual(len(demo_athletes), 6)
            self.assertTrue(all(a["id"] != "ATH_XIONG" and "熊教练" not in a["name"] for a in demo_athletes))
            self.assertTrue(all(a.get("data_origin") == "demo" for a in demo_athletes))
            # Formal DB remains untouched and empty
            self.assertEqual(len(WorkbenchService(formal_db).db.list_athletes()), 0)

            # Deleting all demo sessions/athletes and reopening without seed_demo stays empty
            for ath in demo_athletes:
                for sess in svc_demo.db.get_sessions(ath["id"], with_waveforms=False):
                    svc_demo.db.delete_session(ath["id"], sess["id"])
            self.assertEqual(len(WorkbenchService(demo_db, seed_demo=False).db.list_athletes()), 0)

            # 3. Legacy v1 DB migration creates consistent SQLite backup and preserves data
            legacy_path = tmp_dir / "legacy_v1.db"
            conn = sqlite3.connect(str(legacy_path))
            conn.executescript(
                """
                CREATE TABLE athletes (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    jersey TEXT DEFAULT '',
                    team TEXT DEFAULT '测试一队',
                    sport_position TEXT NOT NULL DEFAULT 'basketball_guard',
                    profile_tag TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE test_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete_id TEXT NOT NULL,
                    test_date TEXT NOT NULL,
                    channel TEXT NOT NULL DEFAULT 'A',
                    tier TEXT NOT NULL DEFAULT 'L1',
                    payload_json TEXT NOT NULL,
                    waveform_json TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
                );
                CREATE TABLE override_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete_id TEXT NOT NULL,
                    session_id INTEGER,
                    rule_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE plan_sync_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete_id TEXT NOT NULL,
                    session_id INTEGER,
                    synced_by TEXT DEFAULT '主教练',
                    summary_json TEXT NOT NULL,
                    synced_at TEXT NOT NULL
                );
                """
            )
            orig_payload = {"bw_kg": 76.0, "cmj_h_cm": 44.5, "cmj_ttt_ms": 740.0}
            orig_wf = {"extracted_metrics": {"cmj_h_cm": 44.5}, "series": {"t_ms": [0.0, 10.0]}}
            conn.execute(
                "INSERT INTO athletes (id, name, jersey, team, sport_position, created_at) VALUES (?,?,?,?,?,?)",
                ("LEG_01", "历史队员甲", "#08", "测试一队", "basketball_guard", "2026-01-10T09:00:00"),
            )
            conn.execute(
                "INSERT INTO test_sessions (athlete_id, test_date, channel, tier, payload_json, waveform_json, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (
                    "LEG_01",
                    "2026-01-10",
                    "B",
                    "L1",
                    json.dumps(orig_payload),
                    json.dumps(orig_wf),
                    "2026-01-10T09:05:00",
                ),
            )
            conn.execute(
                "INSERT INTO override_feedback (athlete_id, session_id, rule_id, status, reason, updated_at) "
                "VALUES (?,?,?,?,?,?)",
                ("LEG_01", 1, "P3_ASYM_WARN_COMP", "rejected", "保留原计划", "2026-01-10T09:10:00"),
            )
            conn.commit()
            conn.close()

            migrated_db = WorkbenchDB(legacy_path)
            backups = list(tmp_dir.glob("legacy_v1.db.bak*"))
            self.assertGreaterEqual(len(backups), 1, "Pre-migration consistent SQLite backup must be created")
            self.assertGreaterEqual(migrated_db.get_schema_version(), 2)
            leg_ath = migrated_db.get_athlete("LEG_01")
            self.assertIsNotNone(leg_ath)
            self.assertEqual(leg_ath["data_origin"], "unverified_legacy")
            leg_sessions = migrated_db.get_sessions("LEG_01", with_waveforms=True)
            self.assertEqual(len(leg_sessions), 1)
            self.assertEqual(leg_sessions[0]["payload"], orig_payload)
            self.assertEqual(leg_sessions[0]["waveform"], orig_wf)
            self.assertEqual(leg_sessions[0]["data_origin"], "unverified_legacy")
            self.assertTrue(migrated_db.verify_integrity()["ok"])

            # Build tools must no longer rely on fragile database.py function-name string slicing
            build_src = (ROOT / "tools" / "build_partner.py").read_text(encoding="utf-8")
            self.assertNotIn('text.index("    def _seed_xiong_if_missing(")', build_src)

    # ------------------------------------------------------------------
    # P1-07: Same-Day Multi-Session, Scoped IDs, History & Team Reference
    # ------------------------------------------------------------------
    def test_p1_07_same_day_multisession_scoped_ids_unified_history_and_time_truncated_team_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "team_history.db")

            # Seed 5 same-team production teammates on 2026-03-09 + 2 other-team / other-org athletes
            for idx in range(1, 6):
                res_tm = svc.ingest_summary({
                    "athlete_id": f"TM_{idx}",
                    "athlete_name": f"一队队友{idx}",
                    "sex": "male",
                    "team": "甲队",
                    "source_org": "ORG_ALPHA",
                    "test_date": "2026-03-09",
                    "session_time": "10:00:00",
                    "bw_kg": 78.0 + idx,
                    "cmj_h_cm": 46.0 + idx * 0.5,
                    "cmj_height_method": "impulse",
                    "cmj_ttt_ms": 740.0,
                    "cmj_asym_ecc": 4.0 + idx * 0.4,
                    "sldj_l_h_cm": 24.0,
                    "sldj_l_ct_ms": 205.0,
                    "sldj_r_h_cm": 23.2,
                    "sldj_r_ct_ms": 211.0,
                    "tts_30_ms": 920.0 + idx * 15.0,
                })
                self.assertTrue(res_tm["accepted"])

            # Other team & other org records (must NOT leak into 甲队 + ORG_ALPHA reference!)
            svc.ingest_summary({
                "athlete_id": "OTHER_TEAM",
                "athlete_name": "乙队队员",
                "sex": "male",
                "team": "乙队",
                "source_org": "ORG_ALPHA",
                "test_date": "2026-03-09",
                "bw_kg": 82.0,
                "cmj_h_cm": 55.0,
                "cmj_height_method": "impulse",
                "cmj_ttt_ms": 700.0,
                "cmj_asym_ecc": 12.5,
                "sldj_l_h_cm": 28.0,
                "sldj_l_ct_ms": 190.0,
                "sldj_r_h_cm": 25.0,
                "sldj_r_ct_ms": 225.0,
                "tts_30_ms": 1240.0,
            })
            svc.ingest_summary({
                "athlete_id": "OTHER_ORG",
                "athlete_name": "外机构甲队",
                "sex": "male",
                "team": "甲队",
                "source_org": "ORG_BETA",
                "test_date": "2026-03-09",
                "bw_kg": 82.0,
                "cmj_h_cm": 55.0,
                "cmj_height_method": "impulse",
                "cmj_ttt_ms": 700.0,
                "cmj_asym_ecc": 12.5,
                "sldj_l_h_cm": 28.0,
                "sldj_l_ct_ms": 190.0,
                "sldj_r_h_cm": 25.0,
                "sldj_r_ct_ms": 225.0,
                "tts_30_ms": 1240.0,
            })

            # Target athlete morning session (09:00)
            am_payload = {
                "athlete_id": "TARGET_01",
                "athlete_name": "目标队员",
                "sex": "male",
                "team": "甲队",
                "source_org": "ORG_ALPHA",
                "external_session_id": "SESS_20260310_AM",
                "test_date": "2026-03-10",
                "session_time": "09:00:00",
                "bw_kg": 80.0,
                "sq_1rm": 152.0,
                "cmj_h_cm": 45.0,
                "cmj_height_method": "impulse",
                "cmj_ttt_ms": 755.0,
                "cmj_asym_ecc": 5.5,
                "sldj_l_h_cm": 24.0,
                "sldj_l_ct_ms": 208.0,
                "sldj_r_h_cm": 23.0,
                "sldj_r_ct_ms": 214.0,
                "tts_30_ms": 960.0,
            }
            am_res = svc.ingest_summary(am_payload, deduplicate=True)
            self.assertTrue(am_res["accepted"])
            sid_am = am_res["session_id"]

            am_view_1 = svc.get_athlete_analysis("TARGET_01", session_id=sid_am)
            ref_meta_1 = am_view_1["reference_meta"]
            self.assertEqual(ref_meta_1["reference_count"], 5)
            self.assertNotIn("TARGET_01", ref_meta_1["reference_athlete_ids"])
            self.assertNotIn("OTHER_TEAM", ref_meta_1["reference_athlete_ids"])
            self.assertNotIn("OTHER_ORG", ref_meta_1["reference_athlete_ids"])

            # Target athlete evening session on SAME DATE (19:00, different method ft + updated squat 160 kg)
            pm_payload = {
                **am_payload,
                "external_session_id": "SESS_20260310_PM",
                "session_time": "19:00:00",
                "sq_1rm": 160.0,
                "cmj_h_cm": 47.5,
                "cmj_height_method": "ft",
            }
            pm_res = svc.ingest_summary(pm_payload, deduplicate=True)
            self.assertTrue(pm_res["accepted"])
            sid_pm = pm_res["session_id"]
            self.assertNotEqual(sid_am, sid_pm)

            # Add future teammate sessions (2026-03-18) that shift values noticeably
            for idx in range(1, 6):
                svc.ingest_summary({
                    "athlete_id": f"TM_{idx}",
                    "athlete_name": f"一队队友{idx}",
                    "sex": "male",
                    "team": "甲队",
                    "source_org": "ORG_ALPHA",
                    "test_date": "2026-03-18",
                    "session_time": "10:00:00",
                    "bw_kg": 78.0 + idx,
                    "cmj_h_cm": 50.0,
                    "cmj_height_method": "impulse",
                    "cmj_ttt_ms": 710.0,
                    "cmj_asym_ecc": 11.8,
                    "sldj_l_h_cm": 24.0,
                    "sldj_l_ct_ms": 200.0,
                    "sldj_r_h_cm": 21.5,
                    "sldj_r_ct_ms": 235.0,
                    "tts_30_ms": 1220.0,
                })

            # Re-reading morning session must keep identical reference baseline and diagnosis
            am_view_2 = svc.get_athlete_analysis("TARGET_01", session_id=sid_am)
            self.assertEqual(am_view_2["reference_meta"]["compared_session_ids"], ref_meta_1["compared_session_ids"])
            self.assertEqual(
                am_view_2["diagnosis"]["gates"]["safety_mahalanobis"]["healthy_mu"],
                am_view_1["diagnosis"]["gates"]["safety_mahalanobis"]["healthy_mu"],
            )
            self.assertEqual(
                am_view_2["diagnosis"]["gates"]["safety_mahalanobis"]["d_m2"],
                am_view_1["diagnosis"]["gates"]["safety_mahalanobis"]["d_m2"],
            )

            # Re-importing morning session must be idempotent and MUST NOT drop evening session
            am_reimport = svc.ingest_summary(am_payload, deduplicate=True)
            self.assertTrue(am_reimport["accepted"])
            self.assertTrue(am_reimport.get("deduplicated"))
            self.assertEqual(len(svc.db.get_sessions("TARGET_01", with_waveforms=False)), 2)

            # Importing same external_session_id with modified content must flag conflict instead of overwriting
            conflict_res = svc.ingest_summary({**am_payload, "cmj_h_cm": 51.2}, deduplicate=True)
            self.assertFalse(conflict_res["accepted"])
            self.assertTrue(conflict_res.get("conflict"))

            # Per-metric history: evening session has ft CMJ vs morning impulse CMJ -> squat strength is STILL compared!
            pm_view = svc.get_athlete_analysis("TARGET_01", session_id=sid_pm)
            prog_metrics = {m["key"]: m for m in pm_view["progress_report"]["series"]}
            self.assertEqual(prog_metrics["sq_rel"]["point_count"], 2, "Barbell strength must not be dropped on CMJ method change")
            self.assertEqual(prog_metrics["cmj_h_cm"]["point_count"], 1, "CMJ height must require matching height method")

            # Snapshot view vs recalculation view
            snap_view = svc.get_athlete_analysis("TARGET_01", session_id=sid_am, view_mode="snapshot")
            self.assertTrue(snap_view["snapshot_meta"]["has_snapshot"])
            self.assertEqual(snap_view["snapshot_meta"]["mode"], "snapshot")

    # ------------------------------------------------------------------
    # P1-08: Verifiable Rule Registry & Equal-Ratio / Different-Ability
    # ------------------------------------------------------------------
    def test_p1_08_verifiable_rule_registry_provenance_and_equal_ratio_different_ability(self):
        from backend import rule_registry
        from backend.cross_inference import diagnose as quick_diagnose
        from backend.demo_curves import jump

        rules = rule_registry.list_rules()
        self.assertGreaterEqual(len(rules), 12)
        required_keys = {
            "metric_id", "formula", "unit", "protocol", "population",
            "direction", "bounds_inclusive", "purpose", "source_category",
            "citation_or_locator", "evidence_status", "version",
        }
        for rule in rules:
            self.assertTrue(required_keys.issubset(rule.keys()), f"Missing keys in {rule.get('metric_id')}")
            if rule["source_category"] == "project_assumption":
                self.assertIn("项目参考线，待校准", rule["evidence_status_label"])

        # Compare identical EUR=1.20 from strong (48/40) vs low (24/20) absolute jumps
        strong = run_full_diagnosis({
            "sex": "male", "bw_kg": 75.0,
            "cmj_h_cm": 48.0, "cmj_height_method": "impulse", "cmj_ttt_ms": 720.0,
            "sj_h_cm": 40.0, "sj_height_method": "impulse",
        })
        low = run_full_diagnosis({
            "sex": "male", "bw_kg": 75.0,
            "cmj_h_cm": 24.0, "cmj_height_method": "impulse", "cmj_ttt_ms": 720.0,
            "sj_h_cm": 20.0, "sj_height_method": "impulse",
        })
        self.assertAlmostEqual(strong["derived"]["eur"], 1.20, places=3)
        self.assertAlmostEqual(low["derived"]["eur"], 1.20, places=3)
        eur_strong = next(r for r in strong["ratios"] if r["key"] == "eur")
        eur_low = next(r for r in low["ratios"] if r["key"] == "eur")
        self.assertEqual(eur_strong["components"]["numerator_value"], 48.0)
        self.assertEqual(eur_strong["components"]["denominator_value"], 40.0)
        self.assertEqual(eur_low["components"]["numerator_value"], 24.0)
        self.assertEqual(eur_low["components"]["denominator_value"], 20.0)
        cmj_grade_strong = next(x["grade"] for x in strong["standards"]["tier_benchmarks"] if x["key"] == "cmj_h_cm")
        cmj_grade_low = next(x["grade"] for x in low["standards"]["tier_benchmarks"] if x["key"] == "cmj_h_cm")
        self.assertNotEqual(cmj_grade_strong, cmj_grade_low)
        self.assertIn("rule_snapshot", strong)

    # ------------------------------------------------------------------
    # P1-09: Separate Exploratory Statistical Models from Production Holds
    # ------------------------------------------------------------------
    def test_p1_09_statistical_research_separated_from_production_decisions(self):
        # 1. Zero history -> Bayesian status MUST be INSUFFICIENT with None probability (never NORMAL / 0.0%)
        d_no_hist = run_full_diagnosis({
            "sex": "male", "bw_kg": 78.0, "cmj_h_cm": 46.0, "cmj_height_method": "impulse", "cmj_ttt_ms": 760.0,
        })
        gb0 = d_no_hist["gates"]["bayesian_fatigue"]
        self.assertEqual(gb0["status"], "INSUFFICIENT")
        self.assertIsNone(gb0["posterior_prob_pct"])
        self.assertEqual(gb0["volume_coeff"], 1.0)

        # 2. Hidden Mahalanobis-only case (ATH_E values: all single metrics below redline, D_M^2 > 13.28)
        ath_e_payload = {
            "sex": "male", "bw_kg": 91.0, "sq_1rm": 174, "dl_1rm": 215, "pc_1rm": 112,
            "imtp_pf_bw": 5.02, "imtp_250_pct": 81, "imtp_rfd": 12600,
            "cmj_pf_bw": 3.48, "cmj_h_cm": 47.5, "cmj_height_method": "ft", "cmj_ttt_ms": 795,
            "cmj_asym_con": 3.4, "cmj_asym_ecc": 13.8,
            "sj_h_cm": 42.0, "sj_height_method": "ft", "dj30_rsi_ft": 2.28, "dj30_ct_ms": 190,
            "dj45_rsi_ft": 2.18, "dj45_ct_ms": 210,
            "sldj_l_h_cm": 23.2, "sldj_l_ct_ms": 214, "sldj_r_h_cm": 20.6, "sldj_r_ct_ms": 260,
            "sl_asym_override": 14.1, "sdi_10_pct": 14.8, "tts_30_ms": 1265, "land_pf_bw": 4.25, "tts_asym": 14.2,
        }
        diag_prod = run_full_diagnosis(ath_e_payload)
        ga_prod = diag_prod["gates"]["safety_mahalanobis"]
        self.assertGreater(ga_prod["d_m2"], 13.28)
        self.assertIsNotNone(ga_prod.get("d_m2_two_sided"))
        self.assertTrue(ga_prod["mahalanobis_only_hidden"])
        self.assertIsNone(ga_prod["p_value"], "Uncalibrated truncated one-sided statistic must not emit chi2 p-value in production")
        self.assertFalse(ga_prod["veto"], "Uncalibrated joint score alone must prompt review, not force production stop-training veto")
        self.assertTrue(ga_prod["warning"])

        # Explicit legacy research mode preserves exact historical behavior for experiment comparison
        diag_legacy = run_full_diagnosis(ath_e_payload, operating_mode="research_legacy")
        self.assertTrue(diag_legacy["gates"]["safety_mahalanobis"]["veto"])
        self.assertIsNotNone(diag_legacy["gates"]["safety_mahalanobis"]["p_value"])

        # Single-metric configured safety rule (TTS > 1300 ms) STILL triggers production veto!
        diag_single_veto = run_full_diagnosis({**ath_e_payload, "tts_30_ms": 1420})
        self.assertTrue(diag_single_veto["gates"]["safety_mahalanobis"]["veto"])

        # 3. Banister ODE: assumed daily loads do not issue formal race-day recommendation; same-day retest has 0-day gap
        same_day_hist = [
            {"test_date": "2026-02-20", "cmj_height_method": "impulse", "rsi_mod": 0.56},
            {"test_date": "2026-03-01", "cmj_height_method": "impulse", "rsi_mod": 0.58},
            {"test_date": "2026-03-01", "cmj_height_method": "impulse", "rsi_mod": 0.59},
        ]
        diag_ode = run_full_diagnosis(
            {"sex": "male", "bw_kg": 80.0, "test_date": "2026-03-05", "cmj_h_cm": 48.0, "cmj_height_method": "impulse", "cmj_ttt_ms": 780.0},
            history_sessions=same_day_hist,
        )
        ode = diag_ode["ode_tapering"]
        self.assertFalse(ode["has_measured_daily_loads"])
        self.assertFalse(ode["formal_recommendation_eligible"])
        self.assertIsNone(ode["recommended_race_day"])
        obs_pts = ode["series"]["observed_points"]
        self.assertEqual(obs_pts[1]["rel_day"], obs_pts[2]["rel_day"], "Same-day retest must not invent a 7-day gap")

        # 4. MBDI: identical signal shifted by 6 ms without verified hardware clock sync -> "时间差来源待核对"
        raw = (ROOT / "sample_data" / "raw_waveform_1000hz_demo.csv").read_text(encoding="utf-8-sig")
        left = np.loadtxt(raw.splitlines(), delimiter=",", skiprows=1)[:, 1]
        mf_unverified = compute_bilateral_mfdxa(left[613:1405], left[613 - 6 : 1405 - 6], 1000)
        self.assertFalse(mf_unverified["clock_sync_verified"])
        self.assertIn("时间差来源待核对", mf_unverified["summary"])
        self.assertNotIn("神经肌肉", mf_unverified["summary"])

    # ------------------------------------------------------------------
    # P1-10: Mode Separation (Local Research vs Public Demo vs Readonly)
    # ------------------------------------------------------------------
    def test_p1_10_runtime_modes_security_guard_and_public_demo_isolation(self):
        from backend.server import validate_server_security_config

        with self.assertRaises(RuntimeError):
            validate_server_security_config(
                host="0.0.0.0",
                mode="local_research",
                origin="*",
                access_token="",
            )
        # Local loopback research remains frictionless for desktop users
        validate_server_security_config(host="127.0.0.1", mode="local_research", origin="", access_token="")

        dockerfile_txt = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertNotIn("FP_RESEARCH=1", dockerfile_txt)
        readme_txt = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("默认体验额度 20 次", readme_txt)

        # Public demo HTTP surface blocks archive/mutation endpoints while serving stateless demo calculations
        with tempfile.TemporaryDirectory() as tmp:
            svc_ro = WorkbenchService(Path(tmp) / "ro.db", seed_demo=True)
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(svc_ro, mode="production_readonly"))
            port = httpd.server_address[1]
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base}/api/v1/squad") as resp:
                    self.assertEqual(resp.status, 200)
                req_mut = urllib.request.Request(
                    f"{base}/api/v1/athletes",
                    data=json.dumps({"id": "NEW_1", "name": "写操作被拒"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req_mut)
                self.assertEqual(ctx.exception.code, 403)
                ctx.exception.close()
            finally:
                httpd.shutdown()
                httpd.server_close()

    # ------------------------------------------------------------------
    # P1-11: On-Site Coach Review Checklist & Non-Destructive Resolution
    # ------------------------------------------------------------------
    def test_p1_11_onsite_coach_review_checklist_and_nondestructive_resolution_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "checklist.db")
            t_cmj, l_cmj, r_cmj = _synth_cmj(h_cm=44.0)
            t_sj, l_sj, r_sj = _synth_sj(h_cm=38.0, dip_n=95.0)
            samples = [
                ("P", "测试员", "2026-01-01", "09:10:01", "CMJ", 1, "", "akimbo", "", 78, 1, t_cmj, l_cmj, t_cmj, r_cmj),
                ("P", "测试员", "2026-01-01", "09:12:01", "SJ", 1, "", "akimbo", "", 78, 1, t_sj, l_sj, t_sj, r_sj),
            ]
            batch = make_register_files([
                "CMJ,1,,已采用,跳高 (cm),44,44,,",
                "SJ,1,,已采用,冲量法 (cm),38,38,,",
            ])
            batch.append({"name": "waves.csv", "text": _to_csv_lines(samples)})
            ing = svc.ingest_group(batch)
            self.assertEqual(ing["imported"], 1)

            squad = svc.get_squad_overview()
            self.assertIn("review_checklist", squad)
            items = [it for it in squad["review_checklist"]["items"] if it["target"]["athlete_id"] == "P"]
            self.assertGreaterEqual(len(items), 1)
            first = items[0]
            for col in ("target", "why_review", "evidence", "action_now", "resolution"):
                self.assertIn(col, first)

            p_row = next(r for r in squad["roster"] if r["athlete"]["id"] == "P")
            sid = p_row["session_id"]
            before_analysis = svc.get_athlete_analysis("P", session_id=sid)
            orig_sj_score = before_analysis["diagnosis"]["derived"]["sj_h_cm"]

            resolved = svc.resolve_review_item({
                "athlete_id": "P",
                "session_id": sid,
                "item_key": first["item_key"],
                "reviewer": "现场体能教练",
                "action_taken": "核对波形确认预下沉，安排蹲稳停顿2秒补测",
                "reason": "起跳前出现明显反向借力",
                "retested": True,
                "linked_trial_index": 2,
            })
            self.assertEqual(resolved["resolution"]["reviewer"], "现场体能教练")

            after_analysis = svc.get_athlete_analysis("P", session_id=sid)
            self.assertEqual(after_analysis["diagnosis"]["derived"]["sj_h_cm"], orig_sj_score, "Original score must not be silently overwritten")
            resolved_items = [
                it for it in svc.get_squad_overview()["review_checklist"]["items"]
                if it["item_key"] == first["item_key"]
            ]
            self.assertEqual(resolved_items[0]["resolution"]["status"], "resolved")

            # Cross-athlete session_id mismatch must be rejected
            svc.ingest_summary({"athlete_id": "OTHER_P", "athlete_name": "另一队员", "bw_kg": 75.0, "cmj_h_cm": 42.0})
            with self.assertRaises(ValueError):
                svc.resolve_review_item({
                    "athlete_id": "OTHER_P",
                    "session_id": sid,
                    "item_key": first["item_key"],
                    "action_taken": "越权测试",
                })

    # ------------------------------------------------------------------
    # P1 Extended Matrix: Boundaries, File-Order, Modes & Export Guards
    # ------------------------------------------------------------------
    def test_p1_extended_boundaries_file_order_modes_and_export_null_guards(self):
        from backend import rule_registry
        from backend.report_exporter import generate_latex_report, generate_printable_html_report

        # 1. Automated interior / exact-boundary / exterior / None rule boundary sweep
        boundary_cases = [
            ("cmj_h_cm", "male", [(None, "unmeasured"), (37.9, "below_regular"), (38.0, "regular"), (48.9, "regular"), (49.0, "elite"), (52.0, "elite")]),
            ("cmj_h_cm", "unknown", [(45.0, "ungraded_missing_sex")]),
            ("imtp_rel", "male", [(None, "unmeasured"), (3.79, "below_regular"), (3.80, "regular"), (4.79, "regular"), (4.80, "elite"), (5.10, "elite")]),
            ("eur", "male", [(None, "unmeasured"), (1.07, "below_window"), (1.08, "balanced_window"), (1.12, "ideal_window"), (1.25, "ideal_window"), (1.30, "balanced_window"), (1.31, "above_window")]),
            ("tts_30_ms", "male", [(None, "unmeasured"), (880.0, "elite"), (1150.0, "regular"), (1300.0, "above_regular"), (1301.0, "safety_hold")]),
            ("cmj_asym_ecc_review", "male", [(None, "unmeasured"), (9.9, "pass"), (10.0, "review"), (15.0, "review"), (15.1, "safety_hold")]),
        ]
        for metric_id, sex_val, checks in boundary_cases:
            for val, expected in checks:
                got = rule_registry.evaluate_rule_value(metric_id, val, sex=sex_val)
                self.assertEqual(got["status"], expected, f"{metric_id} ({sex_val}) at {val} expected {expected}, got {got}")

        # 2. File-order independence + same-day >=180 min timestamp cluster split
        t1, l1, r1 = _synth_cmj(h_cm=43.0)
        t2, l2, r2 = _synth_cmj(h_cm=46.0)
        am_csv = _to_csv_lines([("ORD_1", "顺序队员", "2026-04-02", "08:30:00", "CMJ", 1, "", "akimbo", "", 78, 1, t1, l1, t1, r1)])
        pm_csv = _to_csv_lines([("ORD_1", "顺序队员", "2026-04-02", "15:45:00", "CMJ", 1, "", "akimbo", "", 78, 1, t2, l2, t2, r2)])
        f_a = {"name": "a_morning.csv", "text": am_csv}
        f_b = {"name": "z_afternoon.csv", "text": pm_csv}
        parsed_ab = parse_files([f_a, f_b])["athlete_sessions"]
        parsed_ba = parse_files([f_b, f_a])["athlete_sessions"]
        self.assertEqual(len(parsed_ab), 2, "Morning (08:30) and afternoon (15:45) without external ID must not collapse into 1 session")
        self.assertEqual(len(parsed_ba), 2)
        self.assertEqual(
            [s["workbench_payload"]["cmj_h_cm"] for s in parsed_ab],
            [s["workbench_payload"]["cmj_h_cm"] for s in parsed_ba],
            "Session extraction must be invariant to input file ordering",
        )
        self.assertTrue(any(s["workbench_payload"].get("same_day_ambiguous_sessions") for s in parsed_ab))

        # 3. Mahalanobis partial/all-missing combinations + HTML/LaTeX export null-guards
        for partial_inp in (
            {"sex": "male", "bw_kg": 78.0},  # all 4 missing
            {"sex": "male", "bw_kg": 78.0, "tts_30_ms": 980.0},  # only 1 of 4 present
        ):
            d_part = run_full_diagnosis(partial_inp)
            self.assertFalse(d_part["gates"]["safety_mahalanobis"]["complete"])
            self.assertIsNone(d_part["gates"]["safety_mahalanobis"]["p_value"])
            self.assertIsNone(d_part["gates"]["bayesian_fatigue"]["posterior_prob_pct"])
            from backend.prescription_engine import generate_prescription_diff
            presc_part = generate_prescription_diff(d_part)
            ath_stub = {"id": "STUB", "name": "空值校验员", "jersey": "#01", "team": "测试队"}
            html_out = generate_printable_html_report(ath_stub, d_part, presc_part)
            tex_out = generate_latex_report(ath_stub, d_part, presc_part)
            for out_txt in (html_out, tex_out):
                self.assertNotIn("None%", out_txt)
                self.assertNotIn("null%", out_txt)
                self.assertNotIn("p=None", out_txt)
                self.assertNotIn("P(真疲劳)", out_txt)

        # 4. MBDI engineering sensitivity under noise, plate swap, and clock drift (unverified sync never claims pathology)
        raw = (ROOT / "sample_data" / "raw_waveform_1000hz_demo.csv").read_text(encoding="utf-8-sig")
        sig = np.loadtxt(raw.splitlines(), delimiter=",", skiprows=1)[613:1405, 1]
        rng = np.random.default_rng(42)
        noisy = sig + rng.normal(0.0, 2.5, size=sig.shape)
        t_idx = np.arange(sig.size, dtype=float)
        drifted = np.interp(t_idx * 1.003, t_idx, sig)
        for l_arr, r_arr in ((sig, noisy), (r_arr := noisy, sig), (sig, drifted)):
            mf_case = compute_bilateral_mfdxa(l_arr, r_arr, 1000)
            self.assertTrue(mf_case["available"])
            self.assertFalse(mf_case["clock_sync_verified"])
            self.assertNotIn("神经肌肉", mf_case["summary"])

        # 5. Public demo isolation & Bearer token enforcement
        with tempfile.TemporaryDirectory() as tmp:
            svc_tok = WorkbenchService(Path(tmp) / "tok.db", seed_demo=True)
            httpd_pub = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(svc_tok, mode="public_demo"))
            t_pub = threading.Thread(target=httpd_pub.serve_forever, daemon=True)
            t_pub.start()
            base_pub = f"http://127.0.0.1:{httpd_pub.server_address[1]}"
            try:
                with urllib.request.urlopen(f"{base_pub}/api/v1/health") as r_h:
                    self.assertEqual(r_h.status, 200)
                for blocked_ep in ("/api/v1/squad", "/api/v1/audit/overrides"):
                    with self.assertRaises(urllib.error.HTTPError) as ctx_pub:
                        urllib.request.urlopen(f"{base_pub}{blocked_ep}")
                    self.assertEqual(ctx_pub.exception.code, 404)
                    ctx_pub.exception.close()
            finally:
                httpd_pub.shutdown()
                httpd_pub.server_close()

            secret = "fp-test-token-2026-secure-key"
            httpd_auth = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_handler(svc_tok, mode="production_readonly", access_token=secret),
            )
            t_auth = threading.Thread(target=httpd_auth.serve_forever, daemon=True)
            t_auth.start()
            base_auth = f"http://127.0.0.1:{httpd_auth.server_address[1]}"
            try:
                with self.assertRaises(urllib.error.HTTPError) as ctx_401:
                    urllib.request.urlopen(f"{base_auth}/api/v1/squad")
                self.assertEqual(ctx_401.exception.code, 401)
                ctx_401.exception.close()

                req_ok = urllib.request.Request(
                    f"{base_auth}/api/v1/squad",
                    headers={"Authorization": f"Bearer {secret}"},
                )
                with urllib.request.urlopen(req_ok) as r_ok:
                    self.assertEqual(r_ok.status, 200)
            finally:
                httpd_auth.shutdown()
                httpd_auth.server_close()


if __name__ == "__main__":
    unittest.main()

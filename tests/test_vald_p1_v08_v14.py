"""
VALD Partnership Readiness Audit — P1 Remediation Regression Suite (V08–V14).

All tests use synthetic fixtures and temporary SQLite databases only.
Covers:
  - V08: Benchmark provenance, 5-layer stratification, uncalibrated non-driver guard
  - V09: Within-session vs cross-day retest error (TE/SEM, MDC95, CV%, log-ratio, ICC),
         "变化待复核" when n < 3 or SEM uncalibrated, exploratory model governance
  - V11: Coach review checklist 3-category action + separated causes, prescription revoke,
         independent completed training load event, RTP clinical clearance boundary
  - V12: Synthetic multi-rep trial selection modes, cross-trial ratio mismatch guard,
         raw header & row audit trail, preflight == formal import parity
  - V13: Pilot cohort enrollment denominator, Wilson/Kappa 95% CIs, per-round timing,
         spot-check conditional miss rate vs full sensitivity, mixed-arm warnings
  - V14: Role & tenant-scoped auth (401/403), non-PII security audit log, retention purge,
         backup/restore roundtrip, public_demo strict isolation
"""

from __future__ import annotations

import json
import math
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.backend import (
    biomechanics_engine,
    coach_radar,
    pilot_eval,
    progress_report,
    reliability_stats,
    report_exporter,
    review_checklist,
    rule_registry,
    standards,
    vendor_export_adapter,
    waveform_engine,
)
from app.backend.database import WorkbenchDB
from app.backend.server import Gateway, WorkbenchService, make_handler


def _http_json(url: str, *, method: str = "GET", body: dict | None = None, token: str | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            ctype = resp.headers.get("Content-Type", "")
            if "application/json" in ctype:
                return resp.status, json.loads(raw)
            return resp.status, {"raw_text": raw}
    except HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", errors="replace")
            code = exc.code
        finally:
            exc.close()
        try:
            return code, json.loads(raw)
        except Exception:
            return code, {"raw_text": raw}


class TestValdP1V08V14(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "p1_test.db"
        self.svc = WorkbenchService(db_path=self.db_path, seed_demo=False)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------
    # V08: Benchmark provenance, 5-layer stratification & calibration gate
    # ------------------------------------------------------------------
    def test_v08_rule_provenance_five_layers_and_uncalibrated_non_driver(self) -> None:
        reg = rule_registry.build_rule_snapshot(sex="male", operating_mode="production")
        self.assertGreaterEqual(len(reg["rules"]), 15)
        self.assertEqual(
            set(reg["reference_layers"].keys()),
            {"personal_baseline", "team_percentile", "published_adapted_norm", "coach_target", "demo_only"},
        )
        required_prov = {
            "quantitative_source", "sample_n", "age_scope", "sex_scope", "sport_level",
            "protocol", "device_scope", "estimated_date", "direction", "version",
            "applicable_scope", "approver", "calibrated",
        }
        for rule in reg["rules"]:
            self.assertIn(rule["reference_layer"], reg["reference_layers"])
            prov = rule.get("provenance")
            self.assertIsInstance(prov, dict, f"Missing provenance on {rule['metric_id']}")
            self.assertTrue(required_prov.issubset(prov.keys()), f"Incomplete provenance on {rule['metric_id']}")
            if not prov["calibrated"]:
                self.assertFalse(rule["drives_mandatory_load_change"], f"Uncalibrated {rule['metric_id']} must not force load change")
                self.assertFalse(rule["drives_health_label"], f"Uncalibrated {rule['metric_id']} must not drive health label")

        # Unknown sex must leave sex-dependent tier benchmarks ungraded with explicit limitation
        diag_unk = biomechanics_engine.run_full_diagnosis({
            "athlete_id": "SYN_V08_U",
            "athlete_name": "合成队员V08",
            "test_date": "2026-12-01",
            "bw_kg": 72.0,
            "cmj_h_cm": 41.0,
            "cmj_protocol": "akimbo",
            "cmj_height_method": "impulse",
            "sj_h_cm": 36.0,
            "sj_height_method": "impulse",
        })
        tb = {r["key"]: r for r in diag_unk["standards"]["tier_benchmarks"]}
        self.assertEqual(tb["cmj_h_cm"]["grade"], "ungraded_missing_sex")
        self.assertIn("reference_layer", tb["cmj_h_cm"])
        self.assertIn("reference_layer_label", tb["cmj_h_cm"])
        self.assertFalse(tb["cmj_h_cm"]["drives_mandatory_load_change"])
        self.assertFalse(tb["cmj_h_cm"]["drives_health_label"])
        self.assertTrue(tb["cmj_h_cm"]["limitations"])

    # ------------------------------------------------------------------
    # V09: Personal change uncertainty, TE/SEM/MDC95 & model governance
    # ------------------------------------------------------------------
    def test_v09_within_vs_cross_day_reliability_and_model_governance(self) -> None:
        within = reliability_stats.summarize_within_session_trials([40.0, 41.0, 40.5])
        self.assertEqual(within["status"], "measured")
        self.assertEqual(within["n_trials"], 3)
        self.assertAlmostEqual(within["mean"], 40.5, places=3)
        self.assertGreater(within["sd"], 0.0)

        # Insufficient pairs -> unavailable
        retest_small = reliability_stats.compute_cross_day_retest_error([(40.0, 40.5), (42.0, 41.8)])
        self.assertFalse(retest_small["available"])
        self.assertIsNone(retest_small["mdc95"])

        # Synthetic 6-pair same-protocol cross-day retest error
        pairs = [(40.0, 40.8), (44.0, 43.2), (38.5, 39.1), (46.0, 45.4), (41.2, 41.9), (39.0, 38.6)]
        retest = reliability_stats.compute_cross_day_retest_error(pairs)
        self.assertTrue(retest["available"])
        self.assertGreater(retest["te_sem"], 0.0)
        expected_mdc95 = 1.96 * math.sqrt(2.0) * retest["te_sem"]
        self.assertAlmostEqual(retest["mdc95"], expected_mdc95, places=2)
        self.assertIsNotNone(retest["cv_pct"])
        self.assertIsNotNone(retest["log_te_pct"])
        self.assertEqual(len(retest["bias_ci_95"]), 2)
        self.assertIsNotNone(retest["icc_2_1_approx"])

        # Uncalibrated SEM or n < 3 MUST return "变化待复核"
        unc_small = reliability_stats.evaluate_personal_change_with_uncertainty(
            current_value=42.0, reference_value=40.0, comparable_values=[40.0, 42.0],
            known_retest_sem=retest["te_sem"], sem_source="empirical_retest_pairs",
        )
        self.assertEqual(unc_small["change_status"], "pending_review")
        self.assertEqual(unc_small["change_label"], "变化待复核")

        unc_uncal = reliability_stats.evaluate_personal_change_with_uncertainty(
            current_value=45.0, reference_value=40.0, comparable_values=[39.0, 40.0, 41.0, 45.0],
            known_retest_sem=None, sem_source="unknown_pending_retest_study",
        )
        self.assertEqual(unc_uncal["change_status"], "pending_review")
        self.assertEqual(unc_uncal["change_label"], "变化待复核")

        # Calibrated SEM + n >= 3 classifies exceeds_mdc95 vs within_retest_error_band
        unc_big = reliability_stats.evaluate_personal_change_with_uncertainty(
            current_value=44.0, reference_value=40.0, comparable_values=[39.8, 40.1, 40.0, 44.0],
            known_retest_sem=retest["te_sem"], sem_source="empirical_retest_pairs",
        )
        self.assertEqual(unc_big["change_status"], "exceeds_mdc95")

        unc_noise = reliability_stats.evaluate_personal_change_with_uncertainty(
            current_value=40.3, reference_value=40.0, comparable_values=[39.8, 40.1, 40.0, 40.3],
            known_retest_sem=retest["te_sem"], sem_source="empirical_retest_pairs",
        )
        self.assertEqual(unc_noise["change_status"], "within_retest_error_band")

        # Progress report embeds uncertainty block; exploratory models carry governance metadata
        for dt, h in (("2026-11-01", 40.0), ("2026-11-15", 41.5), ("2026-12-01", 43.0)):
            self.svc.ingest_summary({
                "athlete_id": "SYN_V09", "athlete_name": "合成队员V09", "sex": "male",
                "test_date": dt, "bw_kg": 75.0, "cmj_h_cm": h,
                "cmj_protocol": "akimbo", "cmj_height_method": "impulse",
                "cmj_ttt_ms": 760.0,
            })
        prog = self.svc.get_athlete_progress("SYN_V09")
        cmj_series = next(s for s in prog["series"] if s["key"] == "cmj_h_cm")
        self.assertIn("uncertainty", cmj_series)
        self.assertEqual(cmj_series["uncertainty"]["change_label"], "变化待复核")

        analysis = self.svc.get_athlete_analysis("SYN_V09")
        diag = analysis["diagnosis"]
        for model_block in (
            diag["gates"]["safety_mahalanobis"],
            diag["gates"]["bayesian_fatigue"],
            diag["ode_tapering"],
        ):
            gov = model_block.get("model_governance")
            self.assertIsInstance(gov, dict)
            for claim in reliability_stats.PROHIBITED_UNVALIDATED_CLAIMS:
                self.assertIn(claim, gov["prohibited_claims"])

        # MF-DXA governance
        wf = waveform_engine.generate_synthetic_cmj_waveform(
            bw_kg=75.0, cmj_h_cm=42.0, cmj_pf_bw=2.6, cmj_ttt_ms=760.0, seed=42,
        )
        mf = waveform_engine.compute_bilateral_mfdxa(wf["fz_l"], wf["fz_r"], fs=1000.0)
        self.assertIn("model_governance", mf)
        self.assertIn("no_injury_prediction", mf["model_governance"]["prohibited_claims"])

    # ------------------------------------------------------------------
    # V11: Review checklist categories, prescription revoke, completed load & RTP boundary
    # ------------------------------------------------------------------
    def test_v11_review_categories_revoke_completed_load_and_rtp_boundary(self) -> None:
        res = self.svc.ingest_summary({
            "athlete_id": "SYN_V11",
            "athlete_name": "合成队员V11",
            "sex": "male",
            "sport_position": "basketball_guard",
            "test_date": "2026-12-05",
            "bw_kg": 80.0,
            "sq_1rm": 110.0,
            "dl_1rm": 120.0,
            "cmj_h_cm": 39.0,
            "cmj_protocol": "akimbo",
            "cmj_height_method": "impulse",
            "cmj_ttt_ms": 820.0,
            "cmj_asym_ecc_pct": 8.5,
            "sj_h_cm": 34.0,
            "sj_height_method": "ft",  # method mismatch triggers review checklist item
            "tts_30_ms": 1050.0,
        })
        self.assertTrue(res["accepted"])
        sid = res["session_id"]
        analysis = self.svc.get_athlete_analysis("SYN_V11", session_id=sid)

        # 1. Review checklist 3-category action + separated hardware/QC vs training causes
        checklist = analysis["review_checklist"]
        self.assertGreaterEqual(len(checklist), 1)
        for item in checklist:
            self.assertEqual(item["review_required_status"], "需要复核")
            self.assertIn(item["action_category"], {"confirm_data", "retest_trial", "observe_change"})
            self.assertIn("hardware_or_qc", item["separated_explanations"])
            self.assertIn("possible_training", item["separated_explanations"])

        # 2. Prescription accept -> revoke reverts active status to pending while preserving audit history
        presc = analysis["prescription"]
        self.assertIn("rtp_boundary_notice", presc["governance"])
        self.assertIn("临床复出", presc["governance"]["rtp_boundary_notice"])
        self.assertIn("rtp_boundary", analysis["risk_radar"])

        actionable = [c for c in presc["diff_cards"] if c.get("card_kind") == "actionable"]
        self.assertGreaterEqual(len(actionable), 1)
        rule_id = actionable[0]["rule_id"]

        acc = self.svc.record_prescription_decision({
            "athlete_id": "SYN_V11", "session_id": sid, "rule_id": rule_id,
            "status": "accepted", "reason": "现场复核确认", "actor": "教练甲",
        })
        self.assertEqual(acc["status"], "accepted")
        rev = self.svc.revoke_prescription_decision({
            "athlete_id": "SYN_V11", "session_id": sid, "rule_id": rule_id,
            "reason": "复测后改期执行", "actor": "教练甲",
        })
        self.assertEqual(rev["status"], "revoked")
        after = self.svc.get_athlete_analysis("SYN_V11", session_id=sid)
        rev_card = next(c for c in after["prescription"]["diff_cards"] if c["rule_id"] == rule_id)
        self.assertEqual(rev_card["coach_decision"], "pending")
        self.assertTrue(rev_card.get("was_revoked"))

        audit = self.svc.db.list_override_audit(20)
        statuses = [a["status"] for a in audit if a["athlete_id"] == "SYN_V11" and a["rule_id"] == rule_id]
        self.assertIn("accepted", statuses)
        self.assertIn("revoked", statuses)

        # 3. Actual completed training load recorded independently of prescription
        load_rec = self.svc.record_completed_training_load({
            "athlete_id": "SYN_V11",
            "session_id": sid,
            "load_date": "2026-12-06",
            "modality": "lower_strength_controlled",
            "sets_completed": 3,
            "rpe": 6.5,
            "duration_min": 40,
            "recorded_by": "体能教练",
            "notes": "按复核后减量执行",
        })
        self.assertEqual(load_rec["completed_load"]["event_type"], "actual_completed_training_load")
        self.assertAlmostEqual(load_rec["completed_load"]["volume_load_au"], 260.0, places=2)
        loads = self.svc.list_completed_training_loads("SYN_V11")["items"]
        self.assertEqual(len(loads), 1)

        # 4. Printable HTML & LaTeX reports both contain RTP clinical boundary notice
        html_doc = report_exporter.generate_printable_html_report(
            after["athlete"], after["diagnosis"], after["prescription"], brief=after["coach_brief"],
        )
        tex_doc = report_exporter.generate_latex_report(
            after["athlete"], after["diagnosis"], after["prescription"], brief=after["coach_brief"],
        )
        self.assertIn("RTP Clearance", html_doc)
        self.assertIn("复出医学许可", html_doc)
        self.assertIn("RTP Clearance", tex_doc)

    # ------------------------------------------------------------------
    # V12: Multi-rep trial selection, cross-trial ratio guard & preflight parity
    # ------------------------------------------------------------------
    def test_v12_multi_rep_selection_ratio_pairing_and_preflight_parity(self) -> None:
        multi_rep_csv = "\n".join([
            "source_system,tenant_id,profile_id,profile_name,sex,session_id,test_id,trial_id,repetition,test_type,recorded_utc,recorded_tz,metric_id,value,unit",
            "vald_forcedecks,TEN_S,P01,合成多试次,male,S1,T1,, ,CMJ,2026-12-10T02:00:00Z,Asia/Shanghai,BODY_WEIGHT,75.0,kg",
            "vald_forcedecks,TEN_S,P01,合成多试次,male,S1,T1,TR-1,1,CMJ,2026-12-10T02:00:00Z,Asia/Shanghai,JUMP_HEIGHT_IMP_MOM,38.0,cm",
            "vald_forcedecks,TEN_S,P01,合成多试次,male,S1,T1,TR-1,1,CMJ,2026-12-10T02:00:00Z,Asia/Shanghai,CONTRACTION_TIME,760.0,ms",
            "vald_forcedecks,TEN_S,P01,合成多试次,male,S1,T1,TR-2,2,CMJ,2026-12-10T02:00:30Z,Asia/Shanghai,JUMP_HEIGHT_IMP_MOM,42.0,cm",
            "vald_forcedecks,TEN_S,P01,合成多试次,male,S1,T1,TR-2,2,CMJ,2026-12-10T02:00:30Z,Asia/Shanghai,CONTRACTION_TIME,700.0,ms",
        ])
        files = [{"name": "multi.csv", "text": multi_rep_csv}]

        # 1. Default explicit_selection -> emits TRIAL_SELECTION_REQUIRED with available_trials
        explicit_res = self.svc.ingest_vendor_export(files, save_to_db=False, trial_selection_mode="explicit_selection")
        self.assertEqual(explicit_res["validation_status"], vendor_export_adapter.VALIDATION_STATUS)
        self.assertEqual(explicit_res["production_api_status"], "not_connected")
        self.assertIn("multi.csv", explicit_res["file_headers"])
        self.assertEqual(len(explicit_res["row_audit_log"]), 5)
        s0 = explicit_res["sessions"][0]
        warn_codes = [w["code"] for w in s0["warnings"]]
        self.assertIn("TRIAL_SELECTION_REQUIRED", warn_codes)
        self.assertNotIn("cmj_h_cm", s0["canonical_keys"])

        # 2. selected_rep chooses TR-2 explicitly (42.0 cm / 0.700 s = 0.600 m/s)
        sel_pre = self.svc.ingest_vendor_export(
            files, save_to_db=False, trial_selection_mode="selected_rep", selected_trials={"T1": "TR-2"},
        )
        sel_imp = self.svc.ingest_vendor_export(
            files, save_to_db=True, trial_selection_mode="selected_rep", selected_trials={"T1": "TR-2"},
        )
        # Preflight == formal import parity
        self.assertEqual(sel_pre["sessions"][0]["canonical_keys"], sel_imp["sessions"][0]["canonical_keys"])
        self.assertEqual(sel_imp["counts"]["imported"], 1)
        sid = sel_imp["sessions"][0]["session_id"]
        ana = self.svc.get_athlete_analysis(sel_imp["sessions"][0]["athlete_id"], session_id=sid)
        self.assertAlmostEqual(ana["diagnosis"]["derived"]["cmj_h_cm"], 42.0, places=2)
        self.assertAlmostEqual(ana["diagnosis"]["derived"]["rsi_mod"], 0.60, places=2)

        # 3. valid_mean computes exact mean (40.0 cm) and best_rep picks max (42.0 cm)
        mean_p = vendor_export_adapter.parse_export(files, trial_selection_mode="valid_mean")
        best_p = vendor_export_adapter.parse_export(files, trial_selection_mode="best_rep")
        self.assertAlmostEqual(mean_p["sessions"][0]["payload"]["cmj_h_cm"], 40.0, places=3)
        self.assertAlmostEqual(best_p["sessions"][0]["payload"]["cmj_h_cm"], 42.0, places=3)

        # 4. Cross-trial ratio pairing guard: JH from TR-1 + CT from TR-2 MUST NOT pair into RSImod
        cross_csv = "\n".join([
            "source_system,tenant_id,profile_id,profile_name,sex,session_id,test_id,trial_id,repetition,test_type,recorded_utc,recorded_tz,metric_id,value,unit",
            "vald_forcedecks,TEN_S,P02,合成跨试次,male,S2,T2,, ,CMJ,2026-12-10T02:00:00Z,Asia/Shanghai,BODY_WEIGHT,74.0,kg",
            "vald_forcedecks,TEN_S,P02,合成跨试次,male,S2,T2,TR-1,1,CMJ,2026-12-10T02:00:00Z,Asia/Shanghai,JUMP_HEIGHT_IMP_MOM,41.0,cm",
            "vald_forcedecks,TEN_S,P02,合成跨试次,male,S2,T2,TR-2,2,CMJ,2026-12-10T02:00:30Z,Asia/Shanghai,CONTRACTION_TIME,710.0,ms",
        ])
        cross_p = vendor_export_adapter.parse_export([{"name": "cross.csv", "text": cross_csv}], trial_selection_mode="best_rep")
        c_warns = [w["code"] for w in cross_p["sessions"][0]["warnings"]]
        self.assertIn("CROSS_TRIAL_RATIO_MISMATCH", c_warns)
        self.assertNotIn("cmj_rsi_mod", cross_p["sessions"][0]["payload"])

    # ------------------------------------------------------------------
    # V13: Pilot cohort denominator, Wilson/Kappa CIs, round timing & mixed arm warnings
    # ------------------------------------------------------------------
    def test_v13_pilot_cohort_denominator_cis_kappa_and_mixed_arms(self) -> None:
        sids = []
        # Create 4 synthetic sessions: 2 alerted (SJ/CMJ method mismatch), 2 unalerted (clean)
        configs = [
            ("SYN_P1", "2026-12-01", "baseline_workflow", 1, True),
            ("SYN_P2", "2026-12-02", "baseline_workflow", 1, False),
            ("SYN_P1", "2026-12-08", "assisted_workflow", 2, True),
            ("SYN_P3", "2026-12-09", "assisted_workflow", 2, False),
        ]
        for aid, dt, arm, rnd, make_alert in configs:
            pay = {
                "athlete_id": aid, "athlete_name": f"合成{aid}", "sex": "male",
                "test_date": dt, "bw_kg": 76.0, "cmj_h_cm": 40.0,
                "cmj_protocol": "akimbo", "cmj_height_method": "impulse",
                "cmj_ttt_ms": 760.0,
                "sj_h_cm": 35.0,
                "sj_height_method": "ft" if make_alert else "impulse",
            }
            r = self.svc.ingest_summary(pay)
            sid = r["session_id"]
            sids.append((aid, sid, arm, rnd, make_alert))
            self.svc.enroll_pilot_session({
                "pilot_id": "PILOT_V13", "athlete_id": aid, "session_id": sid,
                "arm": arm, "pilot_round": rnd,
            })

        # Same reviewer_id cannot play both coach_a and coach_b
        aid0, sid0, arm0, _, _ = sids[0]
        self.svc.record_pilot_review({
            "pilot_id": "PILOT_V13", "athlete_id": aid0, "session_id": sid0,
            "arm": arm0, "reviewer_role": "coach_a", "reviewer_id": "R_SAME",
            "sample_frame": "full_sample",
            "review_started_at": "2026-12-01T09:00:00+08:00",
            "review_ended_at": "2026-12-01T09:04:00+08:00",
            "needs_review": True, "conclusion_code": "CONFIRM_QC_ISSUE",
        })
        with self.assertRaises(ValueError):
            self.svc.record_pilot_review({
                "pilot_id": "PILOT_V13", "athlete_id": aid0, "session_id": sid0,
                "arm": arm0, "reviewer_role": "coach_b", "reviewer_id": "R_SAME",
                "sample_frame": "full_sample",
                "needs_review": True, "conclusion_code": "CONFIRM_QC_ISSUE",
            })

        # Complete independent review for sid0 (TP), sid1 (spot-check unalerted -> FN), sid2 (arm conflict -> mixed)
        # Leave sid3 UNREVIEWED to prove cohort enrollment denominator stays 4!
        self.svc.record_pilot_review({
            "pilot_id": "PILOT_V13", "athlete_id": aid0, "session_id": sid0,
            "arm": arm0, "reviewer_role": "coach_b", "reviewer_id": "R_B",
            "sample_frame": "full_sample",
            "review_started_at": "2026-12-01T09:10:00+08:00",
            "review_ended_at": "2026-12-01T09:16:00+08:00",
            "needs_review": True, "conclusion_code": "CONFIRM_QC_ISSUE",
        })
        aid1, sid1, arm1, _, _ = sids[1]
        for role, rid in (("coach_a", "R_A"), ("coach_b", "R_B")):
            self.svc.record_pilot_review({
                "pilot_id": "PILOT_V13", "athlete_id": aid1, "session_id": sid1,
                "arm": arm1, "reviewer_role": role, "reviewer_id": rid,
                "sample_frame": "spot_check_unalerted",
                "review_started_at": "2026-12-02T09:00:00+08:00",
                "review_ended_at": "2026-12-02T09:03:00+08:00",
                "needs_review": False, "conclusion_code": "DATA_VERIFIED_OK",
            })
        aid2, sid2, _, _, _ = sids[2]
        # Submit with conflicting arm ("baseline_workflow" vs enrolled "assisted_workflow")
        for role, rid in (("coach_a", "R_A"), ("coach_b", "R_B")):
            self.svc.record_pilot_review({
                "pilot_id": "PILOT_V13", "athlete_id": aid2, "session_id": sid2,
                "arm": "baseline_workflow", "reviewer_role": role, "reviewer_id": rid,
                "sample_frame": "alerted",
                "review_started_at": "2026-12-08T09:00:00+08:00",
                "review_ended_at": "2026-12-08T09:02:00+08:00",
                "needs_review": True, "conclusion_code": "CONFIRM_QC_ISSUE",
            })

        exp = self.svc.export_pilot_evaluation("PILOT_V13")
        ov = exp["summary"]["overall"]
        self.assertEqual(ov["sessions"], 4)  # includes unreviewed sid3!
        self.assertEqual(ov["coverage"]["reviewed_sessions"], 3)
        self.assertEqual(ov["coverage"]["unreviewed_sessions"], 1)
        self.assertIsNotNone(ov["coverage"]["review_coverage_rate"]["ci_95_pct"])
        self.assertIsNotNone(ov["correctness_ppv"]["ci_95_pct"])
        self.assertIsNotNone(ov["inter_rater"]["cohen_kappa"])
        self.assertIsNotNone(ov["inter_rater"]["cohen_kappa_ci_95"])
        # Only 1 of 2 unalerted sessions was spot-checked -> full sensitivity must stay None, conditional rate reported
        self.assertEqual(ov["confusion"]["missed_status"], "spot_check_sample_only")
        self.assertIsNone(ov["sensitivity"]["value_pct"])
        self.assertIsNotNone(ov["confusion"]["spot_check_conditional_miss_rate"])
        # Per-round timing denominators
        self.assertIn("round_1", ov["review_time"]["by_round"])
        self.assertIn("round_2", ov["review_time"]["by_round"])
        self.assertIsNotNone(ov["review_time"]["minutes_per_session"])
        self.assertIsNotNone(ov["review_time"]["minutes_per_athlete"])
        # Mixed-arm warning triggered for sid2
        self.assertGreaterEqual(ov["mixed_arm_session_count"], 1)
        self.assertTrue(ov["mixed_arm_warnings"])

    # ------------------------------------------------------------------
    # V14: Role/tenant scoping, non-PII audit, retention purge & backup roundtrip
    # ------------------------------------------------------------------
    def test_v14_role_tenant_isolation_audit_retention_and_backup(self) -> None:
        # Seed two synthetic athletes under different source_org tenants and dates
        self.svc.ingest_summary({
            "athlete_id": "SYN_TEN_A", "athlete_name": "敏感甲合成名", "sex": "male",
            "source_org": "tenant_a", "test_date": "2026-01-15",
            "bw_kg": 75.0, "cmj_h_cm": 40.0, "cmj_protocol": "akimbo", "cmj_height_method": "impulse",
        })
        self.svc.ingest_summary({
            "athlete_id": "SYN_TEN_B", "athlete_name": "敏感乙合成名", "sex": "male",
            "source_org": "tenant_b", "test_date": "2026-12-10",
            "bw_kg": 78.0, "cmj_h_cm": 42.0, "cmj_protocol": "akimbo", "cmj_height_method": "impulse",
        })

        role_tokens = {
            "tok-admin-1234567890": {"role": "admin", "tenant_scope": ""},
            "tok-coach-a-12345678": {"role": "coach", "tenant_scope": "tenant_a"},
            "tok-ro-a-12345678901": {"role": "readonly", "tenant_scope": "tenant_a"},
        }
        handler = make_handler(
            self.svc,
            gateway=Gateway(),
            mode="local_research",
            role_tokens=role_tokens,
        )
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{port}"
            # 1. Missing token -> 401
            code, _ = _http_json(f"{base}/api/v1/athletes/SYN_TEN_A/analysis")
            self.assertEqual(code, 401)
            # 2. Coach A can read tenant_a, gets 403 on tenant_b analysis & HTML export
            code, _ = _http_json(f"{base}/api/v1/athletes/SYN_TEN_A/analysis", token="tok-coach-a-12345678")
            self.assertEqual(code, 200)
            code, _ = _http_json(f"{base}/api/v1/athletes/SYN_TEN_B/analysis", token="tok-coach-a-12345678")
            self.assertEqual(code, 403)
            code, _ = _http_json(f"{base}/api/v1/export/html?athlete_id=SYN_TEN_B", token="tok-coach-a-12345678")
            self.assertEqual(code, 403)
            token = "tok-coach-a-12345678"
            code, scoped = _http_json(f"{base}/api/v1/squad", token=token)
            self.assertEqual(code, 200)
            self.assertEqual([r["athlete"]["id"] for r in scoped["roster"]], ["SYN_TEN_A"])
            other = {"athlete_id": "SYN_TEN_B", "bw_kg": 72, "cmj_h_cm": 41}
            for endpoint, request in [
                ("ingest/summary", other), ("athletes", {"id": "SYN_TEN_B"}),
                ("diagnose", other), ("sessions/delete", {**other, "session_id": 2}),
                ("ingest/reviewed", {"action":"preview", "csv_text":"athlete_id,bw_kg,cmj_h_cm\nSYN_TEN_B,72,41"}),
            ]:
                code, _ = _http_json(f"{base}/api/v1/{endpoint}", method="POST", body=request, token=token)
                self.assertEqual(code, 403, endpoint)
            # 3. Readonly role gets 403 on write
            code, _ = _http_json(
                f"{base}/api/v1/ingest/summary",
                method="POST",
                body={"athlete_id": "SYN_RO", "bw_kg": 70.0, "cmj_h_cm": 38.0, "test_date": "2026-12-12"},
                token="tok-ro-a-12345678901",
            )
            self.assertEqual(code, 403)
            # 4. Non-admin gets 403 on security audit; admin gets non-PII events
            code, _ = _http_json(f"{base}/api/v1/audit/security", token="tok-coach-a-12345678")
            self.assertEqual(code, 403)
            code, audit_data = _http_json(f"{base}/api/v1/audit/security", token="tok-admin-1234567890")
            self.assertEqual(code, 200)
            serialized_audit = json.dumps(audit_data, ensure_ascii=False)
            self.assertGreaterEqual(len(audit_data["items"]), 4)
            # Zero PII leakage in security audit log
            for pii in ("SYN_TEN_A", "SYN_TEN_B", "敏感甲合成名", "敏感乙合成名"):
                self.assertNotIn(pii, serialized_audit)
        finally:
            httpd.shutdown()
            httpd.server_close()

        # 5. public_demo mode physically isolates archive/audit/pilot endpoints (404)
        demo_handler = make_handler(None, gateway=Gateway(), mode="public_demo")
        demo_httpd = ThreadingHTTPServer(("127.0.0.1", 0), demo_handler)
        dport = demo_httpd.server_address[1]
        dt = threading.Thread(target=demo_httpd.serve_forever, daemon=True)
        dt.start()
        try:
            dbase = f"http://127.0.0.1:{dport}"
            for ep in ("/api/v1/squad", "/api/v1/audit/security"):
                c, _ = _http_json(f"{dbase}{ep}")
                self.assertEqual(c, 404)
            c, _ = _http_json(f"{dbase}/api/v1/pilot/export", method="POST", body={"pilot_id": "X"})
            self.assertEqual(c, 404)
        finally:
            demo_httpd.shutdown()
            demo_httpd.server_close()

        # 6. Backup + offline restore roundtrip verification
        backup_file = self.svc.db.create_consistent_backup(tag="v14_test")
        restore_file = self.tmp_dir / "restored_v14.db"
        rt = self.svc.db.verify_backup_and_restore_roundtrip(backup_file, restore_file)
        self.assertTrue(rt["ok"])
        self.assertEqual(rt["original_counts"], rt["restored_counts"])

        # 7. Retention purge removes sessions before cutoff_date cleanly
        purged = self.svc.db.purge_sessions_before("2026-06-01")
        self.assertEqual(purged["removed_sessions"], 1)
        self.assertEqual(purged["removed_athletes"], 1)
        self.assertTrue(purged["integrity"]["ok"])
        self.assertIsNone(self.svc.db.get_athlete("SYN_TEN_A"))
        self.assertIsNotNone(self.svc.db.get_athlete("SYN_TEN_B"))


if __name__ == "__main__":
    unittest.main()

"""
Failing-first regression suite for VALD Partnership Readiness Audit P0 (V01-V07).
All fixtures are 100% synthetic and use temporary SQLite databases.
"""

from __future__ import annotations

import json
import math
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from backend import (
    history_filter,
    metric_contracts,
    pilot_eval,
    release_guard,
    standards,
    vendor_export_adapter as vea,
)
from backend.biomechanics_engine import run_full_diagnosis
from backend.constants import G_ACCEL
from backend.database import SCHEMA_VERSION, WorkbenchDB
from backend.partner_csv import process_partner_csv
from backend.server import WorkbenchService
from backend.signal_core import check_imtp_pretension, compute_bilateral_asymmetry
from backend.waveform_engine import analyze_cmj_waveform, generate_synthetic_cmj_waveform


AUDIT_HEADER = (
    "source_system,tenant_id,profile_id,session_id,test_id,trial_id,"
    "test_type,repetition,recorded_utc,metric_id,value,unit\n"
)


def _audit_result_csv(
    tenant: str,
    *,
    profile: str = "SYN_PERSON",
    session_id: str = "s1",
    test_id: str = "t1",
    trials: tuple[str, ...] = ("tr1",),
    h_cm: float = 42.0,
    bw_kg: float = 75.0,
) -> dict[str, str]:
    t_utc = "2026-05-09T01:00:00Z"
    lines = [AUDIT_HEADER.strip()]
    for rep_i, tr in enumerate(trials, start=1):
        lines.append(
            f"vald_forcedecks,{tenant},{profile},{session_id},{test_id},{tr},CMJ,{rep_i},{t_utc},JUMP_HEIGHT_IMP_MOM,{h_cm},cm"
        )
    lines.append(f"vald_forcedecks,{tenant},{profile},{session_id},{test_id},,CMJ,,{t_utc},BODY_WEIGHT,{bw_kg},kg")
    return {"name": f"{tenant}_{profile}_{test_id}.csv", "text": "\n".join(lines) + "\n"}


def _make_valid_cmj_waveform_file(
    name: str = "cmj_valid.csv",
    *,
    source_system: str = "vald_forcedecks",
    tenant_id: str = "A",
    profile_id: str = "SYN_PERSON",
    session_id: str = "s1",
    test_id: str = "t1",
    trial_id: str = "tr1",
    recording_id: str = "",
    fs: int = 1000,
    bw_kg: float = 75.0,
    cmj_h_cm: float = 42.0,
    seed: int = 42,
) -> tuple[dict[str, str], dict]:
    """Generates a deterministic synthetic 1000 Hz dual-plate CMJ waveform file."""
    # Use waveform_engine's synthetic physics curve with full raw samples
    rng = np.random.default_rng(seed)
    dt = 1.0 / fs
    bw_n = bw_kg * G_ACCEL
    # Build a clean physical CMJ: 1.0s quiet -> 0.18s unweight -> 0.24s brake -> 0.24s propel -> 0.58s flight -> 1.1s land
    t_quiet = np.arange(0, int(1.0 * fs)) * dt
    t_unw = np.arange(0, int(0.18 * fs)) * dt
    t_brk = np.arange(0, int(0.24 * fs)) * dt
    t_prp = np.arange(0, int(0.24 * fs)) * dt
    # Target takeoff velocity for desired jump height (net impulse = m * v_to)
    v_to = math.sqrt(2.0 * G_ACCEL * (cmj_h_cm / 100.0))
    t_fl_s = 2.0 * v_to / G_ACCEL
    n_fl = int(round(t_fl_s * fs))
    n_land = int(1.1 * fs)

    f_quiet = np.full(t_quiet.size, bw_n)
    # Unweighting: smooth dip below BW (net negative impulse J_neg)
    s_unw = np.sin(np.pi * np.linspace(0.0, 1.0, t_unw.size))
    f_unw = bw_n - 0.55 * bw_n * s_unw
    j_unw = float(np.trapezoid(f_unw - bw_n, dx=dt))  # negative

    # Braking: brings velocity back to 0 -> net positive impulse == -j_unw
    s_brk = np.sin(np.pi * np.linspace(0.0, 1.0, t_brk.size))
    amp_brk = (-j_unw) / float(np.trapezoid(s_brk, dx=dt))
    f_brk = bw_n + amp_brk * s_brk

    # Propulsive: accelerates from 0 to v_to -> net impulse == bw_kg * v_to
    s_prp = np.sin(np.pi * np.linspace(0.0, 1.0, t_prp.size))
    amp_prp = (bw_kg * v_to) / float(np.trapezoid(s_prp, dx=dt))
    f_prp = bw_n + amp_prp * s_prp

    f_fl = np.zeros(n_fl)
    t_l = np.arange(n_land) * dt
    f_land = bw_n + 2.2 * bw_n * np.exp(-((t_l - 0.04) / 0.025) ** 2) * np.exp(-t_l * 6.0)
    f_land[t_l > 0.35] = bw_n

    fz_tot = np.concatenate([f_quiet, f_unw, f_brk, f_prp, f_fl, f_land])
    # Tiny realistic sensor noise only during loaded contact (keeps flight < 2 N)
    noise = rng.normal(0.0, 0.35, size=fz_tot.size)
    loaded = fz_tot > 20.0
    fz_tot = np.where(loaded, np.maximum(0.0, fz_tot + noise), 0.0)
    fz_l = fz_tot * 0.51
    fz_r = fz_tot * 0.49
    t_s = np.arange(fz_tot.size) * dt

    meta_parts = ["# fp_waveform_v1"]
    for k, v in (
        ("source_system", source_system),
        ("tenant_id", tenant_id),
        ("profile_id", profile_id),
        ("session_id", session_id),
        ("test_id", test_id),
        ("trial_id", trial_id),
        ("recording_id", recording_id),
        ("test_type", "CMJ"),
        ("sample_rate_hz", str(fs)),
        ("channels", "time_s|fz_l_n|fz_r_n"),
        ("clock_sync_verified", "true"),
    ):
        if v:
            meta_parts.append(f"{k}={v}")
    lines = [", ".join(meta_parts), "time_s,fz_l_n,fz_r_n"]
    lines.extend(f"{t_s[i]:.6f},{fz_l[i]:.3f},{fz_r[i]:.3f}" for i in range(fz_tot.size))
    raw_info = {"t_s": t_s, "fz_l": fz_l, "fz_r": fz_r, "fz_tot": fz_tot, "fs": fs, "bw_kg": bw_kg, "v_to": v_to, "t_fl_s": t_fl_s}
    return {"name": name, "text": "\n".join(lines) + "\n"}, raw_info


class TestValdP0V01V07(unittest.TestCase):
    # ------------------------------------------------------------------
    # V01 + V02: Waveform verification, 4 states, cross-tenant isolation,
    #            persistence, retrieval & recomputation
    # ------------------------------------------------------------------
    def test_v01_v02_appendix_repro_cross_tenant_and_rate_mismatch_blocked(self):
        # Exact reproduction of Audit Appendix Repro 1:
        # 100 Hz waveform claiming 1000 Hz without tenant_id across Tenants A & B sharing test_id=t1
        bad_wave = {
            "name": "wave.csv",
            "text": (
                "# fp_waveform_v1, test_id=t1, sample_rate_hz=1000, channels=time_s|fz_l_n|fz_r_n\n"
                "time_s,fz_l_n,fz_r_n\n"
                + "".join(f"{i / 100},{300 + i},{350 + i}\n" for i in range(300))
            ),
        }
        parsed = vea.parse_export([_audit_result_csv("A"), _audit_result_csv("B"), bad_wave])
        # Neither tenant A nor tenant B may receive the ambiguous waveform!
        for s in parsed["sessions"]:
            self.assertEqual(s["layers"]["waveform"], 0, f"Cross-tenant leak into {s['source_org']}")
            self.assertFalse(s["waveform_qc"][0]["qc_enabled"])
            self.assertFalse(s["waveform_qc"][0]["persisted"])
        self.assertEqual(len(parsed["quarantined_waveforms"]), 1)
        self.assertEqual(parsed["quarantined_waveforms"][0]["code"], "WAVEFORM_BINDING_AMBIGUOUS")

        # Directly parsing the 100 Hz file claiming 1000 Hz must separate 4 states & fail QC!
        wf_parsed = vea.parse_waveform_file(bad_wave["name"], bad_wave["text"])
        self.assertTrue(wf_parsed["format_readable"])
        self.assertFalse(wf_parsed["qc_passed"])
        self.assertFalse(wf_parsed["qc_enabled"])
        self.assertFalse(wf_parsed["analyzable"])
        self.assertFalse(wf_parsed["persisted"])
        self.assertIn("WAVEFORM_RATE_MISMATCH", wf_parsed["reasons"])
        self.assertEqual(wf_parsed["qc"]["status"], "review")

    def test_v01_signal_integrity_checks_reject_bad_waveforms(self):
        # 1. Inverted polarity (negative standing force)
        inv_text = (
            "# fp_waveform_v1, test_id=t1, sample_rate_hz=1000, channels=time_s|fz_l_n|fz_r_n\n"
            "time_s,fz_l_n,fz_r_n\n"
            + "".join(f"{i * 0.001:.4f},-390.0,-390.0\n" for i in range(200))
        )
        inv = vea.parse_waveform_file("inv.csv", inv_text)
        self.assertFalse(inv["qc_passed"])
        self.assertIn("WAVEFORM_CHANNEL_POLARITY_INVERTED", inv["reasons"])

        # 2. Saturation / clipping
        clip_lines = ["# fp_waveform_v1, test_id=t1, sample_rate_hz=1000, channels=time_s|fz_l_n|fz_r_n", "time_s,fz_l_n,fz_r_n"]
        for i in range(200):
            v = 25000.0 if 100 <= i < 110 else 390.0
            clip_lines.append(f"{i * 0.001:.4f},{v},{v}")
        clip = vea.parse_waveform_file("clip.csv", "\n".join(clip_lines))
        self.assertFalse(clip["qc_passed"])
        self.assertIn("WAVEFORM_SATURATION_CLIPPING", clip["reasons"])

        # 3. Pseudo-resampling (100 Hz dynamic signal repeated 10x as staircase at 1000 Hz)
        zoh_lines = ["# fp_waveform_v1, test_id=t1, sample_rate_hz=1000, channels=time_s|fz_l_n|fz_r_n", "time_s,fz_l_n,fz_r_n"]
        for i in range(400):
            coarse = 390.0 + 180.0 * math.sin((i // 10) * 0.25)
            zoh_lines.append(f"{i * 0.001:.4f},{coarse:.3f},{coarse:.3f}")
        zoh = vea.parse_waveform_file("zoh.csv", "\n".join(zoh_lines))
        self.assertFalse(zoh["qc_passed"])
        self.assertIn("WAVEFORM_PSEUDO_RESAMPLED_ZOH", zoh["reasons"])

        # 4. Non-monotonic / duplicate timestamps + gaps
        gap_lines = ["# fp_waveform_v1, test_id=t1, sample_rate_hz=1000, channels=time_s|fz_l_n|fz_r_n", "time_s,fz_l_n,fz_r_n"]
        for i in range(200):
            ts = (i * 0.001) + (0.05 if i >= 100 else 0.0)
            if i == 50:
                ts = 49 * 0.001
            gap_lines.append(f"{ts:.6f},390.0,390.0")
        gap = vea.parse_waveform_file("gap.csv", "\n".join(gap_lines))
        self.assertFalse(gap["qc_passed"])
        self.assertIn("WAVEFORM_DUPLICATE_TIMESTAMPS", gap["reasons"])
        self.assertIn("WAVEFORM_TIMESTAMP_GAPS", gap["reasons"])

        # 5. Dual-plate sync explicitly unverified
        sync_lines = [
            "# fp_waveform_v1, test_id=t1, sample_rate_hz=1000, channels=time_s|fz_l_n|fz_r_n, plate_sync_verified=false",
            "time_s,fz_l_n,fz_r_n",
        ]
        sync_lines.extend(f"{i * 0.001:.4f},392.4,392.4" for i in range(150))
        unsync = vea.parse_waveform_file("unsync.csv", "\n".join(sync_lines))
        self.assertFalse(unsync["qc_passed"])
        self.assertIn("WAVEFORM_DUAL_PLATE_SYNC_UNVERIFIED", unsync["reasons"])

    def test_v01_persistence_retrieval_recomputation_and_v02_retry_multirep_conflicts(self):
        with tempfile.TemporaryDirectory() as root:
            svc = WorkbenchService(Path(root) / "v01_v02.db")

            # A) Good waveform bound with full composite provenance -> persisted & retrievable & recomputable!
            wf_good, raw_info = _make_valid_cmj_waveform_file(
                "good_a.csv", tenant_id="A", profile_id="SYN_P1", session_id="s1", test_id="t1", trial_id="tr1",
                bw_kg=75.0, cmj_h_cm=42.0,
            )
            res_a = _audit_result_csv("A", profile="SYN_P1", session_id="s1", test_id="t1", trials=("tr1",), h_cm=42.0)
            ing = svc.ingest_vendor_export([res_a, wf_good], default_tz="+08:00")
            self.assertEqual(ing["counts"]["imported"], 1)
            self.assertEqual(ing["counts"]["waveforms_persisted"], 1)
            saved = ing["sessions"][0]
            self.assertEqual(saved["status"], "imported")
            self.assertEqual(saved["channel"], "B")
            self.assertTrue(saved["has_waveform"])
            self.assertTrue(saved["waveform_persisted"])
            self.assertTrue(saved["waveform_qc"][0]["states"]["persisted"])

            # Retrieve from SQLite and recompute from stored raw signal blob!
            wf_db = svc.db.get_session_waveform(saved["session_id"])
            self.assertIsNotNone(wf_db)
            self.assertEqual(wf_db["analysis_status"], "analyzed_channel_b")
            recomp = svc.recompute_session_from_waveform(saved["session_id"])
            self.assertAlmostEqual(
                recomp["extracted_metrics"]["cmj_h_imp_cm"],
                wf_db["extracted_metrics"]["cmj_h_imp_cm"],
                places=2,
            )
            self.assertAlmostEqual(recomp["extracted_metrics"]["cmj_h_imp_cm"], 42.0, delta=1.5)

            # B) Bad waveform (100 Hz claiming 1000 Hz) -> summary imports as channel A, waveform NOT persisted, exclusion logged!
            res_bad_wf_sess = _audit_result_csv("A", profile="SYN_P2", session_id="s2", test_id="t2", trials=("tr1",))
            bad_wf = {
                "name": "bad_100hz.csv",
                "text": (
                    "# fp_waveform_v1, source_system=vald_forcedecks, tenant_id=A, profile_id=SYN_P2, test_id=t2, trial_id=tr1, sample_rate_hz=1000, channels=time_s|fz_l_n|fz_r_n\n"
                    "time_s,fz_l_n,fz_r_n\n"
                    + "".join(f"{i / 100},{300 + i},{350 + i}\n" for i in range(300))
                ),
            }
            ing_bad = svc.ingest_vendor_export([res_bad_wf_sess, bad_wf], default_tz="+08:00")
            s_bad = ing_bad["sessions"][0]
            self.assertEqual(s_bad["status"], "imported")
            self.assertEqual(s_bad["channel"], "A")
            self.assertFalse(s_bad["has_waveform"])
            self.assertIsNone(svc.db.get_session_waveform(s_bad["session_id"]))
            self.assertEqual(len(s_bad["waveform_exclusions"]), 1)
            self.assertIn("WAVEFORM_RATE_MISMATCH", s_bad["waveform_exclusions"][0]["reasons"])

            # C) Retry after fixing broken link (wrong tenant_id first -> quarantined; fixed tenant_id -> attached!)
            res_retry = _audit_result_csv("A", profile="SYN_P3", session_id="s3", test_id="t3", trials=("tr1",))
            wf_wrong_tenant, _ = _make_valid_cmj_waveform_file(
                "wrong_t.csv", tenant_id="B", profile_id="SYN_P3", session_id="s3", test_id="t3", trial_id="tr1",
            )
            ing_r1 = svc.ingest_vendor_export([res_retry, wf_wrong_tenant], default_tz="+08:00")
            self.assertEqual(len(ing_r1["quarantined_waveforms"]), 1)
            self.assertEqual(ing_r1["quarantined_waveforms"][0]["code"], "WAVEFORM_PROVENANCE_MISMATCH")
            sid_r = ing_r1["sessions"][0]["session_id"]
            self.assertIsNone(svc.db.get_session_waveform(sid_r))

            wf_fixed_tenant, _ = _make_valid_cmj_waveform_file(
                "fixed_t.csv", tenant_id="A", profile_id="SYN_P3", session_id="s3", test_id="t3", trial_id="tr1", seed=77,
            )
            ing_r2 = svc.ingest_vendor_export([res_retry, wf_fixed_tenant], default_tz="+08:00")
            self.assertEqual(ing_r2["sessions"][0]["status"], "waveform_attached")
            self.assertTrue(bool(svc.db.get_session_waveform(sid_r)))

            # Attempting to attach a DIFFERENT waveform to the same session must flag conflict, NEVER silently overwrite!
            wf_diff, _ = _make_valid_cmj_waveform_file(
                "diff_t.csv", tenant_id="A", profile_id="SYN_P3", session_id="s3", test_id="t3", trial_id="tr1", cmj_h_cm=48.0, seed=99,
            )
            ing_r3 = svc.ingest_vendor_export([res_retry, wf_diff], default_tz="+08:00")
            self.assertEqual(ing_r3["sessions"][0]["status"], "revision_conflict")

            # D) Multi-rep on same test: missing trial_id quarantined; distinct trial_ids both bind; duplicate files deduped; conflicting content quarantined
            res_multi = _audit_result_csv("A", profile="SYN_P4", session_id="s4", test_id="t4", trials=("tr1", "tr2"))
            wf_no_trial, _ = _make_valid_cmj_waveform_file(
                "no_tr.csv", tenant_id="A", profile_id="SYN_P4", session_id="s4", test_id="t4", trial_id="",
            )
            p_amb_tr = vea.parse_export([res_multi, wf_no_trial])
            self.assertEqual(p_amb_tr["sessions"][0]["layers"]["waveform"], 0)
            self.assertEqual(p_amb_tr["quarantined_waveforms"][0]["code"], "WAVEFORM_TRIAL_AMBIGUOUS")

            wf_tr1, _ = _make_valid_cmj_waveform_file("tr1.csv", tenant_id="A", profile_id="SYN_P4", session_id="s4", test_id="t4", trial_id="tr1", seed=11)
            wf_tr2, _ = _make_valid_cmj_waveform_file("tr2.csv", tenant_id="A", profile_id="SYN_P4", session_id="s4", test_id="t4", trial_id="tr2", seed=12)
            wf_tr1_dup = {"name": "tr1_copy.csv", "text": wf_tr1["text"]}
            p_multi = vea.parse_export([res_multi, wf_tr1, wf_tr2, wf_tr1_dup])
            self.assertEqual(p_multi["sessions"][0]["layers"]["waveform"], 2)
            self.assertEqual(p_multi["duplicate_waveforms_skipped"], 1)

            wf_tr1_conflict, _ = _make_valid_cmj_waveform_file("tr1_alt.csv", tenant_id="A", profile_id="SYN_P4", session_id="s4", test_id="t4", trial_id="tr1", seed=99)
            p_conf = vea.parse_export([res_multi, wf_tr1, wf_tr1_conflict])
            self.assertEqual(p_conf["sessions"][0]["layers"]["waveform"], 0)
            self.assertEqual(len(p_conf["quarantined_waveforms"]), 2)
            self.assertTrue(all(q["code"] == "WAVEFORM_DUPLICATE_KEY_CONFLICT" for q in p_conf["quarantined_waveforms"]))

    # ------------------------------------------------------------------
    # V03: Pilot export privacy allowlist & strict input validation
    # ------------------------------------------------------------------
    def test_v03_appendix_repro_privacy_bool_timezone_and_allowlists(self):
        with tempfile.TemporaryDirectory() as root:
            svc = WorkbenchService(Path(root) / "v03.db")
            sids = []
            for i in range(3):
                r = svc.ingest_summary({
                    "athlete_id": f"SYN{i}", "name": f"Synthetic {i}",
                    "bw_kg": 75, "cmj_h_cm": 42, "cmj_height_method": "impulse",
                    "test_date": "2026-05-10", "sex": "male",
                })
                sids.append(r["session_id"])
                svc.enroll_pilot_session({
                    "pilot_id": "p1", "athlete_id": f"SYN{i}", "session_id": r["session_id"],
                    "arm": "assisted_workflow", "pilot_round": 1,
                })

            # 1. Raw email in conclusion_code or reason_codes MUST be rejected with actionable ValueError!
            with self.assertRaises(ValueError):
                svc.record_pilot_review({
                    "pilot_id": "p1", "athlete_id": "SYN0", "session_id": sids[0],
                    "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "full_sample",
                    "needs_review": False, "conclusion_code": "private-contact@example.org",
                    "reason_codes": [], "retest_performed": "false",
                })
            with self.assertRaises(ValueError):
                svc.record_pilot_review({
                    "pilot_id": "p1", "athlete_id": "SYN0", "session_id": sids[0],
                    "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "full_sample",
                    "needs_review": False, "conclusion_code": "DATA_VERIFIED_OK",
                    "reason_codes": ["private-contact@example.org"], "retest_performed": "false",
                })

            # 2. Mixed timezone-aware & naive timestamps MUST raise clean ValueError (never TypeError!)
            with self.assertRaises(ValueError) as ctx_tz:
                svc.record_pilot_review({
                    "pilot_id": "p1", "athlete_id": "SYN0", "session_id": sids[0],
                    "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "full_sample",
                    "review_started_at": "2026-05-10T09:00:00+08:00",
                    "review_ended_at": "2026-05-10T09:05:00",
                    "needs_review": False,
                })
            self.assertNotIsInstance(ctx_tz.exception, TypeError)

            # 3. Invalid boolean strings rejected; "false" parses strictly to False!
            with self.assertRaises(ValueError):
                svc.record_pilot_review({
                    "pilot_id": "p1", "athlete_id": "SYN0", "session_id": sids[0],
                    "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "full_sample",
                    "retest_performed": "not-a-bool",
                })

            valid_review = {
                "pilot_id": "p1", "athlete_id": "SYN0", "session_id": sids[0],
                "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "full_sample",
                "review_started_at": "2026-05-10T09:00:00+08:00",
                "review_ended_at": "2026-05-10T09:02:00+08:00",
                "needs_review": "false",
                "conclusion_code": "DATA_VERIFIED_OK",
                "reason_codes": ["METHOD_CHECK"],
                "retest_performed": "false",
            }
            r1 = svc.record_pilot_review(valid_review)
            r2 = svc.record_pilot_review(valid_review)  # exact duplicate -> idempotent!
            self.assertFalse(r1["record"]["retest_performed"])
            self.assertFalse(r1["record"]["needs_review"])
            self.assertTrue(r2["record"]["idempotent"])

            # 4. Export includes ALL 3 enrolled sessions (not just 1!), deduplicates coach_a to 1 entry,
            #    and marks deidentification classification & access scope!
            exp = svc.export_pilot_evaluation("p1")
            self.assertEqual(len(exp["rows"]), 3)
            row0 = next(r for r in exp["rows"] if r["independent_reviews"])
            self.assertEqual(len(row0["independent_reviews"]), 1)
            self.assertFalse(row0["independent_reviews"][0]["retest_performed"])
            self.assertEqual(exp["deidentification"]["classification"], "deidentified_unlinkable")
            self.assertFalse(exp["deidentification"]["raw_notes_exported"])
            self.assertTrue(exp["deidentification"]["audited_code_allowlists_enforced"])

            # 5. Defensive export test: even if a legacy DB row has raw email/PII, external export redacts it!
            conn = sqlite3.connect(Path(root) / "v03.db")
            conn.execute(
                "INSERT INTO pilot_review_records (pilot_id, athlete_id, session_id, arm, reviewer_role, sample_frame, "
                "needs_review, conclusion_code, reason_codes, retest_performed, rule_version, created_at) "
                "VALUES ('p1', 'SYN1', ?, 'assisted_workflow', 'coach_b', 'full_sample', 0, "
                "'leak-person@domain.test', '姓名王小明,13912345678', 0, 'legacy', '2026-05-10T10:00:00')",
                (sids[1],),
            )
            conn.commit()
            conn.close()
            exp_def = svc.export_pilot_evaluation("p1", salt="institution-approved-salt-2026")
            dumped = json.dumps(exp_def, ensure_ascii=False)
            for forbidden in ("leak-person@domain.test", "王小明", "13912345678", "Synthetic 0"):
                self.assertNotIn(forbidden, dumped)
            self.assertEqual(exp_def["deidentification"]["classification"], "deidentified_linkable")
            self.assertGreaterEqual(exp_def["deidentification"]["redacted_unapproved_codes"], 2)

    # ------------------------------------------------------------------
    # V04: Public demo sample allowlist & release artifact guard
    # ------------------------------------------------------------------
    def test_v04_dockerfile_sample_whitelist_and_release_guard(self):
        dock_res = release_guard.verify_dockerfile_sample_copies(ROOT / "Dockerfile")
        self.assertTrue(dock_res["passed"], dock_res)
        self.assertEqual(set(dock_res["copied_samples"]), set(release_guard.DEMO_SAMPLE_WHITELIST))

        sample_audit = release_guard.verify_sample_directory_against_whitelist(ROOT / "sample_data")
        self.assertTrue(sample_audit["whitelist_clean"], sample_audit)
        # Non-whitelisted files must NEVER be silently included in DEMO_SAMPLE_WHITELIST
        self.assertNotIn("xiong_coach_20261215.csv", release_guard.DEMO_SAMPLE_WHITELIST)

        # Release guard must detect forbidden tokens, emails, phones, db files, and non-demo embedded HTML JSON
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            (tdir / "good.txt").write_text("Synthetic demo only", encoding="utf-8")
            self.assertTrue(release_guard.verify_release_tree(tdir)["passed"])

            (tdir / "leak.html").write_text(
                '<html><script id="offline-data" type="application/json">'
                '{"squad":{"roster":[{"athlete":{"id":"A1","data_origin":"production","email":"real@team.cn"}}]}}'
                "</script></html>",
                encoding="utf-8",
            )
            bad_res = release_guard.verify_release_tree(tdir)
            self.assertFalse(bad_res["passed"])
            codes = {v["code"] for v in bad_res["violations"]}
            self.assertIn("NON_DEMO_ATHLETE_IN_OFFLINE_HTML", codes)
            self.assertIn("EMAIL_PATTERN_DETECTED", codes)

    # ------------------------------------------------------------------
    # V05: Frozen metric contracts, stiffness split & golden-curve parity
    # ------------------------------------------------------------------
    def test_v05_metric_contracts_stiffness_split_and_golden_curve_cross_entry_parity(self):
        cat = metric_contracts.export_metric_contract_catalog()
        self.assertGreaterEqual(cat["count"], 18)
        for cid in (
            "cmj_h_ft_cm", "cmj_h_imp_cm", "cmj_rsi_mod_ft", "cmj_rsi_mod_imp",
            "cmj_ecc_range_stiffness_n_m", "cmj_vald_stiffness_n_m",
            "dj30_rsi_ft", "dj30_rsi_jh", "cmj_braking_impulse_gross_ns",
            "cmj_braking_impulse_net_equal_bw_ns", "cmj_ecc_rfd_100_n_s", "cmj_edrfd_n_s_kg",
        ):
            c = metric_contracts.get_metric_contract(cid)
            self.assertIsNotNone(c, f"Missing contract {cid}")
            for req in ("unit", "movement", "phase", "window", "formula", "denominator", "sign_convention", "algorithm_version", "qc_gate"):
                self.assertTrue(c.get(req), f"{cid} missing {req}")

        # Exact kinematic verification from V05:
        #   (g=9.81, t_f=0.60) -> FT height = 9.81 * 0.36 / 8 * 100 = 44.145 cm (~44.15 cm)
        #   (v=2.80)           -> Imp-Mom height = 2.80^2 / (2 * 9.81) * 100 = 39.9592 cm (~39.96 cm)
        h_ft_expected = (G_ACCEL * (0.60 ** 2) / 8.0) * 100.0
        h_imp_expected = ((2.80 ** 2) / (2.0 * G_ACCEL)) * 100.0
        self.assertAlmostEqual(h_ft_expected, 44.145, places=3)
        self.assertAlmostEqual(h_imp_expected, 39.9592, places=3)

        # Build golden synthetic CMJ waveform with v_to=2.80 (imp ~39.96 cm) and verify parity across raw/partner/vendor/summary!
        wf_file, raw = _make_valid_cmj_waveform_file("golden.csv", bw_kg=75.0, cmj_h_cm=h_imp_expected, fs=1000, seed=7)
        raw_res = analyze_cmj_waveform(raw["fz_l"], raw["fz_r"], fs=1000, t_s=raw["t_s"])
        em = raw_res["extracted_metrics"]
        self.assertAlmostEqual(em["cmj_h_imp_cm"], h_imp_expected, delta=0.35)
        # Stiffness: project eccentric-range stiffness vs VALD v2.0 (Concentric PF / depth) MUST both exist & be distinct!
        self.assertIsNotNone(em["cmj_ecc_range_stiffness_n_m"])
        self.assertEqual(em["cmj_stiffness_n_m"], em["cmj_ecc_range_stiffness_n_m"])
        self.assertIsNotNone(em["cmj_vald_stiffness_n_m"])
        self.assertNotAlmostEqual(em["cmj_vald_stiffness_n_m"], em["cmj_ecc_range_stiffness_n_m"], delta=10.0)
        # Verify mRSI FT vs Imp-Mom strictly match their respective heights / TTT
        self.assertAlmostEqual(em["cmj_rsi_mod_imp"], (em["cmj_h_imp_cm"] / 100.0) / (em["cmj_ttt_ms"] / 1000.0), places=3)
        self.assertAlmostEqual(em["cmj_rsi_mod_ft"], (em["cmj_h_ft_cm"] / 100.0) / (em["cmj_ttt_ms"] / 1000.0), places=3)

        # Partner CSV ingestion on the exact same golden waveform
        partner_lines = ["time_s,fz_l_n,fz_r_n"]
        partner_lines.extend(f"{raw['t_s'][i]:.6f},{raw['fz_l'][i]:.3f},{raw['fz_r'][i]:.3f}" for i in range(raw["t_s"].size))
        partner_out = process_partner_csv("\n".join(partner_lines), filename="SYN_GOLD_CMJ_01.csv")
        p_pay = partner_out["athlete_sessions"][0]["workbench_payload"]
        self.assertAlmostEqual(p_pay["cmj_h_imp_cm"], em["cmj_h_imp_cm"], delta=0.35)
        self.assertAlmostEqual(p_pay["cmj_h_ft_cm"], em["cmj_h_ft_cm"], delta=0.35)
        self.assertIsNotNone(p_pay["cmj_vald_stiffness_n_m"])
        self.assertIsNotNone(p_pay["cmj_ecc_range_stiffness_n_m"])

        # Summary & Vendor Export parity + zero mixed EUR/mRSI
        sum_diag = run_full_diagnosis({
            "bw_kg": 75.0, "sex": "male", "cmj_protocol": "akimbo",
            "cmj_h_imp_cm": h_imp_expected, "cmj_h_ft_cm": h_ft_expected,
            "cmj_height_method": "impulse", "cmj_ttt_ms": 660.0,
            "sj_h_cm": 35.0, "sj_height_method": "ft",  # Mismatched method vs CMJ impulse -> EUR must be None!
            "cmj_vald_stiffness_n_m": em["cmj_vald_stiffness_n_m"],
            "cmj_ecc_range_stiffness_n_m": em["cmj_ecc_range_stiffness_n_m"],
            "cmj_stiffness_vendor_reported": 9100.0,
        })
        self.assertIsNone(sum_diag["derived"]["eur"])
        self.assertAlmostEqual(sum_diag["derived"]["cmj_rsi_mod_imp"], (h_imp_expected / 100.0) / 0.660, places=5)
        self.assertAlmostEqual(sum_diag["derived"]["cmj_rsi_mod_ft"], (h_ft_expected / 100.0) / 0.660, places=5)
        self.assertAlmostEqual(sum_diag["derived"]["rsi_mod"], sum_diag["derived"]["cmj_rsi_mod_imp"], places=5)
        self.assertEqual(sum_diag["derived"]["cmj_stiffness_vendor_reported"], 9100.0)

        vendor_csv = (
            "source_system,tenant_id,profile_id,session_id,test_id,trial_id,test_type,repetition,recorded_utc,metric_id,value,unit\n"
            f"vald_forcedecks,T1,P1,S1,TCMJ,TR1,CMJ,1,2026-05-09T01:00:00Z,BODY_WEIGHT,75,kg\n"
            f"vald_forcedecks,T1,P1,S1,TCMJ,TR1,CMJ,1,2026-05-09T01:00:00Z,JUMP_HEIGHT_IMP_MOM,{h_imp_expected:.4f},cm\n"
            f"vald_forcedecks,T1,P1,S1,TCMJ,TR1,CMJ,1,2026-05-09T01:00:00Z,JUMP_HEIGHT_FLIGHT_TIME,{h_ft_expected:.4f},cm\n"
            f"vald_forcedecks,T1,P1,S1,TCMJ,TR1,CMJ,1,2026-05-09T01:00:00Z,CONTRACTION_TIME,660,ms\n"
            f"vald_forcedecks,T1,P1,S1,TCMJ,TR1,CMJ,1,2026-05-09T01:00:00Z,CMJ_STIFFNESS,9100,N/m\n"
        )
        v_pay = vea.parse_export([{"name": "v.csv", "text": vendor_csv}])["sessions"][0]["payload"]
        v_diag = run_full_diagnosis(v_pay)
        self.assertAlmostEqual(v_diag["derived"]["cmj_rsi_mod_imp"], sum_diag["derived"]["cmj_rsi_mod_imp"], places=4)
        self.assertAlmostEqual(v_diag["derived"]["cmj_rsi_mod_ft"], sum_diag["derived"]["cmj_rsi_mod_ft"], places=4)
        self.assertEqual(v_diag["derived"]["cmj_stiffness_vendor_reported"], 9100.0)

    # ------------------------------------------------------------------
    # V06: Protocol comparability key & synthetic boundary QC rejections
    # ------------------------------------------------------------------
    def test_v06_protocol_comparability_key_and_qc_asymmetry_boundaries(self):
        base = {
            "cmj_protocol": "akimbo", "cmj_protocol_explicit": True,
            "cmj_height_method": "impulse", "external_load_kg": 0.0,
            "mass_basis": "body_mass", "force_caliber": "total",
            "box_height_cm": 30.0, "device_model": "vald_forcedecks",
            "algorithm_version": "fp-sig-v2",
        }
        # 1. Unknown/unspecified protocol vs explicit akimbo -> suspended!
        ok_unspec, r_unspec = history_filter.is_metric_history_comparable(
            "cmj_h_cm", {"cmj_height_method": "impulse"}, base
        )
        self.assertFalse(ok_unspec)
        self.assertEqual(r_unspec, "PROTOCOL_UNSPECIFIED_VS_EXPLICIT")

        ok_exp_unspec, r_exp_unspec = history_filter.is_metric_history_comparable(
            "cmj_h_cm", {**base, "cmj_protocol": "unspecified", "cmj_protocol_explicit": False}, base
        )
        self.assertFalse(ok_exp_unspec)
        self.assertEqual(r_exp_unspec, "PROTOCOL_UNSPECIFIED_VS_EXPLICIT")

        # 2. External load, mass basis, force caliber, box height, device, algorithm version mismatches -> all suspended!
        for diff, expected_code in (
            ({"external_load_kg": 20.0}, "EXTERNAL_LOAD_MISMATCH"),
            ({"mass_basis": "system_mass"}, "MASS_BASIS_MISMATCH"),
            ({"force_caliber": "net"}, "FORCE_CALIBER_MISMATCH"),
            ({"box_height_cm": 45.0}, "BOX_HEIGHT_MISMATCH"),
            ({"device_model": "hawkin_dynamics"}, "DEVICE_MISMATCH"),
            ({"algorithm_version": "fp-sig-v3"}, "ALGORITHM_VERSION_MISMATCH"),
        ):
            ok, reason = history_filter.is_metric_history_comparable("cmj_h_cm", {**base, **diff}, base)
            self.assertFalse(ok, f"Expected mismatch for {diff}")
            self.assertEqual(reason, expected_code)

        # 3. Bilateral asymmetry protection: both-zero, negative, low-denominator, signed + LSI + plate-swap semantics
        bz = compute_bilateral_asymmetry(0.0, 0.0)
        self.assertEqual(bz["status"], "invalid")
        self.assertEqual(bz["reason"], "BOTH_ZERO")
        self.assertIsNone(bz["asym_pct"])

        neg = compute_bilateral_asymmetry(-50.0, 400.0)
        self.assertEqual(neg["status"], "invalid")
        self.assertEqual(neg["reason"], "NEGATIVE_VALUE")

        low_d = compute_bilateral_asymmetry(2.0, 1.5, min_denominator=10.0)
        self.assertEqual(low_d["status"], "invalid")
        self.assertEqual(low_d["reason"], "LOW_DENOMINATOR")

        valid_asym = compute_bilateral_asymmetry(
            1000.0, 900.0, plate_side_left="R", plate_side_right="L", action_limb_left="L", action_limb_right="R"
        )
        self.assertEqual(valid_asym["status"], "valid")
        self.assertAlmostEqual(valid_asym["signed_asym_pct"], 10.0, places=5)
        self.assertAlmostEqual(valid_asym["lsi_pct"] + valid_asym["asym_pct"], 100.0, places=6)
        self.assertEqual(valid_asym["dominant_side"], "L")
        self.assertTrue(valid_asym["plate_semantics"]["plate_swapped"])

        # 4. Synthetic IMTP pre-tension and countermovement dip rejection
        fs = 1000
        bw_n = 75.0 * G_ACCEL
        clean_imtp = np.concatenate([np.full(1000, bw_n), np.linspace(bw_n, 2600.0, 500), np.full(1000, 2600.0)])
        self.assertTrue(check_imtp_pretension(clean_imtp, fs, bw_n)["valid"])

        pretension_imtp = np.concatenate([np.full(500, bw_n), np.full(500, bw_n + 110.0), np.linspace(bw_n + 110.0, 2600.0, 500)])
        res_pt = check_imtp_pretension(pretension_imtp, fs, bw_n)
        self.assertFalse(res_pt["valid"])
        self.assertEqual(res_pt["reason"], "IMTP_PRETENSION_EXCESSIVE")

        dip_imtp = np.concatenate([np.full(700, bw_n), np.full(300, bw_n - 90.0), np.linspace(bw_n, 2600.0, 500)])
        res_dip = check_imtp_pretension(dip_imtp, fs, bw_n)
        self.assertFalse(res_dip["valid"])
        self.assertEqual(res_dip["reason"], "IMTP_COUNTERMOVEMENT_DIP")

        # 5. Fake SJ with pre-dip > 5% BW -> sj_cheat_flag=True
        _, raw_cmj = _make_valid_cmj_waveform_file("fake_sj.csv", bw_kg=75.0, cmj_h_cm=38.0)
        sj_res = analyze_cmj_waveform(raw_cmj["fz_l"], raw_cmj["fz_r"], fs=1000, test_type="SJ", t_s=raw_cmj["t_s"])
        self.assertTrue(sj_res["dirty_data_checks"]["sj_cheat_flag"])

    # ------------------------------------------------------------------
    # V07: Frozen historical snapshots v2 vs recalculation & pilot immutability
    # ------------------------------------------------------------------
    def test_v07_frozen_snapshot_immutability_pilot_stability_and_legacy_v1_markers(self):
        with tempfile.TemporaryDirectory() as root:
            db_path = Path(root) / "v07.db"
            svc = WorkbenchService(db_path)

            # Ingest session with sex omitted ("unknown") so sex-dependent benchmarks are ungraded at ingest time
            ing = svc.ingest_summary({
                "athlete_id": "SNAP_ATH", "athlete_name": "合成快照队员",
                "bw_kg": 75.0, "cmj_h_cm": 43.0, "cmj_height_method": "impulse",
                "cmj_ttt_ms": 740.0, "tts_30_ms": 1420.0, "test_date": "2026-06-10",
            })
            sid = ing["session_id"]
            svc.enroll_pilot_session({
                "pilot_id": "P_SNAP", "athlete_id": "SNAP_ATH", "session_id": sid,
                "arm": "assisted_workflow", "pilot_round": 1,
            })
            svc.record_pilot_review({
                "pilot_id": "P_SNAP", "athlete_id": "SNAP_ATH", "session_id": sid,
                "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "full_sample",
                "needs_review": True, "conclusion_code": "CONFIRM_QC_ISSUE", "reason_codes": ["LANDING_TTS_CHECK"],
            })

            snap_before = svc.get_athlete_analysis("SNAP_ATH", session_id=sid, view_mode="snapshot")
            pilot_before = svc.export_pilot_evaluation("P_SNAP", salt="fixed-snap-salt-2026")
            self.assertTrue(snap_before["snapshot_meta"]["is_frozen_top_level"])
            self.assertEqual(snap_before["diagnosis"]["normalized_input"]["sex"], "unknown")
            cmj_grade_before = next(
                b["grade"] for b in snap_before["diagnosis"]["standards"]["tier_benchmarks"] if b["key"] == "cmj_h_cm"
            )
            self.assertEqual(cmj_grade_before, "ungraded_missing_sex")

            # Mutate athlete profile later (set sex="male") AND backfill an earlier session!
            svc.db.upsert_athlete({
                "id": "SNAP_ATH", "name": "合成快照队员", "sex": "male",
                "sport_position": "basketball_guard", "team": "合成队",
            })
            svc.ingest_summary({
                "athlete_id": "SNAP_ATH", "athlete_name": "合成快照队员",
                "bw_kg": 75.0, "cmj_h_cm": 52.0, "cmj_height_method": "impulse",
                "cmj_ttt_ms": 620.0, "baseline_session": True, "test_date": "2026-06-01", "sex": "male",
            })

            # Recalculate view reflects new profile & backfilled baseline with explicit drift badge!
            recalc_after = svc.get_athlete_analysis("SNAP_ATH", session_id=sid, view_mode="recalculate")
            self.assertEqual(recalc_after["diagnosis"]["normalized_input"]["sex"], "male")
            cmj_grade_recalc = next(
                b["grade"] for b in recalc_after["diagnosis"]["standards"]["tier_benchmarks"] if b["key"] == "cmj_h_cm"
            )
            self.assertNotEqual(cmj_grade_recalc, "ungraded_missing_sex")
            self.assertTrue(recalc_after["snapshot_meta"]["differs_from_snapshot"])
            self.assertIn("当前规则重算", recalc_after["snapshot_meta"]["version_badge"])

            # Snapshot view MUST stay frozen at top level (sex still unknown, grade still ungraded_missing_sex)!
            snap_after = svc.get_athlete_analysis("SNAP_ATH", session_id=sid, view_mode="snapshot")
            self.assertEqual(snap_after["diagnosis"]["normalized_input"]["sex"], "unknown")
            cmj_grade_snap = next(
                b["grade"] for b in snap_after["diagnosis"]["standards"]["tier_benchmarks"] if b["key"] == "cmj_h_cm"
            )
            self.assertEqual(cmj_grade_snap, "ungraded_missing_sex")
            self.assertTrue(snap_after["snapshot_meta"]["differs_from_recalculation"])

            # Pilot export MUST remain invariant after athlete profile edit & historical backfill!
            pilot_after = svc.export_pilot_evaluation("P_SNAP", salt="fixed-snap-salt-2026")
            self.assertEqual(pilot_before["rows"][0]["system_alert"], pilot_after["rows"][0]["system_alert"])
            self.assertEqual(pilot_before["rows"][0]["alert_reason_codes"], pilot_after["rows"][0]["alert_reason_codes"])
            self.assertEqual(pilot_after["rows"][0]["snapshot_mode"], "frozen_snapshot")

            # Legacy v1 snapshot compatibility: explicit missing_fields & zero silent mixing of recalculated data
            conn = sqlite3.connect(db_path)
            legacy_v1_snap = {
                "captured_at": "2026-01-01T10:00:00",
                "rule_version": "legacy-v1",
                "standards_version": "legacy-std",
                "tier": {"tier": "L3"},
                "readiness": {"light": "GREEN"},
                "derived_key_metrics": {"cmj_h_cm": 43.0},
            }
            conn.execute(
                "UPDATE test_sessions SET analysis_snapshot_json = ? WHERE id = ?",
                (json.dumps(legacy_v1_snap), sid),
            )
            conn.commit()
            conn.close()
            v1_view = svc.get_athlete_analysis("SNAP_ATH", session_id=sid, view_mode="snapshot")
            self.assertTrue(v1_view["snapshot_meta"]["is_partial_legacy_snapshot"])
            self.assertIn("frozen_diagnosis", v1_view["snapshot_meta"]["missing_fields"])
            self.assertTrue(v1_view["diagnosis"].get("snapshot_partial_legacy"))
            self.assertEqual(v1_view["diagnosis"]["readiness"]["light"], "GREEN")


if __name__ == "__main__":
    unittest.main()

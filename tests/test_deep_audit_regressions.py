"""Adversarial deep-audit regression suite (v4.1) covering Layers 1–4 white-box & Codex fixes."""
from __future__ import annotations

import base64
import io
import json
import math
import sys
import tempfile
import threading
import unittest
import zipfile
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np

from app.backend import group_csv, measurement_ratios, standards
from app.backend.biomechanics_engine import run_full_diagnosis
from app.backend.coach import coach_brief
from app.backend.coach_guidance import comparisons
from app.backend.cross_inference import diagnose
from app.backend.database import WorkbenchDB
from app.backend.metrics import G, Trial
from app.backend.partner_csv import (
    _segmented_rfd,
    align_dual_plate_streams,
    parse_partner_csv,
    process_partner_csv,
)
from app.backend.prescription_engine import generate_prescription_diff
from app.backend.progress_report import build_progress_report
from app.backend.report_exporter import (
    generate_printable_html_report,
    generate_squad_leaderboard_html,
)
from app.backend.server import WorkbenchService, make_handler
from app.backend.signal_core import (
    compute_bilateral_asymmetry,
    compute_tts_stability,
    cumulative_integrate,
    detect_opposite_plate_touch,
    integrate_series,
)
from app.backend.waveform_engine import analyze_cmj_waveform
from test_coach import FORBIDDEN_JARGON


def _synth_dual_cmj_csv(
    *,
    athlete_id: str = "ATH_FEM_01",
    athlete_name: str = "周雅琴",
    sex: str = "女",
    team: str = "省田径短跨组",
    sport_position: str = "sprint_hurdles",
    test_date: str = "2026-12-20",
    mass_kg: float = 60.0,
    fs: int = 1000,
    mixed_time_units: bool = False,
) -> str:
    """Build a realistic dual-plate CMJ CSV with optional mixed ms/s time columns."""
    bw = mass_kg * G
    n_stand = int(0.85 * fs)
    n_ecc = int(0.30 * fs)
    n_con = int(0.25 * fs)
    n_flight = int(0.50 * fs)
    n_land = int(0.70 * fs)

    stand = np.full(n_stand, bw, dtype=float)
    ecc = bw - 0.50 * bw * np.sin(np.pi * np.linspace(0, 1, n_ecc))
    ecc[int(0.55 * n_ecc) :] = bw + 0.70 * bw * np.sin(0.5 * np.pi * np.linspace(0, 1, n_ecc - int(0.55 * n_ecc)))
    con = bw + 1.35 * bw * np.sin(np.pi * np.linspace(0, 1, n_con))
    con[-1] = 8.0
    flight = np.zeros(n_flight, dtype=float)
    t_l = np.linspace(0, n_land / fs, n_land)
    land = bw + 1.9 * bw * np.exp(-t_l / 0.05) * np.sin(2 * math.pi * 6.5 * t_l)
    land[int(0.22 * fs) :] = bw

    tot = np.concatenate([stand, ecc, con, flight, land])
    fl = 0.51 * tot
    fr = 0.49 * tot
    lines = [
        f"# athlete_id={athlete_id}",
        f"# athlete_name={athlete_name}",
        f"# sex={sex}",
        f"# team={team}",
        f"# sport_position={sport_position}",
        f"# test_date={test_date}",
        "# test_time=09:42:18",
        "# test_type=CMJ",
    ]
    if mixed_time_units:
        lines.append("time_left_ms,fz_left_n,time_right_s,fz_right_n")
        for i in range(tot.size):
            t_s = i / fs
            lines.append(f"{t_s * 1000.0:.3f},{fl[i]:.2f},{t_s:.6f},{fr[i]:.2f}")
    else:
        lines.append("time_s,fz_left_n,fz_right_n")
        for i in range(tot.size):
            t_s = i / fs
            lines.append(f"{t_s:.6f},{fl[i]:.2f},{fr[i]:.2f}")
    return "\n".join(lines)


class TestLayer1SignalAndPartnerIngestion(unittest.TestCase):
    def test_signal_core_overflow_monotonicity_and_tts_dropout_guards(self):
        # 1. Max-scaled bilateral asymmetry avoids float64 overflow near 1e200
        res = compute_bilateral_asymmetry(1.5e200, 1.0e200)
        self.assertIsNotNone(res["asym_pct"])
        self.assertAlmostEqual(res["asym_pct"], 33.33, places=1)
        self.assertGreater(res["signed_asym_pct"], 0.0)
        self.assertAlmostEqual(res["lsi_pct"] + res["asym_pct"], 100.0, places=3)

        # 2. Non-monotonic or NaN arrays raise ValueError in integration helpers
        with self.assertRaises(ValueError):
            integrate_series(np.array([1.0, float("nan"), 2.0]), dt=0.001)
        with self.assertRaises(ValueError):
            integrate_series(np.array([1.0, 2.0, 3.0]), t_s=np.array([0.0, 0.02, 0.01]))
        with self.assertRaises(ValueError):
            cumulative_integrate(np.array([1.0, 2.0, 3.0]), t_s=np.array([0.0, 0.03, 0.02]))

        # 3. TTS stability rejects interior packet-dropout holes disguised as a 500 ms hold
        bw_n = 700.0
        t_gapped = np.concatenate([
            np.linspace(0.00, 0.05, 10),
            np.linspace(0.55, 0.65, 11),
        ])
        fz_steady = np.full(t_gapped.size, bw_n, dtype=float)
        idx_bad, tts_bad_s, _ = compute_tts_stability(fz_steady, bw_n, fs=200.0, t_s=t_gapped)
        self.assertIsNone(idx_bad)
        self.assertIsNone(tts_bad_s)

        # Contiguous 200 Hz stream over 0.65 s stabilizes immediately at t=0
        t_good = np.arange(0, 140) / 200.0
        idx_good, tts_good_s, _ = compute_tts_stability(np.full(t_good.size, bw_n), bw_n, fs=200.0, t_s=t_good)
        self.assertEqual(idx_good, 0)
        self.assertEqual(tts_good_s, 0.0)

        # 4. Inclusive end_idx in detect_opposite_plate_touch catches boundary contact
        free_sig = np.zeros(100, dtype=float)
        free_sig[37:41] = 120.0  # 4 samples covering indices 37..40 inclusive
        self.assertTrue(detect_opposite_plate_touch(free_sig, start_idx=10, end_idx=40, ref_bw_n=700.0, fs=200.0))

    def test_partner_csv_utf16_bom_mixed_units_preamble_and_sex_preservation(self):
        csv_text = _synth_dual_cmj_csv(mixed_time_units=True)
        raw_utf16 = csv_text.encode("utf-16")
        res = process_partner_csv(raw_utf16, filename="周雅琴_CMJ_20261220.csv")
        self.assertEqual(len(res["athlete_sessions"]), 1)
        sess = res["athlete_sessions"][0]
        self.assertEqual(sess["athlete_id"], "ATH_FEM_01")
        self.assertEqual(sess["trials"][0]["test_time"], "09:42:18")
        wp = sess["workbench_payload"]
        self.assertEqual(standards.normalize_sex(wp["sex"]), "female")
        self.assertEqual(wp["team"], "省田径短跨组")
        self.assertEqual(wp["sport_position"], "sprint_hurdles")
        self.assertGreater(wp["cmj_h_cm"], 15.0)

        # Verify run_full_diagnosis resolves female benchmarks directly from workbench_payload
        diag = run_full_diagnosis(wp)
        self.assertEqual(diag["normalized_input"]["sex"], "female")

    def test_align_dual_plate_unix_epoch_and_segmented_rfd_dropout(self):
        # Unix epoch (~1.797e9 s) previously tripped default rtol=1e-5 (17,970 s tolerance!)
        # With a 0.4 ms sub-sample phase shift on a 1 ms grid, rtol=0.0 forces true linear interpolation!
        base_epoch = 1797750000.0
        tl = base_epoch + np.arange(100) * 0.001
        tr = tl + 0.0004
        fl = np.full(100, 350.0)
        fr = 300.0 + 1000.0 * (tr - base_epoch)  # 1 N/ms ramp
        al = align_dual_plate_streams(tl, fl, tr, fr)
        self.assertTrue(al["alignment"]["interpolated_right"])
        # First valid overlap point is tl[1] = base_epoch + 0.001 s, where fr(t) == 301.0 N
        self.assertAlmostEqual(float(al["fz_right"][0]), 301.0, places=3)

        # _segmented_rfd rejects windows spanning a packet dropout hole > 2.5/fs
        t_hole = np.array([0.0, 0.01, 0.02, 0.09, 0.11, 0.16], dtype=float)
        f_hole = np.array([500.0, 600.0, 700.0, 1400.0, 1600.0, 2000.0], dtype=float)
        rfd_hole = _segmented_rfd(f_hole, 0, len(f_hole) - 1, fs=100.0, t_s=t_hole)
        self.assertIsNone(rfd_hole["rfd_0_50_n_s"])
        self.assertIsNone(rfd_hole["rfd_0_100_n_s"])

    def test_dj_box_height_separation_and_group_archive_macosx_filtering(self):
        lines = ["athlete_id,test_date,test_type,trial_index,time_s,fz_left_n,fz_right_n"]
        for tt in ("DJ30", "DJ45"):
            for i in range(60):
                lines.append(f"ATH_BOX,2026-12-20,{tt},1,{i * 0.005:.4f},320.0,320.0")
        parsed = parse_partner_csv("\n".join(lines))
        self.assertEqual(parsed["trial_count"], 2)
        drops = sorted(t["drop_cm"] for t in parsed["trials"])
        self.assertEqual(drops, [30.0, 45.0])

        # Group archive ignores __MACOSX and ._* resource forks
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("__MACOSX/._trial.csv", b"\x00\x05\x16\x07macosx_appledouble")
            zf.writestr("._hidden.csv", b"\x00\x05\x16\x07appledouble")
            zf.writestr("valid.csv", _synth_dual_cmj_csv().encode("utf-8"))
        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
        extracted = group_csv.from_archive(encoded)
        self.assertEqual([f["name"] for f in extracted], ["valid.csv"])

    def test_metrics_trial_bool_rejection_implied_drop_and_cross_inference_guards(self):
        # Boolean disguised as int must be rejected by Trial
        with self.assertRaises(ValueError):
            Trial({
                "slot": "DL-CMJ",
                "fs": 1000,
                "massKg": True,
                "Fz": [700.0] * 400,
            })

        # Implied DJ45 box height from slot without explicit dropCm
        fz = [0.0] * 120 + [1800.0] * 95 + [0.0] * 210 + [750.0] * 250
        tr_dj45 = Trial({
            "slot": "DJ45",
            "massKg": 75.0,
            "fs": 500,
            "Fz": fz,
        })
        self.assertEqual(tr_dj45.drop, 45.0)

        # Cross-inference rejects empty trial list cleanly
        with self.assertRaises(ValueError):
            diagnose([])

    def test_waveform_engine_closed_flight_and_sampling_rate_guards(self):
        # Flat trace without takeoff raises ValueError rather than misdetecting index 0
        with self.assertRaises(ValueError):
            analyze_cmj_waveform(np.full(1500, 350.0), np.full(1500, 350.0), fs=1000, test_type="CMJ")

        # Sampling rate < 50 Hz or unsupported test_type raises ValueError
        with self.assertRaises(ValueError):
            analyze_cmj_waveform(np.full(200, 350.0), np.full(200, 350.0), fs=20, test_type="CMJ")
        with self.assertRaises(ValueError):
            analyze_cmj_waveform(np.full(1500, 350.0), np.full(1500, 350.0), fs=1000, test_type="IMTP")


class TestLayer2And3BiomechanicsStandardsAndCoach(unittest.TestCase):
    def test_normalize_sex_and_sandbox_mrsi_override_consistency(self):
        self.assertEqual(standards.normalize_sex("女性"), "female")
        self.assertEqual(standards.normalize_sex("Woman"), "female")
        self.assertEqual(standards.normalize_sex("男"), "male")

        diag_base = run_full_diagnosis({
            "bw_kg": 75.0,
            "cmj_h_cm": 42.0,
            "cmj_h_ft_cm": 42.0,
            "cmj_ttt_ms": 700.0,
        })
        diag_up = run_full_diagnosis({
            "bw_kg": 75.0,
            "cmj_h_cm": 56.0,
            "cmj_h_ft_cm": 42.0,
            "cmj_ttt_ms": 700.0,
        })
        self.assertAlmostEqual(diag_base["derived"]["rsi_mod"], 0.60, places=2)
        self.assertAlmostEqual(diag_up["derived"]["rsi_mod"], 0.80, places=2)

    def test_eur_balanced_zscore_a01_guard_and_stale_ratio_clearing(self):
        # Balanced EUR (~1.175) must score higher longitudinal Z than hyper-skewed EUR (1.40, dead-stop deficit)
        hist = [
            {"eur": 1.14, "cmj_protocol": "akimbo", "cmj_height_method": "impulse", "sj_height_method": "impulse", "test_date": "2026-11-01"},
            {"eur": 1.18, "cmj_protocol": "akimbo", "cmj_height_method": "impulse", "sj_height_method": "impulse", "test_date": "2026-11-08"},
            {"eur": 1.23, "cmj_protocol": "akimbo", "cmj_height_method": "impulse", "sj_height_method": "impulse", "test_date": "2026-11-15"},
        ]
        d_bal_h = run_full_diagnosis(
            {"sex": "male", "bw_kg": 78, "cmj_h_cm": 47.0, "cmj_height_method": "impulse", "sj_h_cm": 40.0, "sj_height_method": "impulse"},
            history_sessions=hist,
        )
        d_high_h = run_full_diagnosis(
            {"sex": "male", "bw_kg": 78, "cmj_h_cm": 56.0, "cmj_height_method": "impulse", "sj_h_cm": 40.0, "sj_height_method": "impulse"},
            history_sessions=hist,
        )
        zb = next(x["z_score"] for x in d_bal_h["z_profile"]["items"] if x["key"] == "eur")
        zh = next(x["z_score"] for x in d_high_h["z_profile"]["items"] if x["key"] == "eur")
        self.assertIsNotNone(zb)
        self.assertIsNotNone(zh)
        self.assertGreater(zb, zh)

        # Static barbell + IMTP alone without any jump data must NOT classify as A01 all-round hexagonal elite
        d_static_only = run_full_diagnosis({
            "bw_kg": 80.0,
            "imtp_pf_bw": 5.1,
            "sq_1rm": 180.0,
            "dl_1rm": 210.0,
        })
        self.assertNotEqual(d_static_only["archetype"]["code"], "A01")

        # Stale derived ratio fields are cleared if source inputs are absent
        norm_clean = {"bw_kg": 75.0, "bw_n": 75.0 * G, "cmj_protocol": "akimbo"}
        derived_dirty = {"arm_gain": 9.9, "sl_cmj_lsi_pct": 88.0, "dj45_rsi": 2.4}
        measurement_ratios.calculate(norm_clean, derived_dirty, {"bw_kg": 75.0})
        self.assertNotIn("arm_gain", derived_dirty)
        self.assertNotIn("sl_cmj_lsi_pct", derived_dirty)
        self.assertNotIn("dj45_rsi", derived_dirty)

    def test_female_prescription_slots_and_rejected_rule_reversion(self):
        # Female athlete with 4.15 BW IMTP (> 4.05 female elite) + low RFDI triggers P1_IGNITION_RFD
        diag_fem = run_full_diagnosis({
            "sex": "female",
            "bw_kg": 60.0,
            "imtp_pf_bw": 4.15,
            "imtp_f250_n": 4.15 * 60.0 * G * 0.62,  # RFDI_250 = 62% (< 78% female cutoff)
            "cmj_h_cm": 35.0,
            "sj_h_cm": 31.0,
            "dj30_ct_ms": 225.0,
            "dj30_rsi_ft": 1.60,
        })
        presc = generate_prescription_diff(diag_fem)
        rule_ids = [r["rule_id"] for r in presc["diff_cards"]]
        self.assertIn("P1_IGNITION_RFD", rule_ids)

        # Rejecting P3_ASYM_WARN_COMP reverts its S2_UNILAT & ratio overrides
        diag_asym = run_full_diagnosis({
            "sex": "male",
            "bw_kg": 78.0,
            "sq_1rm": 150.0,
            "cmj_h_cm": 44.0,
            "sj_h_cm": 39.0,
            "sldj_l_h_cm": 22.0,
            "sldj_l_ct_ms": 220.0,
            "sldj_r_h_cm": 19.5,
            "sldj_r_ct_ms": 230.0,
        })
        p_pending = generate_prescription_diff(diag_asym)
        p_accept = generate_prescription_diff(
            diag_asym,
            coach_decisions={"P3_ASYM_WARN_COMP": {"status": "accepted"}},
        )
        p_reject = generate_prescription_diff(
            diag_asym,
            coach_decisions={"P3_ASYM_WARN_COMP": {"status": "rejected"}},
        )
        self.assertTrue(any(r["rule_id"] == "P3_ASYM_WARN_COMP" for r in p_pending["diff_cards"]))
        s2_pend_prop = next(s for s in p_pending["proposed_weekly_plan"] if s["id"] == "S2_UNILAT")
        s2_pend_conf = next(s for s in p_pending["final_weekly_plan"] if s["id"] == "S2_UNILAT")
        s2_acc = next(s for s in p_accept["final_weekly_plan"] if s["id"] == "S2_UNILAT")
        s2_rej = next(s for s in p_reject["final_weekly_plan"] if s["id"] == "S2_UNILAT")
        self.assertIn("+1组", s2_pend_prop.get("override_note", ""))
        self.assertNotIn("+1组", s2_pend_conf.get("override_note", ""))
        self.assertIn("+1组", s2_acc.get("override_note", ""))
        self.assertNotIn("+1组", s2_rej.get("override_note", ""))

    def test_high_eur_coach_guidance_and_progress_jargon_free(self):
        # High EUR (> 1.30) must recommend static starting-strength drills with zero forbidden jargon
        diag_high_eur = run_full_diagnosis({
            "sex": "male",
            "bw_kg": 76.0,
            "cmj_h_cm": 48.5,
            "cmj_height_method": "impulse",
            "sj_h_cm": 35.5,  # EUR = 1.37 > 1.30
            "sj_height_method": "impulse",
        })
        brief = coach_brief(diag_high_eur)
        blob = json.dumps(brief, ensure_ascii=False)
        self.assertIsNone(FORBIDDEN_JARGON.search(blob), f"Forbidden jargon leaked: {FORBIDDEN_JARGON.search(blob)}")
        self.assertIn("静止启动", blob)

        # comparisons() finds the latest compatible historical session sharing >= 1 metric
        cur_diag = run_full_diagnosis({"bw_kg": 75.0, "cmj_h_cm": 45.0, "test_date": "2026-12-20"})
        cmp_res = comparisons(
            cur_diag["derived"],
            cur_diag["normalized_input"],
            [
                {
                    "test_date": "2026-12-01",
                    "cmj_protocol": "akimbo",
                    "cmj_height_method": "unspecified",
                    "cmj_h_cm": 42.0,
                },
                {
                    "test_date": "2026-12-10",
                    "cmj_protocol": "akimbo",
                    "cmj_height_method": "unspecified",
                    "sq_rel": 2.0,  # No CMJ shared with current visit!
                },
            ],
        )
        self.assertEqual(cmp_res["date"], "2026-12-01")

        # Progress report with single-leg CMJ protocol remains 100% jargon-free
        r1 = {"session_id": "S1", "test_date": "2026-12-01", "sex": "female", "cmj_protocol": "single", "cmj_height_method": "impulse", "cmj_h_cm": 21.0}
        r2 = {"session_id": "S2", "test_date": "2026-12-15", "sex": "female", "cmj_protocol": "single", "cmj_height_method": "impulse", "cmj_h_cm": 22.8}
        prog = build_progress_report({"id": "AF1", "name": "李敏", "sex": "female"}, [r1, r2])
        p_blob = json.dumps(prog, ensure_ascii=False)
        self.assertIn("单脚下蹲跳", p_blob)
        self.assertIsNone(FORBIDDEN_JARGON.search(p_blob))

    def test_report_exporter_clean_unmeasured_and_amber_badge(self):
        diag_sparse = run_full_diagnosis({"bw_kg": 72.0, "cmj_h_cm": 41.0, "test_date": "2026-12-20"})
        presc_sparse = generate_prescription_diff(diag_sparse)
        html = generate_printable_html_report(
            {"id": "A_SP", "name": "测试队员", "sex": "male", "team": "测试队", "sport_position": "general"},
            diag_sparse,
            presc_sparse,
        )
        self.assertNotIn("未测 BW", html)
        self.assertNotIn("未测 ms", html)
        self.assertNotIn("未测 %", html)

        squad_html = generate_squad_leaderboard_html({
            "summary": {
                "total_athletes": 1,
                "red_veto_count": 0,
                "amber_fatigue_count": 1,
                "green_ready_count": 0,
            },
            "roster": [
                {
                    "athlete": {
                        "id": "A_AMB",
                        "name": "黄灯队员",
                        "jersey": "09",
                        "sport_position": "basketball_guard",
                    },
                    "test_date": "2026-12-20",
                    "readiness": {"light": "AMBER"},
                    "coach_tags": {"regular": {"primary": "hold"}},
                    "key_metrics": {
                        "bw_kg": 76.0,
                        "rsi_mod": 0.61,
                        "dj30_rsi_ft": 1.85,
                        "imtp_rel": 4.20,
                        "imtp_is_proxy": False,
                        "ila_rsi_pct": None,
                        "tts_30_ms": 1020,
                    },
                }
            ],
        })
        self.assertIn("需复核控量", squad_html)
        self.assertIn("暂缓高冲击", squad_html)


class TestLayer4DatabaseAndServerHardening(unittest.TestCase):
    def test_database_partial_upsert_corrupt_json_isolation_and_delete_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = WorkbenchDB(Path(tmp) / "audit_test.db")
            db.upsert_athlete({
                "id": "ATH_DB1",
                "name": "林悦",
                "jersey": "16",
                "sex": "female",
                "sport_position": "volleyball",
                "team": "省女排一队",
                "profile_tag": "主力副攻",
                "notes": "膝关节历史无伤",
            })
            # Partial upsert omitting sex/team/jersey/notes must NOT clobber existing columns
            db.upsert_athlete({"id": "ATH_DB1", "name": "林悦"})
            ath = db.get_athlete("ATH_DB1")
            self.assertEqual(ath["sex"], "female")
            self.assertEqual(ath["sport_position"], "volleyball")
            self.assertEqual(ath["team"], "省女排一队")
            self.assertEqual(ath["jersey"], "16")
            self.assertEqual(ath["profile_tag"], "主力副攻")
            self.assertEqual(ath["notes"], "膝关节历史无伤")

            sid1 = db.add_session("ATH_DB1", "2026-12-10", "A", "L2", {"bw_kg": 70.0, "cmj_h_cm": 36.0})
            sid2 = db.add_session("ATH_DB1", "2026-12-18", "A", "L2", {"bw_kg": 70.0, "cmj_h_cm": 37.5})
            db.save_coach_decision("ATH_DB1", sid1, "P3_ASYM_WARN_COMP", "accepted", "ok")
            db.log_plan_sync("ATH_DB1", sid1, {"ok": True})

            # Corrupt sid2's JSON directly in SQLite; get_sessions fault-isolates sid2 without crashing,
            # and WorkbenchService._usable_sessions filters out the corrupt row while keeping sid1
            with db._conn() as conn:
                conn.execute("UPDATE test_sessions SET payload_json = '{corrupt' WHERE id = ?", (sid2,))
            sessions = db.get_sessions("ATH_DB1")
            by_id = {s["id"]: s for s in sessions}
            self.assertEqual(by_id[sid1]["payload"]["cmj_h_cm"], 36.0)
            self.assertEqual(by_id[sid2]["payload"], {})
            svc_chk = WorkbenchService(db_path=Path(tmp) / "audit_test.db")
            usable, skipped = svc_chk._usable_sessions("ATH_DB1")
            self.assertEqual([s["id"] for s in usable], [sid1])
            self.assertEqual(skipped, 1)

            # Deleting sid1 must remove its override_feedback and plan_sync_log rows
            self.assertTrue(db.delete_session("ATH_DB1", sid1))
            with db._conn() as conn:
                cnt_fb = conn.execute("SELECT COUNT(*) FROM override_feedback WHERE session_id = ?", (sid1,)).fetchone()[0]
                cnt_ps = conn.execute("SELECT COUNT(*) FROM plan_sync_log WHERE session_id = ?", (sid1,)).fetchone()[0]
            self.assertEqual(cnt_fb, 0)
            self.assertEqual(cnt_ps, 0)

    def test_server_female_inheritance_chinese_csv_historical_export_and_422_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(db_path=Path(tmp) / "svc_test.db")

            # 1. Chinese CSV headers including 性别=女
            cn_csv = "\n".join([
                "编号,姓名,性别,队伍,测试日期,体重,下蹲跳高度,静蹲跳高度,全力上拉峰值",
                "FEM_CN,赵欣怡,女,女篮青年队,2026-12-01,65.0,36.5,32.0,3.95",
                "FEM_CN,赵欣怡,女,女篮青年队,2026-12-15,65.0,39.2,34.8,4.12",
            ])
            ing = svc.ingest_csv_batch(cn_csv, deduplicate=True)
            self.assertEqual(ing["imported"], 2)
            ing_dup = svc.ingest_csv_batch(cn_csv, deduplicate=True)
            self.assertEqual(ing_dup["skipped_duplicates"], 2)
            self.assertTrue(all(r.get("duplicate") and r.get("session_id") for r in ing_dup["rows"]))

            # 2. Athlete analysis preserves female standards across historical & latest sessions
            sessions = svc.db.get_sessions("FEM_CN")
            self.assertEqual(len(sessions), 2)
            old_sid = sessions[0]["id"]

            ana_latest = svc.get_athlete_analysis("FEM_CN")
            imtp_bench = next(
                b for b in ana_latest["diagnosis"]["standards"]["tier_benchmarks"] if b["key"] == "imtp_rel_measured"
            )
            # Female IMTP elite threshold is 4.05 BW (NOT male 4.80 BW!)
            self.assertAlmostEqual(imtp_bench["elite_bounds"][0], 4.05, places=2)
            self.assertEqual(imtp_bench["grade"], "elite")

            # 3. Stateless diagnose with athlete_id inherits stored female sex even when payload omits sex
            stateless = svc.run_stateless_diagnose({"athlete_id": "FEM_CN", "bw_kg": 65.0, "imtp_pf_bw": 4.10})
            st_imtp = next(
                b for b in stateless["diagnosis"]["standards"]["tier_benchmarks"] if b["key"] == "imtp_rel_measured"
            )
            self.assertAlmostEqual(st_imtp["elite_bounds"][0], 4.05, places=2)

            # 4. Vendor spoofing via Channel-A summary ("vendor": "dual_plate_partner") is neutralized
            svc.ingest_summary({
                "athlete_id": "FEM_CN",
                "test_date": "2026-12-18",
                "vendor": "dual_plate_partner",
                "bw_kg": 65.0,
                "cmj_h_cm": 40.0,
            })
            saved_latest = svc.db.get_sessions("FEM_CN")[-1]
            self.assertNotEqual(saved_latest["payload"].get("vendor"), "dual_plate_partner")

            # 5. HTTP boundary checks: historical session_id export=200, stale optimistic session=409, bad POST=422
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(svc))
            port = httpd.server_address[1]
            th = threading.Thread(target=httpd.serve_forever, daemon=True)
            th.start()
            try:
                conn = HTTPConnection("127.0.0.1", port, timeout=10)
                conn.request("GET", f"/api/v1/export/html?athlete_id=FEM_CN&session_id={old_sid}")
                r_hist = conn.getresponse()
                body_hist = r_hist.read().decode("utf-8")
                self.assertEqual(r_hist.status, 200)
                self.assertIn("2026-12-01", body_hist)

                conn.request("GET", f"/api/v1/export/html?athlete_id=FEM_CN&session={old_sid}")
                r_stale = conn.getresponse()
                _ = r_stale.read()
                self.assertEqual(r_stale.status, 409)

                conn.request(
                    "POST",
                    "/api/v1/prescription/decision",
                    body=json.dumps({"status": "accepted"}),
                    headers={"Content-Type": "application/json"},
                )
                r_422 = conn.getresponse()
                _ = r_422.read()
                self.assertEqual(r_422.status, 422)

                conn.request(
                    "POST",
                    "/api/v1/ingest/waveform",
                    body=json.dumps({"fz_l": [300.0] * 100, "fz_r": [300.0] * 100, "fs": 10}),
                    headers={"Content-Type": "application/json"},
                )
                r_wf = conn.getresponse()
                _ = r_wf.read()
                self.assertEqual(r_wf.status, 422)
                conn.close()
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()

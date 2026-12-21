"""Comprehensive regression suite covering optimizations #2 through #16 across backend engines, HTTP APIs, and UI assets."""
from __future__ import annotations

import json
import math
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np

from app.backend.biomechanics_engine import run_full_diagnosis
from app.backend.coach import coach_brief
from app.backend.cross_inference import diagnose
from app.backend.gateway import Gateway
from app.backend.metrics import G, Trial
from app.backend.prescription_engine import generate_prescription_diff
from app.backend.report_exporter import generate_printable_html_report
from app.backend.server import WorkbenchService, make_handler
from app.backend.waveform_engine import analyze_cmj_waveform
from test_coach import FORBIDDEN_JARGON


def _combine(*records):
    return {
        "athleteId": "OPT_01",
        "sessionId": "S1",
        "records": [dict(r, athleteId="OPT_01", sessionId="S1") for r in records],
    }


def _synth_cmj(
    fs: int = 1000,
    mass_kg: float = 75.0,
    zero_offset_n: float = 0.0,
    fidget_first_ms: int = 0,
    extra_flight_ms: int = 0,
    left_share: float = 0.50,
) -> tuple[list[float], list[float], list[float]]:
    """Generate a physically consistent dual-plate CMJ curve (with optional offset, initial fidget, or flight tuck)."""
    bw = mass_kg * G
    n_stand = int(0.85 * fs)
    n_ecc = int(0.32 * fs)
    n_con = int(0.26 * fs)

    stand = np.full(n_stand, bw, dtype=float)
    if fidget_first_ms > 0:
        nf = min(n_stand - int(0.40 * fs), int(fidget_first_ms * fs / 1000))
        t_f = np.arange(nf) / fs
        stand[:nf] += 95.0 * np.sin(2 * math.pi * 9.0 * t_f)

    t_u = np.linspace(0, 1, n_ecc)
    unweight_brake = (
        bw
        - 0.58 * bw * np.sin(math.pi * np.clip(t_u * 1.8, 0, 1))
        + 0.95 * bw * np.sin(math.pi * np.clip((t_u - 0.38) / 0.62, 0, 1)) ** 1.3
    )
    t_c = np.linspace(0, 1, n_con)
    propel = bw + 1.45 * bw * np.sin(math.pi * t_c) ** 0.85
    pre_to = np.concatenate([stand, unweight_brake, propel])
    v_to = float(np.trapezoid(pre_to - bw, dx=1.0 / fs) / mass_kg)
    v_to = max(2.2, v_to)
    flight_s = 2.0 * v_to / G + (extra_flight_ms / 1000.0)
    n_flight = max(120, int(round(flight_s * fs)))
    flight = np.zeros(n_flight, dtype=float)

    n_land = int(0.28 * fs)
    t_l = np.linspace(0, 1, n_land)
    landing = bw + 1.9 * bw * np.sin(math.pi * t_l) * np.exp(-2.6 * t_l)
    tail = np.full(int(0.55 * fs), bw, dtype=float)

    fz = np.concatenate([pre_to, flight, landing, tail]) + zero_offset_n
    fz_l = fz * left_share
    fz_r = fz - fz_l
    return fz.round(2).tolist(), fz_l.round(2).tolist(), fz_r.round(2).tolist()


class AllOptimizationsTestSuite(unittest.TestCase):
    def test_opt02_and_03_client_multitrial_png_export_and_single_cmj_brief(self):
        html = (ROOT / "app/client/index.html").read_text("utf-8")
        js = (ROOT / "app/client/quick.js").read_text("utf-8")
        self.assertIn('id="repMode"', html)
        self.assertIn('id="trialBar"', html)
        self.assertIn('id="saveCard"', html)
        self.assertIn('id="printCard"', html)
        self.assertIn("slotTrials", js)
        self.assertIn('toDataURL("image/png")', js)

        fz, fz_l, fz_r = _synth_cmj(fs=1000, mass_kg=76.0)
        res = diagnose({"slot": "DL-CMJ", "fs": 1000, "Fz": fz, "Fz_left": fz_l, "Fz_right": fz_r})
        self.assertEqual(res["mode"], "single")
        self.assertTrue("起跳" in res["headline"] and ("静蹲跳" in res["headline"] or "单腿跳" in res["headline"]))
        self.assertTrue(any("跳高" in e for e in res["evidence"]))

    def test_opt04_missing_barbell_preserves_detected_jump_shortcoming_drills(self):
        # Moderate asymmetry (12.2%, below 15% red stop) + slow jump elasticity, without barbell 1RM/IMTP
        diag = run_full_diagnosis({
            "athlete_id": "JUMP_ONLY",
            "bw_kg": 74.0,
            "cmj_h_cm": 36.0,
            "cmj_pf_bw": 2.75,
            "cmj_ttt_ms": 910,
            "cmj_asym_ecc": 12.2,
            "dj30_rsi_ft": 1.15,
            "dj30_ct_ms": 248,
        })
        presc = generate_prescription_diff(diag)
        brief = coach_brief(diag, presc)
        self.assertTrue(brief["valid"])
        reg = brief["tiers"]["regular"]
        self.assertGreaterEqual(len(reg["choices"]), 1)
        primary_days = reg["choices"][0]["plan"]["days"]
        self.assertGreaterEqual(
            len(primary_days),
            2,
            "Detected jump shortcoming must retain actionable weekly drills even when barbell 1RM is unmeasured",
        )
        blob = json.dumps(brief, ensure_ascii=False)
        self.assertIsNone(FORBIDDEN_JARGON.search(blob))

    def test_opt05_youth_weight_range_and_female_norm_scaling(self):
        youth = run_full_diagnosis({
            "athlete_id": "YOUTH_28KG",
            "bw_kg": 28.0,
            "cmj_h_cm": 32.0,
            "cmj_ttt_ms": 720,
        })
        self.assertTrue(youth["dirty_data_gate"]["passed"])
        self.assertTrue(any(w["code"] == "WARN_BW_EXTREME" for w in youth["dirty_data_gate"]["warnings"]))

        # Female athlete: 60kg, Squat 99kg (1.65 BW), CMJ 43cm
        female_diag = run_full_diagnosis({
            "athlete_id": "FEM_01",
            "sex": "female",
            "bw_kg": 60.0,
            "sq_1rm": 99.0,
            "pc_1rm": 56.0,
            "cmj_h_cm": 43.0,
            "cmj_ttt_ms": 740,
            "dj30_rsi_ft": 1.45,
            "dj30_ct_ms": 190,
        })
        male_same = run_full_diagnosis({
            "athlete_id": "MALE_01",
            "sex": "male",
            "bw_kg": 60.0,
            "sq_1rm": 99.0,
            "pc_1rm": 56.0,
            "cmj_h_cm": 43.0,
            "cmj_ttt_ms": 740,
            "dj30_rsi_ft": 1.45,
            "dj30_ct_ms": 190,
        })
        f_brief = coach_brief(female_diag, generate_prescription_diff(female_diag))
        m_brief = coach_brief(male_same, generate_prescription_diff(male_same))
        f_str = next(d for d in f_brief["tiers"]["regular"]["dimensions"] if d["key"] == "strength")
        m_str = next(d for d in m_brief["tiers"]["regular"]["dimensions"] if d["key"] == "strength")
        self.assertFalse(f_str["is_shortcoming"])
        self.assertTrue(m_str["is_shortcoming"])

    def test_opt06_and_07a_impulse_height_conversion_and_arms_eur_guard(self):
        imp_diag = run_full_diagnosis({
            "sex": "male",
            "bw_kg": 80.0,
            "sq_1rm": 164.0,
            "cmj_h_cm": 53.0,
            "cmj_height_method": "impulse",
        })
        ft_diag = run_full_diagnosis({
            "sex": "male",
            "bw_kg": 80.0,
            "sq_1rm": 164.0,
            "cmj_h_cm": 53.0,
            "cmj_height_method": "ft",
        })
        unsexed_diag = run_full_diagnosis({
            "bw_kg": 80.0,
            "sq_1rm": 164.0,
            "cmj_h_cm": 53.0,
            "cmj_height_method": "impulse",
        })
        imp_conv = coach_brief(imp_diag, generate_prescription_diff(imp_diag))["tiers"]["regular"]["conversion"]
        ft_conv = coach_brief(ft_diag, generate_prescription_diff(ft_diag))["tiers"]["regular"]["conversion"]
        unsexed_conv = coach_brief(unsexed_diag, generate_prescription_diff(unsexed_diag))["tiers"]["regular"]["conversion"]
        self.assertEqual(imp_conv["grade"], "达到转化目标")
        self.assertEqual(ft_conv["grade"], "力量转化一般")
        self.assertEqual(unsexed_conv["grade"], "未分级，需补充资料")

        arms_diag = run_full_diagnosis({
            "bw_kg": 78.0,
            "cmj_h_cm": 54.0,
            "cmj_protocol": "arms",
            "cmj_height_method": "impulse",
            "sj_h_cm": 43.0,
            "sj_height_method": "impulse",
        })
        akimbo_diag = run_full_diagnosis({
            "bw_kg": 78.0,
            "cmj_h_cm": 54.0,
            "cmj_protocol": "akimbo",
            "cmj_height_method": "impulse",
            "sj_h_cm": 43.0,
            "sj_height_method": "impulse",
        })
        unspec_diag = run_full_diagnosis({
            "bw_kg": 78.0,
            "cmj_h_cm": 54.0,
            "cmj_protocol": "akimbo",
            "sj_h_cm": 43.0,
        })
        self.assertIsNone(arms_diag["derived"]["eur"])
        self.assertIsNotNone(akimbo_diag["derived"]["eur"])
        self.assertIsNone(unspec_diag["derived"]["eur"])
        self.assertAlmostEqual(unspec_diag["derived"]["eur_legacy_ref"], 54.0 / 43.0, places=5)

    def test_opt08_zero_offset_auto_tare_both_engines(self):
        fz, fz_l, fz_r = _synth_cmj(fs=1000, mass_kg=75.0, zero_offset_n=24.0)
        trial = Trial({"slot": "DL-CMJ", "fs": 1000, "Fz": fz, "Fz_left": fz_l, "Fz_right": fz_r}).measure()
        self.assertAlmostEqual(trial.bw / G, 75.0, delta=1.5)
        self.assertTrue(any("零偏" in n or "零点" in n for n in trial.notes))

        wf = analyze_cmj_waveform(np.array(fz_l), np.array(fz_r), fs=1000)
        self.assertAlmostEqual(wf["calibration"]["zero_offset_n"], 24.0, delta=3.0)
        self.assertAlmostEqual(wf["calibration"]["bw_kg"], 75.0, delta=1.5)

    def test_opt09_initial_foot_fidget_sliding_quiet_window(self):
        fz, fz_l, fz_r = _synth_cmj(fs=1000, mass_kg=78.0, fidget_first_ms=360)
        trial = Trial({"slot": "DL-CMJ", "fs": 1000, "Fz": fz, "Fz_left": fz_l, "Fz_right": fz_r}).measure()
        self.assertAlmostEqual(trial.bw / G, 78.0, delta=1.8)
        pub = trial.public()
        self.assertGreater(pub["markers"]["startMs"], 350.0)

        wf = analyze_cmj_waveform(np.array(fz_l), np.array(fz_r), fs=1000)
        self.assertAlmostEqual(wf["calibration"]["bw_kg"], 78.0, delta=1.8)
        self.assertLess(wf["extracted_metrics"]["cmj_ttt_ms"], 950.0)

    def test_opt10_flight_knee_tuck_detection(self):
        fz, fz_l, fz_r = _synth_cmj(fs=1000, mass_kg=75.0, extra_flight_ms=75)
        res = diagnose({"slot": "DL-CMJ", "fs": 1000, "Fz": fz, "Fz_left": fz_l, "Fz_right": fz_r})
        m = res["measured"]["DL-CMJ"]
        self.assertIn("impulseHeightCm", m)
        self.assertEqual(m["primaryHeightMethod"], "impulse")
        self.assertEqual(m["heightCm"], m["impulseHeightCm"])
        self.assertGreater(m["flightHeightCm"] - m["impulseHeightCm"], 4.5)
        self.assertTrue(any(h["code"] == "tuck" for h in res["highlights"]))

    def test_opt11_imtp_pretension_tail_calibration_and_cross_slot_mass(self):
        fs = 1000
        true_mass = 76.0
        bw = true_mass * G
        pre = np.full(350, bw + 185.0)
        ramp = np.linspace(bw + 185.0, 3450.0, 350)
        hold = np.full(900, 3420.0)
        release = np.linspace(3420.0, bw, 200)
        tail = np.full(700, bw)
        fz = np.concatenate([pre, ramp, hold, release, tail]).tolist()

        res_single = diagnose({"slot": "IMTP", "fs": fs, "Fz": fz})
        self.assertGreater(res_single["measured"]["IMTP"]["peakBW"], 4.3)
        self.assertTrue(any("预拉紧" in n for n in res_single["notes"]))

        # Without relaxed tail, multi-slot session inherits mass from DL-CMJ
        fz_no_tail = np.concatenate([pre, ramp, hold]).tolist()
        cmj_fz, cmj_l, cmj_r = _synth_cmj(fs=1000, mass_kg=true_mass)
        comb = diagnose(_combine(
            {"slot": "DL-CMJ", "fs": 1000, "Fz": cmj_fz, "Fz_left": cmj_l, "Fz_right": cmj_r},
            {"slot": "IMTP", "fs": 1000, "Fz": fz_no_tail},
        ))
        self.assertAlmostEqual(comb["measured"]["IMTP"]["peakBW"], 3450.0 / bw, delta=0.15)
        self.assertTrue(any("同场" in n or "体重" in n for n in comb["notes"]))

    def test_opt12_dj_without_mass_detects_asymmetry_and_inherits_session_mass(self):
        fs = 1000
        air1 = np.zeros(220)
        t_ct = np.linspace(0, 1, 175)
        contact = 3200.0 * np.sin(math.pi * t_ct)
        air2 = np.zeros(430)
        # Unsteady post-landing so tail BW is unknown
        land = 1200.0 + 450.0 * np.sin(np.linspace(0, 8 * math.pi, 350))
        fz = np.concatenate([air1, contact, air2, land])
        fz_l = fz * 0.64
        fz_r = fz * 0.36

        res = diagnose({"slot": "DJ", "fs": fs, "Fz": fz.tolist(), "Fz_left": fz_l.tolist(), "Fz_right": fz_r.tolist(), "dropCm": 30})
        self.assertNotIn("stiffnessNm", res["measured"]["DJ"])
        self.assertTrue(any("体重" in n for n in res["notes"]))
        self.assertTrue(any(h["code"] == "split" for h in res["highlights"]))

        cmj_fz, cmj_l, cmj_r = _synth_cmj(fs=1000, mass_kg=75.0)
        comb = diagnose(_combine(
            {"slot": "DL-CMJ", "fs": 1000, "Fz": cmj_fz, "Fz_left": cmj_l, "Fz_right": cmj_r},
            {"slot": "DJ", "fs": fs, "Fz": fz.tolist(), "Fz_left": fz_l.tolist(), "Fz_right": fz_r.tolist(), "dropCm": 30},
        ))
        self.assertIn("stiffnessNm", comb["measured"]["DJ"])
        self.assertGreater(comb["measured"]["DJ"]["stiffnessNm"], 5000.0)

    def test_opt13_and_14_hop10_late_fade_and_single_leg_opposite_plate_touch(self):
        fs = 1000
        segs = [np.zeros(200)]
        for idx in range(10):
            ct_ms = 165 if idx < 6 else 265
            ft_ms = 430 if idx < 6 else 260
            segs.append(2900.0 * np.sin(np.linspace(0, math.pi, ct_ms)))
            segs.append(np.zeros(ft_ms))
        segs.append(np.full(500, 740.0))
        hop_fz = np.concatenate(segs).tolist()
        hop_diag = diagnose({"slot": "10-HOP", "fs": fs, "Fz": hop_fz})
        self.assertGreaterEqual(hop_diag["measured"]["10-HOP"]["rsiDecayPct"], 20.0)
        self.assertTrue(any(h["code"] == "fade" for h in hop_diag["highlights"]))
        self.assertEqual(hop_diag["rule"], "B_FADE")
        self.assertTrue(any(f["code"] == "B_FADE" for f in hop_diag["findings"]))

        # Dual-plate SL-CMJ-L where right leg taps 115N on Fz_right during takeoff push
        sl_fz, _, _ = _synth_cmj(fs=1000, mass_kg=72.0)
        sl_l = list(sl_fz)
        sl_r = [0.0] * len(sl_fz)
        for i in range(950, 1120):
            if i < len(sl_r):
                sl_r[i] = 115.0
                sl_fz[i] = sl_l[i] + sl_r[i]
        sl_out = diagnose({"slot": "SL-CMJ-L", "fs": 1000, "Fz": sl_fz, "Fz_left": sl_l, "Fz_right": sl_r})
        self.assertTrue(any(h["code"] == "touch" for h in sl_out["highlights"]))

    def test_opt07b_15_and_16_waveform_merge_session_history_delete_dedup_and_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(db_path=Path(tmp) / "opt_test.sqlite3")

            # 1. Create L2 session with Squat 1RM & IMTP, then merge 1000Hz waveform (#7B)
            ing1 = svc.ingest_summary({
                "athlete_id": "ATH_MERGE",
                "athlete_name": "合并测试队员",
                "test_date": "2026-12-10",
                "sport_position": "basketball_guard",
                "bw_kg": 76.0,
                "sq_1rm": 152.0,
                "imtp_pf_bw": 4.95,
                "cmj_h_cm": 47.0,
                "cmj_ttt_ms": 780,
            })
            self.assertTrue(ing1["accepted"])
            sid1 = ing1["session_id"]

            _, fz_l, fz_r = _synth_cmj(fs=1000, mass_kg=76.0)
            csv_wf = "Fz_L,Fz_R\n" + "\n".join(f"{l},{r}" for l, r in zip(fz_l, fz_r))
            wf_res = svc.ingest_waveform({
                "athlete_id": "ATH_MERGE",
                "csv_text": csv_wf,
                "fs": 1000,
                "save_to_session": True,
                "merge_latest": True,
            })
            self.assertEqual(wf_res["saved_session_id"], sid1)

            ana = svc.get_athlete_analysis("ATH_MERGE")
            self.assertEqual(ana["session_id"], sid1)
            self.assertAlmostEqual(ana["diagnosis"]["derived"]["sq_rel"], 2.0, delta=0.12)
            self.assertIsNotNone(ana["waveforms"]["current"])

            # 2. Printable HTML report includes inline SVG charts (#16)
            html_rep = generate_printable_html_report(
                ana["athlete"], ana["diagnosis"], ana["prescription"],
                (ana["waveforms"]["current"] or {}).get("multifractal"),
                brief=ana["coach_brief"], waveform=ana["waveforms"]["current"],
            )
            self.assertIn("<svg", html_rep)
            self.assertIn("实测双板垂直力-时间曲线", html_rep)

            # 3. Add a 2nd session, verify historical session selector & deletion (#15)
            ing2 = svc.ingest_summary({
                "athlete_id": "ATH_MERGE",
                "athlete_name": "合并测试队员",
                "test_date": "2026-12-16",
                "bw_kg": 76.0,
                "cmj_h_cm": 51.5,
                "cmj_ttt_ms": 730,
            })
            sid2 = ing2["session_id"]
            latest_ana = svc.get_athlete_analysis("ATH_MERGE")
            self.assertEqual(latest_ana["session_id"], sid2)
            self.assertEqual(len(latest_ana["sessions_list"]), 2)

            older_ana = svc.get_athlete_analysis("ATH_MERGE", session_id=sid1)
            self.assertEqual(older_ana["session_id"], sid1)

            # 4. CSV Batch Deduplication (#15)
            dup_csv = (
                "athlete_id,athlete_name,test_date,bw_kg,cmj_h_cm,cmj_ttt_ms\n"
                "ATH_DUP,去重队员,2026-12-15,75.0,46.0,760\n"
                "ATH_DUP,去重队员,2026-12-15,75.0,46.0,760\n"
            )
            batch_res = svc.ingest_csv_batch(dup_csv, deduplicate=True)
            self.assertEqual(batch_res["imported"], 1)
            self.assertEqual(batch_res["skipped_duplicates"], 1)

            # 5. HTTP Server end-to-end check for /api/v1/export/squad_html and /api/v1/sessions/delete
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(svc, gateway=Gateway()))
            port = httpd.server_address[1]
            th = threading.Thread(target=httpd.serve_forever, daemon=True)
            th.start()
            try:
                conn = HTTPConnection("127.0.0.1", port, timeout=10)
                conn.request("GET", "/api/v1/export/squad_html?tier=regular")
                resp = conn.getresponse()
                squad_html = resp.read().decode("utf-8")
                self.assertEqual(resp.status, 200)
                self.assertIn("全队力台神经肌肉测试横向排名总表", squad_html)
                self.assertIn("合并测试队员", squad_html)

                conn.request(
                    "POST",
                    "/api/v1/sessions/delete",
                    body=json.dumps({"athlete_id": "ATH_MERGE", "session_id": sid2}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                del_resp = conn.getresponse()
                del_json = json.loads(del_resp.read().decode("utf-8"))
                self.assertEqual(del_resp.status, 200)
                self.assertTrue(del_json["deleted"])
                self.assertEqual(del_json["remaining_sessions"], 1)
                conn.close()
            finally:
                httpd.shutdown()
                httpd.server_close()


    def test_v38_rich_guidance_and_per_dimension_advice_for_all_athlete_types(self):
        import re
        from app.backend.server import WorkbenchService
        from app.backend.coach import coach_brief

        FORBIDDEN_JARGON = re.compile(
            r"CMJ|SJ|DJ|IMTP|mRSI|RSI|RFDI|RFD|MCP|EUR|DSI|BCR|PCR|APR|USR|UBR|ILA|SDI|TTS|VBT|1RM|RPE|马氏|D_M|贝叶斯|净冲量|离心|向心|×"
        )
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        svc = WorkbenchService(db_path=Path(tmp.name) / 'v38.db', seed_demo=True)

        # 1. Balanced athlete (ATH_F), Stop-review athlete (ATH_A), Shortcoming athlete (ATH_B)
        for aid in ("ATH_F", "ATH_A", "ATH_B"):
            res = svc.get_athlete_analysis(aid)
            brief = res["coach_brief"]
            self.assertTrue(brief["valid"])
            for tier_key in ("regular", "elite"):
                bundle = brief["tiers"][tier_key]
                choice = bundle["choices"][0]
                sec_map = {s["title"]: s["lines"] for s in choice["decision"]}
                self.assertGreaterEqual(len(sec_map["今天怎么安排"]), 3, f"{aid}/{tier_key} training too thin")
                self.assertGreaterEqual(len(sec_map["现场观察"]), 2, f"{aid}/{tier_key} cues too thin")
                self.assertGreaterEqual(len(sec_map["下次复测"]), 2, f"{aid}/{tier_key} retest too thin")
                for dim in bundle["dimensions"]:
                    adv = dim.get("coach_advice")
                    self.assertIsInstance(adv, dict, f"{aid}/{tier_key}/{dim['key']} missing coach_advice")
                    expected = (
                        "stop" if bundle["review"] == "stop"
                        else "missing" if not dim["measurable"]
                        else "shortcoming" if dim["is_shortcoming"]
                        else "maintain"
                    )
                    self.assertEqual(adv["mode"], expected)
                    if aid == "ATH_F" and tier_key == "regular":
                        self.assertEqual(adv["mode"], "maintain")
                    self.assertTrue(adv["mode_tag"] and adv["headline"] and adv["next_step"])
                    self.assertGreaterEqual(len(adv["drills"]), 2)
                    self.assertGreaterEqual(len(adv["cues"]), 2)
                    blob = " ".join([adv["mode_tag"], adv["headline"], adv["next_step"], *adv["drills"], *adv["cues"]])
                    self.assertIsNone(FORBIDDEN_JARGON.search(blob), f"Jargon found in {aid}/{dim['key']}: {blob}")

        # 2. Newly imported partial athlete (only CMJ height + body weight)
        created = svc.ingest_summary({
            "athlete_id": "ATH_NEW_PARTIAL_V38",
            "name": "新导入队员",
            "team": "测试队",
            "position": "后卫",
            "test_date": "2026-12-16",
            "bw_kg": 72.0,
            "cmj_h_cm": 48.0,
        })
        new_brief = svc.get_athlete_analysis("ATH_NEW_PARTIAL_V38")["coach_brief"]
        self.assertTrue(new_brief["valid"])
        reg = new_brief["tiers"]["regular"]
        self.assertEqual(len(reg["dimensions"]), 3)
        for dim in reg["dimensions"]:
            adv = dim.get("coach_advice")
            self.assertIsInstance(adv, dict)
            self.assertIn(adv["mode"], ("missing", "shortcoming", "maintain", "stop"))
            self.assertGreaterEqual(len(adv["drills"]), 2)
            self.assertGreaterEqual(len(adv["cues"]), 2)
            blob = " ".join([adv["mode_tag"], adv["headline"], adv["next_step"], *adv["drills"], *adv["cues"]])
            self.assertIsNone(FORBIDDEN_JARGON.search(blob), f"Jargon found in partial/{dim['key']}: {blob}")

if __name__ == "__main__":
    unittest.main()

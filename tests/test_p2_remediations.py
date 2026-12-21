"""
Regression suite for P2 remediations (Items 12-13) from
ForcePlatform_Agent_整改与回归验收任务书.md.

* 12: single-template vendor export adapter (synthetic local samples only)
* 13: optional local, de-identified pilot evaluation export

Only fictional data and temporary SQLite files are used; data/workbench.db is never touched.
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from backend import pilot_eval, vendor_export_adapter as vea  # noqa: E402
from backend.biomechanics_engine import normalize_vendor_payload, run_full_diagnosis  # noqa: E402
from backend.database import SCHEMA_VERSION, WorkbenchDB  # noqa: E402
from backend.server import WorkbenchService, make_handler  # noqa: E402

HEADER = (
    "source_system,tenant_id,group_name,profile_id,profile_name,sex,session_id,test_id,trial_id,test_type,"
    "repetition,result_limb,action_limb,plate_side,recorded_utc,recorded_tz,metric_id,value,unit,scale,"
    "force_caliber,modified_utc"
)


def row(**kw) -> str:
    d = dict(
        source_system="fd_style", tenant_id="TEN-A", group_name="合成队", profile_id="P-1", profile_name="合成甲",
        sex="male", session_id="", test_id="T-1", trial_id="", test_type="CMJ", repetition="", result_limb="Trial",
        action_limb="", plate_side="", recorded_utc="2026-03-01T02:00:00Z", recorded_tz="+08:00",
        metric_id="JUMP_HEIGHT_IMP_MOM", value="45", unit="cm", scale="", force_caliber="",
        modified_utc="2026-03-01T03:00:00Z",
    )
    d.update(kw)
    return ",".join(str(d[c]) for c in HEADER.split(","))


def csv_file(*rows: str, name: str = "export.csv") -> dict[str, str]:
    return {"name": name, "text": "\n".join([HEADER, *rows]) + "\n"}


def bw(value="80", **kw) -> str:
    return row(metric_id="BODY_WEIGHT", value=value, unit="kg", **kw)


def imtp(value, caliber, unit="N", **kw) -> str:
    base = dict(test_id="T-IMTP", test_type="IMTP", metric_id="PEAK_VERTICAL_FORCE", value=value, unit=unit,
                force_caliber=caliber, recorded_utc="2026-03-01T02:20:00Z")
    base.update(kw)
    return row(**base)


class TestP2VendorExportAdapter(unittest.TestCase):
    def _session(self, parsed, profile="P-1"):
        hits = [s for s in parsed["sessions"] if s["profile_id"] == profile]
        self.assertEqual(len(hits), 1, parsed["sessions"])
        return hits[0]

    # -- 12.3 force caliber ---------------------------------------------------
    def test_force_caliber_net_total_unknown_and_single_conversion(self):
        net = vea.parse_export([csv_file(bw(), imtp("2000", "net"))])
        s = self._session(net)
        self.assertAlmostEqual(s["payload"]["imtp_pf_n"], 2784.8, places=6)
        self.assertIs(s["payload"]["imtp_is_net_force"], False)
        self.assertTrue(s["metric_meta"]["imtp_pf_n"]["bw_added"])
        # handing the payload to the standard normaliser must NOT add BW again
        norm, _ = normalize_vendor_payload(s["payload"])
        self.assertAlmostEqual(norm["imtp_pf_n"], 2784.8, places=6)

        total = vea.parse_export([csv_file(bw(), imtp("2784.8", "total"))])
        st = self._session(total)
        self.assertAlmostEqual(st["payload"]["imtp_pf_n"], 2784.8, places=6)
        self.assertFalse(st["metric_meta"]["imtp_pf_n"]["bw_added"])
        self.assertAlmostEqual(normalize_vendor_payload(st["payload"])[0]["imtp_pf_n"], 2784.8, places=6)

        # kN scaling applied exactly once, then net → total
        kn = vea.parse_export([csv_file(bw(), imtp("2", "net", unit="kN"))])
        self.assertAlmostEqual(self._session(kn)["payload"]["imtp_pf_n"], 2784.8, places=6)

        for cal in ("", "mystery"):
            unk = vea.parse_export([csv_file(bw(), imtp("2000", cal))])
            su = self._session(unk)
            self.assertNotIn("imtp_pf_n", su["payload"])
            self.assertIn("FORCE_CALIBER_UNKNOWN", {w["code"] for w in su["warnings"]})
            raw = [r for r in unk["records"] if r["metric_id"] == "PEAK_VERTICAL_FORCE"]
            self.assertEqual(raw[0]["raw_value"], "2000")  # raw value retained

        no_bw = vea.parse_export([csv_file(row(), imtp("2000", "net"))])
        sn = self._session(no_bw)
        self.assertNotIn("imtp_pf_n", sn["payload"])
        self.assertIn("NET_FORCE_WITHOUT_BODY_WEIGHT", {w["code"] for w in sn["warnings"]})

    # -- 12.3 units & scaling once -------------------------------------------
    def test_units_and_scale_are_applied_once_and_survive_normalisation(self):
        cases = [("0.452", "m", ""), ("45200", "cm", "0.001"), ("452", "mm", ""), ("45.2", "cm", "")]
        for value, unit, scale in cases:
            p = vea.parse_export([csv_file(bw(), row(value=value, unit=unit, scale=scale),
                                           row(metric_id="CONTRACTION_TIME", value="0.7", unit="s"))])
            s = self._session(p)
            self.assertAlmostEqual(s["payload"]["cmj_h_imp_cm"], 45.2, places=6, msg=(value, unit, scale))
            self.assertAlmostEqual(s["payload"]["cmj_ttt_ms"], 700.0, places=6)
            norm, _ = normalize_vendor_payload(s["payload"])
            self.assertAlmostEqual(norm["cmj_h_m"], 0.452, places=6)
            self.assertAlmostEqual(norm["cmj_ttt_s"], 0.7, places=6)
            self.assertEqual(norm["cmj_height_method"], "impulse")
        bad = vea.parse_export([csv_file(bw(), row(unit="furlong"))])
        sb = self._session(bad)
        self.assertNotIn("cmj_h_imp_cm", sb["payload"])
        self.assertIn("UNIT_UNRECOGNISED", {w["code"] for w in sb["warnings"]})

    # -- 12.2 / 12.3 limbs, repetitions, layers ------------------------------
    def test_limbs_repetitions_trial_selection_and_action_vs_plate_side(self):
        rows = [
            bw(),
            row(trial_id="TR-1", repetition="1", value="44"),
            row(trial_id="TR-2", repetition="2", value="46", recorded_utc="2026-03-01T02:00:30Z"),
            row(trial_id="TR-1", repetition="1", result_limb="Left", metric_id="PEAK_BRAKING_FORCE", value="800", unit="N"),
            row(trial_id="TR-1", repetition="1", result_limb="Right", metric_id="PEAK_BRAKING_FORCE", value="760", unit="N"),
            # single-leg CMJ performed with LEFT leg while standing on the RIGHT plate
            row(test_id="T-SL", test_type="SL_CMJ", action_limb="Left", plate_side="Right", result_limb="Trial", value="21.5"),
            row(test_id="T-SL2", test_type="SL_CMJ", action_limb="Right", plate_side="Left", result_limb="Trial", value="20.0",
                recorded_utc="2026-03-01T02:05:00Z"),
        ]
        p = vea.parse_export([csv_file(*rows)])
        s = self._session(p)
        # two trials, no test-level summary → no silent mean/best
        self.assertNotIn("cmj_h_imp_cm", s["payload"])
        self.assertIn("TRIAL_SELECTION_REQUIRED", {w["code"] for w in s["warnings"]})
        reps = {(r["test_id"], r["repetition"], r["result_limb"], r["metric_id"]) for r in p["records"]}
        self.assertIn(("T-1", 1, "L", "PEAK_BRAKING_FORCE"), reps)
        self.assertIn(("T-1", 1, "R", "PEAK_BRAKING_FORCE"), reps)
        self.assertIn(("T-1", 2, "", "JUMP_HEIGHT_IMP_MOM"), reps)
        self.assertEqual(s["layers"]["trial"], 4)
        self.assertEqual(p["unknown_metrics"], {"PEAK_BRAKING_FORCE": 2})
        self.assertIn("UNKNOWN_METRIC_RETAINED", {w["code"] for w in p["warnings"]})
        # action limb decides the side, not the physical plate
        self.assertAlmostEqual(s["payload"]["sl_cmj_l_h_cm"], 21.5)
        self.assertAlmostEqual(s["payload"]["sl_cmj_r_h_cm"], 20.0)
        self.assertEqual(s["metric_meta"]["sl_cmj_l_h_cm"]["plate_side"], "R")
        self.assertEqual(s["metric_meta"]["sl_cmj_l_h_cm"]["action_limb"], "L")

        single = vea.parse_export([csv_file(bw(), row(trial_id="TR-1", repetition="1", value="44"))])
        ss = self._session(single)
        self.assertAlmostEqual(ss["payload"]["cmj_h_imp_cm"], 44.0)
        self.assertEqual(ss["metric_meta"]["cmj_h_imp_cm"]["trial_id"], "TR-1")

    # -- 12.4 missing vs zero -------------------------------------------------
    def test_missing_and_zero_values_are_distinct(self):
        p = vea.parse_export([csv_file(
            bw(),
            row(value=""),
            row(metric_id="CONTRACTION_TIME", value="0", unit="ms"),
        )])
        s = self._session(p)
        codes = {w["code"] for w in s["warnings"]}
        self.assertIn("VALUE_MISSING", codes)
        self.assertIn("ZERO_INVALID_FOR_METRIC", codes)
        self.assertNotIn("cmj_h_imp_cm", s["payload"])
        self.assertNotIn("cmj_ttt_ms", s["payload"])
        states = {r["metric_id"]: (r["value_state"], r["raw_value"]) for r in p["records"]}
        self.assertEqual(states["JUMP_HEIGHT_IMP_MOM"], ("missing", ""))
        self.assertEqual(states["CONTRACTION_TIME"], ("zero", "0"))
        # a measured 0.0 % asymmetry is a valid value, flagged as vendor method (not interchangeable with local recompute)
        asym = self._session(vea.parse_export([csv_file(
            bw(), row(), row(metric_id="ECC_BRAKING_IMPULSE_ASYM", value="0.0", unit="%", result_limb="Asym"),
            row(metric_id="CON_IMPULSE_ASYM", value="-6.5", unit="%", result_limb="Asym"),
        )]))
        self.assertEqual(asym["payload"]["cmj_asym_ecc"], 0.0)
        self.assertEqual(asym["payload"]["cmj_asym_con"], -6.5)
        self.assertEqual(asym["metric_meta"]["cmj_asym_ecc"]["method"], "vendor_reported")
        self.assertIn("VENDOR_ASYM_METHOD_UNVERIFIED", {w["code"] for w in asym["warnings"]})
        # per-side CMJ force only from explicit total caliber
        pf = self._session(vea.parse_export([csv_file(
            bw(), row(),
            row(metric_id="PEAK_VERTICAL_FORCE", value="1180", unit="N", result_limb="Left", force_caliber="total"),
            row(metric_id="PEAK_VERTICAL_FORCE", value="760", unit="N", result_limb="Right", force_caliber="net"),
        )]))
        self.assertAlmostEqual(pf["payload"]["cmj_pf_l_n"], 1180.0)
        self.assertNotIn("cmj_pf_r_n", pf["payload"])
        self.assertIn("FORCE_CALIBER_UNKNOWN", {w["code"] for w in pf["warnings"]})

    # -- 12.4 time zones across midnight -------------------------------------
    def test_timezone_cross_day_unknown_and_assumed(self):
        late = row(recorded_utc="2026-03-01T16:30:00Z", recorded_tz="+08:00")
        s = self._session(vea.parse_export([csv_file(bw(recorded_utc="2026-03-01T16:30:00Z"), late)]))
        self.assertEqual(s["local_date"], "2026-03-02")
        self.assertEqual(s["session_time"], "00:30")
        self.assertEqual(s["payload"]["test_date"], "2026-03-02")

        west = row(recorded_utc="2026-03-01T02:00:00Z", recorded_tz="-05:00")
        sw = self._session(vea.parse_export([csv_file(bw(recorded_tz="-05:00"), west)]))
        self.assertEqual(sw["local_date"], "2026-02-28")

        nz = vea.parse_export([csv_file(bw(recorded_utc="2026-03-01T16:30:00Z", recorded_tz=""),
                                        row(recorded_utc="2026-03-01T16:30:00Z", recorded_tz=""))])
        sn = self._session(nz)
        self.assertEqual(sn["local_date"], "2026-03-01")
        self.assertIn("TIMEZONE_UNKNOWN", {w["code"] for w in sn["warnings"]})

        assumed = vea.parse_export([csv_file(bw(recorded_utc="2026-03-01T16:30:00Z", recorded_tz=""),
                                             row(recorded_utc="2026-03-01T16:30:00Z", recorded_tz=""))],
                                   default_tz="+08:00")
        sa = self._session(assumed)
        self.assertEqual(sa["local_date"], "2026-03-02")
        self.assertIn("TIMEZONE_ASSUMED", {w["code"] for w in sa["warnings"]})

    # -- 12.1 / 12.4 identity: duplicate names and tenant scoping -------------
    def test_duplicate_names_and_tenant_scoped_identity(self):
        p = vea.parse_export([csv_file(
            bw(), row(),
            bw(profile_id="P-2"), row(profile_id="P-2", value="40"),
            bw(tenant_id="TEN-B"), row(tenant_id="TEN-B", value="38"),
        )])
        ids = sorted(s["athlete_id"] for s in p["sessions"])
        self.assertEqual(ids, ["fd_style:TEN-A:P-1", "fd_style:TEN-A:P-2", "fd_style:TEN-B:P-1"])
        self.assertEqual({s["athlete_name"] for s in p["sessions"]}, {"合成甲"})
        self.assertEqual(len({s["source_org"] for s in p["sessions"]}), 2)
        bad = vea.parse_export([csv_file(row(profile_id=""))])
        self.assertEqual(bad["errors"][0]["code"], "ROW_INVALID")
        self.assertEqual(bad["sessions"], [])

    # -- 07 / 12: multiple tests → one session; same-day split ---------------
    def test_tests_grouped_into_one_session_and_same_day_split_flagged(self):
        p = vea.parse_export([csv_file(
            bw(), row(),
            row(test_id="T-SJ", test_type="SJ", value="38", recorded_utc="2026-03-01T02:10:00Z"),
            imtp("2784.8", "total"),
        )])
        s = self._session(p)
        self.assertEqual(s["test_types"], ["CMJ", "IMTP", "SJ"])
        self.assertEqual(len(p["sessions"]), 1)

        split = vea.parse_export([csv_file(
            bw(), row(),
            bw(test_id="T-PM", recorded_utc="2026-03-01T09:00:00Z"),
            row(test_id="T-PM", value="44", recorded_utc="2026-03-01T09:00:00Z"),
        )])
        self.assertEqual(len(split["sessions"]), 2)
        for sess in split["sessions"]:
            self.assertIn("SAME_DAY_AMBIGUOUS_SESSIONS", {w["code"] for w in sess["warnings"]})
            self.assertTrue(sess["payload"]["same_day_ambiguous_sessions"])
        explicit = vea.parse_export([csv_file(
            bw(session_id="S-AM"), row(session_id="S-AM"),
            bw(test_id="T-PM", session_id="S-PM", recorded_utc="2026-03-01T09:00:00Z"),
            row(test_id="T-PM", session_id="S-PM", value="44", recorded_utc="2026-03-01T09:00:00Z"),
        )])
        self.assertEqual(sorted(s["external_session_id"] for s in explicit["sessions"]), ["S-AM", "S-PM"])
        self.assertTrue(all(not s["warnings"] for s in explicit["sessions"]))

    # -- 02 reused: mixed height methods never yield a formal EUR -------------
    def test_mixed_height_method_from_export_suspends_formal_eur(self):
        p = vea.parse_export([csv_file(
            bw(), row(value="45"),
            row(test_id="T-SJ", test_type="SJ", metric_id="JUMP_HEIGHT_FLIGHT_TIME", value="38",
                recorded_utc="2026-03-01T02:10:00Z"),
        )])
        s = self._session(p)
        self.assertEqual(s["payload"]["cmj_height_method"], "impulse")
        self.assertEqual(s["payload"]["sj_height_method"], "ft")
        d = run_full_diagnosis(s["payload"])
        self.assertIsNone(d["derived"]["eur"])
        self.assertIn("WARN_EUR_METHOD_MISMATCH", {w["code"] for w in d["dirty_data_gate"]["warnings"]})

        same = vea.parse_export([csv_file(
            bw(), row(value="45"),
            row(test_id="T-SJ", test_type="SJ", value="38", recorded_utc="2026-03-01T02:10:00Z"),
        )])
        d2 = run_full_diagnosis(self._session(same)["payload"])
        self.assertAlmostEqual(d2["derived"]["eur"], 45 / 38, places=6)

    # -- 12.4 duplicate rows / revisions / file order ------------------------
    def test_duplicate_rows_revisions_and_file_order_independence(self):
        r1 = row()
        dup = vea.parse_export([csv_file(bw(), r1, r1)])
        self.assertEqual(dup["duplicate_rows_skipped"], 1)

        old = row(value="45", modified_utc="2026-03-01T03:00:00Z")
        new = row(value="46", modified_utc="2026-03-02T03:00:00Z")
        rev = vea.parse_export([csv_file(bw(), old, new)])
        s = self._session(rev)
        self.assertAlmostEqual(s["payload"]["cmj_h_imp_cm"], 46.0)
        kept = [r for r in rev["records"] if r["metric_id"] == "JUMP_HEIGHT_IMP_MOM"][0]
        self.assertEqual(kept["superseded_versions"][0]["raw_value"], "45")
        self.assertEqual(len(rev["revisions"]), 1)

        same_stamp = vea.parse_export([csv_file(bw(), row(value="45"), row(value="47"))])
        self.assertIn("ROW_CONFLICT_SAME_VERSION", {e["code"] for e in same_stamp["errors"]})
        self.assertNotIn("cmj_h_imp_cm", self._session(same_stamp)["payload"])

        a = csv_file(bw(), row(), name="a.csv")
        b = csv_file(row(test_id="T-SJ", test_type="SJ", value="38", recorded_utc="2026-03-01T02:10:00Z"), name="b.csv")
        p1 = vea.parse_export([a, b])
        p2 = vea.parse_export([b, a])
        self.assertEqual(p1["sessions"][0]["payload"], p2["sessions"][0]["payload"])
        self.assertEqual(p1["sessions"][0]["external_session_id"], p2["sessions"][0]["external_session_id"])

    # -- waveform layer: never synthesised, QC only with declared rate --------
    def test_waveform_layer_requires_declared_rate_and_channels(self):
        n = 400
        lines = [vea.WAVEFORM_MARKER, "# test_id=T-1,trial_id=TR-1,sample_rate_hz=1000,channels=time_s|fz_left_n|fz_right_n",
                 "time_s,fz_left_n,fz_right_n"]
        lines += [f"{i / 1000:.3f},{400 + i % 7},{395 + i % 5}" for i in range(n)]
        wf_ok = {"name": "wave.csv", "text": "\n".join(lines)}
        p = vea.parse_export([csv_file(bw(), row()), wf_ok])
        s = self._session(p)
        self.assertEqual(s["layers"]["waveform"], 1)
        qc = s["waveform_qc"][0]
        self.assertTrue(qc["qc_enabled"])
        self.assertEqual(qc["qc"]["samples"], n)
        self.assertFalse(qc["qc"]["rate_mismatch"])

        lines_bad = [vea.WAVEFORM_MARKER, "# test_id=T-1,trial_id=TR-1,channels=time_s|fz_left_n", "time_s,fz_left_n"]
        lines_bad += [f"{i / 1000:.3f},{400}" for i in range(n)]
        p_bad = vea.parse_export([csv_file(bw(), row()), {"name": "w.csv", "text": "\n".join(lines_bad)}])
        qb = self._session(p_bad)["waveform_qc"][0]
        self.assertFalse(qb["qc_enabled"])
        self.assertIn("WAVEFORM_SAMPLE_RATE_UNDECLARED", qb["reasons"])

        mismatch = [vea.WAVEFORM_MARKER, "# test_id=T-1,sample_rate_hz=1000,channels=time_s|fz_total_n", "time_s,fz_total_n"]
        mismatch += [f"{i / 500:.4f},{800}" for i in range(n)]
        qm = self._session(vea.parse_export([csv_file(bw(), row()), {"name": "m.csv", "text": "\n".join(mismatch)}]))["waveform_qc"][0]
        self.assertTrue(qm["qc"]["rate_mismatch"])
        self.assertEqual(qm["qc"]["status"], "review")

        summary_only = self._session(vea.parse_export([csv_file(bw(), row())]))
        self.assertEqual(summary_only["waveform_qc"][0]["reasons"], ["NO_RAW_WAVEFORM"])

    # -- de-identified export -------------------------------------------------
    def test_deidentified_records_contain_no_names_or_profile_ids(self):
        p = vea.parse_export([csv_file(bw(), row(), bw(profile_id="P-2", profile_name="合成乙"),
                                       row(profile_id="P-2", profile_name="合成乙"))])
        out = vea.deidentified_records(p, salt="local-salt-123")
        blob = json.dumps(out, ensure_ascii=False)
        for secret in ("合成甲", "合成乙", "P-1", "P-2", "TEN-A"):
            self.assertNotIn(secret, blob)
        self.assertEqual(out["validation_status"], vea.VALIDATION_STATUS)
        again = vea.deidentified_records(p, salt="local-salt-123")
        self.assertEqual(out, again)
        with self.assertRaises(ValueError):
            vea.deidentified_records(p, salt="short")

    # -- service + HTTP: existing standard path, idempotency, conflicts -------
    def test_service_ingest_idempotent_update_conflict_and_status_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "vendor.db")
            f = csv_file(bw(), row(), row(metric_id="CONTRACTION_TIME", value="700", unit="ms"),
                         row(test_id="T-SJ", test_type="SJ", value="38", recorded_utc="2026-03-01T02:10:00Z"))
            dry = svc.ingest_vendor_export([f], save_to_db=False)
            self.assertEqual(dry["counts"]["validated"], 1)
            self.assertEqual(svc.db.list_athletes(), [])
            self.assertEqual(dry["validation_status"], vea.VALIDATION_STATUS)
            self.assertEqual(dry["production_api_status"], "not_connected")

            r1 = svc.ingest_vendor_export([f])
            self.assertEqual(r1["counts"]["imported"], 1)
            sid = r1["sessions"][0]["session_id"]
            r2 = svc.ingest_vendor_export([f])
            self.assertEqual(r2["counts"]["duplicates"], 1)
            self.assertEqual(r2["sessions"][0]["session_id"], sid)
            aid = "fd_style:TEN-A:P-1"
            self.assertEqual(len(svc.db.get_sessions(aid, with_waveforms=False)), 1)

            changed = csv_file(bw(), row(value="47", modified_utc="2026-03-05T00:00:00Z"),
                               row(metric_id="CONTRACTION_TIME", value="700", unit="ms"),
                               row(test_id="T-SJ", test_type="SJ", value="38", recorded_utc="2026-03-01T02:10:00Z"))
            r3 = svc.ingest_vendor_export([changed])
            self.assertEqual(r3["counts"]["revision_conflicts"], 1)
            sessions = svc.db.get_sessions(aid, with_waveforms=False)
            self.assertEqual(len(sessions), 1)
            self.assertAlmostEqual(sessions[0]["payload"]["cmj_h_imp_cm"], 45.0)  # never silently overwritten

            analysis = svc.get_athlete_analysis(aid)
            self.assertEqual(analysis["test_date"], "2026-03-01")
            self.assertAlmostEqual(analysis["diagnosis"]["derived"]["cmj_h_cm"], 45.0, places=6)
            self.assertAlmostEqual(analysis["diagnosis"]["derived"]["eur"], 45 / 38, places=6)
            self.assertIsNone(analysis["waveforms"]["current"])  # no curve fabricated from summaries
            stored = sessions[0]["payload"]
            self.assertEqual(stored["vendor_validation_status"], vea.VALIDATION_STATUS)
            self.assertEqual(stored["vendor_metric_meta"]["cmj_h_imp_cm"]["raw_metric_id"], "JUMP_HEIGHT_IMP_MOM")

            # different session with identical scores is kept separately
            other_day = csv_file(bw(test_id="T-9", recorded_utc="2026-03-08T02:00:00Z"),
                                 row(test_id="T-9", recorded_utc="2026-03-08T02:00:00Z"))
            r4 = svc.ingest_vendor_export([other_day])
            self.assertEqual(r4["counts"]["imported"], 1)
            self.assertEqual(len(svc.db.get_sessions(aid, with_waveforms=False)), 2)

            # illegal sex is a field error for that session only
            bad_sex = csv_file(bw(profile_id="P-X", sex="robot"), row(profile_id="P-X", sex="robot"))
            r5 = svc.ingest_vendor_export([bad_sex])
            self.assertEqual(r5["counts"]["imported"] + r5["counts"]["errors"] + r5["counts"]["blocked"], 1)
            self.assertEqual(r5["counts"]["imported"], 0)

    def test_http_endpoint_modes(self):
        f = csv_file(bw(), row())
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "http.db")
            for mode, expected in (("local_research", 200), ("production_readonly", 403), ("public_demo", 404)):
                handler = make_handler(None if mode == "public_demo" else svc, mode=mode)
                httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
                port = httpd.server_address[1]
                th = threading.Thread(target=httpd.serve_forever, daemon=True)
                th.start()
                try:
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/v1/ingest/vendor_export",
                        data=json.dumps({"files": [f]}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}, method="POST",
                    )
                    if expected == 200:
                        with urllib.request.urlopen(req) as resp:
                            body = json.loads(resp.read().decode("utf-8"))
                        self.assertEqual(body["counts"]["imported"], 1)
                        self.assertEqual(body["validation_status"], vea.VALIDATION_STATUS)
                    else:
                        with self.assertRaises(urllib.error.HTTPError) as ctx:
                            urllib.request.urlopen(req)
                        self.assertEqual(ctx.exception.code, expected)
                        ctx.exception.close()
                finally:
                    httpd.shutdown()
                    httpd.server_close()


def _item(priority, code="X", movement="CMJ", trials=(1,)):
    return {"review_priority": priority, "why_review": {"reasons": [{"code": code}]},
            "target": {"movement": movement, "trial_indices": list(trials)}}


def _rec(sid, role, needs, arm="assisted_workflow", frame="alerted", start="2026-03-01T10:00:00", minutes=4.0, **kw):
    from datetime import datetime, timedelta
    st = datetime.fromisoformat(start)
    return {
        "session_id": sid, "reviewer_role": role, "needs_review": needs, "arm": arm, "sample_frame": frame,
        "review_started_at": st.isoformat() if minutes is not None else None,
        "review_ended_at": (st + timedelta(minutes=minutes)).isoformat() if minutes is not None else None,
        "conclusion_code": kw.get("conclusion_code", ""), "reason_codes": kw.get("reason_codes", []),
        "retest_performed": kw.get("retest", False), "retest_linked_trial_index": None,
    }


class TestP2PilotEvaluation(unittest.TestCase):
    def _sessions(self):
        base = dict(decision_counts={"pending": 1, "accepted": 1, "rejected": 0, "actionable": 2}, decision_reasons=[],
                    retests=[], rule_version="rv-test", jersey="")
        return [
            dict(base, athlete_id="A1", athlete_name="虚构一", session_id=1, test_date="2026-03-01",
                 review_items=[_item("high", "WARN_EUR_METHOD_MISMATCH")]),
            dict(base, athlete_id="A2", athlete_name="虚构二", session_id=2, test_date="2026-03-01",
                 review_items=[_item("medium", "SJ_PREDIP")]),
            dict(base, athlete_id="A3", athlete_name="虚构三", session_id=3, test_date="2026-03-03",
                 review_items=[_item("info", "MISSING_SEX")]),
            dict(base, athlete_id="A4", athlete_name="虚构四", session_id=4, test_date="2026-03-03", review_items=[]),
        ]

    def test_confusion_missed_estimability_adoption_vs_correctness(self):
        sessions = self._sessions()
        recs = [
            _rec(1, "coach_a", True), _rec(1, "coach_b", True),                 # TP
            _rec(2, "coach_a", False), _rec(2, "coach_b", False),               # FP
            _rec(3, "coach_a", True, frame="full_sample"), _rec(3, "coach_b", False, frame="full_sample"),
            _rec(3, "adjudicator", True, frame="full_sample", minutes=None),    # missed (FN)
            _rec(4, "coach_a", False, frame="full_sample"), _rec(4, "coach_b", False, frame="full_sample"),  # TN
        ]
        out = pilot_eval.build_pilot_export(sessions, recs, pilot_id="PILOT-T", salt="salt-abcdef")
        ov = out["summary"]["overall"]
        self.assertEqual(ov["confusion"]["true_positive"], 1)
        self.assertEqual(ov["confusion"]["false_positive"], 1)
        self.assertEqual(ov["confusion"]["missed"], 1)
        self.assertEqual(ov["confusion"]["missed_status"], "complete")
        self.assertEqual(ov["correctness_ppv"]["value_pct"], 50.0)
        self.assertEqual(ov["correctness_ppv"]["denominator"], 2)
        self.assertEqual(ov["sensitivity"]["value_pct"], 50.0)
        # adoption is coach behaviour: 4 accepted out of 8 actionable, independent from correctness
        self.assertEqual(ov["adoption"]["adoption_rate"]["value_pct"], 50.0)
        self.assertEqual(ov["adoption"]["adoption_rate"]["denominator"], 8)
        # review time: 4 athletes × 4 min mean each → 16 min total → 80 min per 20 athletes
        self.assertAlmostEqual(ov["review_time"]["total_minutes"], 16.0)
        self.assertAlmostEqual(ov["review_time"]["minutes_per_20_athletes"], 80.0)
        self.assertEqual(ov["alerts"]["alerted_sessions"], 2)
        self.assertAlmostEqual(ov["alerts"]["alerts_per_20_athletes"], 10.0)
        self.assertEqual(ov["inter_rater"]["paired_sessions"], 4)
        self.assertEqual(ov["inter_rater"]["raw_agreement"]["value_pct"], 75.0)
        self.assertEqual(out["rows"][2]["reference_source"], "adjudicated")
        self.assertEqual([r["relative_day"] for r in out["rows"]], [0, 0, 2, 2])

        # no review of un-alerted sessions → missed is NOT estimable (never reported as 0)
        recs_alert_only = [r for r in recs if r["session_id"] in (1, 2)]
        out2 = pilot_eval.build_pilot_export(sessions, recs_alert_only, pilot_id="P2", salt="salt-abcdef")
        c2 = out2["summary"]["overall"]["confusion"]
        self.assertIsNone(c2["missed"])
        self.assertEqual(c2["missed_status"], "not_estimable")
        self.assertIsNone(out2["summary"]["overall"]["sensitivity"]["value_pct"])
        self.assertEqual(out2["summary"]["overall"]["missing"]["sessions_missing_reference"], 2)

        # spot check of only one of two un-alerted sessions → sample-only status
        recs_spot = recs_alert_only + [_rec(4, "coach_a", False, frame="spot_check_unalerted"),
                                       _rec(4, "coach_b", False, frame="spot_check_unalerted")]
        c3 = pilot_eval.build_pilot_export(sessions, recs_spot, pilot_id="P3", salt="salt-abcdef")["summary"]["overall"]["confusion"]
        self.assertEqual(c3["missed_status"], "spot_check_sample_only")
        self.assertEqual(c3["unalerted_reviewed"], 1)
        self.assertEqual(c3["unalerted_sessions"], 2)

    def test_disagreement_missing_timing_zero_denominators_and_target_not_claimed(self):
        sessions = self._sessions()
        recs = [
            _rec(1, "coach_a", True, arm="baseline_workflow", minutes=10), _rec(1, "coach_b", False, arm="baseline_workflow", minutes=10),
            _rec(2, "coach_a", False, arm="baseline_workflow", minutes=None),
            _rec(3, "coach_a", True, arm="assisted_workflow", frame="full_sample", minutes=5),
            _rec(3, "coach_b", True, arm="assisted_workflow", frame="full_sample", minutes=5),
            _rec(4, "coach_a", False, arm="assisted_workflow", frame="full_sample", minutes=5),
            _rec(4, "coach_b", False, arm="assisted_workflow", frame="full_sample", minutes=5),
        ]
        out = pilot_eval.build_pilot_export(sessions, recs, pilot_id="P4", salt="salt-abcdef")
        base = out["summary"]["by_arm"]["baseline_workflow"]
        self.assertEqual(base["missing"]["unresolved_disagreements"], 1)
        self.assertEqual(base["missing"]["single_reviewer_only"], 1)
        self.assertEqual(base["missing"]["sessions_missing_timing"], 1)
        self.assertEqual(base["correctness_ppv"]["display"], "暂无数据")
        cmp_ = out["summary"]["review_time_comparison"]
        self.assertAlmostEqual(cmp_["baseline_minutes_per_20"], 200.0)
        self.assertAlmostEqual(cmp_["assisted_minutes_per_20"], 100.0)
        self.assertAlmostEqual(cmp_["observed_change_pct"], -50.0)
        self.assertFalse(cmp_["optional_target"]["is_claim"])
        self.assertEqual(out["summary"]["evidence_level"]["level"], "feasibility_only")
        self.assertEqual(out["status"]["scientific_predictive_validity"], "not_verified")
        self.assertNotIn("achieved", json.dumps(out["summary"], ensure_ascii=False).lower())

        empty = pilot_eval.summarize_pilot([])
        self.assertIsNone(empty["overall"]["review_time"]["minutes_per_20_athletes"])
        self.assertEqual(empty["overall"]["adoption"]["adoption_rate"]["display"], "暂无数据")

    def test_service_pilot_export_is_deidentified_local_and_validated(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "pilot.db")
            ids = []
            for aid, name, jersey, method in (("PIL_A", "虚构队员甲", "23", "ft"), ("PIL_B", "虚构队员乙", "7", "impulse")):
                res = svc.ingest_summary({
                    "athlete_id": aid, "athlete_name": name, "jersey": jersey, "team": "虚构队", "sex": "male",
                    "bw_kg": 78, "sq_1rm": 150, "cmj_h_cm": 44, "cmj_height_method": "impulse", "cmj_ttt_ms": 700,
                    "sj_h_cm": 39, "sj_height_method": method, "test_date": "2026-04-01",
                    "sldj_l_h_cm": 22.0, "sldj_l_ct_ms": 220.0, "sldj_r_h_cm": 19.5, "sldj_r_ct_ms": 230.0,
                })
                self.assertTrue(res["accepted"], res)
                ids.append((aid, name, jersey, res["session_id"]))
            # rejected decision whose free-text reason leaks identifiers → must be scrubbed
            a0 = svc.get_athlete_analysis("PIL_A")
            card = next(c for c in a0["prescription"]["diff_cards"] if c.get("overridable"))
            svc.record_prescription_decision({
                "athlete_id": "PIL_A", "session_id": ids[0][3], "rule_id": card["rule_id"], "status": "rejected",
                "reason": "虚构队员甲(23号) 今日状态差，联系 13800138000 或 coach@example.com",
            })
            for aid, _, _, sid in ids:
                for role, needs in (("coach_a", True), ("coach_b", True)):
                    out = svc.record_pilot_review({
                        "pilot_id": "PILOT-1", "athlete_id": aid, "session_id": sid, "arm": "assisted_workflow",
                        "reviewer_role": role, "sample_frame": "full_sample", "needs_review": needs,
                        "review_started_at": "2026-04-01T09:00:00", "review_ended_at": "2026-04-01T09:03:00",
                        "reason_codes": ["method_check"],
                    })
                    self.assertTrue(out["ok"])
                    self.assertEqual(out["record"]["rule_version"], svc.db.get_sessions(aid)[0]["rule_version"])
            # validation: wrong owner, bad enum, end before start
            with self.assertRaises(ValueError):
                svc.record_pilot_review({"pilot_id": "PILOT-1", "athlete_id": "PIL_A", "session_id": ids[1][3],
                                         "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "alerted"})
            with self.assertRaises(ValueError):
                svc.record_pilot_review({"pilot_id": "PILOT-1", "athlete_id": "PIL_A", "session_id": ids[0][3],
                                         "arm": "magic", "reviewer_role": "coach_a", "sample_frame": "alerted"})
            with self.assertRaises(ValueError):
                svc.record_pilot_review({"pilot_id": "PILOT-1", "athlete_id": "PIL_A", "session_id": ids[0][3],
                                         "arm": "assisted_workflow", "reviewer_role": "coach_a", "sample_frame": "alerted",
                                         "review_started_at": "2026-04-01T10:00:00", "review_ended_at": "2026-04-01T09:00:00"})
            with self.assertRaises(KeyError):
                svc.export_pilot_evaluation("NO-SUCH-PILOT")

            before = svc.db.verify_integrity()["counts"]
            exp = svc.export_pilot_evaluation("PILOT-1", salt="pilot-salt-xyz")
            after = svc.db.verify_integrity()["counts"]
            self.assertEqual({k: v for k, v in before.items()}, after)  # export writes nothing
            blob = json.dumps(exp, ensure_ascii=False)
            for aid, name, jersey, _ in ids:
                self.assertNotIn(aid, blob)
                self.assertNotIn(name, blob)
            self.assertNotIn("23号", blob.replace("[队员]", ""))
            self.assertNotIn("13800138000", blob)
            self.assertNotIn("coach@example.com", blob)
            self.assertNotIn("series", blob)
            self.assertNotIn("payload", blob)
            self.assertFalse(exp["uploaded"])
            self.assertTrue(exp["local_only"])
            self.assertEqual(len(exp["rows"]), 2)
            row_a = next(r for r in exp["rows"] if r["coach_decisions"]["rejected"] == 1)
            # V03: external pilot export emits audited enum codes only; raw free-text notes stay strictly in local SQLite.
            self.assertEqual(row_a["modification_reasons"], ["LOCAL_FREE_TEXT_REDACTED"])
            self.assertEqual(row_a["local_notes_redacted_count"], 1)
            self.assertNotIn("今日状态差", blob)
            self.assertTrue(all(r["rule_version"] for r in exp["rows"]))
            # pseudonyms are stable with the same salt and unlinkable without it
            exp2 = svc.export_pilot_evaluation("PILOT-1", salt="pilot-salt-xyz")
            self.assertEqual([r["pseudo_athlete"] for r in exp["rows"]], [r["pseudo_athlete"] for r in exp2["rows"]])
            exp3 = svc.export_pilot_evaluation("PILOT-1")
            self.assertFalse(exp3["deidentification"]["salt_supplied"])
            self.assertNotEqual(exp["rows"][0]["pseudo_athlete"], exp3["rows"][0]["pseudo_athlete"])

            # deleting a session cascades its pilot records; other records stay
            svc.db.delete_session("PIL_B", ids[1][3])
            self.assertTrue(all(r["athlete_id"] == "PIL_A" for r in svc.db.list_pilot_review_records("PILOT-1")))
            self.assertTrue(svc.db.verify_integrity()["ok"])

    def test_schema_v3_migration_from_v2_is_additive_and_backed_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            dbp = Path(tmp) / "legacy_v2.db"
            svc = WorkbenchService(dbp)
            svc.ingest_summary({"athlete_id": "MIG_1", "athlete_name": "迁移虚构", "bw_kg": 70, "cmj_h_cm": 40,
                                "cmj_height_method": "impulse", "test_date": "2026-02-01"})
            # simulate a v2 database: drop the v3 table and ledger row
            conn = sqlite3.connect(dbp)
            conn.execute("DROP TABLE pilot_review_records")
            conn.execute("DELETE FROM schema_migrations WHERE version = 3")
            conn.execute("INSERT OR IGNORE INTO schema_migrations (version, applied_at, note) VALUES (2, 'x', 'v2')")
            conn.commit()
            before_payload = conn.execute("SELECT payload_json FROM test_sessions").fetchall()
            conn.close()
            db = WorkbenchDB(dbp)
            self.assertEqual(db.get_schema_version(), SCHEMA_VERSION)
            self.assertIsNotNone(db.last_backup_path)
            self.assertTrue(Path(db.last_backup_path).exists())
            integ = db.verify_integrity()
            self.assertTrue(integ["ok"])
            self.assertEqual(integ["counts"]["pilot_review_records"], 0)
            conn = sqlite3.connect(dbp)
            self.assertEqual(conn.execute("SELECT payload_json FROM test_sessions").fetchall(), before_payload)
            conn.close()
            # re-opening is idempotent: no new backup, same version
            db2 = WorkbenchDB(dbp)
            self.assertIsNone(db2.last_backup_path)
            self.assertEqual(db2.get_schema_version(), SCHEMA_VERSION)

    def test_pilot_http_endpoints_respect_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = WorkbenchService(Path(tmp) / "pilot_http.db")
            res = svc.ingest_summary({"athlete_id": "PH_1", "athlete_name": "接口虚构", "bw_kg": 70, "cmj_h_cm": 40,
                                      "cmj_height_method": "impulse", "test_date": "2026-02-01"})
            sid = res["session_id"]

            def call(handler, path, body):
                httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
                port = httpd.server_address[1]
                th = threading.Thread(target=httpd.serve_forever, daemon=True)
                th.start()
                try:
                    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode("utf-8"),
                                                 headers={"Content-Type": "application/json"}, method="POST")
                    try:
                        with urllib.request.urlopen(req) as resp:
                            return resp.status, json.loads(resp.read().decode("utf-8"))
                    except urllib.error.HTTPError as exc:
                        code = exc.code
                        exc.close()
                        return code, None
                finally:
                    httpd.shutdown()
                    httpd.server_close()

            review = {"pilot_id": "PH", "athlete_id": "PH_1", "session_id": sid, "arm": "baseline_workflow",
                      "reviewer_role": "coach_a", "sample_frame": "alerted", "needs_review": False}
            code, body = call(make_handler(svc, mode="local_research"), "/api/v1/pilot/review", review)
            self.assertEqual(code, 200)
            self.assertTrue(body["ok"])
            code, _ = call(make_handler(svc, mode="production_readonly"), "/api/v1/pilot/review", review)
            self.assertEqual(code, 403)
            code, exp = call(make_handler(svc, mode="production_readonly"), "/api/v1/pilot/export",
                             {"pilot_id": "PH", "salt": "salt-123456"})
            self.assertEqual(code, 200)
            self.assertNotIn("接口虚构", json.dumps(exp, ensure_ascii=False))
            code, _ = call(make_handler(None, mode="public_demo"), "/api/v1/pilot/export", {"pilot_id": "PH"})
            self.assertEqual(code, 404)


if __name__ == "__main__":
    unittest.main()

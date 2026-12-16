"""Partner force-plate CSV direct-import compatibility tests across Channel A, Channel B, and Commercial Gateway."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from backend.gateway import Gateway
from backend.metrics import Trial
from backend.server import WorkbenchService, make_handler
from backend.waveform_engine import generate_synthetic_cmj_waveform


class PartnerCsvImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "partner_test.db"
        self.service = WorkbenchService(self.db_path)
        self.gateway = Gateway(Path(self.tmp.name) / "licenses.db")
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.service, gateway=self.gateway))
        self.addCleanup(self.httpd.server_close)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.httpd.shutdown)

    def raw_post(self, path: str, body_bytes: bytes, content_type: str = "text/csv", extra_headers: dict | None = None):
        host, port = self.httpd.server_address
        conn = HTTPConnection(host, port, timeout=10)
        headers = {"Content-Type": content_type, "Host": f"127.0.0.1:{port}"}
        if extra_headers:
            headers.update(extra_headers)
        conn.request("POST", path, body=body_bytes, headers=headers)
        res = conn.getresponse()
        payload = json.loads(res.read().decode("utf-8"))
        conn.close()
        return res.status, payload

    def test_channel_a_dates_aliases_delimiters_blank_rows_and_flat_hop10(self) -> None:
        # Semicolon-delimited CSV with '#' header comments, Excel single-digit date, timestamp date,
        # camelCase/UPPERCASE aliases (athleteId, athleteName, massKg, CMJ_H_CM), trailing semicolon,
        # blank rows, Excel empty-cell rows, and flat 10-hop columns hop1_ct_ms..hop10_ct_ms.
        hop_cols = ";".join([f"hop{i}_ct_ms;hop{i}_ft_ms" for i in range(1, 11)])
        hop_vals_1 = ";".join([f"{180 + i};{460 - i * 2}" for i in range(1, 11)])
        hop_vals_2 = ";".join([";" for _ in range(1, 11)])
        csv_text = (
            "# Partner ForcePlate Software Export v2.4\n"
            f"athleteId;athleteName;testDate;sportPosition;massKg;SQ_1RM;CMJ_H_CM;CMJ_TTT_MS;{hop_cols};\n"
            "\n"
            f"PT_01;张测试;2026/5/4;basketball_guard;78.5;160;51.2;730;{hop_vals_1};\n"
            f"{';' * 28}\n"
            f"PT_02;李复测;2026-12-16 14:35:20;track_jumps;72.0;145;54.0;690;{hop_vals_2};\n"
        )
        res = self.service.ingest_csv_batch(csv_text)
        self.assertEqual((res["total_rows"], res["imported"], res["blocked"]), (2, 2, 0), res)

        a1 = self.service.get_athlete_analysis("PT_01")
        self.assertEqual(a1["test_date"], "2026-05-04")
        self.assertAlmostEqual(a1["diagnosis"]["derived"]["cmj_h_cm"], 51.2, places=1)
        self.assertTrue(a1["diagnosis"]["hop10_detail"]["available"])
        self.assertIsNotNone(a1["diagnosis"]["derived"]["rsi_10_5"])
        self.assertIsNotNone(a1["diagnosis"]["derived"]["sdi_10_pct"])

        a2 = self.service.get_athlete_analysis("PT_02")
        self.assertEqual(a2["test_date"], "2026-12-16")
        self.assertEqual(a2["athlete"]["sport_position"], "track_jumps")

        # Duplicate alias collision (athlete_id + athleteId) must be rejected cleanly
        with self.assertRaises(ValueError):
            self.service.ingest_csv_batch("athlete_id,athleteId,bw_kg\nA,A,75\n")

    def test_channel_a_raw_gbk_http_csv_upload(self) -> None:
        gbk_csv = (
            "athlete_id,athlete_name,team,sport_position,test_date,bw_kg,cmj_h_cm,sj_h_cm,sq_1rm\r\n"
            "GBK_01,王重庆,合作力台测试队,basketball_forward,2026/9/8,81.0,49.5,43.8,158\r\n"
        ).encode("gb18030")
        status, data = self.raw_post("/api/v1/ingest/csv", gbk_csv, content_type="text/csv; charset=gbk")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["imported"], 1)
        analysis = self.service.get_athlete_analysis("GBK_01")
        self.assertEqual(analysis["athlete"]["name"], "王重庆")
        self.assertEqual(analysis["athlete"]["team"], "合作力台测试队")
        self.assertEqual(analysis["test_date"], "2026-09-08")

    def test_channel_b_gateway_columns_variable_fs_and_missing_cell_guard(self) -> None:
        # 500 Hz dual-plate waveform using Gateway canonical column names Fz_left / Fz_right and time_ms
        syn_500 = generate_synthetic_cmj_waveform(
            bw_kg=78.0, cmj_h_cm=50.0, cmj_pf_bw=3.40, cmj_ttt_ms=750.0,
            asym_ecc_pct=5.0, asym_con_pct=3.0, tts_ms=920.0, land_pf_bw=3.5,
            micro_phase_lag_ms=12.0, fs=500, seed=77,
        )
        lines = ["# Dual-Plate Hardware 500Hz Export", "time_ms, Fz_left, Fz_right, athlete_id, slot, test_date,"]
        for idx, (fl, fr) in enumerate(zip(syn_500["fz_l"], syn_500["fz_r"])):
            t_ms = idx * 2.0
            lines.append(f"{t_ms:.1f}, {fl:.2f}, {fr:.2f}, ATH_A, DL-CMJ, 2026/12/16,")
        csv_500 = "\n".join(lines)

        status, res = self.raw_post("/api/v1/ingest/waveform?save_to_session=true", csv_500.encode("utf-8"))
        self.assertEqual(status, 200, res)
        self.assertEqual(res["waveform"]["fs"], 500)
        self.assertIsNotNone(res["saved_session_id"])
        self.assertAlmostEqual(res["waveform"]["extracted_metrics"]["cmj_h_cm"], 50.0, delta=3.0)
        self.assertGreater(abs(res["waveform"]["multifractal"]["micro_lag_ms"]), 4)

        # Missing force sample cell in the middle must raise 422 rather than silently dropping frames
        broken_lines = lines[:400] + ["800.0, , 390.0, ATH_A, DL-CMJ, 2026/12/16,"] + lines[401:]
        status_bad, res_bad = self.raw_post("/api/v1/ingest/waveform", "\n".join(broken_lines).encode("utf-8"))
        self.assertEqual(status_bad, 422, res_bad)

    def test_commercial_gateway_self_describing_csv_and_slot_aliases(self) -> None:
        # Self-describing DJ CSV with slot=DJ30, bw_kg=75, drop_cm=35, time_ms
        fs = 1000
        fz = np.array([0.0] * 180 + [1850.0] * 180 + [0.0] * 480 + [735.5] * 700)
        fz_l = fz * 0.52
        fz_r = fz * 0.48
        rows = ["# Partner Force Plate Raw Trial", "time_ms,Fz_L,Fz_R,slot,bw_kg,drop_cm"]
        for i in range(fz.size):
            rows.append(f"{i},{fz_l[i]:.2f},{fz_r[i]:.2f},DJ30,75.0,35")
        csv_dj = "\n".join(rows)

        # Zero external slot/massKg/dropCm needed when CSV carries them
        trial = Trial({"csv_text": csv_dj})
        self.assertEqual(trial.slot, "DJ")
        self.assertEqual(trial.mass, 75.0)
        self.assertEqual(trial.drop, 35.0)

        # Also works when UI passes canonical slot="DJ" while CSV carries alias "DJ30"
        status_prep, prep = self.raw_post("/api/v1/biomech/prepare?slot=DJ", csv_dj.encode("utf-8"))
        self.assertEqual(status_prep, 200, prep)
        self.assertEqual(prep["slot"], "DJ")
        self.assertEqual(prep["massKg"], 75.0)
        self.assertEqual(prep["dropCm"], 35.0)

        status_diag, diag = self.raw_post("/api/v1/biomech/diagnose", csv_dj.encode("utf-8"))
        self.assertEqual(status_diag, 200, diag)
        self.assertIn("DJ", diag["measured"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

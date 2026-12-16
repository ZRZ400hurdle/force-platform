"""Real signal, HTTP and unlimited real-time gateway tests."""
import json
import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from backend.cross_inference import diagnose
from backend.demo_curves import BW, demo, jump
from backend.gateway import Gateway
from backend.metrics import Trial
from backend.server import make_handler


def combine(*records):
    return dict(athleteId="01",sessionId="a",records=[
        dict(r,athleteId="01",sessionId="a") for r in records])


def imtp(peak, early):
    f = np.interp(np.arange(1800), [0, 499, 500, 750, 1100, 1500, 1799],
                  [1, 1, 1.1, peak*early, peak, peak, 1])
    return dict(slot="IMTP", fs=1000, massKg=80, Fz=(BW*f).tolist(),
                markers=dict(startMs=500,endMs=1799))


class Signals(unittest.TestCase):
    def test_raw_demo_outputs(self):
        cases = [diagnose(demo(i)) for i in "123"]
        self.assertEqual([r["rule"] for r in cases], ["A_STRENGTH","B_STIFF","D_ASYM"])
        a,b,c = cases
        self.assertAlmostEqual(a["cross"]["SL_DL_Ratio"]["L"],.41,places=2)
        self.assertAlmostEqual(a["cross"]["EUR"],1.23,places=2)
        self.assertEqual(b["measured"]["DJ"]["gctMs"],295)
        self.assertEqual({i["code"] for i in b["highlights"]},{"slow","impact"})
        self.assertEqual(c["risks"][0]["higher"],"右")
        self.assertAlmostEqual(c["risks"][0]["gap"],18.5,places=1)
        self.assertIn("D_BRAKE",[r["code"] for r in c["findings"]])
        self.assertIn("double",[i["code"] for i in c["highlights"]])
        for number, report in enumerate(cases,1):
            lengths = {r["slot"]:len(r["Fz"]) for r in demo(str(number))["records"]}
            for tag in report["highlights"]:
                self.assertTrue(0<=tag["startMs"]<tag["endMs"]<lengths[tag["slot"]])
            self.assertEqual(len(report["dimensions"]),4)
            self.assertNotIn("weekly_plan",json.dumps(report,allow_nan=False))

    def test_marker_recalculates_instead_of_hardcoded_labels(self):
        body = demo("1")
        body["records"][2]["markers"]["takeoffMs"] -= 50
        self.assertEqual(diagnose(body)["rule"], "A_BOTH")
        body["records"][1] = dict(jump("SL-CMJ-R",470),
            athleteId=body["athleteId"],sessionId=body["sessionId"])
        self.assertEqual(diagnose(body)["rule"],"A_SPEED")
        body["records"][1]["markers"]["pushMs"] = 1420
        with self.assertRaises(ValueError):
            diagnose(body)

    def test_sessions_and_slots(self):
        for field in ("athleteId","sessionId","slot"):
            body=demo("1")
            body["records"][1][field]="DL-CMJ" if field=="slot" else "mismatch"
            with self.assertRaises(ValueError):
                diagnose(body)

    def test_force_only_csv_and_sampling(self):
        text=(ROOT/"sample_data/raw_waveform_1000hz_demo.csv").read_text("utf-8")
        trial=Trial(dict(csv_text=text,fs=500))
        self.assertEqual(trial.fs,1000)
        self.assertIn("DL-CMJ",diagnose(trial.public())["measured"])
        rec=demo("1")["records"][0]
        for name in ["Fz_left","Fz_right","markers"]:
            rec.pop(name)
        rec.update(fs=500,Fz=rec["Fz"][::2])
        m=diagnose(rec)["measured"]["DL-CMJ"]
        self.assertAlmostEqual(m["flightMs"],600,places=3)
        self.assertNotIn("pushAsymPct",m)
        rec["Fz"][0]=float("nan")
        with self.assertRaises(ValueError):
            diagnose(rec)

    def test_hops_and_short_rebound(self):
        r=dict(slot="10-HOP",fs=1000,massKg=75,
               Fz=[0]*200+([1600]*195+[0]*210)*10+[740]*800)
        result = diagnose(r)
        self.assertEqual(result["measured"]["10-HOP"]["count"],10)
        self.assertEqual(result["rule"],"B_PUSH")
        self.assertEqual(diagnose(dict(r,slot="DJ"))["rule"],"B_PUSH")

    def test_maximum_and_conversion(self):
        self.assertEqual(diagnose(imtp(4.5,.79))["rule"],"C_SPEED")
        for peak, rule in [(5.4,"C_SPEED"),(3.2,"C_MAX")]:
            r=diagnose(combine(jump("DL-CMJ",600),imtp(peak,.85)))
            self.assertEqual(r["rule"],rule)
            self.assertAlmostEqual(r["cross"]["DSI"],r["measured"]["DL-CMJ"]["peakBW"]/peak)

    def test_signed_single_leg_boundaries(self):
        for flight,level in [(490,"green"),(470,"yellow"),(440,"red")]:
            d=diagnose(combine(jump("SL-CMJ-L",flight),jump("SL-CMJ-R",500)))
            self.assertEqual(d["risk"],level)
            if level!="green":
                self.assertEqual(d["risks"][0]["lower"],"左")

    def test_landing_and_flat_brake(self):
        rec=jump("DL-CMJ",600)
        rec["markers"]["brakeMs"]=565
        f=np.array(rec["Fz_left"])+np.array(rec["Fz_right"])
        f[565:811]=np.linspace(BW,BW*1.35,246)
        out=diagnose(dict(slot="DL-CMJ",markers=rec["markers"],Fz=f.tolist()))
        self.assertIn("flat",[t["code"] for t in out["highlights"]])
        self.assertGreater(diagnose(demo("3")["records"][1])["measured"]["LANDING"]["ttsMs"],1300)


class UnlimitedGatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.gate = Gateway()
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(None, gateway=self.gate))
        self.addCleanup(self.http.server_close)
        threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": .03}, daemon=True).start()
        self.addCleanup(self.http.shutdown)

    def call(self, path, body=None):
        conn = HTTPConnection(*self.http.server_address, timeout=10)
        headers = {"Content-Type": "application/json"}
        conn.request("POST" if body is not None else "GET", path, json.dumps(body) if body is not None else None, headers)
        res = conn.getresponse()
        raw = res.read()
        conn.close()
        return res.status, json.loads(raw) if "application/json" in res.getheader("Content-Type") else raw.decode()

    def test_unlimited_realtime_diagnose_without_quota_lock(self):
        self.assertEqual(self.call("/api/v1/health")[0], 200)
        demo_case = self.call("/api/v1/biomech/demos/1")[1]
        self.assertEqual(self.call("/api/v1/biomech/diagnose", {"records": []})[0], 422)
        # Simulate 35 consecutive real-time marker drag recalculations (previously locked at 20 with 402!)
        for _ in range(35):
            status, payload = self.call("/api/v1/biomech/diagnose", demo_case)
            self.assertEqual(status, 200)
            self.assertEqual(payload["rule"], "A_STRENGTH")
            self.assertNotIn("quota", payload)
        # No licenses.db file created anywhere
        self.assertFalse(list(Path(self.tmp.name).glob("*.db")))

    def test_concurrent_realtime_requests(self):
        demo_case = demo("2")
        with ThreadPoolExecutor(8) as pool:
            statuses = list(pool.map(lambda _: self.call("/api/v1/biomech/diagnose", demo_case)[0], range(24)))
        self.assertEqual(statuses, [200] * 24)

    def test_public_surface_isolation_and_zero_paywall_ui(self):
        for path in ("/api/v1/squad", "/api/v1/meta", "/js/app.js", "/js/offline.js",
                     "/api/v1/athletes/ATH_A/analysis", "/../backend/cross_inference.py",
                     "/api/v1/biomech/quota", "/api/v1/admin/licenses"):
            self.assertEqual(self.call(path)[0], 404)
        for path in ("/", "/quick.js", "/quick.css"):
            code, source = self.call(path)
            self.assertEqual(code, 200)
            self.assertNotRegex(source, "1[.]18|1[.]08|A_STRENGTH|B_STIFF|FP_ADMIN_TOKEN|coach_redlines|Quota Exhausted|剩余诊断算力配额|管理授权")

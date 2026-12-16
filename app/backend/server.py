"""
Black-Box Commercial API & Local Desktop Workbench Server.
Runs on Python 3 stdlib ThreadingHTTPServer (zero pip dependencies!).
Cleanly isolates hardware ingestion / frontend rendering from the proprietary
deterministic biomechanics, Mahalanobis, Bayesian, MF-DXA, ODE, and Override engines.

Endpoints:
  GET  /api/v1/health
  GET  /api/v1/meta                        (norm libraries, subtype catalog, API contract spec)
  GET  /api/v1/squad                       (full squad readiness traffic lights + DSI ellipse cohort)
  GET  /api/v1/athletes/<id>/analysis      (full diagnosis, 3-session trajectory, waveform overlay, prescription diff)
  POST /api/v1/athletes                    (create/update athlete)
  POST /api/v1/diagnose                    (stateless Black-Box API diagnosis — also powers live Sandbox sliders!)
  POST /api/v1/ingest/summary              (Channel A: single summary ingestion with Dirty Data Gate)
  POST /api/v1/ingest/csv                  (Channel A: batch CSV import with row-by-row Dirty Data Gate report)
  POST /api/v1/ingest/waveform             (Channel B: 1000Hz dual-plate Fz_L/Fz_R CSV/JSON signal processing + RB-YMFDXA)
  POST /api/v1/prescription/decision       (coach accept/reject override logged to SQLite)
  POST /api/v1/prescription/sync           (Head Coach one-click sync to weekly training plan)
  GET  /api/v1/audit/overrides             (recent coach rejection/acceptance feedback log)
  GET  /api/v1/export/latex?athlete_id=... (download bilingual .tex report)
  GET  /api/v1/export/html?athlete_id=...  (open printable clinical PDF-ready report)
"""

from __future__ import annotations

import csv
import io
import json
import mimetypes
import sys
import time
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse, unquote, quote

import numpy as np

from datetime import date
from . import APP_VERSION, standards
from .gateway import Gateway
from .license_store import GateError
from .coach import coach_brief, coach_squad_tags, coach_status
from .biomechanics_engine import (normalize_vendor_payload, run_full_diagnosis, validate_dirty_data,
                                   derive_metrics, determine_fallback_tier)
from .constants import ARCHETYPE_CATALOG, NORM_LIBRARIES, SUBTYPE_CATALOG
from .database import WorkbenchDB
from .prescription_engine import generate_prescription_diff
from .report_exporter import generate_latex_report, generate_printable_html_report
from .waveform_engine import analyze_cmj_waveform, generate_synthetic_cmj_waveform


APP_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = APP_DIR / "frontend"
DATA_DIR = APP_DIR.parent / "data"
DB_PATH = DATA_DIR / "workbench.db"


class WorkbenchService:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db = WorkbenchDB(db_path)

    def _usable_sessions(self, athlete_id, *, with_waveforms=False):
        # Keep malformed legacy rows out of cohort calculations without deleting them.
        valid, skipped = [], 0
        for session in self.db.get_sessions(athlete_id, with_waveforms=with_waveforms):
            try:
                n, _ = normalize_vendor_payload(session["payload"])
                if validate_dirty_data(n)["passed"]:
                    valid.append(session)
                    continue
            except (ValueError, TypeError, OverflowError):
                pass
            skipped += 1
        return valid, skipped

    def _collect_team_healthy_matrix(self, groups=None) -> list[list[float]]:
        """Builds empirical healthy baseline vectors from latest sessions of low-risk squad members."""
        mat: list[list[float]] = []
        if groups is None:
            groups = (self._usable_sessions(ath["id"])[0] for ath in self.db.list_athletes())
        for sessions in groups:
            if not sessions:
                continue
            latest = sessions[-1]["payload"]
            norm, _ = normalize_vendor_payload(latest)
            if any(norm[k] is None for k in ("cmj_asym_ecc", "tts_30_s", "sldj_l_ct_s", "sldj_r_ct_s")):
                continue
            ecc = abs(norm["cmj_asym_ecc"])
            tts = norm["tts_30_s"] * 1000
            sl_l_ct = norm["sldj_l_ct_s"] * 1000
            sl_r_ct = norm["sldj_r_ct_s"] * 1000
            sl_ct_diff = abs(sl_l_ct - sl_r_ct)
            ila = norm.get("sl_asym_override")
            if ila is None and norm["sldj_l_ft_s"] and norm["sldj_l_ct_s"] and norm["sldj_r_ft_s"] and norm["sldj_r_ct_s"]:
                rl = norm["sldj_l_ft_s"] / norm["sldj_l_ct_s"]
                rr = norm["sldj_r_ft_s"] / norm["sldj_r_ct_s"]
                ila = abs(rl - rr) / max(rl, rr) * 100.0
            if ila is None:
                continue
            # Include healthy reference cases only (avoid contaminating baseline with severe veto cases)
            if ecc <= 13.0 and ila <= 13.0 and tts <= 1250.0:
                mat.append([ecc, ila, sl_ct_diff, tts])
        return mat

    def _extract_history_metrics(self, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for s in sessions:
            norm, _ = normalize_vendor_payload(s["payload"])
            if not validate_dirty_data(norm)["passed"]:
                continue
            metrics, _ = derive_metrics(norm, determine_fallback_tier(norm), [])
            out.append({
                **metrics, "session_id": s["id"], "test_date": s["test_date"], "tier": s["tier"],
                "cmj_protocol": norm["cmj_protocol"], "cmj_height_method": norm["cmj_height_method"],
                "baseline_session": norm["baseline_session"],
                "session_rpe": norm.get("session_rpe"), "vbt_velocity_loss_pct": norm.get("vbt_velocity_loss_pct"),
            })
        return out

    def _build_pb_and_current_waveforms(
        self,
        latest_session: dict[str, Any],
        all_sessions: list[dict[str, Any]],
        diagnosis: dict[str, Any],
    ) -> dict[str, Any]:
        """Only measured, protocol-matched records can supply waveform comparisons."""
        current = latest_session.get("waveform")
        result = {"source": "summary_only", "current": None, "pb_baseline": None,
                  "braking_impulse_delta_ns": None, "ttt_delta_ms": None, "pb_date": None}
        if not current or not current.get("series"):
            return result
        result.update(source="channel_b_raw", current=current)
        n = diagnosis["normalized_input"]
        prior = []
        for session in all_sessions[:-1]:
            wf = session.get("waveform")
            if not wf or not wf.get("series"):
                continue
            old, _ = normalize_vendor_payload(session["payload"])
            if (old["cmj_protocol"], old["cmj_height_method"]) != (n["cmj_protocol"], n["cmj_height_method"]):
                continue
            if old["cmj_h_m"] is not None:
                prior.append((old["cmj_h_m"], session))
        if prior:
            best = max(prior, key=lambda pair: pair[0])[1]
            pb = best["waveform"]
            result.update(pb_baseline=pb, pb_date=best["test_date"])
            for label, key in (("braking_impulse_delta_ns", "braking_impulse_ns"), ("ttt_delta_ms", "cmj_ttt_ms")):
                new, old = (wf["extracted_metrics"].get(key) for wf in (current, pb))
                if new is not None and old is not None:
                    result[label] = round(new - old, 1)
        return result

    def get_squad_overview(self) -> dict[str, Any]:
        athletes = self.db.list_athletes()
        sessions_by_id = {ath["id"]: self._usable_sessions(ath["id"]) for ath in athletes}
        team_mat = self._collect_team_healthy_matrix(rows for rows, _ in sessions_by_id.values())
        roster = []
        dsi_points = []
        for ath in athletes:
            sessions, skipped = sessions_by_id[ath["id"]]
            if not sessions:
                continue
            latest = sessions[-1]
            hist_metrics = self._extract_history_metrics(sessions[:-1])
            payload = dict(latest["payload"])
            payload.setdefault("sport_position", ath["sport_position"])
            payload["test_date"] = latest["test_date"]
            diag = run_full_diagnosis(payload, history_sessions=hist_metrics, team_healthy_matrix=team_mat)
            d = diag["derived"]
            tags = coach_squad_tags(diag)
            roster.append({
                "coach_status": tags["coach_status"], "coach_tags": tags, "skipped_sessions": skipped,
                "athlete": ath,
                "session_id": latest["id"],
                "test_date": latest["test_date"],
                "session_count": len(sessions),
                "tier": diag["tier"],
                "readiness": diag["readiness"],
                "archetype": diag["archetype"],
                "cmj_group": diag["standards"]["today_label"],
                "monitoring": diag["standards"]["monitoring"],
                "gates": {
                    "p0_any_veto": diag["gates"]["p0_any_veto"],
                    "d_m2": diag["gates"]["safety_mahalanobis"]["d_m2"],
                    "bayes_prob_pct": diag["gates"]["bayesian_fatigue"]["posterior_prob_pct"],
                },
                "key_metrics": {
                    "bw_kg": d["bw_kg"],
                    "imtp_rel": d["imtp_rel"],
                    "imtp_is_proxy": d["imtp_is_proxy"],
                    "cmj_pf_bw": d["cmj_pf_bw"],
                    "dsi": d["dsi"],
                    "bcr": d["bcr"],
                    "eta_250": d["eta_250"],
                    "rsi_mod": d["rsi_mod"],
                    "dj30_rsi_ft": d["dj30_rsi_ft"],
                    "ila_rsi_pct": d["ila_rsi_pct"],
                    "tts_30_ms": d["tts_30_ms"],
                    "sdi_10_pct": d["sdi_10_pct"],
                },
                "triggered_count": len(diag["subtypes"]["triggered"]),
            })
            if not d["imtp_is_proxy"] and d["imtp_rel"] is not None and d["cmj_pf_bw"] is not None:
                dsi_points.append({
                    "athlete_id": ath["id"],
                    "name": ath["name"],
                    "jersey": ath["jersey"],
                    "x": d["imtp_rel"],
                    "y": d["cmj_pf_bw"],
                    "bcr": d["bcr"],
                    "eta_250": d["eta_250"],
                    "dsi": d["dsi"],
                    "eur": d["eur"],
                    "cmj_ttt_ms": d["cmj_ttt_ms"],
                    "rsi_mod": d["rsi_mod"],
                    "light": diag["readiness"]["light"],
                })

        # Compute real 95% confidence ellipse parameters for squad distribution in (IMTP_rel, CMJ_PF_BW) space
        ellipse = None
        if len(dsi_points) >= 3:
            xs = np.array([p["x"] for p in dsi_points], dtype=np.float64)
            ys = np.array([p["y"] for p in dsi_points], dtype=np.float64)
            cov = np.cov(xs, ys)
            eigvals, eigvecs = np.linalg.eigh(cov)
            order = eigvals.argsort()[::-1]
            eigvals, eigvecs = eigvals[order], eigvecs[:, order]
            # 95% confidence chi2(df=2) = 5.991
            rx = float(np.sqrt(max(0.02, eigvals[0] * 5.991)))
            ry = float(np.sqrt(max(0.02, eigvals[1] * 5.991)))
            angle_rad = float(np.arctan2(eigvecs[1, 0], eigvecs[0, 0]))
            ellipse = {
                "cx": round(float(np.mean(xs)), 3),
                "cy": round(float(np.mean(ys)), 3),
                "rx": round(rx, 3),
                "ry": round(ry, 3),
                "angle_rad": round(angle_rad, 4),
            }

        counts = {
            "total": len(roster),
            "red": sum(1 for r in roster if r["readiness"]["light"] == "RED"),
            "amber": sum(1 for r in roster if r["readiness"]["light"] == "AMBER"),
            "green": sum(1 for r in roster if r["readiness"]["light"] == "GREEN"),
        }
        return {
            "counts": counts,
            "roster": roster,
            "squad_dsi_points": dsi_points,
            "squad_confidence_ellipse": ellipse,
        }

    def get_athlete_analysis(self, athlete_id: str, norm_override: str | None = None) -> dict[str, Any]:
        ath = self.db.get_athlete(athlete_id)
        if not ath:
            raise KeyError(f"未找到运动员 ID: {athlete_id}")
        sessions, skipped = self._usable_sessions(athlete_id, with_waveforms=True)
        if not sessions:
            raise KeyError(f"运动员 {athlete_id} 尚无测试记录")

        team_mat = self._collect_team_healthy_matrix()
        latest = sessions[-1]
        hist_metrics = self._extract_history_metrics(sessions[:-1])
        all_hist = hist_metrics + self._extract_history_metrics([latest])

        # Find last L1/L2 macro archetype in case latest is L3
        last_macro = None
        for prev in reversed(sessions[:-1]):
            if prev["tier"] in ("L1", "L2"):
                p_pay = dict(prev["payload"])
                p_pay["sport_position"] = norm_override or ath["sport_position"]
                prev_diag = run_full_diagnosis(p_pay, team_healthy_matrix=team_mat)
                last_macro = prev_diag["archetype"]
                break

        payload = dict(latest["payload"])
        payload["sport_position"] = norm_override or payload.get("sport_position") or ath["sport_position"]
        payload["test_date"] = latest["test_date"]

        diag = run_full_diagnosis(
            payload,
            history_sessions=hist_metrics,
            team_healthy_matrix=team_mat,
            last_macro_archetype=last_macro,
            waveform_data=latest.get("waveform"),
        )
        decisions = self.db.get_coach_decisions(athlete_id, latest["id"])
        prescription = generate_prescription_diff(diag, coach_decisions=decisions)
        waveforms = self._build_pb_and_current_waveforms(latest, sessions, diag)

        # 3-session trajectory in (IMTP_rel, CMJ_PF_BW) plane
        trajectory = [
            {"date": h["test_date"], "x": h["imtp_rel"], "y": h["cmj_pf_bw"], "rsi_mod": h["rsi_mod"]}
            for h in all_hist
            if h["imtp_rel"] is not None and h["cmj_pf_bw"] is not None
            and h["imtp_is_proxy"] == diag["derived"]["imtp_is_proxy"]
            and h["cmj_protocol"] == diag["normalized_input"]["cmj_protocol"]
            and h["cmj_height_method"] == diag["normalized_input"]["cmj_height_method"]
        ][-3:]

        return {
            "athlete": ath, "skipped_sessions": skipped,
            "session_id": latest["id"],
            "test_date": latest["test_date"],
            "history": all_hist,
            "trajectory_3": trajectory,
            "diagnosis": diag,
            "coach_brief": coach_brief(diag, prescription, hist_metrics),
            "prescription": prescription,
            "waveforms": waveforms,
        }

    def run_stateless_diagnose(self, body: dict[str, Any]) -> dict[str, Any]:
        """Black-Box API stateless endpoint (also drives interactive sandbox sliders)."""
        t0 = time.perf_counter()
        athlete_id = body.get("athlete_id")
        team_mat = self._collect_team_healthy_matrix()
        hist_metrics: list[dict[str, Any]] = []
        decisions: dict[str, dict[str, Any]] = {}
        if athlete_id and self.db.get_athlete(athlete_id):
            sessions, _ = self._usable_sessions(athlete_id)
            body = dict(body)
            body.setdefault("sport_position", self.db.get_athlete(athlete_id)["sport_position"])
            if body.get("test_date"):
                sessions = [s for s in sessions if s["test_date"] <= body["test_date"]]
            hist_metrics = self._extract_history_metrics(sessions[:-1] if body.get("sandbox") else sessions)
            if sessions and body.get("sandbox"):
                decisions = self.db.get_coach_decisions(athlete_id, sessions[-1]["id"])

        diag = run_full_diagnosis(body, history_sessions=hist_metrics, team_healthy_matrix=team_mat)
        prescription = generate_prescription_diff(diag, coach_decisions=decisions)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "api_version": "v1.0-blackbox",
            "compute_ms": elapsed_ms,
            "coach_brief": coach_brief(diag, prescription, hist_metrics),
            "diagnosis": diag,
            "prescription": prescription,
        }

    def ingest_summary(self, body: dict[str, Any]) -> dict[str, Any]:
        """Channel A single-record ingestion with Dirty Data Gate enforcement."""
        athlete_id = str(body.get("athlete_id") or "").strip()
        if not athlete_id or athlete_id in (".", "..") or any(ord(ch) < 32 for ch in athlete_id):
            raise ValueError("请填写可识别的唯一运动员编号 athlete_id。")
        athlete = self.db.get_athlete(athlete_id)
        body = {**body, "athlete_id": athlete_id, "athlete_name": str(body.get("athlete_name") or "").strip(),
                "sport_position": body.get("sport_position") or (athlete or {}).get("sport_position") or "general"}
        json.dumps(body, allow_nan=False)
        norm, align_log = normalize_vendor_payload(body)
        dirty = validate_dirty_data(norm)
        if not dirty["passed"]:
            return {
                "accepted": False,
                "blocked_by_dirty_gate": True,
                "dirty_data_gate": dirty,
                "alignment_log": align_log,
            }

        body["test_date"] = norm["test_date"]
        # Validate the same derived data and coach cards before committing either table.
        diag = run_full_diagnosis(body)
        coach_brief(diag)
        sid = self.db.add_session(
            athlete_id=athlete_id,
            test_date=norm["test_date"],
            channel="A",
            tier=diag["tier"]["tier"],
            payload=body, profile=body,
        )
        return {
            "accepted": True,
            "session_id": sid,
            "athlete_id": athlete_id,
            "tier": diag["tier"],
            "dirty_data_gate": dirty,
            "alignment_log": align_log,
        }

    def ingest_csv_batch(self, csv_text: str) -> dict[str, Any]:
        """Channel A batch CSV import with row-by-row Dirty Data Gate enforcement."""
        reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff").strip()))
        headers = [col.strip() for col in (reader.fieldnames or [])]
        if "athlete_id" not in headers or len(set(headers)) != len(headers):
            raise ValueError("请保留唯一的 athlete_id 编号列，检查重复表头，使用英文逗号分隔。")
        results = []
        imported = 0
        blocked = 0
        for row_idx, row in enumerate(reader, start=2):
            clean_row = {k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
            aid = clean_row.get("athlete_id", "")
            try:
                if None in row or None in row.values():
                    raise ValueError("列数和表头不一致，请检查逗号和空列。")
                res = self.ingest_summary(clean_row)
            except (ValueError, TypeError, OverflowError) as exc:
                res = {"accepted": False, "dirty_data_gate": {"errors": [{"message": str(exc)}]}}
            if res["accepted"]:
                imported += 1
            else:
                blocked += 1
            results.append({
                "row": row_idx,
                "athlete_id": aid,
                "athlete_name": clean_row.get("athlete_name", aid),
                "accepted": res["accepted"],
                "tier": res.get("tier", {}).get("tier", "-"),
                "errors": [e["message"] for e in res["dirty_data_gate"]["errors"]],
                "alignment_notes": res.get("alignment_log", []),
            })
        return {
            "total_rows": len(results),
            "imported": imported,
            "blocked": blocked,
            "rows": results,
        }

    def ingest_waveform(self, body: dict[str, Any]) -> dict[str, Any]:
        """
        Channel B: 1000Hz dual-plate Fz_L(t), Fz_R(t) waveform ingestion & processing.
        Accepts either JSON arrays {fz_l, fz_r, fs} or raw CSV text {csv_text, fs}
        or demo preset {demo_mode: 'hidden_desync' | 'healthy_elite' | 'sj_cheat'}.
        """
        fs = int(body.get("fs") or 1000)
        test_type = str(body.get("test_type") or "CMJ").upper()
        athlete_id = body.get("athlete_id")
        save_to_session = str(body.get("save_to_session", "")).lower() in ("true", "1", "yes")

        if body.get("demo_mode"):
            mode = body["demo_mode"]
            if mode == "hidden_desync":
                # Total propulsive impulse difference < 3%, but 12ms micro-timing lag + braking burst!
                syn = generate_synthetic_cmj_waveform(
                    bw_kg=80.0, cmj_h_cm=50.5, cmj_pf_bw=3.35, cmj_ttt_ms=805.0,
                    asym_ecc_pct=4.5, asym_con_pct=2.4, tts_ms=1120.0, land_pf_bw=4.1,
                    micro_phase_lag_ms=12.0, fs=fs, seed=2026,
                )
            elif mode == "sj_cheat":
                syn = generate_synthetic_cmj_waveform(
                    bw_kg=78.0, cmj_h_cm=46.0, cmj_pf_bw=3.10, cmj_ttt_ms=780.0,
                    asym_ecc_pct=3.0, asym_con_pct=2.0, tts_ms=940.0, land_pf_bw=3.5,
                    micro_phase_lag_ms=0.0, fs=fs, seed=303,
                )
                test_type = "SJ"
            else:
                syn = generate_synthetic_cmj_waveform(
                    bw_kg=80.0, cmj_h_cm=55.5, cmj_pf_bw=3.75, cmj_ttt_ms=710.0,
                    asym_ecc_pct=2.2, asym_con_pct=1.6, tts_ms=870.0, land_pf_bw=3.3,
                    micro_phase_lag_ms=0.0, fs=fs, seed=101,
                )
            fz_l, fz_r = syn["fz_l"], syn["fz_r"]
        elif body.get("csv_text"):
            reader = csv.DictReader(io.StringIO(body["csv_text"].lstrip("\ufeff").strip()))
            l_list, r_list = [], []
            for r in reader:
                # Flexible column detection (fz_l/fz_r, Fz_L/Fz_R, left_n/right_n)
                l_val = r.get("fz_l") or r.get("Fz_L") or r.get("left_n") or r.get("Left_Fz") or r.get("L")
                r_val = r.get("fz_r") or r.get("Fz_R") or r.get("right_n") or r.get("Right_Fz") or r.get("R")
                if l_val is not None and r_val is not None:
                    l_list.append(float(l_val))
                    r_list.append(float(r_val))
            if len(l_list) < 200:
                raise ValueError("CSV 波形列识别失败或采样点不足（需要列名 Fz_L 与 Fz_R，且至少 0.8s 采样）。")
            fz_l = np.array(l_list, dtype=np.float64)
            fz_r = np.array(r_list, dtype=np.float64)
        else:
            fz_l = np.asarray(body.get("fz_l", []), dtype=np.float64)
            fz_r = np.asarray(body.get("fz_r", []), dtype=np.float64)

        wf_analysis = analyze_cmj_waveform(fz_l, fz_r, fs=fs, test_type=test_type)

        saved_session_id = None
        em = wf_analysis["extracted_metrics"]
        decision = None
        if test_type == "CMJ":
            # A CMJ session cannot inherit prior IMTP, SJ or 30 cm landing measurements.
            payload = {k: v for k, v in em.items() if k.startswith("cmj_")}
            payload.update({k: body[k] for k in ("baseline_session", "baseline_rsi_mod", "baseline_asym_pct",
                            "quartile_p1_median_ns", "quartile_p2_median_ns", "cmj_protocol") if k in body})
            athlete = self.db.get_athlete(athlete_id) if athlete_id else None
            payload.update(bw_kg=wf_analysis["calibration"]["bw_kg"],
                           test_date=body.get("test_date") or date.today().isoformat(),
                           sport_position=body.get("sport_position") or (athlete or {}).get("sport_position", "general"))
            histories = self._usable_sessions(athlete_id)[0] if athlete else []
            prior = [s for s in histories if s["test_date"] <= payload["test_date"]]
            diag = run_full_diagnosis(payload, self._extract_history_metrics(prior), waveform_data=wf_analysis)
            decision = diag["standards"]
            if save_to_session and athlete and em["tts_stable_end"] and diag["dirty_data_gate"]["passed"] and not body.get("demo_mode"):
                saved_session_id = self.db.add_session(
                    athlete_id=athlete_id, test_date=payload["test_date"], channel="B",
                    tier=diag["tier"]["tier"], payload=payload, waveform=wf_analysis,
                )

        return {
            "test_type": test_type,
            "saved_session_id": saved_session_id,
            "standards": decision,
            "waveform": wf_analysis,
        }


def make_handler(service: WorkbenchService | None, *, gateway=None):
    # The commercial server has no access to athlete archives or the research frontend.
    gateway = gateway or Gateway(service.db.db_path.with_name("licenses.db"))
    commercial = service is None

    class WorkbenchHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            # Keep launcher silent / tidy
            pass

        def _send_json(self, obj: Any, status: int = 200) -> None:
            data = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _send_bytes(self, data: bytes, content_type: str, status: int = 200, filename: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            if commercial:
                self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
            self.send_header("Content-Length", str(len(data)))
            if filename:
                self.send_header("Content-Disposition", "attachment; filename=\"forceplate_report.tex\"; "
                                 "filename*=UTF-8''" + quote(filename, safe=""))
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 32*1024*1024:
                raise GateError(413, "Payload too large", "请缩短采样片段。")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            value = json.loads(raw.decode("utf-8"))
            if not isinstance(value, dict):
                raise ValueError("请求必须为 JSON 对象。")
            return value

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Allow", "GET, POST, OPTIONS")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            try:
                gateway.check_origin(self)
                if path == "/api/v1/health":
                    return self._send_json({
                        "status": "ok",
                        "service": "force-plate-biomechanics-workbench",
                        "engine_mode": "deterministic-blackbox-api",
                    "version": APP_VERSION,
                        "mode": "gateway" if commercial else "research",
                    "standards_version": standards.VERSION,
                    })

                if gateway.get(self, path, commercial):
                    return
                if path == "/api/v1/meta":
                    return self._send_json({
                        "norm_libraries": [
                            {"key": k, "label": v["label"], "code": v["code"]}
                            for k, v in NORM_LIBRARIES.items()
                        ],
                    "standards_version": standards.VERSION,
                    "standard_fields": standards.FIELDS,
                        "subtype_catalog": list(SUBTYPE_CATALOG.values()),
                        "archetype_catalog": list(ARCHETYPE_CATALOG.values()),
                        "api_contract": {
                            "base_url": "/api/v1",
                            "isolation_model": "硬件采集层/前端渲染层与云端黑盒算法引擎物理隔离：仅传输 JSON 特征或 1000Hz Fz(t) 力流，返回结构化诊断 JSON、图表坐标与课表 Diff 补丁。",
                            "endpoints": [
                                {"method": "POST", "path": "/api/v1/diagnose", "desc": "无状态黑盒诊断：输入 11 项标量（兼容 VALD/Hawkin/国产净力口径），返回四维 Z-Score、双门控、14 亚型与 P0–P3 课表 Diff"},
                                {"method": "POST", "path": "/api/v1/ingest/summary", "desc": "通道 A 单次评测入库（内置生理学 Dirty Data Gate 拦截）"},
                                {"method": "POST", "path": "/api/v1/ingest/csv", "desc": "通道 A 批量 CSV 导入（逐行清洗、口径换算、脏数据拦截报告）"},
                                {"method": "POST", "path": "/api/v1/ingest/waveform", "desc": "通道 B 双板 1000Hz Fz(t) 原始波形切分、冲量积分与 RB-YMFDXA/MBDI 多重分形协同解算"},
                                {"method": "POST", "path": "/api/v1/prescription/decision", "desc": "记录教练对单条 Diff 覆写的采纳/驳回偏好用于规则调优"},
                                {"method": "GET", "path": "/api/v1/export/latex?athlete_id=ATH_A", "desc": "导出 XeLaTeX 双语临床诊断评估源码 (.tex)"},
                            ],
                        },
                    })

                if path == "/api/v1/squad":
                    return self._send_json(service.get_squad_overview())

                if path.startswith("/api/v1/athletes/") and path.endswith("/analysis"):
                    parts = path.strip("/").split("/")
                    athlete_id = unquote(parts[3])
                    norm_ov = qs.get("norm", [None])[0]
                    return self._send_json(service.get_athlete_analysis(athlete_id, norm_override=norm_ov))

                if path == "/api/v1/audit/overrides":
                    return self._send_json({"items": service.db.list_override_audit(40)})

                if path == "/api/v1/export/latex":
                    aid = qs.get("athlete_id", [""])[0]
                    if not aid:
                        raise ValueError("导出前请指定运动员编号。")
                    norm_ov = qs.get("norm", [None])[0]
                    res = service.get_athlete_analysis(aid, norm_override=norm_ov)
                    if "session" in qs and str(res["session_id"]) != qs["session"][0]:
                        return self._send_json({"error": "该队员已有更新记录，请刷新后再导出。"}, status=409)
                    tex = generate_latex_report(
                        res["athlete"], res["diagnosis"], res["prescription"],
                        (res["waveforms"]["current"] or {}).get("multifractal"), brief=res["coach_brief"],
                        tier=qs.get("tier", ["regular"])[0], focus=qs.get("focus", [""])[0],
                    )
                    return self._send_bytes(
                        tex.encode("utf-8"),
                        "application/x-tex; charset=utf-8",
                        filename=f"forceplate_report_{aid}.tex",
                    )

                if path == "/api/v1/export/html":
                    aid = qs.get("athlete_id", [""])[0]
                    if not aid:
                        raise ValueError("导出前请指定运动员编号。")
                    norm_ov = qs.get("norm", [None])[0]
                    res = service.get_athlete_analysis(aid, norm_override=norm_ov)
                    if "session" in qs and str(res["session_id"]) != qs["session"][0]:
                        return self._send_json({"error": "该队员已有更新记录，请刷新后再导出。"}, status=409)
                    doc = generate_printable_html_report(
                        res["athlete"], res["diagnosis"], res["prescription"],
                        (res["waveforms"]["current"] or {}).get("multifractal"), brief=res["coach_brief"],
                        tier=qs.get("tier", ["regular"])[0], focus=qs.get("focus", [""])[0],
                    )
                    return self._send_bytes(doc.encode("utf-8"), "text/html; charset=utf-8")

                # Static frontend assets
                rel = "index.html" if path in ("/", "") else path.lstrip("/")
                file_path = (FRONTEND_DIR / rel).resolve()
                if not file_path.is_relative_to(FRONTEND_DIR.resolve()) or not file_path.is_file():
                    return self._send_json({"error": f"Not found: {path}"}, status=404)
                ctype, _ = mimetypes.guess_type(str(file_path))
                if not ctype:
                    ctype = "application/octet-stream"
                if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                    ctype += "; charset=utf-8"
                return self._send_bytes(file_path.read_bytes(), ctype)

            except GateError as exc:
                return self._send_json(exc.payload, exc.status)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, status=400)
            except KeyError as exc:
                return self._send_json({"error": str(exc)}, status=404)
            except Exception as exc:
                traceback.print_exc()
                return self._send_json({"error": str(exc)}, status=500)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                gateway.check_origin(self)
                body = self._read_json_body()
                if gateway.post(self, path, body, service):
                    return

                if path == "/api/v1/athletes":
                    ath = service.db.upsert_athlete(body)
                    return self._send_json({"athlete": ath})

                if path == "/api/v1/ingest/summary":
                    res = service.ingest_summary(body)
                    return self._send_json(res, status=200 if res["accepted"] else 422)

                if path == "/api/v1/ingest/csv":
                    csv_text = body.get("csv_text", "")
                    return self._send_json(service.ingest_csv_batch(csv_text))

                if path == "/api/v1/ingest/waveform":
                    return self._send_json(service.ingest_waveform(body))

                if path == "/api/v1/prescription/decision":
                    saved = service.db.save_coach_decision(
                        athlete_id=body["athlete_id"],
                        session_id=body.get("session_id"),
                        rule_id=body["rule_id"],
                        status=body["status"],
                        reason=body.get("reason", ""),
                    )
                    return self._send_json(saved)

                if path == "/api/v1/prescription/sync":
                    log = service.db.log_plan_sync(
                        athlete_id=body["athlete_id"],
                        session_id=body.get("session_id"),
                        summary=body.get("summary", {}),
                        synced_by=body.get("synced_by", "主教练作战屏"),
                    )
                    return self._send_json(log)

                return self._send_json({"error": f"Unknown endpoint: {path}"}, status=404)

            except GateError as exc:
                return self._send_json(exc.payload, exc.status)
            except (ValueError, TypeError, OverflowError) as exc:
                return self._send_json({"error": str(exc) if isinstance(exc,ValueError) else "请核对输入格式和单位。"}, status=422)
            except Exception as exc:
                traceback.print_exc()
                return self._send_json({"error": str(exc)}, status=500)

    return WorkbenchHandler


def run_server(host: str = "127.0.0.1", port: int = 18765, db_path: Path = DB_PATH, *, research=False) -> None:
    service = WorkbenchService(db_path=db_path) if research else None
    gate = Gateway(Path(db_path).with_name("licenses.db"))
    httpd = ThreadingHTTPServer((host, port), make_handler(service, gateway=gate))
    print(f"[ForcePlate Workbench] Running at http://{host}:{port}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    import os
    p = next((int(arg) for arg in sys.argv[1:] if arg.isdigit()), int(os.getenv("FP_PORT", "18765")))
    run_server(host=os.getenv("FP_HOST", "127.0.0.1"), port=p,
               research="--research" in sys.argv or os.getenv("FP_RESEARCH") == "1")

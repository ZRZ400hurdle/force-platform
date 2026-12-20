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
from . import APP_VERSION, athlete_overview, group_csv, standards
from .gateway import Gateway
from .license_store import GateError
from .coach import coach_brief, coach_squad_tags, coach_status
from .coach_radar import RTP_TESTS, build_radar, number, protocol_key, quality_summary, rtp_values
from .biomechanics_engine import (normalize_vendor_payload, parse_flexible_date, run_full_diagnosis,
                                   validate_dirty_data, derive_metrics, determine_fallback_tier)
from .metrics import _channels, parse_waveform_csv
from .partner_csv import ISO_TYPES, iso_peaks, isometric_channels
from .partner_csv import decode_partner_csv_bytes, is_partner_waveform_csv, process_partner_csv
from .constants import ARCHETYPE_CATALOG, NORM_LIBRARIES, SUBTYPE_CATALOG
from .database import WorkbenchDB
from .prescription_engine import generate_prescription_diff
from .progress_report import build_progress_report, summarize_squad_progress
from .report_exporter import generate_latex_report, generate_printable_html_report, generate_squad_leaderboard_html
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

    def _extract_history_metrics(self, sessions: list[dict[str, Any]], *, default_sex: str | None = None) -> list[dict[str, Any]]:
        out = []
        for s in sessions:
            pay = dict(s["payload"])
            if not pay.get("sex") and not pay.get("gender") and default_sex:
                pay["sex"] = default_sex
            norm, _ = normalize_vendor_payload(pay)
            if not validate_dirty_data(norm)["passed"]:
                continue
            metrics, _ = derive_metrics(norm, determine_fallback_tier(norm), [])
            out.append({
                **metrics, "session_id": s["id"], "test_date": s["test_date"], "tier": s["tier"],
                "channel": s.get("channel", "A"),
                "sex": norm.get("sex"),
                "cmja_h_cm": norm.get("cmja_h_cm"),
                "cmj_protocol": norm["cmj_protocol"], "cmj_height_method": norm["cmj_height_method"],
                "baseline_session": norm["baseline_session"],
                "radar_protocol": protocol_key(norm, s["channel"]),
                "radar_mass_drift": bool(isinstance(pay.get("radar_qc"), dict) and pay["radar_qc"].get("mass_drift")),
                "rtp": rtp_values(pay, metrics),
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
            ath_sex = ath.get("sex")
            hist_metrics = self._extract_history_metrics(sessions[:-1], default_sex=ath_sex)
            payload = dict(latest["payload"])
            payload.setdefault("sport_position", ath["sport_position"])
            if not payload.get("sex") and ath_sex:
                payload["sex"] = ath_sex
            payload["test_date"] = latest["test_date"]
            diag = run_full_diagnosis(payload, history_sessions=hist_metrics, team_healthy_matrix=team_mat)
            d = diag["derived"]
            tags = coach_squad_tags(diag)
            waveform = self.db.get_session_waveform(latest["id"]) if latest["channel"] == "B" else None
            radar = build_radar(diag, payload, hist_metrics, latest["test_date"], latest["channel"], waveform)
            all_hist_sq = hist_metrics + self._extract_history_metrics([latest], default_sex=ath_sex)
            roster.append({
                "risk_radar": {key: radar[key] for key in ("trend", "qc", "rebound", "sides", "safety", "measures", "monitor")},
                "coach_status": tags["coach_status"], "coach_tags": tags, "skipped_sessions": skipped,
                "progress_summary": summarize_squad_progress(ath, all_hist_sq),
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

    def get_athlete_analysis(
        self,
        athlete_id: str,
        norm_override: str | None = None,
        session_id: int | str | None = None,
    ) -> dict[str, Any]:
        ath = self.db.get_athlete(athlete_id)
        if not ath:
            raise KeyError(f"未找到运动员 ID: {athlete_id}")
        sessions, skipped = self._usable_sessions(athlete_id, with_waveforms=True)
        if not sessions:
            raise KeyError(f"运动员 {athlete_id} 尚无测试记录")

        sessions_list = [
            {"id": s["id"], "test_date": s["test_date"], "tier": s["tier"], "channel": s["channel"]}
            for s in sessions
        ]
        sel_idx = len(sessions) - 1
        if session_id not in (None, ""):
            target_sid = int(session_id)
            found_idx = next((i for i, s in enumerate(sessions) if s["id"] == target_sid), None)
            if found_idx is None:
                raise KeyError(f"未找到场次 ID: {session_id}")
            sel_idx = found_idx

        team_mat = self._collect_team_healthy_matrix()
        latest = sessions[sel_idx]
        prior_sessions = sessions[:sel_idx]
        ath_sex = ath.get("sex")
        hist_metrics = self._extract_history_metrics(prior_sessions, default_sex=ath_sex)
        all_hist = hist_metrics + self._extract_history_metrics([latest], default_sex=ath_sex)

        # Find last L1/L2 macro archetype in case latest is L3
        last_macro = None
        for prev in reversed(prior_sessions):
            if prev["tier"] in ("L1", "L2"):
                p_pay = dict(prev["payload"])
                p_pay["sport_position"] = norm_override or ath["sport_position"]
                if not p_pay.get("sex") and ath_sex:
                    p_pay["sex"] = ath_sex
                prev_diag = run_full_diagnosis(p_pay, team_healthy_matrix=team_mat)
                last_macro = prev_diag["archetype"]
                break

        payload = dict(latest["payload"])
        payload["sport_position"] = norm_override or payload.get("sport_position") or ath["sport_position"]
        if not payload.get("sex") and ath_sex:
            payload["sex"] = ath_sex
        payload["test_date"] = latest["test_date"]

        diag = run_full_diagnosis(
            payload,
            history_sessions=hist_metrics,
            team_healthy_matrix=team_mat,
            last_macro_archetype=last_macro,
            waveform_data=latest.get("waveform"),
        )
        if isinstance(payload.get("csv_results"), dict):
            diag["csv_results"] = payload["csv_results"]
        decisions = self.db.get_coach_decisions(athlete_id, latest["id"])
        prescription = generate_prescription_diff(diag, coach_decisions=decisions)
        waveforms = self._build_pb_and_current_waveforms(latest, sessions[:sel_idx + 1], diag)

        # 3-session trajectory in (IMTP_rel, CMJ_PF_BW) plane
        trajectory = [
            {"date": h["test_date"], "x": h["imtp_rel"], "y": h["cmj_pf_bw"], "rsi_mod": h["rsi_mod"]}
            for h in all_hist
            if h["imtp_rel"] is not None and h["cmj_pf_bw"] is not None
            and h["imtp_is_proxy"] == diag["derived"]["imtp_is_proxy"]
            and h["cmj_protocol"] == diag["normalized_input"]["cmj_protocol"]
            and h["cmj_height_method"] == diag["normalized_input"]["cmj_height_method"]
        ][-3:]

        radar = build_radar(diag, payload, hist_metrics, latest["test_date"], latest["channel"], waveforms["current"])
        # A weights-only follow-up should not hide the last tested landing. Keep
        # this separate from today's traffic light, paired metrics and roster.
        mechanics = {"support", "landing", "bounce", "repeat", "push", "posterior", "calf"}
        if not any(m["track"] in mechanics for m in radar["measures"]) and not radar["rebound"]:
            for previous in reversed(prior_sessions):
                prior = dict(previous["payload"])
                if not prior.get("sex") and ath_sex:
                    prior["sex"] = ath_sex
                if isinstance(prior.get("radar_qc"), dict) and prior["radar_qc"].get("mass_drift"):
                    continue
                prior_diag = run_full_diagnosis(prior)
                past = build_radar(prior_diag, prior, [], previous["test_date"], previous["channel"],
                                   previous.get("waveform"))
                tested = [m for m in past["measures"] if m["track"] in mechanics]
                if tested or past["rebound"]:
                    radar["prior_mechanics"] = {"date": previous["test_date"], "measures": tested,
                                                "rebound": past["rebound"]}
                    break
        return {
            "athlete": ath, "skipped_sessions": skipped,
            "session_id": latest["id"],
            "sessions_list": sessions_list,
            "test_date": latest["test_date"],
            "history": all_hist,
            "risk_radar": radar,
            "rtp_history": [{"id": row["session_id"], "date": row["test_date"],
                             "protocol": row["radar_protocol"], "metrics": row["rtp"]}
                            for row in hist_metrics if row["rtp"] and not row["radar_mass_drift"]],
            "trajectory_3": trajectory,
            "diagnosis": diag,
            "coach_brief": coach_brief(diag, prescription, hist_metrics),
            "progress_report": build_progress_report(ath, all_hist),
            "prescription": prescription,
            "waveforms": waveforms,
        }

    def get_athlete_progress(
        self,
        athlete_id: str,
        session_id: int | str | None = None,
    ) -> dict[str, Any]:
        ath = self.db.get_athlete(athlete_id)
        if not ath:
            raise KeyError(f"未找到运动员 ID: {athlete_id}")
        sessions, skipped = self._usable_sessions(athlete_id, with_waveforms=False)
        if not sessions:
            raise KeyError(f"运动员 {athlete_id} 尚无测试记录")
        sel_idx = len(sessions) - 1
        if session_id not in (None, ""):
            target_sid = int(session_id)
            found_idx = next((i for i, s in enumerate(sessions) if s["id"] == target_sid), None)
            if found_idx is None:
                raise KeyError(f"未找到场次 ID: {session_id}")
            sel_idx = found_idx
        hist = self._extract_history_metrics(sessions[: sel_idx + 1], default_sex=ath.get("sex"))
        report = build_progress_report(ath, hist)
        report["skipped_sessions"] = skipped
        report["session_id"] = sessions[sel_idx]["id"]
        return report

    def run_stateless_diagnose(self, body: dict[str, Any]) -> dict[str, Any]:
        """Black-Box API stateless endpoint (also drives interactive sandbox sliders)."""
        t0 = time.perf_counter()
        athlete_id = body.get("athlete_id")
        team_mat = self._collect_team_healthy_matrix()
        hist_metrics: list[dict[str, Any]] = []
        decisions: dict[str, dict[str, Any]] = {}
        ath_rec = self.db.get_athlete(athlete_id) if athlete_id else None
        if ath_rec:
            sessions, _ = self._usable_sessions(athlete_id)
            body = dict(body)
            body.setdefault("sport_position", ath_rec["sport_position"])
            if not body.get("sex") and not body.get("gender") and ath_rec.get("sex"):
                body["sex"] = ath_rec["sex"]
            if body.get("test_date"):
                sessions = [s for s in sessions if s["test_date"] <= body["test_date"]]
            hist_metrics = self._extract_history_metrics(
                sessions[:-1] if body.get("sandbox") else sessions,
                default_sex=ath_rec.get("sex"),
            )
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

    _HEADER_ALIASES = {
        "athlete_id": "athlete_id",
        "athleteid": "athlete_id",
        "athlete_code": "athlete_id",
        "编号": "athlete_id",
        "运动员编号": "athlete_id",
        "athlete_name": "athlete_name",
        "athletename": "athlete_name",
        "name": "athlete_name",
        "姓名": "athlete_name",
        "运动员姓名": "athlete_name",
        "sex": "sex",
        "gender": "sex",
        "性别": "sex",
        "jersey": "jersey",
        "jersey_no": "jersey",
        "号码": "jersey",
        "球衣号": "jersey",
        "team": "team",
        "team_name": "team",
        "队伍": "team",
        "队名": "team",
        "sport_position": "sport_position",
        "sportposition": "sport_position",
        "position": "sport_position",
        "专项": "sport_position",
        "专项位置": "sport_position",
        "位置": "sport_position",
        "test_date": "test_date",
        "testdate": "test_date",
        "date": "test_date",
        "测试日期": "test_date",
        "日期": "test_date",
        "体重": "bw_kg",
        "体重(kg)": "bw_kg",
        "体重_kg": "bw_kg",
        "下蹲跳高度": "cmj_h_cm",
        "下蹲跳高度(cm)": "cmj_h_cm",
        "cmj高度": "cmj_h_cm",
        "cmj高度(cm)": "cmj_h_cm",
        "静蹲跳高度": "sj_h_cm",
        "静蹲跳高度(cm)": "sj_h_cm",
        "sj高度": "sj_h_cm",
        "sj高度(cm)": "sj_h_cm",
        "起跳耗时": "cmj_ttt_ms",
        "起跳耗时(ms)": "cmj_ttt_ms",
        "全力上拉峰值": "imtp_pf_bw",
        "imtp峰值(bw)": "imtp_pf_bw",
        "imtp峰值(n)": "imtp_pf_n",
        "深蹲": "sq_1rm",
        "深蹲(kg)": "sq_1rm",
        "深蹲1rm": "sq_1rm",
        "硬拉": "dl_1rm",
        "硬拉(kg)": "dl_1rm",
        "硬拉1rm": "dl_1rm",
        "高翻": "pc_1rm",
        "高翻(kg)": "pc_1rm",
        "高翻1rm": "pc_1rm",
        "落地稳定时间": "tts_30_ms",
        "落地稳定时间(ms)": "tts_30_ms",
    }

    def ingest_summary(self, body: dict[str, Any]) -> dict[str, Any]:
        """Channel A single-record ingestion with Dirty Data Gate enforcement."""
        folded = {str(k).strip().lower(): v for k, v in body.items() if isinstance(k, str)}
        raw_aid = body.get("athlete_id") or body.get("athleteId") or folded.get("athlete_id") or folded.get("athleteid") or ""
        athlete_id = str(raw_aid).strip()
        if not athlete_id or athlete_id in (".", "..") or any(ord(ch) < 32 for ch in athlete_id):
            raise ValueError("请填写可识别的唯一运动员编号 athlete_id。")
        athlete = self.db.get_athlete(athlete_id)
        raw_name = body.get("athlete_name") or body.get("athleteName") or folded.get("athlete_name") or folded.get("athletename") or folded.get("name") or ""
        raw_pos = body.get("sport_position") or body.get("sportPosition") or folded.get("sport_position") or folded.get("sportposition") or folded.get("position")
        raw_team = body.get("team") or folded.get("team") or folded.get("team_name") or ""
        raw_jersey = body.get("jersey") or folded.get("jersey") or folded.get("jersey_no") or ""
        raw_sex = body.get("sex") or body.get("gender") or folded.get("sex") or folded.get("gender") or (athlete or {}).get("sex")
        body = {
            **body,
            "athlete_id": athlete_id,
            "athlete_name": str(raw_name).strip(),
            "sport_position": (str(raw_pos).strip() if raw_pos else "") or (athlete or {}).get("sport_position") or "general",
            **({"sex": str(raw_sex).strip()} if raw_sex else {}),
        }
        if raw_team:
            body["team"] = str(raw_team).strip()
        if raw_jersey:
            body["jersey"] = str(raw_jersey).strip()
        # Quality badges come from the trial processor, never a summary form or CSV.
        body.pop("csv_results", None)
        body.pop("radar_qc", None)
        body.pop("radar_pogo", None)
        if body.get("vendor") == "dual_plate_partner":
            body.pop("vendor", None)
        for key, (label, _, left, right) in RTP_TESTS.items():
            if key == "sl_cmj":
                continue
            for field in (left, right):
                if body.get(field) in (None, ""):
                    body.pop(field, None)
                    continue
                value = number(body[field], positive=True)
                if value is None or value > 300:
                    raise ValueError(f"{label}需为大于 0 且不超过 300 的 N/kg 数值。")
                body[field] = value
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

    def ingest_partner_csv(
        self,
        raw_csv: bytes | str,
        *,
        filename: str | None = None,
        bw_kg_override: float | None = None,
        is_prefiltered: bool = True,
        allow_light_smooth: bool = False,
        deduplicate: bool = False,
        save_to_db: bool = True,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Partner Dual-Plate Force-Time CSV Ingestion -> Trial-Level QC -> Core Kinetics -> Coach Decision Engine.
        Returns both Channel-A compatible batch import summary (`rows`, `imported`, `blocked`)
        and rich per-athlete reports (`athlete_reports`) with `diagnosis` and `coach_brief`.
        """
        if filename and any(tag in filename.lower() for tag in ("unscored", "未计分")):
            raise ValueError("未计分文件不能单独写入正式成绩，请同时选择合格波形与试次索引。")
        decoded, _ = decode_partner_csv_bytes(raw_csv)
        if group_csv.is_register(decoded):
            return self.ingest_group([{"name":filename or "index.csv", "text":decoded}], deduplicate, save_to_db)
        processed = process_partner_csv(
            raw_csv,
            filename=filename,
            bw_kg_override=bw_kg_override,
            default_is_prefiltered=is_prefiltered,
            allow_light_smooth=allow_light_smooth,
            overrides=overrides,
        )
        return self._save_partner(processed, deduplicate, save_to_db)

    def ingest_group(self, files, deduplicate=True, save_to_db=True):
        return self._save_partner(group_csv.parse_files(files), deduplicate, save_to_db)

    def _save_partner(self, processed, deduplicate, save_to_db):
        rows_out: list[dict[str, Any]] = []
        athlete_reports: list[dict[str, Any]] = []
        imported = 0
        skipped_duplicates = 0
        blocked = 0

        for idx, sess in enumerate(processed["athlete_sessions"], start=1):
            aid = sess["athlete_id"]
            aname = sess["athlete_name"]
            payload = dict(sess["workbench_payload"])
            wf = sess["primary_waveform"]
            summary = sess["summary"]
            scored = [t for t in sess["trials"] if t.get("index_row", {}).get("原组测状态", "已采用") == "已采用"]
            payload["radar_qc"] = quality_summary(summary, scored)
            if not summary.get("device_counts"):
                payload["csv_results"] = group_csv.waveform_results(sess["trials"])
            if summary.get("device_counts"):
                payload["radar_qc"]["device"] = summary["device_counts"]
            pogo = sess.get("scored_six_pogo")
            if pogo:
                payload["radar_pogo"] = pogo
            align_notes: list[str] = [
                f"解析试次 {summary['trial_counts']['total']} 条（有效 {summary['trial_counts']['valid']} / "
                f"参考 {summary['trial_counts']['reference_only']} / 拦截 {summary['trial_counts']['invalid_for_scoring']}）"
            ]
            if summary.get("device_counts"):
                counts = summary["device_counts"]
                align_notes = [f"设备记录 {counts['total']} 次，采用 {counts['已采用']}，合格备选 {counts['合格备选']}，未计分 {counts['未计分']}"]
            if summary["best_jumps"]["sj_qc_status"] == "all_pre_dip":
                align_notes.append("静蹲跳均存在预下沉，标准 EUR 置空并启用优雅降级")
            elif summary["best_jumps"]["sj_qc_status"] == "insufficient_quiet":
                align_notes.append("静蹲跳静止起点不足 0.8s，标准 EUR 置空并启用优雅降级")
            align_notes.extend(summary["mass_qc"]["drift_warnings"])

            if payload.get("bw_kg") is None or (not summary["trial_counts"]["valid"] and summary.get("isometric_only")):
                blocked += 1
                err_msg = "缺少静站体质量试次（如 CMJ/SJ），请同日导入静站跳跃或传入参考体重 bw_kg。"
                if payload.get("bw_kg") is not None:
                    err_msg = "本次等长试次均未通过校验，请检查起始静止段、测试侧及有效施力。"
                rows_out.append({
                    "row": idx,
                    "athlete_id": aid,
                    "athlete_name": aname,
                    "accepted": False,
                    "tier": "-",
                    "errors": [err_msg],
                    "alignment_notes": align_notes,
                })
                athlete_reports.append({
                    "athlete_id": aid,
                    "athlete_name": aname,
                    "test_date": sess["test_date"],
                    "accepted": False,
                    "errors": [err_msg],
                    "summary": summary,
                    "trials": sess["trials"],
                    "diagnosis": None,
                    "coach_brief": None,
                })
                continue

            try:
                existing_ath = self.db.get_athlete(aid)
                if not payload.get("sex") and existing_ath and existing_ath.get("sex"):
                    payload["sex"] = existing_ath["sex"]
                norm, norm_log = normalize_vendor_payload(payload)
                dirty = validate_dirty_data(norm)
                if not dirty["passed"]:
                    blocked += 1
                    errs = [e["message"] for e in dirty["errors"]]
                    rows_out.append({
                        "row": idx,
                        "athlete_id": aid,
                        "athlete_name": aname,
                        "accepted": False,
                        "tier": "-",
                        "errors": errs,
                        "alignment_notes": align_notes + norm_log,
                    })
                    athlete_reports.append({
                        "athlete_id": aid,
                        "athlete_name": aname,
                        "test_date": sess["test_date"],
                        "accepted": False,
                        "errors": errs,
                        "summary": summary,
                        "trials": sess["trials"],
                        "diagnosis": None,
                        "coach_brief": None,
                    })
                    continue

                hist_sessions = self._usable_sessions(aid)[0] if existing_ath else []
                prior = [s for s in hist_sessions if s["test_date"] <= norm["test_date"]]
                hist_metrics = self._extract_history_metrics(prior, default_sex=payload.get("sex") or (existing_ath or {}).get("sex"))
                diag = run_full_diagnosis(payload, history_sessions=hist_metrics, waveform_data=wf)
                if "csv_results" in payload:
                    diag["csv_results"] = payload["csv_results"]
                    align_notes.extend(payload["csv_results"]["notes"])
                    if diag["derived"].get("eur") is not None:
                        align_notes.append(f"叉腰 EUR {diag['derived']['eur']:.3f}")
                presc = generate_prescription_diff(diag)
                brief = coach_brief(diag, presc, hist_metrics)

                sid = None
                is_dup = False
                if save_to_db:
                    if deduplicate and self.db.get_athlete(aid):
                        existing = self.db.get_sessions(aid, with_waveforms=False)
                        for ex in existing:
                            if ex["test_date"] == norm["test_date"]:
                                ex_n, _ = normalize_vendor_payload(ex["payload"])
                                if ex_n == norm and ex["payload"].get("csv_results") == payload.get("csv_results"):
                                    sid = ex["id"]
                                    is_dup = True
                                    break
                    if not is_dup:
                        sid = self.db.add_session(
                            athlete_id=aid,
                            test_date=norm["test_date"],
                            channel="B" if wf else "A",
                            tier=diag["tier"]["tier"],
                            payload=payload,
                            waveform=wf,
                            profile=payload,
                        )
                if is_dup:
                    skipped_duplicates += 1
                else:
                    imported += 1

                rows_out.append({
                    "row": idx,
                    "athlete_id": aid,
                    "athlete_name": aname,
                    "accepted": True,
                    "duplicate": is_dup,
                    "session_id": sid,
                    "tier": diag["tier"]["tier"],
                    "errors": [],
                    "alignment_notes": align_notes + norm_log,
                })
                athlete_reports.append({
                    "athlete_id": aid,
                    "athlete_name": aname,
                    "test_date": norm["test_date"],
                    "accepted": True,
                    "session_id": sid,
                    "summary": summary,
                    "workbench_payload": payload,
                    "primary_waveform": wf,
                    "trials": sess["trials"],
                    "diagnosis": diag,
                    "coach_brief": brief,
                    "prescription": presc,
                })
            except (ValueError, TypeError, OverflowError) as exc:
                blocked += 1
                rows_out.append({
                    "row": idx,
                    "athlete_id": aid,
                    "athlete_name": aname,
                    "accepted": False,
                    "tier": "-",
                    "errors": [str(exc)],
                    "alignment_notes": align_notes,
                })

        return {
            "mode": "partner_dual_plate_waveform",
            "encoding": processed["encoding"],
            "total_trials": processed["total_trials"],
            "total_rows": len(rows_out),
            "imported": imported,
            "skipped_duplicates": skipped_duplicates,
            "blocked": blocked,
            "rows": rows_out,
            "athlete_reports": athlete_reports,
        }

    def ingest_csv_batch(
        self,
        csv_text: str | bytes,
        *,
        deduplicate: bool = False,
        filename: str | None = None,
        bw_kg_override: float | None = None,
    ) -> dict[str, Any]:
        """Channel A batch CSV import + seamless auto-dispatch for Partner Dual-Plate force-time CSVs."""
        decoded_text, _ = decode_partner_csv_bytes(csv_text)
        if group_csv.is_register(decoded_text) or is_partner_waveform_csv(decoded_text):
            return self.ingest_partner_csv(
                decoded_text,
                filename=filename,
                bw_kg_override=bw_kg_override,
                deduplicate=deduplicate,
                save_to_db=True,
            )
        csv_text = decoded_text
        cleaned = str(csv_text or "").lstrip("\ufeff")
        raw_lines = cleaned.splitlines()
        active_lines: list[tuple[int, str]] = []
        for idx, line in enumerate(raw_lines, start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            active_lines.append((idx, line))
        if not active_lines:
            raise ValueError("CSV 内容为空，请提供表头和至少一行测试数据。")

        _, header_line = active_lines[0]
        delim = "\t" if ("\t" in header_line and "," not in header_line) else ";" if (";" in header_line and "," not in header_line) else ","
        raw_headers = [col.strip() for col in next(csv.reader([header_line], delimiter=delim), [])]
        trailing_empty = 0
        while raw_headers and raw_headers[-1] == "":
            raw_headers.pop()
            trailing_empty += 1

        headers: list[str] = []
        seen_keys: set[str] = set()
        duplicate_or_empty = not raw_headers
        for col in raw_headers:
            if not col:
                duplicate_or_empty = True
                break
            mapped = self._HEADER_ALIASES.get(col.lower(), col)
            dedup_key = mapped.lower()
            if dedup_key in seen_keys:
                duplicate_or_empty = True
                break
            seen_keys.add(dedup_key)
            headers.append(mapped)

        if duplicate_or_empty or "athlete_id" not in headers:
            raise ValueError("请保留唯一的 athlete_id 编号列，检查重复表头，使用英文逗号、分号或制表符分隔。")

        results = []
        imported = 0
        skipped_duplicates = 0
        blocked = 0
        for row_idx, line_str in active_lines[1:]:
            cells = next(csv.reader([line_str], delimiter=delim), [])
            if not cells or all(not c.strip() for c in cells):
                continue
            if len(cells) > len(headers) and len(cells) <= len(headers) + trailing_empty and all(not c.strip() for c in cells[len(headers):]):
                cells = cells[:len(headers)]
            clean_row = {headers[i]: cells[i].strip() for i in range(min(len(headers), len(cells)))}
            aid = clean_row.get("athlete_id", "")
            try:
                if len(cells) != len(headers):
                    raise ValueError("列数和表头不一致，请检查逗号和空列。")
                if deduplicate and aid and self.db.get_athlete(aid):
                    cand_norm, _ = normalize_vendor_payload({**clean_row, "athlete_id": aid})
                    existing_sessions = self.db.get_sessions(aid, with_waveforms=False)
                    dup_sid = None
                    cmp_keys = [k for k, v in cand_norm.items() if k not in ("vendor",) and v is not None]
                    for ex in existing_sessions:
                        if ex["test_date"] != cand_norm["test_date"]:
                            continue
                        ex_norm, _ = normalize_vendor_payload(ex["payload"])
                        rtp_fields = [field for key, (_, _, left, right) in RTP_TESTS.items()
                                      if key != "sl_cmj" for field in (left, right) if clean_row.get(field)]
                        if (all(ex_norm.get(k) == cand_norm.get(k) for k in cmp_keys)
                                and all((value := number(clean_row[k], positive=True)) is not None
                                        and value <= 300 and value == number(ex["payload"].get(k)) for k in rtp_fields)):
                            dup_sid = ex["id"]
                            break
                    if dup_sid is not None:
                        res = {
                            "accepted": True,
                            "deduplicated": True,
                            "session_id": dup_sid,
                            "athlete_id": aid,
                            "tier": determine_fallback_tier(cand_norm),
                            "dirty_data_gate": {"passed": True, "errors": []},
                            "alignment_log": ["与已有同日完全相同记录幂等合并，未重复入库"],
                        }
                    else:
                        res = self.ingest_summary(clean_row)
                else:
                    res = self.ingest_summary(clean_row)
            except (ValueError, TypeError, OverflowError) as exc:
                res = {"accepted": False, "dirty_data_gate": {"errors": [{"message": str(exc)}]}}
            if res.get("deduplicated"):
                skipped_duplicates += 1
            elif res["accepted"]:
                imported += 1
            else:
                blocked += 1
            results.append({
                "row": row_idx,
                "athlete_id": aid,
                "athlete_name": clean_row.get("athlete_name") or aid,
                "accepted": res["accepted"],
                "duplicate": bool(res.get("deduplicated")),
                "session_id": res.get("session_id"),
                "tier": res.get("tier", {}).get("tier", "-"),
                "errors": [e["message"] for e in res["dirty_data_gate"]["errors"]],
                "alignment_notes": res.get("alignment_log", []),
            })
        if not results:
            raise ValueError("CSV 未包含有效测试数据行，请至少填写一行记录。")
        return {
            "total_rows": len(results),
            "imported": imported,
            "skipped_duplicates": skipped_duplicates,
            "blocked": blocked,
            "rows": results,
        }

    def ingest_waveform(self, body: dict[str, Any]) -> dict[str, Any]:
        """
        Channel B: Dual-plate Fz_L(t), Fz_R(t) waveform ingestion & processing.
        Accepts either JSON arrays {fz_l, fz_r, fs} or raw CSV text {csv_text, fs}
        or demo preset {demo_mode: 'hidden_desync' | 'healthy_elite' | 'sj_cheat'}.
        """
        raw_fs = body.get("fs")
        if raw_fs in (None, ""):
            fs = 1000
        else:
            fs_num = number(raw_fs, positive=True)
            if fs_num is None:
                raise ValueError("采样率需在 50 至 5000 Hz 之间。")
            fs = int(round(fs_num))
        if not 50 <= fs <= 5000:
            raise ValueError("采样率需在 50 至 5000 Hz 之间。")
        raw_type = body.get("test_type") or body.get("slot")
        athlete_id = body.get("athlete_id") or body.get("athleteId")
        if isinstance(athlete_id, str):
            athlete_id = athlete_id.strip() or None
        save_to_session = str(body.get("save_to_session", "")).lower() in ("true", "1", "yes")
        csv_meta: dict[str, Any] = {}

        if body.get("demo_mode"):
            mode = str(body["demo_mode"]).strip()
            if mode not in ("hidden_desync", "sj_cheat", "healthy_elite"):
                raise ValueError("未知演示波形模式。")
            test_type = str(raw_type or "CMJ").upper()
            if mode == "hidden_desync":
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
            parsed = parse_waveform_csv(body["csv_text"])
            csv_meta = parsed["meta"]
            if parsed["inferred_fs"] is not None:
                fs = int(round(float(parsed["inferred_fs"])))
            elif not body.get("fs") and csv_meta.get("fs"):
                fs = int(round(float(csv_meta["fs"])))
            if not 100 <= fs <= 5000:
                raise ValueError("采样率需在 100 至 5000 Hz 之间。")
            total_col, left_col, right_col = _channels(parsed["cols"])
            if left_col is None or right_col is None:
                raise ValueError("通道 B 需要双侧独立力台列（如 Fz_L 与 Fz_R，或 Fz_left 与 Fz_right，单位 N）。")
            try:
                fz_l = np.asarray(left_col, dtype=np.float64)
                fz_r = np.asarray(right_col, dtype=np.float64)
            except ValueError as exc:
                raise ValueError("CSV 波形存在空值或非数字力值，请检查丢帧与单位（牛顿 N）。") from exc
            if total_col is not None:
                try:
                    tot_arr = np.asarray(total_col, dtype=np.float64)
                except ValueError as exc:
                    raise ValueError("CSV 总力列存在空值或非数字力值。") from exc
                if tot_arr.shape != fz_l.shape or not np.allclose(tot_arr, fz_l + fz_r, atol=2.0, rtol=0.01):
                    raise ValueError("总力与左右板之和不一致。")
            if not athlete_id and csv_meta.get("athleteId"):
                athlete_id = str(csv_meta["athleteId"])
            raw_type = raw_type or csv_meta.get("slot") or "CMJ"
            norm_type = str(raw_type).strip().upper().replace("_", "-")
            if norm_type in ("CMJ", "DL-CMJ"):
                test_type = "CMJ"
            elif norm_type == "SJ":
                test_type = "SJ"
            else:
                raise ValueError(
                    f"通道 B 专用于双板 CMJ / SJ 冲量积分与多重分形解析；{norm_type} 曲线请使用 /api/v1/biomech/prepare 或 /api/v1/biomech/diagnose。"
                )
        else:
            test_type = str(raw_type or "CMJ").strip().upper().replace("_", "-")
            if test_type == "DL-CMJ":
                test_type = "CMJ"
            if not 100 <= fs <= 5000:
                raise ValueError("采样率需在 100 至 5000 Hz 之间。")
            try:
                fz_l = np.asarray(body.get("fz_l", []), dtype=np.float64)
                fz_r = np.asarray(body.get("fz_r", []), dtype=np.float64)
            except (TypeError, ValueError) as exc:
                raise ValueError("左右板力序列须为一维有限数值数组。") from exc
            if fz_l.ndim != 1 or fz_r.ndim != 1:
                raise ValueError("左右板力序列须为一维有限数值数组。")

        athlete = self.db.get_athlete(athlete_id) if athlete_id else None
        resolved_sex = body.get("sex") or body.get("gender") or (athlete or {}).get("sex")
        kind = test_type.replace("-", "_")
        if kind in ISO_TYPES:
            if body.get("demo_mode"):
                raise ValueError("跳跃演示数据不能用于等长测量。")
            bw = number(body.get("bw_kg"), positive=True)
            trial = isometric_channels(kind, fz_l, fz_r, fs, bw, body.get("leg"))
            metrics = iso_peaks([trial])
            payload = dict(metrics, bw_kg=bw, test_date=body.get("test_date"), athlete_id=athlete_id)
            if resolved_sex:
                payload["sex"] = resolved_sex
            diag = run_full_diagnosis(payload)
            sid, reason = None, None
            if save_to_session:
                if not athlete_id or not athlete:
                    reason = "未找到对应运动员，请核对编号。"
                elif str(body.get("merge_latest", "")).lower() in ("1", "yes", "true"):
                    reason = "等长波形不覆盖其他测试。请将同日多项试次通过双板 CSV 一并导入。"
                else:
                    result = self.ingest_summary(payload)
                    sid = result.get("session_id")
                    if not sid:
                        reason = "，".join(e["message"] for e in result["dirty_data_gate"]["errors"])
            return dict(test_type=kind, saved_session_id=sid, save_skipped_reason=reason,
                        waveform={"extracted_metrics": metrics, "qc_code": trial["qc_code"]},
                        standards=diag["standards"], overview=diag["overview"])

        wf_analysis = analyze_cmj_waveform(fz_l, fz_r, fs=fs, test_type=test_type)

        saved_session_id = None
        save_skipped_reason = None
        em = wf_analysis["extracted_metrics"]
        decision = None
        if test_type == "CMJ":
            # A CMJ session cannot inherit prior IMTP, SJ or 30 cm landing measurements.
            payload = {k: v for k, v in em.items() if k.startswith("cmj_")}
            for opt_key in ("baseline_session", "baseline_rsi_mod", "baseline_asym_pct",
                            "quartile_p1_median_ns", "quartile_p2_median_ns", "cmj_protocol"):
                if opt_key in body:
                    payload[opt_key] = body[opt_key]
                elif opt_key in csv_meta:
                    payload[opt_key] = csv_meta[opt_key]
            explicit_wf_date = body.get("test_date") or csv_meta.get("test_date")
            resolved_date = parse_flexible_date(explicit_wf_date).isoformat()
            resolved_pos = body.get("sport_position") or csv_meta.get("sport_position") or (athlete or {}).get("sport_position", "general")
            payload.update(bw_kg=wf_analysis["calibration"]["bw_kg"],
                           test_date=resolved_date,
                           sport_position=resolved_pos,
                           **({"sex": resolved_sex} if resolved_sex else {}))
            histories = self._usable_sessions(athlete_id)[0] if athlete else []
            prior = [s for s in histories if s["test_date"] <= payload["test_date"]]
            diag = run_full_diagnosis(
                payload,
                self._extract_history_metrics(prior, default_sex=resolved_sex),
                waveform_data=wf_analysis,
            )
            decision = diag["standards"]
            wf_analysis["source_test_type"] = test_type
            payload["radar_qc"] = {
                "valid": 1 if diag["dirty_data_gate"]["passed"] and em["tts_stable_end"] else 0,
                "excluded": 0,
                "sj_predip": 0,
                "opposite_touch": 0,
                "zero_corrected": abs(wf_analysis["calibration"].get("zero_offset_n") or 0) >= 5,
                "mass_drift": False,
            }
            # Channel B performs waveform QC but does not run the multi-trial checks.
            payload["radar_qc"]["single_waveform"] = True
            if save_to_session and not body.get("demo_mode"):
                if not athlete:
                    save_skipped_reason = "未找到对应运动员档案，请先创建该运动员或核对 athlete_id。"
                elif not em["tts_stable_end"]:
                    save_skipped_reason = "落地末端未连续 500ms 稳定在体重 ±5% 区间内，仅供预览未入库。"
                elif not diag["dirty_data_gate"]["passed"]:
                    save_skipped_reason = "；".join(e["message"] for e in diag["dirty_data_gate"]["errors"])
                else:
                    merge_latest = str(body.get("merge_latest", "")).lower() in ("true", "1", "yes")
                    if merge_latest and histories:
                        target_s = histories[-1]
                        target_proto = target_s["payload"].get("cmj_protocol")
                        wf_proto = payload.get("cmj_protocol")
                        if explicit_wf_date and resolved_date != target_s["test_date"]:
                            save_skipped_reason = f"最近一场记录日期 ({target_s['test_date']}) 与本次波形日期 ({resolved_date}) 不同，未覆盖原场次。"
                        elif target_proto and wf_proto and target_proto != wf_proto:
                            save_skipped_reason = "起跳协议不一致（叉腰/摆臂/单脚），未覆盖原场次。"
                        else:
                            merged_payload = {**target_s["payload"], **payload, "test_date": target_s["test_date"]}
                            if not merged_payload.get("sex") and resolved_sex:
                                merged_payload["sex"] = resolved_sex
                            merged_diag = run_full_diagnosis(
                                merged_payload,
                                self._extract_history_metrics(histories[:-1], default_sex=resolved_sex),
                                waveform_data=wf_analysis,
                            )
                            if merged_diag["dirty_data_gate"]["passed"]:
                                self.db.attach_waveform_to_session(target_s["id"], merged_diag["tier"]["tier"], merged_payload, wf_analysis)
                                saved_session_id = target_s["id"]
                                decision = merged_diag["standards"]
                            else:
                                save_skipped_reason = "；".join(e["message"] for e in merged_diag["dirty_data_gate"]["errors"])
                    else:
                        saved_session_id = self.db.add_session(
                            athlete_id=athlete_id, test_date=payload["test_date"], channel="B",
                            tier=diag["tier"]["tier"], payload=payload, waveform=wf_analysis,
                        )

        return {
            "test_type": test_type,
            "saved_session_id": saved_session_id,
            "save_skipped_reason": save_skipped_reason,
            "standards": decision,
            "waveform": wf_analysis,
        }


def make_handler(service: WorkbenchService | None, *, gateway=None):
    # The commercial server has no access to athlete archives or the research frontend.
    gateway = gateway or Gateway()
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
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Pragma", "no-cache")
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
            limit = group_csv.MAX_BYTES if not commercial and urlparse(self.path).path == "/api/v1/ingest/group" else 32*1024*1024
            if not 0 <= length <= limit:
                raise GateError(413, "Payload too large", "请缩短采样片段。")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if ctype in ("text/csv", "application/csv", "text/tab-separated-values"):
                csv_text, _ = decode_partner_csv_bytes(raw)
                qs = parse_qs(urlparse(self.path).query)
                params: dict[str, Any] = {k: v[-1] for k, v in qs.items() if v}
                for num_key in ("fs", "massKg", "bw_kg", "dropCm", "drop_cm"):
                    if num_key in params and params[num_key] != "":
                        params[num_key] = float(params[num_key])
                params["csv_text"] = csv_text
                return params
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
                        "has_progress_report": True,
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
                    "overview_fields": athlete_overview.FIELDS,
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
                                {"method": "GET", "path": "/api/v1/athletes/<id>/progress", "desc": "多场次纵向变化追踪：返回同协议折线序列、个人最佳 PB 与教练进步/退步报表"},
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
                    sid_ov = qs.get("session_id", [None])[0]
                    return self._send_json(service.get_athlete_analysis(athlete_id, norm_override=norm_ov, session_id=sid_ov))

                if path.startswith("/api/v1/athletes/") and path.endswith("/progress"):
                    parts = path.strip("/").split("/")
                    athlete_id = unquote(parts[3])
                    sid_ov = qs.get("session_id", [None])[0]
                    return self._send_json(service.get_athlete_progress(athlete_id, session_id=sid_ov))

                if path == "/api/v1/audit/overrides":
                    return self._send_json({"items": service.db.list_override_audit(40)})

                if path == "/api/v1/export/latex":
                    aid = qs.get("athlete_id", [""])[0]
                    if not aid:
                        raise ValueError("导出前请指定运动员编号。")
                    norm_ov = qs.get("norm", [None])[0]
                    sid_ov = qs.get("session_id", [None])[0]
                    res = service.get_athlete_analysis(aid, norm_override=norm_ov, session_id=sid_ov)
                    if sid_ov in (None, "") and "session" in qs and str(res["session_id"]) != qs["session"][0]:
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
                    sid_ov = qs.get("session_id", [None])[0]
                    res = service.get_athlete_analysis(aid, norm_override=norm_ov, session_id=sid_ov)
                    if sid_ov in (None, "") and "session" in qs and str(res["session_id"]) != qs["session"][0]:
                        return self._send_json({"error": "该队员已有更新记录，请刷新后再导出。"}, status=409)
                    doc = generate_printable_html_report(
                        res["athlete"], res["diagnosis"], res["prescription"],
                        (res["waveforms"]["current"] or {}).get("multifractal"), brief=res["coach_brief"],
                        tier=qs.get("tier", ["regular"])[0], focus=qs.get("focus", [""])[0],
                        waveform=res["waveforms"]["current"],
                    )
                    return self._send_bytes(doc.encode("utf-8"), "text/html; charset=utf-8")

                if path == "/api/v1/export/squad_html":
                    sq_doc = generate_squad_leaderboard_html(service.get_squad_overview(), tier=qs.get("tier", ["regular"])[0])
                    return self._send_bytes(sq_doc.encode("utf-8"), "text/html; charset=utf-8")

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

                if path == "/api/v1/ingest/group":
                    files = group_csv.from_archive(body["archive"]) if "archive" in body else body.get("files")
                    dedup = str(body.get("deduplicate", True)).lower() not in ("false", "0", "no")
                    save_db = str(body.get("save_to_db", True)).lower() not in ("false", "0", "no")
                    result = service.ingest_group(files, dedup, save_db)
                    result.pop("athlete_reports", None)
                    return self._send_json(result)

                if path == "/api/v1/ingest/csv":
                    csv_text = body.get("csv_text", "")
                    dedup = str(body.get("deduplicate", "")).lower() in ("true", "1", "yes")
                    fn = body.get("filename")
                    bw_ov = float(body["bw_kg"]) if body.get("bw_kg") not in (None, "") else None
                    return self._send_json(service.ingest_csv_batch(csv_text, deduplicate=dedup, filename=fn, bw_kg_override=bw_ov))

                if path == "/api/v1/ingest/partner_csv":
                    csv_text = body.get("csv_text", "")
                    dedup = str(body.get("deduplicate", "")).lower() in ("true", "1", "yes")
                    save_db = str(body.get("save_to_db", "true")).lower() not in ("false", "0", "no")
                    is_pref = str(body.get("is_prefiltered", "true")).lower() not in ("false", "0", "no")
                    light_sm = str(body.get("allow_light_smooth", "false")).lower() in ("true", "1", "yes")
                    bw_raw = body.get("bw_kg_override", body.get("bw_kg"))
                    bw_ov = float(bw_raw) if bw_raw not in (None, "") else None
                    ov = {
                        k: body[k]
                        for k in ("athlete_id", "athlete_name", "test_type", "trial_index", "leg", "test_date", "sport_position", "team", "sex", "drop_cm")
                        if body.get(k) not in (None, "")
                    }
                    return self._send_json(
                        service.ingest_partner_csv(
                            csv_text,
                            filename=body.get("filename"),
                            bw_kg_override=bw_ov,
                            is_prefiltered=is_pref,
                            allow_light_smooth=light_sm,
                            deduplicate=dedup,
                            save_to_db=save_db,
                            overrides=ov,
                        )
                    )

                if path == "/api/v1/sessions/delete":
                    aid = str(body.get("athlete_id") or "").strip()
                    sid = body.get("session_id")
                    if not aid or sid in (None, "") or isinstance(sid, bool):
                        raise ValueError("请指定要删除的运动员编号和正整数场次编号。")
                    sid_int = int(sid)
                    if sid_int <= 0 or str(sid).strip() != str(sid_int):
                        raise ValueError("场次编号必须为正整数。")
                    ok = service.db.delete_session(aid, sid_int)
                    if not ok:
                        return self._send_json({"error": "未找到该场次记录。"}, status=404)
                    rem = len(service.db.get_sessions(aid, with_waveforms=False))
                    return self._send_json({"deleted": True, "athlete_id": aid, "session_id": sid_int, "remaining_sessions": rem})

                if path == "/api/v1/ingest/waveform":
                    return self._send_json(service.ingest_waveform(body))

                if path == "/api/v1/prescription/decision":
                    aid = str(body.get("athlete_id") or "").strip()
                    rule_id = str(body.get("rule_id") or "").strip()
                    st_val = str(body.get("status") or "").strip().lower()
                    if not aid or not rule_id or st_val not in ("accepted", "rejected", "pending"):
                        raise ValueError("请提供有效的运动员编号、规则节点与确认状态 (accepted/rejected)。")
                    raw_sid = body.get("session_id")
                    sid_val = int(raw_sid) if raw_sid not in (None, "") and not isinstance(raw_sid, bool) else None
                    saved = service.db.save_coach_decision(
                        athlete_id=aid,
                        session_id=sid_val,
                        rule_id=rule_id,
                        status=st_val,
                        reason=str(body.get("reason") or ""),
                    )
                    return self._send_json(saved)

                if path == "/api/v1/prescription/sync":
                    aid = str(body.get("athlete_id") or "").strip()
                    if not aid:
                        raise ValueError("请提供有效的运动员编号 athlete_id。")
                    raw_sid = body.get("session_id")
                    sid_val = int(raw_sid) if raw_sid not in (None, "") and not isinstance(raw_sid, bool) else None
                    summary_obj = body.get("summary")
                    if summary_obj is not None and not isinstance(summary_obj, dict):
                        raise ValueError("同步摘要 summary 须为 JSON 对象。")
                    log = service.db.log_plan_sync(
                        athlete_id=aid,
                        session_id=sid_val,
                        summary=summary_obj or {},
                        synced_by=str(body.get("synced_by") or "主教练作战屏"),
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


class _StrictThreadingHTTPServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR permits duplicate port binding and silently routes traffic to a stale process.
    allow_reuse_address = sys.platform != "win32"


def run_server(host: str = "127.0.0.1", port: int = 18765, db_path: Path = DB_PATH, *, research=False) -> None:
    service = WorkbenchService(db_path=db_path) if research else None
    gate = Gateway()
    httpd = _StrictThreadingHTTPServer((host, port), make_handler(service, gateway=gate))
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

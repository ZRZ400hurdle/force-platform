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

import copy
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

from datetime import date, datetime
import hashlib
import math
import os
from . import APP_VERSION, athlete_overview, group_csv, history_filter, metric_contracts, pilot_eval, review_checklist, rule_registry, standards, vendor_export_adapter
from . import team_monitor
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


# A valid profile, protocol or baseline alone is not a measured test.
_PROFILE_FIELDS = frozenset({
    "bw_kg", "bw_n", "sj_pre_dip_pct", "sj_ref_h_cm", "eur_ft_ref",
    "quartile_p1_median_ns", "quartile_p2_median_ns", "baseline_asym_pct", "baseline_rsi_mod",
    "external_load_kg", "box_height_cm", "cmj_trial_index", "sj_trial_index", "hip_system_weight_n",
})


def _has_measurement(norm, body):
    if any(k not in _PROFILE_FIELDS and type(v) in (int, float) and math.isfinite(v)
           for k, v in norm.items()):
        return True
    return bool(norm.get("hop10_hops")) or any(
        body.get(k) not in (None, "") for key, (_, _, left, right) in RTP_TESTS.items()
        if key != "sl_cmj" for k in (left, right)
    )


class WorkbenchService:
    def __init__(
        self,
        db_path: Path = DB_PATH,
        *,
        seed_demo: bool = False,
        enrich_ath_d_overview: bool = False,
        operating_mode: str = "production",
    ) -> None:
        self.db = WorkbenchDB(
            db_path,
            seed_demo=seed_demo,
            enrich_ath_d_overview=enrich_ath_d_overview,
        )
        self.operating_mode = "research_legacy" if operating_mode == "research_legacy" else "production"
        self._request_scope = ""
        self._squad_cache: tuple[tuple[Any, ...], dict[str, Any]] | None = None

    def _authorized_org(self, athlete_id, source_org=None):
        """Check both the stored identity and the requested organization before any scoped operation."""
        scope = self._request_scope
        if not scope:
            return source_org
        profile = self.db.get_athlete(str(athlete_id).strip()) if athlete_id else None
        org = str(source_org or (profile or {}).get("source_org") or scope).strip()
        if ((profile and not _in_scope(profile, scope)) or not _in_scope({"source_org": org}, scope)):
            raise GateError(403, "Forbidden", "当前凭据无权访问或更改其他机构的档案。")
        return org

    def _db_cache_token(self) -> tuple[Any, ...]:
        """Lightweight DB-state token for safe read-caching (auto-invalidates on any write)."""
        with self.db._conn() as conn:
            row = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM athletes),
                    (SELECT COALESCE(GROUP_CONCAT(id || '|' || COALESCE(name,'') || '|' || COALESCE(sex,'') || '|' || COALESCE(team,'') || '|' || COALESCE(sport_position,'') || '|' || COALESCE(source_org,'')), '') FROM athletes),
                    (SELECT COUNT(*) FROM test_sessions),
                    (SELECT COALESCE(MAX(id), 0) FROM test_sessions),
                    (SELECT COALESCE(SUM(LENGTH(payload_json)), 0) FROM test_sessions),
                    (SELECT COALESCE(SUM(CASE WHEN waveform_json IS NOT NULL THEN 1 ELSE 0 END), 0) FROM test_sessions),
                    (SELECT COUNT(*) FROM review_resolutions),
                    (SELECT COALESCE(MAX(id), 0) FROM review_resolutions),
                    (SELECT COUNT(*) FROM override_feedback),
                    (SELECT COALESCE(MAX(id), 0) FROM override_feedback)
                """
            ).fetchone()
        return (*tuple(row), self.operating_mode)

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

    def _select_team_reference(
        self,
        *,
        target_athlete_id: str | None = None,
        team: str | None = None,
        source_org: str | None = None,
        as_of_date: str | None = None,
        as_of_time: str = "",
        as_of_session_id: int | None = None,
        sessions_by_id: dict[str, tuple[list[dict[str, Any]], int]] | None = None,
        athletes_cache: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        team_clean = str(team or "").strip()
        org_clean = str(source_org or "").strip()
        date_clean = str(as_of_date or "").strip()
        disclaimer = "仅统计同机构、选定队伍截至目标场次的合格正式记录均值，不代表医学确认的健康常模。"
        if not team_clean or not date_clean:
            return {
                "matrix": [],
                "reference_count": 0,
                "reference_athlete_ids": [],
                "compared_session_ids": [],
                "team": team_clean or None,
                "source_org": org_clean,
                "as_of_date": date_clean or None,
                "used_team_blend": False,
                "fallback_reason": "TEAM_OR_DATE_UNSPECIFIED",
                "disclaimer": disclaimer,
            }

        athletes = athletes_cache if athletes_cache is not None else self.db.list_athletes()
        mat: list[list[float]] = []
        ref_aids: list[str] = []
        ref_sids: list[int] = []
        for ath in athletes:
            aid = ath["id"]
            if target_athlete_id and aid == target_athlete_id:
                continue
            if str(ath.get("data_origin") or "production") != "production":
                continue
            if str(ath.get("team") or "").strip() != team_clean:
                continue
            ath_org = str(ath.get("source_org") or "").strip()
            if ath_org != org_clean:
                continue
            sessions = (
                sessions_by_id[aid][0]
                if (sessions_by_id is not None and aid in sessions_by_id)
                else self._usable_sessions(aid, with_waveforms=False)[0]
            )
            eligible = [
                s for s in sessions
                if str(s.get("data_origin") or "production") == "production"
                and str(s.get("source_org") or ath_org).strip() == org_clean
                and history_filter.session_precedes_or_equals_cutoff(
                    s["test_date"],
                    s.get("session_time", ""),
                    s["id"],
                    date_clean,
                    as_of_time,
                    as_of_session_id,
                )
            ]
            if not eligible:
                continue
            chosen = eligible[-1]
            norm, _ = normalize_vendor_payload(chosen["payload"])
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
            if ecc <= 13.0 and ila <= 13.0 and tts <= 1250.0:
                mat.append([ecc, ila, sl_ct_diff, tts])
                ref_aids.append(aid)
                ref_sids.append(int(chosen["id"]))

        used_blend = len(mat) >= 5
        return {
            "matrix": mat,
            "reference_count": len(mat),
            "reference_athlete_ids": ref_aids,
            "compared_session_ids": ref_sids,
            "team": team_clean,
            "source_org": org_clean,
            "as_of_date": date_clean,
            "used_team_blend": used_blend,
            "fallback_reason": None if used_blend else "INSUFFICIENT_SAME_TEAM_PRODUCTION_SAMPLES_LT_5",
            "disclaimer": disclaimer,
        }

    def _collect_team_healthy_matrix(
        self,
        groups=None,
        *,
        target_athlete_id: str | None = None,
        team: str | None = None,
        source_org: str | None = None,
        as_of_date: str | None = None,
        as_of_time: str = "",
        as_of_session_id: int | None = None,
    ) -> list[list[float]]:
        if groups is None:
            return self._select_team_reference(
                target_athlete_id=target_athlete_id,
                team=team,
                source_org=source_org,
                as_of_date=as_of_date,
                as_of_time=as_of_time,
                as_of_session_id=as_of_session_id,
            )["matrix"]
        mat: list[list[float]] = []
        for sessions in groups:
            if not sessions:
                continue
            latest_s = sessions[-1]
            if str(latest_s.get("data_origin") or "production") != "production":
                continue
            norm, _ = normalize_vendor_payload(latest_s["payload"])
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
            times = [norm.get(k) for k in ("tts_l_ms", "tts_r_ms")]
            sides = [x for x in times if x is not None and x > 0]
            if sides:
                metrics["tts_30_ms"] = max(sides)
            if norm.get("tts_qc_status") not in ("", None, "valid") or not norm.get("tts_stable_end", True):
                metrics["tts_30_ms"] = None
            out.append({
                **metrics,
                "data_origin": s.get("data_origin") or "unknown",
                "source_org": s.get("source_org") or "",
                "tts_basis": "左右取慢侧" if len(sides) == 2 else "左侧" if times[0] else "右侧" if times[1] else "汇总",
                "session_id": s["id"],
                "test_date": s["test_date"],
                "session_time": s.get("session_time", ""),
                "tier": s["tier"],
                "channel": s.get("channel", "A"),
                "sex": norm.get("sex"),
                "cmja_h_cm": norm.get("cmja_h_cm"),
                "cmj_protocol": norm["cmj_protocol"],
                "cmj_protocol_explicit": norm.get("cmj_protocol_explicit", False),
                "cmj_height_method": norm["cmj_height_method"],
                "sj_height_method": norm.get("sj_height_method", "unspecified"),
                "sj_qc_status": norm.get("sj_qc_status", "valid"),
                "cmj_asym_caliber": norm.get("cmj_asym_caliber", "gross_impulse"),
                "external_load_kg": norm.get("external_load_kg"),
                "mass_basis": norm.get("mass_basis"),
                "force_caliber": norm.get("force_caliber"),
                "box_height_cm": norm.get("box_height_cm"),
                "device_model": norm.get("device_model"),
                "algorithm_version": norm.get("algorithm_version") or "",
                "baseline_session": norm["baseline_session"],
                "radar_protocol": protocol_key(norm, s["channel"]),
                "radar_mass_drift": bool(isinstance(pay.get("radar_qc"), dict) and pay["radar_qc"].get("mass_drift")),
                "rtp": rtp_values(pay, metrics),
                "session_rpe": norm.get("session_rpe"),
                "vbt_velocity_loss_pct": norm.get("vbt_velocity_loss_pct"),
            })
        return out

    @staticmethod
    def _compute_session_fingerprint(norm: dict[str, Any], payload: dict[str, Any]) -> str:
        ignored = {"vendor", "test_date"}
        comparable = {k: norm[k] for k in sorted(norm) if k not in ignored and norm[k] is not None}
        rtp_extra = {
            k: payload[k]
            for k in sorted(payload)
            if str(k).startswith("rtp_") and payload.get(k) not in (None, "")
        }
        blob = json.dumps(
            {"norm": comparable, "rtp": rtp_extra, "csv_results": payload.get("csv_results")},
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        )
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def _build_session_snapshot_dict(
        *,
        diag: dict[str, Any],
        ref_meta: dict[str, Any],
        prior_session_ids: list[int],
        input_fp: str,
        prescription_base: dict[str, Any] | None = None,
        review_items: list[dict[str, Any]] | None = None,
        brief: dict[str, Any] | None = None,
        athlete_profile: dict[str, Any] | None = None,
        waveform: dict[str, Any] | None = None,
        channel: str = "A",
    ) -> dict[str, Any]:
        norm = diag.get("normalized_input") or {}
        wf_summary = None
        if isinstance(waveform, dict):
            wf_summary = {
                "has_waveform": True,
                "algorithm_version": waveform.get("algorithm_version"),
                "fs": waveform.get("fs"),
                "extracted_metrics": copy.deepcopy(waveform.get("extracted_metrics") or {}),
                "phases_ms": copy.deepcopy(waveform.get("phases_ms") or {}),
                "calibration": copy.deepcopy(waveform.get("calibration") or {}),
                "dirty_data_checks": copy.deepcopy(waveform.get("dirty_data_checks") or {}),
                "vendor_waveform_provenance": copy.deepcopy(waveform.get("vendor_waveform_provenance")),
            }
        return {
            "snapshot_schema_version": 2,
            "captured_at": datetime.now().isoformat(timespec="seconds"),
            "app_version": APP_VERSION,
            "rule_version": rule_registry.RULE_REGISTRY_VERSION,
            "standards_version": standards.VERSION,
            "metric_contract_version": metric_contracts.METRIC_CONTRACT_VERSION,
            "algorithm_version": (waveform or {}).get("algorithm_version") or norm.get("algorithm_version") or "fp-sig-v2",
            "operating_mode": diag.get("operating_mode", "production"),
            "input_fingerprint": input_fp,
            "prior_session_ids": prior_session_ids,
            "protocol_device_meta": {
                "channel": channel,
                "has_waveform": bool(wf_summary),
                "cmj_protocol": norm.get("cmj_protocol"),
                "cmj_protocol_explicit": bool(norm.get("cmj_protocol_explicit", False)),
                "cmj_height_method": norm.get("cmj_height_method"),
                "sj_height_method": norm.get("sj_height_method"),
                "external_load_kg": norm.get("external_load_kg"),
                "mass_basis": norm.get("mass_basis"),
                "force_caliber": norm.get("force_caliber"),
                "vendor": norm.get("vendor"),
                "device_model": norm.get("device_model"),
            },
            "athlete_profile_frozen": {
                "sex": (athlete_profile or {}).get("sex") or norm.get("sex"),
                "sport_position": (athlete_profile or {}).get("sport_position") or norm.get("sport_position"),
                "team": (athlete_profile or {}).get("team") or "",
            },
            "reference_meta": {
                "reference_count": ref_meta["reference_count"],
                "reference_athlete_ids": ref_meta["reference_athlete_ids"],
                "compared_session_ids": ref_meta["compared_session_ids"],
                "used_team_blend": ref_meta["used_team_blend"],
                "fallback_reason": ref_meta["fallback_reason"],
            },
            # Legacy v1 summary keys preserved verbatim for backward compatibility
            "tier": copy.deepcopy(diag["tier"]),
            "readiness": copy.deepcopy(diag["readiness"]),
            "derived_key_metrics": {
                k: diag["derived"].get(k)
                for k in ("bw_kg", "cmj_h_cm", "sj_h_cm", "eur", "dsi", "imtp_rel", "rsi_mod", "dj30_rsi_ft", "tts_30_ms", "cmj_asym_ecc")
            },
            # Complete v2 frozen artifacts (V07): never silently replaced by fresh recalculation in snapshot mode
            "frozen_diagnosis": copy.deepcopy(diag),
            "frozen_prescription_base": copy.deepcopy(prescription_base) if prescription_base is not None else None,
            "frozen_review_checklist": copy.deepcopy(review_items) if review_items is not None else [],
            "frozen_coach_brief": copy.deepcopy(brief) if brief is not None else None,
            "frozen_waveform_summary": wf_summary,
        }

    @staticmethod
    def _stamp_snapshot_session_id(snap: dict[str, Any], session_id: int) -> dict[str, Any]:
        for it in snap.get("frozen_review_checklist") or []:
            it["session_id"] = int(session_id)
        return snap

    @staticmethod
    def _merge_resolutions_into_frozen_checklist(
        frozen_items: list[dict[str, Any]],
        session_id: int,
        res_map: dict[tuple[int, str], dict[str, Any]],
    ) -> list[dict[str, Any]]:
        merged = copy.deepcopy(frozen_items)
        for it in merged:
            it["session_id"] = int(session_id)
            ikey = str(it.get("item_key") or "")
            res = res_map.get((int(session_id), ikey))
            if res:
                it["status"] = "resolved"
                it["resolution"] = dict(res)
            else:
                it.setdefault("status", "pending")
                it.setdefault("resolution", None)
        return merged

    @staticmethod
    def _apply_decisions_to_frozen_prescription(
        frozen_diag: dict[str, Any],
        frozen_presc_base: dict[str, Any] | None,
        decisions: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        """Re-applies recorded coach decisions onto the frozen historical prescription without recalculating rules."""
        if frozen_presc_base is None:
            return generate_prescription_diff(frozen_diag, coach_decisions=decisions)
        presc = copy.deepcopy(frozen_presc_base)
        cards = presc.get("diff_cards") or []
        accepted = rejected = pending = modified = actionable = 0
        for card in cards:
            rid = str(card.get("rule_id") or "")
            is_act = bool(card.get("actionable", card.get("overridable", False)))
            if is_act:
                actionable += 1
            dec = decisions.get(rid)
            if dec:
                st = str(dec.get("status") or "pending").lower()
                card["coach_decision"] = st
                card["coach_reason"] = dec.get("reason") or ""
                card["coach_actor"] = dec.get("actor") or ""
                card["coach_updated_at"] = dec.get("updated_at")
            else:
                st = str(card.get("coach_decision") or "pending").lower()
            if st == "accepted":
                accepted += 1
            elif st == "rejected":
                rejected += 1
            elif st == "modified":
                modified += 1
            elif is_act:
                pending += 1
        presc["summary_counts"] = {
            **(presc.get("summary_counts") or {}),
            "total_rules": len(cards),
            "actionable_rules": actionable,
            "accepted": accepted,
            "rejected": rejected,
            "modified": modified,
            "pending": pending,
        }
        return presc

    @staticmethod
    def _compute_snapshot_diff(
        stored_snap: dict[str, Any] | None,
        recalc_diag: dict[str, Any],
        recalc_rev_items: list[dict[str, Any]],
    ) -> tuple[bool, list[dict[str, Any]]]:
        if not isinstance(stored_snap, dict):
            return False, []
        diffs: list[dict[str, Any]] = []
        if stored_snap.get("rule_version") and stored_snap.get("rule_version") != rule_registry.RULE_REGISTRY_VERSION:
            diffs.append({
                "field": "rule_version",
                "snapshot": stored_snap.get("rule_version"),
                "recalculated": rule_registry.RULE_REGISTRY_VERSION,
            })
        if stored_snap.get("standards_version") and stored_snap.get("standards_version") != standards.VERSION:
            diffs.append({
                "field": "standards_version",
                "snapshot": stored_snap.get("standards_version"),
                "recalculated": standards.VERSION,
            })
        snap_tier = (stored_snap.get("tier") or {}).get("tier")
        rec_tier = (recalc_diag.get("tier") or {}).get("tier")
        if snap_tier != rec_tier:
            diffs.append({"field": "tier", "snapshot": snap_tier, "recalculated": rec_tier})
        snap_light = (stored_snap.get("readiness") or {}).get("light")
        rec_light = (recalc_diag.get("readiness") or {}).get("light")
        if snap_light != rec_light:
            diffs.append({"field": "readiness.light", "snapshot": snap_light, "recalculated": rec_light})
        snap_sex = (stored_snap.get("athlete_profile_frozen") or {}).get("sex")
        rec_sex = (recalc_diag.get("normalized_input") or {}).get("sex")
        if snap_sex and rec_sex and snap_sex != rec_sex:
            diffs.append({"field": "athlete_profile.sex", "snapshot": snap_sex, "recalculated": rec_sex})
        snap_dkm = stored_snap.get("derived_key_metrics") or {}
        rec_der = recalc_diag.get("derived") or {}
        for k, sv in snap_dkm.items():
            rv = rec_der.get(k)
            if sv != rv:
                diffs.append({"field": f"derived.{k}", "snapshot": sv, "recalculated": rv})
        if "frozen_review_checklist" in stored_snap:
            snap_keys = sorted(str(it.get("item_key") or "") for it in (stored_snap.get("frozen_review_checklist") or []))
            rec_keys = sorted(str(it.get("item_key") or "") for it in recalc_rev_items)
            if snap_keys != rec_keys:
                diffs.append({"field": "review_checklist_keys", "snapshot": snap_keys, "recalculated": rec_keys})
        if "frozen_diagnosis" in stored_snap:
            snap_std = ((stored_snap["frozen_diagnosis"].get("standards") or {}).get("today"))
            rec_std = ((recalc_diag.get("standards") or {}).get("today"))
            if snap_std != rec_std:
                diffs.append({"field": "standards.today", "snapshot": snap_std, "recalculated": rec_std})
            snap_grades = [
                (b.get("key"), b.get("grade"))
                for b in ((stored_snap["frozen_diagnosis"].get("standards") or {}).get("tier_benchmarks") or [])
                if b.get("value") is not None
            ]
            rec_grades = [
                (b.get("key"), b.get("grade"))
                for b in ((recalc_diag.get("standards") or {}).get("tier_benchmarks") or [])
                if b.get("value") is not None
            ]
            if snap_grades != rec_grades:
                diffs.append({"field": "standards.tier_benchmarks", "snapshot": snap_grades, "recalculated": rec_grades})
        return bool(diffs), diffs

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
            has_wf_candidate = bool(wf and wf.get("series")) or (wf is None and session.get("channel") == "B")
            if not has_wf_candidate:
                continue
            old, _ = normalize_vendor_payload(session["payload"])
            if (old["cmj_protocol"], old["cmj_height_method"]) != (n["cmj_protocol"], n["cmj_height_method"]):
                continue
            if old["cmj_h_m"] is not None:
                prior.append((old["cmj_h_m"], session))
        if prior:
            for _, cand in sorted(prior, key=lambda pair: pair[0], reverse=True):
                pb = cand.get("waveform")
                if pb is None and cand.get("channel") == "B":
                    pb = self.db.get_session_waveform(cand["id"])
                if not pb or not pb.get("series"):
                    continue
                result.update(pb_baseline=pb, pb_date=cand["test_date"])
                for label, key in (("braking_impulse_delta_ns", "braking_impulse_ns"), ("ttt_delta_ms", "cmj_ttt_ms")):
                    new, old = (wf["extracted_metrics"].get(key) for wf in (current, pb))
                    if new is not None and old is not None:
                        result[label] = round(new - old, 1)
                break
        return result

    def get_squad_overview(self, *, tenant_scope: str = "") -> dict[str, Any]:
        cache_tok = (*self._db_cache_token(), tenant_scope)
        if self._squad_cache is not None and self._squad_cache[0] == cache_tok:
            return copy.deepcopy(self._squad_cache[1])
        athletes = self.db.list_athletes()
        if tenant_scope:
            athletes = [a for a in athletes if _in_scope(a, tenant_scope)]
        sessions_by_id = {ath["id"]: self._usable_sessions(ath["id"]) for ath in athletes}
        resolutions_all = self.db.get_review_resolutions()
        all_review_items: list[dict[str, Any]] = []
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
            ref_info = self._select_team_reference(
                target_athlete_id=ath["id"],
                team=ath.get("team"),
                source_org=latest.get("source_org") or ath.get("source_org"),
                as_of_date=latest["test_date"],
                as_of_time=latest.get("session_time", ""),
                as_of_session_id=latest["id"],
                sessions_by_id=sessions_by_id,
                athletes_cache=athletes,
            )
            waveform = self.db.get_session_waveform(latest["id"]) if latest["channel"] == "B" else None
            diag = run_full_diagnosis(
                payload,
                history_sessions=hist_metrics,
                team_healthy_matrix=ref_info["matrix"],
                waveform_data=waveform,
                operating_mode=self.operating_mode,
            )
            d = diag["derived"]
            tags = coach_squad_tags(diag)
            radar = build_radar(diag, payload, hist_metrics, latest["test_date"], latest["channel"], waveform)
            all_hist_sq = hist_metrics + self._extract_history_metrics([latest], default_sex=ath_sex)
            ath_rev_items = review_checklist.build_athlete_review_items(
                athlete=ath,
                session_id=latest["id"],
                test_date=latest["test_date"],
                session_time=latest.get("session_time", ""),
                payload=payload,
                diagnosis=diag,
                coach_tags=tags,
                waveform=waveform,
                resolutions=resolutions_all,
            )
            all_review_items.extend(ath_rev_items)
            roster.append({
                "risk_radar": {key: radar[key] for key in ("trend", "qc", "rebound", "sides", "safety", "measures", "monitor")},
                "coach_status": tags["coach_status"], "coach_tags": tags, "skipped_sessions": skipped,
                "progress_summary": summarize_squad_progress(ath, all_hist_sq),
                "monitor_metrics": team_monitor.build_monitor(diag["overview"], all_hist_sq),
                "data_origin": latest.get("data_origin") or "unknown",
                "source_org": latest.get("source_org") or "",
                "review_items": ath_rev_items,
                "athlete": ath,
                "session_id": latest["id"],
                "test_date": latest["test_date"],
                "session_time": latest.get("session_time", ""),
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

        ellipse = None
        if len(dsi_points) >= 3:
            xs = np.array([p["x"] for p in dsi_points], dtype=np.float64)
            ys = np.array([p["y"] for p in dsi_points], dtype=np.float64)
            cov = np.cov(xs, ys)
            eigvals, eigvecs = np.linalg.eigh(cov)
            order = eigvals.argsort()[::-1]
            eigvals, eigvecs = eigvals[order], eigvecs[:, order]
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
        result = {
            "counts": counts,
            "roster": roster,
            "monitor_catalog": team_monitor.catalog(),
            "rule_version": rule_registry.RULE_REGISTRY_VERSION,
            "squad_dsi_points": dsi_points,
            "squad_confidence_ellipse": ellipse,
            "review_checklist": review_checklist.summarize_squad_review_checklist(all_review_items),
        }
        self._squad_cache = (cache_tok, copy.deepcopy(result))
        return result

    def get_athlete_analysis(
        self,
        athlete_id: str,
        norm_override: str | None = None,
        session_id: int | str | None = None,
        *,
        view_mode: str = "recalculate",
        operating_mode: str | None = None,
    ) -> dict[str, Any]:
        ath = self.db.get_athlete(athlete_id)
        if not ath:
            raise KeyError(f"未找到运动员 ID: {athlete_id}")
        # V17: Lazy waveform loading — avoid deserializing all historical raw waveforms on every switch.
        sessions, skipped = self._usable_sessions(athlete_id, with_waveforms=False)
        if not sessions:
            raise KeyError(f"运动员 {athlete_id} 尚无测试记录")

        sessions_list = [
            {
                "id": s["id"],
                "test_date": s["test_date"],
                "session_time": s.get("session_time", ""),
                "external_session_id": s.get("external_session_id"),
                "batch_id": s.get("batch_id"),
                "tier": s["tier"],
                "channel": s["channel"],
                "has_snapshot": s.get("analysis_snapshot") is not None,
            }
            for s in sessions
        ]
        sel_idx = len(sessions) - 1
        if session_id not in (None, ""):
            target_sid = int(session_id)
            found_idx = next((i for i, s in enumerate(sessions) if s["id"] == target_sid), None)
            if found_idx is None:
                raise KeyError(f"未找到场次 ID: {session_id}")
            sel_idx = found_idx

        latest = sessions[sel_idx]
        if latest.get("channel") == "B" and latest.get("waveform") is None:
            latest["waveform"] = self.db.get_session_waveform(latest["id"])
        prior_sessions = sessions[:sel_idx]
        op_eff = operating_mode or self.operating_mode
        ref_info = self._select_team_reference(
            target_athlete_id=athlete_id,
            team=ath.get("team"),
            source_org=latest.get("source_org") or ath.get("source_org"),
            as_of_date=latest["test_date"],
            as_of_time=latest.get("session_time", ""),
            as_of_session_id=latest["id"],
        )
        team_mat = ref_info["matrix"]
        ath_sex = ath.get("sex")
        hist_metrics = self._extract_history_metrics(prior_sessions, default_sex=ath_sex)
        all_hist = hist_metrics + self._extract_history_metrics([latest], default_sex=ath_sex)

        last_macro = None
        for prev in reversed(prior_sessions):
            if prev["tier"] in ("L1", "L2"):
                p_pay = dict(prev["payload"])
                p_pay["sport_position"] = norm_override or ath["sport_position"]
                if not p_pay.get("sex") and ath_sex:
                    p_pay["sex"] = ath_sex
                prev_diag = run_full_diagnosis(p_pay, team_healthy_matrix=team_mat, operating_mode=op_eff)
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
            operating_mode=op_eff,
        )
        if isinstance(payload.get("csv_results"), dict):
            diag["csv_results"] = payload["csv_results"]
        decisions = self.db.get_coach_decisions(athlete_id, latest["id"])
        prescription = generate_prescription_diff(diag, coach_decisions=decisions)
        waveforms = self._build_pb_and_current_waveforms(latest, sessions[: sel_idx + 1], diag)

        trajectory = [
            {"date": h["test_date"], "x": h["imtp_rel"], "y": h["cmj_pf_bw"], "rsi_mod": h["rsi_mod"]}
            for h in all_hist
            if h["imtp_rel"] is not None and h["cmj_pf_bw"] is not None
            and h["imtp_is_proxy"] == diag["derived"]["imtp_is_proxy"]
            and h["cmj_protocol"] == diag["normalized_input"]["cmj_protocol"]
            and h["cmj_height_method"] == diag["normalized_input"]["cmj_height_method"]
        ][-3:]

        radar = build_radar(diag, payload, hist_metrics, latest["test_date"], latest["channel"], waveforms["current"])
        mechanics = {"support", "landing", "bounce", "repeat", "push", "posterior", "calf"}
        if not any(m["track"] in mechanics for m in radar["measures"]) and not radar["rebound"]:
            for previous in reversed(prior_sessions):
                prior = dict(previous["payload"])
                if not prior.get("sex") and ath_sex:
                    prior["sex"] = ath_sex
                if isinstance(prior.get("radar_qc"), dict) and prior["radar_qc"].get("mass_drift"):
                    continue
                prior_diag = run_full_diagnosis(prior, operating_mode=op_eff)
                prev_wf = previous.get("waveform")
                if prev_wf is None and previous.get("channel") == "B":
                    prev_wf = self.db.get_session_waveform(previous["id"])
                past = build_radar(prior_diag, prior, [], previous["test_date"], previous["channel"], prev_wf)
                tested = [m for m in past["measures"] if m["track"] in mechanics]
                if tested or past["rebound"]:
                    radar["prior_mechanics"] = {"date": previous["test_date"], "measures": tested,
                                                "rebound": past["rebound"]}
                    break

        tags = coach_squad_tags(diag)
        res_map = self.db.get_review_resolutions(session_id=latest["id"])
        ath_rev_items = review_checklist.build_athlete_review_items(
            athlete=ath,
            session_id=latest["id"],
            test_date=latest["test_date"],
            session_time=latest.get("session_time", ""),
            payload=payload,
            diagnosis=diag,
            coach_tags=tags,
            waveform=waveforms["current"],
            resolutions=res_map,
        )

        stored_snap = latest.get("analysis_snapshot")
        req_view = str(view_mode or "recalculate").strip().lower()
        recalc_brief = coach_brief(diag, prescription, hist_metrics)
        differs_flag, diff_summary = self._compute_snapshot_diff(stored_snap, diag, ath_rev_items)

        out_diag = diag
        out_presc = prescription
        out_rev_items = ath_rev_items
        out_brief = recalc_brief
        out_ref_meta = {
            "reference_count": ref_info["reference_count"],
            "reference_athlete_ids": ref_info["reference_athlete_ids"],
            "compared_session_ids": ref_info["compared_session_ids"],
            "prior_session_ids": [int(s["id"]) for s in prior_sessions],
            "used_team_blend": ref_info["used_team_blend"],
            "fallback_reason": ref_info["fallback_reason"],
            "disclaimer": ref_info["disclaimer"],
        }

        if req_view == "snapshot":
            if isinstance(stored_snap, dict):
                snap_ver = int(stored_snap.get("snapshot_schema_version") or 1)
                stored_rv = stored_snap.get("rule_version") or latest.get("rule_version") or "legacy"
                if snap_ver >= 2 and isinstance(stored_snap.get("frozen_diagnosis"), dict):
                    out_diag = copy.deepcopy(stored_snap["frozen_diagnosis"])
                    out_presc = self._apply_decisions_to_frozen_prescription(
                        out_diag,
                        stored_snap.get("frozen_prescription_base"),
                        decisions,
                    )
                    out_rev_items = self._merge_resolutions_into_frozen_checklist(
                        stored_snap.get("frozen_review_checklist") or [],
                        int(latest["id"]),
                        res_map,
                    )
                    out_brief = (
                        copy.deepcopy(stored_snap["frozen_coach_brief"])
                        if isinstance(stored_snap.get("frozen_coach_brief"), dict)
                        else coach_brief(out_diag, out_presc, hist_metrics)
                    )
                    if isinstance(stored_snap.get("reference_meta"), dict):
                        out_ref_meta = {
                            **stored_snap["reference_meta"],
                            "prior_session_ids": stored_snap.get("prior_session_ids") or [],
                            "disclaimer": ref_info["disclaimer"],
                        }
                    missing_fields = [
                        k for k in ("frozen_diagnosis", "frozen_prescription_base", "frozen_review_checklist", "frozen_coach_brief")
                        if stored_snap.get(k) is None
                    ]
                    snapshot_meta = {
                        "mode": "snapshot",
                        "has_snapshot": True,
                        "snapshot_schema_version": snap_ver,
                        "is_frozen_top_level": True,
                        "is_partial_legacy_snapshot": False,
                        "missing_fields": missing_fields,
                        "label": "按当时版本查看（冻结快照）",
                        "version_badge": f"历史冻结快照 · 规则 {stored_rv}",
                        "stored_rule_version": stored_rv,
                        "stored_standards_version": stored_snap.get("standards_version"),
                        "stored_metric_contract_version": stored_snap.get("metric_contract_version"),
                        "current_rule_version": rule_registry.RULE_REGISTRY_VERSION,
                        "captured_at": stored_snap.get("captured_at"),
                        "differs_from_recalculation": differs_flag,
                        "recalculation_diff_summary": diff_summary,
                        "snapshot": stored_snap,
                    }
                else:
                    # Legacy v1 snapshot: do NOT silently pass newly recalculated fields off as frozen history!
                    missing_fields = [
                        "frozen_diagnosis",
                        "frozen_prescription_base",
                        "frozen_review_checklist",
                        "frozen_coach_brief",
                    ]
                    out_diag = {
                        "snapshot_partial_legacy": True,
                        "missing_fields": missing_fields,
                        "tier": copy.deepcopy(stored_snap.get("tier") or diag["tier"]),
                        "readiness": copy.deepcopy(stored_snap.get("readiness") or diag["readiness"]),
                        "derived": copy.deepcopy(stored_snap.get("derived_key_metrics") or {}),
                        "normalized_input": copy.deepcopy(diag["normalized_input"]),
                        "dirty_data_gate": copy.deepcopy(diag["dirty_data_gate"]),
                        "standards": {"version": stored_snap.get("standards_version"), "legacy_partial_snapshot": True, "tier_benchmarks": []},
                        "note": "旧版 v1 快照仅保存了分层、准备度与核心派生指标，其余完整诊断字段在当年未冻结；如需现行规则重算请切换 recalculate 模式。",
                    }
                    out_presc = {
                        "legacy_partial_snapshot": True,
                        "rule_version": stored_rv,
                        "diff_cards": [],
                        "summary_counts": {"total_rules": 0, "actionable_rules": 0, "accepted": 0, "rejected": 0, "modified": 0, "pending": 0},
                        "note": "旧版 v1 快照未冻结历史处方明细，未混入当前重算处方。",
                    }
                    out_rev_items = []
                    out_brief = {
                        "legacy_partial_snapshot": True,
                        "headline": "旧版部分快照（仅含当年分层与核心指标）",
                        "actions": [],
                    }
                    if isinstance(stored_snap.get("reference_meta"), dict):
                        out_ref_meta = {
                            **stored_snap["reference_meta"],
                            "prior_session_ids": stored_snap.get("prior_session_ids") or [],
                            "disclaimer": ref_info["disclaimer"],
                        }
                    snapshot_meta = {
                        "mode": "snapshot",
                        "has_snapshot": True,
                        "snapshot_schema_version": snap_ver,
                        "is_frozen_top_level": True,
                        "is_partial_legacy_snapshot": True,
                        "missing_fields": missing_fields,
                        "label": "按当时版本查看（旧版部分快照，缺字段已显式标记）",
                        "version_badge": f"旧版部分快照 v1 · 规则 {stored_rv}",
                        "stored_rule_version": stored_rv,
                        "stored_standards_version": stored_snap.get("standards_version"),
                        "current_rule_version": rule_registry.RULE_REGISTRY_VERSION,
                        "captured_at": stored_snap.get("captured_at"),
                        "differs_from_recalculation": differs_flag,
                        "recalculation_diff_summary": diff_summary,
                        "snapshot": stored_snap,
                    }
            else:
                snapshot_meta = {
                    "mode": "recalculated_no_snapshot",
                    "has_snapshot": False,
                    "snapshot_schema_version": None,
                    "is_frozen_top_level": False,
                    "is_partial_legacy_snapshot": False,
                    "missing_fields": ["analysis_snapshot"],
                    "label": "旧记录无历史快照，仅支持按当前规则重算",
                    "version_badge": f"无快照 · 按当前规则重算 ({rule_registry.RULE_REGISTRY_VERSION})",
                    "stored_rule_version": None,
                    "current_rule_version": rule_registry.RULE_REGISTRY_VERSION,
                    "captured_at": None,
                    "differs_from_recalculation": False,
                    "recalculation_diff_summary": [],
                    "snapshot": None,
                }
        else:
            stored_rv = (stored_snap or {}).get("rule_version") or latest.get("rule_version") or None
            snapshot_meta = {
                "mode": "recalculate",
                "has_snapshot": stored_snap is not None,
                "snapshot_schema_version": (stored_snap or {}).get("snapshot_schema_version") if isinstance(stored_snap, dict) else None,
                "is_frozen_top_level": False,
                "is_partial_legacy_snapshot": False,
                "missing_fields": [],
                "label": "按当前规则重算" + ("（与历史快照存在差异）" if differs_flag else ""),
                "version_badge": (
                    f"当前规则重算 ({rule_registry.RULE_REGISTRY_VERSION}) · 相对快照有变化"
                    if differs_flag
                    else f"当前规则重算 ({rule_registry.RULE_REGISTRY_VERSION})"
                ),
                "stored_rule_version": stored_rv,
                "current_rule_version": rule_registry.RULE_REGISTRY_VERSION,
                "captured_at": (stored_snap or {}).get("captured_at"),
                "differs_from_snapshot": differs_flag,
                "snapshot_diff_summary": diff_summary,
                "snapshot": stored_snap,
            }

        return {
            "athlete": ath,
            "skipped_sessions": skipped,
            "session_id": latest["id"],
            "session_time": latest.get("session_time", ""),
            "data_origin": latest.get("data_origin") or "unknown",
            "channel": latest.get("channel", "A"),
            "external_session_id": latest.get("external_session_id"),
            "batch_id": latest.get("batch_id"),
            "sessions_list": sessions_list,
            "test_date": latest["test_date"],
            "reference_meta": out_ref_meta,
            "snapshot_meta": snapshot_meta,
            "review_checklist": out_rev_items,
            "history": all_hist,
            "risk_radar": radar,
            "rtp_history": [{"id": row["session_id"], "date": row["test_date"],
                             "protocol": row["radar_protocol"], "metrics": row["rtp"]}
                            for row in hist_metrics if row["rtp"] and not row["radar_mass_drift"]],
            "trajectory_3": trajectory,
            "diagnosis": out_diag,
            "coach_brief": out_brief,
            "progress_report": build_progress_report(ath, all_hist),
            "prescription": out_presc,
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
        team_mat: list[list[float]] = []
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
            target_date = body.get("test_date") or (sessions[-1]["test_date"] if sessions else None)
            team_mat = self._select_team_reference(
                target_athlete_id=athlete_id,
                team=body.get("team") or ath_rec.get("team"),
                source_org=body.get("source_org") or ath_rec.get("source_org"),
                as_of_date=target_date,
                as_of_session_id=sessions[-1]["id"] if sessions else None,
            )["matrix"]
            hist_metrics = self._extract_history_metrics(
                sessions[:-1] if body.get("sandbox") else sessions,
                default_sex=ath_rec.get("sex"),
            )
            if sessions and body.get("sandbox"):
                decisions = self.db.get_coach_decisions(athlete_id, sessions[-1]["id"])
        elif body.get("team") and body.get("test_date"):
            team_mat = self._select_team_reference(
                team=body.get("team"),
                source_org=body.get("source_org"),
                as_of_date=body.get("test_date"),
            )["matrix"]

        diag = run_full_diagnosis(
            body,
            history_sessions=hist_metrics,
            team_healthy_matrix=team_mat,
            operating_mode=body.get("_operating_mode") or self.operating_mode,
        )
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
        "sj_height_method": "sj_height_method",
        "sj测高方法": "sj_height_method",
        "cmj_height_method": "cmj_height_method",
        "cmj测高方法": "cmj_height_method",
        "测高方法": "cmj_height_method",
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
        "external_session_id": "external_session_id",
        "场次编号": "external_session_id",
        "外部场次id": "external_session_id",
        "batch_id": "batch_id",
        "批次编号": "batch_id",
        "source_org": "source_org",
        "机构": "source_org",
        "来源机构": "source_org",
        "session_time": "session_time",
        "test_time": "session_time",
        "测试时间": "session_time",
    }

    def _check_scoped_session_dedup_or_conflict(
        self,
        *,
        athlete_id: str,
        test_date: str,
        session_time: str,
        source_org: str,
        external_session_id: str | None,
        batch_id: str | None,
        input_fp: str,
        deduplicate: bool,
    ) -> tuple[str, int | None, str | None]:
        """
        Returns `("none" | "duplicate" | "conflict", existing_session_id, message)`.
        1. When `external_session_id` is supplied, checks within `source_org`:
           - identical fingerprint + same athlete -> idempotent duplicate (even if deduplicate=False!)
           - changed fingerprint or different athlete -> conflict (never silently overwrites!)
        2. When `deduplicate=True` without `external_session_id`:
           - checks existing sessions of `athlete_id` on `test_date` with matching `session_time`,
             `batch_id`, `source_org`, and `input_fingerprint`. Different times/batches even with
             identical scores are preserved as separate sessions.
        """
        org_clean = str(source_org or "").strip()
        ext_clean = str(external_session_id or "").strip()
        bat_clean = str(batch_id or "").strip() or None
        time_clean = str(session_time or "").strip()

        if ext_clean:
            matches = self.db.find_sessions_by_external_id(org_clean, ext_clean)
            if matches:
                ex = matches[-1]
                ex_fp = ex.get("input_fingerprint") or ""
                if not ex_fp:
                    ex_ath = self.db.get_athlete(ex["athlete_id"])
                    ex_pay = dict(ex["payload"])
                    if not ex_pay.get("sex") and ex_ath and ex_ath.get("sex"):
                        ex_pay["sex"] = ex_ath["sex"]
                    ex_n, _ = normalize_vendor_payload(ex_pay)
                    ex_fp = self._compute_session_fingerprint(ex_n, ex["payload"])
                if ex["athlete_id"] == athlete_id and ex["test_date"] == test_date and ex_fp == input_fp:
                    return "duplicate", int(ex["id"]), "与已有同机构同外部场次编号记录幂等合并，未重复入库"
                return (
                    "conflict",
                    int(ex["id"]),
                    f"来源机构 {org_clean or '默认'} 的外部场次编号 {ext_clean} 已存在（session #{ex['id']}）且内容或人员发生变化，未覆盖原记录。",
                )

        if deduplicate and self.db.get_athlete(athlete_id):
            existing_ath = self.db.get_athlete(athlete_id)
            for ex in self.db.get_sessions(athlete_id, with_waveforms=False):
                if ex["test_date"] != test_date:
                    continue
                if str(ex.get("source_org") or "").strip() != org_clean:
                    continue
                ex_ext = str(ex.get("external_session_id") or "").strip()
                if ex_ext and ex_ext != ext_clean:
                    continue
                ex_bat = str(ex.get("batch_id") or "").strip() or None
                if ex_bat != bat_clean:
                    continue
                if str(ex.get("session_time") or "").strip() != time_clean:
                    continue
                ex_fp = ex.get("input_fingerprint") or ""
                if not ex_fp:
                    ex_pay = dict(ex["payload"])
                    if not ex_pay.get("sex") and existing_ath and existing_ath.get("sex"):
                        ex_pay["sex"] = existing_ath["sex"]
                    ex_n, _ = normalize_vendor_payload(ex_pay)
                    ex_fp = self._compute_session_fingerprint(ex_n, ex["payload"])
                if ex_fp == input_fp:
                    return "duplicate", int(ex["id"]), "与已有同日同时段完全相同记录幂等合并，未重复入库"

        return "none", None, None

    def ingest_summary(
        self,
        body: dict[str, Any],
        *,
        deduplicate: bool = False,
        waveform: dict[str, Any] | None = None,
        require_measurement: bool = False,
    ) -> dict[str, Any]:
        """Channel A (or Channel B when verified raw waveform supplied) ingestion with Dirty Data Gate & v2 snapshot."""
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
        raw_org = body.get("source_org") or folded.get("source_org") or folded.get("org_id") or ""
        raw_org = self._authorized_org(athlete_id, raw_org)
        raw_ext_sid = body.get("external_session_id") or folded.get("external_session_id") or ""
        raw_batch_id = body.get("batch_id") or folded.get("batch_id") or ""
        raw_stime = body.get("session_time") or body.get("test_time") or folded.get("session_time") or folded.get("test_time") or ""
        raw_explicit_sex = (
            body.get("sex")
            if body.get("sex") not in (None, "")
            else (
                body.get("gender")
                if body.get("gender") not in (None, "")
                else (folded.get("sex") if folded.get("sex") not in (None, "") else folded.get("gender"))
            )
        )
        has_explicit_sex = raw_explicit_sex not in (None, "")
        explicit_norm_sex = standards.normalize_sex(raw_explicit_sex) if has_explicit_sex else None
        inherited_sex = (athlete or {}).get("sex")
        source_org_clean = str(raw_org).strip() if raw_org else str((athlete or {}).get("source_org") or "").strip()
        ext_sid_clean = str(raw_ext_sid).strip() or None
        batch_id_clean = str(raw_batch_id).strip() or None
        stime_clean = str(raw_stime).strip()
        body = {
            **body,
            "athlete_id": athlete_id,
            "athlete_name": str(raw_name).strip(),
            "sport_position": (str(raw_pos).strip() if raw_pos else "") or (athlete or {}).get("sport_position") or "general",
        }
        if str(body.get("data_origin") or "").strip().lower() == "demo" and athlete and athlete.get("data_origin") != "demo":
            raise ValueError("请为模拟数据使用独立编号，不能将示例写入正式档案。")
        if athlete and athlete.get("data_origin") == "demo":
            body["data_origin"] = "demo"
        body.pop("gender", None)
        if has_explicit_sex:
            body["sex"] = explicit_norm_sex
        else:
            body.pop("sex", None)
        if raw_team:
            body["team"] = str(raw_team).strip()
        if raw_jersey:
            body["jersey"] = str(raw_jersey).strip()
        if source_org_clean:
            body["source_org"] = source_org_clean
        if ext_sid_clean:
            body["external_session_id"] = ext_sid_clean
        if batch_id_clean:
            body["batch_id"] = batch_id_clean
        if stime_clean:
            body["session_time"] = stime_clean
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
        eval_body = dict(body)
        if not has_explicit_sex and inherited_sex:
            eval_body["sex"] = inherited_sex
        norm, align_log = normalize_vendor_payload(eval_body)
        dirty = validate_dirty_data(norm)
        if require_measurement and dirty["passed"] and not _has_measurement(norm, body):
            dirty["passed"] = False
            dirty["errors"].append({"code": "MEASUREMENT_MISSING",
                "message": "没有识别到实测成绩，请检查列名、数值和单位。例如 CMJ 高度用 cmj_h_cm（厘米）。"})
        if require_measurement and dirty["passed"]:
            if not folded.get("test_date"):
                align_log.append("未填写日期，使用当天日期")
            if norm["sex"] == "unknown":
                align_log.append("性别未注明，不参加分组比较")
            for key in ("cmj", "sj"):
                if norm.get(key + "_h_m") is not None and norm.get(key + "_height_method") == "unspecified":
                    align_log.append(key.upper() + " 高度测法未记，该高度不参加分组比较")
        if not dirty["passed"]:
            return {
                "accepted": False,
                "blocked_by_dirty_gate": True,
                "dirty_data_gate": dirty,
                "alignment_log": align_log,
            }

        body["test_date"] = norm["test_date"]
        eval_body["test_date"] = norm["test_date"]
        input_fp = self._compute_session_fingerprint(norm, body)
        chk_state, ex_sid, chk_msg = self._check_scoped_session_dedup_or_conflict(
            athlete_id=athlete_id,
            test_date=norm["test_date"],
            session_time=stime_clean,
            source_org=source_org_clean,
            external_session_id=ext_sid_clean,
            batch_id=batch_id_clean,
            input_fp=input_fp,
            deduplicate=deduplicate,
        )
        if chk_state == "conflict":
            return {
                "accepted": False,
                "conflict": True,
                "conflict_code": "EXTERNAL_SESSION_CONFLICT",
                "existing_session_id": ex_sid,
                "dirty_data_gate": {
                    "passed": False,
                    "errors": [{"code": "EXTERNAL_SESSION_CONFLICT", "message": chk_msg}],
                    "warnings": [],
                },
                "alignment_log": align_log,
            }
        if chk_state == "duplicate":
            return {
                "accepted": True,
                "deduplicated": True,
                "session_id": ex_sid,
                "test_date": norm["test_date"], "session_time": stime_clean,
                "athlete_id": athlete_id,
                "tier": determine_fallback_tier(norm),
                "dirty_data_gate": dirty,
                "alignment_log": align_log + ([chk_msg] if chk_msg else []),
            }

        eff_team = str(body.get("team") or (athlete or {}).get("team") or "").strip()
        ref_info = self._select_team_reference(
            target_athlete_id=athlete_id,
            team=eff_team,
            source_org=source_org_clean,
            as_of_date=norm["test_date"],
            as_of_time=stime_clean,
        )
        prior_sessions = [
            s for s in (self._usable_sessions(athlete_id)[0] if athlete else [])
            if history_filter.session_precedes_or_equals_cutoff(
                s["test_date"], s.get("session_time", ""), s["id"], norm["test_date"], stime_clean, None
            )
        ]
        hist_metrics = self._extract_history_metrics(prior_sessions, default_sex=eval_body.get("sex"))
        diag = run_full_diagnosis(
            eval_body,
            history_sessions=hist_metrics,
            team_healthy_matrix=ref_info["matrix"],
            waveform_data=waveform,
            operating_mode=self.operating_mode,
        )
        presc_base = generate_prescription_diff(diag)
        brief_snap = coach_brief(diag, presc_base, hist_metrics)
        tags_snap = coach_squad_tags(diag)
        ath_stub = {
            "id": athlete_id,
            "name": body.get("athlete_name") or (athlete or {}).get("name") or athlete_id,
            "jersey": body.get("jersey") or (athlete or {}).get("jersey") or "",
            "team": eff_team,
            "sport_position": eval_body.get("sport_position") or "general",
            "sex": eval_body.get("sex") or "unknown",
        }
        rev_items_snap = review_checklist.build_athlete_review_items(
            athlete=ath_stub,
            session_id=0,
            test_date=norm["test_date"],
            session_time=stime_clean,
            payload=eval_body,
            diagnosis=diag,
            coach_tags=tags_snap,
            waveform=waveform,
            resolutions={},
        )
        eff_channel = "B" if waveform else "A"
        snap = self._build_session_snapshot_dict(
            diag=diag,
            ref_meta=ref_info,
            prior_session_ids=[int(s["id"]) for s in prior_sessions],
            input_fp=input_fp,
            prescription_base=presc_base,
            review_items=rev_items_snap,
            brief=brief_snap,
            athlete_profile=ath_stub,
            waveform=waveform,
            channel=eff_channel,
        )
        profile_body = {
            **body,
            "_has_explicit_sex": has_explicit_sex,
            "_raw_explicit_sex": raw_explicit_sex if has_explicit_sex else None,
        }
        sid = self.db.add_session(
            athlete_id=athlete_id,
            test_date=norm["test_date"],
            channel=eff_channel,
            tier=diag["tier"]["tier"],
            payload=body,
            waveform=waveform,
            profile=profile_body,
            data_origin=body.get("data_origin") or "production",
            session_time=stime_clean,
            source_org=source_org_clean,
            external_session_id=ext_sid_clean,
            batch_id=batch_id_clean,
            rule_version=rule_registry.RULE_REGISTRY_VERSION,
            input_fingerprint=input_fp,
            analysis_snapshot=snap,
        )
        self._stamp_snapshot_session_id(snap, sid)
        self.db.update_session_snapshot(sid, snap)
        return {
            "accepted": True,
            "session_id": sid,
            "athlete_id": athlete_id,
            "test_date": norm["test_date"], "session_time": stime_clean,
            "channel": eff_channel,
            "has_waveform": bool(waveform),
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
            if self._request_scope:
                payload["source_org"] = self._authorized_org(aid, sess.get("source_org") or payload.get("source_org"))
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
                raw_partner_sex = payload.get("sex") if payload.get("sex") not in (None, "") else payload.get("gender")
                has_partner_sex = raw_partner_sex not in (None, "")
                if has_partner_sex:
                    payload["sex"] = standards.normalize_sex(raw_partner_sex)
                else:
                    payload.pop("sex", None)
                payload.pop("gender", None)
                eval_payload = dict(payload)
                if not has_partner_sex and existing_ath and existing_ath.get("sex"):
                    eval_payload["sex"] = existing_ath["sex"]
                norm, norm_log = normalize_vendor_payload(eval_payload)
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

                stime_p = str(sess.get("session_time") or payload.get("session_time") or "").strip()
                org_p = str(sess.get("source_org") or payload.get("source_org") or (existing_ath or {}).get("source_org") or "").strip()
                ext_p = sess.get("external_session_id") or payload.get("external_session_id")
                bat_p = sess.get("batch_id") or payload.get("batch_id")
                input_fp_p = self._compute_session_fingerprint(norm, payload)

                hist_sessions = self._usable_sessions(aid)[0] if existing_ath else []
                prior = [
                    s for s in hist_sessions
                    if history_filter.session_precedes_or_equals_cutoff(
                        s["test_date"], s.get("session_time", ""), s["id"], norm["test_date"], stime_p, None
                    )
                ]
                eff_team_p = str(payload.get("team") or (existing_ath or {}).get("team") or "").strip()
                ref_info_p = self._select_team_reference(
                    target_athlete_id=aid,
                    team=eff_team_p,
                    source_org=org_p,
                    as_of_date=norm["test_date"],
                    as_of_time=stime_p,
                )
                hist_metrics = self._extract_history_metrics(prior, default_sex=eval_payload.get("sex") or (existing_ath or {}).get("sex"))
                diag = run_full_diagnosis(
                    eval_payload,
                    history_sessions=hist_metrics,
                    team_healthy_matrix=ref_info_p["matrix"],
                    waveform_data=wf,
                    operating_mode=self.operating_mode,
                )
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
                    chk_state, ex_sid, chk_msg = self._check_scoped_session_dedup_or_conflict(
                        athlete_id=aid,
                        test_date=norm["test_date"],
                        session_time=stime_p,
                        source_org=org_p,
                        external_session_id=str(ext_p).strip() if ext_p else None,
                        batch_id=str(bat_p).strip() if bat_p else None,
                        input_fp=input_fp_p,
                        deduplicate=deduplicate,
                    )
                    if chk_state == "conflict":
                        raise ValueError(chk_msg or "外部场次编号冲突，未直接覆盖已有记录。")
                    if chk_state == "duplicate":
                        sid = ex_sid
                        is_dup = True
                        if chk_msg:
                            align_notes.append(chk_msg)
                    if not is_dup:
                        tags_p = coach_squad_tags(diag)
                        ath_stub_p = {
                            "id": aid,
                            "name": aname,
                            "jersey": payload.get("jersey") or (existing_ath or {}).get("jersey") or "",
                            "team": eff_team_p,
                            "sport_position": eval_payload.get("sport_position") or "general",
                            "sex": eval_payload.get("sex") or "unknown",
                        }
                        rev_p = review_checklist.build_athlete_review_items(
                            athlete=ath_stub_p,
                            session_id=0,
                            test_date=norm["test_date"],
                            session_time=stime_p,
                            payload=eval_payload,
                            diagnosis=diag,
                            coach_tags=tags_p,
                            waveform=wf,
                            resolutions={},
                        )
                        snap_p = self._build_session_snapshot_dict(
                            diag=diag,
                            ref_meta=ref_info_p,
                            prior_session_ids=[int(s["id"]) for s in prior],
                            input_fp=input_fp_p,
                            prescription_base=presc,
                            review_items=rev_p,
                            brief=brief,
                            athlete_profile=ath_stub_p,
                            waveform=wf,
                            channel="B" if wf else "A",
                        )
                        partner_profile = {
                            **payload,
                            "_has_explicit_sex": has_partner_sex,
                            "_raw_explicit_sex": raw_partner_sex if has_partner_sex else None,
                        }
                        sid = self.db.add_session(
                            athlete_id=aid,
                            test_date=norm["test_date"],
                            channel="B" if wf else "A",
                            tier=diag["tier"]["tier"],
                            payload=payload,
                            waveform=wf,
                            profile=partner_profile,
                            data_origin="demo" if (existing_ath or {}).get("data_origin") == "demo" else "production",
                            session_time=stime_p,
                            source_org=org_p,
                            external_session_id=str(ext_p).strip() if ext_p else None,
                            batch_id=str(bat_p).strip() if bat_p else None,
                            rule_version=rule_registry.RULE_REGISTRY_VERSION,
                            input_fingerprint=input_fp_p,
                            analysis_snapshot=snap_p,
                        )
                        self._stamp_snapshot_session_id(snap_p, sid)
                        self.db.update_session_snapshot(sid, snap_p)
                if is_dup:
                    skipped_duplicates += 1
                else:
                    imported += 1

                rows_out.append({
                    "row": idx,
                    "athlete_id": aid,
                    "athlete_name": aname,
                    "accepted": True,
                    "test_date": norm["test_date"], "session_time": stime_p,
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

    def reviewed_import(self, body: dict[str, Any], *, tenant_scope: str = "") -> dict[str, Any]:
        """Preview and confirm use the same parsers, identity checks and duplicate logic."""
        action = body.get("action")
        if action not in ("preview", "commit"):
            raise ValueError("请先预检，再确认导入。")
        preview = action == "preview"
        dedup = body.get("deduplicate", True)
        if not isinstance(dedup, bool):
            raise ValueError("重复检测设置应为布尔值。")
        sources = [k for k in ("archive", "files", "csv_text") if k in body]
        if len(sources) != 1:
            raise ValueError("请单独选择一份 CSV、一组组测文件或一个 ZIP。")
        source = sources[0]
        files = group_csv.from_archive(body[source]) if source == "archive" else body.get("files")
        if source != "csv_text" and (not isinstance(files, list) or not files):
            raise ValueError("组测文件为空。")
        fingerprint = hashlib.sha256()
        def include(value):
            fingerprint.update(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode())
        include([tenant_scope, source, body[source], body.get("filename"), dedup, rule_registry.RULE_REGISTRY_VERSION])
        # Do not replace the shared service's connection or cache while another request reads.
        worker = copy.copy(self)
        worker._squad_cache = None
        worker._request_scope = tenant_scope
        with self.db.batch(preview=preview) as db:
            worker.db = db
            if source == "csv_text":
                result = worker.ingest_csv_batch(body[source], deduplicate=dedup, filename=body.get("filename"),
                                                 require_measurement=True)
            else:
                result = worker.ingest_group(files, deduplicate=dedup)
            result.pop("athlete_reports", None)
            # Compare actual outcomes as well as input to catch changes since the preview.
            include(result["rows"])
            receipt = fingerprint.hexdigest()
            if not preview and body.get("receipt") != receipt:
                raise GateError(409, "IMPORT_CHANGED", "文件、规则或入库结果已改变。没有保存本批记录，请重新预检。")
            result["preview"] = preview
            result["eligible"] = result["imported"]
            if preview:
                result["receipt"] = receipt
                result["imported"] = 0
                for row in result["rows"]:
                    row.pop("session_id", None)
        return result

    def ingest_csv_batch(
        self,
        csv_text: str | bytes,
        *,
        deduplicate: bool = False,
        filename: str | None = None,
        bw_kg_override: float | None = None,
        require_measurement: bool = False,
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
                res = self.ingest_summary(clean_row, deduplicate=deduplicate, require_measurement=require_measurement)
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
                "test_date": res.get("test_date") or clean_row.get("test_date"),
                "session_time": res.get("session_time") or clean_row.get("session_time"),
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
        wf_t_s: list[float] | None = None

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
            wf_t_s = parsed.get("t_s")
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

        self._authorized_org(athlete_id)
        athlete = self.db.get_athlete(athlete_id) if athlete_id else None
        raw_wf_sex = (
            body.get("sex")
            if body.get("sex") not in (None, "")
            else (body.get("gender") if body.get("gender") not in (None, "") else csv_meta.get("sex"))
        )
        has_explicit_wf_sex = raw_wf_sex not in (None, "")
        resolved_sex = standards.normalize_sex(raw_wf_sex) if has_explicit_wf_sex else (athlete or {}).get("sex")
        kind = test_type.replace("-", "_")
        if kind in ISO_TYPES:
            if body.get("demo_mode"):
                raise ValueError("跳跃演示数据不能用于等长测量。")
            bw = number(body.get("bw_kg"), positive=True)
            trial = isometric_channels(kind, fz_l, fz_r, fs, bw, body.get("leg"))
            metrics = iso_peaks([trial])
            payload = dict(metrics, bw_kg=bw, test_date=body.get("test_date"), athlete_id=athlete_id)
            if has_explicit_wf_sex:
                payload["sex"] = resolved_sex
            eval_iso_payload = dict(payload, **({"sex": resolved_sex} if resolved_sex else {}))
            diag = run_full_diagnosis(eval_iso_payload)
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

        wf_analysis = analyze_cmj_waveform(fz_l, fz_r, fs=fs, test_type=test_type, t_s=wf_t_s)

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
                        wf_presc = generate_prescription_diff(diag)
                        wf_brief = coach_brief(diag, wf_presc, self._extract_history_metrics(prior, default_sex=resolved_sex))
                        wf_tags = coach_squad_tags(diag)
                        wf_rev = review_checklist.build_athlete_review_items(
                            athlete=athlete,
                            session_id=0,
                            test_date=payload["test_date"],
                            session_time="",
                            payload=payload,
                            diagnosis=diag,
                            coach_tags=wf_tags,
                            waveform=wf_analysis,
                            resolutions={},
                        )
                        wf_ref = self._select_team_reference(
                            target_athlete_id=athlete_id,
                            team=(athlete or {}).get("team"),
                            source_org=(athlete or {}).get("source_org"),
                            as_of_date=payload["test_date"],
                        )
                        wf_fp = self._compute_session_fingerprint(diag["normalized_input"], payload)
                        wf_snap = self._build_session_snapshot_dict(
                            diag=diag,
                            ref_meta=wf_ref,
                            prior_session_ids=[int(s["id"]) for s in prior],
                            input_fp=wf_fp,
                            prescription_base=wf_presc,
                            review_items=wf_rev,
                            brief=wf_brief,
                            athlete_profile=athlete,
                            waveform=wf_analysis,
                            channel="B",
                        )
                        saved_session_id = self.db.add_session(
                            athlete_id=athlete_id, test_date=payload["test_date"], channel="B",
                            source_org=athlete.get("source_org") or "",
                            data_origin="demo" if athlete.get("data_origin") == "demo" else "production",
                            tier=diag["tier"]["tier"], payload=payload, waveform=wf_analysis,
                            rule_version=rule_registry.RULE_REGISTRY_VERSION,
                            input_fingerprint=wf_fp,
                            analysis_snapshot=wf_snap,
                        )
                        self._stamp_snapshot_session_id(wf_snap, saved_session_id)
                        self.db.update_session_snapshot(saved_session_id, wf_snap)

        return {
            "test_type": test_type,
            "saved_session_id": saved_session_id,
            "save_skipped_reason": save_skipped_reason,
            "standards": decision,
            "waveform": wf_analysis,
        }

    def record_prescription_decision(self, body: dict[str, Any]) -> dict[str, Any]:
        aid = str(body.get("athlete_id") or "").strip()
        rule_id = str(body.get("rule_id") or "").strip()
        st_val = str(body.get("status") or "").strip().lower()
        if not aid or not rule_id:
            raise ValueError("请提供有效的运动员编号与规则节点。")
        if st_val == "modified":
            raise ValueError("结构化改课 (modified) 当前版本暂未开放，请使用采纳 (accepted)、驳回 (rejected) 或撤销 (revoked)。")
        if st_val not in ("accepted", "rejected", "pending", "revoked"):
            raise ValueError("请提供有效的确认状态 (pending / accepted / rejected / revoked)。")
        sid_int = self.db._validate_positive_session_id(body.get("session_id"))
        if not self.db.get_athlete(aid):
            raise KeyError(f"未找到运动员 ID: {aid}")
        all_ath_sessions = self.db.get_sessions(aid, with_waveforms=False)
        if not any(s["id"] == sid_int for s in all_ath_sessions):
            # Distinguish non-existent session (404) vs session belonging to another athlete (422)
            with self.db._conn() as conn:
                other = conn.execute("SELECT athlete_id FROM test_sessions WHERE id=?", (sid_int,)).fetchone()
            if other is None:
                raise KeyError(f"未找到场次 ID: {sid_int}")
            raise ValueError(f"场次 {sid_int} 不属于运动员 {aid}。")

        analysis = self.get_athlete_analysis(aid, session_id=sid_int)
        presc = analysis["prescription"]
        card_map = {c["rule_id"]: c for c in presc["diff_cards"]}
        if rule_id not in card_map:
            raise ValueError(f"规则节点 {rule_id} 不属于该场次当前有效的建议列表。")
        card = card_map[rule_id]
        if not card["overridable"] and st_val == "rejected":
            raise ValueError(f"保护性限制或告知规则 {rule_id} 不可驳回。")

        return self.db.save_coach_decision(
            athlete_id=aid,
            session_id=sid_int,
            rule_id=rule_id,
            status=st_val,
            reason=str(body.get("reason") or ""),
            rule_version=presc["rule_version"],
            input_fingerprint=presc["input_fingerprint"],
            actor=str(body.get("actor") or "本机教练操作"),
            valid_rule_ids=set(card_map.keys()),
        )

    def revoke_prescription_decision(self, body: dict[str, Any]) -> dict[str, Any]:
        """V11: Non-destructively revokes a prior coach decision while preserving full version/actor/date audit trail."""
        actor = str(body.get("actor") or "").strip()
        if not actor:
            raise ValueError("撤销处方确认须提供具名操作人 actor。")
        reason = str(body.get("reason") or "").strip()
        if not reason:
            raise ValueError("撤销处方确认须填写撤销理由 reason。")
        return self.record_prescription_decision({
            **body,
            "status": "revoked",
            "actor": actor,
            "reason": reason,
        })

    def record_completed_training_load(self, body: dict[str, Any]) -> dict[str, Any]:
        """V11: Logs actual completed training load as a separate event distinct from machine prescriptions."""
        rec = self.db.record_completed_training_load(
            athlete_id=str(body.get("athlete_id") or ""),
            session_id=body.get("session_id"),
            load_date=str(body.get("load_date") or ""),
            modality=str(body.get("modality") or "general_strength"),
            sets_completed=body.get("sets_completed"),
            rpe=body.get("rpe"),
            duration_min=body.get("duration_min"),
            volume_load_au=body.get("volume_load_au"),
            recorded_by=str(body.get("recorded_by") or body.get("actor") or "本机教练操作"),
            notes=str(body.get("notes") or ""),
        )
        return {"ok": True, "completed_load": rec}

    def list_completed_training_loads(self, athlete_id: str | None = None, limit: int = 100) -> dict[str, Any]:
        return {"items": self.db.list_completed_training_loads(athlete_id=athlete_id, limit=limit)}

    def sync_prescription_plan(self, body: dict[str, Any]) -> dict[str, Any]:
        aid = str(body.get("athlete_id") or "").strip()
        if not aid:
            raise ValueError("请提供有效的运动员编号 athlete_id。")
        sid_int = self.db._validate_positive_session_id(body.get("session_id"))
        if not self.db.get_athlete(aid):
            raise KeyError(f"未找到运动员 ID: {aid}")
        all_ath_sessions = self.db.get_sessions(aid, with_waveforms=False)
        if not any(s["id"] == sid_int for s in all_ath_sessions):
            with self.db._conn() as conn:
                other = conn.execute("SELECT athlete_id FROM test_sessions WHERE id=?", (sid_int,)).fetchone()
            if other is None:
                raise KeyError(f"未找到场次 ID: {sid_int}")
            raise ValueError(f"场次 {sid_int} 不属于运动员 {aid}。")

        summary_obj = body.get("summary")
        if summary_obj is not None and not isinstance(summary_obj, dict):
            raise ValueError("同步摘要 summary 须为 JSON 对象。")

        analysis = self.get_athlete_analysis(aid, session_id=sid_int)
        presc = analysis["prescription"]
        confirmed_only_summary = {
            "test_date": analysis["test_date"],
            "rule_version": presc["rule_version"],
            "input_fingerprint": presc["input_fingerprint"],
            "confirmed_weekly_plan": presc["confirmed_weekly_plan"],
            "confirmed_ratios": presc["confirmed_ratios"],
            "confirmed_rule_ids": [c["rule_id"] for c in presc["diff_cards"] if c["coach_decision"] == "accepted"],
            "pending_rule_ids": [
                c["rule_id"] for c in presc["diff_cards"] if c["actionable"] and c["coach_decision"] == "pending"
            ],
            "rejected_rule_ids": [c["rule_id"] for c in presc["diff_cards"] if c["coach_decision"] == "rejected"],
            "client_meta": {
                k: v for k, v in (summary_obj or {}).items()
                if k in ("coach_tier", "selected_focus", "selected_plan")
            },
        }
        return self.db.log_plan_sync(
            athlete_id=aid,
            session_id=sid_int,
            summary=confirmed_only_summary,
            synced_by=str(body.get("synced_by") or "本机教练操作"),
        )


    def resolve_review_item(self, body: dict[str, Any]) -> dict[str, Any]:
        aid = str(body.get("athlete_id") or "").strip()
        item_key = str(body.get("item_key") or "").strip()
        action_taken = str(body.get("action_taken") or "").strip()
        if not aid or not item_key or not action_taken:
            raise ValueError("请提供运动员编号、复核项标识与实际处理方式。")
        sid_int = self.db._validate_positive_session_id(body.get("session_id"))
        if not self.db.get_athlete(aid):
            raise KeyError(f"未找到运动员 ID: {aid}")
        all_ath_sessions = self.db.get_sessions(aid, with_waveforms=False)
        if not any(s["id"] == sid_int for s in all_ath_sessions):
            with self.db._conn() as conn:
                other = conn.execute("SELECT athlete_id FROM test_sessions WHERE id=?", (sid_int,)).fetchone()
            if other is None:
                raise KeyError(f"未找到场次 ID: {sid_int}")
            raise ValueError(f"场次 {sid_int} 不属于运动员 {aid}。")
        saved = self.db.save_review_resolution(
            athlete_id=aid,
            session_id=sid_int,
            item_key=item_key,
            reviewer=str(body.get("reviewer") or "本机教练操作"),
            action_taken=action_taken,
            reason=str(body.get("reason") or ""),
            retested=bool(body.get("retested")),
            linked_trial_index=int(body["linked_trial_index"]) if body.get("linked_trial_index") not in (None, "") else None,
        )
        return {"ok": True, "resolution": saved}

    # ------------------------------------------------------------------
    # P2-12 / V01 / V02 single-template vendor export adapter → Channel A/B ingest
    # ------------------------------------------------------------------
    @staticmethod
    def _build_vendor_waveform_artifact(
        bound_waveforms: list[dict[str, Any]],
        session_payload: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
        """
        V01: Converts verified bound vendor waveform files into a persistable SQLite
        waveform artifact connected to `analyze_cmj_waveform` (with compact lossless
        raw signal blob for recomputation) while cleanly logging excluded bad waveforms.
        Returns (primary_waveform_dict_or_None, excluded_log, additional_warnings).
        """
        excluded: list[dict[str, Any]] = []
        extra_warn: list[dict[str, Any]] = []
        analyzed_records: list[dict[str, Any]] = []

        for wf in bound_waveforms:
            if not wf.get("format_readable") or not wf.get("qc_passed"):
                excluded.append({
                    "file": wf.get("file"),
                    "file_sha256": wf.get("file_sha256"),
                    "test_id": wf.get("test_id"),
                    "trial_id": wf.get("trial_id") or None,
                    "reasons": list(wf.get("reasons") or ["WAVEFORM_QC_FAILED"]),
                    "states": dict(wf.get("states") or {}),
                })
                continue

            raw = wf.get("_raw_arrays")
            if not isinstance(raw, dict):
                excluded.append({
                    "file": wf.get("file"),
                    "file_sha256": wf.get("file_sha256"),
                    "test_id": wf.get("test_id"),
                    "trial_id": wf.get("trial_id") or None,
                    "reasons": ["WAVEFORM_RAW_ARRAYS_UNAVAILABLE"],
                })
                continue

            t_list = raw["time_s"]
            fz_l_list = raw.get("fz_l_n")
            fz_r_list = raw.get("fz_r_n")
            fz_tot_list = raw["fz_tot_n"]
            fs = float(raw["sample_rate_hz"])
            channels = list(raw["channels"])
            blob = vendor_export_adapter.encode_raw_signal_blob(
                t_list, fz_l_list, fz_r_list, fz_tot_list, sample_rate_hz=fs, channels=channels,
            )
            prov = {
                "file": wf.get("file"),
                "file_sha256": wf.get("file_sha256"),
                "source_system": wf.get("source_system") or None,
                "tenant_id": wf.get("tenant_id") or None,
                "profile_id": wf.get("profile_id") or None,
                "session_id": wf.get("session_id") or None,
                "test_id": wf.get("test_id") or None,
                "trial_id": wf.get("trial_id") or None,
                "recording_id": wf.get("recording_id") or None,
                "binding_mode": wf.get("binding_mode"),
                "declared_sample_rate_hz": wf.get("declared_sample_rate_hz"),
                "channels": channels,
                "qc": copy.deepcopy(wf.get("qc") or {}),
                "states": dict(wf.get("states") or {}),
            }

            if wf.get("analyzable"):
                tt = wf.get("test_type") or "CMJ"
                if tt not in ("CMJ", "SJ"):
                    tt = "CMJ"
                fz_l_arr = np.asarray(fz_l_list if fz_l_list is not None else [v * 0.5 for v in fz_tot_list], dtype=np.float64)
                fz_r_arr = np.asarray(fz_r_list if fz_r_list is not None else [v * 0.5 for v in fz_tot_list], dtype=np.float64)
                t_arr = np.asarray(t_list, dtype=np.float64)
                try:
                    analyzed = analyze_cmj_waveform(
                        fz_l_arr,
                        fz_r_arr,
                        fs=fs,
                        test_type=tt,
                        t_s=t_arr,
                        is_prefiltered=bool(raw.get("is_prefiltered", True)),
                        clock_sync_verified=bool(raw.get("clock_sync_verified", False)),
                    )
                    analyzed["source_test_type"] = tt
                    analyzed["analysis_status"] = "analyzed_channel_b"
                    analyzed["vendor_waveform_provenance"] = prov
                    analyzed["raw_signal_blob"] = blob
                    analyzed_records.append(analyzed)
                except ValueError as exc:
                    wf["analyzable"] = False
                    wf["states"]["analyzable"] = False
                    wf["analyzable_reasons"] = list(wf.get("analyzable_reasons") or []) + ["WAVEFORM_ENGINE_REJECTED"]
                    extra_warn.append({
                        "code": "WAVEFORM_ENGINE_REJECTED",
                        "file": wf.get("file"),
                        "message": f"波形 {wf.get('file')} 基础质控通过但通道 B 生物力学解算未通过：{exc}",
                    })
                    excluded.append({
                        "file": wf.get("file"),
                        "file_sha256": wf.get("file_sha256"),
                        "test_id": wf.get("test_id"),
                        "trial_id": wf.get("trial_id") or None,
                        "reasons": ["WAVEFORM_ENGINE_REJECTED", str(exc)],
                    })
            else:
                # Format & clock QC passed, but not a full jump trial (e.g. quiet standing / short trace):
                # persist retrievable raw reference + channel metadata without inventing jump metrics!
                bw_ref_n = float(session_payload.get("bw_kg") or 75.0) * 9.81
                step = max(1, len(t_list) // 240)
                t0 = t_list[0]
                analyzed_records.append({
                    "fs": fs,
                    "algorithm_version": "raw_archive_only",
                    "analysis_status": "stored_raw_not_jump_analyzed",
                    "analyzable": False,
                    "analyzable_reasons": list(wf.get("analyzable_reasons") or []),
                    "vendor_waveform_provenance": prov,
                    "raw_signal_blob": blob,
                    "extracted_metrics": {},
                    "series": {
                        "t_ms": [round((t_list[i] - t0) * 1000.0, 2) for i in range(0, len(t_list), step)],
                        "fz_bw": [round(fz_tot_list[i] / bw_ref_n, 3) for i in range(0, len(t_list), step)],
                        "fz_l_bw": [round(fz_l_list[i] / bw_ref_n, 3) for i in range(0, len(t_list), step)] if fz_l_list else [],
                        "fz_r_bw": [round(fz_r_list[i] / bw_ref_n, 3) for i in range(0, len(t_list), step)] if fz_r_list else [],
                    },
                })

        if not analyzed_records:
            return None, excluded, extra_warn

        # Primary waveform is the first analyzed Channel-B jump (else first stored raw trace);
        # multi-rep waveforms are preserved inside `attached_trials` so no rep is dropped or overwritten.
        primary = next((r for r in analyzed_records if r.get("analysis_status") == "analyzed_channel_b"), analyzed_records[0])
        if len(analyzed_records) > 1:
            primary["attached_trials"] = [
                {
                    "provenance": r.get("vendor_waveform_provenance"),
                    "analysis_status": r.get("analysis_status"),
                    "extracted_metrics": r.get("extracted_metrics"),
                    "phases_ms": r.get("phases_ms"),
                    "raw_signal_blob": r.get("raw_signal_blob"),
                }
                for r in analyzed_records
            ]
        return primary, excluded, extra_warn

    def recompute_session_from_waveform(self, session_id: int) -> dict[str, Any]:
        """Re-opens a persisted session waveform from SQLite and recomputes metrics from its raw signal blob (V01)."""
        wf = self.db.get_session_waveform(int(session_id))
        if not isinstance(wf, dict):
            raise KeyError(f"场次 {session_id} 没有已持久化的波形记录。")
        blob = wf.get("raw_signal_blob")
        raw = vendor_export_adapter.decode_raw_signal_blob(blob)
        if not raw:
            raise ValueError(f"场次 {session_id} 波形记录缺少可重算原始采样数据（raw_signal_blob）。")
        t_arr = np.asarray(raw["time_s"], dtype=np.float64)
        fz_tot = np.asarray(raw["fz_tot_n"], dtype=np.float64)
        fz_l = np.asarray(raw["fz_l_n"], dtype=np.float64) if raw.get("fz_l_n") is not None else fz_tot * 0.5
        fz_r = np.asarray(raw["fz_r_n"], dtype=np.float64) if raw.get("fz_r_n") is not None else fz_tot * 0.5
        fs = float(raw["sample_rate_hz"])
        tt = str(wf.get("source_test_type") or "CMJ")
        prov = wf.get("vendor_waveform_provenance") or {}
        qc_meta = prov.get("qc") or {}
        return analyze_cmj_waveform(
            fz_l,
            fz_r,
            fs=fs,
            test_type=tt if tt in ("CMJ", "SJ") else "CMJ",
            t_s=t_arr,
            clock_sync_verified=bool(qc_meta.get("clock_sync_verified", False)),
        )

    def ingest_vendor_export(
        self,
        files: list[dict[str, str]],
        *,
        save_to_db: bool = True,
        default_tz: str | None = None,
        athlete_id_map: dict[str, str] | None = None,
        strict_waveform_binding: bool = False,
        trial_selection_mode: str = "explicit_selection",
        selected_trials: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(files, list) or not files:
            raise ValueError("请提供 files 数组（每项含 name 与 text）。")
        parsed = vendor_export_adapter.parse_export(
            files,
            default_tz=default_tz,
            athlete_id_map=athlete_id_map,
            include_waveform_arrays=True,
            strict_waveform_binding=strict_waveform_binding,
            trial_selection_mode=trial_selection_mode,
            selected_trials=selected_trials,
        )
        counts = {
            "imported": 0, "duplicates": 0, "revision_conflicts": 0,
            "blocked": 0, "validated": 0, "errors": 0,
            "waveforms_persisted": 0, "waveforms_excluded": 0, "waveforms_quarantined": len(parsed["quarantined_waveforms"]),
        }
        out_sessions = []
        if self._request_scope:
            for sess in parsed["sessions"]:
                self._authorized_org(sess["athlete_id"], sess.get("source_org"))
        for sess in parsed["sessions"]:
            payload = dict(sess["payload"])
            payload["vendor_metric_meta"] = sess["metric_meta"]
            bound_wfs = sess.get("_bound_waveforms") or []
            wf_artifact, wf_excluded, wf_extra_warn = self._build_vendor_waveform_artifact(bound_wfs, payload)
            counts["waveforms_excluded"] += len(wf_excluded)
            if wf_excluded:
                payload["waveform_exclusion_log"] = wf_excluded
            sess_warnings = list(sess["warnings"]) + wf_extra_warn

            # Preserve public waveform_qc copy (never leaking internal _raw_arrays)
            public_wf_qc = copy.deepcopy(sess["waveform_qc"])
            entry = {
                "athlete_id": sess["athlete_id"],
                "source_org": sess["source_org"],
                "external_session_id": sess["external_session_id"],
                "local_date": sess["local_date"],
                "session_time": sess["session_time"],
                "test_ids": sess["test_ids"],
                "test_types": sess["test_types"],
                "layers": sess["layers"],
                "has_waveform": False,
                "waveform_persisted": False,
                "waveform_qc": public_wf_qc,
                "waveform_exclusions": wf_excluded,
                "metric_meta": sess["metric_meta"],
                "warnings": sess_warnings,
                "canonical_keys": sorted(k for k in payload if k not in ("vendor_metric_meta", "waveform_exclusion_log")),
            }
            try:
                if not save_to_db:
                    eval_payload = dict(payload)
                    known = self.db.get_athlete(sess["athlete_id"])
                    if not eval_payload.get("sex") and known and known.get("sex"):
                        eval_payload["sex"] = known["sex"]
                    norm, log = normalize_vendor_payload(eval_payload)
                    dirty = validate_dirty_data(norm)
                    entry.update(
                        status="validated" if dirty["passed"] else "blocked",
                        has_waveform=bool(wf_artifact),
                        waveform_persisted=False,
                        dirty_data_gate=dirty,
                        alignment_log=log,
                    )
                    counts["validated" if dirty["passed"] else "blocked"] += 1
                else:
                    res = self.ingest_summary(payload, waveform=wf_artifact)
                    persisted_ok = False
                    sid_out = res.get("session_id") or res.get("existing_session_id")
                    if res.get("deduplicated"):
                        # V02 retry-after-fixing-link: if summary session already existed WITHOUT waveform
                        # and this import now provides a valid bound waveform, attach it non-destructively!
                        existing_wf = self.db.get_session_waveform(int(sid_out)) if sid_out else None
                        if wf_artifact is not None and existing_wf is None and sid_out:
                            ex_sess = next((s for s in self.db.get_sessions(sess["athlete_id"], with_waveforms=False) if s["id"] == int(sid_out)), None)
                            if ex_sess is not None:
                                merged_pay = dict(ex_sess["payload"])
                                merged_pay.setdefault("waveform_backfill_log", []).append({
                                    "attached_at": datetime.now().isoformat(timespec="seconds"),
                                    "file": (wf_artifact.get("vendor_waveform_provenance") or {}).get("file"),
                                    "file_sha256": (wf_artifact.get("vendor_waveform_provenance") or {}).get("file_sha256"),
                                })
                                self.db.attach_waveform_to_session(int(sid_out), ex_sess["tier"], merged_pay, wf_artifact)
                                persisted_ok = self.db.get_session_waveform(int(sid_out)) is not None
                                status = "waveform_attached"
                                counts["duplicates"] += 1
                            else:
                                status = "duplicate"
                                counts["duplicates"] += 1
                        elif wf_artifact is not None and existing_wf is not None:
                            old_sha = ((existing_wf.get("vendor_waveform_provenance") or {}).get("file_sha256"))
                            new_sha = ((wf_artifact.get("vendor_waveform_provenance") or {}).get("file_sha256"))
                            if old_sha and new_sha and old_sha != new_sha:
                                status = "revision_conflict"
                                counts["revision_conflicts"] += 1
                                sess_warnings.append({
                                    "code": "WAVEFORM_CONFLICT_ALREADY_ATTACHED",
                                    "message": "该场次已关联不同内容的波形文件，拒绝静默覆盖。",
                                })
                            else:
                                status = "duplicate"
                                persisted_ok = True
                                counts["duplicates"] += 1
                        else:
                            status = "duplicate"
                            counts["duplicates"] += 1
                    elif res.get("conflict"):
                        status = "revision_conflict"
                        counts["revision_conflicts"] += 1
                    elif res.get("accepted"):
                        status = "imported"
                        counts["imported"] += 1
                        if wf_artifact is not None and sid_out:
                            persisted_ok = self.db.get_session_waveform(int(sid_out)) is not None
                    else:
                        status = "blocked"
                        counts["blocked"] += 1

                    if persisted_ok and wf_artifact is not None:
                        counts["waveforms_persisted"] += 1
                        for wq in entry["waveform_qc"]:
                            if wq.get("qc_passed") and wq.get("binding_status") == "bound":
                                wq["persisted"] = True
                                if isinstance(wq.get("states"), dict):
                                    wq["states"]["persisted"] = True
                                wq["persisted_session_id"] = int(sid_out)
                    entry.update(
                        status=status,
                        session_id=sid_out,
                        channel="B" if persisted_ok else "A",
                        has_waveform=bool(persisted_ok),
                        waveform_persisted=bool(persisted_ok),
                        dirty_data_gate=res.get("dirty_data_gate"),
                        alignment_log=res.get("alignment_log", []),
                    )
            except (ValueError, TypeError, OverflowError) as exc:
                entry.update(status="error", error=str(exc))
                counts["errors"] += 1
            out_sessions.append(entry)
        return {
            "adapter": parsed["adapter"],
            "adapter_version": parsed["adapter_version"],
            "validation_status": parsed["validation_status"],
            "validation_status_label": parsed["validation_status_label"],
            "production_api_status": parsed["production_api_status"],
            "trial_selection_mode": parsed["trial_selection_mode"],
            "selected_trials": parsed["selected_trials"],
            "file_headers": parsed["file_headers"],
            "row_audit_log": parsed["row_audit_log"],
            "saved_to_db": bool(save_to_db),
            "counts": counts,
            "sessions": out_sessions,
            "quarantined_waveforms": parsed["quarantined_waveforms"],
            "duplicate_waveforms_skipped": parsed["duplicate_waveforms_skipped"],
            "row_records": len(parsed["records"]),
            "duplicate_rows_skipped": parsed["duplicate_rows_skipped"],
            "revisions": parsed["revisions"],
            "unknown_metrics": parsed["unknown_metrics"],
            "warnings": parsed["warnings"],
            "errors": parsed["errors"],
        }

    # ------------------------------------------------------------------
    # P2-13 / V03 / V07 / V13 optional local pilot evaluation
    # ------------------------------------------------------------------
    def enroll_pilot_session(self, body: dict[str, Any]) -> dict[str, Any]:
        rec = self.db.enroll_pilot_session(
            pilot_id=str(body.get("pilot_id") or ""),
            athlete_id=str(body.get("athlete_id") or ""),
            session_id=body.get("session_id"),
            arm=str(body.get("arm") or ""),
            pilot_round=int(body.get("pilot_round", 1)) if not isinstance(body.get("pilot_round", 1), bool) else body.get("pilot_round"),
            status=str(body.get("status") or "enrolled"),
        )
        return {"ok": True, "enrollment": rec}

    def record_pilot_review(self, body: dict[str, Any]) -> dict[str, Any]:
        aid = str(body.get("athlete_id") or "").strip()
        sid_int = self.db._validate_positive_session_id(body.get("session_id"))
        rule_version = ""
        for s in self.db.get_sessions(aid, with_waveforms=False) if aid else []:
            if s["id"] == sid_int:
                rule_version = s.get("rule_version") or ""
        rec = self.db.save_pilot_review_record(
            pilot_id=str(body.get("pilot_id") or ""),
            athlete_id=aid,
            session_id=sid_int,
            arm=str(body.get("arm") or ""),
            reviewer_role=str(body.get("reviewer_role") or ""),
            sample_frame=str(body.get("sample_frame") or ""),
            review_started_at=body.get("review_started_at"),
            review_ended_at=body.get("review_ended_at"),
            needs_review=body.get("needs_review"),
            conclusion_code=str(body.get("conclusion_code") or ""),
            reason_codes=body.get("reason_codes") if "reason_codes" in body else [],
            retest_performed=body.get("retest_performed", False),
            retest_linked_trial_index=body.get("retest_linked_trial_index"),
            rule_version=rule_version,
            reviewer_id=str(body.get("reviewer_id") or ""),
            idempotency_key=body.get("idempotency_key"),
            require_tz=bool(body.get("require_tz", False)),
        )
        return {"ok": True, "record": rec}

    def export_pilot_evaluation(self, pilot_id: str, *, salt: str | None = None) -> dict[str, Any]:
        pid = str(pilot_id or "").strip()
        if not pid:
            raise ValueError("请指定试点编号 pilot_id。")
        records = self.db.list_pilot_review_records(pid)
        enrollments = self.db.list_pilot_enrollments(pid)
        if self._request_scope:
            allowed = {a["id"] for a in self.db.list_athletes() if _in_scope(a, self._request_scope)}
            records = [r for r in records if r["athlete_id"] in allowed]
            enrollments = [e for e in enrollments if e["athlete_id"] in allowed]
        if not records and not enrollments:
            raise KeyError(f"试点 {pid} 尚无复核或入组记录。")

        enroll_by_sid = {int(e["session_id"]): e for e in enrollments}
        cohort_pairs: set[tuple[str, int]] = {(r["athlete_id"], int(r["session_id"])) for r in records}
        cohort_pairs.update((e["athlete_id"], int(e["session_id"])) for e in enrollments)

        sessions = []
        for aid, sid in sorted(cohort_pairs):
            ath = self.db.get_athlete(aid) or {}
            # V07: Always read frozen historical snapshot in pilot exports so later edits/backfills/thresholds
            # CANNOT retroactively alter pilot evaluation denominators, alerts, or outcomes!
            analysis = self.get_athlete_analysis(aid, session_id=sid, view_mode="snapshot")
            snap_meta = analysis.get("snapshot_meta") or {}
            snap_mode = "frozen_snapshot" if (snap_meta.get("has_snapshot") and not snap_meta.get("is_partial_legacy_snapshot")) else (
                "legacy_partial_snapshot" if snap_meta.get("is_partial_legacy_snapshot") else "legacy_recalculated_no_snapshot"
            )
            presc = analysis.get("prescription") or {}
            counts = presc.get("summary_counts") or {}
            cards = presc.get("diff_cards") or []
            row = next((s for s in self.db.get_sessions(aid, with_waveforms=False) if s["id"] == sid), {})
            enr = enroll_by_sid.get(sid)
            sessions.append({
                "athlete_id": aid,
                "athlete_name": ath.get("name") or "",
                "jersey": ath.get("jersey") or "",
                "team": ath.get("team") or "",
                "session_id": sid,
                "test_date": analysis.get("test_date") or row.get("test_date") or "",
                "rule_version": snap_meta.get("stored_rule_version") or row.get("rule_version") or "",
                "snapshot_mode": snap_mode,
                "enrolled_arm": enr["arm"] if enr else None,
                "pilot_round": enr["pilot_round"] if enr else None,
                "enrollment_status": enr["status"] if enr else "unregistered_review_only",
                "review_items": analysis.get("review_checklist") or [],
                "decision_counts": {
                    "pending": counts.get("pending", 0),
                    "accepted": counts.get("accepted", 0),
                    "rejected": counts.get("rejected", 0),
                    "modified": counts.get("modified", 0),
                    "actionable": counts.get("actionable_rules", 0),
                },
                "decision_reasons": [c.get("coach_reason") for c in cards
                                     if c.get("coach_decision") in ("rejected", "modified") and c.get("coach_reason")],
                "retests": [
                    {"item_key": it.get("item_key"), "linked_trial_index": (it.get("resolution") or {}).get("linked_trial_index")}
                    for it in (analysis.get("review_checklist") or [])
                    if (it.get("resolution") or {}).get("retested")
                ],
            })
        enrollment_meta = {
            "explicit_cohort_frozen": bool(enrollments),
            "enrolled_sessions": len(enrollments),
            "exported_sessions": len(sessions),
            "unreviewed_enrolled_sessions": sum(
                1 for e in enrollments if int(e["session_id"]) not in {int(r["session_id"]) for r in records}
            ),
            "attrition_counts": {
                "withdrawn": sum(1 for e in enrollments if e.get("status") == "withdrawn"),
                "lost_to_followup": sum(1 for e in enrollments if e.get("status") == "lost_to_followup"),
            },
        }
        return pilot_eval.build_pilot_export(
            sessions, records, pilot_id=pid, salt=salt, enrollment_meta=enrollment_meta
        )


def _in_scope(athlete, scope):
    org = str(athlete.get("source_org") or "").strip()
    return not scope or org == scope or org.endswith(f":{scope}")


VALID_SERVER_MODES = {"local_research", "public_demo", "production_readonly", "gateway"}


def is_loopback_host(host: str) -> bool:
    return str(host or "").strip().lower() in ("127.0.0.1", "localhost", "::1")


def validate_server_security_config(
    *,
    host: str,
    mode: str,
    origin: str = "",
    access_token: str = "",
) -> dict[str, Any]:
    """
    Validates startup host, mode, CORS origin, and authentication boundary (P1-10).
    Refuses exposing research or real-team data archives on non-loopback interfaces
    without both an explicit non-wildcard Origin and a strong access token.
    """
    m = str(mode or "").strip().lower()
    if m not in VALID_SERVER_MODES:
        raise ValueError(f"未知运行模式 {mode!r}，可选: {', '.join(sorted(VALID_SERVER_MODES))}。")
    loopback = is_loopback_host(host)
    orig = str(origin or "").strip()
    tok = str(access_token or "").strip()

    if m in ("local_research", "production_readonly") and not loopback:
        if not orig or orig == "*" or len(tok) < 16:
            raise RuntimeError(
                f"安全启动拦截：模式 {m} 监听非本机回环地址 ({host}) 时，禁止使用空白或通配符 FP_ORIGIN=*，"
                "且必须配置不少于 16 位的 FP_ACCESS_TOKEN 访问凭据。若仅提供对外公开计算演示，请使用 FP_MODE=public_demo。"
            )
    return {
        "host": host,
        "loopback": loopback,
        "mode": m,
        "origin_policy": "wildcard" if orig == "*" else ("explicit" if orig else "same_host_only"),
        "token_required": bool(tok),
    }


def make_handler(
    service: WorkbenchService | None,
    *,
    gateway=None,
    mode: str | None = None,
    access_token: str | None = None,
    role_tokens: dict[str, dict[str, Any]] | None = None,
):
    gateway = gateway or Gateway()
    if mode is not None:
        eff_mode = str(mode).strip().lower()
        if eff_mode not in VALID_SERVER_MODES:
            raise ValueError(f"未知服务模式: {mode}")
    else:
        eff_mode = "gateway" if service is None else "local_research"

    commercial = eff_mode in ("gateway", "public_demo") or service is None
    readonly_mode = eff_mode == "production_readonly"
    required_token = str(access_token if access_token is not None else os.getenv("FP_ACCESS_TOKEN", "")).strip()
    eff_role_tokens: dict[str, dict[str, Any]] = {}
    if isinstance(role_tokens, dict):
        eff_role_tokens = {str(k).strip(): dict(v) for k, v in role_tokens.items() if str(k).strip() and isinstance(v, dict)}
    elif os.getenv("FP_ROLE_TOKENS_JSON"):
        try:
            parsed_rt = json.loads(os.getenv("FP_ROLE_TOKENS_JSON", "{}"))
            if isinstance(parsed_rt, dict):
                eff_role_tokens = {str(k).strip(): dict(v) for k, v in parsed_rt.items() if str(k).strip() and isinstance(v, dict)}
        except json.JSONDecodeError:
            eff_role_tokens = {}

    class WorkbenchHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _audit(self, action: str, resource_type: str, status_code: int) -> None:
            if service is None or commercial:
                return
            principal = getattr(self, "_principal", None) or {}
            try:
                service.db.log_security_event(
                    actor_role=str(principal.get("role") or ("readonly" if readonly_mode else "local_operator")),
                    tenant_scope=str(principal.get("tenant_scope") or ""),
                    action=action,
                    resource_type=resource_type,
                    status_code=status_code,
                )
            except Exception:
                pass

        def _check_access_token(self) -> None:
            self._principal = {"role": "readonly" if readonly_mode else "local_admin", "tenant_scope": ""}
            if not required_token and not eff_role_tokens:
                return
            auth_hdr = str(self.headers.get("Authorization") or "").strip()
            x_tok = str(self.headers.get("X-FP-Access-Token") or "").strip()
            presented = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else x_tok
            if presented and presented in eff_role_tokens:
                meta = eff_role_tokens[presented]
                role = str(meta.get("role") or "readonly").strip().lower()
                if role not in ("admin", "coach", "readonly"):
                    role = "readonly"
                self._principal = {"role": role, "tenant_scope": str(meta.get("tenant_scope") or "").strip()}
                return
            if required_token and presented == required_token:
                self._principal = {"role": "readonly" if readonly_mode else "admin", "tenant_scope": ""}
                return
            self._audit("auth_denied", "http_request", 401)
            raise GateError(401, "Unauthorized", "缺少有效的服务端访问凭据。")

        def _check_tenant_scope_for_athlete(self, athlete_id: str) -> None:
            if service is None or commercial:
                return
            t_scope = str((getattr(self, "_principal", None) or {}).get("tenant_scope") or "").strip()
            if not t_scope:
                return
            ath = service.db.get_athlete(athlete_id)
            if ath is not None:
                if not _in_scope(ath, t_scope):
                    self._audit("tenant_scope_denied", "athlete", 403)
                    raise GateError(403, "Forbidden", "当前凭据无权访问其他租户档案。")

        def _require_writable_archive(self) -> None:
            if commercial or service is None:
                raise GateError(404, "Not Found", "当前公开演示/网关模式未开放团队数据库接口。")
            role = str((getattr(self, "_principal", None) or {}).get("role") or "")
            if readonly_mode or role == "readonly":
                self._audit("write_denied_readonly", "archive", 403)
                raise GateError(403, "Forbidden", "当前为只读模式或只读角色，禁止写入、删除或修改数据库记录。")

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
            limit = group_csv.MAX_BYTES if not commercial and urlparse(self.path).path in ("/api/v1/ingest/group", "/api/v1/ingest/reviewed") else 32*1024*1024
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
                        "mode": "gateway" if eff_mode == "gateway" else ("public_demo" if eff_mode == "public_demo" else ("production_readonly" if readonly_mode else "research")),
                        "runtime_mode": eff_mode,
                        "readonly": readonly_mode or commercial,
                        "standards_version": standards.VERSION,
                        "rule_registry_version": rule_registry.RULE_REGISTRY_VERSION,
                        "has_progress_report": True,
                    })

                self._check_access_token()
                if gateway.get(self, path, commercial):
                    return
                if path == "/api/v1/meta":
                    return self._send_json({
                        "runtime_mode": eff_mode,
                        "readonly": readonly_mode or commercial or self._principal["role"] == "readonly",
                        "app_version": APP_VERSION,
                        "norm_libraries": [
                            {"key": k, "label": v["label"], "code": v["code"]}
                            for k, v in NORM_LIBRARIES.items()
                        ],
                        "standards_version": standards.VERSION,
                        "rule_registry_version": rule_registry.RULE_REGISTRY_VERSION,
                        "rules": rule_registry.list_rules(),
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
                                {"method": "POST", "path": "/api/v1/ingest/reviewed", "desc": "批量预检与确认，文件或校验结果变化时整批回滚"},
                                {"method": "POST", "path": "/api/v1/ingest/csv", "desc": "通道 A 批量 CSV 导入（逐行清洗、口径换算、脏数据拦截报告）"},
                                {"method": "POST", "path": "/api/v1/ingest/reviewed", "desc": "预检 CSV 或组测 ZIP，持相同内容和预检回执确认写入"},
                                {"method": "POST", "path": "/api/v1/ingest/waveform", "desc": "通道 B 双板 1000Hz Fz(t) 原始波形切分、冲量积分与 RB-YMFDXA/MBDI 多重分形协同解算"},
                                {"method": "POST", "path": "/api/v1/prescription/decision", "desc": "记录教练对单条 Diff 覆写的采纳/驳回偏好用于规则调优"},
                                {"method": "POST", "path": "/api/v1/ingest/vendor_export", "desc": "单模板第三方长表导出适配（仅本地合成样本验证，未接入生产 API）"},
                                {"method": "POST", "path": "/api/v1/pilot/review", "desc": "记录试点独立复核（教练 A/B、裁决人、复核起止时间）"},
                                {"method": "POST", "path": "/api/v1/pilot/export", "desc": "本地去标识化试点评估导出（不上传、不含姓名与波形）"},
                                {"method": "GET", "path": "/api/v1/athletes/<id>/progress", "desc": "多场次纵向变化追踪：返回同协议折线序列、个人最佳 PB 与教练进步/退步报表"},
                                {"method": "GET", "path": "/api/v1/export/latex?athlete_id=ATH_A", "desc": "导出 XeLaTeX 双语临床诊断评估源码 (.tex)"},
                            ],
                        },
                    })

                if path == "/api/v1/squad":
                    return self._send_json(service.get_squad_overview(tenant_scope=self._principal["tenant_scope"]))

                if path.startswith("/api/v1/athletes/") and path.endswith("/analysis"):
                    parts = path.strip("/").split("/")
                    athlete_id = unquote(parts[3])
                    self._check_tenant_scope_for_athlete(athlete_id)
                    norm_ov = qs.get("norm", [None])[0]
                    sid_ov = qs.get("session_id", [None])[0]
                    vmode = qs.get("view_mode", ["recalculate"])[0]
                    self._audit("read_analysis", "athlete_session", 200)
                    return self._send_json(service.get_athlete_analysis(athlete_id, norm_override=norm_ov, session_id=sid_ov, view_mode=vmode))

                if path.startswith("/api/v1/athletes/") and path.endswith("/progress"):
                    parts = path.strip("/").split("/")
                    athlete_id = unquote(parts[3])
                    self._check_tenant_scope_for_athlete(athlete_id)
                    sid_ov = qs.get("session_id", [None])[0]
                    return self._send_json(service.get_athlete_progress(athlete_id, session_id=sid_ov))

                if path == "/api/v1/training/completed_load":
                    aid = qs.get("athlete_id", [""])[0] or None
                    if aid:
                        self._check_tenant_scope_for_athlete(aid)
                    return self._send_json({"items": service.db.list_completed_training_loads(
                        athlete_id=aid, tenant_scope=self._principal["tenant_scope"])})

                if path == "/api/v1/audit/security":
                    role = str((getattr(self, "_principal", None) or {}).get("role") or "")
                    if eff_role_tokens and (role not in ("admin", "local_admin") or self._principal["tenant_scope"]):
                        self._audit("audit_log_denied", "security_audit", 403)
                        raise GateError(403, "Forbidden", "仅管理员凭据可查看安全审计日志。")
                    return self._send_json({"items": service.db.list_security_audit_log(100)})

                if path == "/api/v1/audit/overrides":
                    return self._send_json({"items": service.db.list_override_audit(40, tenant_scope=self._principal["tenant_scope"])})

                if path == "/api/v1/export/latex":
                    aid = qs.get("athlete_id", [""])[0]
                    if not aid:
                        raise ValueError("导出前请指定运动员编号。")
                    self._check_tenant_scope_for_athlete(aid)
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
                    self._check_tenant_scope_for_athlete(aid)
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
                    sq_doc = generate_squad_leaderboard_html(service.get_squad_overview(tenant_scope=self._principal["tenant_scope"]), tier=qs.get("tier", ["regular"])[0])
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
                self._check_access_token()
                body = self._read_json_body()
                scope = self._principal["tenant_scope"]
                svc = service
                if scope and service is not None and not commercial:
                    # Never put a request principal on the shared service.
                    svc = copy.copy(service)
                    svc._request_scope = scope
                    if path in ("/api/v1/athletes", "/api/v1/diagnose"):
                        aid = body.get("id", body.get("athlete_id")) if path == "/api/v1/athletes" else body.get("athlete_id")
                        body["source_org"] = svc._authorized_org(aid, body.get("source_org"))
                    elif not path.startswith("/api/v1/ingest/"):
                        self._check_tenant_scope_for_athlete(str(body.get("athlete_id") or "").strip())
                eff_svc_for_gateway = None if commercial else svc
                if gateway.post(self, path, body, eff_svc_for_gateway):
                    return

                if path == "/api/v1/athletes":
                    self._require_writable_archive()
                    ath = svc.db.upsert_athlete(body)
                    return self._send_json({"athlete": ath})

                if path == "/api/v1/ingest/summary":
                    self._require_writable_archive()
                    dedup_s = str(body.get("deduplicate", "")).lower() in ("true", "1", "yes")
                    strict = body.pop("require_measurement", False) is True
                    res = svc.ingest_summary(body, deduplicate=dedup_s, require_measurement=strict)
                    status_code = 200 if res["accepted"] else (409 if res.get("conflict") else 422)
                    return self._send_json(res, status=status_code)

                if path == "/api/v1/ingest/reviewed":
                    self._require_writable_archive()
                    return self._send_json(svc.reviewed_import(body, tenant_scope=self._principal["tenant_scope"]))

                if path == "/api/v1/ingest/group":
                    save_db = str(body.get("save_to_db", True)).lower() not in ("false", "0", "no")
                    if save_db:
                        self._require_writable_archive()
                    elif commercial or service is None:
                        raise GateError(404, "Not Found", "未开放此接口。")
                    files = group_csv.from_archive(body["archive"]) if "archive" in body else body.get("files")
                    dedup = str(body.get("deduplicate", True)).lower() not in ("false", "0", "no")
                    result = svc.ingest_group(files, dedup, save_db)
                    result.pop("athlete_reports", None)
                    return self._send_json(result)

                if path == "/api/v1/ingest/csv":
                    self._require_writable_archive()
                    csv_text = body.get("csv_text", "")
                    dedup = str(body.get("deduplicate", "")).lower() in ("true", "1", "yes")
                    fn = body.get("filename")
                    bw_ov = float(body["bw_kg"]) if body.get("bw_kg") not in (None, "") else None
                    return self._send_json(svc.ingest_csv_batch(csv_text, deduplicate=dedup, filename=fn, bw_kg_override=bw_ov))

                if path == "/api/v1/ingest/partner_csv":
                    save_db = str(body.get("save_to_db", "true")).lower() not in ("false", "0", "no")
                    if save_db:
                        self._require_writable_archive()
                    elif commercial or service is None:
                        raise GateError(404, "Not Found", "未开放此接口。")
                    csv_text = body.get("csv_text", "")
                    dedup = str(body.get("deduplicate", "")).lower() in ("true", "1", "yes")
                    is_pref = str(body.get("is_prefiltered", "true")).lower() not in ("false", "0", "no")
                    light_sm = str(body.get("allow_light_smooth", "false")).lower() in ("true", "1", "yes")
                    bw_raw = body.get("bw_kg_override", body.get("bw_kg"))
                    bw_ov = float(bw_raw) if bw_raw not in (None, "") else None
                    ov = {
                        k: body[k]
                        for k in ("athlete_id", "athlete_name", "test_type", "trial_index", "leg", "test_date", "sport_position", "team", "sex", "drop_cm", "external_session_id", "batch_id", "source_org")
                        if body.get(k) not in (None, "")
                    }
                    return self._send_json(
                        svc.ingest_partner_csv(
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
                    self._require_writable_archive()
                    aid = str(body.get("athlete_id") or "").strip()
                    sid = body.get("session_id")
                    if not aid or sid in (None, "") or isinstance(sid, bool):
                        raise ValueError("请指定要删除的运动员编号和正整数场次编号。")
                    sid_int = int(sid)
                    if sid_int <= 0 or str(sid).strip() != str(sid_int):
                        raise ValueError("场次编号必须为正整数。")
                    ok = svc.db.delete_session(aid, sid_int)
                    if not ok:
                        return self._send_json({"error": "未找到该场次记录。"}, status=404)
                    rem = len(svc.db.get_sessions(aid, with_waveforms=False))
                    return self._send_json({"deleted": True, "athlete_id": aid, "session_id": sid_int, "remaining_sessions": rem})

                if path == "/api/v1/ingest/waveform":
                    wants_save = str(body.get("save_to_session", "")).lower() in ("true", "1", "yes") and not body.get("demo_mode")
                    if wants_save:
                        self._require_writable_archive()
                    elif commercial or service is None:
                        raise GateError(404, "Not Found", "未开放此接口。")
                    return self._send_json(svc.ingest_waveform(body))

                if path == "/api/v1/prescription/decision":
                    self._require_writable_archive()
                    self._audit("write_decision", "prescription", 200)
                    return self._send_json(svc.record_prescription_decision(body))

                if path == "/api/v1/prescription/revoke":
                    self._require_writable_archive()
                    self._audit("revoke_decision", "prescription", 200)
                    return self._send_json(svc.revoke_prescription_decision(body))

                if path == "/api/v1/training/completed_load":
                    self._require_writable_archive()
                    self._audit("write_completed_load", "training_load", 200)
                    return self._send_json(svc.record_completed_training_load(body))

                if path == "/api/v1/prescription/sync":
                    self._require_writable_archive()
                    return self._send_json(svc.sync_prescription_plan(body))

                if path == "/api/v1/review/resolve":
                    self._require_writable_archive()
                    return self._send_json(svc.resolve_review_item(body))

                if path == "/api/v1/ingest/vendor_export":
                    save_db = str(body.get("save_to_db", True)).lower() not in ("false", "0", "no")
                    if save_db:
                        self._require_writable_archive()
                    elif commercial or service is None:
                        raise GateError(404, "Not Found", "未开放此接口。")
                    amap = body.get("athlete_id_map")
                    sel_tr = body.get("selected_trials")
                    return self._send_json(svc.ingest_vendor_export(
                        body.get("files"),
                        save_to_db=save_db,
                        default_tz=str(body.get("default_tz") or "") or None,
                        athlete_id_map=amap if isinstance(amap, dict) else None,
                        strict_waveform_binding=bool(body.get("strict_waveform_binding", False)),
                        trial_selection_mode=str(body.get("trial_selection_mode") or "explicit_selection"),
                        selected_trials=sel_tr if isinstance(sel_tr, dict) else None,
                    ))

                if path == "/api/v1/pilot/enroll":
                    self._require_writable_archive()
                    return self._send_json(svc.enroll_pilot_session(body))

                if path == "/api/v1/pilot/review":
                    self._require_writable_archive()
                    return self._send_json(svc.record_pilot_review(body))

                if path == "/api/v1/pilot/export":
                    # Read-only local export: allowed in production_readonly, never in public demo/gateway.
                    if commercial or service is None:
                        raise GateError(404, "Not Found", "当前公开演示/网关模式未开放团队数据库接口。")
                    salt = body.get("salt")
                    return self._send_json(svc.export_pilot_evaluation(
                        str(body.get("pilot_id") or ""), salt=str(salt) if salt not in (None, "") else None,
                    ))

                return self._send_json({"error": f"Unknown endpoint: {path}"}, status=404)

            except GateError as exc:
                return self._send_json(exc.payload, exc.status)
            except KeyError as exc:
                return self._send_json({"error": str(exc)}, status=404)
            except (ValueError, TypeError, OverflowError) as exc:
                return self._send_json({"error": str(exc) if isinstance(exc,ValueError) else "请核对输入格式和单位。"}, status=422)
            except Exception as exc:
                traceback.print_exc()
                return self._send_json({"error": str(exc)}, status=500)

    return WorkbenchHandler


class _StrictThreadingHTTPServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR permits duplicate port binding and silently routes traffic to a stale process.
    allow_reuse_address = sys.platform != "win32"


def run_server(
    host: str = "127.0.0.1",
    port: int = 18765,
    db_path: Path = DB_PATH,
    *,
    research: bool = False,
    mode: str | None = None,
    demo_db: bool = False,
) -> None:
    env_mode = os.getenv("FP_MODE", "").strip().lower()
    if mode:
        eff_mode = mode.strip().lower()
    elif research:
        eff_mode = "local_research"
    elif env_mode:
        eff_mode = env_mode
    else:
        eff_mode = "gateway"

    origin_cfg = os.getenv("FP_ORIGIN", "")
    token_cfg = os.getenv("FP_ACCESS_TOKEN", "")
    validate_server_security_config(
        host=host,
        mode=eff_mode,
        origin=origin_cfg,
        access_token=token_cfg,
    )

    if eff_mode in ("local_research", "production_readonly"):
        eff_db_path = (DATA_DIR / "demo_workbench.db") if (demo_db and db_path == DB_PATH) else db_path
        service: WorkbenchService | None = WorkbenchService(db_path=eff_db_path, seed_demo=demo_db)
    else:
        service = None
    gate = Gateway()
    httpd = _StrictThreadingHTTPServer(
        (host, port),
        make_handler(service, gateway=gate, mode=eff_mode, access_token=token_cfg),
    )
    print(f"[ForcePlate Workbench] Running ({eff_mode}) at http://{host}:{port}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    p = next((int(arg) for arg in sys.argv[1:] if arg.isdigit()), int(os.getenv("FP_PORT", "18765")))
    run_server(
        host=os.getenv("FP_HOST", "127.0.0.1"),
        port=p,
        research="--research" in sys.argv or os.getenv("FP_RESEARCH") == "1",
        demo_db="--demo" in sys.argv or os.getenv("FP_DEMO_DB") == "1",
    )

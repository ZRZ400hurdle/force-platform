"""
Synthetic Squad Performance & Recovery Benchmark Harness (V17).

Generates a clearly marked SYNTHETIC squad (default: 30 athletes x 2 rounds x 3 reps,
with full 1000 Hz dual-plate waveforms attached on a configurable subset) in a temporary
SQLite database and measures:
  1. Batch vendor-export + waveform ingestion latency
  2. Squad overview latency (cold & warm)
  3. Session-switch analysis latency (snapshot & recalculate p50/p95/max)
  4. Offline HTML & printable report generation latency + byte size
  5. Backup & offline restore roundtrip recovery latency
  6. Peak Python heap memory via tracemalloc

Outputs deterministic JSON (and optional Markdown summary) tagged as SYNTHETIC ONLY.
"""

from __future__ import annotations

import json
import os
import platform
import statistics
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.backend import APP_VERSION, report_exporter, waveform_engine
from app.backend.server import WorkbenchService


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return round(s[idx], 3)


def _build_synthetic_waveform_csv(test_id: str, tenant_id: str, profile_id: str, trial_id: str, bw_kg: float, seed: int) -> dict[str, str]:
    wf = waveform_engine.generate_synthetic_cmj_waveform(
        bw_kg=bw_kg,
        cmj_h_cm=38.0 + (seed % 11),
        cmj_pf_bw=2.45 + (seed % 5) * 0.08,
        cmj_ttt_ms=720.0 + (seed % 6) * 20.0,
        seed=seed,
    )
    fs = float(wf.get("fs", 1000.0))
    fz_l = wf["fz_l"]
    fz_r = wf["fz_r"]
    lines = [
        f"# fp_waveform_v1, source_system=vald_forcedecks, tenant_id={tenant_id}, profile_id={profile_id}, "
        f"test_id={test_id}, trial_id={trial_id}, sample_rate_hz={int(round(fs))}, channels=time_s|fz_l_n|fz_r_n",
        "time_s,fz_l_n,fz_r_n",
    ]
    for idx, (fl, fr) in enumerate(zip(fz_l, fz_r)):
        lines.append(f"{idx / fs:.4f},{fl:.2f},{fr:.2f}")
    return {"name": f"wf_{profile_id}_{test_id}_{trial_id}.csv", "text": "\n".join(lines) + "\n"}


def run_benchmark(
    *,
    n_athletes: int = 30,
    n_rounds: int = 2,
    n_reps: int = 3,
    waveform_athletes: int = 6,
) -> dict[str, Any]:
    """Runs an isolated synthetic squad benchmark in a temporary SQLite directory."""
    tracemalloc.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "benchmark_synthetic.db"
            svc = WorkbenchService(db_path=db_path, seed_demo=False)

            header = (
                "source_system,tenant_id,profile_id,profile_name,sex,session_id,test_id,trial_id,"
                "repetition,test_type,recorded_utc,recorded_tz,metric_id,value,unit\n"
            )
            csv_rows = [header]
            wf_files: list[dict[str, str]] = []
            selected_trials: dict[str, str] = {}
            tenant_id = "SYN_BENCH_TENANT"

            for r_idx in range(1, n_rounds + 1):
                day_str = f"2026-11-{10 + (r_idx - 1) * 14:02d}T02:00:00Z"
                for a_idx in range(1, n_athletes + 1):
                    pid = f"SYN_P{a_idx:03d}"
                    pname = f"合成压测{a_idx:03d}"
                    sex = "male" if a_idx % 2 == 1 else "female"
                    bw = 74.0 + (a_idx % 9) * 1.5
                    sid = f"S_R{r_idx}_{a_idx:03d}"
                    tid = f"T_R{r_idx}_{a_idx:03d}"
                    csv_rows.append(
                        f"vald_forcedecks,{tenant_id},{pid},{pname},{sex},{sid},{tid},, ,CMJ,{day_str},Asia/Shanghai,BODY_WEIGHT,{bw:.1f},kg\n"
                    )
                    best_tr = f"TR-{n_reps}"
                    selected_trials[tid] = best_tr
                    for rep in range(1, n_reps + 1):
                        tr_id = f"TR-{rep}"
                        jh = 36.0 + (a_idx % 10) + r_idx * 0.8 + rep * 0.4
                        ct = 760.0 - rep * 12.0 + (a_idx % 5) * 10.0
                        csv_rows.append(
                            f"vald_forcedecks,{tenant_id},{pid},{pname},{sex},{sid},{tid},{tr_id},{rep},CMJ,{day_str},Asia/Shanghai,JUMP_HEIGHT_IMP_MOM,{jh:.2f},cm\n"
                        )
                        csv_rows.append(
                            f"vald_forcedecks,{tenant_id},{pid},{pname},{sex},{sid},{tid},{tr_id},{rep},CMJ,{day_str},Asia/Shanghai,CONTRACTION_TIME,{ct:.1f},ms\n"
                        )
                    if a_idx <= waveform_athletes:
                        wf_files.append(_build_synthetic_waveform_csv(tid, tenant_id, pid, best_tr, bw, seed=r_idx * 100 + a_idx))

            files = [{"name": "synthetic_squad_export.csv", "text": "".join(csv_rows)}, *wf_files]

            # 1. Batch import latency
            t0 = time.perf_counter()
            imp = svc.ingest_vendor_export(
                files,
                save_to_db=True,
                trial_selection_mode="selected_rep",
                selected_trials=selected_trials,
            )
            import_ms = (time.perf_counter() - t0) * 1000.0

            # 2. Squad overview latency (cold & warm)
            t1 = time.perf_counter()
            sq_cold = svc.get_squad_overview()
            squad_cold_ms = (time.perf_counter() - t1) * 1000.0

            t2 = time.perf_counter()
            _ = svc.get_squad_overview()
            squad_warm_ms = (time.perf_counter() - t2) * 1000.0

            # 3. Session-switch analysis latency (snapshot & recalculate across athletes/rounds)
            snap_latencies: list[float] = []
            recalc_latencies: list[float] = []
            sample_aids = [r["athlete"]["id"] for r in sq_cold["roster"][: min(10, len(sq_cold["roster"]))]]
            for aid in sample_aids:
                sess_list = svc.db.get_sessions(aid, with_waveforms=False)
                for srow in sess_list:
                    ts = time.perf_counter()
                    _ = svc.get_athlete_analysis(aid, session_id=srow["id"], view_mode="snapshot")
                    snap_latencies.append((time.perf_counter() - ts) * 1000.0)
                    tr = time.perf_counter()
                    _ = svc.get_athlete_analysis(aid, session_id=srow["id"], view_mode="recalculate")
                    recalc_latencies.append((time.perf_counter() - tr) * 1000.0)

            # 4. Report & squad HTML export latency + size
            t3 = time.perf_counter()
            first_aid = sample_aids[0]
            first_ana = svc.get_athlete_analysis(first_aid, view_mode="snapshot")
            ind_html = report_exporter.generate_printable_html_report(
                first_ana["athlete"], first_ana["diagnosis"], first_ana["prescription"],
                brief=first_ana["coach_brief"], waveform=first_ana["waveforms"]["current"],
            )
            squad_html = report_exporter.generate_squad_leaderboard_html(sq_cold)
            export_ms = (time.perf_counter() - t3) * 1000.0

            # 5. Backup & restore recovery latency
            t4 = time.perf_counter()
            bak_path = svc.db.create_consistent_backup(tag="bench")
            restore_path = Path(tmp) / "restored_bench.db"
            rt = svc.db.verify_backup_and_restore_roundtrip(bak_path, restore_path)
            recovery_ms = (time.perf_counter() - t4) * 1000.0

            _, peak_bytes = tracemalloc.get_traced_memory()
            db_bytes = db_path.stat().st_size

            return {
                "data_label": "SYNTHETIC_BENCHMARK_ONLY",
                "app_version": APP_VERSION,
                "environment": {
                    "os": platform.platform(),
                    "python": platform.python_version(),
                    "cpu_count": os.cpu_count(),
                    "sample_rate_hz": 1000,
                },
                "workload": {
                    "athletes": n_athletes,
                    "rounds": n_rounds,
                    "reps_per_session": n_reps,
                    "sessions_imported": imp["counts"]["imported"],
                    "waveforms_persisted": imp["counts"]["waveforms_persisted"],
                    "row_records": imp["row_records"],
                },
                "timings_ms": {
                    "batch_import_total": round(import_ms, 2),
                    "batch_import_per_session": round(import_ms / max(1, imp["counts"]["imported"]), 2),
                    "squad_overview_cold": round(squad_cold_ms, 2),
                    "squad_overview_warm": round(squad_warm_ms, 2),
                    "session_switch_snapshot_p50": _percentile(snap_latencies, 0.50),
                    "session_switch_snapshot_p95": _percentile(snap_latencies, 0.95),
                    "session_switch_recalc_p50": _percentile(recalc_latencies, 0.50),
                    "session_switch_recalc_p95": _percentile(recalc_latencies, 0.95),
                    "html_reports_export": round(export_ms, 2),
                    "backup_and_restore_roundtrip": round(recovery_ms, 2),
                },
                "sizes_kb": {
                    "sqlite_db_kb": round(db_bytes / 1024.0, 2),
                    "individual_report_html_kb": round(len(ind_html.encode("utf-8")) / 1024.0, 2),
                    "squad_leaderboard_html_kb": round(len(squad_html.encode("utf-8")) / 1024.0, 2),
                    "peak_python_heap_mib": round(peak_bytes / (1024.0 * 1024.0), 2),
                },
                "recovery_verified": bool(rt["ok"]),
            }
    finally:
        tracemalloc.stop()


if __name__ == "__main__":
    res = run_benchmark()
    print(json.dumps(res, ensure_ascii=False, indent=2))

"""
SQLite Persistence Layer for Force Plate Biomechanics Workbench.
Stores:
  - athletes (metadata, sport/position norm library, jersey/team)
  - test_sessions (normalized Channel A + optional Channel B waveform summary JSON, multi-session longitudinal history)
  - override_feedback (coach accept/reject audit trail for deterministic rule calibration)
  - plan_sync_log (Head Coach one-click plan sync ledger)

Seeds 6 rich, biomechanically faithful athletes on first run:
  - ATH_A: Reference Profile A (绝对力冗余 + 250ms点火慢 + 叉腰单腿塌陷 + TTS高危) — 3 longitudinal sessions!
  - ATH_B: Reference Profile B (空身弹簧 + IMTP<4.5BW + 十连跳速衰) — 3 sessions!
  - ATH_C: Reference Profile C (高刚度脆性弹簧：能弹不能刹高危型) — 3 sessions!
  - ATH_D: Reference Profile D (六边形全能达标精英型) — 3 sessions!
  - ATH_E: Hidden Mahalanobis Compensation Showcase (四项单项全在边缘未破红线，但马氏距离 D_M²>13.28 精准截获隐性代偿！)
  - ATH_F: L2 Field Fallback Showcase (缺失 IMTP 与十连跳，演示深蹲代理与 5 维 24 亚型无缝降级 + L3 赛季疲劳监控示例)
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from .standards import normalize_sex


class WorkbenchDB:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        self._seed_if_empty()
        self._seed_xiong_if_missing()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 15000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS athletes (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    jersey TEXT DEFAULT '',
                    team TEXT DEFAULT '西南大学附中篮球队',
                    sport_position TEXT NOT NULL DEFAULT 'basketball_guard',
                    sex TEXT NOT NULL DEFAULT 'male',
                    profile_tag TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS test_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete_id TEXT NOT NULL,
                    test_date TEXT NOT NULL,
                    channel TEXT NOT NULL DEFAULT 'A',
                    tier TEXT NOT NULL DEFAULT 'L1',
                    payload_json TEXT NOT NULL,
                    waveform_json TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS override_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete_id TEXT NOT NULL,
                    session_id INTEGER,
                    rule_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS plan_sync_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete_id TEXT NOT NULL,
                    session_id INTEGER,
                    synced_by TEXT DEFAULT '主教练作战屏',
                    summary_json TEXT NOT NULL,
                    synced_at TEXT NOT NULL
                );
                """
            )
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(athletes)").fetchall()}
            if "sex" not in cols:
                conn.execute("ALTER TABLE athletes ADD COLUMN sex TEXT NOT NULL DEFAULT 'male'")

    def _seed_if_empty(self) -> None:
        with self._conn() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM athletes").fetchone()[0]
            if cnt > 0:
                return

            now = datetime.now().isoformat(timespec="seconds")
            seed_athletes = [
                ("ATH_A", "陈锐 · 档案A", "#07", "西南大学附中一队", "basketball_forward",
                 "绝对力冗余 + 250ms点火慢 + 叉腰单腿塌陷 (78kg)", "力量房表现极强，但近两周出现右踝落地偏载与爆发转化滞后"),
                ("ATH_B", "林泽 · 档案B", "#03", "西南大学附中一队", "basketball_guard",
                 "空身弹簧 + IMTP<4.5BW + 十连跳速衰 (73kg)", "弹跳轻盈，对抗易吃亏，第四节末段连续起跳刚度衰减显著"),
                ("ATH_C", "周宇航 · 档案C", "#11", "西南大学附中一队", "basketball_forward",
                 "高刚度脆性弹簧：能弹不能刹高危型 (82kg)", "双腿跌落跳全队前列，但30cm落地制动震荡超标，需重点防ACL风险"),
                ("ATH_D", "张子轩 · 档案D", "#23", "西南大学附中一队", "basketball_guard",
                 "六边形全能达标精英型 (80kg)", "核心主力后卫，力-速-刚度-刹停全走廊达标，赛前重点管控减量窗口"),
                ("ATH_E", "王浩然 · 隐性代偿", "#15", "西南大学附中一队", "basketball_center",
                 "单项未破红线但马氏距离 D_M² 触发隐性代偿 (91kg)", "左膝旧伤恢复后双腿总推进看似对称，但四维联合分布偏离健康椭球"),
                ("ATH_F", "刘明轩 · L2降级", "#09", "外场梯队(无IMTP)", "football",
                 "L2 场地常规级降级示例（缺 IMTP/十连跳） (74kg)", "外场测试仅配备跳垫+杠铃深蹲，系统自动以深蹲相对力量代理并映射24亚型"),
            ]
            for row in seed_athletes:
                conn.execute(
                    "INSERT INTO athletes (id, name, jersey, team, sport_position, profile_tag, notes, created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (*row, now),
                )

            # Seed 3 longitudinal sessions per athlete (T-4wk, T-2wk, Current) so trajectory arrows,
            # Bayesian 4-week rolling prior, PB waveform comparison, and Banister ODE are genuinely populated!
            sessions_seed: list[tuple[str, str, str, str, dict[str, Any]]] = [
                # --- ATH_A (Matches exact Reference Profile A values on latest session!) ---
                ("ATH_A", "2026-11-15", "A", "L1", {
                    "bw_kg": 77.8, "sq_1rm": 154, "dl_1rm": 184, "pc_1rm": 88,
                    "imtp_pf_bw": 5.00, "imtp_250_pct": 66, "imtp_rfd": 8900,
                    "cmj_pf_bw": 2.74, "cmj_h_cm": 45.2, "cmj_ttt_ms": 845, "cmj_asym_con": 4.2, "cmj_asym_ecc": 12.8,
                    "sj_h_cm": 40.5, "dj30_rsi_ft": 2.10, "dj30_ct_ms": 192, "dj45_rsi_ft": 1.78, "dj45_ct_ms": 238,
                    "sldj_l_h_cm": 23.5, "sldj_l_ct_ms": 225, "sldj_r_h_cm": 20.1, "sldj_r_ct_ms": 258,
                    "sdi_10_pct": 15.2, "tts_30_ms": 1460, "land_pf_bw": 4.25, "tts_asym": 13.5,
                    "session_rpe": 7.5, "vbt_velocity_loss_pct": 13.0,
                }),
                ("ATH_A", "2026-11-29", "A", "L1", {
                    "bw_kg": 78.0, "sq_1rm": 158, "dl_1rm": 188, "pc_1rm": 90,
                    "imtp_pf_bw": 5.12, "imtp_250_pct": 67, "imtp_rfd": 9050,
                    "cmj_pf_bw": 2.78, "cmj_h_cm": 45.8, "cmj_ttt_ms": 835, "cmj_asym_con": 4.8, "cmj_asym_ecc": 14.2,
                    "sj_h_cm": 40.8, "dj30_rsi_ft": 2.13, "dj30_ct_ms": 189, "dj45_rsi_ft": 1.80, "dj45_ct_ms": 236,
                    "sldj_l_h_cm": 24.0, "sldj_l_ct_ms": 222, "sldj_r_h_cm": 19.9, "sldj_r_ct_ms": 262,
                    "sdi_10_pct": 14.5, "tts_30_ms": 1520, "land_pf_bw": 4.35, "tts_asym": 15.2,
                    "session_rpe": 8.4, "vbt_velocity_loss_pct": 17.5,
                }),
                ("ATH_A", "2026-12-13", "A", "L1", {
                    "bw_kg": 78.0, "sq_1rm": 160, "dl_1rm": 190, "pc_1rm": 92,
                    "imtp_pf_bw": 5.20, "imtp_250_pct": 68, "imtp_rfd": 9200,
                    "cmj_pf_bw": 2.81, "cmj_h_cm": 46.0, "cmj_ttt_ms": 830, "cmj_asym_con": 5.1, "cmj_asym_ecc": 16.4,
                    "sj_h_cm": 41.0, "dj30_rsi_ft": 2.15, "dj30_ct_ms": 186, "dj45_rsi_ft": 1.82, "dj45_ct_ms": 235,
                    "sldj_l_h_cm": 24.2, "sldj_l_ct_ms": 220, "sldj_r_h_cm": 19.4, "sldj_r_ct_ms": 266,
                    "sl_asym_override": 17.5, "sdi_10_pct": 14.0, "tts_30_ms": 1580, "land_pf_bw": 4.45, "tts_asym": 16.8,
                    "session_rpe": 8.2, "vbt_velocity_loss_pct": 16.0,
                }),

                # --- ATH_B (Matches Reference Profile B: 空身弹簧 + IMTP<4.5BW + 十连跳速衰) ---
                ("ATH_B", "2026-11-15", "A", "L1", {
                    "bw_kg": 72.5, "sq_1rm": 98, "dl_1rm": 120, "pc_1rm": 52,
                    "imtp_pf_bw": 3.82, "imtp_250_pct": 85, "imtp_rfd": 12500,
                    "cmj_pf_bw": 3.24, "cmj_h_cm": 53.0, "cmj_ttt_ms": 740, "cmj_asym_con": 3.1, "cmj_asym_ecc": 4.8,
                    "sj_h_cm": 43.2, "dj30_rsi_ft": 2.48, "dj30_ct_ms": 171, "dj45_rsi_ft": 2.54, "dj45_ct_ms": 178,
                    "sldj_l_h_cm": 27.5, "sldj_l_ct_ms": 212, "sldj_r_h_cm": 26.2, "sldj_r_ct_ms": 220,
                    "sdi_10_pct": 26.0, "tts_30_ms": 980, "land_pf_bw": 3.65, "tts_asym": 6.4,
                    "session_rpe": 7.0, "vbt_velocity_loss_pct": 12.0,
                }),
                ("ATH_B", "2026-11-29", "A", "L1", {
                    "bw_kg": 72.8, "sq_1rm": 100, "dl_1rm": 123, "pc_1rm": 54,
                    "imtp_pf_bw": 3.90, "imtp_250_pct": 85, "imtp_rfd": 12650,
                    "cmj_pf_bw": 3.28, "cmj_h_cm": 53.5, "cmj_ttt_ms": 735, "cmj_asym_con": 2.8, "cmj_asym_ecc": 4.5,
                    "sj_h_cm": 43.8, "dj30_rsi_ft": 2.52, "dj30_ct_ms": 169, "dj45_rsi_ft": 2.59, "dj45_ct_ms": 175,
                    "sldj_l_h_cm": 27.8, "sldj_l_ct_ms": 210, "sldj_r_h_cm": 26.5, "sldj_r_ct_ms": 218,
                    "sdi_10_pct": 25.2, "tts_30_ms": 970, "land_pf_bw": 3.60, "tts_asym": 6.0,
                    "session_rpe": 7.8, "vbt_velocity_loss_pct": 14.5,
                }),
                ("ATH_B", "2026-12-13", "A", "L1", {
                    "bw_kg": 73.0, "sq_1rm": 102, "dl_1rm": 125, "pc_1rm": 55,
                    "imtp_pf_bw": 3.95, "imtp_250_pct": 86, "imtp_rfd": 12800,
                    "cmj_pf_bw": 3.32, "cmj_h_cm": 54.0, "cmj_ttt_ms": 730, "cmj_asym_con": 2.6, "cmj_asym_ecc": 4.2,
                    "sj_h_cm": 44.0, "dj30_rsi_ft": 2.55, "dj30_ct_ms": 168, "dj45_rsi_ft": 2.62, "dj45_ct_ms": 174,
                    "sldj_l_h_cm": 28.0, "sldj_l_ct_ms": 208, "sldj_r_h_cm": 26.7, "sldj_r_ct_ms": 216,
                    "sl_asym_override": 6.2, "sdi_10_pct": 24.5, "tts_30_ms": 960, "land_pf_bw": 3.55, "tts_asym": 5.8,
                    "session_rpe": 7.4, "vbt_velocity_loss_pct": 13.0,
                }),

                # --- ATH_C (Matches Reference Profile C: 高刚度脆性弹簧 能弹不能刹高危型) ---
                ("ATH_C", "2026-11-15", "A", "L1", {
                    "bw_kg": 81.8, "sq_1rm": 144, "dl_1rm": 174, "pc_1rm": 97,
                    "imtp_pf_bw": 4.72, "imtp_250_pct": 82, "imtp_rfd": 13000,
                    "cmj_pf_bw": 3.36, "cmj_h_cm": 50.2, "cmj_ttt_ms": 755, "cmj_asym_con": 3.8, "cmj_asym_ecc": 11.2,
                    "sj_h_cm": 44.8, "dj30_rsi_ft": 2.60, "dj30_ct_ms": 165, "dj45_rsi_ft": 2.40, "dj45_ct_ms": 182,
                    "sldj_l_h_cm": 26.2, "sldj_l_ct_ms": 204, "sldj_r_h_cm": 23.1, "sldj_r_ct_ms": 230,
                    "sdi_10_pct": 15.8, "tts_30_ms": 1590, "land_pf_bw": 4.75, "tts_asym": 16.5,
                    "session_rpe": 7.6, "vbt_velocity_loss_pct": 13.5,
                }),
                ("ATH_C", "2026-11-29", "A", "L1", {
                    "bw_kg": 82.0, "sq_1rm": 146, "dl_1rm": 176, "pc_1rm": 98,
                    "imtp_pf_bw": 4.78, "imtp_250_pct": 82, "imtp_rfd": 13200,
                    "cmj_pf_bw": 3.40, "cmj_h_cm": 50.6, "cmj_ttt_ms": 750, "cmj_asym_con": 4.1, "cmj_asym_ecc": 12.4,
                    "sj_h_cm": 45.2, "dj30_rsi_ft": 2.64, "dj30_ct_ms": 163, "dj45_rsi_ft": 2.42, "dj45_ct_ms": 180,
                    "sldj_l_h_cm": 26.4, "sldj_l_ct_ms": 202, "sldj_r_h_cm": 22.9, "sldj_r_ct_ms": 232,
                    "sdi_10_pct": 15.2, "tts_30_ms": 1660, "land_pf_bw": 4.82, "tts_asym": 17.8,
                    "session_rpe": 8.2, "vbt_velocity_loss_pct": 16.0,
                }),
                ("ATH_C", "2026-12-13", "A", "L1", {
                    "bw_kg": 82.0, "sq_1rm": 148, "dl_1rm": 178, "pc_1rm": 100,
                    "imtp_pf_bw": 4.85, "imtp_250_pct": 83, "imtp_rfd": 13400,
                    "cmj_pf_bw": 3.45, "cmj_h_cm": 51.0, "cmj_ttt_ms": 745, "cmj_asym_con": 4.4, "cmj_asym_ecc": 13.6,
                    "sj_h_cm": 45.5, "dj30_rsi_ft": 2.68, "dj30_ct_ms": 162, "dj45_rsi_ft": 2.45, "dj45_ct_ms": 178,
                    "sldj_l_h_cm": 26.8, "sldj_l_ct_ms": 200, "sldj_r_h_cm": 23.0, "sldj_r_ct_ms": 232,
                    "sl_asym_override": 14.2, "sdi_10_pct": 15.0, "tts_30_ms": 1720, "land_pf_bw": 4.92, "tts_asym": 18.6,
                    "session_rpe": 7.9, "vbt_velocity_loss_pct": 14.8,
                }),

                # --- ATH_D (Matches Reference Profile D: 六边形全能达标精英型) ---
                ("ATH_D", "2026-11-15", "A", "L1", {
                    "bw_kg": 79.8, "sq_1rm": 158, "dl_1rm": 190, "pc_1rm": 108,
                    "imtp_pf_bw": 5.25, "imtp_250_pct": 83, "imtp_rfd": 14000,
                    "cmj_pf_bw": 3.68, "cmj_h_cm": 54.5, "cmj_ttt_ms": 725, "cmj_asym_con": 2.4, "cmj_asym_ecc": 3.6,
                    "sj_h_cm": 48.8, "dj30_rsi_ft": 2.62, "dj30_ct_ms": 169, "dj45_rsi_ft": 2.70, "dj45_ct_ms": 174,
                    "sldj_l_h_cm": 29.2, "sldj_l_ct_ms": 198, "sldj_r_h_cm": 28.1, "sldj_r_ct_ms": 204,
                    "sdi_10_pct": 10.6, "tts_30_ms": 910, "land_pf_bw": 3.42, "tts_asym": 4.5,
                    "session_rpe": 7.2, "vbt_velocity_loss_pct": 10.5,
                }),
                ("ATH_D", "2026-11-29", "A", "L1", {
                    "bw_kg": 80.0, "sq_1rm": 161, "dl_1rm": 193, "pc_1rm": 110,
                    "imtp_pf_bw": 5.36, "imtp_250_pct": 84, "imtp_rfd": 14300,
                    "cmj_pf_bw": 3.75, "cmj_h_cm": 55.2, "cmj_ttt_ms": 718, "cmj_asym_con": 2.1, "cmj_asym_ecc": 3.2,
                    "sj_h_cm": 49.4, "dj30_rsi_ft": 2.67, "dj30_ct_ms": 167, "dj45_rsi_ft": 2.75, "dj45_ct_ms": 171,
                    "sldj_l_h_cm": 29.8, "sldj_l_ct_ms": 196, "sldj_r_h_cm": 28.6, "sldj_r_ct_ms": 201,
                    "sdi_10_pct": 10.0, "tts_30_ms": 895, "land_pf_bw": 3.38, "tts_asym": 4.2,
                    "session_rpe": 7.6, "vbt_velocity_loss_pct": 11.2,
                }),
                ("ATH_D", "2026-12-13", "A", "L1", {
                    "bw_kg": 80.0, "sq_1rm": 164, "dl_1rm": 196, "pc_1rm": 112,
                    "imtp_pf_bw": 5.45, "imtp_250_pct": 85, "imtp_rfd": 14600,
                    "cmj_pf_bw": 3.82, "cmj_h_cm": 56.0, "cmj_ttt_ms": 710, "cmj_asym_con": 1.9, "cmj_asym_ecc": 3.0,
                    "sj_h_cm": 50.0, "dj30_rsi_ft": 2.72, "dj30_ct_ms": 165, "dj45_rsi_ft": 2.80, "dj45_ct_ms": 169,
                    "sldj_l_h_cm": 30.2, "sldj_l_ct_ms": 194, "sldj_r_h_cm": 29.0, "sldj_r_ct_ms": 199,
                    "sl_asym_override": 4.8, "sdi_10_pct": 9.5, "tts_30_ms": 880, "land_pf_bw": 3.30, "tts_asym": 3.8,
                    "session_rpe": 6.8, "vbt_velocity_loss_pct": 9.0,
                }),

                # --- ATH_E: Hidden Mahalanobis Compensation Showcase (every single metric < redline, yet D_M^2 > 13.28!) ---
                ("ATH_E", "2026-11-29", "A", "L1", {
                    "bw_kg": 91.0, "sq_1rm": 172, "dl_1rm": 212, "pc_1rm": 110,
                    "imtp_pf_bw": 4.95, "imtp_250_pct": 80, "imtp_rfd": 12400,
                    "cmj_pf_bw": 3.42, "cmj_h_cm": 47.0, "cmj_ttt_ms": 790, "cmj_asym_con": 3.2, "cmj_asym_ecc": 8.4,
                    "sj_h_cm": 41.8, "dj30_rsi_ft": 2.25, "dj30_ct_ms": 192, "dj45_rsi_ft": 2.16, "dj45_ct_ms": 208,
                    "sldj_l_h_cm": 23.0, "sldj_l_ct_ms": 226, "sldj_r_h_cm": 21.2, "sldj_r_ct_ms": 244,
                    "sdi_10_pct": 14.2, "tts_30_ms": 1080, "land_pf_bw": 3.95, "tts_asym": 9.8,
                    "session_rpe": 7.4, "vbt_velocity_loss_pct": 12.5,
                }),
                ("ATH_E", "2026-12-13", "A", "L1", {
                    "bw_kg": 91.0, "sq_1rm": 174, "dl_1rm": 215, "pc_1rm": 112,
                    "imtp_pf_bw": 5.02, "imtp_250_pct": 81, "imtp_rfd": 12600,
                    "cmj_pf_bw": 3.48, "cmj_h_cm": 47.5, "cmj_ttt_ms": 795, "cmj_asym_con": 3.4, "cmj_asym_ecc": 13.8,
                    "sj_h_cm": 42.0, "dj30_rsi_ft": 2.28, "dj30_ct_ms": 190, "dj45_rsi_ft": 2.18, "dj45_ct_ms": 210,
                    "sldj_l_h_cm": 23.2, "sldj_l_ct_ms": 214, "sldj_r_h_cm": 20.6, "sldj_r_ct_ms": 260,
                    "sl_asym_override": 14.1, "sdi_10_pct": 14.8, "tts_30_ms": 1265, "land_pf_bw": 4.25, "tts_asym": 14.2,
                    "session_rpe": 8.0, "vbt_velocity_loss_pct": 14.0,
                }),

                # --- ATH_F: L2 Field Standard Fallback (NO IMTP, NO 10-Hop -> seamless proxy & 5D24 fallback!) ---
                ("ATH_F", "2026-11-29", "A", "L2", {
                    "bw_kg": 74.0, "sq_1rm": 134, "dl_1rm": 162, "pc_1rm": 82,
                    "cmj_pf_bw": 3.12, "cmj_h_cm": 46.8, "cmj_ttt_ms": 780, "cmj_asym_con": 4.0, "cmj_asym_ecc": 6.2,
                    "sj_h_cm": 41.2, "dj30_rsi_ft": 2.28, "dj30_ct_ms": 195,
                    "sldj_l_h_cm": 23.4, "sldj_l_ct_ms": 225, "sldj_r_h_cm": 22.0, "sldj_r_ct_ms": 236,
                    "tts_30_ms": 1020, "land_pf_bw": 3.70, "tts_asym": 7.5,
                    "session_rpe": 7.2, "vbt_velocity_loss_pct": 11.5,
                }),
                ("ATH_F", "2026-12-13", "A", "L2", {
                    "bw_kg": 74.0, "sq_1rm": 136, "dl_1rm": 165, "pc_1rm": 84,
                    "cmj_pf_bw": 3.18, "cmj_h_cm": 47.4, "cmj_ttt_ms": 775, "cmj_asym_con": 3.6, "cmj_asym_ecc": 5.8,
                    "sj_h_cm": 41.6, "dj30_rsi_ft": 2.32, "dj30_ct_ms": 192,
                    "sldj_l_h_cm": 23.8, "sldj_l_ct_ms": 222, "sldj_r_h_cm": 22.4, "sldj_r_ct_ms": 232,
                    "tts_30_ms": 995, "land_pf_bw": 3.65, "tts_asym": 7.0,
                    "session_rpe": 7.0, "vbt_velocity_loss_pct": 11.0,
                }),
            ]

            for aid, tdate, ch, tier, payload in sessions_seed:
                conn.execute(
                    "INSERT INTO test_sessions (athlete_id, test_date, channel, tier, payload_json, created_at) VALUES (?,?,?,?,?,?)",
                    (aid, tdate, ch, tier, json.dumps(payload, ensure_ascii=False), now),
                )

    # -----------------------------------------------------------------------
    # Queries & Mutations
    # -----------------------------------------------------------------------
    def _seed_xiong_if_missing(self) -> None:
        """Idempotently seeds 熊教练 (2026-12-15 跃力维度双板测力台实测) so existing & fresh DBs both have it."""
        with self._conn() as conn:
            exists = conn.execute("SELECT id FROM athletes WHERE id = ?", ("ATH_XIONG",)).fetchone()
            if exists:
                return
            now = datetime.now().isoformat(timespec="seconds")
            conn.execute(
                "INSERT INTO athletes (id, name, jersey, team, sport_position, profile_tag, notes, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    "ATH_XIONG",
                    "熊教练",
                    "#01",
                    "跃力维度实测",
                    "basketball_forward",
                    "叉腰纵跳52.9cm · 起跳1426ms · 30cm反跳触地348ms · 单双腿比38.9% (85kg)",
                    "2026-12-15 跃力维度双板测力台实测（7类测试43次试跳，27次有效）；摆臂CMJA最高62.0cm不混入叉腰基线；杠铃深蹲/高翻/硬拉与IMTP本次未测。",
                    now,
                ),
            )
            xiong_payload = {
                "vendor": "domestic_dual_plate",
                "test_date": "2026-12-15",
                "sport_position": "basketball_forward",
                "cmj_protocol": "akimbo",
                "bw_kg": 85.0,
                "cmj_h_cm": 52.9,
                "cmj_h_imp_cm": 52.9,
                "cmj_h_ft_cm": 56.5,
                "cmj_ttt_ms": 1426,
                "reported_rsi_mod": 0.40,
                "cmj_pf_bw": 2.76,
                "cmj_peak_power_w_kg": 68.8,
                "cmj_con_impulse_ns": 273.6,
                "cmj_edrfd_n_s_kg": 136.3,
                "cmj_landing_peak_n_kg": 89.5,
                "cmj_asym_ecc": -10.1,
                "cmj_asym_con": -13.4,
                "sj_h_cm": 44.1,
                "sj_pf_n": 2332,
                "sj_rfd": 5464,
                "sj_pre_dip_pct": 0.5,
                "sl_cmj_l_h_cm": 21.4,
                "sl_cmj_r_h_cm": 20.6,
                "straight10_rsi_ft": 2.77,
                "tts_30_ms": 1144,
                "land_pf_bw": 4.18,
                "tts_asym": 16.2,
                "tts_stable_end": True,
                "dj30_ct_ms": 348.0,
                "dj30_ft_ms": 672.0,
                "dj30_rsi_ft": 1.93,
                "dj30_rsi_jh": 1.59,
                "dj30_asym_pct": 11.6,
            }
            conn.execute(
                "INSERT INTO test_sessions (athlete_id, test_date, channel, tier, payload_json, created_at) VALUES (?,?,?,?,?,?)",
                ("ATH_XIONG", "2026-12-15", "A", "L2", json.dumps(xiong_payload, ensure_ascii=False), now),
            )

    def list_athletes(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM athletes ORDER BY CASE WHEN id = 'ATH_XIONG' THEN 0 ELSE 1 END, id ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_athlete(self, athlete_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM athletes WHERE id = ?", (athlete_id,)).fetchone()
            return dict(row) if row else None

    def upsert_athlete(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError("运动员档案必须为 JSON 对象。")
        raw_id = data.get("id", data.get("athlete_id"))
        aid = str(raw_id or "").strip()
        if not aid or aid in (".", "..") or any(ord(ch) < 32 for ch in aid):
            raise ValueError("请填写可识别的唯一运动员编号 id。")
        now = datetime.now().isoformat(timespec="seconds")
        raw_sex = data.get("sex") if data.get("sex") not in (None, "") else data.get("gender")
        with self._conn() as conn:
            exists = conn.execute("SELECT * FROM athletes WHERE id = ?", (aid,)).fetchone()
            sex_val = normalize_sex(raw_sex) if raw_sex not in (None, "") else (exists["sex"] if exists else "male")
            if exists:
                def _keep_or_set(col: str, default: str = "", *, allow_clear: bool = False) -> str:
                    if col not in data or data[col] is None:
                        return str(exists[col] if exists[col] is not None else default)
                    val = str(data[col]).strip()
                    if not val and not allow_clear:
                        return str(exists[col] if exists[col] is not None else default)
                    return val

                conn.execute(
                    "UPDATE athletes SET name=?, jersey=?, team=?, sport_position=?, sex=?, profile_tag=?, notes=? WHERE id=?",
                    (
                        _keep_or_set("name", aid),
                        _keep_or_set("jersey", "", allow_clear=True),
                        _keep_or_set("team", "西南大学附中篮球队"),
                        _keep_or_set("sport_position", "basketball_guard"),
                        sex_val,
                        _keep_or_set("profile_tag", "", allow_clear=True),
                        _keep_or_set("notes", "", allow_clear=True),
                        aid,
                    ),
                )
            else:
                name_val = str(data.get("name") or "").strip() or aid
                pos_val = str(data.get("sport_position") or "").strip() or "basketball_guard"
                team_val = str(data.get("team") if data.get("team") is not None else "西南大学附中篮球队").strip() or "西南大学附中篮球队"
                conn.execute(
                    "INSERT INTO athletes (id, name, jersey, team, sport_position, sex, profile_tag, notes, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        aid,
                        name_val,
                        str(data.get("jersey") or "").strip(),
                        team_val,
                        pos_val,
                        sex_val,
                        str(data.get("profile_tag") or "").strip(),
                        str(data.get("notes") or "").strip(),
                        now,
                    ),
                )
        return self.get_athlete(aid)  # type: ignore[return-value]

    def get_sessions(self, athlete_id: str, *, with_waveforms: bool = True) -> list[dict[str, Any]]:
        columns = "*" if with_waveforms else "id, athlete_id, test_date, channel, tier, payload_json, NULL AS waveform_json"
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT {columns} FROM test_sessions WHERE athlete_id = ? ORDER BY test_date ASC, id ASC",
                (athlete_id,),
            ).fetchall()
            result = []
            for r in rows:
                item = dict(r)
                try:
                    loaded_pay = json.loads(item["payload_json"])
                    item["payload"] = loaded_pay if isinstance(loaded_pay, dict) else {}
                except (TypeError, ValueError):
                    item["payload"] = {}
                if item["waveform_json"]:
                    try:
                        loaded_wf = json.loads(item["waveform_json"])
                        item["waveform"] = loaded_wf if isinstance(loaded_wf, dict) else None
                    except (TypeError, ValueError):
                        item["waveform"] = None
                else:
                    item["waveform"] = None
                result.append(item)
            return result

    def get_session_waveform(self, session_id: int) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT waveform_json FROM test_sessions WHERE id = ?", (session_id,)).fetchone()
            if not row or not row["waveform_json"]:
                return None
            try:
                loaded = json.loads(row["waveform_json"])
                return loaded if isinstance(loaded, dict) else None
            except (TypeError, ValueError):
                return None

    def add_session(
        self,
        athlete_id: str,
        test_date: str,
        channel: str,
        tier: str,
        payload: dict[str, Any],
        waveform: dict[str, Any] | None = None,
        profile: dict[str, Any] | None = None,
    ) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            if profile is not None:
                # Serialize the identity check and session insert as a single transaction.
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT name, sex FROM athletes WHERE id=?", (athlete_id,)).fetchone()
                name = str(profile.get("athlete_name") or "").strip()
                raw_sex = profile.get("sex") if profile.get("sex") not in (None, "") else profile.get("gender")
                if row and name and str(row["name"]).strip() != name:
                    raise ValueError(f"编号 {athlete_id} 已登记为其他姓名。请核对编号，新队员请换一个编号。")
                if row and raw_sex not in (None, ""):
                    conn.execute("UPDATE athletes SET sex=? WHERE id=?", (normalize_sex(raw_sex), athlete_id))
                if not row:
                    conn.execute(
                        "INSERT INTO athletes (id,name,jersey,team,sport_position,sex,profile_tag,notes,created_at) "
                        "VALUES (?,?,?,?,?,?,'','',?)",
                        (athlete_id, name or athlete_id, str(profile.get("jersey") or "").strip(),
                         str(profile.get("team") or "").strip() or "测试接入队列",
                         str(profile.get("sport_position") or "").strip() or "general",
                         normalize_sex(raw_sex) if raw_sex not in (None, "") else "male", now),
                    )
            cur = conn.execute(
                "INSERT INTO test_sessions (athlete_id, test_date, channel, tier, payload_json, waveform_json, created_at) VALUES (?,?,?,?,?,?,?)",
                (
                    athlete_id,
                    test_date,
                    channel,
                    tier,
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(waveform, ensure_ascii=False) if waveform else None,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def get_coach_decisions(self, athlete_id: str, session_id: int | None = None) -> dict[str, dict[str, Any]]:
        with self._conn() as conn:
            if session_id is not None:
                rows = conn.execute(
                    "SELECT rule_id, status, reason, updated_at FROM override_feedback WHERE athlete_id=? AND (session_id=? OR session_id IS NULL) ORDER BY id ASC",
                    (athlete_id, session_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT rule_id, status, reason, updated_at FROM override_feedback WHERE athlete_id=? ORDER BY id ASC",
                    (athlete_id,),
                ).fetchall()
            out: dict[str, dict[str, Any]] = {}
            for r in rows:
                out[r["rule_id"]] = {"status": r["status"], "reason": r["reason"], "updated_at": r["updated_at"]}
            return out

    def save_coach_decision(
        self,
        athlete_id: str,
        session_id: int | None,
        rule_id: str,
        status: str,
        reason: str = "",
    ) -> dict[str, Any]:
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO override_feedback (athlete_id, session_id, rule_id, status, reason, updated_at) VALUES (?,?,?,?,?,?)",
                (athlete_id, session_id, rule_id, status, reason, now),
            )
        return {"athlete_id": athlete_id, "rule_id": rule_id, "status": status, "reason": reason, "updated_at": now}

    def list_override_audit(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT f.id, f.athlete_id, a.name AS athlete_name, f.rule_id, f.status, f.reason, f.updated_at
                FROM override_feedback f
                LEFT JOIN athletes a ON a.id = f.athlete_id
                ORDER BY f.id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def log_plan_sync(self, athlete_id: str, session_id: int | None, summary: dict[str, Any], synced_by: str = "主教练作战屏") -> dict[str, Any]:
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO plan_sync_log (athlete_id, session_id, synced_by, summary_json, synced_at) VALUES (?,?,?,?,?)",
                (athlete_id, session_id, synced_by, json.dumps(summary, ensure_ascii=False), now),
            )
            return {"sync_id": int(cur.lastrowid), "synced_at": now, "athlete_id": athlete_id}

    def delete_session(self, athlete_id: str, session_id: int) -> bool:
        """#15: Deletes a mis-entered or duplicate session; removes athlete if zero sessions remain."""
        sid_int = int(session_id)
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute("DELETE FROM test_sessions WHERE id = ? AND athlete_id = ?", (sid_int, athlete_id))
            if cur.rowcount == 0:
                return False
            conn.execute("DELETE FROM override_feedback WHERE athlete_id = ? AND session_id = ?", (athlete_id, sid_int))
            conn.execute("DELETE FROM plan_sync_log WHERE athlete_id = ? AND session_id = ?", (athlete_id, sid_int))
            rem = conn.execute("SELECT COUNT(*) FROM test_sessions WHERE athlete_id = ?", (athlete_id,)).fetchone()[0]
            if rem == 0:
                conn.execute("DELETE FROM override_feedback WHERE athlete_id = ?", (athlete_id,))
                conn.execute("DELETE FROM plan_sync_log WHERE athlete_id = ?", (athlete_id,))
                conn.execute("DELETE FROM athletes WHERE id = ?", (athlete_id,))
            return True

    def attach_waveform_to_session(self, session_id: int, tier: str, payload: dict[str, Any], waveform: dict[str, Any]) -> None:
        """#7B: Attaches/merges a Channel B raw dual-plate waveform into an existing session without losing barbell/IMTP metrics."""
        with self._conn() as conn:
            conn.execute(
                "UPDATE test_sessions SET tier = ?, payload_json = ?, waveform_json = ? WHERE id = ?",
                (tier, json.dumps(payload, ensure_ascii=False), json.dumps(waveform, ensure_ascii=False), int(session_id)),
            )

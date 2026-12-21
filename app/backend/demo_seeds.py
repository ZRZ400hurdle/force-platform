"""
Fictional synthetic demo athlete fixtures (ATH_A..ATH_F) for explicit demo mode
and automated test setups.
Never auto-loaded into formal production databases. Contains zero personal or
real-measured athlete records.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any


DEMO_ATHLETES: list[tuple[str, str, str, str, str, str, str]] = [
    (
        "ATH_A",
        "模拟队员 A",
        "#01",
        "模拟测试队",
        "basketball_forward",
        "绝对力冗余 + 250ms点火慢 + 叉腰单腿塌陷 (78kg)",
        "合成示例：力量表现较强，右踝落地偏载与快速发力转化滞后",
    ),
    (
        "ATH_B",
        "模拟队员 B",
        "#02",
        "模拟测试队",
        "basketball_guard",
        "空身弹簧 + IMTP<4.5BW + 十连跳速衰 (73kg)",
        "合成示例：弹跳轻盈，相对最大力量偏低且连续起跳刚度衰减明显",
    ),
    (
        "ATH_C",
        "模拟队员 C",
        "#03",
        "模拟测试队",
        "basketball_forward",
        "高刚度脆性弹簧：能弹不能刹高危型 (82kg)",
        "合成示例：双腿跌落跳较高，但30cm落地制动稳定耗时超标",
    ),
    (
        "ATH_D",
        "模拟队员 D",
        "#04",
        "模拟测试队",
        "basketball_guard",
        "综合能力达标示范型 (80kg)",
        "合成示例：力-速-刚度-落地指标整体均衡的多周期示例",
    ),
    (
        "ATH_E",
        "模拟队员 E",
        "#05",
        "模拟测试队",
        "basketball_center",
        "多指标联合偏离探索示例 (91kg)",
        "合成示例：单项均未超配置红线，四维联合统计分数偏离参考均值",
    ),
    (
        "ATH_F",
        "模拟队员 F",
        "#06",
        "外场模拟队",
        "football",
        "L2 场地常规级降级示例（缺 IMTP/十连跳） (74kg)",
        "合成示例：仅含跳高与杠铃深蹲，演示代理估算与缺项透明标注",
    ),
]


DEMO_SESSIONS: list[tuple[str, str, str, str, dict[str, Any]]] = [
    # --- ATH_A ---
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

    # --- ATH_B ---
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

    # --- ATH_C ---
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

    # --- ATH_D ---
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

    # --- ATH_E ---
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

    # --- ATH_F ---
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


def seed_demo_profiles(db: Any, *, enrich_ath_d_overview: bool = False) -> int:
    """
    Idempotently seeds the 6 synthetic demo athletes (ATH_A..ATH_F) into `db`
    ONLY when `db` currently has zero athletes. Marks all rows `data_origin='demo'`.
    Returns the number of athletes inserted.
    """
    extra_d = {
        "sl_cmj_l_h_cm": 23,
        "sl_cmj_r_h_cm": 27,
        "hip_ext_iso_bw": 0.68,
        "hip_system_weight_n": 190,
        "ankle_ext_iso_bw": 3.47,
        "prone_press_peak_n": 142,
        "sl_imtp_l_n": 2050,
        "sl_imtp_r_n": 2240,
        "cmj_pf_l_n": 1290,
        "cmj_pf_r_n": 1242,
    }
    now = datetime.now().isoformat(timespec="seconds")
    with db._conn() as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM athletes").fetchone()[0]
        if cnt > 0:
            return 0
        for row in DEMO_ATHLETES:
            conn.execute(
                "INSERT INTO athletes (id, name, jersey, team, sport_position, sex, sex_confirmed, sex_source, "
                "sex_original, data_origin, source_org, profile_tag, notes, created_at) "
                "VALUES (?,?,?,?,?,'male',1,'demo_seed','male','demo','demo_synthetic',?,?,?)",
                (*row[:5], row[5], row[6], now),
            )
        for idx, (aid, tdate, ch, tier, payload) in enumerate(DEMO_SESSIONS):
            seeded_pay = dict(payload)
            seeded_pay.setdefault("cmj_height_method", "ft")
            if "sj_h_cm" in seeded_pay:
                seeded_pay.setdefault("sj_height_method", "ft")
            if enrich_ath_d_overview and aid == "ATH_D" and tdate == "2026-12-13":
                seeded_pay.update(extra_d)
            conn.execute(
                "INSERT INTO test_sessions (athlete_id, test_date, session_time, channel, tier, data_origin, "
                "source_org, external_session_id, batch_id, payload_json, created_at) "
                "VALUES (?,?,?,?,?,'demo','demo_synthetic',?,?,?,?)",
                (
                    aid,
                    tdate,
                    "10:00:00",
                    ch,
                    tier,
                    f"DEMO_{aid}_{tdate}",
                    f"DEMO_BATCH_{tdate}",
                    json.dumps(seeded_pay, ensure_ascii=False),
                    now,
                ),
            )
    return len(DEMO_ATHLETES)

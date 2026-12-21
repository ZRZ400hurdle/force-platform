"""
Fictional test-only fixture loader for automated unit/integration test suites.
Formal production databases remain completely empty unless tests explicitly call
these helpers or pass `seed_demo=True`.
"""

from __future__ import annotations

from typing import Any

from app.backend.demo_seeds import seed_demo_profiles


SINGLE_SESSION_FIXTURE_PAYLOAD: dict[str, Any] = {
    "vendor": "domestic_dual_plate",
    "test_date": "2026-12-15",
    "sport_position": "basketball_forward",
    "cmj_protocol": "akimbo",
    "cmj_height_method": "impulse",
    "sj_height_method": "impulse",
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


def seed_single_session_fixture(db: Any, athlete_id: str = "ATH_SINGLE") -> None:
    """Seeds a fictional single-session L2 slow-CT athlete fixture into `db`."""
    if db.get_athlete(athlete_id):
        return
    db.upsert_athlete({
        "id": athlete_id,
        "name": "模拟单场队员",
        "jersey": "#07",
        "team": "模拟测试队",
        "sport_position": "basketball_forward",
        "sex": "male",
        "data_origin": "demo",
        "profile_tag": "合成单场慢触地反跳夹具 (85kg)",
        "notes": "合成测试夹具：单场次无重训三项与IMTP，用于校验单次基线与慢触地反跳分支。",
    })
    db.add_session(
        athlete_id=athlete_id,
        test_date="2026-12-15",
        channel="A",
        tier="L2",
        payload=dict(SINGLE_SESSION_FIXTURE_PAYLOAD),
        data_origin="demo",
    )


def seed_full_test_squad(db: Any, *, include_single_session: bool = True) -> None:
    """Loads the 6 synthetic demo athletes plus optional single-session fixture."""
    seed_demo_profiles(db)
    if include_single_session:
        seed_single_session_fixture(db)

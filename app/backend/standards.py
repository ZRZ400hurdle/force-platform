"""Reference tables, two-tier (Regular & Elite) widened benchmarks, and decisions."""
from __future__ import annotations

import math
from typing import Any

from .constants import G_ACCEL

VERSION = "2026.12.24-radar-anchors"
POSITIONS = {
    "basketball_guard": (0.60, 0.69, 0.80, 30, 35),
    "basketball_center": (0.55, 0.65, 0.75, 38, 40),
}
BASKETBALL = {*POSITIONS, "basketball_forward"}
# label, unit, P25/50/75 as printed, optional actual decision limits (rounded in source)
NBA = {
    "rsi_mod": ("mRSI · H / 起跳耗时", "m/s", (.52, .60, .69), (.52, .69)),
    "cmj_peak_power_w_kg": ("向心峰值功率", "W/kg", (56.1, 60.8, 66.4), (56, 66)),
    "cmj_edrfd_n_s_kg": ("离心减速 RFD", "N/s/kg", (80, 105, 137), (80, 137)),
    "cmj_ecc_peak_power_w_kg": ("离心峰值功率幅值", "W/kg", (17.4, 21.1, 25.3), (17, 25)),
    "cmj_asym_ecc": ("制动冲量不对称幅值", "%", (), (10, 15)),
    "cmj_depth_cm": ("下蹲深度幅值", "cm", (26.6, 30.4, 34.4), None),
    "cmj_h_ft_cm": ("腾空法跳高", "cm", (38.2, 42.8, 47), None),
    "cmj_con_impulse_ns": ("向心净冲量", "N·s", (254, 278, 312), None),
    "cmj_con_impulse_100ms_ns": ("向心前 100 ms 净冲量", "N·s", (136, 160, 186), None),
    "cmj_con_rpd_100ms_w_s_kg": ("向心前 100 ms 功率增长率", "W/s/kg", (308, 398, 493), None),
    "cmj_fv0_n_kg": ("零速力 FV0", "N/kg", (23, 25.3, 27.8), None),
    "cmj_stiffness_n_m": ("CMJ 下肢刚度", "N/m", (6094, 7713, 9352), None),
    "cmj_ecc_peak_velocity_m_s": ("离心峰值速度幅值", "m/s", (1.20, 1.35, 1.49), None),
    "cmj_ecc_duration_s": ("离心时长", "s", (.413, .454, .497), None),
    "cmj_landing_peak_n_kg": ("CMJ 落地峰值力", "N/kg", (41, 48, 57), None),
}
# TT / CADC L2, supplied photo p.208. Never qualify athletes by these values alone.
JUMP = {
    "sq_rel": ("深蹲", "BW", 2, 2.5),
    "imtp_rel": ("IMTP 总峰值力", "BW", 4.6, 6),
    "calf_iso_bw": ("坐姿等长提踵", "BW", 4, 5),
    "keiser_squat_w_kg": ("Keiser 深蹲", "W/kg", 45, 55),
    "keiser_calf_w_kg": ("Keiser 坐姿提踵", "W/kg", 12, 18),
    "floor_clean_rel": ("地面高翻", "BW", 1.4, 1.6),
    "pc_rel": ("膝上高翻", "BW", 1.3, 1.5),
    "straight10_rsi_jh": ("连续 10 次直腿跳 H/CT", "m/s", 2, 3.2),
    "dj45_rsi_jh": ("45 cm 跌落跳 H/CT", "m/s", 2.3, 3),
}

# ---------------------------------------------------------------------------
# Project reference lines. Device definitions alone do not establish population cutoffs.
#
# Rules enforced platform-wide across Overview Radar, Coach Dashboard, Risk Radar,
# Longitudinal Progress, Standards Table, and Lab Engine:
#   1. Explicit Male & Female tables (zero crude multiplier rounding hacks).
#   2. Mutually exclusive boundary convention on raw unrounded values:
#        higher: Elite x >= E | Regular R <= x < E | Below x < R | Danger x < D
#        lower:  Elite x <= E | Regular E < x <= R | Caution R < x <= D | Danger x > D
#        window: Ideal/Elite E_lo <= x <= E_hi | Regular R_lo <= x <= R_hi | Out (<R_lo or >R_hi)
#   3. EUR is strictly a balanced-ratio WINDOW (Regular 1.08–1.30, Inner 1.12–1.25),
#      never higher-is-better (e.g. 1.20 is ideal balance; 1.32 is above-window / high).
#   4. Bilateral asymmetry uses VALD Technical Glossary V2.0: (L-R)/max(L,R)*100%,
#      strictly complementary to LSI = min(L,R)/max(L,R)*100% (LSI + |Asym| == 100%).
#   5. DJ30 RSI_JH thresholds are dynamically derived from DJ30 RSI_FT via exact
#      kinematics RSI_JH = (g/8) * RSI_FT^2 * CT_s so both views always share 1 grade.
# ---------------------------------------------------------------------------
TIER_SPECS: list[dict[str, Any]] = [
    # === 一、双侧对称性与落地稳定 (Symmetry & Landing — Elevated Competitive Standards) ===
    {
        "key": "ila_rsi_pct",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "单腿叉腰跌落跳 RSI 左右差",
        "plain_label": "单脚跳左右反弹差距",
        "unit": "%",
        "polarity": "lower",
        "regular": (0.0, 9.0),
        "elite": (0.0, 6.0),
        "danger": 15.0,
        "source": "侧差采用 VALD 公式 (L-R)/max，项目线为普通 ≤9% (LSI≥91%)，精英 ≤6% (LSI≥94%)，>15% 重点复核",
    },
    {
        "key": "ila_h_pct",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "单腿叉腰跌落跳高度左右差",
        "plain_label": "单脚跳左右高度差距",
        "unit": "%",
        "polarity": "lower",
        "regular": (0.0, 9.0),
        "elite": (0.0, 6.0),
        "danger": 15.0,
        "source": "侧差采用 VALD 公式，项目线为普通 ≤9% (LSI≥91%)，精英 ≤6% (LSI≥94%)，>15% 重点复核",
    },
    {
        "key": "sl_ct_diff_ms",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "左右单腿触地时间差",
        "plain_label": "左右单脚落地停留时间差",
        "unit": "ms",
        "polarity": "lower",
        "regular": (0.0, 22.0),
        "elite": (0.0, 14.0),
        "danger": 35.0,
        "source": "双侧触地同步竞技标准：普通 ≤22 ms，精英 ≤14 ms，>35 ms 重点复核",
    },
    {
        "key": "hop10_asym_abs",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "连续十跳双侧支撑差幅值",
        "plain_label": "连续快跳左右腿出力差",
        "unit": "%",
        "polarity": "lower",
        "regular": (0.0, 9.0),
        "elite": (0.0, 6.0),
        "danger": 15.0,
        "source": "侧差采用 VALD 公式，项目线为普通 ≤9% (LSI≥91%)，精英 ≤6% (LSI≥94%)，>15% 重点复核",
    },
    {
        "key": "cmj_asym_ecc_abs",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "CMJ 下蹲制动冲量左右差",
        "plain_label": "双脚下蹲刹住时左右出力差",
        "unit": "%",
        "polarity": "lower",
        "regular": (0.0, 9.0),
        "elite": (0.0, 6.0),
        "danger": 15.0,
        "source": "制动不对称项目线：普通 ≤9% (LSI≥91%)，精英 ≤6% (LSI≥94%)，>15% 重点复核",
    },
    {
        "key": "cmj_asym_con_abs",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "CMJ 向心蹬伸冲量左右差",
        "plain_label": "双脚向上蹬起时左右出力差",
        "unit": "%",
        "polarity": "lower",
        "regular": (0.0, 9.0),
        "elite": (0.0, 5.0),
        "danger": 15.0,
        "source": "推蹬不对称项目线：普通 ≤9% (LSI≥91%)，精英 ≤5% (LSI≥95%)，>15% 重点复核",
    },
    {
        "key": "tts_asym_abs",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "30cm 落地冲击左右差",
        "plain_label": "高处落地时左右腿冲击差",
        "unit": "%",
        "polarity": "lower",
        "regular": (0.0, 14.0),
        "elite": (0.0, 9.0),
        "danger": 20.0,
        "source": "双板落地冲击峰值筛查：普通 ≤14%，精英 ≤9%，>20% 重点复核",
    },
    {
        "key": "sl_cmj_asym_pct",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "单腿反向跳高度左右差",
        "plain_label": "单脚原地跳左右高度差距",
        "unit": "%",
        "polarity": "lower",
        "regular": (0.0, 9.0),
        "elite": (0.0, 6.0),
        "danger": 15.0,
        "source": "单腿纵跳不对称项目线：普通 ≤9% (LSI≥91%)，精英 ≤6% (LSI≥94%)，>15% 重点复核",
    },
    {
        "key": "sl_dl_ratio",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "弱侧单腿 / 双腿跳高比",
        "plain_label": "单脚跳占双脚跳高度比例",
        "unit": "",
        "polarity": "higher",
        "regular": (0.47, 0.53),
        "elite": (0.53, 0.65),
        "source": "叉腰单双腿 CMJ 竞技参考（项目线）：普通 ≥47%，精英 ≥53%",
    },
    {
        "key": "dj30_asym_abs",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "30cm 落台反跳触地冲量左右差",
        "plain_label": "落台反跳左右腿受力差",
        "unit": "%",
        "polarity": "lower",
        "regular": (0.0, 9.0),
        "elite": (0.0, 6.0),
        "danger": 15.0,
        "source": "侧差采用 VALD 公式，项目线为普通 ≤9% (LSI≥91%)，精英 ≤6% (LSI≥94%)，>15% 重点复核",
    },
    {
        "key": "usr",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "弱侧单腿反应保有率 USR",
        "plain_label": "弱侧单脚相对双脚反弹保持度",
        "unit": "",
        "polarity": "higher",
        "regular": (0.48, 0.58),
        "elite": (0.58, 0.74),
        "danger": 0.40,
        "source": "单双腿跌落跳支撑耦合竞技标准：普通 ≥0.48，精英 ≥0.58，<0.40 重点复核",
    },
    {
        "key": "tts_30_ms",
        "domain": "asymmetry",
        "domain_label": "一、双侧对称与单腿支撑",
        "label": "30cm 落地稳定时间 TTS",
        "plain_label": "30厘米跳下落地站稳耗时",
        "unit": "ms",
        "polarity": "lower",
        "regular": (600.0, 1150.0),
        "elite": (600.0, 880.0),
        "danger": 1300.0,
        "source": "±5% BW 连续 500 ms 稳态通道项目线：精英 ≤880 ms，普通 ≤1150 ms，>1300 ms 重点复核",
    },

    # === 二、下肢绝对力量与纵跳等级对照 (Sex-Stratified Elevated Competitive Tables) ===
    {
        "key": "sq_rel",
        "domain": "strength",
        "domain_label": "二、下肢绝对力量与弹跳对照",
        "label": "后深蹲相对力量 SQ_rel",
        "plain_label": "深蹲最大重量（体重倍数）",
        "unit": "BW",
        "polarity": "higher",
        "regular": (1.50, 2.05),
        "elite": (2.05, 2.65),
        "female_regular": (1.25, 1.65),
        "female_elite": (1.65, 2.20),
        "source": "力量储备项目线：男 1.50/2.05 BW，女 1.25/1.65 BW",
    },
    {
        "key": "pc_rel",
        "domain": "strength",
        "domain_label": "二、下肢绝对力量与弹跳对照",
        "label": "悬挂/膝上高翻相对力量 PC_rel",
        "plain_label": "高翻最大重量（体重倍数）",
        "unit": "BW",
        "polarity": "higher",
        "regular": (1.00, 1.32),
        "elite": (1.32, 1.62),
        "female_regular": (0.80, 1.08),
        "female_elite": (1.08, 1.38),
        "source": "悬挂高翻男女显式竞技分档：男 1.00/1.32 BW，女 0.80/1.08 BW",
    },
    {
        "key": "floor_clean_rel",
        "domain": "strength",
        "domain_label": "二、下肢绝对力量与弹跳对照",
        "label": "地面高翻相对力量",
        "plain_label": "地面高翻重量（体重倍数）",
        "unit": "BW",
        "polarity": "higher",
        "regular": (1.10, 1.42),
        "elite": (1.42, 1.72),
        "female_regular": (0.90, 1.16),
        "female_elite": (1.16, 1.46),
        "source": "地面高翻男女显式竞技分档：男 1.10/1.42 BW，女 0.90/1.16 BW",
    },
    {
        "key": "dl_rel",
        "domain": "strength",
        "domain_label": "二、下肢绝对力量与弹跳对照",
        "label": "硬拉相对力量 DL_rel",
        "plain_label": "硬拉最大重量（体重倍数）",
        "unit": "BW",
        "polarity": "higher",
        "regular": (1.80, 2.30),
        "elite": (2.30, 2.90),
        "female_regular": (1.50, 1.95),
        "female_elite": (1.95, 2.48),
        "source": "后链最大力量男女显式竞技分档：男 1.80/2.30 BW，女 1.50/1.95 BW",
    },
    {
        "key": "imtp_rel_measured",
        "domain": "strength",
        "domain_label": "二、下肢绝对力量与弹跳对照",
        "label": "IMTP 等长峰值总力",
        "plain_label": "固定杠铃全力上拉（体重倍数）",
        "unit": "BW",
        "polarity": "higher",
        "regular": (3.80, 4.80),
        "elite": (4.80, 6.10),
        "female_regular": (3.20, 4.05),
        "female_elite": (4.05, 5.20),
        "source": "IMTP 项目线，总力口径（含 1 BW 体重）：男 3.80/4.80 BW，女 3.20/4.05 BW",
    },
    {
        "key": "cmj_h_cm",
        "domain": "strength",
        "domain_label": "二、下肢绝对力量与弹跳对照",
        "label": "CMJ 反向跳高度（冲量法基准）",
        "plain_label": "原地快速下蹲跳高度",
        "unit": "cm",
        "polarity": "higher",
        "regular": (38.0, 49.0),
        "elite": (49.0, 63.0),
        "female_regular": (30.0, 38.0),
        "female_elite": (38.0, 49.0),
        "source": "叉腰 CMJ 项目线：男 38/49 cm，女 30/38 cm（腾空法需同法对比）",
    },
    {
        "key": "sj_h_cm",
        "domain": "strength",
        "domain_label": "二、下肢绝对力量与弹跳对照",
        "label": "SJ 静蹲跳高度（冲量法基准）",
        "plain_label": "蹲好停稳起跳高度",
        "unit": "cm",
        "polarity": "higher",
        "regular": (34.0, 44.0),
        "elite": (44.0, 57.0),
        "female_regular": (26.5, 34.0),
        "female_elite": (34.0, 45.0),
        "source": "叉腰 SJ 项目线（与 CMJ 同口径配套）：男 34/44 cm，女 26.5/34 cm",
    },

    # === 三、弹性利用率、快速发力与增强式反应 (Elasticity, RFD/RFDI, RSI, MCP) ===
    {
        "key": "eur",
        "domain": "elasticity",
        "domain_label": "三、弹性借力与快速反弹转化",
        "label": "离心弹性利用率 EUR (CMJ/SJ)",
        "plain_label": "下蹲借力比（下蹲跳 ÷ 停稳跳）",
        "unit": "",
        "polarity": "window",
        "regular": (1.08, 1.30),
        "elite": (1.12, 1.25),
        "source": "EUR 项目参考区间 1.08–1.30，内区 1.12–1.25，结合 CMJ 与 SJ 绝对高度解读",
    },
    {
        "key": "dsi_measured",
        "domain": "elasticity",
        "domain_label": "三、弹性借力与快速反弹转化",
        "label": "动态力量动用指数 DSI",
        "plain_label": "起跳动用最大力量的比例",
        "unit": "",
        "polarity": "window",
        "regular": (0.60, 0.80),
        "elite": (0.60, 0.80),
        "source": "VALD 研究综述：训练方向窗口 0.60–0.80（<0.60 补快速爆发，>0.80 补最大力量）",
    },
    {
        "key": "rfdi_pct",
        "domain": "elasticity",
        "domain_label": "三、弹性借力与快速反弹转化",
        "label": "快速发力兑现指数 RFDI (250ms兑现)",
        "plain_label": "0.25秒瞬间发力兑现比例",
        "unit": "%",
        "polarity": "higher",
        "regular": (74.0, 83.0),
        "elite": (83.0, 95.0),
        "source": "Comfort et al. 2024 竞技拔高线：普通 ≥74%，高水平目标 ≥83%",
    },
    {
        "key": "rfd_bw_s",
        "domain": "elasticity",
        "domain_label": "三、弹性借力与快速反弹转化",
        "label": "相对峰值发力率 RFD / BW",
        "plain_label": "每秒爆发拉起体重倍数",
        "unit": "BW/s",
        "polarity": "higher",
        "regular": (11.0, 16.5),
        "elite": (16.5, 25.0),
        "female_regular": (8.8, 13.2),
        "female_elite": (13.2, 20.0),
        "source": "体重归一化快速发力率竞技线（同设备横向参考）：男 11.0/16.5，女 8.8/13.2 BW/s",
    },
    {
        "key": "mcp_w_kg",
        "domain": "elasticity",
        "domain_label": "三、弹性借力与快速反弹转化",
        "label": "向心峰值机械功率 CMJ Peak Power",
        "plain_label": "起跳蹬伸爆发功率",
        "unit": "W/kg",
        "polarity": "higher",
        "regular": (49.0, 64.0),
        "elite": (64.0, 80.0),
        "female_regular": (38.0, 51.0),
        "female_elite": (51.0, 66.0),
        "source": "相对向心峰值功率项目线（仅实测波形计分）：男 49/64，女 38/51 W/kg",
    },
    {
        "key": "bcr",
        "domain": "elasticity",
        "domain_label": "三、弹性借力与快速反弹转化",
        "label": "高翻/深蹲爆发转化率 BCR",
        "plain_label": "高翻占深蹲重量转化比",
        "unit": "",
        "polarity": "higher",
        "regular": (0.61, 0.65),
        "elite": (0.65, 0.78),
        "source": "悬挂高翻 / 深蹲结构竞技参考：普通 ≥0.61，精英 ≥0.65",
    },
    {
        "key": "rsi_mod",
        "domain": "elasticity",
        "domain_label": "三、弹性借力与快速反弹转化",
        "label": "CMJ 修正反应指数 mRSI",
        "plain_label": "原地起跳快慢效率",
        "unit": "m/s",
        "polarity": "higher",
        "regular": (0.48, 0.68),
        "elite": (0.68, 0.92),
        "female_regular": (0.37, 0.53),
        "female_elite": (0.53, 0.74),
        "source": "mRSI 项目线：男 0.48/0.68，女 0.37/0.53 m/s",
    },
    {
        "key": "dj30_rsi_ft",
        "domain": "elasticity",
        "domain_label": "三、弹性借力与快速反弹转化",
        "label": "30cm 跌落跳反应指数 RSI_FT",
        "plain_label": "30厘米跳下快速反弹能力",
        "unit": "",
        "polarity": "higher",
        "regular": (1.65, 2.45),
        "elite": (2.45, 3.35),
        "female_regular": (1.35, 2.02),
        "female_elite": (2.02, 2.85),
        "source": "30 cm 跌落跳 FT/CT 项目线：男 1.65/2.45，女 1.35/2.02",
    },
    {
        "key": "dj30_ct_ms",
        "domain": "elasticity",
        "domain_label": "三、弹性借力与快速反弹转化",
        "label": "30cm 跌落跳触地时间 CT",
        "plain_label": "30厘米落下脚粘地停留时间",
        "unit": "ms",
        "polarity": "lower",
        "regular": (130.0, 235.0),
        "elite": (130.0, 190.0),
        "danger": 300.0,
        "source": "快速 SSC 项目线：普通 ≤235 ms，精英 ≤190 ms，>300 ms 复核策略",
    },
    {
        "key": "gamma_dj",
        "domain": "elasticity",
        "domain_label": "三、弹性借力与快速反弹转化",
        "label": "高箱抗冲击保持率 Γ (45/30cm)",
        "plain_label": "升高跳箱后的反弹保持比例",
        "unit": "",
        "polarity": "higher",
        "regular": (0.90, 0.98),
        "elite": (0.98, 1.15),
        "danger": 0.80,
        "source": "高低箱抗离心屈服竞技参考：普通 ≥0.90，精英 ≥0.98，<0.80 锁箱复核",
    },
    {
        "key": "sdi_10_pct",
        "domain": "elasticity",
        "domain_label": "三、弹性借力与快速反弹转化",
        "label": "连续十跳叉腰刚度衰减率 SDI₁₀",
        "plain_label": "连跳10次后半程掉劲幅度",
        "unit": "%",
        "polarity": "lower",
        "regular": (0.0, 16.0),
        "elite": (0.0, 10.5),
        "danger": 25.0,
        "source": "连续十跳刚度衰减项目线：精英 ≤10.5%，普通 ≤16%，>25% 重点复核",
    },
]

TIER_SPEC_MAP: dict[str, dict[str, Any]] = {spec["key"]: spec for spec in TIER_SPECS}

# Published cohort comparisons. The choice of P25/P75 as the two graph anchors
# is local. Neither quartile is an official VALD "elite" classification.
VALD_FOOTBALL_QUARTILES = {
    "NFL": {"cmj": (36.3, 49.1), "sj": (33.3, 45.8), "eur": (1.00, 1.16)},
    "NCAA": {"cmj": (36.5, 45.7), "sj": (33.2, 42.7), "eur": (1.03, 1.19)},
}
VALD_NFL_POWER_QUARTILES = (57.0, 73.0)  # W/kg, Table 1 of What Are Norms?
VALD_TEAM_ISOMETRIC_RANGES = {
    "hip": {"male": (2.2, 2.5), "female": (1.95, 2.15)},  # × starting support weight
    "ankle": {"male": (3.1, 3.3), "female": (2.75, 2.9)},  # × body weight
}

# Project Isometric & Rebound Targets for Athlete Overview Radar (Single Source of Truth)
OVERVIEW_ISO_SPECS: dict[str, dict[str, Any]] = {
    "pogo_rsi_jh": {
        "male": (0.95, 1.38),
        "female": (0.72, 1.06),
        "source": "自由直腿跳反应力量（JH/CT）竞技示意线（男 0.95/1.38，女 0.72/1.06 m/s）",
    },
    "hip_xsw": {
        "male": (2.36, 2.72),
        "female": (2.08, 2.36),
        "source": "髋伸项目线，按桥式起始支撑力 ×SW 换算至 BW",
    },
    "ankle_standing_bw": {
        "male": (3.25, 3.55),
        "female": (2.85, 3.10),
        "source": "站姿踝推项目线（男 3.25/3.55，女 2.85/3.10 BW）",
    },
    "ankle_seated_bw": {
        "male": (1.75, 2.05),
        "female": (1.68, 1.95),
        "source": "坐姿 90° 踝推竞技参考（男 1.75/2.05，女 1.68/1.95 BW，与站姿分开比较）",
    },
    "ash_i_n": {
        "male": (118.0, 145.0),
        "female": (82.0, 106.0),
        "source": "ASH-I 单臂净峰值力绘图示例（男 118/145 N，女 82/106 N，未校准前作示意）",
    },
    "ash_i_n_kg": {
        "male": (1.60, 2.05),
        "female": (1.28, 1.65),
        "source": "ASH-I 相对体重项目线（男 1.60/2.05，女 1.28/1.65 N/kg）",
    },
    "cmj_pf_bw": {
        "male": (2.55, 2.95),
        "female": (2.25, 2.60),
        "source": "CMJ 起跳相对峰值力项目线（含 1 BW 体重：男 2.55/2.95，女 2.25/2.60 BW）",
    },
    "imtp_rfd_100_kg": {
        "male": (42.0, 68.0),
        "female": (32.0, 52.0),
        "source": "IMTP 0–100 ms 相对体重发力率参考（项目线：男 42/68，女 32/52 N/s/kg）",
    },
    "imtp_rfd_150_kg": {
        "male": (48.0, 74.0),
        "female": (36.0, 56.0),
        "source": "IMTP 0–150 ms 相对体重发力率参考（专项爆发参考：男 48/74，女 36/56 N/s/kg）",
    },
    "imtp_rfd_200_kg": {
        "male": (52.0, 78.0),
        "female": (40.0, 60.0),
        "source": "IMTP 0–200 ms 相对体重发力率参考（中短时窗爆发参考：男 52/78，女 40/60 N/s/kg）",
    },
    "imtp_rfd_250_kg": {
        "male": (50.0, 75.0),
        "female": (38.0, 58.0),
        "source": "IMTP 0–250 ms 相对体重发力率参考（启动力量窗口参考：男 50/75，女 38/58 N/s/kg）",
    },
    "cmj_con_rfd_100_kg": {
        "male": (60.0, 95.0),
        "female": (45.0, 72.0),
        "source": "CMJ 向心推进前 100 ms 相对发力率参考（纯向心起动观察：男 60/95，女 45/72 N/s/kg）",
    },
    "cmj_ecc_rfd_100_kg": {
        "male": (80.0, 137.0),
        "female": (60.0, 105.0),
        "source": "项目参考线（待校准）：CMJ 离心制动前 100 ms 相对发力率（男 80/137，女 60/105 N/s/kg）",
    },
    "cmj_edrfd_kg": {
        "male": (80.0, 137.0),
        "female": (60.0, 105.0),
        "source": "项目参考线（待校准）：CMJ 制动阶段平均发力率 EDRFD 整段斜率（男 80/137，女 60/105 N/s/kg，与固定 100 ms 分列）",
    },
}


_MALE_ALIASES = frozenset({"male", "m", "man", "men", "boy", "boys", "男", "男性", "男生", "男子"})
_FEMALE_ALIASES = frozenset({"female", "f", "w", "woman", "women", "girl", "girls", "女", "女性", "女生", "女子"})
_UNKNOWN_ALIASES = frozenset({
    "", "unknown", "unspecified", "unrecorded", "u", "na", "n/a", "none", "null", "-", "—",
    "未知", "未填", "未注明", "不详", "待补", "待确认",
})


def normalize_sex(sex: Any = None) -> str:
    """
    Canonicalize sex input into {'male', 'female', 'unknown'}.
    - Omitted / None / empty / explicit unknown -> 'unknown' (NEVER silently defaults to 'male'!)
    - Valid Chinese/English aliases -> 'male' or 'female'
    - Invalid non-empty values or non-string types -> raises ValueError
    """
    if sex is None:
        return "unknown"
    if isinstance(sex, bool) or not isinstance(sex, str):
        raise ValueError(f"无法识别性别字段 {sex!r}，请填写 male / female / unknown（男 / 女 / 未知）。")
    raw = sex.strip().lower()
    if raw in _UNKNOWN_ALIASES:
        return "unknown"
    if raw in _FEMALE_ALIASES or raw.startswith("女"):
        return "female"
    if raw in _MALE_ALIASES or raw.startswith("男"):
        return "male"
    raise ValueError(f"无法识别性别字段 {sex!r}，请填写 male / female / unknown（男 / 女 / 未知）。")


def is_sex_dependent_spec(key: str) -> bool:
    """Return True if TIER_SPECS entry requires confirmed biological/competitive sex stratification."""
    spec = TIER_SPEC_MAP.get(key, {})
    return ("female_regular" in spec) or ("female_elite" in spec)


def get_tier_spec(key: str, sex: Any = None) -> dict[str, Any]:
    """Return resolved sex-specific tier bounds for any metric key in TIER_SPECS."""
    spec = TIER_SPEC_MAP[key]
    sex_canon = normalize_sex(sex)
    sex_dep = is_sex_dependent_spec(key)
    if sex_canon == "unknown" and sex_dep:
        return {
            **spec,
            "sex": "unknown",
            "sex_dependent": True,
            "ungraded_missing_sex": True,
            "regular": tuple(spec["regular"]),
            "elite": tuple(spec["elite"]),
        }
    is_female = sex_canon == "female"
    reg = spec["female_regular"] if (is_female and "female_regular" in spec) else spec["regular"]
    eli = spec["female_elite"] if (is_female and "female_elite" in spec) else spec["elite"]
    return {
        **spec,
        "sex": sex_canon,
        "sex_dependent": sex_dep,
        "ungraded_missing_sex": False,
        "regular": tuple(reg),
        "elite": tuple(eli),
    }


def get_tier_pair(key: str, sex: Any = "male") -> tuple[float, float]:
    """Return (regular_cutoff, elite_cutoff) scalar pair for higher/lower metrics."""
    spec = get_tier_spec(key, sex)
    if spec["polarity"] == "lower":
        return float(spec["regular"][1]), float(spec["elite"][1])
    return float(spec["regular"][0]), float(spec["elite"][0])


def dj30_rsi_jh_limits(ct_s: float | None = None, sex: Any = "male") -> list[float]:
    """
    Exact kinematic conversion from unified DJ30 RSI_FT (FT/CT) to RSI_JH (H_m / CT_s):
      RSI_JH = (g / 8) * RSI_FT^2 * CT_s
    Use only for flight-time-derived height. Missing CT yields illustrative anchors.
    When CT is unavailable, uses reference CT = 0.21 s (Regular) and 0.185 s (Elite).
    """
    ft_reg, ft_eli = get_tier_pair("dj30_rsi_ft", sex)
    factor = G_ACCEL / 8.0
    if ct_s is not None and ct_s > 0:
        return [
            round(factor * (ft_reg ** 2) * ct_s, 2),
            round(factor * (ft_eli ** 2) * ct_s, 2),
        ]
    return [
        round(factor * (ft_reg ** 2) * 0.21, 2),
        round(factor * (ft_eli ** 2) * 0.185, 2),
    ]

FIELDS = {
    **{k: f"{v[0]} ({v[1]})" for k, v in NBA.items() if k not in ("rsi_mod", "cmj_asym_ecc")},
    "cmj_epf_bw": "离心峰值力 EPF (BW)",
    "cmj_ecc_mean_force_n": "离心平均力 (N)",
    "cmj_ecc_range_stiffness_n_m": "CMJ 离心力极差刚度（项目原口径 N/m）",
    "cmj_vald_stiffness_n_m": "CMJ 垂直刚度（VALD v2.0 口径 N/m）",
    "cmj_stiffness_vendor_reported": "CMJ 刚度（厂商报告原值 N/m）",
    "cmj_braking_net_ns": "制动净冲量 (N·s)",
    "cmj_p1_ns": "前半程 P1 (N·s)", "cmj_p2_ns": "后半程 P2 (N·s)",
    "quartile_p1_median_ns": "同档 P1 中位数 (N·s)", "quartile_p2_median_ns": "同档 P2 中位数 (N·s)",
    "baseline_rsi_mod": "个人基线 mRSI (m/s)", "baseline_asym_pct": "个人基线制动不对称 (%)",
    "floor_clean_kg": "地面高翻 (kg)", "calf_iso_bw": "坐姿等长提踵 (BW)",
    "keiser_squat_w_kg": "Keiser 深蹲 (W/kg)", "keiser_calf_w_kg": "Keiser 坐姿提踵 (W/kg)",
    "straight10_rsi_jh": "十次直腿跳 H/CT (m/s)", "dj45_rsi_jh": "45 cm DJ H/CT (m/s)",
    "straight10_rsi_ft": "直膝连续跳 FT/CT", "straight10_stiffness_n_m": "主动刚度 (N/m)",
    "hop10_asym_pct": "连续十跳左右支撑差 (%)",
    "dj30_asym_pct": "30cm 跌落跳触地左右差 (%)",
    "sl_cmj_l_h_cm": "左腿单脚反向跳高度 (cm)",
    "sl_cmj_r_h_cm": "右腿单脚反向跳高度 (cm)",
    "imtp_start_n": "IMTP 发力起点总力 (N)", "imtp_f50_n": "IMTP 50 ms 总力 (N)",
    "imtp_f150_n": "IMTP 150 ms 总力 (N)", "imtp_f200_n": "IMTP 200 ms 总力 (N)",
    "imtp_rfd_100": "IMTP 0–100 ms RFD (N/s)", "imtp_f100_n": "IMTP 100 ms 力 (N)",
    "imtp_rfd_150": "IMTP 0–150 ms RFD (N/s)", "imtp_rfd_200": "IMTP 0–200 ms RFD (N/s)",
    "imtp_rfd_250": "IMTP 0–250 ms RFD (N/s)",
    "imtp_f250_n": "IMTP 250 ms 力 (N)", "sj_rfd": "SJ 峰值 RFD (N/s)",
    "cmj_con_rfd_100_n_s": "CMJ 向心 0–100 ms RFD (N/s)",
    "cmj_ecc_rfd_100_n_s": "CMJ 离心制动 0–100 ms RFD (N/s)",
    "run_vertical_pf_bw": "跑姿等长蹬伸 (BW)", "run_vertical_rfd50": "跑姿蹬伸 50 ms RFD (N/s)",
    "run_horizontal_pf_bw": "跑姿等长伸髋 (BW)",
    "cmj_asym_power": "CMJ 蹬伸峰值功率左右差 (%)",
    "cmja_h_cm": "摆臂反向跳高度 (cm)",
    "arm_swing_gain_cm": "摆臂增高 (cm)",
    "arm_swing_gain_pct": "摆臂增益率 (%)",
    "eur_ft_ref": "腾空法参考借力比",
    "sj_ref_h_cm": "静蹲跳参考高度 (cm)",
    "sl_cmj_lsi_pct": "单腿跳高对称指数 LSI (%)",
    "tts_l_ms": "左脚落地稳定时间 (ms)",
    "tts_r_ms": "右脚落地稳定时间 (ms)",
}
EXTRA = set(FIELDS) - {"dj45_rsi_jh", "imtp_f100_n", "imtp_f250_n", "sj_rfd"}


def extra_inputs(raw, pick):
    values = {k: pick(k) for k in EXTRA}
    if values.get("hop10_asym_pct") is None:
        values["hop10_asym_pct"] = pick("hop_asym_pct", "contact_asym_pct")
    for key in ("cmj_depth_cm", "cmj_ecc_peak_velocity_m_s", "cmj_ecc_peak_power_w_kg"):
        if values[key] is not None:
            values[key] = abs(values[key])
    values["cmj_h_imp_cm"] = pick("cmj_h_imp_cm")
    values["cmj_fv0_n"] = pick("cmj_fv0_n")
    values["cmj_braking_net_ns"] = pick("cmj_braking_net_ns", "braking_impulse_ns")
    values["cmj_con_impulse_ns"] = pick("cmj_con_impulse_ns", "propulsive_impulse_ns")
    if values.get("cmj_ecc_range_stiffness_n_m") is None and values.get("cmj_stiffness_n_m") is not None:
        values["cmj_ecc_range_stiffness_n_m"] = values["cmj_stiffness_n_m"]
    elif values.get("cmj_stiffness_n_m") is None and values.get("cmj_ecc_range_stiffness_n_m") is not None:
        values["cmj_stiffness_n_m"] = values["cmj_ecc_range_stiffness_n_m"]
    raw_proto = raw.get("cmj_protocol")
    raw_proto_s = str(raw_proto).strip().lower() if raw_proto not in (None, "") else ""
    if raw_proto_s in ("unspecified", "unknown"):
        values["cmj_protocol"] = "unspecified"
        values["cmj_protocol_explicit"] = False
    elif raw_proto_s:
        values["cmj_protocol"] = raw_proto_s
        values["cmj_protocol_explicit"] = bool(raw.get("cmj_protocol_explicit", True))
    else:
        values["cmj_protocol"] = "akimbo"
        values["cmj_protocol_explicit"] = False
    values["cmj_height_method"] = str(raw.get("cmj_height_method") or "unspecified").strip().lower()
    values["sj_height_method"] = str(raw.get("sj_height_method") or "unspecified").strip().lower()
    values["sj_qc_status"] = str(raw.get("sj_qc_status") or "").strip().lower()
    values["tts_qc_status"] = str(raw.get("tts_qc_status") or "").strip().lower()
    values["score_origin"] = str(raw.get("score_origin") or "").strip().lower()
    values["cmj_trial_index"] = raw.get("cmj_trial_index")
    values["sj_trial_index"] = raw.get("sj_trial_index")
    values["external_load_kg"] = pick("external_load_kg")
    values["mass_basis"] = str(raw.get("mass_basis") or "").strip().lower()
    values["force_caliber"] = str(raw.get("force_caliber") or "").strip().lower()
    values["box_height_cm"] = pick("box_height_cm")
    values["device_model"] = str(raw.get("device_model") or raw.get("device") or "").strip()
    values["algorithm_version"] = str(raw.get("algorithm_version") or "").strip()
    values["baseline_session"] = str(raw.get("baseline_session", "")).lower() in ("1", "true", "yes")
    values["reported_rsi_mod"] = pick("reported_rsi_mod", "cmj_rsi_mod", "rsi_mod")
    return values


def mrsi_by_method(n: dict[str, Any]) -> dict[str, float | None]:
    """Computes distinct FT and Imp-Mom mRSI values without ever cross-mixing height methods (V05)."""
    t = n.get("cmj_ttt_s")
    rsi_ft = None
    rsi_imp = None
    if t and t > 0:
        ft_cm = n.get("cmj_h_ft_cm")
        if ft_cm is None and n.get("cmj_height_method") == "ft" and n.get("cmj_h_m") is not None:
            ft_cm = n["cmj_h_m"] * 100.0
        if ft_cm is not None:
            rsi_ft = round((ft_cm / 100.0) / t, 10)
        imp_cm = n.get("cmj_h_imp_cm")
        if imp_cm is None and n.get("cmj_height_method") == "impulse" and n.get("cmj_h_m") is not None:
            imp_cm = n["cmj_h_m"] * 100.0
        if imp_cm is not None:
            rsi_imp = round((imp_cm / 100.0) / t, 10)
    return {
        "rsi_mod": mrsi(n),
        "rsi_mod_ft": rsi_ft,
        "rsi_mod_imp": rsi_imp,
        "reported_rsi_mod": n.get("reported_rsi_mod"),
    }


def mrsi(n):
    """Compute mRSI strictly matching the active jump-height method so displayed H / TTT == mRSI."""
    t = n.get("cmj_ttt_s")
    method = n.get("cmj_height_method", "unspecified")
    if t:
        h_m_active = n.get("cmj_h_m")
        if method == "impulse":
            imp_cm = n.get("cmj_h_imp_cm")
            if imp_cm is not None and (h_m_active is None or abs(h_m_active * 100.0 - imp_cm) <= 0.15):
                h_m = imp_cm / 100.0
            else:
                h_m = h_m_active
            if h_m is not None:
                return round(h_m / t, 10)
        elif method == "ft":
            ft_cm = n.get("cmj_h_ft_cm")
            if ft_cm is not None and (h_m_active is None or abs(h_m_active * 100.0 - ft_cm) <= 0.15):
                h_m = ft_cm / 100.0
            else:
                h_m = h_m_active
            if h_m is not None:
                return round(h_m / t, 10)
        else:
            if h_m_active is not None:
                return round(h_m_active / t, 10)
            if n.get("cmj_h_ft_cm") is not None:
                return round(n["cmj_h_ft_cm"] / 100.0 / t, 10)
    if n.get("reported_rsi_mod") is not None:
        return n["reported_rsi_mod"]
    return None


def validate(norm):
    errors = []
    for k in ("baseline_rsi_mod", "reported_rsi_mod", "cmj_h_m", "cmj_h_ft_cm", "cmj_ttt_s",
              "cmj_epf_bw", "cmj_peak_power_w_kg", "dj30_ct_s", "dj45_ct_s", "sj_h_m", "imtp_pf_n",
              "straight10_rsi_ft", "straight10_stiffness_n_m", "dj45_rsi_jh", "dj45_rsi_ft", "dj30_rsi_ft",
              "sq_1rm", "dl_1rm", "pc_1rm", "floor_clean_kg", "cmj_h_imp_cm", "sl_cmj_l_h_cm", "sl_cmj_r_h_cm",
              "sldj_l_h_m", "sldj_r_h_m", "sldj_l_ct_s", "sldj_r_ct_s", "sldj_l_ft_s", "sldj_r_ft_s",
              "tts_30_s", "land_pf_bw", "dj30_h_m", "dj45_h_m", "dj30_ft_s", "dj45_ft_s", "dj30_rsi_jh",
              "dj20_ct_s", "dj60_ct_s", "dj20_rsi_ft", "dj60_rsi_ft",
              "cmja_h_cm", "eur_ft_ref", "sj_ref_h_cm", "sl_cmj_lsi_pct", "tts_l_ms", "tts_r_ms"):
        if norm.get(k) is not None and norm[k] <= 0:
            errors.append({"code": "GATE_NONPOSITIVE", "field": k, "message": f"{k} 必须为正数"})
    # Input unit guardrails only. These limits never assign a performance grade.
    for keys, limit, unit in (
        (("cmj_h_m", "sj_h_m", "sldj_l_h_m", "sldj_r_h_m", "dj30_h_m", "dj45_h_m"), 2.5, "米"),
        (("cmj_h_ft_cm", "cmj_h_imp_cm", "sl_cmj_l_h_cm", "sl_cmj_r_h_cm", "cmja_h_cm", "sj_ref_h_cm"), 250, "厘米"),
        (("cmj_ttt_s", "sldj_l_ct_s", "sldj_r_ct_s", "dj30_ct_s", "dj45_ct_s", "dj20_ct_s", "dj60_ct_s"), 5, "秒"),
        (("tts_30_s",), 15, "秒"),
        (("sq_1rm", "dl_1rm", "pc_1rm", "floor_clean_kg"), 1000, "公斤"),
    ):
        for key in keys:
            value = norm.get(key)
            if value is not None and value > limit:
                errors.append({"code": "GATE_UNIT", "field": key,
                               "message": f"{key} 换算后为 {value:g} {unit}，请核对单位和小数点。"})
    for k in ("cmj_asym_ecc", "cmj_asym_con", "cmj_asym_power", "baseline_asym_pct", "hop10_asym_pct", "dj30_asym_pct",
              "tts_asym", "sl_asym_override"):
        if norm.get(k) is not None and abs(norm[k]) > 100:
            errors.append({"code": "GATE_ASYM", "field": k, "message": "侧差请按百分数输入，幅值不超过 100。"})
    for key in ("cmj_ttt_s", "dj30_ct_s", "dj45_ct_s", "sldj_l_ct_s", "sldj_r_ct_s", "tts_30_s"):
        value = norm.get(key)
        if value is not None and 0 < value < .01:
            errors.append({"code": "GATE_TIME_UNIT", "field": key,
                           "message": f"{key} 小于 10 毫秒，请检查是否把秒数填入了毫秒栏。"})
    if (norm.get("imtp_pf_bw") or 0) > 20:
        errors.append({"code": "GATE_FORCE_UNIT", "field": "imtp_pf_bw",
                       "message": "峰值拉力超过 20 倍体重，请检查是否将牛顿数填入了体重倍数栏。"})
    if norm.get("cmj_protocol") not in ("akimbo", "arms", "single", "unspecified"):
        errors.append({"code": "GATE_PROTOCOL", "field": "cmj_protocol", "message": "请核对叉腰、摆臂、单脚跳或未注明测试方式。"})
    if norm.get("cmj_height_method") not in ("ft", "impulse", "unspecified"):
        errors.append({"code": "GATE_METHOD", "field": "cmj_height_method", "message": "请选择 ft、impulse 或 unspecified。"})
    if norm.get("sj_height_method", "unspecified") not in ("ft", "impulse", "unspecified"):
        errors.append({"code": "GATE_METHOD", "field": "sj_height_method", "message": "SJ 测高方法须为 ft、impulse 或 unspecified。"})
    for key in ("dj30", "dj45"):
        ct, ft, h = (norm.get(f"{key}_{suffix}") for suffix in ("ct_s", "ft_s", "h_m"))
        for suffix, value in (("rsi_ft", ft), ("rsi_jh", h)):
            reported = norm.get(f"{key}_{suffix}")
            if ct and value and reported and not math.isclose(value / ct, reported, rel_tol=.02, abs_tol=.01):
                errors.append({"code": "GATE_RSI_CONFLICT", "field": f"{key}_{suffix}",
                               "message": f"{key} 的 {suffix} 与已报高度或腾空时间、触地时间不一致，请检查口径。"})
    if norm.get("baseline_session") and mrsi(norm) is None:
        errors.append({"code": "GATE_BASELINE", "field": "baseline_session", "message": "基线场次需要有效 mRSI。"})
    return errors


def apply_readiness(f, result, safety, bayes, quality):
    m = f["monitoring"]
    exploratory_bayes = bool(bayes.get("exploratory_only"))
    red = not quality["passed"] or safety["veto"] or f["today"] == "WHITE"
    alerts = []
    if m["baseline"] is None:
        if not exploratory_bayes:
            red |= bool(bayes.get("triggered"))
        elif bayes.get("exploratory_triggered"):
            alerts.append("同协议近期表现出现波动提示，建议同条件复测核实")
    else:
        dj_b = bayes.get("dj30_bayes") or {}
        dj_indep_trig = bool(dj_b.get("available")) and (
            (dj_b.get("prob_pct") or 0.0) > 85.0 or (dj_b.get("z_drop") or 0.0) > 1.50
        )
        if dj_indep_trig and not exploratory_bayes:
            red = True
            result.update(volume_coeff=min(0.85 if m["flag"] == "YELLOW" else 1.0, bayes.get("volume_coeff", 0.70)),
                          intensity_coeff=min(1.0, bayes.get("intensity_coeff", 0.90)))
            alerts.append("30cm 跌落跳反应较个人近期明显下降")
        else:
            if dj_indep_trig:
                alerts.append("30cm 跌落跳反应较个人近期有所下降，建议复测核对")
            result.update(volume_coeff=.85 if m["flag"] == "YELLOW" else 1., intensity_coeff=1.)
        result.update(light="AMBER" if (safety["warning"] or dj_indep_trig) else "GREEN")
        result["coach_redlines"] = ["按个人基线跟踪", "保持测试协议一致", "结合主观状态复核"]
    if not quality["passed"]:
        alerts.append("数据校验未通过，暂停出课表")
    if safety["veto"]:
        alerts.append("暂停高冲击，复核侧差和落地")
    elif safety.get("mahalanobis_only_hidden"):
        alerts.append("多指标联合偏离参考范围，建议现场复核")
    if m["flag"] in ("REVIEW", "YELLOW", "ORANGE", "RED"):
        alerts.append(m["note"])
    if f["screen"] == "复核":
        alerts.append("制动侧差在 10%–15%，复测并跟踪")
    if m["asym_alert"]:
        alerts.append("制动侧差较基线增加超过5个百分点")
    if f["today"] in ("WHITE", "PURPLE", "PENDING"):
        alerts.append(f"CMJ {f['today_label']} · " + ("补测后再分组" if f["today"] == "PENDING" else f["actions"][0]))
    if red:
        if safety["veto"] or f["today"] == "WHITE" or not quality["passed"]:
            result.update(volume_coeff=0., intensity_coeff=0.)
        result.update(light="RED", light_label="红灯 · 暂缓高负荷")
    elif safety["warning"] or alerts or f["screen"] == "复核" or result["light"] == "AMBER":
        result.update(light="AMBER", light_label="黄灯 · 需要复核")
    else:
        result.update(light="GREEN", light_label="绿灯 · 已测项未触发限制")
    if not safety["complete"] and not red:
        alerts.append("部分风险项未测，仅按已测项判读")
    if red:
        alerts += ["今日先做同协议复测", "教练复核后再调整负荷"]
    result["coach_redlines"] = (alerts + result["coach_redlines"])[:3]


def extend_metrics(d, n):
    d.update({k: n[k] for k in EXTRA | {"cmj_h_imp_cm", "cmj_fv0_n", "imtp_f100_n", "imtp_f250_n", "sj_rfd", "sj_qc_status", "tts_qc_status"}})
    mass = n["bw_kg"]
    bw_n = n["bw_n"]
    if n["floor_clean_kg"]:
        d["floor_clean_rel"] = round(n["floor_clean_kg"] / mass, 8)
    start = n["imtp_start_n"] if n["imtp_start_n"] is not None else bw_n
    for w_ms, f_key, rfd_key in (
        (100, "imtp_f100_n", "imtp_rfd_100"),
        (150, "imtp_f150_n", "imtp_rfd_150"),
        (200, "imtp_f200_n", "imtp_rfd_200"),
        (250, "imtp_f250_n", "imtp_rfd_250"),
    ):
        if d.get(f_key) is not None and d.get(rfd_key) is None:
            d[rfd_key] = (d[f_key] - start) / (w_ms / 1000.0)
        d[f"{rfd_key}_kg"] = (
            round(d[rfd_key] / mass, 10)
            if (d.get(rfd_key) is not None and mass > 0 and not d.get("imtp_is_proxy"))
            else None
        )
    d["cmj_con_rfd_100_kg"] = (
        round(d["cmj_con_rfd_100_n_s"] / mass, 10)
        if (d.get("cmj_con_rfd_100_n_s") is not None and mass > 0)
        else None
    )
    # Strictly separate fixed 0–100 ms braking RFD from full-braking-phase average deceleration slope (cmj_edrfd_n_s_kg)!
    if d.get("cmj_ecc_rfd_100_n_s") is not None and mass > 0:
        d["cmj_ecc_rfd_100_kg"] = round(d["cmj_ecc_rfd_100_n_s"] / mass, 10)
        d["cmj_ecc_rfd_source"] = "braking_100ms"
    else:
        d["cmj_ecc_rfd_100_kg"] = None
        d["cmj_ecc_rfd_source"] = None
    if d.get("cmj_edrfd_n_s_kg") is not None:
        d["cmj_edrfd_n_s_kg"] = round(float(d["cmj_edrfd_n_s_kg"]), 10)
    if n["cmj_fv0_n"] is not None:
        d["cmj_fv0_n_kg"] = n["cmj_fv0_n"] / mass
    elif n["cmj_fv0_n_kg"] is not None:
        d["cmj_fv0_n"] = n["cmj_fv0_n_kg"] * mass
    p1, p2 = n["cmj_p1_ns"], n["cmj_p2_ns"]
    if p1 is not None and p2 is not None and d["cmj_con_impulse_ns"] is None:
        d["cmj_con_impulse_ns"] = round(p1 + p2, 8)
    d["cmj_p1_p2"] = p1 / p2 if p1 is not None and p2 else None

    # Additional unified key indicators for Two-Tier (Regular vs Elite) & Coach Shortcoming Engine
    rfd_bw_s = None
    if d.get("rfd_peak") is not None and bw_n:
        rfd_bw_s = round(d["rfd_peak"] / bw_n, 2)
    elif d.get("imtp_rfd_100") is not None and bw_n:
        rfd_bw_s = round(d["imtp_rfd_100"] / bw_n, 2)
    d["rfd_bw_s"] = rfd_bw_s

    rfdi_pct = None
    if d.get("eta_250") is not None and not d.get("imtp_is_proxy"):
        rfdi_pct = round(float(d["eta_250"]), 1)
    d["rfdi_pct"] = rfdi_pct

    mcp_w_kg = d.get("cmj_peak_power_w_kg")
    mcp_is_est = False
    if mcp_w_kg is None and d.get("cmj_pf_bw") and d.get("cmj_h_cm"):
        v_to = math.sqrt(max(0.0, 2.0 * G_ACCEL * (d["cmj_h_cm"] / 100.0)))
        mcp_w_kg = round(0.55 * d["cmj_pf_bw"] * G_ACCEL * v_to, 1)
        mcp_is_est = True
    d["mcp_w_kg"] = mcp_w_kg
    d["mcp_is_est"] = mcp_is_est

    sl_l = n.get("sl_cmj_l_h_cm")
    sl_r = n.get("sl_cmj_r_h_cm")
    if sl_l and sl_r and max(sl_l, sl_r) > 0:
        d["sl_cmj_asym_pct"] = round(abs(sl_l - sl_r) / max(sl_l, sl_r) * 100.0, 10)
        d["sl_cmj_signed_pct"] = round((sl_l - sl_r) / max(sl_l, sl_r) * 100.0, 2)
        d["sl_cmj_bilateral_asym_pct"] = d["sl_cmj_asym_pct"]
        if d.get("sl_cmj_lsi_pct") is None:
            d["sl_cmj_lsi_pct"] = round(min(sl_l, sl_r) / max(sl_l, sl_r) * 100.0, 2)
        if n["cmj_protocol"] == "akimbo" and (n.get("cmj_h_m") or 0) > 0:
            bilateral = n["cmj_h_m"] * 100
            d["sl_dl_ratio"] = round(min(sl_l, sl_r) / bilateral, 10)
            d["sl_l_dl_ratio"] = round(sl_l / bilateral, 3)
            d["sl_r_dl_ratio"] = round(sl_r / bilateral, 3)
        else:
            d["sl_dl_ratio"] = d["sl_l_dl_ratio"] = d["sl_r_dl_ratio"] = None
    else:
        d["sl_cmj_asym_pct"] = d["sl_cmj_signed_pct"] = d["sl_dl_ratio"] = None
        d["sl_cmj_bilateral_asym_pct"] = None
        d["sl_l_dl_ratio"] = d["sl_r_dl_ratio"] = None
    if d.get("cmja_h_cm") is not None and d.get("cmj_h_cm") is not None and d["cmj_h_cm"] > 0 and n["cmj_protocol"] == "akimbo":
        if d.get("arm_swing_gain_cm") is None:
            d["arm_swing_gain_cm"] = round(d["cmja_h_cm"] - d["cmj_h_cm"], 2)
        if d.get("arm_swing_gain_pct") is None:
            d["arm_swing_gain_pct"] = round((d["cmja_h_cm"] - d["cmj_h_cm"]) / d["cmj_h_cm"] * 100.0, 2)


def _extract_tier_value(d: dict[str, Any], key: str) -> float | None:
    if key == "cmj_asym_ecc_abs":
        return abs(float(d["cmj_asym_ecc"])) if d.get("cmj_asym_ecc") is not None else None
    if key == "cmj_asym_con_abs":
        return abs(float(d["cmj_asym_con"])) if d.get("cmj_asym_con") is not None else None
    if key == "tts_asym_abs":
        return abs(float(d["tts_asym"])) if d.get("tts_asym") is not None else None
    if key == "hop10_asym_abs":
        return abs(float(d["hop10_asym_pct"])) if d.get("hop10_asym_pct") is not None else None
    if key == "dj30_asym_abs":
        return abs(float(d["dj30_asym_pct"])) if d.get("dj30_asym_pct") is not None else None
    if key == "imtp_rel_measured":
        return None if d.get("imtp_is_proxy") else d.get("imtp_rel")
    if key == "dsi_measured":
        return None if d.get("imtp_is_proxy") else d.get("dsi")
    return d.get(key)


def _fmt_range(lo: float, hi: float, unit: str, polarity: str, is_elite: bool = False) -> str:
    u = f" {unit}" if unit else ""
    if polarity == "lower":
        return f"≤{hi:g}{u}"
    if polarity == "higher" and is_elite:
        return f"≥{lo:g}{u}（参考 {lo:g}–{hi:g}）"
    return f"{lo:g}–{hi:g}{u}"


def evaluate_tier_benchmarks(d: dict[str, Any], sex: str = "male") -> list[dict[str, Any]]:
    """
    Evaluates project indicators against explicit sex-stratified
    Regular (普通组) and Elite (精英组) bands on raw unrounded values.
    Estimated peak power (`mcp_is_est`) is reported transparently but excluded from official grading.
    """
    out: list[dict[str, Any]] = []
    sex_canon = normalize_sex(sex)
    for raw_spec in TIER_SPECS:
        spec = get_tier_spec(raw_spec["key"], sex_canon)
        val = _extract_tier_value(d, spec["key"])
        sex_dep = bool(spec.get("sex_dependent"))
        missing_sex_block = (sex_canon == "unknown") and sex_dep
        reg_lo, reg_hi = float(spec["regular"][0]), float(spec["regular"][1])
        eli_lo, eli_hi = float(spec["elite"][0]), float(spec["elite"][1])
        pol = spec["polarity"]
        is_estimated_mcp = (spec["key"] == "mcp_w_kg") and bool(d.get("mcp_is_est"))
        is_unverified_eur = (spec["key"] == "eur") and (val is None) and (
            d.get("eur_legacy_ref") is not None or d.get("eur_device_raw_ref") is not None
        )

        grade = "unmeasured"
        grade_label = "未测"
        meets_regular = None
        meets_elite = None

        if val is not None and is_estimated_mcp:
            grade = "estimated"
            grade_label = "仅估算（不计分档）"
        elif val is not None and missing_sex_block:
            grade = "ungraded_missing_sex"
            grade_label = "未分级，需补充性别资料"
        elif is_unverified_eur:
            grade = "ungraded_method_or_qc"
            grade_label = (
                "待人工复核（设备与波形质控冲突）"
                if d.get("eur_device_raw_ref") is not None
                else "未分级（测高方法未注明，仅供参考）"
            )
        elif val is not None:
            if pol == "higher":
                danger = spec.get("danger")
                meets_regular = val >= reg_lo
                meets_elite = val >= eli_lo
                if val >= eli_lo:
                    grade, grade_label = "elite", "达精英组"
                elif val >= reg_lo:
                    grade, grade_label = "regular", "达普通组"
                elif danger is not None and val < danger:
                    grade, grade_label = "severe", "显著偏低"
                else:
                    grade, grade_label = "below_regular", "低于普通组"
            elif pol == "lower":
                danger = spec.get("danger", reg_hi * 1.25)
                meets_regular = val <= reg_hi
                meets_elite = val <= eli_hi
                if val <= eli_hi:
                    grade, grade_label = "elite", "达精英组"
                elif val <= reg_hi:
                    grade, grade_label = "regular", "达普通组"
                elif val <= danger:
                    grade, grade_label = "below_regular", "超出普通组"
                else:
                    grade, grade_label = "severe", "显著超标"
            else:  # window (balanced ratio — e.g. EUR, DSI; NOT higher-is-better)
                meets_regular = reg_lo <= val <= reg_hi
                meets_elite = eli_lo <= val <= eli_hi
                if spec["key"] == "dsi_measured":
                    meets_elite = None
                    grade = "regular" if meets_regular else ("above_window" if val > reg_hi else "below_regular")
                    grade_label = "方向参考区间内" if meets_regular else ("高于方向参考区间" if val > reg_hi else "低于方向参考区间")
                elif val < reg_lo:
                    grade, grade_label = "below_regular", "偏低（低于平衡区）"
                elif val > reg_hi:
                    grade, grade_label = "above_window", "偏高（超出平衡区）"
                elif eli_lo <= val <= eli_hi:
                    grade, grade_label = "elite", "理想平衡区"
                else:
                    grade, grade_label = "regular", "合理平衡区"

        label = spec["label"]
        if is_estimated_mcp and val is not None:
            label += "（力-速估算）"

        # V08: Explicit reference-layer provenance & limitation labeling on every tier benchmark item.
        limitation_notes: list[str] = []
        if missing_sex_block:
            limitation_notes.append("性别未知：仅保留实测读数，不按男女参考线分档")
        if is_estimated_mcp:
            limitation_notes.append("由力-速公式估算：不计入正式分档")
        if is_unverified_eur:
            limitation_notes.append("测高方法未注明或波形质控冲突：暂停正式比值判级")
        ref_layer = "published_adapted_norm" if spec["key"] == "dsi_measured" else "coach_target"
        ref_layer_label = "VALD 综述中的训练方向区间" if ref_layer == "published_adapted_norm" else "教练目标（项目参考线，待校准）"
        out.append({
            "key": spec["key"],
            "domain": spec["domain"],
            "domain_label": spec["domain_label"],
            "label": label,
            "plain_label": spec["plain_label"],
            "unit": spec["unit"],
            "polarity": pol,
            "sex": sex_canon,
            "sex_dependent": sex_dep,
            "estimated": is_estimated_mcp,
            "value": float(val) if val is not None else None,
            "regular_bounds": None if missing_sex_block else [reg_lo, reg_hi],
            "elite_bounds": None if missing_sex_block else [eli_lo, eli_hi],
            "danger_bound": None if missing_sex_block else spec.get("danger"),
            "regular_range": "待补性别资料" if missing_sex_block else _fmt_range(reg_lo, reg_hi, spec["unit"], pol, is_elite=False),
            "elite_range": "待补性别资料" if missing_sex_block else _fmt_range(eli_lo, eli_hi, spec["unit"], pol, is_elite=True),
            "meets_regular": meets_regular,
            "meets_elite": meets_elite,
            "grade": grade,
            "grade_label": grade_label,
            "source": spec["source"],
            "reference_layer": ref_layer,
            "reference_layer_label": ref_layer_label,
            "calibrated": False,
            "drives_mandatory_load_change": False,
            "drives_health_label": False,
            "limitations": limitation_notes,
        })
    return out


def _row(key, name, unit, value, ref, label, source, *, reference_layer="coach_target"):
    layer_labels = {
        "personal_baseline": "个人基线",
        "team_percentile": "队内分位",
        "published_adapted_norm": "公开适配常模",
        "coach_target": "教练目标",
        "demo_only": "演示/示意",
    }
    if "个人" in str(source):
        reference_layer = "personal_baseline"
    elif "Sports 2021" in str(source) or "图 3–6" in str(source) or "VALD 官方" in str(source):
        reference_layer = "published_adapted_norm"
    elif "图 1" in str(source) or "图 2" in str(source) or "图 6" in str(source):
        reference_layer = "demo_only"
    return dict(
        key=key, label=name, unit=unit, value=value, reference=ref,
        result=label if value is not None else "未测", source=source,
        reference_layer=reference_layer,
        reference_layer_label=layer_labels.get(reference_layer, "教练目标"),
        drives_mandatory_load_change=False,
    )


def _bounds(x, lo, hi):
    return "未测" if x is None else "偏低" if x < lo else "偏高" if x > hi else "区间内"


def _rsi(x):
    if x is None:
        return "未测"
    return ("低" if x < 1.5 else "中等" if x < 2 else "良好" if x < 2.5
            else "很高" if x <= 3 else "最高档")


def reference_rows(d, pos, eligible):
    rows = []
    dsi_lo, dsi_hi = get_tier_spec("dsi_measured")["regular"]
    eur_lo, eur_hi = get_tier_spec("eur")["regular"]
    for key, label, lo, hi, src in (
        ("dsi", "动态力量指数 DSI", dsi_lo, dsi_hi, "VALD 官方 DSI 窗口"),
        ("eur", "离心利用率 EUR", eur_lo, eur_hi, "VALD 2024/25 EUR 平衡窗口"),
    ):
        x = d[key]
        rows.append(_row(key, label, "", x, f"{lo:g}–{hi:g}", "仅代理估算" if key == "dsi" and d["imtp_is_proxy"]
                         else _bounds(x, lo, hi), src))
    for key, label in (("dj30_rsi_ft", "30 cm DJ"), ("dj45_rsi_ft", "45 cm DJ"), ("rsi_10_5", "十连跳 10/5")):
        rows.append(_row(key, label + " FT/CT", "", d[key], "1.5 / 2 / 2.5 / >3", _rsi(d[key]), "图 2"))
    for key, label, unit, low, start, end, high in (
        ("straight10_rsi_ft", "直膝连续跳 FT/CT", "", 2.1, 2.2, 2.9, 2.9),
        ("straight10_stiffness_n_m", "直膝跳主动刚度", "N/m", 25000, 25000, 55000, 55250),
    ):
        x = d.get(key)
        band = "原图未分档"
        if x is not None:
            band = "差" if x < low else "一般" if start <= x <= end else "好" if x > high else band
        rows.append(_row(key, label, unit, x, f"<{low} / {start}–{end} / >{high}", band, "图 2"))
    for key, (label, unit, lo, hi) in JUMP.items():
        x = d.get(key)
        if key == "imtp_rel" and d["imtp_is_proxy"]:
            x = None
        rows.append(_row(key, label, unit, x, f"{lo}–{hi}", _bounds(x, lo, hi), "图 1 · 助跑跳样本"))
    # Sports 9(1):4, tables 3-4. Mixed collegiate athletes, first trial, not a target.
    for key, name, unit, sample in (
        ("imtp_f50_n", "IMTP 50 ms 总力", "N", "983.9 ± 374.4"),
        ("imtp_f100_n", "IMTP 100 ms 总力", "N", "1243.0 ± 539.9"),
        ("imtp_f150_n", "IMTP 150 ms 总力", "N", "1524.3 ± 678.9"),
        ("imtp_f200_n", "IMTP 200 ms 总力", "N", "1793.6 ± 775.0"),
        ("imtp_pf_n", "IMTP 总峰值力", "N", "2790.2 ± 984.6"),
        ("imtp_rfd_100", "IMTP 0–100 ms RFD", "N/s", "3586.3 ± 3140.1"),
    ):
        value = None if key == "imtp_pf_n" and d["imtp_is_proxy"] else d.get(key)
        rows.append(_row(key, name, unit, value, sample, "均值 ± SD", "Sports 2021 · 112 人"))
    for key, label, unit, distance in (
        ("imtp_rfd_100", "IMTP 0–100 ms RFD", "N/s", "0–20"),
        ("sj_h_cm", "静蹲跳高", "cm", "0–5"),
        ("sj_rfd", "SJ 峰值 RFD", "N/s", "0–5"),
        ("cmj_h_cm", "CMJ 跳高", "cm", "5–20"),
        ("run_vertical_pf_bw", "跑姿等长蹬伸", "BW", "20–60"),
        ("run_vertical_rfd50", "跑姿蹬伸 0–50 ms RFD", "N/s", "20–60"),
        ("run_horizontal_pf_bw", "跑姿等长伸髋", "BW", "40–80"),
    ):
        rows.append(_row(key, label, unit, d.get(key), f"关注 {distance} m", "纵向跟踪", "图 2 · 速度"))
    if not eligible:
        for key, (label, unit, _, _) in NBA.items():
            if d.get(key) is not None:
                rows.append(_row(key, label, unit, d[key], "同协议个人基线", "纵向跟踪", "个人"))
        return rows
    for key, (label, unit, q, cut) in NBA.items():
        x = d[key]
        ref = " / ".join(map(str, q))
        band = "未测"
        if key == "cmj_asym_ecc":
            x = abs(x) if x is not None else None
            ref = "<10 / 10–15 / >15"
            if x is not None:
                band = "通过" if x < 10 else "复核" if x <= 15 else "限制"
        elif cut:
            ref += f" · 分界 {cut[0]} / {cut[1]}"
            if x is not None:
                band = "白" if x < cut[0] else "紫" if x < cut[1] else "金"
        elif key == "cmj_depth_cm" and x is not None:
            band = "浅" if x <= q[0] else "中间段" if x <= q[2] else "偏深"
            if pos in POSITIONS and x > POSITIONS[pos][4]:
                band = "深度警示"
        elif x is not None:
            band = "<P25" if x < q[0] else "P25–P50" if x < q[1] else "P50–P75" if x < q[2] else "≥P75"
        rows.append(_row(key, label, unit, x, ref, band, "图 3–6 · 篮球"))
    contexts = [("cmj_ttt_ms", "起跳耗时", "ms", 550, 650)]
    if pos == "basketball_forward":
        contexts.append(("cmj_braking_net_ns", "制动净冲量", "N·s", 143, None))
    if pos != "basketball_center":
        contexts.append(("cmj_ecc_mean_force_n", "离心平均力", "N", 800, 1000))
    if pos in POSITIONS:
        contexts.append(("cmj_fv0_n", "零速力", "N", *((1900, 2200) if pos == "basketball_guard" else (2200, 2600))))
    for key, label, unit, lo, hi in contexts:
        x = d.get(key)
        rows.append(_row(key, label, unit, x, f"{lo}–{hi}" if hi else f"≥{lo}",
                         _bounds(x, lo, hi) if hi else "达到" if (x or 0) >= lo else "偏低", "图 6 · 辅助"))
    return rows


# A 100 ms impulse is not a substitute for the first half of the concentric phase.
PHASE_ACTIONS = {
    "前段偏低": ("保留总量，加入停顿蹲或 IMTP。", "优先练启动发力，减少末段增强式。", "采用等长拉和静态支撑，暂停增强式。"),
    "后段偏低": ("强调轻负荷跳蹲的末段伸展。", "减少大重量占比，练轻负荷快速伸展。", "只练无冲击的自重伸展，暂停反应跳。"),
    "均衡": ("逐步增加总刺激，维持前后段分配。", "关注总量和 mRSI 恢复。", "维持基础力量，不额外增加分段训练。"),
    "两段偏低": ("复查相对功率与总量。", "先提高相对力量，再考虑分段。", "先做基础负荷评估，必要时咨询专业人员。"),
}
GROUPS = {"GOLD": "金组", "PURPLE": "紫组", "WHITE": "白组", "PENDING": "待补测", "NA": "不适用"}


def phase_profile(d, n, eligible):
    total = d["cmj_con_impulse_ns"]
    p1, p2 = d["cmj_p1_ns"], d["cmj_p2_ns"]
    a, b = n["quartile_p1_median_ns"], n["quartile_p2_median_ns"]
    result = dict(quartile=None, quadrant=None, p1=p1, p2=p2, total=total, ratio=d["cmj_p1_p2"],
                  p1_median=a, p2_median=b, note="待补向心净冲量")
    if not eligible:
        result["note"] = "不套用篮球分档"
    elif total is not None:
        if not 180 <= total <= 392:
            result["note"] = "超出图 7 样本范围，不外推"
            return result
        result["quartile"] = "Q" + str(1 + sum(total >= v for v in (248, 274, 295)))
        result["note"] = "需实测 P1、P2 和当前档队内中位数"
        if None not in (a, b, p1, p2):
            if not math.isclose(p1 + p2, total, abs_tol=0.2):
                result["note"] = "P1 + P2 与总净冲量不符，请核对单位与阶段"
            else:
                result["quadrant"] = (("均衡", "后段偏低"), ("前段偏低", "两段偏低"))[p1 < a][p2 < b]
                result["note"] = f"本档中位数 {a:g} / {b:g} N·s"
    return result


def _monitor(n, d, history):
    # One row = one testing occasion. A new marked baseline resets the sequence.
    prior = [s for s in history if s.get("cmj_protocol", "akimbo") == n["cmj_protocol"]
             and s.get("cmj_height_method", "unspecified") == n["cmj_height_method"]
             and s.get("rsi_mod") is not None]
    marked = next((s for s in reversed(prior) if s.get("baseline_session")), {})
    base = n["baseline_rsi_mod"] or marked.get("rsi_mod")
    asym0 = n["baseline_asym_pct"]
    if asym0 is None:
        asym0 = marked.get("cmj_asym_ecc")
    x, asym = d["rsi_mod"], d["cmj_asym_ecc"]
    last = prior[-1]["rsi_mod"] if prior else None
    if n["baseline_session"]:
        base, asym0, last = x, asym, None

    def drop(value, ref):
        return round(100 * (1 - value / ref), 8) if ref and value is not None else None

    change, previous, acute = drop(x, base), drop(last, base), drop(x, last)
    delta = round(abs(asym) - abs(asym0), 6) if None not in (asym, asym0) else None
    flag, note = "INSUFFICIENT", "待补个人基线或当次 mRSI"
    if change is not None:
        flag, note = "NORMAL", "按个人基线监测，维持同协议复测"
        if change > 15 or (acute is not None and acute > 10):
            flag, note = "RED", "当日按白组保护，暂停高冲击并安排当日专业评估"
        elif previous is not None and min(previous, change) > 10:
            flag, note = "ORANGE", "本微周期按紫组调整，安排状态复核"
        elif previous is not None and min(previous, change) > 5:
            flag, note = "YELLOW", "训练量下调 15%–20%，48 小时内复测"
    elif acute is not None and acute > 10:
        flag, note = "RED", "相邻场次急降超过 10%，当日白组保护并复核"
    return dict(flag=flag, note=note, baseline=base, last=last, drop_pct=change, last_drop_pct=previous,
                acute_drop_pct=acute, asym_change_pp=delta, asym_alert=delta is not None and delta > 5)


def evaluate(d: dict[str, Any], n: dict[str, Any], history: list[dict]) -> dict:
    pos = n["sport_position"]
    sex_canon = normalize_sex(n.get("sex"))
    eligible = pos in BASKETBALL and n["cmj_protocol"] == "akimbo" and sex_canon != "female"
    phase = phase_profile(d, n, eligible)
    monitoring = _monitor(n, d, history)
    rows = reference_rows(d, pos, eligible)
    tier_benchmarks = evaluate_tier_benchmarks(d, sex=sex_canon)
    group, signal, trace, actions = "NA", None, [], []
    x, epf, pp = d["rsi_mod"], d["cmj_epf_bw"], d["cmj_peak_power_w_kg"]
    asym, depth = d["cmj_asym_ecc"], d["cmj_depth_cm"]
    screen = "缺测" if asym is None else "通过" if abs(asym) < 10 else "复核" if abs(asym) <= 15 else "限制"
    if eligible:
        trace.append(f"制动冲量不对称 · {screen}")
        if screen in ("限制", "复核"):
            actions.append("复核左右板零点和站位，同条件复测制动冲量，每周跟踪侧差。")
        if screen == "限制":
            group = "WHITE"
            trace.append("超过 15%，优先按调整白组，限制双侧高负荷并在 48 小时内专业复核")
        elif pos in POSITIONS:
            low, mid, high, _, _ = POSITIONS[pos]
            signal = ("未测" if x is None else "白组" if x < low else "紫组" if x < mid
                      else "有条件金组" if x <= high else "金组候选")
            trace.append(f"mRSI · {signal}（{low:g} / {mid:g} / >{high:g} m/s）")
            if x is not None and x < low:
                group = "WHITE"
            elif asym is None or x is None:
                group = "PENDING"
                trace.append("缺少制动冲量侧差或 mRSI，暂不确认分组")
            elif x < mid or (epf is not None and epf <= 2.5) or (pp is not None and pp < 68):
                group = "PURPLE"
                trace.append("未同时达到金组的 mRSI、EPF 与峰值功率要求")
            elif epf is None or pp is None:
                group = "PENDING"
                trace.append("金组需补测 EPF 和峰值功率")
            else:
                group = "GOLD"
                trace.append("离心峰值力 >2.5 BW 且向心峰值功率 ≥68 W/kg")
        else:
            trace.append("锋线仅提供全位置分位参考，原图未给锋线分组阈值")
        if pos in POSITIONS and depth is not None and depth > POSITIONS[pos][3]:
            actions.append(f"下蹲深度 >{POSITIONS[pos][3]} cm，尝试缩短下蹲幅度，对比同跳高下起跳耗时。")
        if pos == "basketball_guard" and x is not None and x < .55:
            actions.append("mRSI <0.55，复核离心到向心转换时间，先练可控的制动与转换。")
        if epf is not None and epf < 2:
            actions.append("EPF <2 BW，优先离心控制，可从分腿蹲等长停顿、慢速下放开始。")
        if pos == "basketball_guard" and pp is not None and pp < 50:
            actions.append("峰值功率 <50 W/kg，评估向心发力和速度，恢复后再进阶负荷。")
        if (d["cmj_fv0_n_kg"] is not None and d["cmj_fv0_n_kg"] < 23
                and d["cmj_ttt_ms"] is not None and d["cmj_ttt_ms"] > 700):
            actions.append("零速力偏低且起跳时间长，复核下蹲策略，评估踝部等长控制。")
        if d["cmj_edrfd_n_s_kg"] is not None and d["cmj_edrfd_n_s_kg"] < 80:
            actions.append("减速 RFD 低于 P25，对比离心时长和深度，练习可控减速。")
        if d["cmj_ecc_peak_power_w_kg"] is not None and d["cmj_ecc_peak_power_w_kg"] < 17:
            actions.append("离心峰值功率偏低，先核对下蹲速度，再安排渐进离心训练。")
    else:
        trace.append("该项目或动作协议不套用篮球分组")
    if not d["imtp_is_proxy"] and d["dsi"] is not None:
        if d["dsi"] < .6:
            actions.append("DSI 低于 0.60，复核向心峰值力，状态允许时优先发展快速力量。")
        elif d["dsi"] > .8:
            actions.append("DSI 高于 0.80，复核 IMTP 动作与相对最大力量，再安排力量周期。")
    if d["eur"] is not None:
        eur_lo, eur_hi = get_tier_spec("eur")["regular"]
        if d["eur"] < eur_lo:
            actions.append(f"EUR 低于 {eur_lo:g}，对比 SJ 与 CMJ 绝对高度，评估快速转换和反应力量。")
        elif d["eur"] > eur_hi:
            actions.append(f"EUR 高于 {eur_hi:g}（超出平衡区间），先检查 SJ 静止起动与下蹲深度，再考虑停顿蹲强化起始力量。")
    if monitoring["asym_alert"]:
        actions.insert(0, "制动不对称较个人基线增加超过 5 个百分点，复核站位、负荷与两侧输出。")
    today = group
    if eligible and monitoring["flag"] == "RED":
        today = "WHITE"
    elif eligible and monitoring["flag"] == "ORANGE" and group != "WHITE":
        today = "PURPLE"
    if not eligible and monitoring["flag"] in ("RED", "ORANGE", "YELLOW"):
        monitoring.update(flag="REVIEW", note="同协议 mRSI 有明显下降，建议复测。该项目无篮球分组。")
    if phase["quadrant"] and today in ("GOLD", "PURPLE", "WHITE"):
        actions.append(PHASE_ACTIONS[phase["quadrant"]][("GOLD", "PURPLE", "WHITE").index(today)])
    if today == "WHITE":
        actions.insert(0, "暂缓高速、高冲击及双侧大负荷，复测并由专业人员评估。")
    elif today == "PURPLE":
        actions.insert(0, "优先练离心制动与基础力量，复测后再增加反应跳负荷。")
    elif today == "GOLD":
        actions.insert(0, "个人趋势正常时维持计划，分阶段渐进加量。" if monitoring["flag"] not in ("YELLOW", "ORANGE")
                       else "当日按个人预警减量，暂缓进阶。")
    return dict(version=VERSION, basketball=eligible, group=group, label=GROUPS[group], signal=signal,
                today=today, today_label=GROUPS[today], screen=screen, trace=trace, actions=actions,
                phase=phase, monitoring=monitoring, rows=rows, tier_benchmarks=tier_benchmarks)

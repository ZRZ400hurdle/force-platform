"""
Core biomechanics constants, normative databases, baseline training template,
14-subtype Boolean taxonomy, and 12-archetype coupled profile definitions.
"""

from __future__ import annotations

G_ACCEL = 9.81

# ---------------------------------------------------------------------------
# Sport & Position Normative Reference Library (Mean & Robust Scale MAD*1.4826)
# Used for Modified Z-Score = 0.6745 * (x - median) / MAD
# ---------------------------------------------------------------------------
NORM_LIBRARIES: dict[str, dict] = {
    "basketball_guard": {
        "label": "篮球 · 后卫 (Guard)",
        "code": "BB-G",
        "metrics": {
            "imtp_rel": {"median": 4.85, "mad": 0.42, "p25": 4.43, "p75": 5.27, "higher_better": True},
            "sq_rel": {"median": 1.82, "mad": 0.18, "p25": 1.64, "p75": 2.00, "higher_better": True},
            "dsi": {"median": 0.72, "mad": 0.06, "p25": 0.66, "p75": 0.78, "higher_better": None, "target": 0.70},
            "bcr": {"median": 0.65, "mad": 0.05, "p25": 0.60, "p75": 0.70, "higher_better": True},
            "eta_250": {"median": 81.0, "mad": 5.5, "p25": 75.5, "p75": 86.5, "higher_better": True},
            "rfd_peak": {"median": 12400.0, "mad": 1400.0, "p25": 11000.0, "p75": 13800.0, "higher_better": True},
            "eur": {"median": 1.14, "mad": 0.05, "p25": 1.09, "p75": 1.19, "higher_better": None, "target": 1.14},
            "rsi_mod": {"median": 0.56, "mad": 0.06, "p25": 0.50, "p75": 0.62, "higher_better": True},
            "cmj_h_cm": {"median": 49.5, "mad": 4.2, "p25": 45.3, "p75": 53.7, "higher_better": True},
            "dj30_rsi_ft": {"median": 2.42, "mad": 0.24, "p25": 2.18, "p75": 2.66, "higher_better": True},
            "rsi_10_5": {"median": 2.45, "mad": 0.25, "p25": 2.20, "p75": 2.70, "higher_better": True},
            "k_rel": {"median": 56.0, "mad": 9.5, "p25": 46.5, "p75": 65.5, "higher_better": True},
            "sdi_10": {"median": 12.5, "mad": 3.5, "p25": 9.0, "p75": 16.0, "higher_better": False},
            "tts_30_ms": {"median": 960.0, "mad": 140.0, "p25": 820.0, "p75": 1100.0, "higher_better": False},
            "ila_rsi": {"median": 6.8, "mad": 2.8, "p25": 4.0, "p75": 9.6, "higher_better": False},
            "usr": {"median": 0.58, "mad": 0.07, "p25": 0.51, "p75": 0.65, "higher_better": True},
        },
    },
    "basketball_forward": {
        "label": "篮球 · 锋线 (Forward)",
        "code": "BB-F",
        "metrics": {
            "imtp_rel": {"median": 5.05, "mad": 0.45, "p25": 4.60, "p75": 5.50, "higher_better": True},
            "sq_rel": {"median": 1.92, "mad": 0.19, "p25": 1.73, "p75": 2.11, "higher_better": True},
            "dsi": {"median": 0.70, "mad": 0.06, "p25": 0.64, "p75": 0.76, "higher_better": None, "target": 0.70},
            "bcr": {"median": 0.66, "mad": 0.05, "p25": 0.61, "p75": 0.71, "higher_better": True},
            "eta_250": {"median": 80.5, "mad": 5.8, "p25": 74.7, "p75": 86.3, "higher_better": True},
            "rfd_peak": {"median": 13100.0, "mad": 1500.0, "p25": 11600.0, "p75": 14600.0, "higher_better": True},
            "eur": {"median": 1.15, "mad": 0.05, "p25": 1.10, "p75": 1.20, "higher_better": None, "target": 1.15},
            "rsi_mod": {"median": 0.57, "mad": 0.06, "p25": 0.51, "p75": 0.63, "higher_better": True},
            "cmj_h_cm": {"median": 51.0, "mad": 4.4, "p25": 46.6, "p75": 55.4, "higher_better": True},
            "dj30_rsi_ft": {"median": 2.38, "mad": 0.24, "p25": 2.14, "p75": 2.62, "higher_better": True},
            "rsi_10_5": {"median": 2.38, "mad": 0.26, "p25": 2.12, "p75": 2.64, "higher_better": True},
            "k_rel": {"median": 54.0, "mad": 9.0, "p25": 45.0, "p75": 63.0, "higher_better": True},
            "sdi_10": {"median": 13.0, "mad": 3.8, "p25": 9.2, "p75": 16.8, "higher_better": False},
            "tts_30_ms": {"median": 1000.0, "mad": 150.0, "p25": 850.0, "p75": 1150.0, "higher_better": False},
            "ila_rsi": {"median": 7.2, "mad": 3.0, "p25": 4.2, "p75": 10.2, "higher_better": False},
            "usr": {"median": 0.56, "mad": 0.07, "p25": 0.49, "p75": 0.63, "higher_better": True},
        },
    },
    "basketball_center": {
        "label": "篮球 · 内线 (Center)",
        "code": "BB-C",
        "metrics": {
            "imtp_rel": {"median": 4.75, "mad": 0.44, "p25": 4.31, "p75": 5.19, "higher_better": True},
            "sq_rel": {"median": 1.85, "mad": 0.20, "p25": 1.65, "p75": 2.05, "higher_better": True},
            "dsi": {"median": 0.67, "mad": 0.06, "p25": 0.61, "p75": 0.73, "higher_better": None, "target": 0.68},
            "bcr": {"median": 0.63, "mad": 0.05, "p25": 0.58, "p75": 0.68, "higher_better": True},
            "eta_250": {"median": 78.0, "mad": 6.0, "p25": 72.0, "p75": 84.0, "higher_better": True},
            "rfd_peak": {"median": 13500.0, "mad": 1600.0, "p25": 11900.0, "p75": 15100.0, "higher_better": True},
            "eur": {"median": 1.13, "mad": 0.05, "p25": 1.08, "p75": 1.18, "higher_better": None, "target": 1.14},
            "rsi_mod": {"median": 0.50, "mad": 0.06, "p25": 0.44, "p75": 0.56, "higher_better": True},
            "cmj_h_cm": {"median": 45.0, "mad": 4.0, "p25": 41.0, "p75": 49.0, "higher_better": True},
            "dj30_rsi_ft": {"median": 2.15, "mad": 0.22, "p25": 1.93, "p75": 2.37, "higher_better": True},
            "rsi_10_5": {"median": 2.12, "mad": 0.24, "p25": 1.88, "p75": 2.36, "higher_better": True},
            "k_rel": {"median": 48.0, "mad": 8.5, "p25": 39.5, "p75": 56.5, "higher_better": True},
            "sdi_10": {"median": 14.5, "mad": 4.0, "p25": 10.5, "p75": 18.5, "higher_better": False},
            "tts_30_ms": {"median": 1060.0, "mad": 160.0, "p25": 900.0, "p75": 1220.0, "higher_better": False},
            "ila_rsi": {"median": 7.5, "mad": 3.0, "p25": 4.5, "p75": 10.5, "higher_better": False},
            "usr": {"median": 0.53, "mad": 0.07, "p25": 0.46, "p75": 0.60, "higher_better": True},
        },
    },
    "football": {
        "label": "足球 · 场地对抗 (Football)",
        "code": "FB",
        "metrics": {
            "imtp_rel": {"median": 4.80, "mad": 0.40, "p25": 4.40, "p75": 5.20, "higher_better": True},
            "sq_rel": {"median": 1.85, "mad": 0.17, "p25": 1.68, "p75": 2.02, "higher_better": True},
            "dsi": {"median": 0.70, "mad": 0.06, "p25": 0.64, "p75": 0.76, "higher_better": None, "target": 0.70},
            "bcr": {"median": 0.64, "mad": 0.05, "p25": 0.59, "p75": 0.69, "higher_better": True},
            "eta_250": {"median": 81.5, "mad": 5.0, "p25": 76.5, "p75": 86.5, "higher_better": True},
            "rfd_peak": {"median": 12200.0, "mad": 1350.0, "p25": 10850.0, "p75": 13550.0, "higher_better": True},
            "eur": {"median": 1.13, "mad": 0.05, "p25": 1.08, "p75": 1.18, "higher_better": None, "target": 1.13},
            "rsi_mod": {"median": 0.54, "mad": 0.05, "p25": 0.49, "p75": 0.59, "higher_better": True},
            "cmj_h_cm": {"median": 46.5, "mad": 3.8, "p25": 42.7, "p75": 50.3, "higher_better": True},
            "dj30_rsi_ft": {"median": 2.35, "mad": 0.22, "p25": 2.13, "p75": 2.57, "higher_better": True},
            "rsi_10_5": {"median": 2.40, "mad": 0.24, "p25": 2.16, "p75": 2.64, "higher_better": True},
            "k_rel": {"median": 55.0, "mad": 9.0, "p25": 46.0, "p75": 64.0, "higher_better": True},
            "sdi_10": {"median": 11.5, "mad": 3.2, "p25": 8.3, "p75": 14.7, "higher_better": False},
            "tts_30_ms": {"median": 940.0, "mad": 135.0, "p25": 805.0, "p75": 1075.0, "higher_better": False},
            "ila_rsi": {"median": 6.5, "mad": 2.6, "p25": 3.9, "p75": 9.1, "higher_better": False},
            "usr": {"median": 0.60, "mad": 0.06, "p25": 0.54, "p75": 0.66, "higher_better": True},
        },
    },
    "volleyball": {
        "label": "排球 · 纵跳专项 (Volleyball)",
        "code": "VB",
        "metrics": {
            "imtp_rel": {"median": 4.95, "mad": 0.44, "p25": 4.51, "p75": 5.39, "higher_better": True},
            "sq_rel": {"median": 1.88, "mad": 0.18, "p25": 1.70, "p75": 2.06, "higher_better": True},
            "dsi": {"median": 0.74, "mad": 0.06, "p25": 0.68, "p75": 0.80, "higher_better": None, "target": 0.74},
            "bcr": {"median": 0.66, "mad": 0.05, "p25": 0.61, "p75": 0.71, "higher_better": True},
            "eta_250": {"median": 82.0, "mad": 5.5, "p25": 76.5, "p75": 87.5, "higher_better": True},
            "rfd_peak": {"median": 12900.0, "mad": 1450.0, "p25": 11450.0, "p75": 14350.0, "higher_better": True},
            "eur": {"median": 1.17, "mad": 0.05, "p25": 1.12, "p75": 1.22, "higher_better": None, "target": 1.17},
            "rsi_mod": {"median": 0.60, "mad": 0.06, "p25": 0.54, "p75": 0.66, "higher_better": True},
            "cmj_h_cm": {"median": 54.0, "mad": 4.5, "p25": 49.5, "p75": 58.5, "higher_better": True},
            "dj30_rsi_ft": {"median": 2.55, "mad": 0.25, "p25": 2.30, "p75": 2.80, "higher_better": True},
            "rsi_10_5": {"median": 2.55, "mad": 0.26, "p25": 2.29, "p75": 2.81, "higher_better": True},
            "k_rel": {"median": 58.0, "mad": 9.5, "p25": 48.5, "p75": 67.5, "higher_better": True},
            "sdi_10": {"median": 12.0, "mad": 3.5, "p25": 8.5, "p75": 15.5, "higher_better": False},
            "tts_30_ms": {"median": 970.0, "mad": 145.0, "p25": 825.0, "p75": 1115.0, "higher_better": False},
            "ila_rsi": {"median": 7.0, "mad": 2.8, "p25": 4.2, "p75": 9.8, "higher_better": False},
            "usr": {"median": 0.57, "mad": 0.07, "p25": 0.50, "p75": 0.64, "higher_better": True},
        },
    },
    "track_jumps": {
        "label": "田径 · 跳跃专项 (Track Jumps)",
        "code": "TJ",
        "metrics": {
            "imtp_rel": {"median": 5.30, "mad": 0.45, "p25": 4.85, "p75": 5.75, "higher_better": True},
            "sq_rel": {"median": 2.10, "mad": 0.20, "p25": 1.90, "p75": 2.30, "higher_better": True},
            "dsi": {"median": 0.74, "mad": 0.05, "p25": 0.69, "p75": 0.79, "higher_better": None, "target": 0.74},
            "bcr": {"median": 0.69, "mad": 0.04, "p25": 0.65, "p75": 0.73, "higher_better": True},
            "eta_250": {"median": 85.0, "mad": 4.5, "p25": 80.5, "p75": 89.5, "higher_better": True},
            "rfd_peak": {"median": 14500.0, "mad": 1500.0, "p25": 13000.0, "p75": 16000.0, "higher_better": True},
            "eur": {"median": 1.14, "mad": 0.04, "p25": 1.10, "p75": 1.18, "higher_better": None, "target": 1.14},
            "rsi_mod": {"median": 0.65, "mad": 0.06, "p25": 0.59, "p75": 0.71, "higher_better": True},
            "cmj_h_cm": {"median": 57.0, "mad": 4.2, "p25": 52.8, "p75": 61.2, "higher_better": True},
            "dj30_rsi_ft": {"median": 2.85, "mad": 0.26, "p25": 2.59, "p75": 3.11, "higher_better": True},
            "rsi_10_5": {"median": 2.85, "mad": 0.28, "p25": 2.57, "p75": 3.13, "higher_better": True},
            "k_rel": {"median": 68.0, "mad": 10.0, "p25": 58.0, "p75": 78.0, "higher_better": True},
            "sdi_10": {"median": 10.0, "mad": 3.0, "p25": 7.0, "p75": 13.0, "higher_better": False},
            "tts_30_ms": {"median": 890.0, "mad": 125.0, "p25": 765.0, "p75": 1015.0, "higher_better": False},
            "ila_rsi": {"median": 5.8, "mad": 2.4, "p25": 3.4, "p75": 8.2, "higher_better": False},
            "usr": {"median": 0.64, "mad": 0.06, "p25": 0.58, "p75": 0.70, "higher_better": True},
        },
    },
}

# ---------------------------------------------------------------------------
# Healthy Squad Baseline Distribution for Mahalanobis Compensation Gate
# Vector x = [CMJ_ECC_ASYM (%), ILA_RSI (%), SL_CT_DIFF (ms), TTS_30 (ms)]
# Healthy SDs: [2.4%, 2.6%, 9.5ms, 110ms], moderate physiological correlation (r ~ 0.25)
# Chi-square(df=4, p=0.01) = 13.2767
# ---------------------------------------------------------------------------
MAHALANOBIS_CHI2_CRITICAL_99 = 13.2767
MAHALANOBIS_CHI2_CRITICAL_95 = 9.4877

MAHALANOBIS_HEALTHY_MU = [4.2, 5.2, 12.0, 940.0]
MAHALANOBIS_HEALTHY_COV = [
    [ 5.76,  1.56,   5.7,    66.0],
    [ 1.56,  6.76,   6.2,    72.0],
    [ 5.70,  6.20,  90.25,  260.0],
    [66.00, 72.00, 260.0, 12100.0],
]

# ---------------------------------------------------------------------------
# Baseline Weekly Training Plan Template (Conservation Base)
# ---------------------------------------------------------------------------
BASELINE_TEMPLATE = {
    "bilateral_ratio": 55,
    "unilateral_ratio": 45,
    "squat_ratio": 50,
    "hinge_ratio": 50,
    "module_weights": {
        "max_strength": 35,
        "ballistic_olympic": 25,
        "plyometric": 25,
        "stability_aux": 15,
    },
    "weekly_sessions": [
        {
            "id": "S1_MAIN_STR",
            "day": "周一",
            "slot": "下肢最大力量主项",
            "exercise": "高杠后深蹲 (Back Squat)",
            "prescription": "82% 1RM · 4×5 · 节奏 2-0-X-0 · 休 180s",
            "module": "max_strength",
            "sets": 4,
            "is_high_neural": True,
        },
        {
            "id": "S1_BALLISTIC",
            "day": "周一",
            "slot": "快速三关节/奥举主项",
            "exercise": "悬挂式高翻 (Hang Power Clean)",
            "prescription": "75% 1RM · 4×3 · VBT ≥ 1.10 m/s · 休 180s",
            "module": "ballistic_olympic",
            "sets": 4,
            "is_high_neural": True,
        },
        {
            "id": "S1_PLYO_HIGH",
            "day": "周二",
            "slot": "高冲击反应增强式",
            "exercise": "45cm 高箱跳深 (Depth Jump 45cm)",
            "prescription": "4×5 · 目标 CT < 200ms · 休 150s",
            "module": "plyometric",
            "sets": 4,
            "is_high_neural": True,
        },
        {
            "id": "S2_HINGE",
            "day": "周四",
            "slot": "后链伸髋力量主项",
            "exercise": "六角杠硬拉 (Trap Bar Deadlift)",
            "prescription": "84% 1RM · 4×4 · 节奏 2-0-X-0 · 休 180s",
            "module": "max_strength",
            "sets": 4,
            "is_high_neural": True,
        },
        {
            "id": "S2_UNILAT",
            "day": "周四",
            "slot": "单侧力量与对称辅助",
            "exercise": "保加利亚分腿蹲 (Bulgarian Split Squat)",
            "prescription": "RPE 8 · 3×6/侧 · 休 90s",
            "module": "stability_aux",
            "sets": 3,
            "is_high_neural": False,
        },
        {
            "id": "S3_SSC_CONT",
            "day": "周五",
            "slot": "快速SSC与连续刚度模块",
            "exercise": "30cm 连续跨栏跳 + 单腿跨步跳",
            "prescription": "3×8 · 自由摆臂 · 休 120s",
            "module": "plyometric",
            "sets": 3,
            "is_high_neural": True,
        },
    ],
}

# ---------------------------------------------------------------------------
# 14-Subtype Taxonomy Metadata (5 Biomechanical Dimensions)
# ---------------------------------------------------------------------------
SUBTYPE_CATALOG: dict[str, dict] = {
    "TYPE_01": {
        "code": "TYPE_01",
        "dimension": "一、力-速与抗粘滞谱系",
        "name": "绝对力量匮乏 / 基础引擎薄弱型",
        "short": "基础引擎薄弱",
        "priority": "P1",
        "formula_doc": "(SQ_rel < 1.50 AND DL_rel < 1.80) OR IMTP_rel < 3.50",
        "mechanism": "最大运动单位募集池与肌横截面积严重不足；此时盲目叠加高强度增强式训练会导致肌腱与关节被动过载。",
    },
    "TYPE_02": {
        "code": "TYPE_02",
        "dimension": "一、力-速与抗粘滞谱系",
        "name": "慢速抗粘滞强-爆发转化赤字型（重型柴油机）",
        "short": "重型柴油机",
        "priority": "P1",
        "formula_doc": "IMTP_rel >= 4.30 AND SQ_rel >= 1.85 AND (DSI < 0.60 OR PCR < 0.60 OR EFR_100 < 0.45)",
        "mechanism": "大重量极限抗粘滞极强，但发力率（RFD）斜率低缓，无法在竞技动作 <250ms 极短时间窗内将最大力量转化为高功率输出。",
    },
    "TYPE_03": {
        "code": "TYPE_03",
        "dimension": "一、力-速与抗粘滞谱系",
        "name": "静力启动迟滞 / 克服惯性薄弱型（死点受限型）",
        "short": "死点受限型",
        "priority": "P2",
        "formula_doc": "EUR > 1.30 OR (EUR > 1.25 AND SSI < 0.90 AND EFR_100 < 0.48)",
        "mechanism": "高度依赖反向预拉长借力；一旦处于静止启动（起跑、静态卡位起跳），消除肌腱松弛与克服起始惯性能力极差。",
    },
    "TYPE_04": {
        "code": "TYPE_04",
        "dimension": "一、力-速与抗粘滞谱系",
        "name": "速度神经亢进-最大力量见顶型（轻量化弹簧）",
        "short": "轻量化弹簧",
        "priority": "P1",
        "formula_doc": "DSI > 0.80 AND PCR > 0.72 AND (IMTP_rel < 4.30 OR SQ_rel < 1.85)",
        "mechanism": "神经募集速率极高，已将现有力量储备榨干至 80% 以上；继续堆叠快速跳跃边际回报极低，唯有扩容绝对力量天花板才能突破平台期。",
    },
    "TYPE_05": {
        "code": "TYPE_05",
        "dimension": "二、刚性-弹性与SSC机制",
        "name": "高刚性踝主导-深缓冲蓄能受限型（短触地袋鼠型）",
        "short": "短触地袋鼠型",
        "priority": "P2",
        "formula_doc": "RSI_10_5 >= 2.60 AND K_rel >= 65 AND CT_DJ30 <= 0.185 AND EUR < 1.10",
        "mechanism": "跟腱-足弓主动刚性极强，擅长直膝极短触地反弹；但髋膝多关节协调屈曲幅度不足，慢速大振幅跳跃蓄能受限。",
    },
    "TYPE_06": {
        "code": "TYPE_06",
        "dimension": "二、刚性-弹性与SSC机制",
        "name": "顺应性深缓冲-快速刚性坍塌型（慢蓄能青蛙型）",
        "short": "慢蓄能青蛙型",
        "priority": "P2",
        "formula_doc": "EUR >= 1.15 AND CMJ_TTT > 0.82 AND (RSI_10_5 < 2.10 OR K_rel < 38 OR CT_DJ30 > 0.240)",
        "mechanism": "必须通过深蹲大幅度慢缓冲才能跳高；进入快速触地场景时踝膝刚性瞬间坍塌，触地时间严重超标。",
    },
    "TYPE_07": {
        "code": "TYPE_07",
        "dimension": "二、刚性-弹性与SSC机制",
        "name": "高冲击离心制动崩溃型（GTO 保护性抑制型）",
        "short": "GTO制动崩溃",
        "priority": "P0",
        "formula_doc": "(CMJ_H >= 0.40 AND ETI < 0.88 AND CT_DJ30 > 0.250) OR Delta_RSI_drop < -0.15",
        "mechanism": "平地起跳良好，但从 30cm+ 跌落冲击时离心峰值张力突破阈值，触发高尔基腱器官（GTO）保护性神经抑制，着地瞬间软腿泄力。",
    },
    "TYPE_08": {
        "code": "TYPE_08",
        "dimension": "二、刚性-弹性与SSC机制",
        "name": "连续弹性衰减 / 肌腱刚性耐力匮乏型",
        "short": "连续刚度速衰",
        "priority": "P3",
        "formula_doc": "RSI_hops_2_4 >= 2.20 AND (RFI_10 > 18.0 OR SDI_10 > 18.0 OR Count(HOP10_CT > 0.250) >= 4)",
        "mechanism": "单次爆发刚性合格，但连续拉长-缩短循环中串联弹性元（SEC）迅速退化，比赛后程跟腱与足底筋膜过载风险骤升。",
    },
    "TYPE_09": {
        "code": "TYPE_09",
        "dimension": "三、单双侧募集与对称性",
        "name": "双侧依赖-单腿刚性坍塌型（双强单弱型）",
        "short": "双强单弱型",
        "priority": "P1",
        "formula_doc": "(RSI_DJ30_FT >= 2.10 OR SQ_rel >= 1.85) AND (UBR_RSI < 0.52 OR USR < 0.45 OR BLD_H > -2.0 OR Mean(SLDJ_CT) > 0.280)",
        "mechanism": "双腿宽基底支撑表现优异，但单腿承重时冠状面骨盆失稳或单侧踝刚性崩溃，变向切入与单脚起跳效率大幅折损。",
    },
    "TYPE_10": {
        "code": "TYPE_10",
        "dimension": "三、单双侧募集与对称性",
        "name": "单侧代偿亢进-双侧神经抑制型（高双侧赤字）",
        "short": "高双侧赤字",
        "priority": "P1",
        "formula_doc": "BLD_H < -18.0 AND UBR_RSI > 0.65 AND (SQ_rel < 1.90 OR DSI < 0.68)",
        "mechanism": "左右单腿输出之和远超双腿，存在显著双侧皮层间抑制（Bilateral Deficit），双侧大负荷与双脚起跳潜力未被激活。",
    },
    "TYPE_11": {
        "code": "TYPE_11",
        "dimension": "三、单双侧募集与对称性",
        "name": "左右侧动力链显著失衡型（偏载代偿高危型）",
        "short": "左右显著失衡",
        "priority": "P0",
        "formula_doc": "ILA_RSI > 15.0 OR ILA_H > 15.0 OR CMJ_ASYM_ECC > 15.0 OR CMJ_ASYM_CON > 15.0",
        "mechanism": "健侧与弱侧在快速离心制动或向心推进中存在显著神经肌肉不对称（常伴随伤后运动皮层抑制），非接触性损伤风险极高。",
    },
    "TYPE_12": {
        "code": "TYPE_12",
        "dimension": "四、前后动力链力矩结构",
        "name": "股四头肌 / 膝主导-后链伸髋匮乏型（前强后弱型）",
        "short": "前强后弱型",
        "priority": "P1",
        "formula_doc": "APR > 0.93 OR (SQ_rel >= 1.90 AND DL_rel < 2.00 AND PC_rel < 1.15)",
        "mechanism": "依赖膝伸展发力，臀大肌-腘绳肌髋铰链水平推进力矩与高速离心抗过载能力薄弱，冲刺极速段腘绳肌极易拉伤。",
    },
    "TYPE_13": {
        "code": "TYPE_13",
        "dimension": "四、前后动力链力矩结构",
        "name": "髋铰链后链主导-膝离心制动薄弱型（后强前弱型）",
        "short": "后强前弱型",
        "priority": "P1",
        "formula_doc": "APR < 0.74 AND DL_rel >= 2.10 AND (ETI < 0.92 OR TTS_30 > 1.15)",
        "mechanism": "后链硬拉极强，但股四头肌深屈膝抗粘滞与高速离心退让冲量薄弱，急停变向与跌落缓冲时膝前侧压力过大。",
    },
    "TYPE_14": {
        "code": "TYPE_14",
        "dimension": "五、动态减速与安全闸门",
        "name": "动态落地失稳 / 减速本体控制高危型（制动红灯型）",
        "short": "制动红灯型",
        "priority": "P0",
        "formula_doc": "TTS_30 > 1.30 OR (TTS_30 > 1.10 AND LAND_PF / BW_N > 4.50) OR TTS_ASYM > 20.0",
        "mechanism": "着地冲击能量耗散与动态姿势本体感觉异常，落地后重心长时间震荡，属于高冲击增强式训练的绝对安全禁区。",
    },
}

# ---------------------------------------------------------------------------
# 12 Coupled Archetypes (Cross-Test Differential Coupling Primary Profile)
# ---------------------------------------------------------------------------
ARCHETYPE_CATALOG: dict[str, dict] = {
    "A01": {
        "code": "A01",
        "name": "六边形全能高阶爆发型",
        "bottleneck": "无明显结构短板，重点防范赛季累积疲劳并执行赛前精准减量（Tapering）。",
    },
    "A02": {
        "code": "A02",
        "name": "绝对力冗余-点火滞后型",
        "bottleneck": "最大力量充沛，但 250ms 早期高频运动单位募集速率低，实战触地窗口内存在大量“沉睡库存力量”。",
    },
    "A03": {
        "code": "A03",
        "name": "杠铃内行-空身慢弹型",
        "bottleneck": "擅长中慢速大负荷三关节发力（BCR高），但跟腱-足底快速被动刚度（Fast-SSC）匮乏。",
    },
    "A04": {
        "code": "A04",
        "name": "空身弹簧-扛荷塌陷型",
        "bottleneck": "轻体重跟腱弹性好、无负重 DSI 高，但 IMTP 底盘与外负荷传力（BCR）薄弱，一遇对抗即塌陷。",
    },
    "A05": {
        "code": "A05",
        "name": "纯力量天花板受限型",
        "bottleneck": "神经动用率已榨干现有肌肉储备（DSI > 0.80），不扩容绝对力量底盘则弹跳与冲刺彻底锁死。",
    },
    "A06": {
        "code": "A06",
        "name": "髋强膝弱-后链偏科型",
        "bottleneck": "后链等长拉与硬拉强（H/K > 1.30），但股四头肌离心制动与纯膝伸展向心推力塌陷。",
    },
    "A07": {
        "code": "A07",
        "name": "深度反弓依赖-启动迟缓型",
        "bottleneck": "极度依赖长时间深蹲蓄力甩动（EUR 高、TTT 拖长），无预蹲条件的二次起跳与第一步启动极慢。",
    },
    "A08": {
        "code": "A08",
        "name": "刚性向心-弹性失用型",
        "bottleneck": "纯向心硬推与等长力尚可，但无法有效利用离心预拉长储存弹性势能（EUR < 1.06），动作僵硬耗能。",
    },
    "A09": {
        "code": "A09",
        "name": "高冲击离心屈服型",
        "bottleneck": "30cm 低冲击刚度尚可，升至高箱 DJ 时触发腱器官保护性抑制（Γ < 0.88），大冲击离心支撑溃散。",
    },
    "A10": {
        "code": "A10",
        "name": "单腿叉腰刚度坍塌型",
        "bottleneck": "双腿跳靠健侧与摆臂掩盖短板，去摆臂单腿跌落时支撑刚度保有率骤降或左右显著失衡。",
    },
    "A11": {
        "code": "A11",
        "name": "高刚度脆性弹簧型（能弹不能刹）",
        "bottleneck": "被动肌腱反弹刚度极高，但 30cm 落地稳定时间超标且冲击峰值高，缺乏主动离心耗散，ACL/踝高危。",
    },
    "A12": {
        "code": "A12",
        "name": "峰值尚可-连续刚度速衰型",
        "bottleneck": "磷酸原单次爆发合格，但连续去摆臂十连跳后程刚度衰减率 > 18%，末节连续对抗弹性崩溃。",
    },
}

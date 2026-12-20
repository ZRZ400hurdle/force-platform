"""Calculate ratios from the selected observations before rounding any display values."""
from math import isfinite

EXTRA_FIELDS = {
    "sja_h_cm": "摆臂静蹲跳高度（cm）", "sl_sj_l_h_cm": "左腿静蹲跳（cm）",
    "sl_sj_r_h_cm": "右腿静蹲跳（cm）", "ash_i_l_n": "左肩 I 位净峰力（N）",
    "ash_i_r_n": "右肩 I 位净峰力（N）", "cmja_selected_h_cm": "摆臂反向跳入选高度（cm）",
    "pogo_free_rsr": "自由直腿跳现场腾空 / 触地", "pogo_selected_rsr": "自由直腿跳复算腾空 / 触地",
    "pogo_selected_rsi": "自由直腿跳复算跳高 / 触地（m/s）",
}


def positive(v):
    return isinstance(v, (float, int)) and isfinite(v) and v > 0


def calculate(n, d, raw):
    ratios = []

    def add(key, label, a, b, percent=False, *, gain=False):
        if not positive(a) or not positive(b):
            return
        v = (a / b - int(gain)) * (100 if percent else 1)
        ratios.append(dict(key=key, label=label, numerator=round(a, 7), denominator=round(b, 7),
                           value=round(v, 9), unit="%" if percent else "", gain=gain))

    def symmetry(key, label, a, b):
        if positive(a) and positive(b):
            add(key, label, min(a, b), max(a, b), True)

    cmj = n.get("cmj_h_m") if n["cmj_protocol"] == "akimbo" else None
    cmj = cmj * 100 if cmj else None
    sj = n.get("sj_h_m") if n.get("sj_qc_status") in (None, "", "valid") and (n.get("sj_pre_dip_pct") or 0) <= 5 else None
    sj = sj * 100 if sj else None
    add("eur", "叉腰 EUR · CMJ / SJ", cmj, sj)
    for key, title in (("imtp_pf_n", "IMTP 总峰值力"), ("hip_ext_iso_n", "髋伸等长"),
                       ("ankle_ext_iso_n", "踝伸等长"), ("cmj_pf_n", "CMJ 峰值力")):
        add(key[:-1]+"bw", title+" / 体重力（BW）", n.get(key), n.get("bw_n"))
    register = raw.get("csv_results")
    if isinstance(register, dict) and isinstance(register.get("uniform"), dict):
        uniform = register["uniform"]
        add("uniform_eur", "索引统一复算 · CMJ / SJ", uniform.get("cmj_h_cm"), uniform.get("sj_h_cm"))
    add("arm_eur", "摆臂跳高比 · CMJA / SJA", n.get("cmja_h_cm"), n.get("sja_h_cm"))
    add("arm_gain", "摆臂增益 · CMJA 相对 CMJ", n.get("cmja_h_cm"), cmj, True, gain=True)
    add("sja_gain", "摆臂静蹲跳增益 · SJA 相对 SJ", n.get("sja_h_cm"), sj, True, gain=True)
    for side, leg in (("l","左"), ("r","右")):
        sl = n.get(f"sl_cmj_{side}_h_cm")
        static = n.get(f"sl_sj_{side}_h_cm")
        add(f"sl_eur_{side}", leg+"腿借力比 · 单腿 CMJ / 单腿 SJ", sl, static)
        add(f"sl_dl_{side}", leg+"脚 / 双脚 CMJ", sl, cmj, True)
        add(f"sl_sj_dl_{side}", leg+"脚 / 双脚 SJ", static, sj, True)
    for key, label, pair in (
        ("sl_cmj_lsi_pct","单腿 CMJ 高度对称率","sl_cmj_{}_h_cm"),
        ("sl_sj_lsi_pct","单腿 SJ 高度对称率","sl_sj_{}_h_cm"),
        ("ash_lsi_pct","肩部净峰力对称率","ash_i_{}_n"),
        ("tts_lsi_pct","落地稳定时间比 · 快侧 / 慢侧","tts_{}_ms"),
        ("sl_imtp_lsi_pct","单腿 IMTP 峰值力对称率","sl_imtp_{}_n"),
        ("cmj_pf_lsi_pct","CMJ 双板向心峰值力对称率","cmj_pf_{}_n"),
    ):
        if key == "tts_lsi_pct" and n.get("tts_qc_status") not in (None,"","valid"):
            continue
        if key == "cmj_pf_lsi_pct" and n.get("cmj_protocol") == "single":
            continue
        symmetry(key, label, n.get(pair.format("l")), n.get(pair.format("r")))
    for height in (30,45):
        prefix = "dj"+str(height)
        ct = n.get(prefix+"_ct_s")
        add(prefix+"_rsr", f"{height} cm 跌落跳 · 腾空 / 触地", n.get(prefix+"_ft_s"), ct)
        add(prefix+"_rsi", f"{height} cm 跌落跳 · 跳高 / 触地（m/s）", n.get(prefix+"_h_m"), ct)
    for r in ratios:
        if r["key"] != "eur" and not r["key"].endswith("_bw"):
            d[r["key"]] = r["value"]
    return ratios

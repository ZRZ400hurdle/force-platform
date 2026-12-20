"""Calculate ratios from the selected observations before rounding any display values."""
from math import isfinite

EXTRA_FIELDS = {
    "sja_h_cm": "摆臂静蹲跳高度（cm）", "sl_sj_l_h_cm": "左腿静蹲跳（cm）",
    "sl_sj_r_h_cm": "右腿静蹲跳（cm）", "ash_i_l_n": "左肩 I 位净峰力（N）",
    "ash_i_r_n": "右肩 I 位净峰力（N）", "cmja_selected_h_cm": "摆臂反向跳入选高度（cm）",
    "pogo_free_rsr": "自由直腿跳现场腾空 / 触地", "pogo_selected_rsr": "自由直腿跳复算腾空 / 触地",
    "pogo_selected_rsi": "自由直腿跳复算跳高 / 触地（m/s）",
}


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (float, int)):
        try:
            f = float(v)
        except OverflowError:
            return None
        return f if isfinite(f) else None
    if isinstance(v, str) and v.strip():
        try:
            f = float(v.strip())
        except (ValueError, OverflowError):
            return None
        return f if isfinite(f) else None
    return None


def positive(v):
    f = _num(v)
    return f is not None and f > 0


def non_negative(v):
    f = _num(v)
    return f is not None and f >= 0


_DERIVED_RATIO_KEYS = (
    "uniform_eur", "arm_eur", "arm_gain", "sja_gain",
    "sl_eur_l", "sl_eur_r", "sl_dl_l", "sl_dl_r", "sl_sj_dl_l", "sl_sj_dl_r",
    "sl_cmj_lsi_pct", "sl_sj_lsi_pct", "ash_lsi_pct", "tts_lsi_pct",
    "sl_imtp_lsi_pct", "cmj_pf_lsi_pct",
    "dj30_rsr", "dj30_rsi", "dj45_rsr", "dj45_rsi",
)


def calculate(n, d, raw):
    ratios = []
    n = n if isinstance(n, dict) else {}
    raw = raw if isinstance(raw, dict) else {}
    if isinstance(d, dict):
        for stale_k in _DERIVED_RATIO_KEYS:
            d.pop(stale_k, None)

    def add(key, label, a, b, percent=False, *, gain=False, allow_zero_num=False, unit_override=None):
        fa = _num(a)
        fb = _num(b)
        if fb is None or fb <= 0:
            return
        if fa is None or (fa < 0 if allow_zero_num else fa <= 0):
            return
        v = (fa / fb - int(gain)) * (100 if percent else 1)
        if not isfinite(v):
            return
        u = unit_override if unit_override is not None else ("%" if percent else "")
        ratios.append(dict(key=key, label=label, numerator=round(fa, 7), denominator=round(fb, 7),
                           value=round(v, 9), unit=u, gain=gain))

    def symmetry(key, label, a, b, allow_zero=False):
        fa = _num(a)
        fb = _num(b)
        if fa is None or fb is None:
            return
        hi = max(fa, fb)
        lo = min(fa, fb)
        if hi <= 0 or (lo < 0 if allow_zero else lo <= 0):
            return
        add(key, label, lo, hi, True, allow_zero_num=allow_zero)

    cmj_m = _num(n.get("cmj_h_m")) if n.get("cmj_protocol") == "akimbo" else None
    cmj = cmj_m * 100 if positive(cmj_m) else None
    pre_dip = _num(n.get("sj_pre_dip_pct"))
    sj_m = (
        _num(n.get("sj_h_m"))
        if n.get("sj_qc_status") in (None, "", "valid") and (pre_dip is None or pre_dip <= 5)
        else None
    )
    sj = sj_m * 100 if positive(sj_m) else None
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
        symmetry(key, label, n.get(pair.format("l")), n.get(pair.format("r")), allow_zero=(key == "tts_lsi_pct"))
    for height in (30,45):
        prefix = "dj"+str(height)
        ct = n.get(prefix+"_ct_s")
        add(prefix+"_rsr", f"{height} cm 跌落跳 · 腾空 / 触地", n.get(prefix+"_ft_s"), ct)
        add(prefix+"_rsi", f"{height} cm 跌落跳 · 跳高 / 触地（m/s）", n.get(prefix+"_h_m"), ct)
    if isinstance(d, dict):
        for r in ratios:
            if r["key"] != "eur" and not r["key"].endswith("_bw"):
                d[r["key"]] = r["value"]
    return ratios

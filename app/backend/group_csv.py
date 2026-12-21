"""Join a device's trial register to its complementary waveform exports in memory."""
from __future__ import annotations

import base64
import csv
import io
import math
import re
import zipfile
from collections import defaultdict
from pathlib import PurePosixPath

from .biomechanics_engine import parse_flexible_date
from .measurement_ratios import evaluate_eur_pair, parse_height_method_label
from .partner_csv import (decode_partner_csv_bytes,
                          parse_partner_csv, process_trials, normalize_partner_test_type)

ADOPTED, BACKUP, REJECTED = "已采用", "合格备选", "未计分"
MAX_BYTES = 96 * 1024 * 1024
JUMPS = {"CMJ", "SJ", "CMJA", "SJA", "SL_CMJ", "SL_SJ"}
INDEX_KEYS = {"athlete_id", "日期", "test_type", "trial_index", "原组测状态", "原合格成绩", "原指标及单位"}


def _is_hidden_archive_entry(filename: str) -> bool:
    p = PurePosixPath(filename.replace("\\", "/"))
    return any(part == "__MACOSX" or part.startswith("._") or part.startswith(".") for part in p.parts)


def from_archive(encoded):
    files = []
    try:
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(encoded, validate=True))) as archive:
            items = [
                i
                for i in archive.infolist()
                if not i.is_dir() and i.filename.lower().endswith(".csv") and not _is_hidden_archive_entry(i.filename)
            ]
            if len(items) > 24 or sum(max(0, i.file_size) for i in items) > MAX_BYTES:
                raise ValueError("组测包过大，请按测试日拆分。")
            total_bytes = 0
            for item in items:
                with archive.open(item) as fp:
                    raw = fp.read(MAX_BYTES - total_bytes + 1)
                total_bytes += len(raw)
                if total_bytes > MAX_BYTES:
                    raise ValueError("组测包解压后超出 96 MiB 上限，请按测试日拆分。")
                text, _ = decode_partner_csv_bytes(raw)
                files.append({"name": PurePosixPath(item.filename.replace("\\", "/")).name, "text": text})
    except (zipfile.BadZipFile, RuntimeError, TypeError) as exc:
        raise ValueError("无法读取组测 ZIP，请检查文件是否完整且未加密。") from exc
    return files


def is_register(text):
    header = text.lstrip("\ufeff\r\n ").partition("\n")[0].strip()
    return INDEX_KEYS.issubset({s.strip() for s in next(csv.reader([header]), [])})


def _number(value):
    if value in (None, ""):
        return None
    f = float(value)
    if not math.isfinite(f):
        raise ValueError("试次索引中存在非有限数字。")
    return f


def _norm_box_key(box_val, kind: str) -> str:
    if kind not in ("DJ", "TTS"):
        return ""
    if box_val in (None, ""):
        return "30" if kind in ("DJ", "TTS") else ""
    f = _number(box_val)
    if f is None or not (5.0 <= f <= 300.0):
        raise ValueError("落箱高度超出有效范围 (5–300 cm)。")
    return str(int(f)) if abs(f - round(f)) < 1e-6 else f"{f:g}"


def _reg_session_tag(row_or_trial: dict) -> str:
    org = str(
        row_or_trial.get("source_org")
        or row_or_trial.get("机构")
        or row_or_trial.get("来源机构")
        or ""
    ).strip()
    ext = str(
        row_or_trial.get("external_session_id")
        or row_or_trial.get("场次编号")
        or row_or_trial.get("组测场次")
        or ""
    ).strip()
    bat = str(
        row_or_trial.get("batch_id")
        or row_or_trial.get("批次编号")
        or row_or_trial.get("批次")
        or ""
    ).strip()
    if ext:
        return f"{org}|ext:{ext}"
    if bat:
        return f"{org}|batch:{bat}"
    return f"{org}|day"


def _key(athlete, day, kind, index, leg, box_val=None, sess_tag="|day"):
    return athlete, day, kind, int(index), leg or "", _norm_box_key(box_val, kind), sess_tag


def _index(text):
    register = {}
    used = set()
    for n, item in enumerate(csv.DictReader(io.StringIO(text.lstrip("\ufeff\r\n "), newline="")), 2):
        if None in item:
            raise ValueError(f"试次索引第 {n} 行存在多余列。")
        r = {k.strip(): (v or "").strip() for k, v in item.items()}
        kind, leg, parsed_drop, _ = normalize_partner_test_type(r["test_type"], leg_hint=r.get("腿侧"))
        status = r["原组测状态"]
        if not kind or not r["athlete_id"] or not r["日期"] or not r["trial_index"].isdigit() or int(r["trial_index"]) < 1 or status not in (ADOPTED, BACKUP, REJECTED):
            raise ValueError(f"索引第 {n} 行的项目、队员、日期或评分状态不完整。")
        if kind in ("SL_SJ", "SL_CMJ", "SL_IMTP", "TTS") and not leg:
            raise ValueError(f"索引第 {n} 行缺少测试腿侧。")
        box_raw = r.get("落箱高度 (cm)") or parsed_drop
        r["_resolved_box_cm"] = _number(box_raw) if box_raw not in (None, "") else (30.0 if kind in ("DJ", "TTS") else None)
        day = parse_flexible_date(r["日期"]).isoformat()
        sess_tag = _reg_session_tag(r)
        key = _key(r["athlete_id"], day, kind, r["trial_index"], leg, r["_resolved_box_cm"], sess_tag)
        if key in register:
            raise ValueError(f"第 {n} 行试次编号重复，请核对项目和侧别。")
        if status != REJECTED:
            score = _number(r["原合格成绩"])
            if score is None or score <= 0:
                raise ValueError(f"试次索引第 {n} 行缺少正数成绩。")
            unit = r["原指标及单位"].lower()
            bad_jump_unit = kind in JUMPS and not re.search(r"(?<![a-z])cm(?![a-z0-9/²2])", unit)
            bad_tts_unit = kind == "TTS" and not re.search(r"(?<![a-z/])m?s(?![a-z/])", unit)
            bad_iso_unit = kind in ("ASH_I", "IMTP", "SL_IMTP", "HIP_ISO", "ANKLE_ISO") and not re.search(r"(?<![a-z/])n(?![a-z/·])", unit)
            bad_pogo_unit = kind == "POGO_FREE" and bool(re.search(r"(?<![a-z])(?:n|kg|cm)(?![a-z/])", unit))
            if bad_jump_unit or bad_tts_unit or bad_iso_unit or bad_pogo_unit:
                raise ValueError(f"索引第 {n} 行单位不匹配，跳高用 cm，力用 N，时间用 s 或 ms。")
            if status == ADOPTED:
                identity = (key[0], key[1], key[2], key[4], key[5], key[6])
                if identity in used:
                    raise ValueError(f"同一项目有多条已采用成绩，请核对索引第 {n} 行。")
                used.add(identity)
        register[key] = r
    if not register:
        raise ValueError("试次索引没有数据行。")
    return register


def _record(index, trial):
    status = index["原组测状态"]
    raw_hops = (index.get("直腿跳现场选中序号") or "").strip()
    if raw_hops and re.search(r"-\s*\d|\d+\.\d+", raw_hops):
        raise ValueError("直腿跳现场选中序号须为正整数列表。")
    selected = [int(x) for x in re.findall(r"\d+", raw_hops)]
    if len(set(selected)) != len(selected) or any(k < 1 for k in selected):
        raise ValueError("直腿跳现场选中序号重复或无效。")
    uniform_val = _number(index.get("统一复算冲量跳高 (cm)")) if status != REJECTED else None
    if uniform_val is not None and uniform_val <= 0:
        raise ValueError("统一复算冲量跳高须为正数。")
    mass_val = _number(index.get("落地稳定测试参考体重 (kg)"))
    if mass_val is not None and not (15.0 <= mass_val <= 250.0):
        raise ValueError("落地稳定测试参考体重超出有效范围 (15–250 kg)。")
    box_val = index.get("_resolved_box_cm")
    if box_val is None and index.get("落箱高度 (cm)"):
        box_val = _number(index.get("落箱高度 (cm)"))
    metrics = trial.get("metrics", {})
    h_method = parse_height_method_label(index["原指标及单位"]) if trial["test_type"] in JUMPS else None
    return {
        "kind": trial["test_type"], "code": index["test_type"], "name": index.get("动作") or index["test_type"],
        "index": trial["trial_index"], "side": trial.get("tested_leg"), "time": index.get("开始时间（北京时间）"),
        "status": status, "reason": index.get("未计分原因"), "unit": index["原指标及单位"],
        "unit_raw": index["原指标及单位"], "height_method": h_method,
        "score": _number(index["原合格成绩"]) if status != REJECTED else None,
        "uniform": uniform_val,
        "chosen": index.get("CMJA 入选试次") == "是" and status != REJECTED,
        "hops": selected, "origin_s": _number(index.get("肩等长评分原点 (s)")),
        "box_cm": box_val,
        "mass_kg": mass_val,
        "file": index.get("波形文件"), "source_row": index.get("首行（含表头）"),
        "source_end": index.get("末行（含表头）"), "samples": trial.get("sample_rows", 0),
        "sample_counts": trial.get("sample_counts"), "quality": trial.get("qc_status"),
        "qc": trial.get("qc_code"), "qc_note": trial.get("qc_reason"), "warnings": trial.get("qc_warnings", []),
        "metrics": metrics, "phases_ms": trial.get("phases_ms", {}),
    }


def _import_scores(session, rows):
    """The register supplies a distinct, device-scored series, not a QC override of local trials."""
    p = session["workbench_payload"]
    p.setdefault("cmj_protocol", "akimbo")
    counts = {state:sum(t["status"] == state for t in rows) for state in (ADOPTED,BACKUP,REJECTED)}
    if not counts[ADOPTED]:
        raise ValueError("本组没有已采用试次，不生成正式成绩。")
    p["vendor"] = "dual_plate_partner"
    p["score_origin"] = "device_register"
    # Never mix unadopted/backup/rejected local waveform projects into the registered athlete payload.
    for key in (
        "sj_ref_h_cm", "eur_ft_ref", "sj_pre_dip_pct", "sl_cmj_lsi_pct", "arm_swing_gain_cm",
        "arm_swing_gain_pct", "reported_eur", "prone_press_peak_n", "ash_i_l_n", "ash_i_r_n",
        "cmj_h_cm", "cmj_h_m", "cmj_height_method", "cmj_trial_index",
        "sj_h_cm", "sj_h_m", "sj_height_method", "sj_trial_index", "sj_qc_status", "sj_local_qc_code",
        "eur_device_raw_ref", "eur_legacy_ref",
        "cmja_h_cm", "sja_h_cm",
        "cmja_selected_h_cm", "sl_cmj_l_h_cm", "sl_cmj_r_h_cm", "sl_sj_l_h_cm", "sl_sj_r_h_cm",
        "tts_l_ms", "tts_r_ms", "tts_30_ms", "tts_asym", "tts_qc_status", "tts_stable_end", "land_pf_bw",
        "dj30_rsi_ft", "dj30_rsi_jh", "dj30_ct_ms", "dj30_ft_ms", "dj30_h_cm", "dj30_asym_pct",
        "dj45_rsi_ft", "dj45_rsi_jh", "dj45_ct_ms", "dj45_ft_ms", "dj45_h_cm",
        "imtp_pf_n", "sl_imtp_l_n", "sl_imtp_r_n", "hip_ext_iso_n", "hip_system_weight_n", "ankle_ext_iso_n",
        "pogo_free_rsr", "pogo_selected_rsr", "pogo_selected_rsi", "straight10_rsi_ft", "hop10_asym_pct",
    ):
        p.pop(key, None)
    jump_keys = {"CMJ":"cmj_h_cm","SJ":"sj_h_cm","CMJA":"cmja_h_cm","SJA":"sja_h_cm"}
    cmj_kinetic_keys = (
        "cmj_h_imp_cm", "cmj_h_ft_cm", "cmj_ttt_ms", "reported_rsi_mod", "cmj_pf_n",
        "cmj_pf_l_n", "cmj_pf_r_n", "cmj_pf_bw", "cmj_peak_power_w_kg", "cmj_con_impulse_ns",
        "cmj_con_impulse_100ms_ns", "cmj_p1_ns", "cmj_p2_ns", "cmj_epf_bw", "cmj_depth_cm",
        "cmj_edrfd_n_s_kg", "cmj_ecc_peak_power_w_kg", "cmj_landing_peak_n_kg",
        "cmj_asym_ecc", "cmj_asym_power", "cmj_asym_con", "cmj_con_rfd_100_n_s", "cmj_ecc_rfd_100_n_s",
    )
    primary_cmj_src = session.get("summary", {}).get("primary_cmj_source")
    has_adopted_cmj = any(r["status"] == ADOPTED and r["kind"] == "CMJ" for r in rows)
    if not has_adopted_cmj:
        for k_drop in cmj_kinetic_keys:
            p.pop(k_drop, None)
    chosen_cmja = [r for r in rows if r["chosen"] and r["kind"] == "CMJA"]
    if len(chosen_cmja) > 1:
        raise ValueError("试次索引中存在多条 CMJA 入选试次，请核对。")
    uniform = {}
    jump_methods = {}
    notes = []
    tts_masses = []
    for r in rows:
        if r["chosen"] and r["kind"] == "CMJA" and r["uniform"]:
            p["cmja_selected_h_cm"] = r["uniform"]
        if r["status"] != ADOPTED:
            continue
        kind, score, side = r["kind"], r["score"], (r["side"] or "").lower()
        if kind in JUMPS:
            key = jump_keys.get(kind) or f"{kind.lower()}_{side}_h_cm"
            h_method = parse_height_method_label(r.get("unit"))
            p[key] = score
            jump_methods[key] = h_method
            if r["uniform"]:
                uniform[key] = r["uniform"]
            if kind == "SJ":
                p["sj_h_m"] = score / 100.0
                p["sj_height_method"] = h_method
                p["sj_trial_index"] = r["index"]
                has_local_conflict = bool(r.get("samples")) and (
                    (r.get("qc") and r["qc"] not in ("SJ_STANDARD", "VALID"))
                    or r.get("quality") in ("REFERENCE_ONLY", "INVALID_FOR_SCORING")
                )
                if has_local_conflict:
                    qc_code_str = str(r.get("qc") or "")
                    p["sj_qc_status"] = (
                        "device_adopted_local_predip_conflict"
                        if "PRE_DIP" in qc_code_str
                        else "device_adopted_local_qc_conflict"
                    )
                    p["sj_local_qc_code"] = qc_code_str
                    notes.append(
                        f"设备判定 SJ 第 {r['index']} 次合格（原成绩 {score:g} cm），但本地波形质控检出"
                        + ("明显预下沉" if "PRE_DIP" in qc_code_str else "静止起点或动作异常")
                        + f"（{qc_code_str}）：已保留设备原分，正式处方 EUR 挂起至人工复核。"
                    )
                else:
                    p["sj_qc_status"] = "valid"
            elif kind == "CMJ":
                p["cmj_trial_index"] = r["index"]
                matched_cmj_wf = (
                    primary_cmj_src is not None
                    and primary_cmj_src.get("test_type") == "CMJ"
                    and primary_cmj_src.get("trial_index") == r["index"]
                )
                if not matched_cmj_wf:
                    for k_drop in cmj_kinetic_keys:
                        p.pop(k_drop, None)
                    if not r.get("samples"):
                        session["primary_waveform"] = None
                        if any(t.get("samples") for t in rows):
                            notes.append(
                                f"索引已采用 CMJ 第 {r['index']} 次（原成绩 {score:g} cm）缺少对应力曲线，主波形显示缺口，不以其他试次替代。"
                            )
                    elif primary_cmj_src is not None:
                        notes.append(
                            f"索引已采用 CMJ 第 {r['index']} 次成绩，与本地默认动力学试次"
                            f"（{primary_cmj_src.get('test_type')} #{primary_cmj_src.get('trial_index')}）不同，已清空跨试次动力学字段避免混拼。"
                        )
                else:
                    local_recomp = r.get("metrics", {}).get("h_imp_cm" if h_method != "ft" else "h_ft_cm")
                    if local_recomp is not None and abs(float(local_recomp) - float(score)) > 0.25:
                        notes.append(
                            f"CMJ 第 {r['index']} 次同试次对照：设备原成绩 {score:g} cm，本地该试次复算 {local_recomp:g} cm（属同一跳算法差异，非跨试次混拼）。"
                        )
                p.update(cmj_h_m=score / 100.0, cmj_protocol="akimbo", cmj_height_method=h_method)
                if h_method == "impulse":
                    p["cmj_h_imp_cm"] = score
                elif h_method == "ft":
                    p["cmj_h_ft_cm"] = score
                    p.pop("cmj_h_imp_cm", None)
                    p.pop("reported_rsi_mod", None)
                else:
                    p.pop("cmj_h_imp_cm", None)
                    p.pop("cmj_h_ft_cm", None)
                    p.pop("reported_rsi_mod", None)
        elif kind == "TTS" and (r["box_cm"] or 30) == 30:
            is_ms = bool(re.search(r"(?<![a-z/])ms(?![a-z/])", (r.get("unit") or "").lower()))
            p[f"tts_{side}_ms"] = score if is_ms else round(score*1000, 6)
            if r["mass_kg"]:
                tts_masses.append(r["mass_kg"])
        elif kind == "ASH_I":
            p[f"ash_i_{side}_n" if side else "prone_press_peak_n"] = score
        elif kind == "POGO_FREE":
            p["pogo_free_rsr"] = score
            hops = r["metrics"].get("pogo_rebounds_all", [])
            chosen = [h for h in hops if h["hop_index"] in r["hops"] and h["valid_for_scoring"]]
            if chosen and len(chosen) == len(r["hops"]):
                p["pogo_selected_rsr"] = sum(h["ft_gct_raw"] for h in chosen) / len(chosen)
                p["pogo_selected_rsi"] = sum(h["rsi_jh_raw"] for h in chosen) / len(chosen)
            elif r["hops"]:
                notes.append("直腿跳现场选中序号未能全部匹配，仅保留设备原成绩。")
        elif kind == "SL_IMTP":
            p[f"sl_imtp_{side}_n"] = score
        elif kind in ("IMTP","HIP_ISO","ANKLE_ISO"):
            p[{"IMTP":"imtp_pf_n","HIP_ISO":"hip_ext_iso_n","ANKLE_ISO":"ankle_ext_iso_n"}[kind]] = score
            if kind == "HIP_ISO" and r["metrics"].get("support_n"):
                p["hip_system_weight_n"] = r["metrics"]["support_n"]

    if tts_masses:
        ref_tts_kg = sum(tts_masses) / len(tts_masses)
        p["tts_reference_kg"] = round(ref_tts_kg, 3)
        if not p.get("bw_kg"):
            p["bw_kg"] = round(ref_tts_kg, 3)
    if p.get("cmj_protocol") == "akimbo" and p.get("cmj_h_cm") and p.get("cmja_h_cm"):
        if {jump_methods.get("cmja_h_cm", "unspecified"), p.get("cmj_height_method", "unspecified")} != {"impulse", "ft"}:
            p["arm_swing_gain_cm"] = p["cmja_h_cm"] - p["cmj_h_cm"]
            p["arm_swing_gain_pct"] = p["arm_swing_gain_cm"] / p["cmj_h_cm"] * 100
    shoulders = [p[k] for k in ("ash_i_l_n","ash_i_r_n") if p.get(k)]
    if shoulders:
        p["prone_press_peak_n"] = min(shoulders)
    times = [p[k] for k in ("tts_l_ms","tts_r_ms") if p.get(k) is not None]
    if times:
        p.update(tts_30_ms=max(times),tts_stable_end=True,tts_qc_status="valid")
    if not p.get("bw_kg"):
        raise ValueError("仅导入试次索引时需要参考体重，或请同时选择含静站记录的波形文件。")
    summary = session["summary"]
    summary["waveform_best_jumps"] = summary["best_jumps"].copy()
    summary["waveform_eur"] = summary.get("eur", {}).copy()
    is_imp_cmj = p.get("cmj_protocol") == "akimbo" and p.get("cmj_height_method") == "impulse"
    is_imp_sj = p.get("sj_height_method") == "impulse" and p.get("sj_qc_status") == "valid"
    cmj_imp = p.get("cmj_h_cm") if is_imp_cmj else None
    sj_imp = p.get("sj_h_cm") if is_imp_sj else None
    eur_eval = evaluate_eur_pair(p, p)
    summary["best_jumps"].update(
        cmj_imp_cm=cmj_imp,
        sj_imp_cm=sj_imp,
        cmja_imp_cm=p.get("cmja_h_cm") if jump_methods.get("cmja_h_cm") == "impulse" else None,
        sj_qc_status=p.get("sj_qc_status", "unmeasured"),
    )
    eur_summary = summary.setdefault("eur", {})
    eur_summary["standard_impulse_eur"] = eur_eval["standard_impulse_eur"]
    eur_summary["active_eur"] = eur_eval["eur"]
    eur_summary["active_eur_method"] = eur_eval["meta"].get("method")
    eur_summary["eur_status"] = eur_eval["meta"].get("status")
    eur_summary["eur_reason"] = eur_eval["meta"].get("reason")
    if eur_eval["warning"]:
        notes.append(eur_eval["warning"]["message"])
    summary["arm_swing_gain"] = dict(gain_cm=p.get("arm_swing_gain_cm"), gain_pct=p.get("arm_swing_gain_pct"))
    counts.update(total=len(rows), measured=sum(bool(r["samples"]) for r in rows))
    p["csv_results"] = {"counts":counts,"trials":rows,"notes":notes,"uniform":uniform,"jump_methods":jump_methods}
    session["summary"]["device_counts"] = counts
    return session


def parse_files(files):
    if not isinstance(files, list) or not 1 <= len(files) <= 24:
        raise ValueError("请选择组测 CSV 或包含试次索引的 ZIP。")
    inputs = {}
    register = {}
    for file in files:
        if not isinstance(file, dict) or not isinstance(file.get("name"), str):
            raise ValueError("文件需要提供名称和 CSV 内容。")
        name, text = file.get("name"), file.get("text")
        if not name or not isinstance(text,str) or name in inputs:
            raise ValueError("导入文件名重复或内容不完整。")
        if is_register(text):
            if register:
                raise ValueError("一次只导入一份试次索引及其配套波形。")
            register = _index(text)
        else:
            inputs[name] = text
    trials = []
    matched = set()
    for name in sorted(inputs):
        text = inputs[name]
        if not register and ("unscored" in name.lower() or "未计分" in name):
            continue
        parsed = parse_partner_csv(text, filename=name)
        for rt in parsed["trials"]:
            if register:
                sess_tag = _reg_session_tag(rt)
                key = _key(rt["athlete_id"], rt["test_date"], rt["test_type"], rt["trial_index"], rt["leg_label"], rt.get("drop_cm"), sess_tag)
                info = register.get(key)
                if info is None and sess_tag.endswith("|day"):
                    # Fallback match if register carries explicit session tag while waveform file omitted it
                    alt_keys = [
                        k for k in register
                        if k[:6] == key[:6] and k not in matched
                    ]
                    if len(alt_keys) == 1:
                        key = alt_keys[0]
                        info = register[key]
                        rt["external_session_id"] = info.get("external_session_id") or info.get("场次编号") or info.get("组测场次") or None
                        rt["batch_id"] = info.get("batch_id") or info.get("批次编号") or info.get("批次") or None
                        rt["source_org"] = info.get("source_org") or info.get("机构") or info.get("来源机构") or ""
                if info is None or key in matched:
                    raise ValueError(f"{name} 出现重复或无法与索引匹配的试次 {key[:6]}。")
                if info.get("波形行数") and int(info["波形行数"]) != rt["sample_rows"]:
                    raise ValueError(f"{name} 的试次 {key[:6]} 波形行数与索引不符。")
                if info.get("开始时间（北京时间）") and rt.get("test_time") and info["开始时间（北京时间）"] != rt["test_time"]:
                    raise ValueError(f"{name} 的试次 {key[:6]} 开始时间与索引不符。")
                if info.get("波形文件") and info["波形文件"] != name:
                    raise ValueError(f"{name} 与索引中的波形文件名不一致。")
                for col, samples in (("左板点数", "t_left"), ("右板点数", "t_right")):
                    if info.get(col) and int(info[col]) != len(rt[samples]):
                        raise ValueError(f"{name} 的试次 {key[:6]} {col}与索引不符。")
                if rt["test_type"] == "ASH_I":
                    rt["scoring_origin_s"] = _number(info.get("肩等长评分原点 (s)"))
                rt["index_row"] = info
                if info.get("落地稳定测试参考体重 (kg)"):
                    rt["explicit_bw_kg"] = _number(info["落地稳定测试参考体重 (kg)"])
                matched.add(key)
            trials.append(rt)
    if inputs and register and len(matched) != len(register):
        required = [r.get("波形文件") or r["test_type"] for k,r in register.items() if k not in matched and r["原组测状态"] != REJECTED]
        if required:
            raise ValueError("索引与计分波形不完整，请一并选择 " + "、".join(sorted(set(required))))
    if not trials and not register:
        raise ValueError("没有可计分的波形。未计分试次须随索引保留。")
    shared = dict(encoding="utf-8",delimiter=",",file_metadata={},trials=trials,trial_count=len(trials))
    result = process_trials(shared)
    if not register:
        return result
    sessions = {(s["athlete_id"], s["test_date"], s.get("session_key", "|day")): s for s in result["athlete_sessions"]}
    ledger = defaultdict(list)
    signals = {
        _key(
            t["athlete_id"], t["test_date"], t["test_type"], t["trial_index"],
            t["index_side"], t.get("drop_cm"), s.get("session_key", "|day"),
        ): t
        for s in sessions.values()
        for t in s["trials"]
    }
    for (aid, day, kind, index, side, box_k, sess_tag), r in register.items():
        s_bucket = (aid, day, sess_tag)
        if s_bucket not in sessions:
            name = r.get("队员") or aid
            ext_r = str(r.get("external_session_id") or r.get("场次编号") or r.get("组测场次") or "").strip() or None
            bat_r = str(r.get("batch_id") or r.get("批次编号") or r.get("批次") or "").strip() or None
            org_r = str(r.get("source_org") or r.get("机构") or r.get("来源机构") or "").strip()
            time_r = str(r.get("开始时间（北京时间）") or "").strip()
            wb_p = dict(athlete_id=aid, athlete_name=name, test_date=day, sport_position="general")
            if ext_r:
                wb_p["external_session_id"] = ext_r
            if bat_r:
                wb_p["batch_id"] = bat_r
            if org_r:
                wb_p["source_org"] = org_r
            if time_r:
                wb_p["session_time"] = time_r
            sessions[s_bucket] = dict(
                athlete_id=aid, athlete_name=name, test_date=day, session_key=sess_tag,
                session_time=time_r, external_session_id=ext_r, batch_id=bat_r, source_org=org_r,
                primary_waveform=None, trials=[], workbench_payload=wb_p,
                summary=dict(
                    best_jumps={"sj_qc_status": "unmeasured"},
                    trial_counts=dict(valid=0, reference_only=0, invalid_for_scoring=0, total=0),
                    mass_qc={"drift_warnings": []},
                ),
            )
        tr = signals.get((aid, day, kind, index, side, box_k, sess_tag), dict(test_type=kind, trial_index=index))
        tr = dict(tr, tested_leg=side or tr.get("tested_leg"))
        ledger[s_bucket].append(_record(r, tr))
    result["athlete_sessions"] = [_import_scores(s, ledger[key]) for key, s in sessions.items()]
    result["total_trials"] = len(register)
    return result


def waveform_results(trials):
    """Keep trial-level computed evidence even for files without a device register."""
    labels = {"VALID": "有效", "REFERENCE_ONLY": "仅参考", "INVALID_FOR_SCORING": "未计分"}
    names = {"SL_CMJ": "单腿反向跳", "SL_SJ": "单腿静蹲跳", "SJA": "摆臂静蹲跳", "SJ": "叉腰静蹲跳",
             "CMJA": "摆臂反向跳", "CMJ": "叉腰反向跳", "POGO_FREE": "自由直腿跳",
             "ASH_I": "肩部 I 位等长", "TTS": "落地稳定"}
    rows = []
    for t in trials:
        r = _record({"原组测状态": labels[t["qc_status"]], "原合格成绩": None,
                     "原指标及单位": "", "test_type": t["source_type"], "开始时间（北京时间）": t.get("test_time"),
                     "动作": names.get(t["test_type"], t["test_type"])}, t)
        rows.append(r)
    return {"local": True, "trials": rows, "notes": []}

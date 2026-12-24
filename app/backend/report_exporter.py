"""
Bilingual LaTeX (.tex) & Printable Clinical HTML/PDF Report Generator.
Produces publication-grade diagnostic reports directly from deterministic engine outputs.
"""

from __future__ import annotations

import html
from datetime import datetime
from typing import Any


def _tex_escape(text: Any) -> str:
    s = str(text if text is not None else "-")
    replacements = [
        ("\\", r"\textbackslash{}"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
    ]
    mapping = dict(replacements)
    return "".join(mapping.get(ch, ch) for ch in s)


def coach_lines(diagnosis, prescription, brief=None, tier="regular", focus=""):
    if brief is None:
        from .coach import coach_brief
        brief = coach_brief(diagnosis, prescription)
    bundle = brief.get("tiers", {}).get(tier) or brief.get("tiers", {}).get("regular")
    if not bundle:
        yield brief["headline"]
        yield brief["action"]
        for section in brief.get("decision", []):
            for line in section["lines"]:
                yield section["title"] + " · " + line
        return
    selected = next((c for c in bundle["choices"] if c["choice_id"] == focus), bundle["choices"][0])
    title = bundle["headline"] if selected["recommended"] or bundle["review"] == "stop" else "本阶段选择 · " + selected["title"]
    yield f"{bundle['tier_label']} · {title}"
    yield "本次安排 · " + selected["action"]
    for item in bundle["dimensions"]:
        if item["measurable"]:
            yield item["title"] + " · " + item["summary"]
    conversion = bundle.get("conversion")
    if conversion:
        yield "力量转化 · " + conversion["note"]
    for section in selected.get("decision", []):
        for line in section["lines"]:
            yield section["title"] + " · " + line
    comparison = brief.get("comparison") or {}
    if comparison.get("pairs"):
        yield "与 " + comparison["date"] + " 相比 · " + "，".join(
            f"{p['label']} {p['before']} → {p['now']}（{p['change']}）" for p in comparison["pairs"])
    if not selected.get("decision"):
        yield "复测看什么 · " + selected["plan"]["retest_goal"]


def standard_lines(diagnosis):
    f = diagnosis["standards"]
    m, p = f["monitoring"], f["phase"]
    groups = {"GOLD", "PURPLE", "WHITE"}
    labels = [f["label"]] if f["group"] in groups else []
    if f["today"] in groups:
        labels.append("当日 " + f["today_label"])
    if labels:
        yield "CMJ · " + " / ".join(labels) + " · " + f["version"]
    if f["group"] in groups:
        yield " / ".join(step for step in f["trace"] if "未测" not in step)
    if m["flag"] != "INSUFFICIENT":
        status = "mRSI 下降" if m["flag"] == "REVIEW" else m["flag"]
        baseline = f" · 基线 {m['baseline']}" if m["baseline"] is not None else ""
        yield f"个人监测 {status}{baseline} · {m['note']}"
    if m["drop_pct"] is not None:
        yield f"本次较基线下降 {m['drop_pct']:.2f}% · 高负荷容量系数 {diagnosis['readiness']['volume_coeff']:.2f}"
    if diagnosis["derived"]["imtp_is_proxy"]:
        yield "IMTP 与 DSI 为回归估算，未用于正式分组。"
    yield f"向心净冲量 {p['total'] if p['total'] is not None else '—'} N·s · {p['quartile'] or '未分档'} · P1 / P2 = {p['p1'] if p['p1'] is not None else '—'} / {p['p2'] if p['p2'] is not None else '—'} · {p['quadrant'] or p['note']}"
    yield from f["actions"]
    yield "图 1 为精英双脚助跑跳样本，图 3–6 为篮球分位。训练参考不能单独用于伤病诊断。"
    for r in f["rows"]:
        if r["value"] is not None:
            yield f"{r['label']} {r['value']:.5g} {r['unit']} · {r['result']} · {r['reference']}（{r['source']}）"
    if not diagnosis["waveform_attached"]:
        yield "本次只有汇总成绩，没有原始双板曲线，不作波形或 MBDI 判读。"


def _decision_label_cn(card: dict[str, Any]) -> str:
    kind = card.get("card_kind", "actionable")
    if kind == "mandatory_hold":
        return "强制保护"
    if kind == "informational":
        return "状态告知"
    st = str(card.get("coach_decision") or "pending").lower()
    if card.get("stale_prior_decision"):
        return "过期需重审"
    return {
        "pending": "待确认 (PENDING)",
        "accepted": "已采纳 (ACCEPTED)",
        "modified": "修改后采用 (MODIFIED)",
        "rejected": "已驳回 (REJECTED)",
        "revoked": "已撤回待重审 (REVOKED)",
    }.get(st, "待确认 (PENDING)")


def _fmt_metric_tex(val: Any, suffix: str = "") -> str:
    if val is None or val == "-":
        return "未测"
    return f"{val}{suffix}"


def _fmt_metric_html(val: Any, suffix: str = "") -> str:
    if val is None:
        return "未测"
    v = round(val, 4) if isinstance(val, float) else val
    return f"{html.escape(str(v))}{suffix}"


def _plan_exercise(slot):
    return "暂缓高冲击训练" if slot["exercise"] == "待复核" else slot["exercise"]


def generate_latex_report(
    athlete: dict[str, Any],
    diagnosis: dict[str, Any],
    prescription: dict[str, Any],
    mf_data: dict[str, Any] | None = None,
    *, brief=None, tier="regular", focus="",
) -> str:
    """Generates a XeLaTeX-ready bilingual (Chinese/English) biomechanics report."""
    d = {k: "-" if v is None else round(v, 4) if isinstance(v, float) else v
         for k, v in diagnosis["derived"].items()}
    gate_a = {k: "-" if v is None else v for k, v in diagnosis["gates"]["safety_mahalanobis"].items()}
    gate_b = diagnosis["gates"]["bayesian_fatigue"]
    arch = diagnosis["archetype"]
    guidance = "\n".join(_tex_escape(line) + r"\par" for line in coach_lines(diagnosis, prescription, brief, tier, focus))
    tier = diagnosis["tier"]
    ode = diagnosis["ode_tapering"]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    triggered_rows = []
    for st in diagnosis["subtypes"]["triggered"]:
        triggered_rows.append(
            f"    {_tex_escape(st['code'])} & {_tex_escape(st['priority'])} & {_tex_escape(st['name'])} & {_tex_escape(st['observed'])} \\\\"
        )
    if not triggered_rows:
        triggered_rows.append(r"    -- & -- & 已测项未触发亚型，缺测不判定 & -- \\")

    diff_rows = []
    for card in prescription["diff_cards"]:
        tr = card["trace"]
        diff_rows.append(
            f"    \\textbf{{{_tex_escape(card['level'])}}} & {_tex_escape(card['title'])} & "
            f"{_tex_escape(tr['override_action'])} & {_tex_escape(_decision_label_cn(card))} \\\\"
        )

    mf_section = ""
    if diagnosis["waveform_attached"] and mf_data and mf_data.get("available"):
        mf_section = f"""
\\section*{{五、高阶双侧多重分形耦合诊断 / Bilateral Multifractal Analysis (RB-YMFDXA / MBDI)}}
\\begin{{itemize}}
    \\item 微尺度 ($<45\\text{{ms}}$) 双侧去趋势互相关 $\\rho_{{\\text{{DCCA}}}}$: \\texttt{{{mf_data['rho_micro']}}}
    \\item 宏尺度 ($\\ge 60\\text{{ms}}$) 双侧去趋势互相关 $\\rho_{{\\text{{DCCA}}}}$: \\texttt{{{mf_data['rho_macro']}}}
    \\item 双侧发力微时序延迟 (Micro-Phase Lag): \\texttt{{{mf_data['micro_lag_ms']} ms}}
    \\item 多重分形谱宽 $\\Delta\\alpha$: \\texttt{{{mf_data['delta_alpha']}}}，非对称协同风险指数 MBDI: \\textbf{{{mf_data['mbdi_score']}/100 ({_tex_escape(mf_data['risk_level'])})}}
\\end{{itemize}}
"""

    standards_text = "\n".join(_tex_escape(line) + r"\par" for line in standard_lines(diagnosis))
    plan_text = "\n".join(_tex_escape(slot["day"] + " · " + _plan_exercise(slot) + " · " + slot["prescription"]) + r"\par"
                          for slot in prescription["final_weekly_plan"])
    gate_a_p_tex = "未校准 p 值（单侧探索分）" if diagnosis["gates"]["safety_mahalanobis"].get("p_value") is None else f"$p = {gate_a['p_value']}$"
    gate_b_prob = gate_b.get("posterior_prob_pct")
    gate_b_tex = (
        "历史不足 3 场，暂不计算探索分"
        if gate_b_prob is None
        else f"近期波动探索分 = {gate_b_prob}\\%"
    )
    rule_ver = _tex_escape(diagnosis.get("standards", {}).get("version", "fp-rules-2026.12.20"))
    percent_tex = r"\%"
    return f"""% !TEX program = xelatex
\\documentclass[10pt,a4paper]{{article}}
\\usepackage{{ctex}}
\\usepackage[margin=1.8cm]{{geometry}}
\\usepackage{{booktabs,array,xcolor,amsmath,longtable}}
\\definecolor{{ink}}{{HTML}}{{0F172A}}
\\definecolor{{cobalt}}{{HTML}}{{1D4ED8}}
\\definecolor{{crimson}}{{HTML}}{{B91C1C}}
\\definecolor{{tealok}}{{HTML}}{{0F766E}}

\\title{{\\textbf{{力台神经肌肉生物力学诊断与确定性处方报告}} \\\\ \\large Force Plate Neuromuscular Diagnostics \\& Deterministic Prescription Report}}
\\author{{跃力维度 · 力台数据工作台（规则版本 {rule_ver}）}}
\\date{{{now_str}}}

\\begin{{document}}
\\maketitle

\\noindent\\textbf{{运动员 (Athlete):}} {_tex_escape(athlete['name'])} ({_tex_escape(athlete.get('jersey',''))}) \\hfill
\\textbf{{队伍 (Team):}} {_tex_escape(athlete.get('team',''))} \\hfill
\\textbf{{常模库 (Norm):}} {_tex_escape(diagnosis['norm_library']['label'])} \\\\
\\noindent\\textbf{{数据分级 (Tier):}} {_tex_escape(tier['label'])} \\hfill
\\textbf{{测试日期:}} {_tex_escape(diagnosis['normalized_input']['test_date'])} \\hfill
\\textbf{{体重 (BW):}} {d['bw_kg']} kg ({d['bw_n']} N)

\\vspace{{0.4em}}
\\hrule
\\vspace{{0.6em}}

\\section*{{教练速读}}
{guidance}
\\section*{{数据标准与当日调整}}
{standards_text}
\\section*{{一、顶层双门控与耦合定型 / Top-Level Dual Gates \\& Primary Archetype}}
\\begin{{itemize}}
    \\item \\textbf{{主耦合画像 (Primary Archetype):}} {_tex_escape(arch['code'])} · {_tex_escape(arch['name'])} \\\\
          \\emph{{生理瓶颈:}} {_tex_escape(arch['bottleneck'])}
    \\item \\textbf{{门控 A · 安全保护与单侧马氏偏离探索 (Safety \\& Exploratory Mahalanobis Gate):}} \\textbf{{{_tex_escape(gate_a['status'])}}} ---
          $D_M^2 = {gate_a['d_m2']}$ (参考阈值 ${gate_a['critical_99']}$，{gate_a_p_tex})
    \\item \\textbf{{门控 B · 同协议近期波动探索分（不替代个人实测监测）:}} \\textbf{{{_tex_escape(gate_b['status'])}}} ---
          {gate_b_tex} (容量系数 $\\times {diagnosis['readiness']['volume_coeff']}$ / 强度系数 $\\times {diagnosis['readiness']['intensity_coeff']}$)
\\end{{itemize}}

\\section*{{二、12项核心派生生物力学指标 / Derived Biomechanical Metrics}}
\\begin{{center}}
\\begin{{tabular}}{{llllll}}
\\toprule
指标 & 实测/派生值 & 指标 & 实测/派生值 & 指标 & 实测/派生值 \\\\
\\midrule
$\\text{{SQ}}_{{\\text{{rel}}}}$ & {_fmt_metric_tex(d['sq_rel'], ' BW')} & $\\text{{DL}}_{{\\text{{rel}}}}$ & {_fmt_metric_tex(d['dl_rel'], ' BW')} & $\\text{{IMTP}}_{{\\text{{rel}}}}$ & {_fmt_metric_tex(d['imtp_rel'], ' BW')} \\\\
DSI & {_fmt_metric_tex(d['dsi'])} & BCR / PCR & {_fmt_metric_tex(d['bcr'])} & APR (H/K) & {_fmt_metric_tex(d['apr'])}{f" ({d['hk_ratio']})" if d['hk_ratio'] != '-' else ''} \\\\
$\\eta_{{250}}$ & {_fmt_metric_tex(d['eta_250'], percent_tex)} & Peak RFD & {_fmt_metric_tex(d['rfd_peak'], ' N/s')} & EUR (CMJ/SJ) & {_fmt_metric_tex(d['eur'])} \\\\
$\\text{{RSI}}_{{\\text{{mod}}}}$ & {_fmt_metric_tex(d['rsi_mod'], ' m/s')} & $\\text{{RSI}}_{{\\text{{DJ30}}}}$ (CT) & {_fmt_metric_tex(d['dj30_rsi_ft'])}{f" ({d['dj30_ct_ms']}ms)" if d['dj30_ct_ms'] != '-' else ''} & $\\Gamma_{{\\text{{DJ}}}}$ & {_fmt_metric_tex(d['gamma_dj'])} \\\\
$\\text{{RSI}}_{{10/5}}$ & {_fmt_metric_tex(d['rsi_10_5'])} & $K_{{\\text{{rel}}}}$ & {_fmt_metric_tex(d['k_rel'], ' BW/m')} & $\\text{{SDI}}_{{10}}$ & {_fmt_metric_tex(d['sdi_10_pct'], percent_tex)} \\\\
$\\text{{ILA}}_{{\\text{{RSI}}}}$ & {_fmt_metric_tex(d['ila_rsi_pct'], percent_tex)} & USR & {_fmt_metric_tex(d['usr'])} & $\\text{{TTS}}_{{30}}$ & {_fmt_metric_tex(d['tts_30_ms'], ' ms')} \\\\
\\bottomrule
\\end{{tabular}}
\\end{{center}}

\\section*{{三、14亚型布尔扫描命中清单 / Triggered Subtypes (Deterministic Boolean Audit)}}
\\begin{{longtable}}{{p{{1.6cm}}p{{1.0cm}}p{{5.0cm}}p{{8.0cm}}}}
\\toprule
编码 & 优先级 & 亚型名称 & 实测观测向量 \\\\
\\midrule
{chr(10).join(triggered_rows)}
\\bottomrule
\\end{{longtable}}

\\section*{{四、确定性课表 Diff 覆写处方 / Deterministic Prescription Diff (P0 $\\rightarrow$ P3)}}
\\noindent 配比调整: 双侧:单侧 = \\texttt{{{prescription['baseline_ratios']['bilateral']}:{prescription['baseline_ratios']['unilateral']}}} $\\rightarrow$ \\texttt{{{prescription['adjusted_ratios']['bilateral']}:{prescription['adjusted_ratios']['unilateral']}}}；
蹲:拉 = \\texttt{{{prescription['baseline_ratios']['squat']}:{prescription['baseline_ratios']['hinge']}}} $\\rightarrow$ \\texttt{{{prescription['adjusted_ratios']['squat']}:{prescription['adjusted_ratios']['hinge']}}}。
\\begin{{longtable}}{{p{{1.1cm}}p{{4.2cm}}p{{9.0cm}}p{{1.6cm}}}}
\\toprule
层级 & 规则节点 & 覆写处方与量化约束 & 教练确认 \\\\
\\midrule
{chr(10).join(diff_rows)}
\\bottomrule
\\end{{longtable}}

\\subsection*{{当日调整后的训练计划}}
{plan_text or "当前信息不足，先补测，再确定训练负荷。"}
{mf_section}

\\section*{{六、Banister 双室 ODE 训练-恢复探索拟合（研究参考） / Banister ODE Exploratory Fit}}
\\noindent {_tex_escape(ode['summary'])} (拟合 RMSE = {ode['fit_rmse']})。本项仅为探索性参考，不构成负荷保证或赛前减量承诺。

\\section*{{七、临床与复出边界声明 / Clinical \\& Return-to-Play Boundary}}
\\noindent 本报告仅用于体能训练复核与辅助沟通，不构成医学诊断、伤病概率预测或复出医学许可（RTP Clearance）。复出与临床康复决策须由队医/临床康复团队结合症状、体格检查与专项功能评估确定。

\\end{{document}}
"""


def generate_printable_html_report(
    athlete: dict[str, Any],
    diagnosis: dict[str, Any],
    prescription: dict[str, Any],
    mf_data: dict[str, Any] | None = None,
    *, brief=None, tier="regular", focus="", waveform: dict[str, Any] | None = None,
) -> str:
    """Generates a self-contained print/PDF-ready bilingual clinical HTML report."""
    esc = lambda v: html.escape(str("-" if v is None else v))
    d = diagnosis["derived"]
    gate_a = diagnosis["gates"]["safety_mahalanobis"]
    gate_b = diagnosis["gates"]["bayesian_fatigue"]
    arch = diagnosis["archetype"]
    ode = diagnosis["ode_tapering"]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    subtype_rows = "".join(
        f"<tr><td><code>{esc(s['code'])}</code></td><td><b>{esc(s['priority'])}</b></td>"
        f"<td>{esc(s['name'])}</td><td><code>{esc(s['observed'])}</code></td></tr>"
        for s in diagnosis["subtypes"]["triggered"]
    ) or "<tr><td colspan='4'>已测项未触发亚型，缺测不判定</td></tr>"

    diff_rows = "".join(
        f"<tr><td><b>{esc(c['level'])}</b></td><td>{esc(c['title'])}<br><small>{esc(c['trace']['trigger_metric'])}</small></td>"
        f"<td style='color:#64748b;text-decoration:line-through'>{esc(c['trace']['original_action'])}</td>"
        f"<td><b>{esc(c['trace']['override_action'])}</b><br><small>{esc(c['trace']['params_badge'])}</small></td>"
        f"<td>{esc(_decision_label_cn(c))}</td></tr>"
        for c in prescription["diff_cards"]
    )

    mf_html = ""
    if diagnosis["waveform_attached"] and mf_data and mf_data.get("available"):
        mf_html = (
            f"<h2>5. Lab Pro 双侧多重分形耦合诊断 (RB-YMFDXA / MBDI)</h2>"
            f"<p>{esc(mf_data['summary'])}</p>"
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>力台生物力学诊断报告 - {esc(athlete['name'])}</title>
<style>
  body {{ font-family: "Microsoft YaHei UI","PingFang SC",sans-serif; color:#0f172a; margin:24px auto; max-width:960px; font-size:13px; line-height:1.55; }}
  h1 {{ font-size:20px; margin:0 0 4px 0; border-bottom:2px solid #0f172a; padding-bottom:8px; }}
  h2 {{ font-size:14px; margin:18px 0 8px 0; color:#1d4ed8; border-left:3px solid #1d4ed8; padding-left:8px; }}
  .meta {{ display:flex; flex-wrap:wrap; gap:18px; background:#f8fafc; border:1px solid #cbd5e1; padding:10px 14px; margin:10px 0; font-size:12px; }}
  .badge {{ display:inline-block; padding:2px 8px; font-family:Consolas,monospace; font-weight:700; font-size:11px; border:1px solid; }}
  .veto {{ background:#fef2f2; color:#b91c1c; border-color:#fecaca; }}
  .pass {{ background:#ecfdf5; color:#0f766e; border-color:#a7f3d0; }}
  table {{ width:100%; border-collapse:collapse; margin:8px 0; font-size:12px; }}
  th, td {{ border:1px solid #cbd5e1; padding:6px 8px; text-align:left; vertical-align:top; }}
  th {{ background:#f1f5f9; font-weight:600; }}
  code {{ font-family:Consolas,monospace; font-size:11.5px; }}
    tr, .coach {{ break-inside: avoid; }}
    .coach {{ border-top:2px solid #0d8a6a; background:#f4f6f9; padding:10px 14px; border-radius:4px; }}
    .coach p {{ margin:4px 0; }}
    .coach p:first-child {{ font-size:17px; font-weight:700; }}
    .yl-header {{ display:flex; align-items:center; justify-content:space-between; border-bottom:2px solid #1e293b; padding-bottom:10px; margin-bottom:14px; }}
    .yl-brand {{ display:flex; align-items:center; gap:9px; font-weight:800; font-size:16px; color:#111827; }}
    body {{ overflow-wrap:anywhere; }}
  .no-print {{ margin-bottom:14px; }}
  @media print {{ .no-print {{ display:none; }} body {{ margin:0; }} }}
</style>
</head>
<body>
<div class="no-print"><button onclick="window.print()" style="padding:6px 14px;cursor:pointer;">打印 / 另存为 PDF (Print to PDF)</button></div>
<div class="yl-header">
  <div class="yl-brand">
    <svg width="32" height="22" viewBox="0 0 40 28" fill="none" xmlns="http://www.w3.org/2000/svg"><polygon points="5.5,2 11.4,2 14.8,11.4 23.5,2 29.8,2 17.2,15.6 13.2,26 7.6,26 11.6,15.6" fill="#181b22"/><polygon points="21.4,13.4 27.8,8.6 23.4,20.8 35.8,20.8 33.9,26 16.8,26" fill="#e67617"/></svg>
    <span>跃力维度</span>
    <span style="color:#cbd5e1;font-weight:400;">|</span>
    <span style="font-weight:600;color:#475569;font-size:13.5px;">测力台测试报告</span>
  </div>
  <div style="font-family:monospace;font-size:12px;color:#64748b;">{esc(diagnosis['normalized_input']['test_date'])}</div>
</div>
<h1>力台神经肌肉生物力学诊断与训练建议报告 <span style="font-size:12px;font-weight:400;color:#64748b;">Force Plate Clinical Diagnostic Report</span></h1>
<div class="meta">
  <div><b>运动员:</b> {esc(athlete['name'])} {esc(athlete.get('jersey',''))}</div>
  <div><b>测试日期</b> {esc(diagnosis['normalized_input']['test_date'])}</div>
  <div><b>队伍:</b> {esc(athlete.get('team',''))}</div>
  <div><b>常模库:</b> {esc(diagnosis['norm_library']['label'])}</div>
  <div><b>分级:</b> {esc(diagnosis['tier']['label'])}</div>
  <div><b>体重:</b> <code>{d['bw_kg']} kg ({d['bw_n']} N)</code></div>
  <div><b>生成时间:</b> <code>{now_str}</code></div>
</div>

<section class="coach">{''.join('<p>' + esc(line) + '</p>' for line in coach_lines(diagnosis, prescription, brief, tier, focus))}</section>
{_render_report_svg_panel(diagnosis, waveform=waveform)}
<h2>数据标准与当日调整</h2>
<ul>{''.join('<li>' + esc(line) + '</li>' for line in standard_lines(diagnosis))}</ul>
<h2>1. 顶层双门控与主耦合画像 (Top-Level Dual Gates &amp; Archetype)</h2>
<p>
  <span class="badge {'veto' if gate_a['veto'] else 'pass'}">门控 A · 安全/单侧马氏偏离: {esc(gate_a['status'])} (D_M²={esc(gate_a['d_m2'])}, {'未校准 p 值' if gate_a.get('p_value') is None else 'p=' + esc(gate_a['p_value'])})</span>
  &nbsp;
  <span class="badge {'veto' if gate_b['triggered'] else 'pass'}">门控 B · 近期波动探索: {esc(gate_b['status'])} ({'历史不足 3 场' if gate_b.get('posterior_prob_pct') is None else f"探索分={gate_b['posterior_prob_pct']}%"})</span>
</p>
<p><b>主耦合画像:</b> <code>{esc(arch['code'])}</code> {esc(arch['name'])} — {esc(arch['bottleneck'])}</p>

<h2>2. 核心派生指标矩阵 (12+ Derived Metrics)</h2>
<table>
  <tr><th>指标</th><th>数值</th><th>指标</th><th>数值</th><th>指标</th><th>数值</th></tr>
  <tr><td>SQ_rel / DL_rel</td><td><code>{_fmt_metric_html(d['sq_rel'], ' BW')} / {_fmt_metric_html(d['dl_rel'], ' BW')}</code></td><td>IMTP_rel</td><td><code>{_fmt_metric_html(d['imtp_rel'], ' BW')}</code></td><td>DSI (CMJ/IMTP)</td><td><code>{_fmt_metric_html(d['dsi'])}</code></td></tr>
  <tr><td>BCR / PCR</td><td><code>{_fmt_metric_html(d['bcr'])}</code></td><td>APR (H/K)</td><td><code>{_fmt_metric_html(d['apr'])}{f" ({esc(d['hk_ratio'])})" if d['hk_ratio'] is not None else ''}</code></td><td>η250 / RFD</td><td><code>{_fmt_metric_html(d['eta_250'], '%')} / {_fmt_metric_html(d['rfd_peak'], ' N/s')}</code></td></tr>
  <tr><td>CMJ / SJ (EUR)</td><td><code>{_fmt_metric_html(d['cmj_h_cm'], ' cm')} / {_fmt_metric_html(d['sj_h_cm'], ' cm')} ({_fmt_metric_html(d['eur'])})</code></td><td>CMJ-RSImod (TTT)</td><td><code>{_fmt_metric_html(d['rsi_mod'], ' m/s')}{f" ({esc(d['cmj_ttt_ms'])}ms)" if d['cmj_ttt_ms'] is not None else ''}</code></td><td>DJ30 RSI (CT)</td><td><code>{_fmt_metric_html(d['dj30_rsi_ft'])}{f" ({esc(d['dj30_ct_ms'])}ms)" if d['dj30_ct_ms'] is not None else ''}</code></td></tr>
  <tr><td>Γ_DJ (45/30cm)</td><td><code>{_fmt_metric_html(d['gamma_dj'])}</code></td><td>十连跳 RSI10/5 / K_rel</td><td><code>{_fmt_metric_html(d['rsi_10_5'])} / {_fmt_metric_html(d['k_rel'], ' BW/m')}</code></td><td>刚度衰减 SDI10</td><td><code>{_fmt_metric_html(d['sdi_10_pct'], '%')}</code></td></tr>
  <tr><td>单腿失衡 ILA_RSI</td><td><code>{_fmt_metric_html(d['ila_rsi_pct'], '%')}</code></td><td>单腿保有率 USR</td><td><code>{_fmt_metric_html(d['usr'])}</code></td><td>30cm 落地 TTS</td><td><code>{_fmt_metric_html(d['tts_30_ms'], ' ms')}{f" ({esc(d['land_pf_bw'])}BW)" if d['land_pf_bw'] is not None else ''}</code></td></tr>
</table>

<h2>3. 14 亚型布尔扫描命中审计 (Deterministic Subtype Audit)</h2>
<table>
  <tr><th>编码</th><th>优先级</th><th>亚型名称</th><th>实测观测向量</th></tr>
  {subtype_rows}
</table>

<h2>4. P0–P3 确定性课表 Diff 覆写清单 (White-Box Prescription Trace)</h2>
<p>配比重构：双:单 <code>{prescription['baseline_ratios']['bilateral']}:{prescription['baseline_ratios']['unilateral']} → {prescription['adjusted_ratios']['bilateral']}:{prescription['adjusted_ratios']['unilateral']}</code>；蹲:拉 <code>{prescription['baseline_ratios']['squat']}:{prescription['baseline_ratios']['hinge']} → {prescription['adjusted_ratios']['squat']}:{prescription['adjusted_ratios']['hinge']}</code>。</p>
<table>
  <tr><th>层级</th><th>触发节点与依据</th><th>原周计划</th><th>确定性覆写动作与参数</th><th>状态</th></tr>
  {diff_rows}
</table>

<h3>当日调整后的训练计划</h3>
<table><tr><th>日程</th><th>模块</th><th>动作</th><th>执行说明</th></tr>
{''.join('<tr>' + ''.join('<td>' + esc(_plan_exercise(slot) if k == 'exercise' else slot[k]) + '</td>' for k in ('day','slot','exercise','prescription')) + '</tr>' for slot in prescription["final_weekly_plan"]) or '<tr><td colspan="4">当前信息不足，先补测，再确定训练负荷。</td></tr>'}
</table>
{mf_html}

<h2>6. 跨周期 ODE 训练-恢复探索拟合（研究参考，非赛前减量承诺）</h2>
<p>{esc(ode['summary'])} (拟合 RMSE=<code>{ode['fit_rmse']}</code>)</p>
<div style="margin-top:14px;padding:10px 12px;border:1px solid #f59e0b;background:#fffbeb;border-radius:4px;font-size:12px;">
  <b>临床与复出边界声明：</b>本报告仅供体能教练与科研人员复核训练数据，不构成医学诊断、伤病概率预测或复出医学许可（RTP Clearance）。伤后复出与医疗康复决策须由队医/临床团队结合症状、体征与专项功能评估确定。规则版本：<code>{esc(diagnosis.get('standards', {}).get('version', ''))}</code>。
</div>
</body>
</html>
"""


def _render_report_svg_panel(diagnosis: dict[str, Any], waveform: dict[str, Any] | None = None) -> str:
    """#16: Builds zero-JS self-contained vector <svg> visual panels for the printable clinical HTML/PDF report."""
    tb = diagnosis.get("standards", {}).get("tier_benchmarks", [])
    mcp_is_est = bool((diagnosis.get("derived") or {}).get("mcp_is_est"))
    measured = [r for r in tb if r.get("value") is not None and not (r.get("key") == "mcp_w_kg" and mcp_is_est)][:6]
    bars_svg = ""
    if measured:
        rows_y = []
        for idx, r in enumerate(measured):
            y = 26 + idx * 28
            grade = r.get("grade", "")
            color = (
                "#64748b" if grade == "ungraded"
                else "#0f766e" if grade == "elite"
                else ("#1d4ed8" if grade == "regular" else ("#b91c1c" if grade == "severe" else "#d97706"))
            )
            pct = (
                50 if grade == "ungraded"
                else 90 if grade == "elite"
                else (64 if grade == "regular" else (28 if grade == "severe" else 42))
            )
            w_bar = round(170 * pct / 100.0, 1)
            lbl = html.escape(str(r.get("plain_label") or r.get("label"))[:11])
            val_txt = html.escape(f"{r['value']:g} {r.get('unit','')} ({r.get('grade_label','')})".strip())
            rows_y.append(
                f'<text x="8" y="{y+11}" font-size="11" fill="#1e293b">{lbl}</text>'
                f'<rect x="142" y="{y}" width="170" height="13" rx="4" fill="#e2e8f0"/>'
                f'<rect x="142" y="{y}" width="{w_bar}" height="13" rx="4" fill="{color}"/>'
                f'<line x1="{142 + 170*0.48:.1f}" y1="{y-2}" x2="{142 + 170*0.48:.1f}" y2="{y+15}" stroke="#475569" stroke-dasharray="2,2"/>'
                f'<line x1="{142 + 170*0.78:.1f}" y1="{y-2}" x2="{142 + 170*0.78:.1f}" y2="{y+15}" stroke="#0f766e" stroke-dasharray="2,2"/>'
                f'<text x="320" y="{y+11}" font-size="10.5" fill="{color}" font-weight="600">{val_txt}</text>'
            )
        h_left = 34 + len(measured) * 28
        bars_svg = (
            f'<svg viewBox="0 0 465 {h_left}" width="100%" style="max-width:465px;border:1px solid #cbd5e1;border-radius:6px;background:#ffffff;">'
            f'<text x="8" y="16" font-size="11.5" font-weight="700" fill="#0f172a">关键实测指标双档定位（虚线：普通线 / 精英线）</text>'
            f'{"".join(rows_y)}</svg>'
        )

    wf_svg = ""
    series = (waveform or {}).get("series") or {}
    t_ms = series.get("t_ms") or []
    fz_l = series.get("fz_l_bw") or []
    fz_r = series.get("fz_r_bw") or []
    fz_tot = series.get("fz_bw") or []
    if len(t_ms) >= 10 and len(fz_tot) == len(t_ms):
        t0, t1 = float(t_ms[0]), max(float(t_ms[-1]), float(t_ms[0]) + 1.0)
        ymax = max(max(fz_tot), 2.5) * 1.08
        def _pts(arr):
            pts = []
            for tx, val in zip(t_ms, arr):
                px = 34 + (float(tx) - t0) / (t1 - t0) * 405.0
                py = 168 - (max(0.0, float(val)) / ymax) * 134.0
                pts.append(f"{px:.1f},{py:.1f}")
            return " ".join(pts)
        y_bw = 168 - (1.0 / ymax) * 134.0
        l_poly = f'<polyline fill="none" stroke="#0d9488" stroke-width="1.5" points="{_pts(fz_l)}"/>' if len(fz_l) == len(t_ms) else ""
        r_poly = f'<polyline fill="none" stroke="#8b5cf6" stroke-width="1.5" points="{_pts(fz_r)}"/>' if len(fz_r) == len(t_ms) else ""
        wf_svg = (
            '<svg viewBox="0 0 455 194" width="100%" style="max-width:455px;border:1px solid #cbd5e1;border-radius:6px;background:#ffffff;">'
            '<text x="10" y="16" font-size="11.5" font-weight="700" fill="#0f172a">实测双板垂直力-时间曲线 (BW) · 总力(蓝) / 左(青) / 右(紫)</text>'
            f'<line x1="34" y1="{y_bw:.1f}" x2="439" y2="{y_bw:.1f}" stroke="#94a3b8" stroke-dasharray="3,3"/>'
            f'<text x="6" y="{y_bw+3:.1f}" font-size="9.5" fill="#64748b">1BW</text>'
            '<line x1="34" y1="168" x2="439" y2="168" stroke="#cbd5e1"/>'
            f'{l_poly}{r_poly}'
            f'<polyline fill="none" stroke="#1d4ed8" stroke-width="2.0" points="{_pts(fz_tot)}"/>'
            f'<text x="34" y="184" font-size="9.5" fill="#64748b">{t0:.0f} ms</text>'
            f'<text x="398" y="184" font-size="9.5" fill="#64748b">{t1:.0f} ms</text>'
            '</svg>'
        )
    if not bars_svg and not wf_svg:
        return ""
    return f'<div style="display:flex;flex-wrap:wrap;gap:12px;margin:12px 0;align-items:flex-start;">{bars_svg}{wf_svg}</div>'


def generate_squad_leaderboard_html(squad: dict[str, Any], tier: str = "regular") -> str:
    """#15/#4: Generates a printable 1-page Team Leaderboard HTML table sorted by jump height / readiness."""
    esc = lambda v: html.escape(str("—" if v is None else v))
    tier_label = "精英高水平组" if tier == "elite" else "普通训练组"
    roster = list(squad.get("roster") or [])
    roster.sort(key=lambda r: (r["key_metrics"].get("rsi_mod") or -1, r["key_metrics"].get("bw_kg") or 0), reverse=True)
    rows_html = []
    for idx, r in enumerate(roster, start=1):
        a = r["athlete"]
        km = r["key_metrics"]
        tinfo = (r.get("coach_tags") or {}).get(tier) or {}
        light = r["readiness"]["light"]
        l_txt = {"GREEN": "已测指标正常", "AMBER": "需复核控量", "RED": "暂缓高负荷"}.get(light, "待复核")
        l_cls = "pass" if light == "GREEN" else ("veto" if light == "RED" else "warn")
        focus = {
            "asymmetry": "左右不均衡", "strength": "绝对力量弱",
            "elasticity": "力量转化与弹性弱", "balanced": "三项达标",
            "hold": "暂缓高冲击 · 复核", "partial": "部分缺测 · 待补齐",
        }.get(tinfo.get("primary"), "待补齐评估")
        ila_cell = f"{esc(km['ila_rsi_pct'])}%" if km.get("ila_rsi_pct") is not None else "—"
        rows_html.append(
            f"<tr><td>{idx}</td><td><b>{esc(a['name'])}</b> <small>{esc(a.get('jersey',''))}</small></td>"
            f"<td>{esc(r['test_date'])}</td><td>{esc(km.get('bw_kg'))}</td>"
            f"<td>{esc(round(km['rsi_mod'], 2) if km.get('rsi_mod') is not None else None)}</td>"
            f"<td>{esc(round(km['dj30_rsi_ft'], 2) if km.get('dj30_rsi_ft') is not None else None)}</td>"
            f"<td>{esc(round(km['imtp_rel'], 2) if km.get('imtp_rel') is not None and not km.get('imtp_is_proxy') else None)}</td>"
            f"<td>{ila_cell}</td><td>{esc(km.get('tts_30_ms'))}</td>"
            f"<td><span class='badge {l_cls}'>{esc(l_txt)}</span></td>"
            f"<td><b>{esc(focus)}</b></td></tr>"
        )
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><title>全队力台测试横向排名总表</title>
<style>
  body {{ font-family:"Microsoft YaHei UI","PingFang SC",sans-serif; color:#0f172a; margin:22px auto; max-width:1060px; font-size:12.5px; }}
  h1 {{ font-size:19px; margin:0 0 6px 0; border-bottom:2px solid #0f172a; padding-bottom:6px; }}
  table {{ width:100%; border-collapse:collapse; margin-top:12px; }}
  th, td {{ border:1px solid #cbd5e1; padding:6px 8px; text-align:left; }}
  th {{ background:#0f3d68; color:#fff; }}
  tr:nth-child(even) {{ background:#f8fafc; }}
  .badge {{ padding:2px 7px; border-radius:4px; font-size:11px; border:1px solid #cbd5e1; }}
  .pass {{ background:#ecfdf5; color:#0f766e; border-color:#a7f3d0; }}
  .warn {{ background:#fffbeb; color:#b45309; border-color:#fde68a; }}
  .veto {{ background:#fef2f2; color:#b91c1c; border-color:#fecaca; }}
  @media print {{ .no-print {{ display:none; }} body {{ margin:0; }} }}
</style></head><body>
<div class="no-print" style="margin-bottom:10px;"><button onclick="window.print()" style="padding:6px 14px;cursor:pointer;">打印全队总表 / 另存为 PDF</button></div>
<h1>全队力台神经肌肉测试横向排名总表（参考档位：{esc(tier_label)}）</h1>
<div style="color:#475569;font-size:12px;">在册人数：{len(roster)} 人 · 生成时间：{now_str} · 按起跳反应效率排序（空缺项不计零）</div>
<table>
  <thead><tr><th>序号</th><th>姓名 / 号码</th><th>最近测试</th><th>体重(kg)</th><th>起跳效率 mRSI</th><th>30cm反弹 RSI</th><th>实测上拉(BW)</th><th>单脚左右差</th><th>落地站稳(ms)</th><th>状态灯</th><th>本档训练重点</th></tr></thead>
  <tbody>{''.join(rows_html) or '<tr><td colspan="11">暂无队员记录</td></tr>'}</tbody>
</table></body></html>"""

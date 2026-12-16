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
    yield f"CMJ · {f['label']} / 当日 {f['today_label']} · {diagnosis['readiness']['light_label']} · {f['version']}"
    yield " / ".join(f["trace"])
    yield f"个人监测 {m['flag']} · 基线 {m['baseline'] or '待测'} · {m['note']}"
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
            f"{_tex_escape(tr['override_action'])} & {_tex_escape(card['coach_decision'].upper())} \\\\"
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
    plan_text = "\n".join(_tex_escape(slot["day"] + " · " + slot["exercise"] + " · " + slot["prescription"]) + r"\par"
                          for slot in prescription["final_weekly_plan"])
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
\\author{{力台数据解读工作台 · 确定性算法内核}}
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
    \\item \\textbf{{门控 A · 安全与马氏距离隐性代偿 (Safety \\& Mahalanobis Gate):}} \\textbf{{{_tex_escape(gate_a['status'])}}} ---
          $D_M^2 = {gate_a['d_m2']}$ ($\\chi^2_{{4,0.99}} = {gate_a['critical_99']}$, $p = {gate_a['p_value']}$)
    \\item \\textbf{{门控 B · 贝叶斯下降概率（模型参考）:}} \\textbf{{{_tex_escape(gate_b['status'])}}} ---
          $P(\\Delta_{{\\text{{true}}}} < -\\text{{SWC}}) = {gate_b['posterior_prob_pct']}\\%$ (容量系数 $\\times {diagnosis['readiness']['volume_coeff']}$ / 强度系数 $\\times {diagnosis['readiness']['intensity_coeff']}$)
\\end{{itemize}}

\\section*{{二、12项核心派生生物力学指标 / Derived Biomechanical Metrics}}
\\begin{{center}}
\\begin{{tabular}}{{llllll}}
\\toprule
指标 & 实测/派生值 & 指标 & 实测/派生值 & 指标 & 实测/派生值 \\\\
\\midrule
$\\text{{SQ}}_{{\\text{{rel}}}}$ & {d['sq_rel']} BW & $\\text{{DL}}_{{\\text{{rel}}}}$ & {d['dl_rel']} BW & $\\text{{IMTP}}_{{\\text{{rel}}}}$ & {d['imtp_rel']} BW \\\\
DSI & {d['dsi']} & BCR / PCR & {d['bcr']} & APR (H/K) & {d['apr']} ({d['hk_ratio']}) \\\\
$\\eta_{{250}}$ & {d['eta_250']}\\% & Peak RFD & {d['rfd_peak']} N/s & EUR (CMJ/SJ) & {d['eur']} \\\\
$\\text{{RSI}}_{{\\text{{mod}}}}$ & {d['rsi_mod']} m/s & $\\text{{RSI}}_{{\\text{{DJ30}}}}$ (CT) & {d['dj30_rsi_ft']} ({d['dj30_ct_ms']}ms) & $\\Gamma_{{\\text{{DJ}}}}$ & {d['gamma_dj']} \\\\
$\\text{{RSI}}_{{10/5}}$ & {d['rsi_10_5']} & $K_{{\\text{{rel}}}}$ & {d['k_rel']} BW/m & $\\text{{SDI}}_{{10}}$ & {d['sdi_10_pct']}\\% \\\\
$\\text{{ILA}}_{{\\text{{RSI}}}}$ & {d['ila_rsi_pct']}\\% & USR & {d['usr']} & $\\text{{TTS}}_{{30}}$ & {d['tts_30_ms']} ms \\\\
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

\\section*{{六、力台 × VBT 跨周期减量窗口预测 / Banister ODE Tapering Forecast}}
\\noindent {_tex_escape(ode['summary'])} (拟合 RMSE = {ode['fit_rmse']})。

\\end{{document}}
"""


def generate_printable_html_report(
    athlete: dict[str, Any],
    diagnosis: dict[str, Any],
    prescription: dict[str, Any],
    mf_data: dict[str, Any] | None = None,
    *, brief=None, tier="regular", focus="",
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
        f"<td>{esc(c['coach_decision'].upper())}</td></tr>"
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
    .coach {{ border-left:4px solid #0f766e; background:#f0fdfa; padding:10px 14px; }}
    .coach p {{ margin:4px 0; }}
    .coach p:first-child {{ font-size:17px; font-weight:700; }}
    body {{ overflow-wrap:anywhere; }}
  .no-print {{ margin-bottom:14px; }}
  @media print {{ .no-print {{ display:none; }} body {{ margin:0; }} }}
</style>
</head>
<body>
<div class="no-print"><button onclick="window.print()" style="padding:6px 14px;cursor:pointer;">打印 / 另存为 PDF (Print to PDF)</button></div>
<h1>力台神经肌肉生物力学诊断与确定性处方报告 <span style="font-size:12px;font-weight:400;color:#475569;">Force Plate Clinical Diagnostic Report</span></h1>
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
<h2>数据标准与当日调整</h2>
<ul>{''.join('<li>' + esc(line) + '</li>' for line in standard_lines(diagnosis))}</ul>
<h2>1. 顶层双门控与主耦合画像 (Top-Level Dual Gates &amp; Archetype)</h2>
<p>
  <span class="badge {'veto' if gate_a['veto'] else 'pass'}">门控 A · 安全/马氏距离: {esc(gate_a['status'])} (D_M²={esc(gate_a['d_m2'])}, p={esc(gate_a['p_value'])})</span>
  &nbsp;
  <span class="badge {'veto' if gate_b['triggered'] else 'pass'}">门控 B · 贝叶斯模型参考: {esc(gate_b['status'])} (P={gate_b['posterior_prob_pct']}%)</span>
</p>
<p><b>主耦合画像:</b> <code>{esc(arch['code'])}</code> {esc(arch['name'])} — {esc(arch['bottleneck'])}</p>

<h2>2. 核心派生指标矩阵 (12+ Derived Metrics)</h2>
<table>
  <tr><th>指标</th><th>数值</th><th>指标</th><th>数值</th><th>指标</th><th>数值</th></tr>
  <tr><td>SQ_rel / DL_rel</td><td><code>{esc(d['sq_rel'])} / {esc(d['dl_rel'])} BW</code></td><td>IMTP_rel</td><td><code>{esc(d['imtp_rel'])} BW</code></td><td>DSI (CMJ/IMTP)</td><td><code>{esc(d['dsi'])}</code></td></tr>
  <tr><td>BCR / PCR</td><td><code>{esc(d['bcr'])}</code></td><td>APR (H/K)</td><td><code>{esc(d['apr'])} ({esc(d['hk_ratio'])})</code></td><td>η250 / RFD</td><td><code>{esc(d['eta_250'])}% / {esc(d['rfd_peak'])} N/s</code></td></tr>
  <tr><td>CMJ / SJ (EUR)</td><td><code>{esc(d['cmj_h_cm'])} / {esc(d['sj_h_cm'])} cm ({esc(d['eur'])})</code></td><td>CMJ-RSImod (TTT)</td><td><code>{esc(d['rsi_mod'])} ({esc(d['cmj_ttt_ms'])}ms)</code></td><td>DJ30 RSI (CT)</td><td><code>{esc(d['dj30_rsi_ft'])} ({esc(d['dj30_ct_ms'])}ms)</code></td></tr>
  <tr><td>Γ_DJ (45/30cm)</td><td><code>{esc(d['gamma_dj'])}</code></td><td>十连跳 RSI10/5 / K_rel</td><td><code>{esc(d['rsi_10_5'])} / {esc(d['k_rel'])} BW/m</code></td><td>刚度衰减 SDI10</td><td><code>{esc(d['sdi_10_pct'])}%</code></td></tr>
  <tr><td>单腿失衡 ILA_RSI</td><td><code>{esc(d['ila_rsi_pct'])}%</code></td><td>单腿保有率 USR</td><td><code>{esc(d['usr'])}</code></td><td>30cm 落地 TTS</td><td><code>{esc(d['tts_30_ms'])} ms ({esc(d['land_pf_bw'])}BW)</code></td></tr>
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
{''.join('<tr>' + ''.join('<td>' + esc(slot[k]) + '</td>' for k in ('day','slot','exercise','prescription')) + '</tr>' for slot in prescription["final_weekly_plan"]) or '<tr><td colspan="4">当前信息不足，先补测，再确定训练负荷。</td></tr>'}
</table>
{mf_html}

<h2>6. 跨周期 ODE 疲劳-恢复与赛前减量窗口 (Banister ODE Tapering)</h2>
<p>{esc(ode['summary'])} (拟合 RMSE=<code>{ode['fit_rmse']}</code>)</p>
</body>
</html>
"""

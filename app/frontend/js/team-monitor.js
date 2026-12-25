/* Team dashboard. Derived from saved sessions, also available in a team snapshot. */
(function () {
  "use strict";
  const esc = value => String(value ?? "").replace(/[&<>"']/g, c =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const num = value => Number.isFinite(value) ? String(Number(value.toFixed(3))) : "—";
  const sex = s => ({male:"男",female:"女"})[s] || "性别未记";
  const origin = s => ({demo:"模拟数据", production:"正式记录", research:"科研数据", unverified_legacy:"历史记录待核对"})[s] || s || "来源未记";
  const pending = row => (row.review_items || []).filter(r => r.resolution?.status !== "resolved").length;
  function median(xs) {
    if (!xs.length) return null;
    const sorted = xs.slice().sort((a,b) => a-b);
    return (sorted[Math.floor((xs.length-1)/2)] + sorted[Math.floor(xs.length/2)]) / 2;
  }
  function viewModel(squad, options = {}) {
    const catalog = squad.monitor_catalog || [];
    const metric = catalog.find(m => m.key === options.metric) || catalog[0];
    if (!metric) return null;
    const rows = (squad.roster || []).filter(row => {
      const a = row.athlete;
      return (!options.team || a.team === options.team) &&
        (!options.date || row.test_date === options.date) &&
        (!options.search || [a.name, a.id, a.jersey].some(v => String(v || "").toLowerCase().includes(options.search.trim().toLowerCase())));
    }).map(row => {
      const m = row.monitor_metrics?.[metric.key];
      const has = Number.isFinite(m?.value);
      const known = ["male", "female"].includes(row.athlete.sex);
      const comparable = Boolean(has && m.protocol && known);
      const prev = m?.previous?.[0];
      const change = has && Number.isFinite(prev?.value) ? m.value - prev.value : null;
      return { row, m, has, comparable, change, outstanding:pending(row),
        reason: !has ? "本场无有效值" : m.reason || (!known ? "性别未记" : ""),
        series: has ? [...(m.previous || [])].reverse().map(p => p.value).concat(m.value) : [] };
    });
    const groups = new Map();
    for (const item of rows) {
      const { row, comparable, m, has, outstanding } = item;
      if ((options.status === "pending" && !outstanding) ||
          (options.status === "incomplete" && comparable) ||
          (options.status === "paired" && item.change == null)) continue;
      const key = comparable ? JSON.stringify([row.athlete.team,row.source_org,row.data_origin,row.athlete.sex,m.protocol]) : "unranked";
      if (!groups.has(key)) groups.set(key, {comparable, label: comparable
        ? [row.athlete.team || "队伍未记", sex(row.athlete.sex), origin(row.data_origin), row.source_org === "demo_synthetic" ? "" : row.source_org, m.protocol].filter(Boolean).join(" · ")
        : "单独查看 · 缺项或资料待核对", items:[]});
      groups.get(key).items.push(item);
    }
    const panels = [...groups.values()].sort((a,b) => Number(b.comparable)-Number(a.comparable) || b.items.length-a.items.length);
    for (const group of panels) {
      if (!group.comparable) continue;
      group.items.sort((a,b) => (metric.lower ? 1 : -1) * (a.m.value - b.m.value));
      const xs = group.items.map(i => i.m.value);
      group.mid = median(xs);
      const all = group.items.flatMap(i => i.series.slice(-2));
      group.lo = Math.min(...all);
      group.hi = Math.max(...all);
    }
    return { metric, panels, total:rows.length, incomplete:rows.filter(i => !i.comparable).length,
      paired:rows.filter(i => i.change != null).length, pending:rows.filter(i => i.outstanding).length,
      shown:panels.reduce((n,g) => n+g.items.length,0) };
  }

  function slope(item) {
    if (item.series.length < 2) return "—";
    const lo = Math.min(...item.series), hi = Math.max(...item.series);
    const points = item.series.map((v,i) => [4 + 88*i/(item.series.length-1), hi===lo ? 15 : 26-22*(v-lo)/(hi-lo)]);
    return `<svg class="tm-spark" viewBox="0 0 96 30" role="img" aria-label="${esc(item.series.map(num).join(" → "))}">
      <title>${esc(item.series.map(num).join(" → "))}</title>
      <polyline points="${points.map(p=>p.join(",")).join(" ")}" fill="none" stroke="currentColor" stroke-width="1.8"/>
      ${points.map(([x,y])=>`<circle cx="${x}" cy="${y}" r="2.6" fill="currentColor"/>`).join("")}</svg>`;
  }

  function interval(item, group) {
    if (!group.comparable) return esc(item.reason);
    const x = v => group.hi === group.lo ? 150 : 9 + 282*(v-group.lo)/(group.hi-group.lo);
    const current = x(item.m.value), mid = x(group.mid), previous = item.m.previous[0];
    return `<svg viewBox="0 0 300 28" class="tm-range" role="img" aria-label="本次 ${num(item.m.value)}，组中位数 ${num(group.mid)}">
      <path d="M9 14H291" stroke="var(--border-hairline)" stroke-width="2"/>
      <path d="M${mid} 1V27" stroke="var(--ink-secondary)" stroke-dasharray="3 2"/>
      ${previous ? `<path d="M${x(previous.value)} 14H${current}" stroke="currentColor" stroke-width="3"/>
        <circle cx="${x(previous.value)}" cy="14" r="5" fill="var(--bg-panel)" stroke="currentColor" stroke-width="2"><title>上次 ${esc(previous.date)} · ${num(previous.value)}</title></circle>` : ""}
      <circle cx="${current}" cy="14" r="6" fill="currentColor" stroke="var(--bg-panel)" stroke-width="1.5"/>
    </svg>`;
  }

  function table(group, metric) {
    const unit = metric.unit === "%" ? "百分点" : metric.unit;
    return `<section class="tm-panel">
      <header><h2>${esc(group.label)}</h2><span>${group.items.length} 人${group.comparable ? `　中位数 <strong>${num(group.mid)} ${esc(metric.unit)}</strong>` : ""}</span></header>
      <div class="tm-scroll" tabindex="0" role="region" aria-label="${esc(group.label)}">
      <table><thead><tr><th>队员 / 场次</th><th>最近测试</th><th>实测 · ${esc(metric.unit)}</th>
        <th>${group.comparable ? `<div class="tm-axis"><span>${num(group.lo)}</span><span>组内分布</span><span>${num(group.hi)}</span></div>` : "暂不合并"}</th>
        <th>较上次 · ${esc(unit)}</th><th>近 6 次</th><th>复核</th></tr></thead>
        <tbody>${group.items.map(i => {
          const a = i.row.athlete, prev = i.m?.previous?.[0];
          const delta = i.change == null ? "—" : (i.change > 0 ? "+" : "") + num(i.change);
          return `<tr><td><button type="button" data-open="${esc(a.id)}">${esc(a.name || a.id)}</button><small>${esc(a.jersey || a.id)} · #${esc(i.row.session_id)}</small></td>
            <td>${esc(i.row.test_date)}<small>${esc(i.row.session_time || "")}</small></td>
            <td class="tm-reading">${num(i.m?.value)}</td><td>${interval(i,group)}</td>
            <td>${delta}<small>${prev ? `${esc(prev.date)} · ${num(prev.value)}` : i.m?.excluded ? `已排除 ${i.m.excluded} 场` : "无可比前次"}</small></td>
            <td>${slope(i)}</td><td>${i.outstanding ? `<button type="button" class="tm-review" data-review="${esc(a.id)}">待复核 ${i.outstanding}</button>` : "—"}</td></tr>`;
        }).join("")}</tbody></table></div>
    </section>`;
  }

  function toCsv(vm) {
    const cell = v => {
      let s = String(v ?? "");
      if (typeof v === "string" && /^[\s\u0000-\u001f]*[=+\-@]/.test(s)) s = "'" + s;
      return '"' + s.replaceAll('"','""') + '"';
    };
    const rows = [["队员编号","姓名","队伍","场次","测试日期","时间","数据来源","测法分组","指标","单位","本次","上次日期","上次","差值","组中位数","待复核项","说明"]];
    for (const group of vm.panels) for (const i of group.items) {
      const {row, m} = i, prev=m?.previous?.[0];
      rows.push([row.athlete.id,row.athlete.name,row.athlete.team,row.session_id,row.test_date,row.session_time,
        origin(row.data_origin),group.label,vm.metric.label,vm.metric.unit,m?.value,prev?.date,prev?.value,
        i.change == null ? "" : Number(i.change.toFixed(10)), group.mid, i.outstanding, i.reason]);
    }
    return "\ufeff" + rows.map(row => row.map(cell).join(",")).join("\r\n");
  }

  function mount(pane, openAthlete) {
    const options = { metric:"cmj_h_cm", status:"all", search:"", team:"", date:"" };
    let squad, vm;
    const select = (name, title, items) => {
      if (!items.some(([v]) => v === options[name])) options[name]=items[0][0];
      return `<label>${title}<select name="${name}">${items.map(([v,label])=>`<option value="${esc(v)}" ${options[name]===v ? "selected":""}>${esc(label)}</option>`).join("")}</select></label>`;
    };
    function report() {
      vm = viewModel(squad, options);
      if (!vm) return;
      const chips = [["all","当前范围",vm.total],["paired","有可比前次",vm.paired],["pending","待复核",vm.pending],
        ["incomplete","缺项或待核对",vm.incomplete]];
      pane.querySelector(".tm-results").innerHTML = `<div class="tm-summary">
        ${chips.map(([key,title,n])=>`<button type="button" data-status="${key}" aria-pressed="${options.status===key}"><span>${title}</span><b>${n}</b> 人</button>`).join("")}</div>
        <div class="tm-caption"><span>当前显示 ${vm.shown} 人 · ${esc(vm.metric.label)} · ${vm.metric.lower ? "越小越靠前":"越大越靠前"}</span>
          <span>● 本次　○ 上次　┆ 组中位数　折线按个人范围绘制</span></div>
        ${vm.panels.map(g=>table(g,vm.metric)).join("") || '<div class="tm-empty">当前条件下没有记录。<button type="button" data-reset>清除筛选</button></div>'}
        <p class="tm-note">每人仅取最近有效场次。按队伍、性别、来源和测法分组，中位数随筛选范围更新。差值为本次减去可比前次，未检验变化是否超出测量误差。设备或版本未记时请先核对。点击姓名查看该场原始记录。</p>`;
      pane.querySelector("[data-csv]").disabled = !vm.shown;
    }
    function render(data) {
      squad = data;
      if (!data?.roster?.length || !data.monitor_catalog?.length) {
        pane.innerHTML = '<div class="tm-empty">尚无可显示的队伍数据。请先录入测试或切换至包含队伍数据的工作台。</div>';
        return;
      }
      const teams = [...new Set(data.roster.map(r => r.athlete.team).filter(Boolean))].sort();
      const dates = [...new Set(data.roster.map(r => r.test_date))].sort().reverse();
      pane.innerHTML = `<header class="tm-heading"><div><h1>队伍看板</h1><p>每人最近一场 · ${esc(dates.length > 1 ? dates.at(-1) + " 至 " + dates[0] : dates[0])}</p></div>
        <div><button type="button" class="btn" data-print>打印 / PDF</button>
        <button type="button" class="btn btn-primary" data-csv title="含队员信息，请仅向获授权人员提供">导出当前 CSV</button></div></header>
        <div class="tm-filters">
        ${select("metric","测试指标",data.monitor_catalog.map(m=>[m.key,m.label+" · "+m.unit]))}
        ${select("team","队伍",[["","全部队伍"],...teams.map(x=>[x,x])])}
        ${select("date","最近测试日",[["","全部日期"],...dates.map(x=>[x,x])])}
        <label>查找队员<input type="search" name="search" value="${esc(options.search)}" placeholder="姓名、号码或编号"></label>
        <button type="button" class="btn" data-reset>重置</button></div><div class="tm-results" aria-live="polite"></div>`;
      report();
    }
    pane.addEventListener("input", e => {
      if (e.target.name === "search") {options.search = e.target.value; report();}
    });
    pane.addEventListener("change", e => {
      if (e.target.matches("select")) {options[e.target.name]=e.target.value;report();}
    });
    pane.addEventListener("click", e => {
      const button = e.target.closest("button");
      if (!button) return;
      const d = button.dataset;
      if (d.status) {options.status=d.status;report(); pane.querySelector('[data-status="'+d.status+'"]').focus({preventScroll:true});}
      if ("reset" in d) {Object.assign(options,{status:"all",search:"",date:"",team:""});render(squad);}
      if (d.open || d.review) {
        const row = squad.roster.find(r=>r.athlete.id === (d.open||d.review));
        if (row) openAthlete(row.athlete.id, row.session_id, Boolean(d.review));
      }
      if ("print" in d) window.print();
      if ("csv" in d && vm?.shown) {
        const link = document.createElement("a");
        link.href = URL.createObjectURL(new Blob([toCsv(vm)], {type:"text/csv;charset=utf-8"}));
        link.download = "队伍看板-"+vm.metric.key+".csv";
        link.click();
        setTimeout(()=>URL.revokeObjectURL(link.href),30000);
      }
    });
    return {render};
  }
  const api = {viewModel, toCsv, mount, median};
  if (typeof module === "object" && module.exports) module.exports = api;
  else window.TeamMonitor = api;
})();

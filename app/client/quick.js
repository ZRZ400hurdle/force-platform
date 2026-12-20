(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const slots = {
    "DL-CMJ":"双腿反向跳", "SL-CMJ-L":"左腿反向跳", "SL-CMJ-R":"右腿反向跳", SJ:"静蹲跳",
    DJ:"跳深", "10-HOP":"连续十跳", IMTP:"等长中段拉", LANDING:"落地稳定",
  };
  const types = Object.keys(slots);
  const lines = {Fz:"#225bda", Fz_left:"#078b80", Fz_right:"#9158ce"};
  const visible = new Set(Object.keys(lines));
  const brandParam = new URLSearchParams(location.search).get("brand");
  const brandTitle = brandParam && brandParam.trim() ? brandParam.trim().slice(0, 32) : "力台工作台";
  const state = {
    athleteId:"", sessionId:"",
    slotTrials:new Map(), // slot -> Array<record> (max 3)
    slotIdx:new Map(),    // slot -> active trial index
    repMode:"best",       // "best" | "mean" | "active"
    slot:null, selected:null, highlight:null, lastReport:null,
    revision:0, fetching:0, pending:false, timer:0, busy:false, preparing:false,
    online:true, demo:false, drag:null
  };

  if ($("brandName")) $("brandName").textContent = brandTitle;
  if (brandParam && brandParam.trim()) document.title = `${brandTitle} · 实时联合诊断`;

  const trialsOf = (slot = state.slot) => state.slotTrials.get(slot) || [];
  const current = () => {
    const list = trialsOf(state.slot);
    if (!list.length) return undefined;
    const idx = Math.min(list.length - 1, Math.max(0, state.slotIdx.get(state.slot) ?? 0));
    return list[idx];
  };
  const hasAnyTrial = () => state.slotTrials.size > 0;

  function trialScore(rec) {
    if (!rec || !rec.Fz || !rec.Fz.length) return 0;
    const m = rec.markers || {};
    if (rec.slot === "IMTP") {
      let pk = 0;
      for (const v of rec.Fz) if (v > pk) pk = v;
      return pk;
    }
    if (rec.slot === "LANDING") {
      const span = (m.endMs ?? 2000) - (m.contactMs ?? 0);
      return -Math.max(1, span);
    }
    if (rec.slot === "DJ") {
      const ct = Math.max(1, (m.takeoffMs ?? 200) - (m.contactMs ?? 0));
      const ft = Math.max(0, (m.landingMs ?? 0) - (m.takeoffMs ?? 0));
      return ft / ct;
    }
    if (rec.slot === "10-HOP") {
      let sum = 0, n = 0;
      for (let i = 1; i <= 10; i++) {
        const cKey = i === 1 ? "contactMs" : (i === 2 ? "landingMs" : `landingMs${i - 1}`);
        const toKey = i === 1 ? "takeoffMs" : `takeoffMs${i}`;
        const ldKey = i === 1 ? "landingMs" : `landingMs${i}`;
        const c = m[cKey], to = m[toKey], ld = m[ldKey];
        if (c != null && to != null && ld != null && to > c && ld > to) {
          sum += (ld - to) / Math.max(1, to - c);
          n++;
        }
      }
      if (n) return sum / n;
    }
    if (m.landingMs != null && m.takeoffMs != null && m.landingMs > m.takeoffMs) {
      return m.landingMs - m.takeoffMs;
    }
    let pk = 0;
    for (const v of rec.Fz) if (v > pk) pk = v;
    return pk;
  }

  function bestTrialIndex(slot) {
    const list = trialsOf(slot);
    if (list.length <= 1) return 0;
    let bestI = 0, bestS = -Infinity;
    list.forEach((rec, idx) => {
      const s = trialScore(rec);
      if (s > bestS) { bestS = s; bestI = idx; }
    });
    return bestI;
  }

  function sessionKnownMass() {
    for (const list of state.slotTrials.values()) {
      for (const rec of list) {
        if (Number.isFinite(rec.massKg) && rec.massKg >= 15) return rec.massKg;
      }
    }
    return undefined;
  }

  function stripClientFields(rec, fallbackMass) {
    const {original, labels, ...entry} = rec;
    if (!entry.massKg && fallbackMass) entry.massKg = fallbackMass;
    return entry;
  }

  function representativeRecords() {
    const inheritedMass = sessionKnownMass();
    const out = [];
    for (const [slot, list] of state.slotTrials.entries()) {
      if (!list.length) continue;
      let chosen = list[0];
      if (list.length > 1) {
        if (state.repMode === "active") {
          const idx = Math.min(list.length - 1, Math.max(0, state.slotIdx.get(slot) ?? 0));
          chosen = list[idx];
        } else if (state.repMode === "mean") {
          const scores = list.map(trialScore);
          const avg = scores.reduce((a, b) => a + b, 0) / scores.length;
          let closest = 0, minDiff = Infinity;
          scores.forEach((s, idx) => {
            const d = Math.abs(s - avg);
            if (d < minDiff) { minDiff = d; closest = idx; }
          });
          chosen = list[closest];
        } else {
          chosen = list[bestTrialIndex(slot)];
        }
      }
      out.push(stripClientFields(chosen, inheritedMass));
    }
    return out;
  }

  const node = (tag,text,cls="") => {
    const el=document.createElement(tag);
    el.textContent=text;
    el.className=cls;
    return el;
  };
  function message(value,error=false) {
    $("message").textContent=value;
    $("message").classList.toggle("error",error);
  }
  function setOnline(ok) {
    state.online=ok;
    $("gateway").className=ok?"":"off";
    $("connection").textContent=ok?"已就绪 · 实时免费":"未连接";
  }
  async function request(path, body) {
    const headers={};
    const options={headers,cache:"no-store",mode:"same-origin",signal:AbortSignal.timeout(30000)};
    if(body) {
      options.method="POST";
      headers["Content-Type"]="application/json";
      options.body=JSON.stringify(body);
    }
    const response=await fetch("/api/v1/"+path,options);
    const data=await response.json();
    if(!response.ok) throw Object.assign(new Error(data.error||"请求失败"),{status:response.status,data});
    setOnline(true);
    return data;
  }

  function buttons(){
    $("run").disabled=!current() || state.busy || state.preparing;
    $("run").textContent=state.busy?"正在解算…":"立即重算";
    for(const el of [$("example"),$("import"),$("new"),$("remove")]) el.disabled=state.preparing;
    $("remove").disabled=state.preparing || !current();
    $("saveCard").disabled=$("printCard").disabled=!state.lastReport || state.busy;
  }
  async function checkHealth() {
    try {
      await request("health");
    } catch {
      setOnline(false);
    }
  }
  document.querySelectorAll("[data-close]").forEach(b=>b.onclick=()=>b.closest("dialog").close());
  setInterval(()=>{if(!document.hidden&&!state.busy) checkHealth();},30000);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden&&!state.busy) checkHealth();});

  function report(r=null){
    state.lastReport = r;
    $("headline").textContent=r?.headline || (current()?"正在实时解算曲线…":"请先导入一条测试曲线");
    $("reportState").textContent=r?(r.mode==="combined"?"联合分析":"单项分析"):"待诊断";
    $("chain").replaceChildren();
    (r?.evidence||[]).forEach((x,i)=>{
      if(i) $("chain").append("＋");
      $("chain").append(node("span",x));
    });
    $("risk").className="badge "+(r?.risk||"gray");
    $("risk").textContent=({green:"已测项未预警",yellow:"黄灯 · 请复核",red:"红灯 · 优先复核",unknown:"风险待测"})[r?.risk]||"待测";
    const dims=r?.dimensions||["下肢绝对力量","快速借力与速度","踝刚性与回弹","左右均衡与落地缓冲"].map(label=>({label,grade:null,level:"待测"}));
    $("bars").replaceChildren(...dims.map(d=>{
      const row=node("div","","dimension"),track=node("div","","track");
      const cls=["red","yellow","green"][d.grade]||"gray";
      const bar=node("div","",cls);
      bar.style.width=([27,60,95][d.grade]||0)+"%";
      track.append(bar);
      row.append(node("span",d.label),track,node("b",d.level,cls));
      return row;
    }));
    const warnings=r?.risks||[];
    $("warnings").replaceChildren(...warnings.slice(0,2).map(w=>node("p",w.label,w.level)));
    $("issues").replaceChildren();
    for(const issue of r?.highlights||[]){
      const tag=node("button",issue.label);
      tag.title=slots[issue.slot]+" · "+issue.startMs+"–"+issue.endMs+" ms";
      tag.onclick=()=>{
        const selected=state.highlight===issue;
        select(issue.slot,selected?null:issue);
        if(!selected) {
          tag.classList.add("chosen");
          if($("plot").getBoundingClientRect().top<80) $("plot").scrollIntoView({block:"center",behavior:"smooth"});
        }
      };
      $("issues").append(tag);
    }
    if(!$("issues").children.length) $("issues").textContent=r?"本次未识别出明显异常片段。":"诊断后可定位异常片段。";
    $("tip").textContent=r?.direction||"导入曲线后实时查看调整建议。";
    $("details").hidden=!r;
    $("metrics").replaceChildren();
    buttons();
    if(!r){$("details").open=false;return;}
    for(const note of r.notes) $("metrics").append(node("p",note,"yellow"));
    for(const item of warnings.slice(2)) $("metrics").append(node("p",item.label,item.level));
    for(const f of r.findings.slice(1)) $("metrics").append(node("p",f.headline+" · "+f.evidence.join(" / ")));
    for(const item of r.metrics){
      const p=node("p",`${slots[item.slot]||item.slot} · ${item.name}`);
      p.prepend(node("strong",item.value+" "+item.unit));
      $("metrics").append(p);
    }
    for(const hop of r.measured["10-HOP"]?.jumps||[]){
      $("metrics").append(node("p",`触地 ${hop.gctMs.toFixed(1)} ms · 反弹指数 ${hop.rsi.toFixed(2)} · 跳高 ${hop.heightCm.toFixed(1)} cm`));
    }
  }

  function invalidate(){
    ++state.revision;
    clearTimeout(state.timer);
    state.pending=false;
    state.highlight=null;
    report();
    draw();
  }
  function schedule(delay=120){
    clearTimeout(state.timer);
    if(current()) state.timer=setTimeout(compute,delay);
  }
  async function compute(){
    clearTimeout(state.timer);
    if(!current()||state.preparing) return;
    if(state.busy){state.pending=true;return;}
    state.busy=true;
    buttons();
    const revision=state.revision;
    message("正在实时解算曲线…");
    try{
      const records = representativeRecords();
      const res = await request("biomech/diagnose",{
        athleteId:state.athleteId, sessionId:state.sessionId, records,
      });
      // Multi-trial summary & arithmetic mean aggregation when repMode === "mean"
      const multiSlots = Array.from(state.slotTrials.entries()).filter(([, list]) => list.length > 1);
      if (multiSlots.length) {
        if (state.repMode === "mean") {
          const inheritedMass = sessionKnownMass();
          for (const [mSlot, list] of multiSlots) {
            const perTrial = await Promise.all(list.map(t =>
              request("biomech/diagnose", {
                athleteId:state.athleteId, sessionId:state.sessionId,
                records:[stripClientFields(t, inheritedMass)],
              })
            ));
            for (const mItem of res.metrics) {
              if (mItem.slot !== mSlot) continue;
              const nums = perTrial.map(pr => {
                const hit = pr.metrics.find(x => x.slot === mSlot && x.name === mItem.name);
                return hit ? Number(hit.value) : NaN;
              }).filter(Number.isFinite);
              if (nums.length === list.length) {
                const mean = nums.reduce((a, b) => a + b, 0) / nums.length;
                const decimals = (String(mItem.value).split(".")[1] || "").length;
                mItem.value = decimals === 0 ? String(Math.round(mean)) : mean.toFixed(Math.min(2, decimals));
                if (!mItem.name.endsWith("均值)")) mItem.name += ` (${list.length}跳均值)`;
              }
            }
          }
          res.notes = [`多次均值模式：已对 ${multiSlots.map(([s, l]) => `${slots[s]}(${l.length}次)`).join("、")} 计算多次平均指标。`, ...(res.notes || [])];
        } else if (state.repMode === "best") {
          const desc = multiSlots.map(([s, l]) => `${slots[s]} 取第 ${bestTrialIndex(s) + 1}/${l.length} 次最佳`).join("；");
          res.notes = [`最佳试跳模式：${desc}。`, ...(res.notes || [])];
        }
      }
      if(revision!==state.revision) return;
      state.highlight=null;
      slotList();
      report(res);
      draw();
      if(window.matchMedia("(max-width:1040px)").matches)
        $("brief").scrollIntoView({block:"start",behavior:"smooth"});
      message(res.notes[0]||"实时分析已更新 · 可随时拖动特征点微调重算。");
    }catch(e){
      if(!e.status) setOnline(false);
      if(revision===state.revision) message(e.status?e.message:"未连接本地解算服务，请检查服务是否启动。",true);
    }finally{
      state.busy=false;
      buttons();
      if(state.pending){state.pending=false;schedule(60);}
    }
  }
  $("run").onclick=compute;
  $("repMode").onchange=e=>{
    state.repMode=e.target.value;
    if (state.repMode === "best" && state.slot && trialsOf(state.slot).length > 1) {
      state.slotIdx.set(state.slot, bestTrialIndex(state.slot));
      select(state.slot);
    }
    if (current()) { invalidate(); schedule(40); }
  };

  function renderTrialBar(){
    const bar = $("trialBar");
    const list = trialsOf(state.slot);
    if (!state.slot || !list.length) {
      bar.hidden = true;
      bar.replaceChildren();
      return;
    }
    bar.hidden = false;
    bar.replaceChildren(node("span", `${slots[state.slot]}试跳：`));
    const activeIdx = state.slotIdx.get(state.slot) ?? 0;
    const bestIdx = bestTrialIndex(state.slot);
    list.forEach((_, idx) => {
      const star = list.length > 1 && idx === bestIdx ? " ★最佳" : "";
      const btn = node("button", `第 ${idx + 1} 次${star}`, idx === activeIdx ? "active" : "");
      btn.type = "button";
      btn.onclick = () => {
        state.slotIdx.set(state.slot, idx);
        select(state.slot);
        if (state.repMode === "active") { invalidate(); schedule(40); }
      };
      bar.append(btn);
    });
    if (list.length < 3) {
      const addBtn = node("button", `＋ 追加第 ${list.length + 1} 次试跳`, "add");
      addBtn.type = "button";
      addBtn.onclick = () => openInput(state.slot, false, true);
      bar.append(addBtn);
    }
  }

  function slotList(){
    $("identity").textContent=[state.athleteId,state.sessionId].filter(Boolean).join(" · ");
    const totalSlots = state.slotTrials.size;
    $("mode").textContent=totalSlots>1?`联合 ${totalSlots} 项`:current()?"单曲线":"等待导入";
    $("slots").replaceChildren(...types.map(id=>{
      const list = trialsOf(id);
      const present = list.length > 0;
      const countTag = list.length > 1 ? ` (${list.length})` : "";
      const item=node("button",(present?"✓ ":"＋ ")+slots[id]+countTag,id===state.slot?"current":present?"filled":"");
      item.setAttribute("aria-pressed",String(id===state.slot));
      item.onclick=()=>present?select(id):openInput(id);
      return item;
    }));
    renderTrialBar();
    buttons();
  }

  function select(slot,issue=null){
    state.slot=slot; state.highlight=issue; state.drag=null;
    document.querySelectorAll("#issues .chosen").forEach(b=>b.classList.remove("chosen"));
    const t=current();
    slotList();
    const list = trialsOf(slot);
    const idx = (state.slotIdx.get(slot) ?? 0) + 1;
    const trialSuffix = list.length > 1 ? `（第 ${idx}/${list.length} 次）` : "";
    $("chartName").textContent=t?slots[slot]+trialSuffix+" · 力与时间":"力与时间";
    $("duration").textContent=t?`${t.fs} Hz · ${t.Fz.length} 点`:"";
    $("point").replaceChildren();
    if(t) for(const [key,label] of Object.entries(t.labels)) $("point").add(new Option(label,key));
    $("point").value=state.selected=t?Object.keys(t.markers)[0]:"";
    if(t && (!t.Fz_left||!visible.size)) visible.add("Fz");
    $("controls").hidden=!t;$("empty").hidden=!!t;
    $("readout").hidden=true;
    handles(); draw();
  }

  function storeTrial(record, mode="replace"){
    record.original={...record.markers};
    const slot = record.slot;
    const list = state.slotTrials.get(slot) ? [...state.slotTrials.get(slot)] : [];
    if (mode === "append" && list.length < 3) {
      list.push(record);
      state.slotTrials.set(slot, list);
      state.slotIdx.set(slot, state.repMode === "best" ? bestTrialIndex(slot) : list.length - 1);
    } else if (mode === "replace" && list.length > 0) {
      const idx = Math.min(list.length - 1, Math.max(0, state.slotIdx.get(slot) ?? 0));
      list[idx] = record;
      state.slotTrials.set(slot, list);
      state.slotIdx.set(slot, idx);
    } else {
      state.slotTrials.set(slot, [record]);
      state.slotIdx.set(slot, 0);
    }
  }

  async function loadDemo(id){
    if(state.preparing) return;
    state.preparing=true;
    buttons();
    let ready=false;
    try{
      const data=await request("biomech/demos/"+id);
      invalidate();
      state.slotTrials.clear();
      state.slotIdx.clear();
      state.demo=true;
      state.athleteId=data.athleteId; state.sessionId=data.sessionId;
      data.records.forEach(r => storeTrial(r, "reset"));
      select(data.records[0].slot);
      report();
      ready=true;
    }catch{message("演示曲线加载失败，请检查本机服务。",true);}
    finally{state.preparing=false;buttons();}
    if(ready) compute();
  }
  $("example").onchange=e=>{
    const id=e.target.value;
    e.target.value="";
    if(!id) return;
    if(!state.demo&&hasAnyTrial()&&!confirm("加载演示会清空本场关联，继续吗？")) return;
    loadDemo(id);
  };
  $("remove").onclick=()=>{
    if(!current()) return;
    const list = trialsOf(state.slot);
    if (list.length > 1) {
      const idx = state.slotIdx.get(state.slot) ?? 0;
      list.splice(idx, 1);
      state.slotTrials.set(state.slot, list);
      state.slotIdx.set(state.slot, Math.max(0, idx - 1));
      select(state.slot);
    } else {
      state.slotTrials.delete(state.slot);
      state.slotIdx.delete(state.slot);
      select(state.slotTrials.keys().next().value||null);
    }
    invalidate();
    if(current()) schedule();
    else message("本场已清空，可导入新的测试曲线。");
  };

  for(const id of types) $("type").add(new Option(slots[id],id));
  function syncSlotDialogFields(preferAppend=false) {
    const chosenSlot = $("type").value;
    $("dropLabel").hidden=!["DJ","LANDING"].includes(chosenSlot);
    $("drop").disabled=$("dropLabel").hidden;
    const existing = !state.demo ? trialsOf(chosenSlot).length : 0;
    const box = $("slotAction");
    if (existing > 0 && existing < 3) {
      box.hidden = false;
      const appendRadio = box.querySelector('input[value="append"]');
      const replaceRadio = box.querySelector('input[value="replace"]');
      if (preferAppend || existing < 3) appendRadio.checked = true;
      else replaceRadio.checked = true;
    } else {
      box.hidden = true;
    }
    const known = !state.demo ? sessionKnownMass() : undefined;
    $("mass").placeholder = known ? `默认继承本场体重 ${known.toFixed(1)} kg` : "静站段可自动识别";
  }
  $("type").onchange=()=>syncSlotDialogFields(false);

  let createOnly=false;
  function openInput(slot=null,create=false,preferAppend=false){
    if(state.preparing) return;
    createOnly=create;
    const fresh=create||state.demo||!state.athleteId;
    $("inputTitle").textContent=create?"新建场次":preferAppend?"追加同动作试跳":"导入测试曲线";
    $("submitRecord").textContent=create?"创建场次":"导入并分析";
    $("dataFields").hidden=create;
    $("athlete").value=fresh?"":state.athleteId;
    $("session").value=fresh?new Date().toLocaleDateString("sv-SE"):state.sessionId;
    $("athlete").readOnly=$("session").readOnly=!fresh;
    $("type").value=slot||types.find(k=>!state.slotTrials.has(k))||types[0];
    syncSlotDialogFields(preferAppend);
    $("drop").disabled=create||$("dropLabel").hidden;
    $("file").value=""; $("mass").value="";
    $("file").required=!create; $("fs").disabled=create;
    $("inputError").textContent="";
    $("inputInfo").textContent=create?"新场次会清空当前槽位。":state.demo?"首次导入会替换演示数据，不与模拟曲线合并。":"同一动作最多可导入 3 次试跳优选/取均值；不同动作自动联合分析。";
    $("input").showModal();
  }
  $("import").onclick=()=>openInput(state.demo?"DL-CMJ":null);
  $("new").onclick=()=>openInput(null,true);

  $("recordForm").onsubmit=async e=>{
    e.preventDefault();
    const athleteId=$("athlete").value.trim(),sessionId=$("session").value.trim();
    const slot=$("type").value;
    if(!athleteId||!sessionId){$("inputError").textContent="请填队员和场次编号。";return;}
    const clear=()=>{state.slotTrials.clear();state.slotIdx.clear();state.demo=false;state.athleteId=athleteId;state.sessionId=sessionId;};
    if(createOnly){clear();select(null);invalidate();$("input").close();message("点击动作槽位开始导入。");return;}

    const existingCount = !state.demo ? trialsOf(slot).length : 0;
    let writeMode = "reset";
    if (existingCount > 0 && existingCount < 3) {
      const checked = document.querySelector('input[name="trialAct"]:checked');
      writeMode = checked ? checked.value : "append";
    } else if (existingCount >= 3) {
      if (!confirm("该动作已满 3 次试跳，要替换当前选中的这次试跳吗？")) return;
      writeMode = "replace";
    }

    const file=$("file").files[0];
    if(!file||file.size>16000000){$("inputError").textContent="请提供 16 MB 以内的曲线文件。";return;}
    const seq=++state.fetching;
    $("submitRecord").disabled=true;
    try{
      const decodeFile=async f=>{
        if(typeof f.arrayBuffer!=="function") return f.text();
        const buf=await f.arrayBuffer(), bytes=new Uint8Array(buf);
        if(bytes.length>=2&&bytes[0]===0xff&&bytes[1]===0xfe) return new TextDecoder("utf-16le").decode(buf);
        if(bytes.length>=2&&bytes[0]===0xfe&&bytes[1]===0xff) return new TextDecoder("utf-16be").decode(buf);
        try{return new TextDecoder("utf-8",{fatal:true}).decode(buf);}catch{return new TextDecoder("gb18030").decode(buf);}
      };
      const slotAliases={CMJ:"DL-CMJ","10HOP":"10-HOP",HOP10:"10-HOP","10-HOPS":"10-HOP","SL-CMJ-LEFT":"SL-CMJ-L","SL-CMJ-RIGHT":"SL-CMJ-R","SL-L":"SL-CMJ-L","SL-R":"SL-CMJ-R",DJ30:"DJ","DJ-30":"DJ",DJ45:"DJ","DJ-45":"DJ",TTS:"LANDING","TTS-30":"LANDING",TTS30:"LANDING",LAND:"LANDING"};
      const normSlot=v=>{const s=String(v).trim().toUpperCase().replaceAll("_","-");return slotAliases[s]||s;};
      const raw=await decodeFile(file);
      const payload=file.name.toLowerCase().endsWith(".json")?JSON.parse(raw):{csv_text:raw};
      for(const [field,expected] of Object.entries({athleteId,sessionId,slot})){
        const actual=payload[field];
        if(actual!=null&&(field==="slot"?normSlot(actual)!==normSlot(expected):String(actual).trim()!==expected))
          throw Error("文件中的队员、场次或动作与所选信息不符。");
      }
      const fallbackMass = !state.demo ? sessionKnownMass() : undefined;
      const explicitMass = $("mass").value ? Number($("mass").value) : (payload.massKg ?? fallbackMass);
      const record=await request("biomech/prepare",{...payload,athleteId,sessionId,slot,fs:payload.fs??Number($("fs").value),
        massKg:explicitMass,
        dropCm:$("drop").disabled?undefined:payload.dropCm??Number($("drop").value)});
      if(seq!==state.fetching||!$("input").open)return;
      if(state.demo||!state.athleteId) { clear(); writeMode = "reset"; }
      storeTrial({...record,athleteId,sessionId}, writeMode);
      select(slot); invalidate();
      $("input").close();
      compute();
    }catch(error){$("inputError").textContent=error.message;}
    finally{$("submitRecord").disabled=false;}
  };

  // =========================================================================
  // #3A: Print & 1-Click High-DPI PNG Diagnostic Report Card Export
  // =========================================================================
  $("printCard").onclick = () => window.print();

  function wrapLines(ctx2, text, maxW) {
    const chars = Array.from(String(text || ""));
    const linesOut = [];
    let cur = "";
    for (const ch of chars) {
      const test = cur + ch;
      if (ctx2.measureText(test).width > maxW && cur) {
        linesOut.push(cur);
        cur = ch;
      } else {
        cur = test;
      }
    }
    if (cur) linesOut.push(cur);
    return linesOut.length ? linesOut : ["—"];
  }

  $("saveCard").onclick = () => {
    const r = state.lastReport;
    const t = current();
    if (!r || !t) return;
    const W = 920;
    const tmp = document.createElement("canvas").getContext("2d");
    tmp.font = "700 26px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    const headLines = wrapLines(tmp, r.headline, W - 96);
    tmp.font = "15px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    const dirLines = wrapLines(tmp, r.direction, W - 116);
    const topMetrics = (r.metrics || []).slice(0, 6);
    const metricRows = Math.ceil(topMetrics.length / 2);
    const H = 175 + headLines.length * 36 + 300 + 215 + dirLines.length * 24 + metricRows * 42 + 95;

    const out = document.createElement("canvas");
    const dpr = 2;
    out.width = W * dpr;
    out.height = H * dpr;
    const g = out.getContext("2d");
    g.scale(dpr, dpr);

    // Background
    g.fillStyle = "#f4f7fc";
    g.fillRect(0, 0, W, H);

    // Header Banner
    const grad = g.createLinearGradient(0, 0, W, 150);
    grad.addColorStop(0, "#102445");
    grad.addColorStop(1, "#1d4472");
    const headerH = 128 + headLines.length * 36;
    g.fillStyle = grad;
    g.fillRect(0, 0, W, headerH);

    g.fillStyle = "#a9d4ff";
    g.font = "600 14px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    const modeTxt = r.mode === "combined" ? `联合分析 (${state.slotTrials.size} 项)` : "单项分析";
    g.fillText(`${brandTitle} · ${modeTxt}`, 44, 38);

    const riskText = ({green:"已测项未预警",yellow:"黄灯 · 请复核",red:"红灯 · 优先复核",unknown:"风险待测"})[r.risk] || "待测";
    const riskColors = {green:"#0b8768", yellow:"#c26700", red:"#c92a37", unknown:"#4a607a"};
    g.fillStyle = riskColors[r.risk] || "#4a607a";
    const rw = g.measureText(riskText).width + 26;
    g.beginPath();
    g.roundRect(W - 44 - rw, 20, rw, 28, 14);
    g.fill();
    g.fillStyle = "#ffffff";
    g.font = "700 13px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    g.fillText(riskText, W - 44 - rw + 13, 39);

    g.fillStyle = "#dcebff";
    g.font = "13px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    g.fillText(`队员：${state.athleteId || "—"}   场次：${state.sessionId || "—"}`, 44, 64);

    g.fillStyle = "#ffffff";
    g.font = "700 26px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    headLines.forEach((ln, i) => g.fillText(ln, 44, 102 + i * 36));

    const evTxt = (r.evidence || []).join("  ＋  ");
    if (evTxt) {
      g.fillStyle = "#b9dcff";
      g.font = "13px 'Microsoft YaHei UI','PingFang SC',sans-serif";
      g.fillText(evTxt.slice(0, 74), 44, 108 + headLines.length * 36);
    }

    let y = headerH + 22;
    // Force-Time Curve Snapshot Card
    g.fillStyle = "#ffffff";
    g.strokeStyle = "#dce5ef";
    g.lineWidth = 1;
    g.beginPath();
    g.roundRect(32, y, W - 64, 276, 14);
    g.fill();
    g.stroke();

    g.fillStyle = "#14253d";
    g.font = "700 15px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    g.fillText($("chartName").textContent || "力与时间曲线", 52, y + 30);
    g.fillStyle = "#52647c";
    g.font = "12.5px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    g.fillText(`${t.fs} Hz · 总力(蓝) / 左板(青) / 右板(紫)`, W - 310, y + 30);

    if (canvas.width > 0 && canvas.height > 0) {
      g.drawImage(canvas, 44, y + 40, W - 88, 224);
    }
    y += 296;

    // 4 Capability Bars Card
    g.fillStyle = "#ffffff";
    g.beginPath();
    g.roundRect(32, y, W - 64, 192, 14);
    g.fill();
    g.stroke();
    g.fillStyle = "#14253d";
    g.font = "700 15px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    g.fillText("四项能力表现评估", 52, y + 30);

    const dims = r.dimensions || [];
    const gradeColor = ["#bd3039", "#ad5700", "#08785e"];
    const gradePct = [0.27, 0.60, 0.95];
    dims.forEach((d, idx) => {
      const ry = y + 58 + idx * 33;
      g.fillStyle = "#243752";
      g.font = "13.5px 'Microsoft YaHei UI','PingFang SC',sans-serif";
      g.fillText(d.label, 52, ry);
      g.fillStyle = "#edf2f7";
      g.beginPath();
      g.roundRect(220, ry - 11, W - 350, 10, 5);
      g.fill();
      const fillW = (W - 350) * (gradePct[d.grade] || 0.06);
      const col = gradeColor[d.grade] || "#8a99ad";
      g.fillStyle = col;
      g.beginPath();
      g.roundRect(220, ry - 11, fillW, 10, 5);
      g.fill();
      g.font = "700 13px 'Microsoft YaHei UI','PingFang SC',sans-serif";
      g.fillText(d.level || "待测", W - 110, ry);
    });
    y += 210;

    // Training Direction Box
    const boxH = 54 + dirLines.length * 24;
    g.fillStyle = "#e9f7f4";
    g.beginPath();
    g.roundRect(32, y, W - 64, boxH, 12);
    g.fill();
    g.fillStyle = "#0b9078";
    g.fillRect(32, y, 5, boxH);
    g.fillStyle = "#0d4f45";
    g.font = "700 15px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    g.fillText("训练调整方向", 52, y + 27);
    g.font = "14.5px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    dirLines.forEach((ln, i) => g.fillText(ln, 52, y + 52 + i * 24));
    y += boxH + 16;

    // Key Measured Metrics Grid
    if (topMetrics.length) {
      const mH = 40 + metricRows * 38;
      g.fillStyle = "#ffffff";
      g.strokeStyle = "#dce5ef";
      g.beginPath();
      g.roundRect(32, y, W - 64, mH, 12);
      g.fill();
      g.stroke();
      g.fillStyle = "#14253d";
      g.font = "700 14px 'Microsoft YaHei UI','PingFang SC',sans-serif";
      g.fillText("核心实测指标摘要", 52, y + 26);
      topMetrics.forEach((m, idx) => {
        const colIdx = idx % 2, rowIdx = Math.floor(idx / 2);
        const mx = 52 + colIdx * ((W - 104) / 2);
        const my = y + 54 + rowIdx * 34;
        g.fillStyle = "#52647c";
        g.font = "13px 'Microsoft YaHei UI','PingFang SC',sans-serif";
        g.fillText(`${slots[m.slot] || m.slot} · ${m.name}`, mx, my);
        g.fillStyle = "#14253d";
        g.font = "700 13.5px 'Microsoft YaHei UI','PingFang SC',sans-serif";
        g.fillText(`${m.value} ${m.unit}`, mx + 250, my);
      });
      y += mH + 14;
    }

    // Disclaimer Footer
    g.fillStyle = "#6a7991";
    g.font = "12px 'Microsoft YaHei UI','PingFang SC',sans-serif";
    g.fillText("说明：训练筛查报告仅提示需要现场复核的运动表现特征，不能用于临床伤病确诊。", 36, H - 16);

    const a = document.createElement("a");
    a.href = out.toDataURL("image/png");
    const safeName = [state.athleteId || "队员", state.sessionId || "本场", "力台诊断报告"].join("_").replace(/[\\/:*?"<>|]/g, "_");
    a.download = safeName + ".png";
    document.body.appendChild(a);
    a.click();
    a.remove();
    message("高清诊断长图已保存，可直接发送给教练或队员。");
  };

  document.querySelectorAll("[data-series]").forEach(b=>b.onclick=()=>{
    const key=b.dataset.series;
    if(visible.has(key)) {
      if(visible.size===1) return;
      visible.delete(key);
    } else visible.add(key);
    draw();
  });

  let frame=null;
  const canvas=$("curve"), ctx=canvas.getContext("2d");
  function handles(){
    $("handles").replaceChildren();
    const t=current();
    if(!t)return;
    for(const [key,label] of Object.entries(t.labels)){
      const handle=node("button","","marker");
      handle.type="button";handle.dataset.key=key;
      handle.setAttribute("aria-label",label);
      handle.append(node("span",label));
      handle.onpointerdown=e=>{
        if(state.drag) return;
        clearTimeout(state.timer);
        state.selected=$("point").value=key;
        state.drag={id:e.pointerId,old:t.markers[key],x:e.clientX};
        handle.setPointerCapture(e.pointerId);
        $("readout").hidden=true;
        draw();
      };
      handle.onpointermove=e=>{
        if(state.drag?.id!==e.pointerId || !frame || t!==current()) return;
        adjust(state.drag.old+(e.clientX-state.drag.x)*frame.max/frame.w,false);
      };
      const finish=e=>{
        if(state.drag?.id!==e.pointerId)return;
        const altered=state.drag.old!==t.markers[key]||state.drag.changed;
        state.drag=null;
        if(altered) schedule(80);
      };
      handle.onlostpointercapture=handle.onpointercancel=handle.onpointerup=finish;
      handle.onkeydown=e=>{
        if(!["ArrowLeft","ArrowRight"].includes(e.key))return;
        e.preventDefault();
        state.selected=$("point").value=key;
        adjust(t.markers[key]+(e.key==="ArrowRight"?1:-1)*(e.shiftKey?10:1)*1000/t.fs,true);
      };
      $("handles").append(handle);
    }
  }
  function adjust(value,send){
    const t=current(), key=state.selected;
    if(!t||!Number.isFinite(value))return draw();
    const keys=Object.keys(t.markers), i=keys.indexOf(key);
    const sample=k=>Math.round(t.markers[k]*t.fs/1000);
    const a=i===0?0:sample(keys[i-1])+1;
    const b=i===keys.length-1?t.Fz.length-1:sample(keys[i+1])-1;
    const index=Math.min(b,Math.max(a,Math.round(value*t.fs/1000)));
    if(index===sample(key))return draw();
    t.markers[key]=+(index*1000/t.fs).toFixed(5);
    if (trialsOf(state.slot).length > 1 && state.repMode === "best" && (state.slotIdx.get(state.slot) ?? 0) !== bestTrialIndex(state.slot)) {
      state.repMode = $("repMode").value = "active";
    }
    if(!state.drag||!state.drag.changed) invalidate();
    if(state.drag) state.drag.changed=true;
    draw();
    if(send) schedule(120);
    message("标记已调整，正在实时更新诊断…");
  }
  $("point").onchange=e=>{state.selected=e.target.value;draw();};
  $("time").onchange=e=>adjust(e.target.valueAsNumber,true);
  $("time").onkeydown=e=>{if(e.key==="Enter")e.target.blur();};
  $("restore").onclick=()=>{
    const t=current();
    if(!t||Object.keys(t.original).every(k=>t.markers[k]===t.original[k]))return;
    t.markers={...t.original};invalidate();schedule(60);
  };
  function draw(){
    const {width,height}=canvas.getBoundingClientRect(), dpr=window.devicePixelRatio||1;
    const t=current();
    $("bubble").hidden=true;
    if(!width||!height||!t) return;
    canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);ctx.scale(dpr,dpr);
    ctx.fillStyle="#ffffff";ctx.fillRect(0,0,width,height);
    const x0=46,y0=55,w=width-x0-26,h=height-y0-37;
    const max=Math.max(1,(t.Fz.length-1)*1000/t.fs);
    frame={x0,y0,w,h,max};
    const X=ms=>x0+ms*w/max;
    document.querySelectorAll("[data-series]").forEach(b=>{
      b.hidden=!t[b.dataset.series];
      b.setAttribute("aria-pressed",String(visible.has(b.dataset.series)));
    });
    const ids=Object.keys(lines).filter(k=>t[k]&&visible.has(k));
    let peak=1;
    for(const k of ids) for(const value of t[k]) peak=Math.max(peak,value);
    const step=Math.max(10,Math.ceil(peak/400)*100);
    const Y=v=>y0+h-v*h/(4*step);
    ctx.font="11px Segoe UI, sans-serif"; ctx.textAlign="right";ctx.fillStyle="#52647c";
    ctx.fillText("力 (N)",x0-9,y0-13);
    for(let i=0;i<=4;i++){
      const y=Y(i*step);
      ctx.strokeStyle=i?"#e3ebf4":"#a5b7ce";
      ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(x0,y);ctx.lineTo(x0+w,y);ctx.stroke();
      ctx.fillText(i*step,x0-8,y+4);
    }
    ctx.textAlign="center";
    const ticks=w>460?6:4;
    for(let i=0;i<=ticks;i++)ctx.fillText(Math.round(i*max/ticks),X(i*max/ticks),y0+h+16);
    ctx.fillText("时间（毫秒）",x0+w/2,height-2);
    const tag=state.highlight;
    if(tag&&tag.slot===state.slot){
      const x=X(tag.startMs),dx=Math.max(3,X(tag.endMs)-x);
      ctx.fillStyle="#ff3d5326";ctx.fillRect(x,y0,dx,h);
      ctx.strokeStyle="#df2940";ctx.strokeRect(x,y0,dx,h);
    }
    for(const id of ids){
      const series=t[id];
      ctx.strokeStyle=lines[id];ctx.lineWidth=id==="Fz"?2.1:1.55;
      ctx.beginPath();
      for(let i=0;i<series.length;i++){
        const x=x0+w*i/Math.max(1,series.length-1),y=Y(series[i]);
        if(i===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);
      }
      ctx.stroke();
    }
    let prev=-100, lane=0;
    const dense=Object.keys(t.markers).length>9;
    for(const handle of $("handles").children){
      const key=handle.dataset.key,x=X(t.markers[key]), active=key===state.selected;
      handle.classList.toggle("active",active);
      handle.style.left=x+"px";
      handle.style.zIndex=active?2:1;
      const text=handle.firstChild;
      text.hidden=dense&&!active;
      lane=x-prev<60?1-lane:0;
      handle.style.setProperty("--y",lane*22+"px");
      handle.title=t.labels[key]+" · "+t.markers[key]+" ms";
      if(active) $("time").value=t.markers[key];
      prev=x;
    }
    if(tag&&tag.slot===state.slot){
      const el=$("bubble");
      el.textContent=tag.label+" · "+tag.startMs+"–"+tag.endMs+" ms";
      el.hidden=false;
      const half=el.offsetWidth/2;
      el.style.left=Math.min(width-half,Math.max(half,X((tag.startMs+tag.endMs)/2)))+"px";
    }
  }
  canvas.onpointermove=e=>{
    const t=current();
    if(!t||!frame||state.drag)return;
    const idx=Math.round((e.offsetX-frame.x0)/frame.w*(t.Fz.length-1));
    const el=$("readout");
    el.hidden=idx<0||idx>=t.Fz.length||e.offsetY<frame.y0;
    if(el.hidden)return;
    el.textContent=`${(idx*1000/t.fs).toFixed(1)} 毫秒 · ${t.Fz[idx].toFixed(1)} N`+
      (t.Fz_left&&t.Fz_right?`\n左 ${t.Fz_left[idx].toFixed(1)} N  右 ${t.Fz_right[idx].toFixed(1)} N`:"");
    el.style.left=Math.max(0,Math.min(frame.x0+frame.w-el.offsetWidth,e.offsetX+12))+"px";
    el.style.top=Math.max(92,e.offsetY-54)+"px";
  };
  canvas.onpointerleave=()=>{$("readout").hidden=true;};
  new ResizeObserver(draw).observe($("plot"));
  $("env").textContent=["localhost","127.0.0.1"].includes(location.hostname)?"本机实时版":"在线实时版";
  report();
  checkHealth();
  loadDemo("1");
})();

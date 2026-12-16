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
  const state = {
    athleteId:"", sessionId:"", trials:new Map(), slot:null, selected:null, highlight:null,
    revision:0, fetching:0, pending:false, timer:0, busy:false, preparing:false,
    online:true, demo:false, drag:null
  };
  const current = () => state.trials.get(state.slot);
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
      const res=await request("biomech/diagnose",{
        athleteId:state.athleteId,sessionId:state.sessionId,
        records:Array.from(state.trials.values(),t=>{
          const {original,labels,...entry}=t;
          return entry;
        }),
      });
      if(revision!==state.revision) return;
      state.highlight=null;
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

  function slotList(){
    $("identity").textContent=[state.athleteId,state.sessionId].filter(Boolean).join(" · ");
    $("mode").textContent=state.trials.size>1?`联合 ${state.trials.size} 项`:current()?"单曲线":"等待导入";
    $("slots").replaceChildren(...types.map(id=>{
      const present=state.trials.has(id);
      const item=node("button",(present?"✓ ":"＋ ")+slots[id],id===state.slot?"current":present?"filled":"");
      item.setAttribute("aria-pressed",String(id===state.slot));
      item.onclick=()=>present?select(id):openInput(id);
      return item;
    }));
    buttons();
  }
  function select(slot,issue=null){
    state.slot=slot; state.highlight=issue; state.drag=null;
    document.querySelectorAll("#issues .chosen").forEach(b=>b.classList.remove("chosen"));
    const t=current();
    slotList();
    $("chartName").textContent=t?slots[slot]+" · 力与时间":"力与时间";
    $("duration").textContent=t?`${t.fs} Hz · ${t.Fz.length} 点`:"";
    $("point").replaceChildren();
    if(t) for(const [key,label] of Object.entries(t.labels)) $("point").add(new Option(label,key));
    $("point").value=state.selected=t?Object.keys(t.markers)[0]:"";
    if(t && (!t.Fz_left||!visible.size)) visible.add("Fz");
    $("controls").hidden=!t;$("empty").hidden=!!t;
    $("readout").hidden=true;
    handles(); draw();
  }
  function storeTrial(record){
    record.original={...record.markers};
    state.trials.set(record.slot,record);
  }
  async function loadDemo(id){
    if(state.preparing) return;
    state.preparing=true;
    buttons();
    let ready=false;
    try{
      const data=await request("biomech/demos/"+id);
      invalidate();
      state.trials.clear();
      state.demo=true;
      state.athleteId=data.athleteId; state.sessionId=data.sessionId;
      data.records.forEach(storeTrial);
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
    if(!state.demo&&current()&&!confirm("加载演示会清空本场关联，继续吗？")) return;
    loadDemo(id);
  };
  $("remove").onclick=()=>{
    if(!current()) return;
    state.trials.delete(state.slot);
    select(state.trials.keys().next().value||null);
    invalidate();
    if(current()) schedule();
    else message("本场已清空，可导入新的测试曲线。");
  };
  for(const id of types) $("type").add(new Option(slots[id],id));
  $("type").onchange=()=>{
    $("dropLabel").hidden=!["DJ","LANDING"].includes($("type").value);
    $("drop").disabled=$("dropLabel").hidden;
  };
  let createOnly=false;
  function openInput(slot=null,create=false){
    if(state.preparing) return;
    createOnly=create;
    const fresh=create||state.demo||!state.athleteId;
    $("inputTitle").textContent=create?"新建场次":"导入测试曲线";
    $("submitRecord").textContent=create?"创建场次":"导入并分析";
    $("dataFields").hidden=create;
    $("athlete").value=fresh?"":state.athleteId;
    $("session").value=fresh?new Date().toLocaleDateString("sv-SE"):state.sessionId;
    $("athlete").readOnly=$("session").readOnly=!fresh;
    $("type").value=slot||types.find(k=>!state.trials.has(k))||types[0];
    $("type").onchange();
    $("drop").disabled=create||$("dropLabel").hidden;
    $("file").value=""; $("mass").value="";
    $("file").required=!create; $("fs").disabled=create;
    $("inputError").textContent="";
    $("inputInfo").textContent=create?"新场次会清空当前槽位。":state.demo?"首次导入会替换演示数据，不与模拟曲线合并。":"同一场次的不同动作会自动联合分析。";
    $("input").showModal();
  }
  $("import").onclick=()=>openInput(state.demo?"DL-CMJ":null);
  $("new").onclick=()=>openInput(null,true);
  $("recordForm").onsubmit=async e=>{
    e.preventDefault();
    const athleteId=$("athlete").value.trim(),sessionId=$("session").value.trim();
    const slot=$("type").value;
    if(!athleteId||!sessionId){$("inputError").textContent="请填队员和场次编号。";return;}
    if(!createOnly&&!state.demo&&state.trials.has(slot)&&!confirm("要替换该动作的已有曲线吗？")) return;
    const clear=()=>{state.trials.clear();state.demo=false;state.athleteId=athleteId;state.sessionId=sessionId;};
    if(createOnly){clear();select(null);invalidate();$("input").close();message("点击动作槽位开始导入。");return;}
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
      const record=await request("biomech/prepare",{...payload,athleteId,sessionId,slot,fs:payload.fs??Number($("fs").value),
        massKg:$("mass").value?Number($("mass").value):payload.massKg,
        dropCm:$("drop").disabled?undefined:payload.dropCm??Number($("drop").value)});
      if(seq!==state.fetching||!$("input").open)return;
      if(state.demo||!state.athleteId) clear();
      storeTrial({...record,athleteId,sessionId});
      select(slot); invalidate();
      $("input").close();
      compute();
    }catch(error){$("inputError").textContent=error.message;}
    finally{$("submitRecord").disabled=false;}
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
    const x0=46,y0=55,w=width-x0-26,h=height-y0-37;
    const max=(t.Fz.length-1)*1000/t.fs;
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
        const x=x0+w*i/(series.length-1),y=Y(series[i]);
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
      (t.Fz_left?`
左 ${t.Fz_left[idx].toFixed(1)} N  右 ${t.Fz_right[idx].toFixed(1)} N`:"");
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

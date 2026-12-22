#!/usr/bin/env python3

import json
from PyQt6.QtWidgets import QWidget, QVBoxLayout
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWebEngineWidgets import QWebEngineView


_HTML = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
  :root{
    --bg:#0b1214; --surf1:#131f23; --surf2:#0b1214; --line:#1d2f36;
    --txt:#e6edf7; --muted:#a9b6b5;
    --alta:#ef4444; --media:#f5b800; --baja:#22c55e; --none:#8a9898;
    --cyc:#ef4444; --miss:#ef4444;
  }
  html{ margin:0; padding:0; }
  body{
    margin:0; padding:14px; box-sizing:border-box; color:var(--txt);
    font-family:-apple-system,'Segoe UI',Roboto,Inter,sans-serif;
    background:var(--bg); height:100vh;
  }
  body{ display:flex; flex-direction:column; overflow:hidden; }
  *{ box-sizing:border-box; }
  ::-webkit-scrollbar{ height:10px; width:10px; }
  ::-webkit-scrollbar-thumb{ background:#1d2f36; border-radius:8px; }
  .head{ display:flex; align-items:baseline; gap:10px; margin:0 0 12px;
    flex-shrink:0; min-width:0; }
  .crumb{ border:1px solid var(--line); background:#0b1214; color:#d3dcdb;
    border-radius:8px; padding:3px 10px; font-size:12px; cursor:pointer;
    flex-shrink:0; }
  .crumb:hover{ border-color:#eecb88; color:#f4f7fc; }
  .stchip{ font-size:12px; font-weight:600; padding:2px 8px; border-radius:8px;
    background:#131f23; flex-shrink:0; }
  .hgoal{ font-size:12px; color:var(--muted); min-width:0; overflow:hidden;
    text-overflow:ellipsis; white-space:nowrap; }
  h2{ color:#f4f7fc; margin:0; font-size:16px; font-weight:700; }
  .sub{ font-size:12px; color:var(--muted); }
  .empty{ color:#8a9898; font-size:13px; padding:26px; text-align:center; }

  .cycband{ display:none; margin:0 0 12px; padding:9px 12px; border-radius:12px;
    background:#2a1215; border:1px solid #7f1d1d; color:#fca5a5;
    font-size:12px; line-height:1.5; }
  .cycband b{ color:#fecaca; }

  .tcard{ position:relative; overflow:hidden; display:flex; flex-direction:column;
    gap:8px; padding:12px 14px; border-radius:12px; background:#101b1f;
    border:1px solid var(--line); border-left:3px solid var(--none);
    transition:border-color .2s, background .2s; }
  .tcard:hover{ background:#13211f; border-top-color:#2a4049; border-right-color:#2a4049;
    border-bottom-color:#2a4049; }
  .tcard.p-alta{ border-left-color:var(--alta); }
  .tcard.p-media{ border-left-color:var(--media); }
  .tcard.p-baja{ border-left-color:var(--baja); }
  .tcard.incycle{ border-color:var(--cyc);
    box-shadow:0 0 16px rgba(239,68,68,.25), 0 6px 16px rgba(0,0,0,.35); }
  .tcard.stub{ border:1px dashed var(--miss); border-left:3px dashed var(--miss);
    background:rgba(42,18,21,.55); }
  .trow{ display:flex; align-items:center; gap:8px; }
  .ttitle{ flex:1; min-width:0; font-size:13px; font-weight:600; color:var(--txt);
    white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .prio{ font-size:12px; font-weight:600; flex-shrink:0; color:var(--muted); }
  .prio.p-alta{ color:#fca5a5; }
  .prio.p-media{ color:#eecb88; }
  .tdesc{ font-size:12px; color:var(--muted); line-height:1.4; max-height:31px;
    overflow:hidden; }
  .stubwhy{ font-size:12px; color:#fca5a5; }

  .pwrap{ position:relative; display:flex; align-items:center; }
  .pstep{ position:absolute; z-index:2; left:0; width:24px; height:100%; border-radius:8px;
    border:1px solid var(--line); background:#0b1214; color:var(--txt); font-size:13px; cursor:pointer;
    flex-shrink:0; line-height:1; opacity:0; transition:opacity .15s; }
  .tcard:hover .pstep, .pstep:focus{ opacity:1; }
  .pstep:last-child{ left:auto; right:0; }
  .chip.quiet{ opacity:0; transition:opacity .15s; }
  .tcard:hover .chip.quiet{ opacity:1; }
  .pstep:hover{ border-color:#eecb88; background:#0e171a; }
  .pbar{ position:relative; flex:1; height:20px; border-radius:8px;
    background:#0b1214; border:1px solid var(--line); overflow:hidden;
    cursor:pointer; }
  .pfill{ position:absolute; inset:0 auto 0 0; border-radius:8px 0 0 6px;
    background:#2c7a70; transition:width .25s; }
  .pnum{ position:relative; z-index:1; display:block; text-align:center;
    font-size:12px; font-weight:700; color:#f4f7fc; line-height:20px; }
  .pnum input{ width:52px; background:#0b1214; color:var(--txt);
    border:1px solid #eecb88; border-radius:4px; font-size:12px; padding:1px 4px;
    text-align:center; }

  .chips{ display:flex; align-items:center; gap:6px; flex-wrap:wrap; }
  .chip{ font-size:12px; padding:2px 8px; border-radius:8px; background:#1d2f36;
    color:#d3dcdb; cursor:pointer; border:1px solid transparent; }
  .chip:hover{ border-color:#eecb88; }
  .chip.warn{ background:#5e1616; color:#fca5a5; }
  .chip.gate{ background:#3a3322; color:#eecb88; cursor:default; }
  .chip.gate.go{ background:#14312d; color:#5fd4c4; }
  .depnames{ font-size:12px; color:var(--muted); white-space:nowrap;
    overflow:hidden; text-overflow:ellipsis; min-width:0; flex:1; }

  #board{ flex:1; min-height:0; display:flex; gap:12px; }
  .cols{ flex:1; min-width:0; min-height:0; display:grid; gap:10px;
    grid-template-columns:var(--cols, repeat(var(--n),minmax(0,1fr))); }
  .col{ min-width:0; min-height:0; display:flex; flex-direction:column; gap:8px;
    padding:10px; border-radius:12px; overflow-y:auto; overflow-x:hidden;
    background:#0d1719; border:1px solid transparent; transition:border-color .2s, background .2s; }
  .colhead{ position:sticky; top:-10px; z-index:2; margin:-10px -10px 0;
    padding:10px 12px 8px; background:#0d1719; border-radius:12px 12px 0 0; }
  .colempty{ font-size:12px; color:#8a9898; padding:6px 2px; }
  .rail{ flex:0 0 210px; min-height:0; overflow-y:auto; display:flex;
    flex-direction:column; gap:4px; padding-right:2px; }
  .rhead{ font-size:12px; font-weight:600; color:var(--muted); margin:4px 9px 4px; }
  .ritem{ display:flex; align-items:center; gap:8px; padding:7px 9px;
    border-radius:8px; border:1px solid transparent; cursor:pointer;
    font-size:13px; color:#d3dcdb; min-width:0; }
  .ritem:hover{ background:#0e171a; }
  .ritem.on{ background:#131f23; border-color:#eecb88; color:#f4f7fc; }
  .ritem.over{ border-color:#eecb88; background:#131f23; }
  [data-task].over > .tcard{ border-color:#eecb88; }
  .chip.sub{ background:#1d2f36; color:#e6edf7; font-weight:600; }
  .addbtn{ border:1px dashed #2a4049; background:transparent; color:#a9b6b5;
    border-radius:8px; padding:6px 10px; font-size:12px; cursor:pointer;
    text-align:left; flex-shrink:0; }
  .addbtn:hover{ border-color:#eecb88; color:#e6edf7; }
  .addin{ width:100%; background:#0b1214; color:var(--txt); border:1px solid #eecb88;
    border-radius:8px; padding:7px 10px; font-size:13px; outline:none;
    flex-shrink:0; }
  .ritem .rt{ flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis;
    white-space:nowrap; }
  .ritem .rn{ font-size:12px; color:var(--muted); flex-shrink:0; }
  .dot{ width:8px; height:8px; border-radius:50%; flex-shrink:0; background:#8a9898; }
  .stchip{ color:#d3dcdb; } .stchip.st-doing, .stchip.st-review{ color:#eecb88; }
  .stchip.st-done{ color:#5fd4c4; }
  .dot.st-future, .dot.st-loose{ background:transparent; box-shadow:inset 0 0 0 1.5px #5d6d6d; }
  .dot.st-planned{ background:#8a9898; }
  .dot.st-doing{ background:#eecb88; } .dot.st-review{ background:#eecb88; opacity:.6; }
  .dot.st-done{ background:#5fd4c4; }
  .trowmini{ display:flex; align-items:center; gap:8px; padding:6px 9px;
    border-radius:8px; background:#0b1214; border:1px solid var(--line);
    font-size:12px; cursor:grab; min-width:0; }
  .trowmini .rt{ flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis;
    white-space:nowrap; }
  .trowmini .rn{ color:var(--muted); flex-shrink:0; }
  .col.over{ border-color:#eecb88; background:#131f23; }
  .colhead{ display:flex; align-items:center; gap:8px; font-size:13px;
    font-weight:600; color:#e6edf7; white-space:nowrap; }
  .colhead .n{ color:var(--muted); font-weight:500; margin-left:auto; }
  .col.none .colhead .n{ display:none; }
  .lcard{ display:flex; flex-direction:column; gap:8px; padding:12px 14px;
    border-radius:12px; background:#101b1f; border:1px solid var(--line);
    cursor:pointer; flex-shrink:0; transition:border-color .2s, background .2s; }
  .ghost{ position:fixed; z-index:30; margin:0; pointer-events:none;
    box-shadow:0 14px 34px rgba(0,0,0,.55); }
  .lcard:hover{ border-color:#eecb88; }
  .lcard.over{ border-color:#eecb88; background:#131f23; }
  .lgoal{ display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical;
    overflow:hidden; }
  .lmeta{ display:flex; gap:10px; font-size:12px; color:var(--muted); }
  .col .tcard{ flex-shrink:0; }
  .ltitle{ font-size:13px; font-weight:600; color:#f4f7fc; word-break:break-word; }
  .lgoal{ font-size:12px; color:var(--muted); line-height:1.4; }
  .lprog{ display:flex; align-items:center; gap:8px; font-size:12px; color:var(--muted); }
  .lbar{ flex:1; height:4px; border-radius:4px; background:#1d2f36; overflow:hidden; }
  .lbar i{ display:block; height:100%; background:#5fd4c4; transition:width .4s; }
  .ltasks{ display:flex; flex-direction:column; gap:6px; }
  .col .tcard.mini{ width:auto; cursor:grab; }

  #treewrap{ flex:1; min-height:0; overflow:auto; border-radius:12px; border:1px solid #131f23;
    padding:2px; background:
      radial-gradient(circle at 1px 1px, rgba(148,163,184,.10) 1px, transparent 0) 0 0/22px 22px,
      linear-gradient(180deg,#0b1214,#0b1214); }
  #treeinner{ position:relative; }
  #treeinner .tcard{ position:absolute; }
  .tcard.mini{ width:200px; padding:8px 10px 9px; gap:5px; border-radius:12px; }
  .tcard.mini .ttitle{ font-size:12px; }
  .tcard.mini .tdesc{ display:none; }
  .tcard.mini .depnames{ display:none; }
  .tcard.mini .prio{ font-size:12px; padding:1px 6px; }
  .tcard.mini .pbar{ height:16px; }
  .tcard.mini .pnum{ line-height:16px; font-size:12px; }
  .tcard.mini .pnum input{ width:44px; font-size:12px; }
  .tcard.mini .pstep{ width:20px; font-size:12px; border-radius:8px; }
  .tcard.mini .chip{ font-size:12px; padding:1px 6px; }
  .conn{ fill:none; stroke-width:1.8; opacity:.85; stroke-linecap:round;
    filter:none; }
  .conn.cyc{ stroke:var(--cyc); opacity:1;
    filter:drop-shadow(0 0 3px rgba(239,68,68,.7)); stroke-dasharray:7 5; }
  .conn.miss{ stroke:var(--miss); stroke-dasharray:3 5;
    filter:drop-shadow(0 0 2px rgba(239,68,68,.45)); }

  .day{ font-size:12px; font-weight:700; letter-spacing:.6px; color:#e6edf7;
    margin:16px 0 8px; }
  .ev{ display:flex; align-items:baseline; gap:9px; padding:7px 11px;
    border-radius:12px; background:#101b1f;
    border:1px solid var(--line); margin-bottom:7px; font-size:12px; }
  .ev .tm{ font-family:'SF Mono',ui-monospace,Menlo,monospace; font-size:12px;
    color:#a9b6b5; flex-shrink:0; }
  .ev .txt{ flex:1; min-width:0; line-height:1.45; }
  .ev .txt b{ color:#f4f7fc; font-weight:600; }
  .ev .txt i{ color:var(--muted); font-style:normal; }
  .hostchip{ font-size:12px; padding:1px 7px; border-radius:8px;
    background:#1d2f36; color:#d3dcdb; flex-shrink:0; }

  #veil{ display:none; position:fixed; inset:0; background:rgba(5,9,18,.72);
    z-index:40; }
  #picker{ display:none; position:fixed; z-index:41; left:50%; top:50%;
    transform:translate(-50%,-50%); width:min(460px,92vw); max-height:74vh;
    overflow:auto; padding:16px; border-radius:12px;
    background:#0e171a; border:1px solid #2a4049; box-shadow:0 14px 34px rgba(0,0,0,.6); }
  #picker h3{ margin:0 0 4px; font-size:14px; color:#f4f7fc; }
  #picker .sub{ margin:0 0 12px; display:block; }
  .prow{ display:flex; align-items:center; gap:9px; padding:7px 9px;
    border-radius:8px; cursor:pointer; font-size:13px; }
  .prow:hover{ background:#131f23; }
  .prow input{ accent-color:#eecb88; }
  .prow .miss{ color:#fca5a5; }
  .pbtns{ display:flex; gap:9px; justify-content:flex-end; margin-top:13px; }
  .btn{ border-radius:8px; padding:8px 15px; font-size:13px; font-weight:700;
    cursor:pointer; color:#e6edf7; background:#1d2f36; border:1px solid #3f4e4f; }
  .btn:hover{ background:#2a4049; }
  .btn.run{ background:#3a3322; border-color:#eecb88; }
</style></head>
<body>
  <div class="head"><h2 id="ptitle"></h2><span class="sub" id="psub"></span></div>
  <div class="cycband" id="cycband"></div>
  <div id="board"></div>
  <div id="treewrap" style="display:none"><div id="treeinner"></div></div>
  <div id="timeline" style="display:none; flex:1; min-height:0; overflow:auto"></div>
  <div id="veil" onclick="closePicker()"></div>
  <div id="picker"></div>

<script>
let S = {project:'', tasks:[], missing:{}, events:[], lines:[],
         line_states:['future','planned','doing','review','done']};
let L = {};
let VIEW = 'board';
let EDITS = [];
let PICK = null;
let SPACE = null;
let TP = [];
const TMP = {};
const LOOSE = '__loose';
const STEP_T = {};

function lb(k,d){ const v=L&&L[k]; return (v===undefined||v===null||v==='')?(d||''):v; }
function esc(s){ return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
function fmt(k,d,vars){ let s=lb(k,d);
  Object.keys(vars||{}).forEach(x=>{ s=s.split('{'+x+'}').join(vars[x]); });
  return s; }
function count(k,n){ return fmt(n===1?k+'_one':k,'{n}',{n:n}); }
function pcls(p){ p=String(p||'').toLowerCase();
  if(p==='alta'||p==='high') return 'p-alta';
  if(p==='media'||p==='normal'||p==='medium') return 'p-media';
  if(p==='baja'||p==='low') return 'p-baja';
  return 'p-none'; }
function byU(u){ return S.tasks.find(t=>t.uuid===u); }

function setLabels(json){ try{ L=JSON.parse(json)||{}; }catch(e){ L={}; }
  render(); }
window.setLabels = setLabels;

function setState(json){
  const prevProject=S.project;
  try{ const s=JSON.parse(json); if(s && typeof s==='object') S=Object.assign(
    {project:'',tasks:[],missing:{},events:[],lines:[],
     line_states:['future','planned','doing','review','done']}, s); }catch(e){ return; }
  const real=(id)=>{ const m=TMP[id]; if(!m) return id;
    const hit=m.kind==='line' ? (S.lines||[]).find(l=>l.title===m.title)
      : S.tasks.find(t=>t.title===m.title && (t.parent||'')===real(m.parent));
    return hit?hit.uuid:id; };
  if(SPACE) SPACE=real(SPACE);
  TP=TP.map(real);
  if(S.project!==prevProject || (SPACE && SPACE!==LOOSE && !lineU(SPACE))){ SPACE=null; TP=[]; }
  const cut=TP.findIndex(u=>!byU(u)); if(cut>=0) TP=TP.slice(0,cut);
  render(); }
function openSpace(u){ SPACE=u||null; TP=[]; render(); }
function openTask(u){
  const t=byU(u); if(!t) return;
  const path=[]; let cur=t, guard=0;
  while(cur && guard++<50){ path.unshift(cur.uuid); cur=byU(cur.parent); }
  const k=knownLines(); SPACE=(t.line && k.has(t.line))?t.line:LOOSE; TP=path; render(); }
function openDepth(i){ TP=TP.slice(0,i); render(); }
window.openTask = openTask;
function kids(u){ return S.tasks.filter(t=>t.parent===u); }
function subtree(u){ const out=[]; const st=[u]; const seen=new Set([u]);
  while(st.length){ const c=st.pop(); kids(c).forEach(t=>{ if(!seen.has(t.uuid)){
    seen.add(t.uuid); out.push(t); st.push(t.uuid); } }); }
  return out; }
function topOf(t){ return !t.parent || !byU(t.parent); }
window.openSpace = openSpace;
function knownLines(){ return new Set((S.lines||[]).map(l=>l.uuid)); }
function inSpace(t, sp){ const k=knownLines();
  return sp===LOOSE ? (!t.line || !k.has(t.line)) : t.line===sp; }
function scoped(){
  if(TP.length) return subtree(TP[TP.length-1]);
  return SPACE ? S.tasks.filter(t=>inSpace(t,SPACE)) : S.tasks; }
function here(){
  if(TP.length) return kids(TP[TP.length-1]);
  return S.tasks.filter(t=>inSpace(t,SPACE) && topOf(t)); }
window.setState = setState;

function showView(v){ if(['board','tree','timeline'].indexOf(v)>=0){ VIEW=v; render(); } }
window.showView = showView;

function drainEdits(){ const out=JSON.stringify(EDITS); EDITS=[]; return out; }
window.drainEdits = drainEdits;

function queueEdit(u, field, value){
  const t=byU(u)||lineU(u); if(!t) return;
  EDITS=EDITS.filter(e=>!(e.uuid===u && e.field===field));
  EDITS.push({uuid:u, id:t.id, rev:t.rev||1, project:S.project,
              field:field, value:value});
}
function lineU(u){ return (S.lines||[]).find(l=>l.uuid===u); }

let DRAG=null;
function dragStart(ev, kind, u){ ev.stopPropagation(); DRAG={kind:kind, u:u};
  try{ ev.dataTransfer.setData('text/plain', u); ev.dataTransfer.effectAllowed='move'; }catch(e){} }
function dragOver(ev, el){ if(!DRAG) return; ev.preventDefault(); ev.stopPropagation();
  el.classList.add('over'); }
function dragLeave(el){ el.classList.remove('over'); }
function dropOnCol(ev, state){
  ev.preventDefault(); ev.stopPropagation();
  document.querySelectorAll('.over').forEach(x=>x.classList.remove('over'));
  const d=DRAG; DRAG=null; if(!d) return;
  if(d.kind==='line' && state!=='loose'){
    const l=lineU(d.u); if(!l || l.state===state) return;
    l.state=state; queueEdit(d.u,'line_state',state); render();
  } else if(d.kind==='task' && state==='loose'){
    const t=byU(d.u); if(!t || !t.line) return;
    t.line=''; queueEdit(d.u,'line',''); render();
  }
}
function dropOnLine(ev, lu){
  ev.preventDefault(); ev.stopPropagation();
  document.querySelectorAll('.over').forEach(x=>x.classList.remove('over'));
  const d=DRAG; DRAG=null; if(!d) return;
  if(d.kind==='task'){ const t=byU(d.u); if(!t || t.line===lu) return;
    t.line=lu; queueEdit(d.u,'line',lu); render(); }
  else if(d.kind==='line'){ const l=lineU(d.u), to=lineU(lu);
    if(l && to && l.state!==to.state){ l.state=to.state;
      queueEdit(d.u,'line_state',to.state); render(); } }
}


function stepProg(u, d){
  const t=byU(u); if(!t) return;
  t.progress=Math.max(0,Math.min(100,(parseInt(t.progress)||0)+d));
  paintProg(u);
  clearTimeout(STEP_T[u]);
  STEP_T[u]=setTimeout(()=>{ queueEdit(u,'progress',t.progress); },650);
}
function barClick(ev,u){
  const r=ev.currentTarget.getBoundingClientRect();
  const v=Math.round(((ev.clientX-r.left)/r.width)*20)*5;
  const t=byU(u); if(!t) return;
  t.progress=Math.max(0,Math.min(100,v)); paintProg(u);
  queueEdit(u,'progress',t.progress);
}
function editNum(ev,u){
  ev.stopPropagation();
  const t=byU(u); if(!t) return;
  const span=ev.currentTarget;
  span.innerHTML='<input type="number" min="0" max="100" step="5" value="'
    +(parseInt(t.progress)||0)+'">';
  const inp=span.querySelector('input');
  inp.focus(); inp.select();
  const commit=()=>{ let v=parseInt(inp.value); if(isNaN(v)) v=t.progress;
    t.progress=Math.max(0,Math.min(100,v));
    queueEdit(u,'progress',t.progress); paintProg(u); };
  inp.addEventListener('keydown',e=>{
    if(e.key==='Enter'){ commit(); }
    if(e.key==='Escape'){ paintProg(u); }
    e.stopPropagation(); });
  inp.addEventListener('blur',commit);
  inp.addEventListener('click',e=>e.stopPropagation());
}
function paintProg(u){
  const t=byU(u); if(!t) return;
  document.querySelectorAll('[data-u="'+u+'"]').forEach(card=>{
    const f=card.querySelector('.pfill'), n=card.querySelector('.pnum');
    if(f) f.style.width=(parseInt(t.progress)||0)+'%';
    if(n) n.textContent=(parseInt(t.progress)||0)+'%';
  });
}


function openDeps(ev,u){
  ev.stopPropagation();
  const t=byU(u); if(!t) return;
  PICK=u;
  const cur=new Set(t.deps||[]);
  let rows='';
  S.tasks.filter(x=>x.uuid && x.uuid!==u).forEach(x=>{
    rows+='<label class="prow"><input type="checkbox" value="'+esc(x.uuid)+'"'
      +(cur.has(x.uuid)?' checked':'')+'><span>'+esc(x.title||'')+'</span></label>';
  });
  (t.deps||[]).forEach(d=>{
    const m=S.missing[d];
    if(!m) return;
    rows+='<label class="prow"><input type="checkbox" value="'+esc(d)+'" checked>'
      +'<span class="miss">'+esc(m.title||d.slice(0,8))+' — '+esc(missWhy(m))
      +'</span></label>';
  });
  document.getElementById('picker').innerHTML=
    '<h3>'+esc(fmt('deps_title','«{t}» depends on…',{t:t.title||''}))+'</h3>'
    +'<span class="sub">'+esc(lb('deps_sub',''))+'</span>'
    +(rows||'<div class="empty">'+esc(lb('deps_none_avail',''))+'</div>')
    +'<div class="pbtns"><button class="btn" onclick="closePicker()">'
    +esc(lb('cancel','Cancel'))+'</button>'
    +'<button class="btn run" onclick="saveDeps()">'+esc(lb('save','Save'))
    +'</button></div>';
  document.getElementById('veil').style.display='block';
  document.getElementById('picker').style.display='block';
}
function closePicker(){ PICK=null;
  document.getElementById('veil').style.display='none';
  document.getElementById('picker').style.display='none'; }
function saveDeps(){
  if(PICK==null) return;
  const t=byU(PICK);
  const sel=[...document.querySelectorAll('#picker input:checked')].map(i=>i.value);
  if(t){ t.deps=sel; queueEdit(PICK,'deps',sel); }
  closePicker(); render();
}

function missWhy(m){
  if(!m) return lb('miss_unknown','does not exist here');
  if(m.state==='deleted') return lb('miss_deleted','deleted')+(m.editor?' · '+m.editor:'');
  if(m.state==='elsewhere') return fmt('miss_elsewhere','in «{p}»',{p:m.project||'?'});
  return lb('miss_unknown','does not exist here');
}


function depGate(t){
  const ds=(t.deps||[]).filter(d=>byU(d)||S.missing[d]);
  if(!ds.length) return null;
  const ok=ds.filter(d=>{ const x=byU(d);
    return x && (parseInt(x.progress)||0)>=100; }).length;
  return {ok:ok, n:ds.length, go:ok===ds.length};
}

function cardHtml(t, cyc, mini){
  const pc=pcls(t.priority);
  const depNames=(t.deps||[]).map(d=>{
    const x=byU(d); if(x) return esc(x.title||'');
    const m=S.missing[d];
    return '<span style="color:#fca5a5">'+esc((m&&m.title)||d.slice(0,8))+'</span>';
  }).join(' · ');
  const p=parseInt(t.progress)||0;
  return '<div class="tcard '+pc+(cyc?' incycle':'')+(mini?' mini':'')
    +'" data-u="'+esc(t.uuid)+'">'
    +'<div class="trow"><div class="ttitle" title="'+esc(t.title||'')+'">'
    +esc(t.title||'')+'</div>'
    +'<span class="prio '+pc+'">'+esc(lb('prio_'+pc.slice(2),t.priority||''))+'</span></div>'
    +(t.description?'<div class="tdesc" title="'+esc(t.description)+'">'
      +esc(t.description)+'</div>':'')
    +'<div class="pwrap">'
    +'<button class="pstep" onclick="stepProg(\''+esc(t.uuid)+'\',-5)">−</button>'
    +'<div class="pbar" onclick="barClick(event,\''+esc(t.uuid)+'\')">'
    +'<div class="pfill" style="width:'+p+'%"></div>'
    +'<span class="pnum" onclick="editNum(event,\''+esc(t.uuid)+'\')" title="'
    +esc(lb('pnum_tip',''))+'">'+p+'%</span></div>'
    +'<button class="pstep" onclick="stepProg(\''+esc(t.uuid)+'\',5)">+</button>'
    +'</div>'
    +'<div class="chips"><span class="chip'+((t.deps||[]).length?'':' quiet')+((t.deps||[]).some(d=>S.missing[d])?' warn':'')
    +'" title="'+esc(lb('deps_tip',''))+'" onclick="openDeps(event,\''
    +esc(t.uuid)+'\')">'+esc((t.deps||[]).length?fmt('deps_n','🔗 {n}',{n:t.deps.length}):lb('deps_add','Depends on…'))+'</span>'
    +(function(){ const g=depGate(t); if(!g) return '';
      return '<span class="chip gate'+(g.go?' go':'')+'" title="'
        +esc(g.go?lb('ready_tip',''):fmt('blocked_tip','',{k:g.ok,n:g.n}))
        +'">'+(g.go?'✔':'⛔')+' '+g.ok+'/'+g.n+'</span>'; })()
    +(depNames?'<span class="depnames" title="'+esc(lb('depends_on','depends on'))
      +'">← '+depNames+'</span>':'')
    +'</div></div>';
}
function stubHtml(d){
  const m=S.missing[d]||{};
  return '<div class="tcard stub mini" data-stub="'+esc(d)+'">'
    +'<div class="trow"><div class="ttitle">'+esc(m.title||d.slice(0,8))+'</div></div>'
    +'<div class="stubwhy">⚠ '+esc(missWhy(m))+'</div></div>';
}




function sccs(){
  const idx={}, low={}, onstk={}, stk=[]; let n=0; const out=[];
  const adj={};
  S.tasks.forEach(t=>{ adj[t.uuid]=adj[t.uuid]||[];
    (t.deps||[]).forEach(d=>{ if(byU(d)){ (adj[d]=adj[d]||[]).push(t.uuid); } }); });
  function strong(v){
    const st=[[v,0]];
    while(st.length){
      const fr=st[st.length-1], u=fr[0];
      if(fr[1]===0){ idx[u]=low[u]=n++; stk.push(u); onstk[u]=true; }
      let advanced=false;
      const nb=adj[u]||[];
      while(fr[1]<nb.length){
        const w=nb[fr[1]++];
        if(idx[w]===undefined){ st.push([w,0]); advanced=true; break; }
        else if(onstk[w]){ low[u]=Math.min(low[u],idx[w]); }
      }
      if(advanced) continue;
      if(low[u]===idx[u]){
        const comp=[]; let w;
        do{ w=stk.pop(); onstk[w]=false; comp.push(w); }while(w!==u);
        if(comp.length>1) out.push(comp);
      }
      st.pop();
      if(st.length){ const p=st[st.length-1][0]; low[p]=Math.min(low[p],low[u]); }
    }
  }
  S.tasks.forEach(t=>{ if(t.uuid && idx[t.uuid]===undefined) strong(t.uuid); });
  return out;
}

function render(){
  const boardEl=document.getElementById('board');
  const treeEl=document.getElementById('treewrap');
  const tlEl=document.getElementById('timeline');
  boardEl.style.display = VIEW==='board' ? 'flex' : 'none';
  treeEl.style.display  = VIEW==='tree'  ? 'block' : 'none';
  tlEl.style.display    = VIEW==='timeline' ? 'block' : 'none';
  renderHead();
  const comps=sccs();
  const cyc=new Set(); comps.forEach(c=>c.forEach(u=>cyc.add(u)));
  const band=document.getElementById('cycband');
  if(comps.length && VIEW!=='timeline'){
    band.style.display='block';
    band.innerHTML='<b>'+esc(lb('cycle','⚠ dependency cycle — nobody may have created it: two replicas can converge into one. Shown, never auto-broken:'))+'</b><br>'
      +comps.map(c=>{
        const names=c.map(u=>esc((byU(u)||{}).title||u.slice(0,8)));
        return names.concat(names[0]).join(' → ');
      }).join('<br>');
  } else band.style.display='none';
  if(VIEW==='board'){ const was=places(); renderBoard(cyc); travel(was); }
  else if(VIEW==='tree') renderTree(cyc,comps);
  else renderTimeline();
}

let WHERE='';
function places(){
  const m={}, at=[VIEW,S.project,SPACE,TP.join()].join('|');
  if(at===WHERE) document.querySelectorAll('#board [data-line],#board [data-task]').forEach(e=>{
    m[e.dataset.line||e.dataset.task]=e.getBoundingClientRect(); });
  WHERE=at; return m; }
function travel(was){
  if(!Object.keys(was).length || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  document.querySelectorAll('#board [data-line],#board [data-task]').forEach(e=>{
    const a=was[e.dataset.line||e.dataset.task], b=e.getBoundingClientRect();
    if(!a){ e.animate([{opacity:0,transform:'translateY(8px)'},{opacity:1,transform:'none'}],
      {duration:320,easing:'ease-out'}); return; }
    const dx=a.left-b.left, dy=a.top-b.top;
    if(Math.abs(dx)<4 && Math.abs(dy)<4) return;
    const g=e.cloneNode(true); g.classList.add('ghost'); g.style.left=b.left+'px';
    g.style.top=b.top+'px'; g.style.width=b.width+'px'; document.body.appendChild(g);
    e.style.visibility='hidden';
    const an=g.animate([{transform:'translate('+dx+'px,'+dy+'px)'},{transform:'none'}],
      {duration:520,easing:'cubic-bezier(.2,.85,.25,1)'});
    an.onfinish=an.oncancel=()=>{ g.remove(); e.style.visibility=''; };
  }); }

function renderHead(){
  const h=document.querySelector('.head');
  const n=scoped().length;
  if(!SPACE){
    h.innerHTML='<h2>'+esc(S.project||'')+'</h2><span class="sub">'
      +esc(count('subcount',n))+' · '+esc(count('lines_count',(S.lines||[]).length))+'</span>';
    return;
  }
  const l=SPACE===LOOSE?null:lineU(SPACE);
  const st=l?l.state:'loose';
  const lname=l?(l.title||''):lb('col_loose','Loose tasks');
  let crumbs='<button class="crumb" onclick="openSpace(null)" title="'
    +esc(lb('back_tip',''))+'">‹ '+esc(S.project||'')+'</button>';
  if(TP.length){
    crumbs+='<button class="crumb" onclick="openDepth(0)">'+esc(lname)+'</button>';
    TP.slice(0,-1).forEach((u,i)=>{ crumbs+='<button class="crumb" onclick="openDepth('+(i+1)+')">'
      +esc((byU(u)||{}).title||'')+'</button>'; });
    const cur=byU(TP[TP.length-1])||{};
    h.innerHTML=crumbs+'<h2>'+esc(cur.title||'')+'</h2>'
      +'<span class="stchip st-'+esc(st)+'">'+(parseInt(cur.progress)||0)+'%</span>'
      +'<span class="sub">'+esc(count('subtasks_n',kids(cur.uuid).length))+'</span>'
      +(cur.description?'<span class="hgoal" title="'+esc(cur.description)+'">— '+esc(cur.description)+'</span>':'');
    return;
  }
  h.innerHTML=crumbs
    +'<h2>'+esc(lname)+'</h2>'
    +'<span class="stchip st-'+esc(st)+'">'+esc(l?colName(st):lb('col_loose','Loose'))+'</span>'
    +'<span class="sub">'+esc(count('subcount',n))+'</span>'
    +(l&&l.goal?'<span class="hgoal" title="'+esc(l.goal)+'">— '+esc(l.goal)+'</span>':'');
}
function lineStats(u){
  const mine=S.tasks.filter(t=>inSpace(t,u));
  const fin=mine.filter(t=>(parseInt(t.progress)||0)>=100).length;
  const pct=mine.length?Math.round(mine.reduce((a,t)=>a+(parseInt(t.progress)||0),0)/mine.length):0;
  const blocked=mine.filter(t=>{ const g=depGate(t); return g && !g.go
    && (parseInt(t.progress)||0)<100; }).length;
  return {n:mine.length, fin:fin, pct:pct, blocked:blocked};
}
function lineCard(l, cyc){
  const s_=lineStats(l.uuid);
  return '<div class="lcard" draggable="true" data-line="'+esc(l.uuid)+'"'
    +' title="'+esc(lb('open_line_tip',''))+'"'
    +' onclick="openSpace(\''+esc(l.uuid)+'\')"'
    +' ondragstart="dragStart(event,\'line\',\''+esc(l.uuid)+'\')"'
    +' ondragover="dragOver(event,this)" ondragleave="dragLeave(this)"'
    +' ondrop="dropOnLine(event,\''+esc(l.uuid)+'\')">'
    +'<div class="ltitle">'+esc(l.title||'')+'</div>'
    +(l.goal?'<div class="lgoal">'+esc(l.goal)+'</div>':'')
    +'<div class="lprog"><span class="lbar"><i style="width:'+s_.pct+'%"></i></span>'
    +esc(s_.n?fmt('line_tasks','{k}/{n} tasks',{k:s_.fin,n:s_.n}):lb('line_no_tasks','no tasks yet'))+'</div>'
    +(s_.blocked?'<div class="lmeta"><span>⛔ '+esc(fmt('line_blocked','{n} blocked',{n:s_.blocked}))
      +'</span></div>':'')
    +'</div>';
}
function looseRow(t){
  return '<div class="trowmini" draggable="true" title="'+esc(t.title||'')+'"'
    +' ondragstart="dragStart(event,\'task\',\''+esc(t.uuid)+'\')">'
    +'<span class="rt">'+esc(t.title||'')+'</span><span class="rn">'
    +(parseInt(t.progress)||0)+'%</span></div>';
}
function progCol(t){ const p=parseInt(t.progress)||0;
  return p>=100?'finished':(p>0?'inprogress':'todo'); }
function dropOnProg(ev, col){
  ev.preventDefault(); ev.stopPropagation();
  document.querySelectorAll('.over').forEach(x=>x.classList.remove('over'));
  const d=DRAG; DRAG=null; if(!d || d.kind!=='task') return;
  const t=byU(d.u); if(!t || progCol(t)===col) return;
  const p=parseInt(t.progress)||0;
  t.progress = col==='todo'?0:(col==='finished'?100:(p>=100?95:5));
  queueEdit(d.u,'progress',t.progress); render();
}
function dropOnSpace(ev, u){
  ev.preventDefault(); ev.stopPropagation();
  document.querySelectorAll('.over').forEach(x=>x.classList.remove('over'));
  const d=DRAG; DRAG=null; if(!d || d.kind!=='task') return;
  const t=byU(d.u); const to=(u===LOOSE)?'':u;
  if(!t || ((t.line||'')===to && topOf(t))) return;
  if(t.parent){ t.parent=''; queueEdit(d.u,'parent',''); }
  t.line=to; queueEdit(d.u,'line',to); subtree(d.u).forEach(x=>{ x.line=to; }); render();
}
function renderRail(){
  const items=[];
  const lines=S.lines||[];
  (S.line_states||[]).forEach(st=>{
    lines.filter(l=>l.state===st).forEach(l=>{
      const s_=lineStats(l.uuid);
      items.push('<div class="ritem'+(SPACE===l.uuid?' on':'')+'" data-space="'+esc(l.uuid)+'"'
        +' onclick="openSpace(\''+esc(l.uuid)+'\')"'
        +' ondragover="dragOver(event,this)" ondragleave="dragLeave(this)"'
        +' ondrop="dropOnSpace(event,\''+esc(l.uuid)+'\')" title="'+esc(colName(st))+'">'
        +'<span class="dot st-'+esc(st)+'"></span><span class="rt">'+esc(l.title||'')
        +'</span><span class="rn">'+s_.fin+'/'+s_.n+'</span></div>');
    });
  });
  const ls=lineStats(LOOSE);
  items.push('<div class="ritem'+(SPACE===LOOSE?' on':'')+'" data-space="'+LOOSE+'"'
    +' onclick="openSpace(\''+LOOSE+'\')"'
    +' ondragover="dragOver(event,this)" ondragleave="dragLeave(this)"'
    +' ondrop="dropOnSpace(event,\''+LOOSE+'\')">'
    +'<span class="dot st-loose"></span><span class="rt">'+esc(lb('col_loose','Loose tasks'))
    +'</span><span class="rn">'+ls.fin+'/'+ls.n+'</span></div>');
  return '<div class="rail"><div class="rhead">'+esc(lb('rail_head','Lines'))+'</div>'
    +items.join('')+'</div>';
}
function addInline(btn, kind){
  const inp=document.createElement('input');
  inp.className='addin';
  inp.placeholder=kind==='line'?lb('new_line_ph','New line…'):lb('new_task_ph','New task…');
  btn.replaceWith(inp); inp.focus();
  let done=false;
  const finish=(save)=>{ if(done) return; done=true;
    const title=inp.value.trim();
    if(save && title){
      const v={title:title};
      if(kind==='task'){ v.line=(SPACE&&SPACE!==LOOSE)?SPACE:'';
        v.parent=TP.length?TP[TP.length-1]:''; }
      const tmp='new-'+Date.now();
      v.tmp=tmp; TMP[tmp]={kind:kind, title:title, line:v.line||'', parent:v.parent||''};
      EDITS.push({uuid:'', id:'', rev:1, project:S.project,
                  field:kind==='line'?'new_line':'new_task', value:v});
      if(kind==='line') (S.lines=S.lines||[]).push({uuid:tmp,title:title,goal:'',state:'planned'});
      else S.tasks.push({uuid:tmp,id:tmp,title:title,progress:0,priority:'Media',deps:[],
                         line:v.line,parent:v.parent,description:''});
    }
    render(); };
  inp.addEventListener('keydown',e=>{ if(e.key==='Enter') finish(true);
    else if(e.key==='Escape') finish(false); });
  inp.addEventListener('blur',()=>finish(true));
}
window.addInline = addInline;
function dropOnTask(ev, u){
  ev.preventDefault(); ev.stopPropagation();
  document.querySelectorAll('.over').forEach(x=>x.classList.remove('over'));
  const d=DRAG; DRAG=null; if(!d || d.kind!=='task' || d.u===u) return;
  const t=byU(d.u), to=byU(u); if(!t || !to || t.parent===u) return;
  if(subtree(d.u).some(x=>x.uuid===u)) return;
  t.parent=u; queueEdit(d.u,'parent',u);
  if((t.line||'')!==(to.line||'')){ t.line=to.line||''; queueEdit(d.u,'line',t.line); }
  render();
}
function spaceCard(t, cyc){
  const ks=kids(t.uuid);
  const kf=ks.filter(x=>(parseInt(x.progress)||0)>=100).length;
  return '<div draggable="true" data-task="'+esc(t.uuid)+'"'
    +' ondragstart="dragStart(event,\'task\',\''+esc(t.uuid)+'\')"'
    +' ondragover="dragOver(event,this)" ondragleave="dragLeave(this)"'
    +' ondrop="dropOnTask(event,\''+esc(t.uuid)+'\')">'
    +cardHtml(t,cyc.has(t.uuid),false)
      .replace('<div class="chips">','<div class="chips"><span class="chip sub'+(ks.length?'':' quiet')+'" title="'
        +esc(lb('open_task_tip',''))+'" onclick="openTask(\''+esc(t.uuid)+'\')">▸ '
        +(ks.length?(kf+'/'+ks.length):esc(lb('add_subtask','Subtask')))+'</span>')
    +'</div>';
}
function renderSpace(cyc){
  const el=document.getElementById('board');
  const mine=here();
  const cols=['todo','inprogress','finished'].map(c=>{
    const here=mine.filter(t=>progCol(t)===c);
    return '<div class="col s-'+c+(here.length||c==='todo'?'':' none')+'" ondragover="dragOver(event,this)" ondragleave="dragLeave(this)"'
      +' ondrop="dropOnProg(event,\''+c+'\')"><div class="colhead"><span class="dot st-'
      +({todo:'planned',inprogress:'doing',finished:'done'})[c]+'"></span>'
      +esc(({todo:lb('col_todo','To do'), inprogress:lb('col_inprogress','In progress'),
             finished:lb('col_finished','Finished')})[c])+'<span class="n">'+here.length+'</span></div>'
      +(c==='todo'?'<button class="addbtn" onclick="addInline(this,\'task\')">+ '
        +esc(TP.length?lb('add_subtask','Subtask'):lb('add_task','Task'))+'</button>':'')
      +(here.length?here.map(t=>spaceCard(t,cyc)).join('')
        :(c==='todo'?'':'<div class="colempty">'+esc(lb('space_empty','Nothing here.'))+'</div>'))
      +'</div>';
  });
  el.innerHTML=renderRail()+'<div class="cols" style="--n:3">'+cols.join('')+'</div>';
}
function taskDrag(t, cyc){
  return '<div draggable="true" ondragstart="dragStart(event,\'task\',\''+esc(t.uuid)+'\')">'
    +cardHtml(t,cyc.has(t.uuid),true)+'</div>';
}
function colName(st){
  return ({future:lb('col_future','Future'), planned:lb('col_planned','Planned'),
           doing:lb('col_doing','Doing'), review:lb('col_review','Review'),
           done:lb('col_done','Done')})[st] || st;
}
function renderBoard(cyc){
  if(SPACE){ renderSpace(cyc); return; }
  const el=document.getElementById('board');
  const lines=S.lines||[];
  const loose=S.tasks.filter(t=>inSpace(t,LOOSE) && topOf(t));
  const cols=[], wide=[];
  {
    wide.push(loose.length?1.5:1);
    cols.push('<div class="col s-loose'+(loose.length?'':' none')+'" ondragover="dragOver(event,this)" ondragleave="dragLeave(this)"'
      +' ondrop="dropOnCol(event,\'loose\')"><div class="colhead"><span class="dot st-loose"></span>'
      +'<span style="cursor:pointer" onclick="openSpace(\''+LOOSE+'\')" title="'
      +esc(lb('open_line_tip',''))+'">'+esc(lb('col_loose','Loose tasks'))+' ›</span>'
      +'<span class="n">'+loose.length+'</span></div>'
      +loose.map(looseRow).join('')+'</div>');
  }
  (S.line_states||[]).forEach(st=>{
    const here=lines.filter(l=>l.state===st);
    wide.push(here.length?1.5:1);
    cols.push('<div class="col s-'+esc(st)+(here.length?'':' none')+'" ondragover="dragOver(event,this)" ondragleave="dragLeave(this)"'
      +' ondrop="dropOnCol(event,\''+esc(st)+'\')"><div class="colhead"><span class="dot st-'+esc(st)+'"></span>'
      +esc(colName(st))+'<span class="n">'+here.length+'</span></div>'
      +(st==='planned'?'<button class="addbtn" onclick="addInline(this,\'line\')">+ '
        +esc(lb('add_line','Line'))+'</button>':'')
      +here.map(l=>lineCard(l,cyc)).join('')+'</div>');
  });
  el.innerHTML='<div class="cols" style="--cols:'+wide.map(w=>'minmax(0,'+w+'fr)').join(' ')+'">'
    +cols.join('')+'</div>';
}

function renderTree(cyc,comps){
  const TS=scoped();
  const inner=document.getElementById('treeinner');
  if(!TS.length){ inner.style.width='auto'; inner.style.height='auto';
    inner.innerHTML='<div class="empty">'+esc(lb('board_empty','No tasks in this project.'))+'</div>'; return; }
  const live={}; TS.forEach(t=>live[t.uuid]=t);
  const inComp={}; comps.forEach((c,i)=>c.forEach(u=>inComp[u]=i));

  const par={};
  function find(x){ while(par[x]!==x){ par[x]=par[par[x]]; x=par[x]; } return x; }
  TS.forEach(t=>{ if(t.uuid) par[t.uuid]=t.uuid; });
  Object.keys(S.missing).forEach(d=>{ par[d]=d; });
  TS.forEach(t=>(t.deps||[]).forEach(d=>{
    if(par[d]!==undefined && par[t.uuid]!==undefined){
      const a=find(t.uuid), b=find(d); if(a!==b) par[a]=b;
    }}));
  const groups={};
  Object.keys(par).forEach(id=>{ const r=find(id); (groups[r]=groups[r]||[]).push(id); });
  const bands=[], loose=[];
  Object.values(groups).forEach(g=>{ (g.length>1?bands:loose).push(g.length>1?g:g[0]); });
  bands.sort((a,b)=>b.length-a.length);

  const level={};
  function lvl(u,seen){
    if(level[u]!=null) return level[u];
    if(seen.has(u)) return 0;
    seen.add(u);
    const t=live[u];
    const ds=(t&&t.deps||[]).filter(d=>live[d]||S.missing[d]);
    if(!ds.length){ level[u]=0; return 0; }
    const m=Math.max(...ds.map(d=>live[d]?lvl(d,seen):0));
    level[u]=m+1; return m+1;
  }
  TS.forEach(t=>lvl(t.uuid,new Set()));

  const nodeW=200, nodeMidY=40, colW=330, rowH=104, padX=14, padY=14, bandGap=30;
  const pos={}; let y=padY, maxX=padX+nodeW;
  bands.forEach(g=>{
    const cols={};
    g.forEach(id=>{ const L=live[id]?(level[id]||0):0; (cols[L]=cols[L]||[]).push(id); });
    const bandH=Math.max(...Object.values(cols).map(c=>c.length))*rowH;
    Object.keys(cols).forEach(L=>{
      const off=(bandH-cols[L].length*rowH)/2;
      cols[L].forEach((id,i)=>{
        pos[id]={x:padX+Number(L)*colW, y:Math.round(y+off+i*rowH)};
        maxX=Math.max(maxX, padX+Number(L)*colW+nodeW);
      });
    });
    y+=bandH+bandGap;
  });
  loose.forEach(id=>{
    if(!live[id] && !S.missing[id]) return;
    pos[id]={x:padX, y:y}; y+=rowH;
  });
  const W=Math.max(maxX+padX, 560), H=Math.max(y+padY, 120);

  let conns='';
  TS.forEach(t=>{
    (t.deps||[]).forEach(d=>{
      if(!pos[d]||!pos[t.uuid]) return;
      const x1=pos[d].x+nodeW, y1=pos[d].y+nodeMidY;
      const x2=pos[t.uuid].x-3, y2=pos[t.uuid].y+nodeMidY;
      const mx=(x1+x2)/2;
      const sameComp=(inComp[d]!==undefined && inComp[d]===inComp[t.uuid]);
      const cls=sameComp?'cyc':(S.missing[d]?'miss':'');
      const col=(sameComp||S.missing[d])?'#ef4444':'#5fa79c';
      const arr=(sameComp||S.missing[d])?'arr_r':'arr_b';
      conns+='<path class="conn '+cls+'" stroke="'+col+'" marker-end="url(#'+arr
        +')" d="M'+x1+','+y1+' C'+mx+','+y1+' '+mx+','+y2+' '+x2+','+y2+'"/>';
    });
  });
  let nodes='';
  TS.forEach(t=>{ const p=pos[t.uuid]; if(!p) return;
    nodes+='<div style="left:'+p.x+'px;top:'+p.y+'px;position:absolute;width:'
      +nodeW+'px">'+cardHtml(t,cyc.has(t.uuid),true)+'</div>'; });
  Object.keys(S.missing).forEach(d=>{ const p=pos[d]; if(!p) return;
    nodes+='<div style="left:'+p.x+'px;top:'+p.y+'px;position:absolute;width:'
      +nodeW+'px">'+stubHtml(d)+'</div>'; });
  inner.style.width=W+'px'; inner.style.height=H+'px';
  inner.innerHTML='<svg width="'+W+'" height="'+H
    +'" style="position:absolute;left:0;top:0;pointer-events:none">'
    +'<defs>'
    +'<marker id="arr_b" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7"'
    +' markerHeight="7" orient="auto-start-reverse">'
    +'<path d="M0,0 L10,5 L0,10 z" fill="#5fa79c"/></marker>'
    +'<marker id="arr_r" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7"'
    +' markerHeight="7" orient="auto-start-reverse">'
    +'<path d="M0,0 L10,5 L0,10 z" fill="#ef4444"/></marker>'
    +'</defs>'
    +conns+'</svg>'+nodes;
}

function renderTimeline(){
  const el=document.getElementById('timeline');
  let evs=S.events||[];
  if(SPACE){ const mine=new Set(scoped().map(t=>t.uuid)); mine.add(SPACE);
    evs=evs.filter(e=>mine.has(e.task)); }
  if(!evs.length){ el.innerHTML='<div class="empty">'
    +esc(lb('timeline_empty','Nothing has happened in this project yet.'))+'</div>'; return; }
  const ICO={task_created:'➕',task_updated:'✏️',task_deleted:'🗑',
             line_created:'🗂',line_updated:'↔',line_deleted:'🗑'};
  let html='', day='';
  evs.forEach(e=>{
    const d=String(e.ts||'').slice(0,10);
    if(d!==day){ day=d; html+='<div class="day">'+esc(d)+'</div>'; }
    const who=e.editor?esc(e.editor):esc(lb('me','me'));
    const verb=lb('ev_'+String(e.action||''),String(e.action||''));
    const detail=e.detail?' <i>('+esc(e.detail)+')</i>':'';
    html+='<div class="ev"><span class="tm">'+esc(String(e.ts||'').slice(11,16))
      +'</span><span>'+(ICO[e.action]||'·')+'</span>'
      +'<span class="txt"><b>«'+esc(e.title||'')+'»</b> — '+esc(verb)+detail
      +' · '+who+'</span>'
      +(e.host?'<span class="hostchip" title="'+esc(lb('host_tip',''))+'">🖥 '
        +esc(e.host)+'</span>':'')
      +'</div>';
  });
  el.innerHTML=html;
}
</script>
</body></html>"""


class ProjectsBoardWidget(QWidget):

    edits = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.view = QWebEngineView()
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        try:
            from PyQt6.QtGui import QColor as _QColor
            self.view.page().setBackgroundColor(_QColor("#0b1214"))
        except Exception:
            pass
        self.view.setStyleSheet("background:#0b1214;")
        self.view.setHtml(_HTML)
        layout.addWidget(self.view)
        self._ready = False
        self._pending_state = None
        self._labels_json = None
        self._pending_view = None
        self.view.loadFinished.connect(self._on_loaded)
        self._drain = QTimer(self)
        self._drain.setInterval(600)
        self._drain.timeout.connect(self._poll_edits)
        self._drain.start()
        self._polling = False

    def _on_loaded(self, ok):
        self._ready = True
        if self._labels_json is not None:
            self.view.page().runJavaScript(
                "setLabels(" + json.dumps(self._labels_json) + ");")
        if self._pending_view is not None:
            self.show_view(self._pending_view)
            self._pending_view = None
        if self._pending_state is not None:
            self.set_state(self._pending_state)
            self._pending_state = None

    def set_labels(self, labels):
        try:
            self._labels_json = json.dumps(labels, ensure_ascii=False)
        except Exception:
            return
        if self._ready:
            self.view.page().runJavaScript(
                "setLabels(" + json.dumps(self._labels_json) + ");")

    def set_state(self, payload):
        if not self._ready:
            self._pending_state = payload
            return
        try:
            js = json.dumps(json.dumps(payload, ensure_ascii=False, default=str))
        except Exception:
            return
        self.view.page().runJavaScript("setState(" + js + ");")

    def show_view(self, name):
        if not self._ready:
            self._pending_view = name
            return
        self.view.page().runJavaScript(
            "showView(" + json.dumps(str(name)) + ");")

    def _poll_edits(self):
        if not self._ready or self._polling or not self.isVisible():
            return
        self._polling = True
        self.view.page().runJavaScript("drainEdits();", self._on_edits)

    def _on_edits(self, raw):
        self._polling = False
        if not raw or raw == "[]":
            return
        try:
            batch = json.loads(raw)
        except Exception:
            return
        if isinstance(batch, list) and batch:
            self.edits.emit(batch)

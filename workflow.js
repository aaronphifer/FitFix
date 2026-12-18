// Copyright (C) 2026 Aaron Phifer
// SPDX-License-Identifier: AGPL-3.0-only
/* FitFix panel: part picker, hole list, hardware fit, fit-test coupons, review and send.
   Talks to the plugin only through window.orca.postMessage / onMessage. */
(function(){'use strict';
const $=id=>document.getElementById(id);
const fmt=(x,n=2)=>Number(x).toFixed(n);
const KIND_LABEL={magnet:'Magnet',insert:'Heat-set insert',nut:'Nut',screw:'Screw',custom:'Custom size'};
const FIT_KINDS=['magnet','insert','nut','screw'];
const DEFAULT_CLEARANCE={magnet:{diameter:.2,depth:.2},insert:{diameter:0,depth:0},nut:{diameter:.2,depth:.2},screw:{diameter:.4,depth:0}};
const LABELS={objects:'Reading the parts on the plate…',scan:'Finding holes…',preview:'Checking the corrected mesh…',
 export:'Saving the corrected copy…',send:'Sending to OrcaSlicer…',clearance:'Saving clearance…',offset:'Saving printer offset…',
 profile_save:'Saving fit profile…',profile_load:'Loading fit profile…',coupon_generate:'Making the fit test…',
 coupon_apply:'Saving your fit…',coupon_send:'Sending the fit test…'};
const SKIP_REASON_LABEL={bevel:'Beveled, countersunk or tapered edge. Choose a straight-sided hole instead.',
 partial:'Slot or partial circle. Choose a complete round hole instead.',
 rim:'The opening does not meet a flat face cleanly. Its edge was left unchanged.',
 uneven:'Tapered or unevenly round wall. FitFix changes straight, evenly round holes.',
 mesh:'Damaged mesh beside the hole (a gap, sliver or flipped triangle). Repair the part and scan again.'};

const S={objects:[],objectId:'',parts:{},data:null,chosen:-1,editor:null,plan:new Map(),excluded:new Set(),
 presets:[],clearance:{},offset:0,setup:null,profiles:[],activeProfile:null,coupons:[],activeCoupon:null,newCoupon:false,
 sendAvailable:false,valid:false,modelPath:'',sendAfterExport:false,busy:false,inflight:null,queue:[],
 planVersion:0,inflightVersion:-1,previewTimer:0,shownCompare:false,changedHoles:[],sideCount:0,sideStep:0,contextEdited:false,
 proIntroShown:false};

if(!window.orca){$('status').textContent='Open this panel through the FitFix plugin in OrcaSlicer.';return;}

/* ---------- messaging: one request at a time, newest request of a kind wins ---------- */
function status(text,error=false){if(error)hideProIntroduction();const el=$('status');el.textContent=text;el.className=error?'error':'';}
function request(command,make){
 if(S.busy){S.queue=S.queue.filter(q=>q.command!==command);S.queue.push({command,make});return;}
 const msg=make();if(!msg)return;
 S.busy=true;S.inflight=command;if(command==='preview')S.inflightVersion=S.planVersion;
 status(LABELS[command]||'Working…');syncButtons();window.orca.postMessage(msg);
}
function send(msg){request(msg.command,()=>msg);}
function flush(){if(S.busy||!S.queue.length)return;const next=S.queue.shift();request(next.command,next.make);}

/* ---------- 3D viewer ---------- */
const viewer=new FitFixViewer($('modelView'),i=>{if(S.data)choose(i);},text=>{$('viewerError').hidden=false;$('viewerError').textContent=text;$('modelView').hidden=true;});
viewer.onLabels=list=>{
 const box=$('badges');box.replaceChildren();if(!S.data||list.length>80)return;
 for(const item of list){if(!item.visible)continue;const b=document.createElement('div');
  b.className='badge'+(item.index===S.chosen?' selected':S.plan.has(item.index)?' planned':'');
  b.style.left=item.x+'px';b.style.top=item.y+'px';b.textContent=String(item.index+1);b.title='Hole '+(item.index+1);
  b.onpointerdown=e=>e.stopPropagation();b.onclick=()=>choose(item.index);box.appendChild(b);}
};
function viewMode(mode){viewer.setMode(mode);
 for(const [id,m] of [['viewOriginal','original'],['viewCorrected','corrected'],['viewCompare','compare']])$(id).setAttribute('aria-pressed',String(viewer.mode===m));
 const labels=$('viewLabels');labels.replaceChildren();
 for(const text of viewer.mode==='compare'?['Original','Corrected']:[viewer.mode==='corrected'?'Corrected':'Original']){const el=document.createElement('span');el.textContent=text;if(text==='Corrected')el.className='after';labels.appendChild(el);}
}
function applySide(info){if(!info)return;S.sideCount=info.count;$('focusChanged').setAttribute('aria-pressed','true');$('nextSide').disabled=info.count<2;}
function showChanged(){if(S.changedHoles.length<2||!viewer.proposed)return;S.sideStep=0;viewMode('compare');applySide(viewer.showChanged(S.changedHoles,true));}

/* ---------- helpers ---------- */
const feature=i=>S.data&&S.data.features[i>=0?i:S.chosen]||null;
function holeText(f){return `Ø ${fmt(f.diameter)} mm${f.faceted&&f.sides?` · ${f.sides}-sided`:''} · ${f.pocket?`pocket ${fmt(f.depth,1)} mm deep`:'through'}`;}
function sizeText(d,h){return `Ø ${fmt(d)}${h!=null?` × ${fmt(h)}`:''} mm`;}
function presetById(id){return S.presets.find(p=>p.id===id)||null;}
function clearanceFor(kind){return S.clearance[kind]||DEFAULT_CLEARANCE[kind]||{diameter:0,depth:0};}
function savedFor(kind){return !!S.clearance[kind];}
function context(){return {printer:$('fitPrinter').value.trim(),material:$('fitMaterial').value.trim(),nozzle:Number($('fitNozzle').value)||.4};}
function contextShort(){const c=context();const cut=t=>t.length>16?t.slice(0,15)+'…':t;return c.printer||c.material?[cut(c.printer),cut(c.material),fmt(c.nozzle,1)].filter(Boolean).join(' · '):'Fit settings';}
function sameOpening(a,b){return a.pocket===b.pocket&&!!a.faceted===!!b.faceted&&(!a.faceted||a.sides===b.sides)&&Math.abs(a.diameter-b.diameter)<=.05&&(!a.pocket||Math.abs(a.depth-b.depth)<=.05);}
function matches(){const f=feature();if(!f)return [];return S.data.features.map((g,i)=>i).filter(i=>i!==S.chosen&&sameOpening(S.data.features[i],f));}
function nuttable(f){return !!f&&f.faceted&&f.sides===6;}
function screwFit(c){return c<.3?'close fit':c<=.5?'normal fit':'loose fit';}
function aboutMm(v){return v==null?'Not measured':`about ${fmt(v)} mm`;}
function rangeMm(values){const n=values.filter(v=>v!=null);if(!n.length)return 'Not measured';const lo=Math.min(...n),hi=Math.max(...n);return Math.abs(hi-lo)<.015?aboutMm(lo):`${fmt(lo)}–${fmt(hi)} mm`;}

/* Suggest hardware from the hole: 6-sided -> nut, pocket -> magnet, through -> screw; nearest size. */
function suggest(f){
 const kind=nuttable(f)?'nut':f.pocket?'magnet':'screw';
 const best=nearestPreset(kind,f);
 // Only suggest hardware that is about this hole's size. A preset far from it
 // (an M6 screw for a 16.7 mm opening) would silently shrink or blow out the hole.
 if(!best||Math.abs(presetSize(best)-f.diameter)>Math.max(.8,f.diameter*.15))
  return {kind:'custom',presetId:'',d:f.diameter,h:f.pocket?f.depth:null};
 return {kind,presetId:best.id,d:f.diameter,h:f.pocket?f.depth:null};
}
function presetSize(p){return p.diameter+clearanceFor(p.kind).diameter+(S.offset||0);}
function nearestPreset(kind,f){
 const list=S.presets.filter(p=>p.kind===kind);if(!list.length)return null;
 return list.reduce((a,b)=>Math.abs(presetSize(b)-f.diameter)<Math.abs(presetSize(a)-f.diameter)?b:a);
}
function targetFor(editor,f){
 if(!editor||!f)return null;
 if(editor.kind==='custom'){const d=Number(editor.d),h=f.pocket?Number(editor.h):null;
  if(!Number.isFinite(d)||d<=0||(f.pocket&&(!Number.isFinite(h)||h<=0)))return null;return {diameter:d,depth:h};}
 const p=presetById(editor.presetId);if(!p)return null;const c=clearanceFor(p.kind);
 const t=FitFixGeometry.presetTarget(p,c.diameter,c.depth,S.offset||0);if(!t)return null;
 // Screws set only the diameter: a pocket keeps its depth.
 return {diameter:t.diameter,depth:f.pocket?(p.keep_depth?f.depth:t.depth):null};
}
function unchanged(f,t){return Math.abs(t.diameter-f.diameter)<1e-4&&(!f.pocket||Math.abs(t.depth-f.depth)<1e-4);}
function limitNote(f,d,h){
 const limit=FitFixGeometry.openingLimit(f),bits=[];
 if(limit.diameter!=null&&d>limit.diameter+1e-6)bits.push(`Ø ${fmt(d)} mm is wider than the material beside this hole allows (about Ø ${fmt(Math.max(limit.diameter,0))} mm keeps a 0.25 mm wall).`);
 if(f.pocket&&h!=null){if(h<.25)bits.push('A pocket must be at least 0.25 mm deep.');
  else if(limit.depth!=null&&h>limit.depth+1e-6)bits.push(`${fmt(h)} mm is deeper than the material under the floor allows (about ${fmt(Math.max(limit.depth,0))} mm keeps a 0.25 mm floor).`);}
 return bits.join(' ');
}

/* ---------- empty stage ---------- */
function showEmptyPlate(){$('emptyStage').classList.remove('message');$('emptyStage').hidden=false;$('emptyGuide').hidden=false;$('emptyMessage').hidden=true;}
function setEmptyMessage(text){$('emptyStage').classList.add('message');$('emptyStage').hidden=false;$('emptyGuide').hidden=true;$('emptyMessage').hidden=false;$('emptyMessage').textContent=text;}
function hideEmptyStage(){$('emptyStage').hidden=true;}

/* ---------- part picker ---------- */
function partLabel(o){if(o.reason)return `${o.name} — ${o.reason}`;const p=S.parts[o.id]||{};
 if(p.sent)return `${o.name} · ✓ sent`;if(p.holes!=null)return `${o.name} · ${p.holes} ${p.holes===1?'hole':'holes'}`;return o.name;}
function renderParts(){const sel=$('object');sel.replaceChildren();
 for(const o of S.objects){const op=new Option(partLabel(o),String(o.id));op.disabled=!!o.reason;sel.appendChild(op);}
 if(!S.objects.length)sel.appendChild(new Option('No parts on the plate',''));sel.value=S.objectId;}
function confirmDiscard(){if(!S.plan.size||(S.parts[S.objectId]||{}).sentVersion===S.planVersion)return true;
 try{return window.confirm('Discard the changes you have not sent yet?');}catch(e){return true;}}
function resetPart(){S.data=null;S.chosen=-1;S.editor=null;S.plan.clear();S.excluded.clear();S.valid=false;S.modelPath='';S.shownCompare=false;
 S.changedHoles=[];S.sideCount=0;S.planVersion++;clearTimeout(S.previewTimer);S.queue=S.queue.filter(q=>q.command!=='preview');
 clearScanResult();hideProIntroduction();viewer.invalidate();viewMode('original');renderAll();}
function scanPart(){if(!S.objectId)return;resetPart();setEmptyMessage('Finding holes…');send({command:'scan',object_id:S.objectId});}

/* ---------- hole selection and editing ---------- */
function choose(i){
 const f=feature(i);if(!f)return;if(S.chosen!==i)S.excluded.clear();S.chosen=i;
 const entry=S.plan.get(i);S.editor=entry?{...entry.editor}:suggest(f);
 viewer.select(i);renderAll();
}
function setKind(kind){
 const f=feature();if(!f||!S.editor)return;if(kind==='nut'&&!nuttable(f))return;
 if(kind==='custom'){const t=targetFor(S.editor,f)||{diameter:f.diameter};
  /* Start from the hole's own depth. A suggested preset's pocket depth (a magnet's 2.2 mm) must never carry over silently. */
  S.editor={kind,presetId:'',d:t.diameter,h:f.pocket?f.depth:null};}
 else{const near=nearestPreset(kind,f);S.editor={kind,presetId:near?near.id:'',d:f.diameter,h:f.pocket?f.depth:null};}
 S.newCoupon=false;S.activeCoupon=null;commit();
}
/* Adding to the copy: the chosen hole plus the matching holes still ticked. */
function commit(){
 const f=feature();const t=targetFor(S.editor,f);if(!f||!t){renderAll();return;}
 if(unchanged(f,t)){S.plan.delete(S.chosen);for(const i of matches())if(S.plan.has(i))S.plan.delete(i);planChanged();return;}
 const group=[S.chosen,...matches().filter(i=>!S.excluded.has(i))];
 for(const i of group)S.plan.set(i,{editor:{...S.editor},diameter:t.diameter,depth:feature(i).pocket?t.depth:null});
 planChanged();
}
/* Clearance or printer offset changed: recompute every planned preset size. */
function recomputePlan(){let changed=false;
 for(const [i,e] of S.plan){if(e.editor.kind==='custom')continue;const t=targetFor(e.editor,feature(i));if(!t)continue;
  if(Math.abs(t.diameter-e.diameter)>1e-9||(e.depth!=null&&Math.abs(t.depth-e.depth)>1e-9)){e.diameter=t.diameter;e.depth=t.depth;changed=true;}}
 if(changed)planChanged();else renderAll();}
function planChanged(){
 S.planVersion++;S.valid=false;S.modelPath='';$('exported').hidden=true;
 clearTimeout(S.previewTimer);
 if(S.plan.size)S.previewTimer=setTimeout(()=>request('preview',makePreview),350);
 else{S.queue=S.queue.filter(q=>q.command!=='preview');viewer.invalidate();viewMode('original');$('result').hidden=true;}
 renderAll();
}
function makePreview(){
 if(!S.data||!S.plan.size)return null;S.inflightVersion=S.planVersion;
 const edits=[...S.plan].map(([i,e])=>({feature:i,diameter:e.diameter,depth:feature(i).pocket?e.depth:null}));
 return {command:'preview',edits};
}

/* ---------- rendering ---------- */
function renderAll(){renderParts();renderHoles();renderHardware();renderSize();renderPlan();renderCoupon();syncButtons();viewer.draw();}
function renderHoles(){
 const card=$('holesCard'),list=$('holeList');list.replaceChildren();card.hidden=!S.data;if(!S.data)return;
 S.data.features.forEach((f,i)=>{const b=document.createElement('button');b.className='hole'+(S.plan.has(i)?' planned':'');b.setAttribute('role','option');
  b.setAttribute('aria-selected',String(i===S.chosen));
  const num=document.createElement('span');num.className='num';num.textContent=String(i+1);
  const what=document.createElement('span');what.className='what';what.textContent=holeText(f);b.append(num,what);
  const e=S.plan.get(i);if(e){const p=document.createElement('span');p.className='plan';p.textContent='→ Ø '+fmt(e.diameter);b.appendChild(p);}
  b.onclick=()=>choose(i);list.appendChild(b);});
 const f=feature();let info='';
 if(f){const bits=[];if(f.pocket&&f.floor_remaining!=null)bits.push(`${fmt(f.floor_remaining)} mm under the floor`);if(f.wall_clearance!=null)bits.push(`${fmt(f.wall_clearance)} mm to the nearest wall`);
  info=`Hole ${S.chosen+1}: ${f.pocket?'pocket':'through hole'} along local ${f.axis}${bits.length?' · '+bits.join(' · '):''}.`;
  if(f.faceted)info+=` ${f.sides}-sided: a round part fits Ø ${fmt(f.diameter)} mm across the flats (corners Ø ${fmt(f.corner_diameter)} mm).`;}
 $('featureInfo').textContent=info;
}
function renderHardware(){
 const f=feature(),card=$('hardwareCard');card.hidden=!f||!S.editor;if(card.hidden)return;
 $('hardwareTitle').textContent=`What goes in hole ${S.chosen+1}?`;
 for(const b of document.querySelectorAll('.kinds button')){const k=b.dataset.kind,on=S.editor.kind===k;b.setAttribute('aria-checked',String(on));b.setAttribute('aria-pressed',String(on));
  b.disabled=S.busy&&S.inflight==='scan'||(k==='nut'&&!nuttable(f));b.title=k==='nut'&&!nuttable(f)?'Nuts need a 6-sided pocket':'';}
 const custom=S.editor.kind==='custom';$('presetRow').hidden=custom;$('customRow').hidden=!custom;$('customHWrap').hidden=!f.pocket;
 if(!custom){const sel=$('preset');sel.replaceChildren();for(const p of S.presets.filter(p=>p.kind===S.editor.kind))sel.appendChild(new Option(p.label,p.id));sel.value=S.editor.presetId;}
 else{if(document.activeElement!==$('customD'))$('customD').value=fmt(S.editor.d,3);if(f.pocket&&document.activeElement!==$('customH'))$('customH').value=fmt(S.editor.h??f.depth,3);}
 const p=presetById(S.editor.presetId);
 $('kindNote').textContent=custom?'Exact mesh size. Clearance and printer offset are not added.':p?p.note:'';
}
function renderSize(){
 const f=feature(),card=$('sizeCard');card.hidden=!f||!S.editor;if(card.hidden)return;
 const t=targetFor(S.editor,f),inPlan=S.plan.has(S.chosen),custom=S.editor.kind==='custom';
 $('bigSize').textContent=t?sizeText(t.diameter,f.pocket?t.depth:null):'Ø —';$('bigSize').className='bignum'+(inPlan?'':' pending');
 let from='';if(t){from=`${fmt(f.diameter)} → ${fmt(t.diameter)} mm`;if(f.pocket)from+=` · ${fmt(f.depth)} → ${fmt(t.depth)} mm deep`;
  const p=presetById(S.editor.presetId);if(!custom&&p){const c=clearanceFor(p.kind);from+=` · ${p.label} + ${fmt(c.diameter)} mm clearance${p.kind==='screw'?` (${screwFit(c.diameter)})`:''}`;if(S.offset)from+=` + ${fmt(S.offset)} mm printer offset`;}
  if(unchanged(f,t))from='Same as the current size.';}
 $('sizeFrom').textContent=from;
 const kind=S.editor.kind;$('clearanceRow').hidden=custom;
 if(!custom&&document.activeElement!==$('clearanceD'))$('clearanceD').value=fmt(clearanceFor(kind).diameter);
 $('fitBadge').textContent=custom?contextShort():`${contextShort()} — ${savedFor(kind)?'saved fit':'default clearance'}`;
 const note=t?limitNote(f,t.diameter,f.pocket?t.depth:null):'';$('fitNotice').hidden=!note;$('fitNotice').textContent=note;
 const m=matches();$('matchBox').hidden=!m.length;
 if(m.length){const included=m.filter(i=>!S.excluded.has(i)).length;$('match').checked=included>0;
  $('matchLabel').textContent=`Also resize ${m.length===1?'the matching hole':`${included} of ${m.length} matching holes`} (same size)`;
  const box=$('matchChoices');box.replaceChildren();box.hidden=m.length<2;
  if(m.length>1)for(const i of m){const l=document.createElement('label');l.className='check';const c=document.createElement('input');c.type='checkbox';c.checked=!S.excluded.has(i);
   c.onchange=()=>{if(c.checked)S.excluded.delete(i);else{S.excluded.add(i);S.plan.delete(i);}if(S.plan.has(S.chosen))commit();else planChanged();};
   l.append(c,document.createTextNode(' Hole '+(i+1)));box.appendChild(l);}}
 $('useSize').hidden=inPlan||!t||unchanged(f,t);$('useSize').textContent=m.length&&!S.excluded.size?`Use this size for ${m.length+1} holes`:'Use this size';
}
function renderPlan(){
 const list=$('planList');list.replaceChildren();$('planCard').hidden=!S.plan.size;
 for(const [i,e] of [...S.plan].sort((a,b)=>a[0]-b[0])){const li=document.createElement('li');const span=document.createElement('span');
  const p=presetById(e.editor.presetId);span.textContent=`Hole ${i+1} → ${sizeText(e.diameter,e.depth)}${e.editor.kind!=='custom'&&p?` · ${p.label}`:''}`;
  const rm=document.createElement('button');rm.textContent='Remove';rm.setAttribute('aria-label',`Remove hole ${i+1} from this copy`);
  rm.onclick=()=>{S.plan.delete(i);if(i!==S.chosen)S.excluded.add(i);planChanged();};li.append(span,rm);list.appendChild(li);}
 $('actions').hidden=$('sendHint').hidden=!S.data||!S.data.features.length;
}

/* ---------- fit-test coupons ---------- */
function couponFor(p){
 if(!p)return null;const c=context(),same=(a,b)=>String(a||'').toLowerCase()===String(b||'').toLowerCase();
 for(let k=S.coupons.length-1;k>=0;k--){const x=S.coupons[k];
  if(x.kind===p.kind&&Math.abs(x.hardware_diameter-p.diameter)<1e-6&&Math.abs(x.hardware_depth-p.depth)<1e-6&&same(x.context&&x.context.printer,c.printer)&&same(x.context&&x.context.material,c.material))return x;}
 return null;
}
function renderCoupon(){
 if($('sizeCard').hidden)return;const custom=!S.editor||S.editor.kind==='custom';const p=custom?null:presetById(S.editor.presetId);
 const coupon=S.newCoupon?null:(S.activeCoupon&&p&&S.activeCoupon.kind===p.kind&&Math.abs(S.activeCoupon.hardware_diameter-p.diameter)<1e-6?S.activeCoupon:couponFor(p));
 $('couponIdle').hidden=!!coupon;$('couponReady').hidden=!coupon;
 $('testFitSummary').textContent=coupon?'Printed your fit test? Pick the pocket that fit best':'Not sure about the clearance? Print a fit test';
 if(!coupon){
  if(!p){$('couponPlan').textContent='Pick a magnet, insert or nut size to print a fit test.';$('makeCoupon').disabled=true;return;}
  const step=Number($('couponStep').value),c=clearanceFor(p.kind),base=p.diameter+(S.offset||0);
  const lo=base+c.diameter-2*step,hi=base+c.diameter+2*step;
  $('couponPlan').textContent=`Prints five ${p.kind==='nut'?'hex ':''}${p.kind==='screw'?'test holes':'pockets'} for the ${p.label}, from Ø ${fmt(lo)} to Ø ${fmt(hi)} mm${p.kind==='nut'?' across the flats':''}, centred on your current clearance (${fmt(c.diameter)} mm). Each is marked with one to five raised bars.${p.kind==='screw'?' Pick the tightest hole the screw passes through by hand.':''}`;
  $('makeCoupon').disabled=S.busy;return;}
 S.activeCoupon=coupon;
 $('sendCoupon').hidden=!S.sendAvailable;$('couponStep1').textContent=S.sendAvailable?'Send the test to a plate and print it.':'Import the test file (copy its path) and print it.';
 $('couponInfo').textContent=`Fit test for the ${p?p.label:'hardware'} · ${coupon.context.printer} · ${coupon.context.material}. Clearance is what gets saved; the pocket depth stays fixed.`;
 const box=$('couponSamples');box.replaceChildren();
 for(const row of coupon.samples){const b=document.createElement('button');
  const num=document.createElement('b');num.textContent=String(row.number);
  b.appendChild(num);b.appendChild(document.createTextNode(`Ø ${fmt(row.diameter)}`));
  b.setAttribute('aria-label',`Pocket ${row.number} (${row.number} raised ${row.number===1?'bar':'bars'}), Ø ${fmt(row.diameter)} mm: this one fit best`);
  b.disabled=S.busy;b.onclick=()=>send({command:'coupon_apply',id:coupon.id,number:row.number});box.appendChild(b);}
}

/* ---------- scan result ---------- */
function renderScanResult(m){
 const box=$('scanResult'),summary=$('scanSummary'),details=$('skipDetails'),list=$('skipList');
 const n=(m.features&&m.features.length)||0;const skipped=m.skipped||[];
 $('holesTitle').textContent=n?`${n} editable ${n===1?'hole':'holes'}`:'No editable holes';
 summary.hidden=!skipped.length;
 summary.textContent=skipped.length?`${skipped.length} ${skipped.length===1?'opening':'openings'} left unchanged`:'';
 details.open=false;
 if(skipped.length){
  details.hidden=false;
  const groups=new Map();
  for(const s of skipped){
   const reason=s.reason||'';
   const label=Object.hasOwn(SKIP_REASON_LABEL,reason)?SKIP_REASON_LABEL[reason]:(s.text||'Unsupported opening');
   groups.set(label,(groups.get(label)||0)+1);
  }
  list.replaceChildren();
  for(const [label,count] of groups){
   const li=document.createElement('li');
   li.textContent=`${count} × ${label}`;
   list.appendChild(li);
  }
 }else{details.hidden=true;list.replaceChildren();}
 box.hidden=false;
}
function clearScanResult(){$('scanResult').hidden=true;$('skipDetails').hidden=true;$('scanSummary').textContent='';$('skipList').replaceChildren();}

/* ---------- pro introduction ---------- */
function showProIntroduction(){if(S.proIntroShown)return;S.proIntroShown=true;$('proIntroduction').hidden=false;}
function hideProIntroduction(){$('proIntroduction').hidden=true;}

/* ---------- fit settings ---------- */
function renderClearanceTable(){const body=$('clearanceTable');body.replaceChildren();
 for(const kind of FIT_KINDS){const tr=document.createElement('tr');const name=document.createElement('td');name.textContent=KIND_LABEL[kind]+'s';tr.appendChild(name);
  for(const key of ['diameter','depth']){const td=document.createElement('td');const input=document.createElement('input');input.type='number';input.step='0.05';input.value=fmt(clearanceFor(kind)[key]);
   input.setAttribute('aria-label',`${KIND_LABEL[kind]} ${key} clearance (mm)`);
   input.onchange=()=>{const c={...clearanceFor(kind),[key]:Number(input.value)};saveClearance(kind,c.diameter,c.depth);};td.appendChild(input);tr.appendChild(td);}
  body.appendChild(tr);}}
function saveClearance(kind,diameter,depth){
 if(![diameter,depth].every(v=>Number.isFinite(v)&&v>=-2&&v<=5)){status('Clearance must be between -2 and 5 mm.',true);return;}
 S.clearance[kind]={diameter,depth};recomputePlan();send({command:'clearance',kind,diameter,depth});
}
function renderProfiles(){const sel=$('fitProfile');const keep=sel.value;sel.replaceChildren(new Option('Current settings',''));
 for(const p of S.profiles)sel.appendChild(new Option(`${p.printer} · ${p.material} · ${fmt(p.nozzle,1)} mm`,p.id));
 sel.value=S.profiles.some(p=>p.id===keep)?keep:(S.activeProfile||'');}
function fillContext(c,force){if(!c)return;if(S.contextEdited&&!force)return;
 if(c.printer!=null)$('fitPrinter').value=c.printer;if(c.material!=null)$('fitMaterial').value=c.material;if(c.nozzle!=null)$('fitNozzle').value=fmt(c.nozzle,2);}
function useProfile(p){if(!p)return;S.clearance={};for(const k of FIT_KINDS)if(p.clearance&&p.clearance[k])S.clearance[k]={...p.clearance[k]};
 S.offset=Number(p.offset)||0;$('fitOffset').value=fmt(S.offset);renderClearanceTable();recomputePlan();}
function syncFitState(m){
 if(Array.isArray(m.profiles))S.profiles=m.profiles;if('active_profile' in m)S.activeProfile=m.active_profile;if(Array.isArray(m.coupons))S.coupons=m.coupons;
 renderProfiles();
}
/* Match the printer/filament selected in Orca to a saved profile, so its clearances apply. */
function autoProfile(){const c=context(),key=p=>[p.printer.toLowerCase(),p.material.toLowerCase(),Number(p.nozzle)].join('|');
 const want=[c.printer.toLowerCase(),c.material.toLowerCase(),Number(c.nozzle)].join('|');const hit=S.profiles.find(p=>key(p)===want);
 if(hit&&hit.id!==S.activeProfile){useProfile(hit);send({command:'profile_load',id:hit.id});}}

/* ---------- buttons ---------- */
function syncButtons(){
 const scanning=S.busy&&['scan','objects','export','send'].includes(S.inflight);
 // A new part or a changed plan has no current clearance report or saved copy.
 $('result').hidden=!S.valid;
 $('viewCorrected').disabled=$('viewCompare').disabled=!S.valid;
 if(!S.modelPath){$('exported').hidden=true;$('paths').textContent='';}
 $('emptyReload').disabled=scanning;
 $('refresh').disabled=scanning;$('object').disabled=scanning;
 const ready=S.valid&&S.plan.size>0&&!S.busy;
 $('sendModel').disabled=!ready||!S.sendAvailable;$('export').disabled=!ready;
 $('sendModel').hidden=!S.sendAvailable;
 const sent=(S.parts[S.objectId]||{}).sentVersion===S.planVersion;
 $('sendModel').textContent=sent?'Send another copy':'Send to plate';
 $('sendHint').textContent=!S.plan.size?'Pick a hole and a size to make a corrected copy.':sent?'OrcaSlicer puts the copy in the middle of the bed. Press A to arrange the plate, or remove the original, before slicing. The copy is the one named …-FitFix-… in the object list.':S.sendAvailable?'Select the destination plate in OrcaSlicer first. Your original part stays unchanged.':'Save the file, then import it with File → Import.';
 $('focusHole').disabled=S.chosen<0;$('focusChanged').disabled=S.changedHoles.length<2||!viewer.proposed;$('nextSide').disabled=S.sideCount<2;
 for(const b of $('couponSamples').querySelectorAll('button'))b.disabled=S.busy;
 $('sendCoupon').disabled=S.busy;
}

/* ---------- events ---------- */
$('object').onchange=()=>{const next=$('object').value;if(next===S.objectId)return;if(!confirmDiscard()){$('object').value=S.objectId;return;}S.objectId=next;scanPart();};
$('refresh').onclick=()=>{if(!confirmDiscard())return;resetPart();setEmptyMessage('Reading parts…');send({command:'objects'});};
$('emptyReload').onclick=$('refresh').onclick;
$('dismissProIntroduction').onclick=hideProIntroduction;
$('proIntroLink').onclick=hideProIntroduction;
for(const b of document.querySelectorAll('.kinds button'))b.onclick=()=>setKind(b.dataset.kind);
$('preset').onchange=()=>{if(!S.editor)return;S.editor.presetId=$('preset').value;S.newCoupon=false;S.activeCoupon=null;commit();};
$('customD').oninput=()=>{if(!S.editor)return;S.editor.d=Number($('customD').value);commit();};
$('customH').oninput=()=>{if(!S.editor)return;S.editor.h=Number($('customH').value);commit();};
function nudge(delta){const kind=S.editor&&S.editor.kind;if(!kind||kind==='custom')return;const c=clearanceFor(kind);
 const d=Math.round((Number(c.diameter)+delta)*100)/100;saveClearance(kind,d,c.depth);if(!S.plan.has(S.chosen))commit();}
$('clearMinus').onclick=()=>nudge(-.05);$('clearPlus').onclick=()=>nudge(.05);
$('clearanceD').onchange=()=>{const kind=S.editor&&S.editor.kind;if(!kind||kind==='custom')return;saveClearance(kind,Number($('clearanceD').value),clearanceFor(kind).depth);if(!S.plan.has(S.chosen))commit();};
$('match').onchange=()=>{const m=matches();if($('match').checked)for(const i of m)S.excluded.delete(i);else for(const i of m){S.excluded.add(i);S.plan.delete(i);}
 if(S.plan.has(S.chosen))commit();else planChanged();};
$('useSize').onclick=commit;
$('fitBadge').onclick=()=>{$('fitTools').open=true;$('fitTools').scrollIntoView({behavior:'smooth',block:'start'});};
$('sendModel').onclick=()=>{if(!S.valid)return;if(S.modelPath)send({command:'send'});else{S.sendAfterExport=true;send({command:'export'});}};
$('export').onclick=()=>{if(!S.valid)return;S.sendAfterExport=false;send({command:'export'});};
$('copyPath').onclick=()=>copyText(S.modelPath,$('copyPath'),'Model path copied');
$('copyProUrl').onclick=()=>copyText('https://pherrite.com/fitfix/?ref=orca-copy',$('copyProUrl'),'Link copied');
$('fitModel').onclick=()=>viewer.fitModel();
$('focusHole').onclick=()=>{if(S.chosen>=0){viewer.select(S.chosen);viewer.focus();$('focusChanged').setAttribute('aria-pressed','false');}};
$('focusChanged').onclick=showChanged;
$('nextSide').onclick=()=>{if(S.sideCount<2||!viewer.proposed)return;viewMode('compare');applySide(viewer.nextSide(true));};
$('wire').onchange=()=>{viewer.wire=$('wire').checked;viewer.makeLines();viewer.draw();};
$('viewOriginal').onclick=()=>viewMode('original');$('viewCorrected').onclick=()=>viewMode('corrected');$('viewCompare').onclick=()=>viewMode('compare');
$('couponStep').onchange=renderCoupon;
$('makeCoupon').onclick=()=>{
 const p=S.editor&&presetById(S.editor.presetId);if(!p)return;const c=context();
 if(!c.printer||!c.material){$('fitTools').open=true;$('fitTools').scrollIntoView({behavior:'smooth'});status('Enter your printer and filament in Fit settings first, so the result is saved for that setup.',true);return;}
 const clearance={};for(const k of FIT_KINDS)clearance[k]={...clearanceFor(k)};
 send({command:'coupon_generate',...c,offset:S.offset||0,clearance,kind:p.kind,diameter:p.diameter,depth:p.depth,step:Number($('couponStep').value)});};
$('sendCoupon').onclick=()=>{if(S.activeCoupon)send({command:'coupon_send',id:S.activeCoupon.id});};
$('copyCoupon').onclick=()=>{if(S.activeCoupon)copyText(S.activeCoupon.paths['3mf'],$('copyCoupon'),'Path copied');};
$('newCoupon').onclick=()=>{S.newCoupon=true;S.activeCoupon=null;renderCoupon();};
for(const id of ['fitPrinter','fitMaterial','fitNozzle'])$(id).oninput=()=>{S.contextEdited=true;renderSize();renderCoupon();};
$('useOrcaSetup').onclick=()=>{if(!S.setup){status('OrcaSlicer did not report a selected printer and filament.',true);return;}S.contextEdited=false;fillContext(S.setup,true);autoProfile();renderAll();};
$('fitOffset').onchange=()=>{const v=Number($('fitOffset').value);if(!Number.isFinite(v)||Math.abs(v)>2){status('Printer offset must be between -2 and 2 mm.',true);return;}S.offset=v;recomputePlan();send({command:'offset',diameter_offset:v});};
$('saveProfile').onclick=()=>{const clearance={};for(const k of FIT_KINDS)clearance[k]={...clearanceFor(k)};send({command:'profile_save',...context(),offset:S.offset||0,clearance});};
$('loadProfile').onclick=()=>{if($('fitProfile').value)send({command:'profile_load',id:$('fitProfile').value});};
async function copyText(text,button,done){try{if(navigator.clipboard&&navigator.clipboard.writeText)await navigator.clipboard.writeText(text);
 else{const t=document.createElement('textarea');t.value=text;document.body.appendChild(t);t.select();const ok=document.execCommand('copy');t.remove();if(!ok)throw Error('clipboard');}
  button.textContent=done;}catch(e){status('This window blocked the clipboard. Select the text and copy it by hand.',true);}}

/* ---------- replies ---------- */
window.orca.onMessage(function(m){
 const command=m.command;S.busy=false;S.inflight=null;
 try{
  if(m.error){
   if(command==='export')S.sendAfterExport=false;
   if(command==='preview'){if(S.inflightVersion===S.planVersion){S.valid=false;$('result').hidden=true;viewer.invalidate();viewMode('original');}}
   if(command==='scan'||command==='objects'){clearScanResult();setEmptyMessage(m.error);}
   status(m.error,true);renderAll();return;}
  if(command==='objects'){
   S.sendAvailable=!!m.send_available;if(m.presets&&!S.presets.length)S.presets=m.presets;
   S.clearance={};for(const k of FIT_KINDS)if(m.clearance&&m.clearance[k])S.clearance[k]={...m.clearance[k]};
   S.offset=Number(m.printer_offset)||0;$('fitOffset').value=fmt(S.offset);S.setup=m.setup||null;
   syncFitState(m);fillContext(m.setup||m.context);autoProfile();renderClearanceTable();
   S.objects=m.objects||[];
   if(!S.objects.some(o=>String(o.id)===S.objectId&&!o.reason)){const first=S.objects.find(o=>!o.reason);S.objectId=first?String(first.id):'';}
   renderAll();
   if(S.objectId){scanPart();}
   else{
    clearScanResult();hideProIntroduction();
    if(!S.objects.length){showEmptyPlate();status('No parts on the plate yet.');}
    else{
     const reason=S.objects.length===1?S.objects[0].reason:'Check the part list for details.';
     setEmptyMessage('Choose a single, unpainted part with uniform scaling.');
     status('No supported parts on the plate. '+reason.charAt(0).toUpperCase()+reason.slice(1),true);
    }
   }
  }
  else if(command==='scan'){
   S.data=m;if(m.presets&&!S.presets.length)S.presets=m.presets;
   const n=m.features.length;S.parts[S.objectId]={...(S.parts[S.objectId]||{}),holes:n};
   viewer.setMesh(m.mesh);$('wire').checked=viewer.wire;viewMode('original');
   if(!n){setEmptyMessage('Choose a part with straight round holes or flat-bottom pockets aligned with X, Y or Z.');}
   else{hideEmptyStage();}
   renderScanResult(m);
   if(n&&m.show_pro_introduction===true&&!(m.skipped&&m.skipped.length)){showProIntroduction();}
   else{hideProIntroduction();}
   status(n===1?'Choose hardware or enter a custom size.':n?'Select a numbered hole to fit your hardware.':'No supported holes found on this part.');
   S.chosen=-1;if(n===1)choose(0);else renderAll();
  }
  else if(command==='preview'){
   if(S.inflightVersion!==S.planVersion){renderAll();return;}  // The plan changed while this ran; a newer preview is queued.
   const r=m.report,changes=r.changes||[r],skipped=r.skipped||[];
   viewer.setProposed(m.mesh);S.valid=true;S.modelPath='';$('result').hidden=false;
   if(changes.length===1){$('diameterLabel').textContent=`Hole ${changes[0].feature+1}`;$('diameter').textContent=`Ø ${fmt(changes[0].old_diameter)} → ${fmt(changes[0].target_diameter)}`;}
   else{$('diameterLabel').textContent='Holes';$('diameter').textContent=`${changes.length} changed`;}
   const floors=changes.filter(c=>c.pocket);$('floorLeft').textContent=floors.length?rangeMm(floors.map(c=>c.sampled_floor_clearance)):'Through';
   $('wallLeft').textContent=rangeMm(changes.map(c=>c.sampled_wall_clearance));
   $('skipNotice').hidden=!skipped.length;$('skipNotice').textContent=skipped.length?'Left unchanged: '+skipped.map(s=>`hole ${s.feature+1}: ${s.error}`).join(' '):'';
   if(skipped.length)hideProIntroduction();
   let detail=`${r.changed_vertices.toLocaleString()} vertices moved; no triangles added or removed. Closed-mesh and orientation checks passed, the outside of the part is unchanged, and every other vertex is exactly where it was. Teal marks the triangles this copy touches.`;
   if(r.unchanged_openings)detail+=` ${r.unchanged_openings} hole(s) were already this size.`;
   if(changes.some(c=>c.sides&&c.corner_diameter_after))detail+=' Faceted holes are sized across their flats; their corners move out by the same factor.';
   $('detailText').textContent=detail;
   $('materialList').textContent=changes.length<2?'':changes.map(c=>`Hole ${c.feature+1}: Ø ${fmt(c.old_diameter)} → ${fmt(c.target_diameter)} mm${c.pocket?`, ${fmt(c.old_depth)} → ${fmt(c.target_depth)} mm deep, ${aboutMm(c.sampled_floor_clearance)} under the floor`:''}, ${aboutMm(c.sampled_wall_clearance)} beside the wall`).join('\n');
   S.changedHoles=changes.map(c=>c.feature).filter(i=>Number.isInteger(i)&&i>=0).sort((a,b)=>a-b);
   if(!S.shownCompare){S.shownCompare=true;viewMode('compare');}else viewMode(viewer.mode);
   const lead=S.notice?S.notice+' ':'';S.notice='';
   status(lead+(skipped.length?'Some holes could not take that size and were left unchanged. Review below.':'Checks passed. Review the before/after view, then send it to the plate.'));
   renderAll();
  }
  else if(command==='export'){
   S.modelPath=m.paths['3mf'];$('paths').textContent=S.modelPath;$('copyPath').textContent='Copy model path';$('exported').hidden=S.sendAfterExport;
   if(S.sendAfterExport){S.sendAfterExport=false;send({command:'send'});}else status('Copy saved. Import it with File → Import, or use Send to plate.');}
  else if(command==='send'){
   S.parts[S.objectId]={...(S.parts[S.objectId]||{}),sent:true,sentVersion:S.planVersion};
   const sentName=(S.modelPath||'').split(/[\\/]/).pop().replace(/\.3mf$/i,'.stl');
   status(sentName?`Sent to OrcaSlicer as “${sentName}”. Find that name in the object list: it is the corrected copy. Your original part is unchanged.`:'Sent to OrcaSlicer. Your original part is unchanged.');renderAll();}
  else if(command==='clearance'){S.activeProfile=null;renderProfiles();status(`Clearance saved for ${KIND_LABEL[m.kind].toLowerCase()}s: ${fmt(m.diameter)} mm.`);}
  else if(command==='offset'){S.activeProfile=null;renderProfiles();status(`Printer offset saved: ${fmt(m.diameter_offset)} mm.`);}
  else if(command==='profile_save'||command==='profile_load'){syncFitState(m);if(m.profile){useProfile(m.profile);fillContext(m.profile,true);}
   status(`Fit profile ${command==='profile_load'?'loaded':'saved'}: ${m.profile.printer} · ${m.profile.material}.`);}
  else if(command==='coupon_generate'){syncFitState(m);S.activeCoupon=m.coupon;S.newCoupon=false;$('testFit').open=true;
   status(S.sendAvailable?'Fit test ready. Select a plate in OrcaSlicer and press Send test to plate.':'Fit test ready. Copy its path and import it into OrcaSlicer.');renderAll();}
  else if(command==='coupon_send'){status('Fit test sent to OrcaSlicer. Print it, try your hardware, then pick the pocket that fit best.');renderAll();}
  else if(command==='coupon_apply'){syncFitState(m);if(m.profile)useProfile(m.profile);
   const kind=S.activeCoupon?S.activeCoupon.kind:'';S.notice=`Saved: pocket ${m.number} fit best, so ${kind?KIND_LABEL[kind].toLowerCase()+' clearance':'clearance'} is now ${kind?fmt(clearanceFor(kind).diameter):''} mm for ${contextShort()}.`;status(S.notice);
   renderAll();}
 }catch(e){S.valid=false;status('FitFix could not show that result: '+e.message,true);renderAll();}
 flush();
});
viewMode('original');renderClearanceTable();renderAll();
send({command:'objects'});
})();

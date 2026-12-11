// Copyright (C) 2026 Aaron Phifer
// SPDX-License-Identifier: AGPL-3.0-only
/* FitFix local WebGL viewer. No network requests or external libraries. */
(function(root){'use strict';
const G={
 matchingIndices(features,selected,matching,excluded=new Set()){
  const chosen=features[selected];if(!chosen)return [];
  if(!matching)return [selected];
  return features.map((f,i)=>i).filter(i=>i===selected||(!excluded.has(i)&&features[i].pocket===chosen.pocket&&Math.abs(features[i].diameter-chosen.diameter)<=.05));
 },
 add:(a,b)=>a.map((x,i)=>x+b[i]), sub:(a,b)=>a.map((x,i)=>x-b[i]),
 mul:(a,k)=>a.map(x=>x*k), dot:(a,b)=>a.reduce((s,x,i)=>s+x*b[i],0),
 cross:(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]],
 unit(a){const n=Math.hypot(...a);return n>1e-12?a.map(x=>x/n):[0,0,1];},
 point(v,i){return [v[i*3],v[i*3+1],v[i*3+2]];},
 decode(text,Type){const s=atob(text),b=new Uint8Array(s.length);for(let i=0;i<s.length;i++)b[i]=s.charCodeAt(i);return new Type(b.buffer);},
 raycast(vertices,faces,origin,direction){
  let best=Infinity,face=-1;
  for(let k=0;k<faces.length;k+=3){
   const ai=faces[k]*3,bi=faces[k+1]*3,ci=faces[k+2]*3;
   const ax=vertices[ai],ay=vertices[ai+1],az=vertices[ai+2];
   const e1x=vertices[bi]-ax,e1y=vertices[bi+1]-ay,e1z=vertices[bi+2]-az;
   const e2x=vertices[ci]-ax,e2y=vertices[ci+1]-ay,e2z=vertices[ci+2]-az;
   const px=direction[1]*e2z-direction[2]*e2y,py=direction[2]*e2x-direction[0]*e2z,pz=direction[0]*e2y-direction[1]*e2x;
   const det=e1x*px+e1y*py+e1z*pz;if(Math.abs(det)<1e-12)continue;
   const tx=origin[0]-ax,ty=origin[1]-ay,tz=origin[2]-az;
   const u=(tx*px+ty*py+tz*pz)/det;if(u<0||u>1)continue;
   const qx=ty*e1z-tz*e1y,qy=tz*e1x-tx*e1z,qz=tx*e1y-ty*e1x;
   const v=(direction[0]*qx+direction[1]*qy+direction[2]*qz)/det;if(v<0||u+v>1)continue;
   const t=(e2x*qx+e2y*qy+e2z*qz)/det;if(t>=0&&t<best){best=t;face=k/3;}
  }return {face,distance:best};
 },
 pick(vertices,faces,labels,openings,origin,direction,tolerance){
  const hit=G.raycast(vertices,faces,origin,direction);
  if(hit.face>=0&&labels[hit.face]>=0)return labels[hit.face];
  let nearest=Infinity,selected=-1;
  openings.forEach((o,index)=>{
   const axis=G.unit(G.sub(o.ends[1],o.ends[0])),denom=G.dot(axis,direction);
   if(Math.abs(denom)<.04)return;
   o.ends.forEach(center=>{
    const t=G.dot(G.sub(center,origin),axis)/denom;
    if(t<0||t>hit.distance+Math.max(1e-4,o.radius*1e-5)||t>=nearest)return;
    const p=G.add(origin,G.mul(direction,t));
    if(Math.hypot(...G.sub(p,center))<=o.radius+tolerance){nearest=t;selected=index;}
   });
  });return selected;
 },
 validate(vertices,faces,labels){
  if(vertices.length%3||faces.length%3||!vertices.length||faces.length/3>150000||labels.length!==faces.length/3)throw Error('Invalid viewer mesh.');
  for(const x of vertices)if(!Number.isFinite(x))throw Error('Invalid viewer coordinate.');
  for(const i of faces)if(i>=vertices.length/3)throw Error('Invalid viewer triangle.');
 },
 presetTarget(preset,clearanceD,clearanceH,printerOffset){
  const d=Number(clearanceD),h=Number(clearanceH),p=Number(printerOffset);
  if(!preset||!Number.isFinite(d)||!Number.isFinite(h)||!Number.isFinite(p))return null;
  const diameter=Number(preset.diameter)+d+p,depth=Number(preset.depth)+h;
  if(!(diameter>0)||!(depth>0))return null;
  return {diameter,depth};
 },
 openingLimit(feature){
  if(!feature)return {diameter:null,depth:null};
  const wall=feature.wall_clearance,floor=feature.floor_remaining;
  const diameter=wall==null||!Number.isFinite(Number(wall))?null:Number(feature.diameter)+2*(Number(wall)-0.25);
  const depth=feature.pocket&&floor!=null&&Number.isFinite(Number(floor))?Number(feature.depth)+Number(floor)-0.25:null;
  return {diameter,depth};
 },
 openingSides(openings){
  const order=['+x','-x','+y','-y','+z','-z'];
  const keyOf=v=>{const a=v.map(Math.abs);let i=a[1]>a[0]?1:0;if(a[2]>a[i])i=2;return (v[i]>=0?'+':'-')+'xyz'[i];};
  const groups=new Map();
  const ensure=key=>{if(!groups.has(key))groups.set(key,{key,samples:[],indices:[]});return groups.get(key);};
  const through=[];
  (openings||[]).forEach(o=>{
   if(!o||!Number.isInteger(o.index))return;
   const raw=o.face,face=raw&&raw.length===3&&raw.every(Number.isFinite)&&Math.hypot(...raw)>1e-8?G.unit(raw):null;
   if(o.through||!face){through.push(o);return;}
   const group=ensure(keyOf(face));group.indices.push(o.index);group.samples.push(face);
  });
  through.forEach(o=>{
   if(!o.ends||o.ends.length<2)return;
   const axis=G.unit(G.sub(o.ends[1],o.ends[0]));
   const parallel=[...groups.values()].filter(g=>Math.abs(G.dot(G.unit(g.samples.reduce((s,a)=>G.add(s,a),[0,0,0])),axis))>0.98);
   if(parallel.length)parallel.forEach(g=>g.indices.push(o.index));
   else {const group=ensure(keyOf(axis));group.samples.push(axis);group.indices.push(o.index);}
  });
  return order.filter(k=>groups.has(k)).map(k=>{const g=groups.get(k);return {key:g.key,face:G.unit(g.samples.reduce((s,a)=>G.add(s,a),[0,0,0])),indices:[...new Set(g.indices)].sort((a,b)=>a-b)};});
 },
 preferredSide(sides,selected){
  if(!sides||!sides.length)return 0;
  if(Number.isInteger(selected)){const found=sides.findIndex(s=>s.indices.includes(selected));if(found>=0)return found;}
  return 0;
 },
 frameOpenings(openings,options){
  const aspect=options&&Number(options.aspect)>1e-6?Number(options.aspect):1;
  const viewDir=options&&options.viewDir;
  const rawFace=options&&options.face;
  const face=rawFace&&rawFace.length===3&&rawFace.every(Number.isFinite)&&Math.hypot(...rawFace)>1e-8?G.unit(rawFace):null;
  const list=(openings||[]).filter(o=>o&&o.ends&&o.ends.length>=2&&o.ends.every(p=>p&&p.length>=3&&p.every(Number.isFinite))&&Number.isFinite(Number(o.radius)));
  if(!list.length)return null;
  const axes=list.map(o=>G.unit(G.sub(o.ends[1],o.ends[0])));
  const ref=axes[0],aligned=axes.map(a=>G.dot(a,ref)<0?G.mul(a,-1):a);
  const parallel=aligned.every(a=>G.dot(a,ref)>0.98);
  let dir;
  if(face){
   const tangent=G.unit(G.cross(face,Math.abs(face[2])<.8?[0,0,1]:[0,1,0]));
   dir=G.unit(G.add(face,G.mul(tangent,.35)));
  }else if(parallel){
   const axis=G.unit(aligned.reduce((s,a)=>G.add(s,a),[0,0,0]));
   const sign=viewDir&&viewDir.length===3&&viewDir.every(Number.isFinite)?(G.dot(axis,viewDir)>=0?1:-1):1;
   const tangent=G.unit(G.cross(axis,Math.abs(axis[2])<.8?[0,0,1]:[0,1,0]));
   dir=G.unit(G.add(G.mul(axis,sign),G.mul(tangent,.35)));
  }else{const yaw=.55,pitch=.95;dir=[Math.cos(pitch)*Math.sin(yaw),-Math.cos(pitch)*Math.cos(yaw),Math.sin(pitch)];}
  let right=G.cross([0,0,1],dir);
  if(Math.hypot(...right)<1e-8)right=G.cross([0,1,0],dir);
  right=G.unit(right);const up=G.cross(dir,right);
  let minR=Infinity,maxR=-Infinity,minU=Infinity,maxU=-Infinity,minD=Infinity,maxD=-Infinity;
  const consider=p=>{const pr=G.dot(right,p),pu=G.dot(up,p),pd=G.dot(dir,p);minR=Math.min(minR,pr);maxR=Math.max(maxR,pr);minU=Math.min(minU,pu);maxU=Math.max(maxU,pu);minD=Math.min(minD,pd);maxD=Math.max(maxD,pd);};
  for(const o of list){
   const axis=G.unit(G.sub(o.ends[1],o.ends[0])),a=G.unit(G.cross(axis,Math.abs(axis[2])<.8?[0,0,1]:[0,1,0])),b=G.cross(axis,a),radius=Math.max(0,Number(o.radius));
   for(const center of o.ends){consider(center);for(let k=0;k<8;k++){const angle=k*Math.PI/4;consider(G.add(center,G.add(G.mul(a,radius*Math.cos(angle)),G.mul(b,radius*Math.sin(angle)))));}}
  }
  if(!Number.isFinite(minR))return null;
  const midR=(minR+maxR)/2,midU=(minU+maxU)/2,midD=(minD+maxD)/2;
  const target=G.add(G.add(G.mul(right,midR),G.mul(up,midU)),G.mul(dir,midD));
  const pad=1.22,extR=(maxR-minR)/2,extU=(maxU-minU)/2;
  const half=Math.max(extU*pad,extR*pad/aspect,.5);
  return {target,yaw:Math.atan2(dir[0],-dir[1]),pitch:Math.asin(Math.max(-1,Math.min(1,dir[2]))),half,dir};
 },
 expanded(vertices,faces,labels,original){
  const p=new Float32Array(faces.length*3),n=new Float32Array(p.length),l=new Float32Array(faces.length),c=new Float32Array(faces.length);
  for(let k=0;k<faces.length;k+=3){
   const a=G.point(vertices,faces[k]),b=G.point(vertices,faces[k+1]),d=G.point(vertices,faces[k+2]);
   const normal=G.unit(G.cross(G.sub(b,a),G.sub(d,a)));let changed=0;
   if(original)for(let j=0;j<3;j++)for(let q=0;q<3;q++)if(Math.abs(vertices[faces[k+j]*3+q]-original[faces[k+j]*3+q])>1e-7)changed=1;
   [a,b,d].forEach((v,j)=>{p.set(v,(k+j)*3);n.set(normal,(k+j)*3);l[k+j]=labels[k/3];c[k+j]=changed;});
  }return {p,n,l,c,count:faces.length};
 }
};
if(typeof module!=='undefined'&&module.exports)module.exports=G;
root.FitFixGeometry=G;
if(typeof document==='undefined')return;

class FitFixViewer{
 constructor(canvas,onPick,onError){
  this.canvas=canvas;this.onPick=onPick;this.onError=onError;this.selected=-1;this.marked=new Set();this.changed=[];this.side=0;this.sideInfo=null;this.mode='original';this.wire=false;this.mesh=null;this.proposed=null;this.buffers=[];this.radius=1;this.half=1;this.target=[0,0,0];this.yaw=.55;this.pitch=.95;this.framePending=false;this.fit=true;
  const gl=canvas.getContext('webgl',{antialias:true,alpha:false,preserveDrawingBuffer:false});this.gl=gl;
  if(!gl){onError('3D preview is unavailable in this window. You can still select an opening from the list and export.');return;}
  try{
   this.surface=this.program(`attribute vec3 p;attribute vec3 n;attribute float feature;attribute float changed;attribute float marked;uniform mat4 matrix;uniform float after;varying vec3 color;varying vec3 normal;void main(){gl_Position=matrix*vec4(p,1.);normal=n;color=vec3(.48,.55,.64);if(feature>=0.)color=vec3(.22,.65,.65);if(marked>.5)color=vec3(.95,.62,.31);if(after>.5&&changed>.5)color=vec3(.23,.85,.71);}`,`precision mediump float;varying vec3 color;varying vec3 normal;void main(){vec3 n=normalize(normal);if(!gl_FrontFacing)n=-n;float light=.35+.65*max(dot(n,normalize(vec3(.4,-.6,1.))),0.);gl_FragColor=vec4(color*light,1.);}`);
   this.lines=this.program('attribute vec3 p;uniform mat4 matrix;void main(){gl_Position=matrix*vec4(p,1.);}','precision mediump float;uniform vec3 color;void main(){gl_FragColor=vec4(color,1.);}');
  }catch(e){this.gl=null;onError('3D preview could not start: '+e.message);return;}
  canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();this.gl=null;onError('The 3D view was interrupted. Close and reopen FitFix to restore it.');});
  canvas.addEventListener('pointerdown',e=>{if(e.button>2)return;canvas.setPointerCapture(e.pointerId);this.drag={x:e.clientX,y:e.clientY,startX:e.clientX,startY:e.clientY,button:e.button,shift:e.shiftKey,moved:0};});
  canvas.addEventListener('pointermove',e=>{
   if(!this.drag)return;const d=this.drag,dx=e.clientX-d.x,dy=e.clientY-d.y;d.x=e.clientX;d.y=e.clientY;d.moved=Math.max(d.moved,Math.hypot(e.clientX-d.startX,e.clientY-d.startY));
   if(d.moved<4)return;this.fit=false;
   if(d.button===2||d.shift){const b=this.basis(),scale=2*this.half/canvas.clientHeight;this.target=G.add(this.target,G.add(G.mul(b.right,-dx*scale),G.mul(b.up,dy*scale)));}
   else{this.yaw-=dx*.009;this.pitch=Math.max(-1.52,Math.min(1.52,this.pitch+dy*.009));}this.draw();
  });
  canvas.addEventListener('pointerup',e=>{const d=this.drag;this.drag=null;if(d&&d.moved<4&&d.button===0)this.click(e);});
  canvas.addEventListener('pointercancel',()=>{this.drag=null;});canvas.addEventListener('contextmenu',e=>e.preventDefault());
  canvas.addEventListener('wheel',e=>{e.preventDefault();this.fit=false;this.half=Math.max(this.radius*.003,Math.min(this.radius*12,this.half*Math.exp(Math.max(-150,Math.min(150,e.deltaY))*.002)));this.draw();},{passive:false});
  new ResizeObserver(()=>this.draw()).observe(canvas);
 }
 program(v,f){const gl=this.gl,compile=(type,source)=>{const s=gl.createShader(type);gl.shaderSource(s,source);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));return s;};const vs=compile(gl.VERTEX_SHADER,v),fs=compile(gl.FRAGMENT_SHADER,f),p=gl.createProgram();gl.attachShader(p,vs);gl.attachShader(p,fs);gl.linkProgram(p);gl.deleteShader(vs);gl.deleteShader(fs);if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p));return p;}
 buffer(a){const gl=this.gl,b=gl.createBuffer();this.buffers.push(b);gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,a,gl.STATIC_DRAW);return b;}
 markArray(){const labels=this.mesh.labels,out=new Float32Array(this.mesh.faces.length);for(let i=0;i<labels.length;i++){const on=this.marked.has(labels[i])?1:0;out[i*3]=out[i*3+1]=out[i*3+2]=on;}return out;}
 surfaceBuffers(v){const e=G.expanded(v,this.mesh.faces,this.mesh.labels,this.proposed?this.mesh.vertices:null);return {p:this.buffer(e.p),n:this.buffer(e.n),feature:this.buffer(e.l),changed:this.buffer(e.c),marked:this.buffer(this.markArray()),count:e.count};}
 clearBuffers(){if(this.gl)for(const b of this.buffers)this.gl.deleteBuffer(b);this.buffers=[];}
 rebuild(){if(!this.gl||!this.mesh)return;this.clearBuffers();this.before=this.surfaceBuffers(this.mesh.vertices);this.after=this.proposed?this.surfaceBuffers(this.proposed):null;this.makeLines();this.draw();}
 setMesh(payload){
  const vertices=G.decode(payload.vertices,Float32Array),faces=G.decode(payload.faces,Uint32Array),labels=G.decode(payload.face_features,Int32Array);G.validate(vertices,faces,labels);
  this.mesh={vertices,faces,labels,openings:payload.openings};this.proposed=null;this.selected=-1;this.marked=new Set();this.changed=[];this.side=0;this.sideInfo=null;this.mode='original';let r=0;for(let i=0;i<vertices.length;i+=3)r=Math.max(r,Math.hypot(vertices[i],vertices[i+1],vertices[i+2]));this.radius=Math.max(r,.1);this.fitModel();this.rebuild();
 }
 setProposed(payload){const v=G.decode(payload.vertices,Float32Array);if(v.length!==this.mesh.vertices.length||!v.every(Number.isFinite))throw Error('Invalid corrected viewer mesh.');this.proposed=v;this.rebuild();}
 invalidate(){if(!this.mesh)return;const hadChange=!!this.proposed;this.proposed=null;this.mode='original';if(hadChange)this.rebuild();else this.draw();}
 select(index){this.selected=Number.isInteger(index)&&index>=0?index:-1;this.marked=new Set(this.selected>=0?[this.selected]:[]);this.sideInfo=null;this.applyMarks();}
 clearChanged(){this.changed=[];this.side=0;this.sideInfo=null;}
 changedSides(){if(!this.mesh)return [];return G.openingSides(this.changed.map(i=>{const o=this.mesh.openings[i]||{};return {index:i,ends:o.ends,radius:o.radius,through:!!o.through,face:o.face};}));}
 showChanged(indices,split){const limit=this.mesh?this.mesh.openings.length:0;this.changed=[...new Set((indices||[]).filter(i=>Number.isInteger(i)&&i>=0&&i<limit))].sort((a,b)=>a-b);this.side=G.preferredSide(this.changedSides(),this.selected);return this.showSide(split);}
 showSide(split){const sides=this.changedSides();if(!sides.length)return null;this.side=(this.side%sides.length+sides.length)%sides.length;const group=sides[this.side];this.marked=new Set(group.indices);this.applyMarks();const openings=group.indices.map(i=>this.mesh.openings[i]).filter(Boolean);const c=this.canvas,w=Math.max(1,c.clientWidth||c.width),h=Math.max(1,c.clientHeight||c.height);const aspect=((split||this.mode==='compare')?w/2:w)/h;const frame=G.frameOpenings(openings,{aspect,face:group.face});if(frame){this.yaw=frame.yaw;this.pitch=frame.pitch;this.target=frame.target.slice();this.half=frame.half;this.fit=false;this.draw();}this.sideInfo={side:this.side,count:sides.length,key:group.key,indices:group.indices.slice()};this.publishView();return this.sideInfo;}
 nextSide(split){const sides=this.changedSides();if(sides.length<2)return this.showSide(split);this.side=(this.side+1)%sides.length;return this.showSide(split);}
 mark(indices){const limit=this.mesh?this.mesh.openings.length:0;this.marked=new Set((indices||[]).filter(i=>Number.isInteger(i)&&i>=0&&i<limit));this.applyMarks();}
 applyMarks(){if(!this.gl||!this.mesh||!this.before)return;const data=this.markArray(),gl=this.gl;for(const s of [this.before,this.after]){if(!s||!s.marked)continue;gl.bindBuffer(gl.ARRAY_BUFFER,s.marked);gl.bufferSubData(gl.ARRAY_BUFFER,0,data);}this.makeLines();this.draw();}
 setMode(mode){this.mode=(mode==='original'||this.proposed)?mode:'original';this.makeLines();this.draw();}
 basis(){const dir=[Math.cos(this.pitch)*Math.sin(this.yaw),-Math.cos(this.pitch)*Math.cos(this.yaw),Math.sin(this.pitch)],right=G.unit(G.cross([0,0,1],dir));return {dir,right,up:G.cross(dir,right)};}
 fitModel(){this.target=[0,0,0];this.half=this.radius*1.12;this.yaw=.55;this.pitch=.95;this.fit=true;this.draw();}
 focus(){if(!this.mesh||this.selected<0)return;const o=this.mesh.openings[this.selected],axis=G.unit(G.sub(o.ends[1],o.ends[0]));const sign=G.dot(axis,this.basis().dir)>=0?1:-1;let tangent=G.unit(G.cross(axis,Math.abs(axis[2])<.8?[0,0,1]:[0,1,0]));const d=G.unit(G.add(G.mul(axis,sign),G.mul(tangent,.35)));this.yaw=Math.atan2(d[0],-d[1]);this.pitch=Math.asin(d[2]);this.target=G.mul(G.add(o.ends[0],o.ends[1]),.5);this.half=Math.max(o.radius*2.4,Math.hypot(...G.sub(o.ends[0],o.ends[1]))*.62,.5);this.fit=false;this.draw();}
 focusMarked(split){if(this.changed.length)return this.showSide(split);if(!this.mesh||!this.marked.size)return;const openings=[...this.marked].map(i=>this.mesh.openings[i]).filter(Boolean);const c=this.canvas,w=Math.max(1,c.clientWidth||c.width),h=Math.max(1,c.clientHeight||c.height);const aspect=((split||this.mode==='compare')?w/2:w)/h;const frame=G.frameOpenings(openings,{aspect,viewDir:this.basis().dir});if(!frame)return;this.yaw=frame.yaw;this.pitch=frame.pitch;this.target=frame.target.slice();this.half=frame.half;this.fit=false;this.draw();}
 metrics(split){const c=this.canvas,b=this.basis(),width=c.width/(split?2:1),aspect=width/c.height,half=this.fit?this.radius*1.12/Math.min(1,aspect):this.half,depth=this.radius*8+Math.hypot(...this.target);return {...b,aspect,half,depth,width};}
 matrix(m){const r=m.right,u=m.up,d=m.dir,hw=m.half*m.aspect,hh=m.half,z=m.depth;return new Float32Array([r[0]/hw,u[0]/hh,-d[0]/z,0,r[1]/hw,u[1]/hh,-d[1]/z,0,r[2]/hw,u[2]/hh,-d[2]/z,0,-G.dot(r,this.target)/hw,-G.dot(u,this.target)/hh,G.dot(d,this.target)/z,1]);}
 makeLines(){if(!this.gl||!this.mesh)return;const gl=this.gl,old=new Set((this.rings||[]).map(q=>q.buffer));if(this.edges)old.add(this.edges.buffer);for(const b of old)gl.deleteBuffer(b);this.buffers=this.buffers.filter(b=>!old.has(b));this.rings=[];this.edges=null;
  this.mesh.openings.forEach((o,index)=>{const axis=G.unit(G.sub(o.ends[1],o.ends[0])),a=G.unit(G.cross(axis,Math.abs(axis[2])<.8?[0,0,1]:[0,1,0])),b=G.cross(axis,a),pts=[];
   for(const center of o.ends)for(let k=0;k<64;k++)for(const step of [k,k+1]){const angle=step*Math.PI/32;pts.push(...G.add(center,G.add(G.mul(a,o.radius*Math.cos(angle)),G.mul(b,o.radius*Math.sin(angle)))));}
   this.rings.push({buffer:this.buffer(new Float32Array(pts)),count:pts.length/3,index});
  });
  if(this.wire&&this.marked.size){const v=this.proposed||this.mesh.vertices,pts=[];for(let k=0;k<this.mesh.faces.length;k+=3){let wanted=this.marked.has(this.mesh.labels[k/3]);if(this.proposed)for(let j=0;j<3;j++)for(let a=0;a<3;a++)if(Math.abs(v[this.mesh.faces[k+j]*3+a]-this.mesh.vertices[this.mesh.faces[k+j]*3+a])>1e-7)wanted=true;if(!wanted)continue;for(const [a,b] of [[0,1],[1,2],[2,0]])pts.push(...G.point(v,this.mesh.faces[k+a]),...G.point(v,this.mesh.faces[k+b]));}this.edges={buffer:this.buffer(new Float32Array(pts)),count:pts.length/3};}
 }
 draw(){if(!this.gl||this.framePending)return;this.framePending=true;requestAnimationFrame(()=>{this.framePending=false;this.render();});}
 // Screen positions (CSS px) of each opening's camera-facing rim centre, for overlay badges.
 publishLabels(m,split){
  if(!this.onLabels)return;if(!this.mesh){this.onLabels([]);return;}
  const c=this.canvas,cw=c.clientWidth||1,ch=c.clientHeight||1,width=split?cw/2:cw,out=[];
  this.mesh.openings.forEach((o,index)=>{
   if(!o||!o.ends)return;
   // A pocket is labelled at its mouth; a through hole at whichever end faces the camera.
   const first=o.face?G.dot(G.sub(o.ends[0],o.ends[1]),o.face)>0:G.dot(G.sub(o.ends[0],this.target),m.dir)>=G.dot(G.sub(o.ends[1],this.target),m.dir);
   const near=first?o.ends[0]:o.ends[1];
   const rel=G.sub(near,this.target),x=G.dot(rel,m.right)/(m.half*m.aspect),y=G.dot(rel,m.up)/m.half;
   const facing=o.face?G.dot(G.unit(o.face),m.dir):1;
   const visible=Math.abs(x)<=1&&Math.abs(y)<=1&&(o.through||facing>-.2);
   out.push({index,x:(x+1)/2*width,y:(1-y)/2*ch,visible});
  });
  this.onLabels(out);
 }
 publishView(){const c=this.canvas;if(!c||!c.dataset)return;c.dataset.viewMarked=[...this.marked].sort((a,b)=>a-b).join(',');c.dataset.viewTarget=this.target.map(x=>Number(x).toFixed(3)).join(',');c.dataset.viewHalf=Number(this.half).toFixed(3);c.dataset.viewSide=this.sideInfo?String(this.sideInfo.side):'';c.dataset.viewSides=this.sideInfo?String(this.sideInfo.count):'';c.dataset.viewFace=this.sideInfo?this.sideInfo.key:'';c.dataset.viewDir=this.basis().dir.map(x=>Number(x).toFixed(3)).join(',');}
 render(){if(!this.gl)return;const gl=this.gl,c=this.canvas,dpr=Math.min(window.devicePixelRatio||1,2),w=Math.max(1,Math.round(c.clientWidth*dpr)),h=Math.max(1,Math.round(c.clientHeight*dpr));if(c.width!==w||c.height!==h){c.width=w;c.height=h;}this.publishView();gl.clearColor(.055,.075,.1,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);if(!this.mesh){if(this.onLabels)this.onLabels([]);return;}
  const split=this.mode==='compare'&&!!this.proposed,m=this.metrics(split),matrix=this.matrix(m);this.publishLabels(m,split);gl.enable(gl.DEPTH_TEST);gl.disable(gl.CULL_FACE);
  const drawOne=(after,left)=>{gl.viewport(left,0,Math.floor(m.width),c.height);const s=after?this.after:this.before;if(!s)return;gl.useProgram(this.surface);gl.uniformMatrix4fv(gl.getUniformLocation(this.surface,'matrix'),false,matrix);gl.uniform1f(gl.getUniformLocation(this.surface,'after'),after?1:0);
   for(const [key,size] of [['p',3],['n',3],['feature',1],['changed',1],['marked',1]]){const a=gl.getAttribLocation(this.surface,key);gl.bindBuffer(gl.ARRAY_BUFFER,s[key]);gl.enableVertexAttribArray(a);gl.vertexAttribPointer(a,size,gl.FLOAT,false,0,0);}gl.enable(gl.POLYGON_OFFSET_FILL);gl.polygonOffset(1,1);gl.drawArrays(gl.TRIANGLES,0,s.count);gl.disable(gl.POLYGON_OFFSET_FILL);
   gl.useProgram(this.lines);gl.uniformMatrix4fv(gl.getUniformLocation(this.lines,'matrix'),false,matrix);const a=gl.getAttribLocation(this.lines,'p');gl.enableVertexAttribArray(a);gl.depthFunc(gl.LEQUAL);
   const line=(buf,count,color)=>{gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.vertexAttribPointer(a,3,gl.FLOAT,false,0,0);gl.uniform3fv(gl.getUniformLocation(this.lines,'color'),color);gl.drawArrays(gl.LINES,0,count);};
   // Original rims are shown only on the original view; corrected surfaces carry the actual new boundary.
   if(!after)for(const q of this.rings)line(q.buffer,q.count,this.marked.has(q.index)?[1,.72,.35]:[.32,.92,.82]);
   if(this.wire&&this.edges&&after)line(this.edges.buffer,this.edges.count,[.08,.22,.22]);gl.depthFunc(gl.LESS);
  };if(split){drawOne(false,0);drawOne(true,Math.floor(m.width));}else drawOne(this.mode==='corrected'&&!!this.proposed,0);
 }
 click(event){if(!this.mesh||!this.gl)return;const rect=this.canvas.getBoundingClientRect(),split=this.mode==='compare'&&!!this.proposed,m=this.metrics(split);let x=(event.clientX-rect.left)/rect.width*this.canvas.width;const after=split?x>=m.width:this.mode==='corrected';if(split&&after)x-=m.width;const y=(event.clientY-rect.top)/rect.height;const local=G.add(G.mul(m.right,(x/m.width*2-1)*m.half*m.aspect),G.mul(m.up,(1-y*2)*m.half));const origin=G.add(G.add(this.target,local),G.mul(m.dir,m.depth)),dir=G.mul(m.dir,-1);const index=G.pick(after&&this.proposed?this.proposed:this.mesh.vertices,this.mesh.faces,this.mesh.labels,this.mesh.openings,origin,dir,m.half*2/rect.height*7);if(index>=0)this.onPick(index);}
}
root.FitFixViewer=FitFixViewer;
})(typeof window!=='undefined'?window:globalThis);

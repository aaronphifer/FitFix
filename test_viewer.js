// Copyright (C) 2026 Aaron Phifer
// SPDX-License-Identifier: AGPL-3.0-only
'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const G=require('./viewer.js');
const faces=new Uint32Array([0,1,2]);
const plane=z=>new Float32Array([-10,-10,z,10,-10,z,0,10,z]);
const opening=(a,b,r=1)=>({ends:[[0,0,a],[0,0,b]],radius:r});
test('raycast selects the nearest triangle regardless of winding',()=>{
 const v=new Float32Array([...plane(0),...plane(5)]),f=new Uint32Array([0,1,2,5,4,3]);
 assert.deepEqual(G.raycast(v,f,[0,0,10],[0,0,-1]),{face:1,distance:5});
});
test('clicking a visible cavity wall selects its feature',()=>{
 assert.equal(G.pick(plane(0),faces,[2],[],[0,0,10],[0,0,-1],.01),2);
});
test('a front surface blocks selection of a hidden hole',()=>{
 assert.equal(G.pick(plane(5),faces,[-1],[opening(0,2)],[0,0,10],[0,0,-1],.03),-1);
});
test('rim click tolerance does not allow picking through a thin covering surface',()=>{
 assert.equal(G.pick(plane(2.001),faces,[-1],[opening(0,2)],[0,0,10],[0,0,-1],.5),-1);
});
test('clicking a pocket opening selects the hole above its floor',()=>{
 assert.equal(G.pick(plane(0),faces,[-1],[opening(0,2)],[0,0,10],[0,0,-1],.03),0);
});
test('clicking empty space through a hole selects the nearest mouth',()=>{
 const v=new Float32Array([10,10,0,20,10,0,10,20,0]);
 assert.equal(G.pick(v,faces,[-1],[opening(0,2),opening(4,6)],[0,0,10],[0,0,-1],.03),1);
 assert.equal(G.pick(v,faces,[-1],[opening(0,2)],[1.3,0,10],[0,0,-1],.03),-1);
});
test('a side-facing bore can be picked in a rotated view',()=>{
 const v=new Float32Array([0,10,10,0,20,10,0,10,20]);
 assert.equal(G.pick(v,faces,[-1],[{ends:[[0,0,0],[3,0,0]],radius:1}],[10,0,0],[-1,0,0],.03),0);
});
test('expanded render triangles preserve actual corrected positions',()=>{
 const original=plane(0),corrected=original.slice();corrected[0]+=.2;
 const e=G.expanded(corrected,faces,new Int32Array([0]),original);
 assert.deepEqual([...e.p],[...corrected]);assert.deepEqual([...e.c],[1,1,1]);
 assert.ok([...e.n].every(Number.isFinite));
});
test('a preset adds clearance and the printer offset',()=>{
 const target=G.presetTarget({diameter:6,depth:3},.2,.2,.15);
 assert.ok(Math.abs(target.diameter-6.35)<1e-9&&Math.abs(target.depth-3.2)<1e-9);
 assert.equal(G.presetTarget({diameter:6,depth:3},-10,0,0),null);
});
test('a sampled room gives the largest diameter and deepest pocket',()=>{
 const limit=G.openingLimit({diameter:6,depth:2,pocket:true,wall_clearance:6.9,floor_remaining:4});
 assert.ok(Math.abs(limit.diameter-19.3)<1e-9&&Math.abs(limit.depth-5.75)<1e-9);
 const through=G.openingLimit({diameter:5,depth:6,pocket:false,wall_clearance:2,floor_remaining:null});
 assert.equal(through.depth,null);assert.ok(Math.abs(through.diameter-8.5)<1e-9);
 assert.equal(G.openingLimit({diameter:6,depth:2,pocket:true,wall_clearance:null,floor_remaining:4}).diameter,null);
});
function insideFrame(frame,openings,aspect){
 const dir=[Math.cos(frame.pitch)*Math.sin(frame.yaw),-Math.cos(frame.pitch)*Math.cos(frame.yaw),Math.sin(frame.pitch)];
 let right=G.cross([0,0,1],dir);if(Math.hypot(...right)<1e-8)right=G.cross([0,1,0],dir);right=G.unit(right);
 const up=G.cross(dir,right);
 for(const o of openings){
  const axis=G.unit(G.sub(o.ends[1],o.ends[0])),a=G.unit(G.cross(axis,Math.abs(axis[2])<.8?[0,0,1]:[0,1,0])),b=G.cross(axis,a);
  for(const center of o.ends)for(let k=0;k<32;k++){
   const angle=k*Math.PI/16,p=G.add(center,G.add(G.mul(a,o.radius*Math.cos(angle)),G.mul(b,o.radius*Math.sin(angle))));
   const d=G.sub(p,frame.target),pr=G.dot(right,d),pu=G.dot(up,d);
   assert.ok(Math.abs(pr)<=frame.half*aspect+1e-6&&Math.abs(pu)<=frame.half+1e-6,`${pr},${pu} outside ${frame.half}`);
  }
 }
}
test('several openings frame together inside the before/after view',()=>{
 const holes=[
  {ends:[[-30,0,0],[-30,0,4]],radius:3},
  {ends:[[10,0,1],[10,0,5]],radius:4},
 ];
 const aspect=1000/2/420;
 const frame=G.frameOpenings(holes,{aspect,viewDir:[0,0,1]});
 assert.ok(frame&&frame.half>12);
 assert.ok(Math.abs(frame.target[0]-(-10))<4);
 insideFrame(frame,holes,aspect);
 const one=G.frameOpenings([holes[0]],{aspect,viewDir:[0,0,1]});
 assert.ok(one.half<frame.half);
 const back=G.frameOpenings(holes,{aspect,viewDir:[0,0,-1]});
 assert.ok(back.dir[2]<0&&frame.dir[2]>0);
 assert.equal(G.frameOpenings([],{aspect:1}),null);
});
test('openings on different axes still fit in one frame',()=>{
 const holes=[
  {ends:[[0,0,0],[0,0,6]],radius:2},
  {ends:[[30,0,0],[42,0,0]],radius:3},
 ];
 const frame=G.frameOpenings(holes,{aspect:.8});
 assert.ok(frame&&frame.half>=.5);
 insideFrame(frame,holes,.8);
 const dir=[Math.cos(frame.pitch)*Math.sin(frame.yaw),-Math.cos(frame.pitch)*Math.cos(frame.yaw),Math.sin(frame.pitch)];
 assert.ok(Math.abs(dir[0]-frame.dir[0])<1e-6&&Math.abs(dir[1]-frame.dir[1])<1e-6&&Math.abs(dir[2]-frame.dir[2])<1e-6);
});
test('changed holes on different faces are framed from the side they open on',()=>{
 const top={index:1,ends:[[0,0,0],[0,0,4]],radius:3,face:[0,0,1],through:false};
 const side={index:0,ends:[[40,0,0],[48,0,0]],radius:3,face:[1,0,0],through:false};
 const bottom={index:2,ends:[[0,20,0],[0,20,4]],radius:3,face:[0,0,-1],through:false};
 const bore={index:3,ends:[[0,0,0],[0,0,6]],radius:2,through:true,face:null};
 const same=G.openingSides([top,{index:4,ends:[[10,0,0],[10,0,4]],radius:3,face:[0,0,1],through:false}]);
 assert.equal(same.length,1);assert.deepEqual(same[0].indices,[1,4]);
 const sides=G.openingSides([top,side,bottom]);
 assert.deepEqual(sides.map(s=>s.key),['+x','+z','-z']);
 assert.deepEqual(sides.map(s=>s.indices),[[0],[1],[2]]);
 assert.deepEqual(G.openingSides([top,bore])[0].indices,[1,3]);
 const both=G.openingSides([top,bottom,bore]);
 assert.deepEqual(both.find(s=>s.key==='+z').indices,[1,3]);
 assert.deepEqual(both.find(s=>s.key==='-z').indices,[2,3]);
 assert.equal(G.preferredSide(sides,1),1);
 for(const group of sides){
  const opening=[top,side,bottom].find(o=>o.index===group.indices[0]);
  const frame=G.frameOpenings([opening],{aspect:1,face:group.face});
  assert.ok(G.dot(frame.dir,group.face)>0.9);
  insideFrame(frame,[opening],1);
 }
});
test('viewer rejects malformed payloads before creating GPU buffers',()=>{
 assert.throws(()=>G.validate(plane(0),new Uint32Array([0,1,99]),new Int32Array([0])));
 const v=plane(0);v[0]=NaN;assert.throws(()=>G.validate(v,faces,new Int32Array([0])));
});
test('matching checklist includes selected hole and excludes unchecked matches across axes',()=>{
 const features=[{pocket:true,diameter:6,axis:'Z'},{pocket:true,diameter:6,axis:'X'},{pocket:true,diameter:8},{pocket:false,diameter:6}];
 assert.deepEqual(G.matchingIndices(features,0,true),[0,1]);
 assert.deepEqual(G.matchingIndices(features,0,true,new Set([0,1])),[0]);
 assert.deepEqual(G.matchingIndices(features,0,false),[0]);
 assert.deepEqual(G.matchingIndices(features,1,true,new Set([0])),[1]);
 assert.deepEqual(G.matchingIndices(features,-1,true),[]);
});

# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
"""Local calibration geometry and durable fit profiles. No Orca API calls."""
import json
import math
import os
import uuid
from pathlib import Path
import numpy as np
from core import FitFixError, prepare_mesh, VERSION


def atomic_json(path, data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('x',encoding='utf-8') as stream:
            json.dump(data,stream,ensure_ascii=False,allow_nan=False,indent=2)
            stream.write('\n')
        os.replace(temporary,path)
    finally:
        temporary.unlink(missing_ok=True)


def fit_number(value, low, high, label):
    try: value=float(value)
    except (TypeError,ValueError):raise FitFixError(label+' must be a number.') from None
    if not math.isfinite(value) or not low<=value<=high:
        raise FitFixError(f'{label} must be between {low:g} and {high:g} mm.')
    return value


def profile_context(raw):
    result={}
    for key in ('printer','material'):
        value=raw.get(key)
        if not isinstance(value,str) or not value.strip() or len(value.strip())>100:
            raise FitFixError('Enter a printer and material name (up to 100 characters each).')
        result[key]=value.strip()
    result['nozzle']=fit_number(raw.get('nozzle',.4),.1,2,'Nozzle size')
    return result


def validated_fit(raw):
    offset=fit_number(raw.get('offset',0),-2,2,'Printer offset')
    pairs={}
    for kind in ('magnet','insert'):
        pair=raw.get('clearance',{}).get(kind,{})
        pairs[kind]={'diameter':fit_number(pair.get('diameter',.2 if kind=='magnet' else 0),-2,5,'Diameter clearance'),
                     'depth':fit_number(pair.get('depth',.2 if kind=='magnet' else 0),-2,5,'Depth clearance')}
    return {'offset':offset,'clearance':pairs}


def profile_updates(data, context, fit):
    context=profile_context(context);fit=validated_fit(fit)
    profiles=[p for p in data.get('fit_profiles',[]) if isinstance(p,dict)]
    key=lambda p:(p.get('printer','').casefold(),p.get('material','').casefold(),p.get('nozzle'))
    identity=key(context)
    previous=next((p for p in profiles if key(p)==identity),None)
    profile={**context,**fit,'id':previous['id'] if previous else uuid.uuid4().hex}
    profiles=[p for p in profiles if key(p)!=identity]
    if len(profiles)>=64:raise FitFixError('The 64 fit profiles are full. Update an existing printer/material profile.')
    profiles.append(profile)
    updates={'fit_profiles':profiles,'active_profile':profile['id'],'last_fit_context':context,'diameter_offset_mm':fit['offset']}
    for kind,pair in fit['clearance'].items():
        updates[kind+'_clearance_diameter_mm']=pair['diameter']
        updates[kind+'_clearance_depth_mm']=pair['depth']
    return updates,profile


def calibration_mesh(raw):
    """Five connected pockets, marked with one to five raised bars.

    The front label strip and pocket cells share matching boundary vertices.
    No overlapping label solids or internal joining faces are retained.
    """
    context=profile_context(raw)
    fit=validated_fit(raw)
    kind=raw.get('kind','magnet')
    if kind not in ('magnet','insert'):raise FitFixError('Choose magnets or inserts.')
    diameter=fit_number(raw.get('diameter',6),1,30,'Hardware diameter')
    depth=fit_number(raw.get('depth',3),.25,20,'Hardware depth')
    step=fit_number(raw.get('step',.1),.01,.5,'Sample step')
    clearance=fit['clearance'][kind]
    values=[clearance['diameter']+(i-2)*step for i in range(5)]
    if min(values)<-2 or max(values)>5:raise FitFixError('Keep all five sample clearances between -2 and 5 mm.')
    diameters=[diameter+c+fit['offset'] for c in values]
    pocket_depth=depth+clearance['depth']
    if min(diameters)<.5 or pocket_depth<.25:raise FitFixError('The offset and clearance make a sample too small. Use at least Ø 0.5 mm and 0.25 mm depth.')
    width=max(18.,max(diameters)+8.);half=width/2;height=max(4.,pocket_depth+2.)
    n=24
    edge=np.linspace(-half,half,n+1)
    outer=np.array([(x,-half) for x in edge[:-1]]+[(half,y) for y in edge[:-1]]+
                   [(x,half) for x in edge[:0:-1]]+[(-half,y) for y in edge[:0:-1]])
    direction=outer/np.linalg.norm(outer,axis=1)[:,None];count=len(outer)
    vertices=[];faces=[]
    def quad(a,b,c,d):faces.extend(((a,b,c),(a,c,d)))
    for cell,d in enumerate(diameters):
        shift=(cell-2)*width;start=len(vertices);inner=direction*d/2;floor=height-pocket_depth
        for ring,z in ((outer,0),(outer,height),(inner,floor),(inner,height)):
            vertices.extend((x+shift,y,z) for x,y in ring)
        bottom=len(vertices);vertices.append((shift,0,0));fc=len(vertices);vertices.append((shift,0,floor))
        for i in range(count):
            j=(i+1)%count
            if i>=n:quad(start+i,start+j,start+count+j,start+count+i)
            quad(start+count+i,start+count+j,start+3*count+j,start+3*count+i)
            quad(start+2*count+i,start+3*count+i,start+3*count+j,start+2*count+j)
            faces.extend(((bottom,start+j,start+i),(fc,start+2*count+i,start+2*count+j)))
        # Three rows of strip cells. Raised bars occupy the middle row only.
        ys=[-half-3,-half-2.5,-half-.5,-half]
        levels=np.full((3,n),height)
        for k in range(cell+1):levels[1,2+3*k]=height+.6
        def point(x,y,z):
            vertices.append((x+shift,y,z));return len(vertices)-1
        def surface(coords):
            ids=[point(*p) for p in coords];quad(*ids)
        for y in range(3):
            for x in range(n):
                x0,x1=edge[x:x+2];y0,y1=ys[y:y+2];h=levels[y,x]
                surface([(x0,y0,h),(x1,y0,h),(x1,y1,h),(x0,y1,h)])
                surface([(x0,y1,0),(x1,y1,0),(x1,y0,0),(x0,y0,0)])
                # Only a higher cell supplies each step wall; boundary walls stop at the pocket seam.
                for dx,dy,corners in ((0,-1,[(x0,y0),(x1,y0)]),(1,0,[(x1,y0),(x1,y1)]),
                                      (0,1,[(x1,y1),(x0,y1)]),(-1,0,[(x0,y1),(x0,y0)])):
                    xx,yy=x+dx,y+dy
                    if yy==3:continue
                    low=levels[yy,xx] if 0<=xx<n and 0<=yy<3 else 0.
                    if h>low:
                        (a,b),(c,e)=corners
                        surface([(a,b,low),(c,e,low),(c,e,h),(a,b,h)])
    v=np.round(np.array(vertices),10);f=np.array(faces,dtype=np.int64)
    for plane in ((i-2.5)*width for i in range(1,5)):
        f=f[~np.all(np.abs(v[f,0]-plane)<1e-8,axis=1)]
    mesh=prepare_mesh(v,f)
    report={'type':'fit_calibration','version':VERSION,'id':uuid.uuid4().hex,'context':context,'fit':fit,'kind':kind,
            'hardware_diameter':diameter,'hardware_depth':depth,'step':step,
            'pocket_depth':pocket_depth,'size_mm':np.ptp(mesh['v'],axis=0).tolist(),
            'labels':'Count the raised bars: one bar is sample 1, five bars is sample 5.',
            'depth_note':'Depth is held constant; this coupon calibrates diameter fit only.',
            'samples':[{'number':i+1,'diameter':d,'diameter_clearance':values[i],'depth_clearance':clearance['depth']} for i,d in enumerate(diameters)]}
    return mesh['v'],mesh['f'],report

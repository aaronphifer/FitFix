# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
# This adapter is combined with the geometry core and HTML by build.py.
import json
import math
import threading
from pathlib import Path
import orca


def object_reason(obj):
    if obj.volume_count()!=1 or obj.instance_count()!=1:
        return 'needs one part and one instance'
    vol=obj.volume(0)
    if not vol.is_model_part():
        return 'not a printable part'
    if vol.facets_count()>MAX_FACES:
        return f'over {MAX_FACES:,} triangles'
    for name in ['is_fdm_support_painted','is_seam_painted','is_mm_painted','is_fuzzy_skin_painted']:
        method=getattr(vol,name,None)
        if method and method():
            return 'has painting; use an unpainted copy'
    try:
        uniform_scale(np.asarray(obj.instance(0).matrix()) @ np.asarray(vol.matrix()))
    except FitFixError:
        return 'nonuniform scaling'
    return ''


def find_object(object_id):
    for obj in orca.host.model().objects():
        if str(obj.id())==str(object_id):return obj
    raise FitFixError('The source object is no longer on the plate. Refresh and scan again.')


_REPORT_SCALE_KEYS = ('old_diameter','target_diameter','diameter_change','old_depth','target_depth','depth_change',
                       'sampled_wall_clearance','sampled_floor_clearance')


def scale_report(report, scale):
    shown=dict(report)
    for key in _REPORT_SCALE_KEYS:
        if shown.get(key) is not None:shown[key]*=scale
    return shown


def printer_offset_path(folder):
    return Path(folder).parent/'fitfix-printer.json'


def _read_fit_file(folder):
    if folder is None:return {}
    try:data=json.loads(printer_offset_path(folder).read_text())
    except (OSError,ValueError,TypeError,json.JSONDecodeError):return {}
    return data if isinstance(data,dict) else {}


def read_printer_offset(folder):
    try:value=float(_read_fit_file(folder).get('diameter_offset_mm',0))
    except (TypeError,ValueError):return 0.
    if not math.isfinite(value) or abs(value)>2:return 0.
    return value


_CLEARANCE_FIELDS={'magnet':('magnet_clearance_diameter_mm','magnet_clearance_depth_mm'),
                   'insert':('insert_clearance_diameter_mm','insert_clearance_depth_mm')}


def _clearance_value(raw):
    try:value=float(raw)
    except (TypeError,ValueError):return None
    if not math.isfinite(value) or value<-2 or value>5:return None
    return value


def read_saved_clearance(folder):
    data=_read_fit_file(folder)
    saved={}
    for kind,(diameter_key,depth_key) in _CLEARANCE_FIELDS.items():
        diameter,depth=_clearance_value(data.get(diameter_key)),_clearance_value(data.get(depth_key))
        if diameter is None or depth is None:continue
        saved[kind]={'diameter':diameter,'depth':depth}
    return saved


def merge_fit_file(folder, updates):
    path=printer_offset_path(folder)
    data=_read_fit_file(folder)
    data.update(updates)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path,data)


def snapshot_object(object_id):
    obj=find_object(object_id)
    reason=object_reason(obj)
    if reason:raise FitFixError('Unsupported object: '+reason)
    vol=obj.volume(0)
    mesh=vol.mesh()
    v=np.array(mesh.vertices(),dtype=np.float64,copy=True)
    f=np.array(mesh.triangles(),dtype=np.int64,copy=True)
    matrix=np.array(obj.instance(0).matrix()) @ np.array(vol.matrix())
    return {'v':v,'f':f,'matrix':matrix,'scale':uniform_scale(matrix),
            'id':str(obj.id()),'volume_id':str(vol.id()),'name':obj.name or 'part',
            'fingerprint':fingerprint(v,f,matrix)}


class FitFixCapability(orca.script.ScriptPluginCapabilityBase):
    def __init__(self):
        super().__init__()
        self.panel=None
        self.export_folder=None
        self.exports=None
        self.snapshot=None
        self.mesh=None
        self.features=[]
        self.proposed=None
        self.report=None
        self.busy=False
        self.generation=0
        self.lock=threading.Lock()

    def get_name(self):return 'FitFix — resize circular holes'

    def execute(self):
        if self.panel is not None and self.panel.is_open():
            self.panel.show()
            return orca.ExecutionResult.success('FitFix is open.')
        # execute() carries Orca's audited plugin identity. Later HTML messages do not.
        # Resolve the host-owned storage path here, then pass only a Path to exporters.
        self.export_folder=Path(orca.host.plugin.storage())/'fitfix_exports'
        self.panel=orca.host.ui.create_window(html=PAGE,title='FitFix · circular hole adjustments',
                  width=1040,height=880,on_message=self.on_message,on_close=self.on_close)
        return orca.ExecutionResult.success('FitFix opened. Your original part is preserved.')

    def on_close(self):
        with self.lock:
            self.panel=None
            self.export_folder=None
            self.exports=None
            self.generation+=1
            self.busy=False
            self.snapshot=None
            self.mesh=None
            self.features=[]
            self.proposed=None
            self.report=None

    def post(self,data):
        if self.panel is not None:self.panel.post(data)

    def run_worker(self,command,operation):
        self.busy=True
        generation=self.generation
        panel=self.panel
        def work():
            try:
                reply,updates=operation()
                with self.lock:
                    current=self.generation==generation and self.panel is panel
                    if current:
                        for key,value in updates.items():setattr(self,key,value)
                        self.busy=False
                if current:panel.post({'command':command,**reply})
            except Exception as error:
                with self.lock:
                    current=self.generation==generation and self.panel is panel
                    if current:
                        if command in ('scan','preview','export'):self.proposed=None;self.report=None
                        self.busy=False
                if current:panel.post({'command':command,'error':str(error)})
        try:
            threading.Thread(target=work,name='FitFix worker',daemon=True).start()
        except Exception:
            self.busy=False
            raise

    def check_source(self):
        if self.snapshot is None:raise FitFixError('Scan a part first.')
        fresh=snapshot_object(self.snapshot['id'])
        if fresh['volume_id']!=self.snapshot['volume_id'] or fresh['fingerprint']!=self.snapshot['fingerprint']:
            self.proposed=None
            self.report=None
            raise FitFixError('The part or its placement changed after the scan. Scan it again before exporting.')

    def fit_state(self):
        data=_read_fit_file(self.export_folder)
        return {'profiles':data.get('fit_profiles',[]),'active_profile':data.get('active_profile'),
                'coupons':data.get('calibration_history',[]),'context':data.get('last_fit_context')}

    def saved_coupon(self, identity):
        if self.export_folder is None:raise FitFixError('Close and reopen FitFix first.')
        data=_read_fit_file(self.export_folder)
        coupon=next((c for c in data.get('calibration_history',[]) if c.get('id')==identity),None)
        if coupon is None:raise FitFixError('Choose a saved calibration coupon.')
        return coupon

    def on_message(self,message):
        if not isinstance(message,dict):return
        command=message.get('command')
        try:
            if self.busy:
                self.post({'command':command,'error':'FitFix is still working. Please wait.'})
                return
            if command=='objects':
                self.snapshot=None;self.mesh=None;self.features=[];self.proposed=None;self.report=None;self.exports=None
                objects=[{'id':str(o.id()),'name':o.name or '(unnamed)','reason':object_reason(o)} for o in orca.host.model().objects()]
                self.post({'command':'objects','objects':objects,'send_available':model_send_available(),
                           'printer_offset':read_printer_offset(self.export_folder),
                           'clearance':read_saved_clearance(self.export_folder),'presets':PRESETS,**self.fit_state()})
            elif command=='scan':
                self.snapshot=None;self.mesh=None;self.features=[];self.proposed=None;self.report=None;self.exports=None
                snap=snapshot_object(message.get('object_id'))
                def scan():
                    mesh=prepare_mesh(snap['v'],snap['f'])
                    features=detect_features(mesh)
                    payload=[]
                    for feature in features:
                        scale=snap['scale'];axis=feature['axis'];uv=feature['uv']
                        center=np.zeros(3);center[uv]=feature['center'];center[axis]=(feature['low']+feature['high'])/2
                        try:room=feature_room(mesh,feature)
                        except FitFixError:room={'wall_clearance':None,'floor_remaining':None}
                        def world(value):
                            return None if value is None else value*scale
                        payload.append({'axis':'XYZ'[axis],'diameter':feature['radius']*2*scale,
                             'depth':(feature['high']-feature['low'])*scale,
                             'pocket':feature.get('floor_end') is not None,
                             'wall_clearance':world(room['wall_clearance']),
                             'floor_remaining':world(room['floor_remaining']),
                             'center':(center*scale).tolist(),
                             'index':len(payload)})
                    view=view_mesh_payload(mesh,snap,features)
                    return {'features':payload,'mesh':view,'presets':PRESETS},{'snapshot':snap,'mesh':mesh,'features':features}
                self.run_worker('scan',scan)
            elif command=='preview':
                self.check_source()
                raw_edits=message.get('edits')
                if raw_edits is None:
                    raw_edits=[{'feature':message.get('feature'),'diameter':message.get('diameter'),'depth':message.get('depth')}]
                if not isinstance(raw_edits,list) or not raw_edits or len(raw_edits)>64:
                    raise FitFixError('Choose a detected opening.')
                scale=self.snapshot['scale']
                edits=[];seen=set()
                for item in raw_edits:
                    if not isinstance(item,dict):raise FitFixError('Choose a detected opening.')
                    index=int(item.get('feature',-1))
                    if not 0<=index<len(self.features) or index in seen:raise FitFixError('Choose a detected opening.')
                    seen.add(index)
                    raw_depth=item.get('depth')
                    edits.append({'feature':self.features[index],'index':index,
                                  'target_diameter':float(item.get('diameter'))/scale,
                                  'target_depth':None if raw_depth is None else float(raw_depth)/scale})
                self.proposed=None;self.report=None;self.exports=None
                mesh=self.mesh;snap=self.snapshot
                def preview():
                    try:
                        v,report=resize_features(mesh,edits,minimum_wall=.25/scale)
                    except FitFixError as error:
                        text=describe_bounds(getattr(error,'bounds',None),scale) or str(error)
                        raise FitFixError(text) from None
                    skips=[{'feature':item['feature'],
                            'error':describe_bounds(item.get('bounds'),scale) or item['error']}
                           for item in report['skipped']]
                    report={**report,'skipped':skips}
                    saved={**report,'source_fingerprint':snap['fingerprint'],'source_object':snap['name']}
                    shown={'changes':[scale_report(change,scale) for change in report['changes']],
                           'skipped':skips,'unchanged_openings':report['unchanged_openings'],
                           'changed_vertices':report['changed_vertices'],'affected_triangles':report['affected_triangles'],
                           'unchanged_vertices_exact':report['unchanged_vertices_exact']}
                    if len(shown['changes'])==1:shown.update(shown['changes'][0])
                    view=view_proposed_payload(v,mesh['f'],snap)
                    return {'report':shown,'mesh':view},{'proposed':v,'report':saved}
                self.run_worker('preview',preview)
            elif command=='offset':
                if self.export_folder is None:raise FitFixError('Close and reopen FitFix before saving the printer offset.')
                value=float(message.get('diameter_offset'))
                if not math.isfinite(value) or abs(value)>2:
                    raise FitFixError('Printer offset must be between -2 and 2 mm.')
                merge_fit_file(self.export_folder,{'diameter_offset_mm':value,'active_profile':None})
                self.post({'command':'offset','diameter_offset':value})
            elif command=='clearance':
                if self.export_folder is None:raise FitFixError('Close and reopen FitFix before saving clearance.')
                kind=message.get('kind')
                if kind not in _CLEARANCE_FIELDS:raise FitFixError('Choose a magnet or insert clearance to save.')
                diameter,depth=_clearance_value(message.get('diameter')),_clearance_value(message.get('depth'))
                if diameter is None or depth is None:raise FitFixError('Clearance must be between -2 and 5 mm.')
                diameter_key,depth_key=_CLEARANCE_FIELDS[kind]
                merge_fit_file(self.export_folder,{diameter_key:diameter,depth_key:depth,'active_profile':None})
                self.post({'command':'clearance','kind':kind,'diameter':diameter,'depth':depth})
            elif command in ('profile_save','profile_load'):
                if self.export_folder is None:raise FitFixError('Close and reopen FitFix first.')
                data=_read_fit_file(self.export_folder)
                raw=message
                if command=='profile_load':
                    raw=next((p for p in data.get('fit_profiles',[]) if p.get('id')==message.get('id')),None)
                    if raw is None:raise FitFixError('Choose a saved fit profile.')
                updates,profile=profile_updates(data,raw,raw)
                merge_fit_file(self.export_folder,updates)
                self.post({'command':command,'profile':profile,**self.fit_state()})
            elif command=='coupon_generate':
                if self.export_folder is None:raise FitFixError('Close and reopen FitFix first.')
                raw=dict(message);folder=self.export_folder
                def coupon_generate():
                    v,f,report=calibration_mesh(raw)
                    paths=export_result(folder,'FitFix_calibration',v,f,report)
                    coupon={**report,'paths':paths}
                    data=_read_fit_file(folder)
                    history=[c for c in data.get('calibration_history',[]) if isinstance(c,dict)]
                    merge_fit_file(folder,{'calibration_history':(history+[coupon])[-10:]})
                    return {'coupon':coupon,**self.fit_state()},{}
                self.run_worker(command,coupon_generate)
            elif command=='coupon_apply':
                coupon=self.saved_coupon(message.get('id'))
                number=message.get('number')
                if type(number) is not int or not 1<=number<=5:raise FitFixError('Choose the sample that fits best, from 1 to 5.')
                data=_read_fit_file(self.export_folder)
                context=profile_context(coupon['context'])
                existing=next((p for p in data.get('fit_profiles',[]) if
                    p.get('printer','').casefold()==context['printer'].casefold() and
                    p.get('material','').casefold()==context['material'].casefold() and
                    p.get('nozzle')==context['nozzle']),None)
                fit=validated_fit(existing or coupon['fit'])
                # The tested offset belongs to this coupon; preserve the other
                # hardware kind's latest clearance for this same profile.
                fit['offset']=coupon['fit']['offset']
                row=coupon['samples'][number-1]
                fit['clearance'][coupon['kind']]={'diameter':row['diameter_clearance'],'depth':row['depth_clearance']}
                updates,profile=profile_updates(data,context,fit)
                merge_fit_file(self.export_folder,updates)
                self.post({'command':command,'profile':profile,'number':number,**self.fit_state()})
            elif command=='coupon_send':
                coupon=self.saved_coupon(message.get('id'))
                path=Path(coupon['paths']['stl']).resolve()
                if path.parent!=self.export_folder.resolve():raise FitFixError('The coupon is outside the FitFix export folder.')
                def send_coupon():return send_model_to_this_orca(path),{}
                self.run_worker(command,send_coupon)
            elif command=='export':
                self.check_source()
                if self.proposed is None or self.report is None:raise FitFixError('Preview a valid change before exporting.')
                if self.export_folder is None:raise FitFixError('Close and reopen FitFix before exporting.')
                folder=self.export_folder
                snapshot=self.snapshot;report=dict(self.report);proposed=self.proposed.copy();faces=self.mesh['f'].copy()
                def export():
                    v,f=world_mesh(proposed,faces,snapshot['matrix'])
                    report['local_to_world']=snapshot['matrix'].tolist()
                    scale=snapshot['scale']
                    if report.get('changes'):
                        report['openings_world_mm']=[{'feature':change.get('feature'),
                            'diameter_before':change['old_diameter']*scale,'diameter_after':change['target_diameter']*scale,
                            'depth_before':change['old_depth']*scale,'depth_after':change['target_depth']*scale}
                            for change in report['changes']]
                    if report.get('old_diameter') is not None:
                        report['diameter_world_mm']={'before':report['old_diameter']*scale,'after':report['target_diameter']*scale}
                    report['volume_world_mm3']={'before':report['before_volume']*scale**3,
                                              'after':report['after_volume']*scale**3}
                    report['limitations']='Sampled clearance, not a full intersection or structural check. Geometry only; original unchanged.'
                    paths=export_result(folder,snapshot['name'],v,f,report)
                    return {'paths':paths},{'exports':paths}
                self.run_worker('export',export)
            elif command=='send':
                if not self.exports or self.export_folder is None:raise FitFixError('Save a corrected copy before sending it to Orca.')
                path=Path(self.exports['stl']).resolve()
                if path.parent!=self.export_folder.resolve():raise FitFixError('The generated model is outside the FitFix export folder.')
                def deliver():return send_model_to_this_orca(path),{}
                self.run_worker('send',deliver)
        except Exception as error:
            self.post({'command':command,'error':str(error)})


@orca.plugin
class FitFixPlugin(orca.base):
    def register_capabilities(self):
        orca.register_capability(FitFixCapability)

# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
# This adapter is combined with the geometry core and HTML by build.py.
import json
import math
import sys
import threading
from pathlib import Path
import orca


def _preload_lazy_modules():
    # np.unique imports numpy.ma lazily. Import it at load instead of on a worker, and
    # without writing .pyc files: Orca audits that cache write as an open with no path
    # and, off its main thread, denies it and posts a confusing permission prompt.
    previous=sys.dont_write_bytecode
    sys.dont_write_bytecode=True
    try:
        import numpy.ma  # noqa: F401
    except Exception:
        pass
    finally:
        sys.dont_write_bytecode=previous


_preload_lazy_modules()


def object_reason(obj):
    if obj.volume_count()!=1 or obj.instance_count()!=1:
        return 'select a single printable part with one instance'
    vol=obj.volume(0)
    if not vol.is_model_part():
        return 'not a printable part'
    if vol.facets_count()>MAX_FACES:
        return f'over {MAX_FACES:,} triangles. Try simplifying a copy and scanning it again'
    for name in ['is_fdm_support_painted','is_seam_painted','is_mm_painted','is_fuzzy_skin_painted']:
        method=getattr(vol,name,None)
        if method and method():
            return 'has painting; use an unpainted copy'
    try:
        uniform_scale(np.asarray(obj.instance(0).matrix()) @ np.asarray(vol.matrix()))
    except FitFixError:
        return 'nonuniform scaling. Apply the scale to a copy before editing'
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


_CLEARANCE_FIELDS={kind:(kind+'_clearance_diameter_mm',kind+'_clearance_depth_mm') for kind in FIT_KINDS}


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


def _first_number(value):
    if isinstance(value,(list,tuple)):value=value[0] if value else None
    if isinstance(value,str):value=value.replace(';',',').split(',')[0]
    try:value=float(value)
    except (TypeError,ValueError):return None
    return value if math.isfinite(value) and .1<=value<=2 else None


def current_setup():
    """Printer, first filament and nozzle selected in Orca, for naming fit profiles.

    Read-only and best effort: any missing API or value just leaves a blank.
    Call on the UI thread (a host message), never from a worker.
    """
    try:bundle=orca.host.preset_bundle()
    except Exception:return None
    setup={}
    try:setup['printer']=str(bundle.printers.selected_preset_name() or '').strip()[:100]
    except Exception:setup['printer']=''
    try:
        names=bundle.current_filament_preset_names()
        setup['material']=str(names[0] if names else '').strip()[:100]
    except Exception:setup['material']=''
    try:setup['nozzle']=_first_number(bundle.full_config_value('nozzle_diameter'))
    except Exception:setup['nozzle']=None
    return setup if setup['printer'] or setup['material'] else None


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


NO_STORAGE=('FitFix could not open its settings folder. Restart OrcaSlicer, '
            'or reopen FitFix from File > Plugins.')


def resolve_export_folder():
    # Orca audits plugin identity only inside host callbacks (execute, on_load,
    # get_ui). Later HTML messages are not audited, so resolve the host-owned
    # storage path in a callback and pass only a Path to exporters.
    return Path(orca.host.plugin.storage())/'fitfix_exports'


class FitFixSession:
    """State and message handling shared by the Run window and the FitFix tab.

    Subclasses own the page and set ``self.sink`` to a callable that delivers a
    reply to it. Replies from a worker are dropped if the page was replaced or
    closed (``generation``/``sink`` changed) while it ran.
    """

    def _init_session(self):
        self.sink=None
        self.export_folder=None
        self.lock=threading.Lock()
        self.generation=0
        self._reset_session()

    def _reset_session(self):
        self.exports=None
        self.busy=False
        self.snapshot=None
        self.mesh=None
        self.features=[]
        self.proposed=None
        self.report=None

    def post(self,data):
        sink=self.sink
        if sink is not None:sink(data)

    def run_worker(self,command,operation):
        self.busy=True
        generation=self.generation
        sink=self.sink
        def work():
            try:
                reply,updates=operation()
                with self.lock:
                    current=self.generation==generation and self.sink is sink
                    if current:
                        # Only current, clean scans may consume the introduction.
                        # Use the already-resolved path, never call host APIs here.
                        if command=='scan' and reply.get('features') and not reply.get('skipped') and not reply.get('error'):
                            reply['show_pro_introduction']=claim_introduction(self.export_folder)
                        for key,value in updates.items():setattr(self,key,value)
                        self.busy=False
                if current:sink({'command':command,**reply})
            except Exception as error:
                with self.lock:
                    current=self.generation==generation and self.sink is sink
                    if current:
                        if command in ('scan','preview','export'):self.proposed=None;self.report=None
                        self.busy=False
                if current:sink({'command':command,'error':str(error)})
        try:
            threading.Thread(target=work,name='FitFix worker',daemon=True).start()
        except Exception:
            self.busy=False
            raise

    def _run_send(self,command,operation,channel):
        try:
            self.run_worker(command,operation)
        except Exception:
            if channel is not None:channel.close()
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
        if self.export_folder is None:raise FitFixError(NO_STORAGE)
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
                           'setup':current_setup(),
                           'printer_offset':read_printer_offset(self.export_folder),
                           'clearance':read_saved_clearance(self.export_folder),'presets':PRESETS,**self.fit_state()})
            elif command=='scan':
                self.snapshot=None;self.mesh=None;self.features=[];self.proposed=None;self.report=None;self.exports=None
                snap=snapshot_object(message.get('object_id'))
                def scan():
                    mesh=prepare_mesh(snap['v'],snap['f'])
                    misses=[]
                    features=detect_features(mesh,misses)
                    payload=[]
                    for feature in features:
                        scale=snap['scale'];axis=feature['axis'];uv=feature['uv']
                        center=np.zeros(3);center[uv]=feature['center'];center[axis]=(feature['low']+feature['high'])/2
                        try:room=feature_room(mesh,feature)
                        except FitFixError:room={'wall_clearance':None,'floor_remaining':None}
                        def world(value):
                            return None if value is None else value*scale
                        payload.append({'axis':'XYZ'[axis],
                             # Fit diameter: the largest round part that fits (a polygon's flats).
                             'diameter':fit_radius(feature)*2*scale,
                             'corner_diameter':feature['radius']*2*scale,
                             'sides':feature.get('sides'),
                             'faceted':bool(feature.get('sides')) and fit_radius(feature)<feature['radius'],
                             'depth':feature_depth(feature)*scale,
                             'pocket':feature.get('floor_end') is not None,
                             'wall_clearance':world(room['wall_clearance']),
                             'floor_remaining':world(room['floor_remaining']),
                             'center':(center*scale).tolist(),
                             'index':len(payload)})
                    view=view_mesh_payload(mesh,snap,features)
                    skipped=[{'reason':m['reason'],'text':SKIP_REASONS.get(m['reason'],m['reason']),
                              'axis':'XYZ'[m['axis']],'diameter':m['diameter']*snap['scale']} for m in misses]
                    return ({'features':payload,'skipped':skipped,'mesh':view,'presets':PRESETS},
                            {'snapshot':snap,'mesh':mesh,'features':features})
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
                if self.export_folder is None:raise FitFixError(NO_STORAGE)
                value=float(message.get('diameter_offset'))
                if not math.isfinite(value) or abs(value)>2:
                    raise FitFixError('Printer offset must be between -2 and 2 mm.')
                merge_fit_file(self.export_folder,{'diameter_offset_mm':value,'active_profile':None})
                self.post({'command':'offset','diameter_offset':value})
            elif command=='clearance':
                if self.export_folder is None:raise FitFixError(NO_STORAGE)
                kind=message.get('kind')
                if kind not in _CLEARANCE_FIELDS:raise FitFixError('Choose a magnet or insert clearance to save.')
                diameter,depth=_clearance_value(message.get('diameter')),_clearance_value(message.get('depth'))
                if diameter is None or depth is None:raise FitFixError('Clearance must be between -2 and 5 mm.')
                diameter_key,depth_key=_CLEARANCE_FIELDS[kind]
                merge_fit_file(self.export_folder,{diameter_key:diameter,depth_key:depth,'active_profile':None})
                self.post({'command':'clearance','kind':kind,'diameter':diameter,'depth':depth})
            elif command in ('profile_save','profile_load'):
                if self.export_folder is None:raise FitFixError(NO_STORAGE)
                data=_read_fit_file(self.export_folder)
                raw=message
                if command=='profile_load':
                    raw=next((p for p in data.get('fit_profiles',[]) if p.get('id')==message.get('id')),None)
                    if raw is None:raise FitFixError('Choose a saved fit profile.')
                updates,profile=profile_updates(data,raw,raw)
                merge_fit_file(self.export_folder,updates)
                self.post({'command':command,'profile':profile,**self.fit_state()})
            elif command=='coupon_generate':
                if self.export_folder is None:raise FitFixError(NO_STORAGE)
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
                channel=open_send_channel()  # Here, where Orca can ask for permission inline.
                def send_coupon():return send_model_to_this_orca(path,channel),{}
                self._run_send(command,send_coupon,channel)
            elif command=='export':
                self.check_source()
                if self.proposed is None or self.report is None:raise FitFixError('Preview a valid change before exporting.')
                if self.export_folder is None:raise FitFixError(NO_STORAGE)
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
                channel=open_send_channel()  # Here, where Orca can ask for permission inline.
                def deliver():return send_model_to_this_orca(path,channel),{}
                self._run_send('send',deliver,channel)
        except Exception as error:
            self.post({'command':command,'error':str(error)})


class FitFixCapability(FitFixSession,orca.script.ScriptPluginCapabilityBase):
    """Plugins dialog > Run: opens FitFix in its own window."""

    def __init__(self):
        super().__init__()
        self._init_session()
        self.panel=None

    def get_name(self):return 'FitFix — resize circular holes'

    def execute(self):
        if self.panel is not None and self.panel.is_open():
            self.panel.show()
            return orca.ExecutionResult.success('FitFix is open.')
        self.export_folder=resolve_export_folder()
        prepare_introduction(self.export_folder)
        self.panel=orca.host.ui.create_window(html=PAGE,title='FitFix · circular hole adjustments',
                  width=1040,height=880,on_message=self.on_message,on_close=self.on_close)
        self.sink=self.panel.post
        return orca.ExecutionResult.success('FitFix opened. Your original part is preserved.')

    def on_close(self):
        with self.lock:
            self.panel=None
            self.sink=None
            self.export_folder=None
            self.generation+=1
            self._reset_session()


WELCOME_FILE='fitfix-welcome.json'
TAB_ICON_FILE='fitfix-tab-icon.svg'
# 20x20 line icon in the style of Orca's own tab icons: an insert above a holed part.
TAB_ICON_SVG='<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20"><path d="M1.5,12l7.776,3.888a.5.5,0,0,0,.448,0L17.5,12,9.724,8.112a.5.5,0,0,0-.448,0Z" style="fill:none;stroke:#fff;stroke-linecap:round;stroke-linejoin:round"/><path d="M1.5,12v2.5l7.776,3.888a.5.5,0,0,0,.448,0L17.5,14.5V12" style="fill:none;stroke:#fff;stroke-linecap:round;stroke-linejoin:round"/><ellipse cx="9.5" cy="12" rx="3" ry="1.5" style="fill:none;stroke:#fff"/><ellipse cx="9.5" cy="2.75" rx="2" ry="1" style="fill:none;stroke:#fff"/><path d="M7.5,2.75v3.5a2,1,0,0,0,4,0v-3.5" style="fill:none;stroke:#fff;stroke-linecap:round;stroke-linejoin:round"/></svg>'


INTRO_FILE='fitfix-pro-introduction.json'
_INTRO_ID='fitfix-pro-introduction'
_intro_lock=threading.Lock()


def _returning_installation(root):
    """The old welcome receipt is the only evidence of a pre-0.4.2 install."""
    try:
        welcome=json.loads((root/WELCOME_FILE).read_text(encoding='utf-8'))
        version=welcome.get('shown_version') if isinstance(welcome,dict) else None
        fields=version.split('.') if isinstance(version,str) else []
        if len(fields)!=3 or not all(x.isascii() and x.isdigit() for x in fields):
            return False
        return tuple(map(int,fields)) < (0,4,2)
    except (OSError,ValueError,RecursionError):
        return False


def prepare_introduction(folder):
    """Run before the free welcome is created. Never reset a saved decision."""
    if folder is None:return
    with _intro_lock:
        try:
            root=folder.parent
            marker=root/INTRO_FILE
            if marker.exists():return
            state='pending' if _returning_installation(root) else 'ineligible'
            atomic_json(marker,{'schema_version':1,'announcement_id':_INTRO_ID,
                                'first_seen_version':VERSION,'state':state})
        except (OSError,RuntimeError):
            pass  # Optional UI must not interfere with fitting or request permissions.


def claim_introduction(folder):
    """Consume once, before display, sharing plugin storage across both UI modes."""
    if folder is None:return False
    with _intro_lock:
        try:
            marker=folder.parent/INTRO_FILE
            data=json.loads(marker.read_text(encoding='utf-8'))
            if not (isinstance(data,dict) and data.get('schema_version')==1
                    and data.get('announcement_id')==_INTRO_ID and data.get('state')=='pending'
                    and isinstance(data.get('first_seen_version'),str)):
                return False
            atomic_json(marker,{**data,'state':'shown'})
            return True
        except (OSError,ValueError,RuntimeError):
            return False


def _pages_base():
    pages=getattr(orca,'pages',None)
    return getattr(pages,'PagesPluginCapabilityBase',None)


if _pages_base() is not None:
    class FitFixPage(FitFixSession,_pages_base()):
        """A FitFix tab in Orca's main window, next to Prepare / Preview."""

        def __init__(self):
            super().__init__()
            self._init_session()

        def get_name(self):return 'FitFix'

        def get_icon(self):
            # A single-file plugin has no bundled assets, so write the icon into
            # FitFix's own data folder (readable without a permission prompt).
            self._ensure_folder()
            if self.export_folder is None:return ''
            path=self.export_folder.parent/TAB_ICON_FILE
            try:
                if not path.is_file() or path.read_text()!=TAB_ICON_SVG:
                    path.parent.mkdir(parents=True,exist_ok=True)
                    tmp=path.with_suffix('.tmp');tmp.write_text(TAB_ICON_SVG);tmp.replace(path)
            except OSError:
                return ''
            return str(path)

        def _ensure_folder(self):
            if self.export_folder is None:
                try:self.export_folder=resolve_export_folder()
                except Exception:self.export_folder=None

        def on_load(self):
            self._ensure_folder()
            self.sink=self.post_message
            prepare_introduction(self.export_folder)
            self._welcome_once()

        def get_ui(self):
            self._ensure_folder()
            # The page is (re)built now; drop replies meant for an older page.
            with self.lock:
                self.generation+=1
                self._reset_session()
                self.sink=self.post_message
            return PAGE

        def on_unload(self):
            with self.lock:
                self.sink=None
                self.generation+=1
                self._reset_session()

        def _welcome_once(self):
            if self.export_folder is None:return
            marker=self.export_folder.parent/WELCOME_FILE
            if marker.exists():return
            try:
                ui=orca.host.ui
                ui.push_notification(ui.NotificationLevel.RegularNotificationLevel,
                    'FitFix is ready. Open the FitFix tab beside Prepare and Preview. Or choose Plugins from the main menu (File → Plugins on some builds).')
            except Exception:
                return  # Older hosts or an early load: skip the hint, never fail loading.
            try:atomic_json(marker,{'shown_version':VERSION})
            except OSError:pass


@orca.plugin
class FitFixPlugin(orca.base):
    def register_capabilities(self):
        orca.register_capability(FitFixCapability)
        if _pages_base() is not None:
            orca.register_capability(FitFixPage)

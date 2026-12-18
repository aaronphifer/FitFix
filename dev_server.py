# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
"""Local browser-only UI check using the real adapter with a mock Orca host.
Uses only generated fixture geometry; it never connects to the installed app.
"""
from types import SimpleNamespace
import sys
import argparse
import json
import time
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from test_fitfix import HostContractTests

parser=argparse.ArgumentParser()
parser.add_argument('--port',type=int,default=8771)
parser.add_argument('--two-holes',action='store_true')
parser.add_argument('--magnet',action='store_true')
parser.add_argument('--sides',action='store_true')
parser.add_argument('--coarse',action='store_true',help='8-sided through hole, like a low-resolution STL export')
parser.add_argument('--hex',action='store_true',help='M3 nut trap: 6-sided pocket, 5.5 mm across flats')
parser.add_argument('--chamfer',action='store_true',help='Tapered hole that FitFix skips with a reason')
parser.add_argument('--mock-send','--mock-windows-send',dest='mock_send',action='store_true',help='Show and test Send using a stub; never sends to a real application')
parser.add_argument('--stl',help='Use this STL file as the part (binary or ASCII)')
parser.add_argument('--empty',action='store_true',help='Show an empty plate')
parser.add_argument('--oversize',action='store_true',help='Show an unsupported part')
history=parser.add_mutually_exclusive_group()
history.add_argument('--returning',action='store_true',help='Simulate an existing 0.4.1 installation')
history.add_argument('--no-storage',action='store_true',help='Simulate unavailable settings storage')
args=parser.parse_args()
HostContractTests.setUpClass()
host=HostContractTests();host.setUp()
plugin=HostContractTests.plugin
# HostContractTests uses a disposable directory. Replay the first launch
# with the requested history, without touching any installed plugin.
if args.returning:
    (host.storage_root/plugin.INTRO_FILE).unlink(missing_ok=True)
    (host.storage_root/plugin.WELCOME_FILE).write_text(json.dumps({'shown_version':'0.4.1'}))
    plugin.prepare_introduction(host.cap.export_folder)
elif args.no_storage:
    host.cap.export_folder=None
if args.empty:host.orca.host.model=lambda:SimpleNamespace(objects=lambda:[])
if args.oversize:host.volume.facets_count=lambda:plugin.MAX_FACES+1
if args.two_holes:
    from fixtures import two_holes
    host.v,host.f=two_holes();host.obj.name='Two-hole test bracket'
if args.magnet:
    from fixtures import magnet_plate
    host.v,host.f=magnet_plate();host.obj.name='Magnet pocket plate'
if args.sides:
    from fixtures import two_faces
    host.v,host.f=two_faces();host.obj.name='Two-face pocket part'
if args.coarse:
    from fixtures import bracket
    host.v,host.f=bracket(hole=6.,segments=8);host.obj.name='Coarse 8-sided hole'
if args.hex:
    import math
    from fixtures import bracket
    host.v,host.f=bracket(hole=5.5/math.cos(math.pi/6),segments=6,pocket=True,floor=5.);host.obj.name='M3 nut trap'
if args.chamfer:
    from fixtures import staggered
    host.v,host.f=staggered(taper=.3);host.obj.name='Tapered hole'
if args.stl:
    import re
    import numpy as np
    data=Path(args.stl).read_bytes()
    count=int.from_bytes(data[80:84],'little') if len(data)>=84 else 0
    if count and len(data)==84+50*count:
        records=np.frombuffer(data,dtype=np.dtype([('n','<f4',3),('v','<f4',(3,3)),('a','<u2')]),count=count,offset=84)
        tri=np.array(records['v'],dtype=np.float64)
    else:
        tri=np.array(re.findall(r'vertex\s+(\S+)\s+(\S+)\s+(\S+)',data.decode('utf-8','replace')),dtype=np.float64).reshape(-1,3,3)
    host.v,inverse=np.unique(tri.reshape(-1,3),axis=0,return_inverse=True)
    host.f=inverse.reshape(-1,3);host.obj.name=Path(args.stl).stem
if args.mock_send:
    plugin.open_send_channel=lambda:None
    plugin.send_model_to_this_orca=lambda path,channel=None:{'requested':True,'mock':True}
cap=host.cap
bridge='''<script>window.orca={_handler:null,onMessage(fn){this._handler=fn;},postMessage(msg){fetch('/api',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(msg)}).then(r=>r.json()).then(reply=>window.orca._handler(reply)).catch(e=>window.orca._handler({error:String(e)}));}};</script>'''
page=plugin.PAGE.replace('<script>',bridge+'<script>',1).replace('PUBLIC BETA · '+plugin.VERSION,'DEMO FIXTURE · '+plugin.VERSION)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path!='/':self.send_error(404);return
        self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.end_headers();self.wfile.write(page.encode())
    def do_POST(self):
        if self.path!='/api':self.send_error(404);return
        size=int(self.headers.get('Content-Length','0'))
        if size>5000:self.send_error(413);return
        msg=json.loads(self.rfile.read(size))
        previous=len(cap.panel.messages);cap.on_message(msg)
        deadline=time.monotonic()+8
        while len(cap.panel.messages)==previous and time.monotonic()<deadline:time.sleep(.005)
        reply=cap.panel.messages[-1] if len(cap.panel.messages)>previous else {'error':'Test worker timeout'}
        if args.mock_send and reply.get('command')=='objects':reply={**reply,'send_available':True}
        self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps(reply).encode())
    def log_message(self,*args):pass


server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
print(f'FitFix fixture-only preview: http://127.0.0.1:{args.port}',flush=True)
server.serve_forever()

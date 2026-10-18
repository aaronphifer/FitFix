# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
"""Local browser-only UI check using the real adapter with a mock Orca host.
Uses only generated fixture geometry; it never connects to the installed app.
"""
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
parser.add_argument('--mock-send','--mock-windows-send',dest='mock_send',action='store_true',help='Show and test Send using a stub; never sends to a real application')
args=parser.parse_args()
HostContractTests.setUpClass()
host=HostContractTests();host.setUp()
if args.two_holes:
    from fixtures import two_holes
    host.v,host.f=two_holes();host.obj.name='Two-hole test bracket'
if args.magnet:
    from fixtures import magnet_plate
    host.v,host.f=magnet_plate();host.obj.name='Magnet pocket plate'
if args.sides:
    from fixtures import two_faces
    host.v,host.f=two_faces();host.obj.name='Two-face pocket part'
plugin=HostContractTests.plugin
if args.mock_send:
    plugin.send_model_to_this_orca=lambda path:{'requested':True,'mock':True}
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


print(f'FitFix fixture-only preview: http://127.0.0.1:{args.port}',flush=True)
ThreadingHTTPServer(('127.0.0.1',args.port),Handler).serve_forever()

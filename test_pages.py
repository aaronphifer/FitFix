# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
"""Host-contract tests for the FitFix main-window tab (orca.pages).

The orca doubles follow the documented Pages API: a capability subclass gets
post_message(data) from the host, and the host calls on_load(), get_ui() and
on_message(data). Build first: these load dist/fitfix_any.py.
"""
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
import types
import unittest
import sys
import numpy as np
from fixtures import bracket

DIST=Path(__file__).parent/'dist/fitfix_any.py'


def load_plugin(module_name, with_pages):
    registered=[]
    orca=types.ModuleType('orca')
    orca.script=types.SimpleNamespace(ScriptPluginCapabilityBase=object)
    orca.base=object;orca.plugin=lambda c:c;orca.register_capability=registered.append
    orca.ExecutionResult=types.SimpleNamespace(success=lambda *a:None)
    if with_pages:
        class PagesBase:
            def post_message(self,data):
                self.messages.append(data)
        orca.pages=types.SimpleNamespace(PagesPluginCapabilityBase=PagesBase)
    previous=sys.modules.get('orca')
    sys.modules['orca']=orca
    try:
        spec=importlib.util.spec_from_file_location(module_name,DIST)
        plugin=importlib.util.module_from_spec(spec);spec.loader.exec_module(plugin)
    finally:
        if previous is not None:sys.modules['orca']=previous
    plugin.FitFixPlugin().register_capabilities()
    return plugin,orca,registered


class RegistrationTests(unittest.TestCase):
    def test_tab_registers_only_when_the_host_supports_pages(self):
        plugin,_,registered=load_plugin('fitfix_pages_reg',True)
        self.assertEqual(registered,[plugin.FitFixCapability,plugin.FitFixPage])
        old,_,old_registered=load_plugin('fitfix_nopages_reg',False)
        self.assertEqual(old_registered,[old.FitFixCapability])
        self.assertFalse(hasattr(old,'FitFixPage'))


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plugin,cls.orca,_=load_plugin('fitfix_pages_test',True)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.v,self.f=bracket()
        mesh=types.SimpleNamespace(vertices=lambda:self.v,triangles=lambda:self.f)
        volume=types.SimpleNamespace(id=lambda:9,is_model_part=lambda:True,facets_count=lambda:len(self.f),
                 matrix=lambda:np.eye(4),mesh=lambda:mesh,
                 is_fdm_support_painted=lambda:False,is_seam_painted=lambda:False,
                 is_mm_painted=lambda:False,is_fuzzy_skin_painted=lambda:False)
        self.obj=types.SimpleNamespace(id=lambda:7,name='Demo bracket',volume_count=lambda:1,
                 instance_count=lambda:1,volume=lambda i:volume,
                 instance=lambda i:types.SimpleNamespace(matrix=lambda:np.eye(4)))
        self.in_callback=threading.local()
        self.storage_root=Path(self.temp.name)
        self.notifications=[]
        def storage():
            if not getattr(self.in_callback,'active',False):
                raise RuntimeError('plugin.storage() must be called from a plugin callback')
            return str(self.storage_root)
        def notify(level,text,hyper_text='',on_click=None):self.notifications.append((level,text))
        levels=types.SimpleNamespace(RegularNotificationLevel='regular')
        self.ui=types.SimpleNamespace(push_notification=notify,NotificationLevel=levels)
        self.orca.host=types.SimpleNamespace(model=lambda:types.SimpleNamespace(objects=lambda:[self.obj]),
                 plugin=types.SimpleNamespace(storage=storage),ui=self.ui)

    def tearDown(self):self.temp.cleanup()

    def callback(self,fn,*args):
        self.in_callback.active=True
        try:return fn(*args)
        finally:self.in_callback.active=False

    def new_page(self):
        page=self.plugin.FitFixPage();page.messages=[]
        self.callback(page.on_load)
        return page

    def request(self,page,message):
        count=len(page.messages)
        page.on_message(message)  # Not a host-audited callback.
        deadline=time.monotonic()+8
        while len(page.messages)==count and time.monotonic()<deadline:time.sleep(.005)
        self.assertGreater(len(page.messages),count,'no reply posted to the tab')
        return page.messages[-1]

    def test_tab_serves_the_panel_and_answers_through_post_message(self):
        page=self.new_page()
        self.assertEqual(page.get_name(),'FitFix')
        self.assertIs(self.callback(page.get_ui),self.plugin.PAGE)
        self.assertEqual(page.export_folder,self.storage_root/'fitfix_exports')
        objects=self.request(page,{'command':'objects'})
        self.assertEqual(objects['objects'][0]['name'],'Demo bracket')
        scan=self.request(page,{'command':'scan','object_id':'7'})
        self.assertNotIn('error',scan)
        self.assertEqual(len(scan['features']),1)

    def test_tab_saves_fit_settings_in_plugin_storage(self):
        page=self.new_page();self.callback(page.get_ui)
        reply=self.request(page,{'command':'offset','diameter_offset':.12})
        self.assertNotIn('error',reply)
        saved=json.loads(self.plugin.printer_offset_path(page.export_folder).read_text())
        self.assertAlmostEqual(saved['diameter_offset_mm'],.12)

    def test_tab_icon_is_written_to_plugin_storage(self):
        page=self.new_page()
        icon=Path(self.callback(page.get_icon))
        self.assertEqual(icon,self.storage_root/self.plugin.TAB_ICON_FILE)
        self.assertTrue(icon.read_text().startswith('<svg'))
        icon.write_text('stale')
        self.assertEqual(Path(self.callback(page.get_icon)).read_text(),self.plugin.TAB_ICON_SVG)

    def test_tab_icon_is_optional_when_storage_is_unavailable(self):
        page=self.plugin.FitFixPage();page.messages=[]
        self.assertEqual(page.get_icon(),'')  # Outside a callback: storage() raises.

    def test_welcome_notification_is_shown_once(self):
        self.new_page();self.new_page()
        self.assertEqual(len(self.notifications),1)
        self.assertIn('FitFix tab',self.notifications[0][1])
        self.assertTrue((self.storage_root/self.plugin.WELCOME_FILE).is_file())

    def scan(self,page):
        return self.request(page,{'command':'scan','object_id':'7'})

    def upgrade(self,version='0.4.1'):
        (self.storage_root/self.plugin.WELCOME_FILE).write_text(json.dumps({'shown_version':version}))

    def test_new_install_only_gets_the_free_welcome(self):
        page=self.new_page()
        self.assertFalse(self.scan(page).get('show_pro_introduction'))
        self.assertIn('File → Plugins',self.notifications[0][1])
        self.assertNotIn('Pro',self.notifications[0][1])
        self.assertFalse(self.scan(self.new_page()).get('show_pro_introduction'))
        marker=json.loads((self.storage_root/self.plugin.INTRO_FILE).read_text())
        self.assertEqual(marker['state'],'ineligible')

    def test_upgrade_claims_once_across_rebuild_reload_and_future_versions(self):
        from unittest.mock import patch
        self.upgrade('0.4.0')
        page=self.new_page()
        self.assertTrue(self.scan(page)['show_pro_introduction'])
        self.assertEqual(self.notifications,[])
        self.request(page,{'command':'objects'})
        self.assertFalse(self.scan(page).get('show_pro_introduction'))
        self.callback(page.get_ui)
        self.assertFalse(self.scan(page).get('show_pro_introduction'))
        with patch.object(self.plugin,'VERSION','0.5.1'):
            self.assertFalse(self.scan(self.new_page()).get('show_pro_introduction'))
        self.assertEqual(json.loads((self.storage_root/self.plugin.INTRO_FILE).read_text())['state'],'shown')

    def test_skip_and_failure_leave_returning_user_pending(self):
        from fixtures import staggered
        self.upgrade()
        page=self.new_page()
        self.v,self.f=staggered(taper=.3)
        miss=self.scan(page)
        self.assertTrue(miss['skipped'])
        self.assertFalse(miss.get('show_pro_introduction'))
        failure=self.request(page,{'command':'scan','object_id':'bad'})
        self.assertIn('error',failure)
        self.assertNotIn('FitFix Pro',failure['error'])
        self.assertNotIn('show_pro_introduction',failure)
        self.v,self.f=bracket()
        self.assertTrue(self.scan(page)['show_pro_introduction'])

    def test_no_intro_on_untrusted_history_or_bad_marker(self):
        for version in ('0.4.2','1.0.0','broken',None,'0.4.1-beta'):
            with self.subTest(version=version):
                self.upgrade(version)
                self.assertFalse(self.scan(self.new_page()).get('show_pro_introduction'))
                (self.storage_root/self.plugin.INTRO_FILE).unlink(missing_ok=True)
        self.upgrade()
        marker=self.storage_root/self.plugin.INTRO_FILE
        for text in ('{', '[]', '{"state":"pending"}', 'null'):
            marker.write_text(text)
            self.assertFalse(self.scan(self.new_page()).get('show_pro_introduction'))
            self.assertEqual(marker.read_text(),text)

    def test_unwritable_storage_does_not_block_scan_or_show_promotion(self):
        from unittest.mock import patch
        self.upgrade()
        page=self.new_page()
        with patch.object(self.plugin,'atomic_json',side_effect=PermissionError):
            result=self.scan(page)
            self.assertTrue(result['features'])
            self.assertFalse(result.get('show_pro_introduction'))
        self.assertFalse(self.plugin.claim_introduction(None))

    def test_legacy_window_and_tab_share_introduction(self):
        self.upgrade()
        replies=[]
        self.ui.create_window=lambda **kw:types.SimpleNamespace(post=replies.append)
        legacy=self.plugin.FitFixCapability()
        self.callback(legacy.execute)
        page=self.new_page()
        legacy.on_message({'command':'scan','object_id':'7'})
        deadline=time.monotonic()+5
        while not replies and time.monotonic()<deadline:time.sleep(.005)
        self.assertTrue(replies[0]['show_pro_introduction'])
        self.assertFalse(self.scan(page).get('show_pro_introduction'))

    def test_concurrent_claims_show_one_introduction(self):
        from concurrent.futures import ThreadPoolExecutor
        self.upgrade()
        page=self.new_page()
        with ThreadPoolExecutor(max_workers=6) as pool:
            claims=list(pool.map(self.plugin.claim_introduction,[page.export_folder]*12))
        self.assertEqual(sum(claims),1)

    def test_stale_scan_does_not_claim_introduction(self):
        self.upgrade()
        page=self.new_page()
        gate=threading.Event()
        def slow():
            gate.wait(2)
            return {'features':[{}],'skipped':[]},{}
        from unittest.mock import patch
        real_thread=threading.Thread
        threads=[]
        def tracked(**kwargs):
            threads.append(real_thread(**kwargs))
            return threads[-1]
        with patch.object(threading,'Thread',tracked):
            page.run_worker('scan',slow)
            self.callback(page.get_ui)
            gate.set()
            threads[0].join(3)
        self.assertEqual(page.messages,[])
        self.assertTrue(self.scan(page)['show_pro_introduction'])

    def test_notification_failure_never_breaks_loading(self):
        def broken(*a,**k):raise RuntimeError('UI not ready')
        self.ui.push_notification=broken
        page=self.new_page()
        self.assertFalse((self.storage_root/self.plugin.WELCOME_FILE).exists())
        self.assertIs(self.callback(page.get_ui),self.plugin.PAGE)

    def test_reply_for_a_rebuilt_page_is_dropped(self):
        page=self.new_page();self.callback(page.get_ui)
        gate=threading.Event();done=threading.Event()
        def slow():
            gate.wait(5);done.set()
            return {'late':True},{}
        page.run_worker('scan',slow)
        self.callback(page.get_ui)  # Orca rebuilt the tab while the worker ran.
        gate.set();done.wait(5);time.sleep(.05)
        self.assertFalse(any(m.get('late') for m in page.messages))
        self.assertFalse(page.busy)

    def test_storage_failure_on_load_does_not_break_the_tab(self):
        page=self.plugin.FitFixPage();page.messages=[]
        page.on_load()  # Outside a callback context: storage() raises.
        self.assertIsNone(page.export_folder)
        reply=self.request(page,{'command':'offset','diameter_offset':.1})
        self.assertIn('error',reply)


if __name__=='__main__':unittest.main(verbosity=2)

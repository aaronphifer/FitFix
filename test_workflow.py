# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
"""Panel behaviour checks that run workflow.js functions in Node."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).parent
WORKFLOW = (ROOT / 'workflow.js').read_text()


def function_source(name):
    match = re.search(r'^function ' + name + r'\(.*?^}\n', WORKFLOW, re.S | re.M)
    if not match:
        raise AssertionError(f'{name} not found in workflow.js')
    return match.group(0)


@unittest.skipUnless(shutil.which('node'), 'needs Node.js')
class SetKindTests(unittest.TestCase):
    def run_set_kind(self, hole, editor, preset_target):
        script = f"""
const vm=require('node:vm');
const ctx={{S:{{editor:{json.dumps(editor)}}},feature:()=>({json.dumps(hole)}),nuttable:()=>false,
  targetFor:()=>({json.dumps(preset_target)}),nearestPreset:()=>null,commit:()=>{{}}}};
vm.createContext(ctx);
vm.runInContext({json.dumps(function_source('setKind'))}+'\\nsetKind("custom");',ctx);
process.stdout.write(JSON.stringify(ctx.S.editor));
"""
        out = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True, timeout=30)
        return json.loads(out.stdout)

    def test_custom_keeps_the_pockets_own_depth(self):
        # A 14 mm screw pilot pocket is first suggested as a 4x2 magnet (2.2 mm deep).
        editor = self.run_set_kind({'diameter': 2.6, 'depth': 14.0, 'pocket': True},
                                   {'kind': 'magnet', 'presetId': 'magnet-4x2', 'd': 2.6, 'h': 14.0},
                                   {'diameter': 4.2, 'depth': 2.2})
        self.assertEqual(editor['kind'], 'custom')
        self.assertEqual(editor['h'], 14.0)
        self.assertEqual(editor['d'], 4.2)

    def test_custom_through_hole_has_no_depth(self):
        editor = self.run_set_kind({'diameter': 3.2, 'depth': 4.0, 'pocket': False},
                                   {'kind': 'screw', 'presetId': 'screw-m3', 'd': 3.2, 'h': None},
                                   {'diameter': 3.4, 'depth': None})
        self.assertIsNone(editor['h'])
        self.assertEqual(editor['d'], 3.4)


@unittest.skipUnless(shutil.which('node'), 'needs Node.js')
class SuggestTests(unittest.TestCase):
    PRESETS = [{'id': f'screw-m{s:g}', 'kind': 'screw', 'diameter': s} for s in (2, 2.5, 3, 4, 5, 6)] + \
              [{'id': f'magnet-{d}x3', 'kind': 'magnet', 'diameter': d} for d in (5, 6, 8, 10)]

    def suggest(self, hole):
        script = f"""
const vm=require('node:vm');
const ctx={{S:{{presets:{json.dumps(self.PRESETS)},offset:0}},nuttable:()=>false,
  clearanceFor:k=>({{diameter:k==='screw'?.4:.2,depth:.2}})}};
vm.createContext(ctx);
vm.runInContext({json.dumps(function_source('suggest')+function_source('presetSize')+function_source('nearestPreset'))}
  +'\\nout=suggest('+{json.dumps(json.dumps(hole))}+');',ctx);
process.stdout.write(JSON.stringify(ctx.out));
"""
        out = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True, timeout=30)
        return json.loads(out.stdout)

    def test_close_hole_gets_the_matching_screw(self):
        self.assertEqual(self.suggest({'diameter': 3.4, 'pocket': False})['presetId'], 'screw-m3')
        self.assertEqual(self.suggest({'diameter': 4.5, 'pocket': False})['presetId'], 'screw-m4')

    def test_large_opening_is_not_shrunk_to_the_biggest_screw(self):
        # A 16.7 mm cable opening: M6 (6.4 mm) is nowhere near, so keep its own size.
        s = self.suggest({'diameter': 16.7, 'pocket': False})
        self.assertEqual(s['kind'], 'custom')
        self.assertEqual(s['d'], 16.7)

    def test_pocket_far_from_any_magnet_keeps_its_size(self):
        s = self.suggest({'diameter': 25.0, 'depth': 4.0, 'pocket': True})
        self.assertEqual((s['kind'], s['d'], s['h']), ('custom', 25.0, 4.0))
        self.assertEqual(self.suggest({'diameter': 6.2, 'depth': 3.2, 'pocket': True})['presetId'], 'magnet-6x3')


class ReplyTests(unittest.TestCase):
    def test_fit_test_send_reply_redraws_the_panel(self):
        # Pocket buttons are disabled while a request runs; the reply must redraw them.
        branch = re.search(r"else if\(command==='coupon_send'\)\{(.*?)\}\n", WORKFLOW)
        self.assertIsNotNone(branch)
        self.assertIn('renderAll()', branch.group(1))


if __name__ == '__main__':
    unittest.main()

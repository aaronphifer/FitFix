# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
import importlib.util
import base64
import json
import math
from pathlib import Path
import tempfile
import threading
import time
import types
import unittest
import zipfile
from xml.etree import ElementTree as ET
import sys
import numpy as np
from core import *
from fixtures import bracket,counterbore,magnet_plate,two_faces
from io_mesh import export_result
from calibration import calibration_mesh,profile_updates,atomic_json


class CalibrationTests(unittest.TestCase):
    def test_coupon_is_one_closed_connected_mesh_with_five_sized_pockets(self):
        v,f,report=calibration_mesh({'printer':'Q2','material':'PLA'})
        mesh=prepare_mesh(v,f);features=detect_features(mesh)
        self.assertEqual(len(features),5)
        ordered=sorted(features,key=lambda q:q['center'][0])
        for q,row in zip(ordered,report['samples']):
            self.assertAlmostEqual(q['radius']*2,row['diameter'],places=6)
            self.assertAlmostEqual(q['high']-q['low'],3.2)
            self.assertGreater(feature_room(mesh,q)['floor_remaining'],1.9)
        # Face adjacency across every joined cell and its raised label strip.
        neighbors=[set() for _ in v]
        for a,b,c in mesh['f']:
            neighbors[a].update((b,c));neighbors[b].update((a,c));neighbors[c].update((a,b))
        seen={0};queue=[0]
        while queue:
            for j in neighbors[queue.pop()]-seen:seen.add(j);queue.append(j)
        self.assertEqual(len(seen),len(mesh['v']))
        for i in range(5):
            x=(i-2)*18
            top=v[(v[:,0]>x-9)&(v[:,0]<x+9)&(v[:,2]>5.7)]
            # Each bar has two x coordinates, so the raised geometry has i+1 bars.
            self.assertEqual(len(np.unique(top[:,0])),2*(i+1))

    def test_coupon_uses_offset_once_and_keeps_depth_fixed(self):
        v,f,r=calibration_mesh({'printer':'Q2','material':'PETG','offset':.3,
            'clearance':{'magnet':{'diameter':.15,'depth':.25}},'step':.05})
        self.assertAlmostEqual(r['samples'][2]['diameter'],6.45)
        self.assertAlmostEqual(r['samples'][2]['diameter_clearance'],.15)
        self.assertAlmostEqual(r['pocket_depth'],3.25)
        self.assertEqual(len({q['high']-q['low'] for q in detect_features(prepare_mesh(v,f))}),1)

    def test_coupon_rejects_invalid_sizes_and_context(self):
        raw={'printer':'Q2','material':'PLA'}
        for update in ({'step':0},{'diameter':float('nan')},{'depth':-.1},{'offset':3},{'printer':''},
                       {'kind':'other'},{'diameter':1,'offset':-2}):
            with self.subTest(update=update),self.assertRaises(FitFixError):calibration_mesh({**raw,**update})

    def test_profile_updates_identity_and_keeps_legacy_data(self):
        data={'custom':'keep'}
        update,p=profile_updates(data,{'printer':' Q2 ','material':'PLA','nozzle':.4},{'offset':.2})
        data.update(update)
        update,p2=profile_updates(data,{'printer':'q2','material':'pla','nozzle':.4},{'offset':.3})
        data.update(update)
        self.assertEqual(p['id'],p2['id']);self.assertEqual(len(data['fit_profiles']),1)
        update,p3=profile_updates(data,{'printer':'Q2','material':'PETG','nozzle':.4},{'offset':0})
        data.update(update);self.assertEqual(len(data['fit_profiles']),2);self.assertEqual(data['custom'],'keep')


class GeometryTests(unittest.TestCase):
    def feature(self, **kwargs):
        v,f=bracket(**kwargs)
        mesh=prepare_mesh(v,f)
        features=detect_features(mesh)
        self.assertEqual(len(features),1)
        return mesh,features[0]

    def test_through_hole_enlarges_without_touching_outer_part(self):
        mesh,q=self.feature()
        source=mesh['v'].copy()
        out,report=resize_feature(mesh,q,6.4)
        self.assertTrue(np.array_equal(mesh['v'],source))
        unchanged=np.setdiff1d(np.arange(len(source)),q['vertex_ids'])
        np.testing.assert_array_equal(out[unchanged],source[unchanged])
        self.assertAlmostEqual(detect_features(prepare_mesh(out,mesh['f']))[0]['radius']*2,6.4,places=7)
        self.assertLess(report['after_volume'],report['before_volume'])
        expected=64/2*math.sin(2*math.pi/64)*(3.2**2-3**2)*8
        self.assertAlmostEqual(report['before_volume']-report['after_volume'],expected,places=7)

    def test_enlargement_checks_floor_under_new_footprint(self):
        v,f=bracket(pocket=True,floor=4.)
        v[:64,2]=7.9
        mesh=prepare_mesh(v,f);q=detect_features(mesh)[0]
        with self.assertRaisesRegex(FitFixError,'floor'):
            resize_feature(mesh,q,12.)
        with self.assertRaisesRegex(FitFixError,'floor'):
            resize_feature(mesh,q,12.,target_depth=4.05)

    def test_floor_report_uses_enlarged_final_geometry(self):
        v,f=bracket(pocket=True,floor=4.)
        v[:64,2]=7.
        mesh=prepare_mesh(v,f);q=detect_features(mesh)[0]
        out,report=resize_feature(mesh,q,10.)
        final=prepare_mesh(out,mesh['f']);feature=detect_features(final)[0]
        self.assertAlmostEqual(report['sampled_floor_clearance'],feature_room(final,feature)['floor_remaining'])
        self.assertGreater(report['sampled_floor_clearance'],.25)

    def test_shrinking_hole_adds_material(self):
        mesh,q=self.feature()
        out,report=resize_feature(mesh,q,5.6)
        self.assertGreater(report['after_volume'],report['before_volume'])
        self.assertAlmostEqual(detect_features(prepare_mesh(out,mesh['f']))[0]['radius']*2,5.6,places=7)

    def test_flat_bottom_pocket_both_directions(self):
        mesh,q=self.feature(pocket=True)
        for d in [5.6,6.4]:
            out,_=resize_feature(mesh,q,d)
            result=detect_features(prepare_mesh(out,mesh['f']))[0]
            self.assertAlmostEqual(result['radius']*2,d,places=7)
            self.assertEqual(result['low'],4.)
            self.assertEqual(result['high'],8.)

    def test_all_three_local_axes(self):
        v,f=bracket()
        for axis in range(3):
            # Proper cyclic permutations preserve orientation.
            perm=np.roll(np.arange(3),axis+1)
            mesh=prepare_mesh(v[:,perm],f)
            found=detect_features(mesh)
            self.assertEqual(len(found),1)
            self.assertEqual(found[0]['axis'],int(np.where(perm==2)[0][0]))
            resize_feature(mesh,found[0],6.2)

    def test_stl_triangle_soup_welds_exactly(self):
        v,f=bracket()
        soup=v[f].reshape(-1,3)
        mesh=prepare_mesh(soup,np.arange(len(soup)).reshape(-1,3))
        self.assertEqual(len(detect_features(mesh)),1)
        self.assertEqual(len(mesh['v']),len(v))

    def test_elliptical_hole_is_not_misidentified(self):
        v,f=bracket();v[:,0]*=1.3
        self.assertEqual(detect_features(prepare_mesh(v,f)),[])

    def test_tapered_hole_is_not_supported(self):
        v,f=bracket();v[192:256,:2]*=1.1
        self.assertEqual(detect_features(prepare_mesh(v,f)),[])

    def test_cylindrical_boss_is_not_a_hole(self):
        v,f=bracket(pocket=True)
        v[128:192,2]=12
        v[-1,2]=12
        self.assertEqual(detect_features(prepare_mesh(v,f)),[])

    def test_two_connected_holes_only_selected_one_changes(self):
        v,f=bracket()
        copies=[];triangles=[]
        for side in [-1,1]:
            shifted=v.copy();shifted[:,0]+=side*12
            shifted=np.round(shifted,10)
            keep=~np.all(np.abs(shifted[f,0])<1e-9,axis=1)
            triangles.append(f[keep]+len(v)*len(copies));copies.append(shifted)
        mesh=prepare_mesh(np.vstack(copies),np.vstack(triangles))
        found=detect_features(mesh)
        self.assertEqual(len(found),2)
        out,_=resize_feature(mesh,found[0],6.4)
        result=detect_features(prepare_mesh(out,mesh['f']))
        np.testing.assert_allclose([q['radius']*2 for q in result],[6.4,6.0],atol=1e-7)

    def test_hexagonal_hole_is_not_circular(self):
        v,f=bracket(segments=6)
        self.assertEqual(detect_features(prepare_mesh(v,f)),[])

    def test_open_mesh_is_refused(self):
        v,f=bracket()
        with self.assertRaisesRegex(FitFixError,'closed, manifold'):prepare_mesh(v,f[:-1])

    def test_reversed_mesh_is_refused(self):
        v,f=bracket()
        with self.assertRaises(FitFixError):prepare_mesh(v,f[:,[0,2,1]])

    def test_inconsistent_triangle_is_refused(self):
        v,f=bracket();f[0]=f[0,[0,2,1]]
        with self.assertRaisesRegex(FitFixError,'winding'):prepare_mesh(v,f)

    def test_invalid_changes_are_refused(self):
        mesh,q=self.feature()
        for d in [6,0,-1,float('nan'),float('inf')]:
            with self.subTest(d=d),self.assertRaises(FitFixError):resize_feature(mesh,q,d)

    def test_multi_millimetre_change_moves_only_the_hole(self):
        mesh,q=self.feature()
        source=mesh['v'].copy()
        out,report=resize_feature(mesh,q,12.)
        unchanged=np.setdiff1d(np.arange(len(source)),q['vertex_ids'])
        np.testing.assert_array_equal(out[unchanged],source[unchanged])
        self.assertTrue(report['unchanged_vertices_exact'])
        self.assertGreater(report['sampled_wall_clearance'],.25)
        self.assertAlmostEqual(detect_features(prepare_mesh(out,mesh['f']))[0]['radius']*2,12,places=7)
        shrunk,_=resize_feature(mesh,q,3.)
        self.assertAlmostEqual(detect_features(prepare_mesh(shrunk,mesh['f']))[0]['radius']*2,3,places=7)

    def test_large_pocket_change_keeps_the_floor(self):
        mesh,q=self.feature(pocket=True)
        out,_=resize_feature(mesh,q,12.)
        result=detect_features(prepare_mesh(out,mesh['f']))[0]
        self.assertAlmostEqual(result['radius']*2,12,places=7)
        self.assertEqual(result['low'],4.)
        self.assertEqual(result['high'],8.)
        self.assertEqual(result['floor_end'],'low')

    def test_pocket_depth_moves_only_the_floor(self):
        mesh,q=self.feature(pocket=True)
        source=mesh['v'].copy()
        self.assertEqual(q['floor_end'],'low')
        out,report=resize_feature(mesh,q,6.,target_depth=6.)
        self.assertAlmostEqual(report['depth_change'],2.)
        self.assertLess(report['after_volume'],report['before_volume'])
        self.assertTrue(report['unchanged_vertices_exact'])
        self.assertGreater(report['sampled_floor_clearance'],.25)
        moved=np.flatnonzero(np.any(np.abs(out-source)>1e-9,axis=1))
        self.assertTrue(set(moved).issubset(set(np.concatenate([q['vertex_ids'],q['floor_vertex_ids']]))))
        result=detect_features(prepare_mesh(out,mesh['f']))[0]
        self.assertAlmostEqual(result['high']-result['low'],6.,places=6)
        self.assertAlmostEqual(result['radius']*2,6.,places=6)
        self.assertAlmostEqual(result['high'],8.)

    def test_shallower_pocket_keeps_the_opening(self):
        mesh,q=self.feature(pocket=True)
        out,_=resize_feature(mesh,q,6.,target_depth=1.)
        result=detect_features(prepare_mesh(out,mesh['f']))[0]
        self.assertAlmostEqual(result['high']-result['low'],1.,places=6)
        self.assertAlmostEqual(result['high'],8.)

    def test_depth_that_breaks_through_or_vanishes_is_refused(self):
        mesh,q=self.feature(pocket=True)
        with self.assertRaisesRegex(FitFixError,'under the floor'):resize_feature(mesh,q,6.,target_depth=7.9)
        with self.assertRaisesRegex(FitFixError,'shallower'):resize_feature(mesh,q,6.,target_depth=.1)

    def test_through_hole_has_no_floor_to_move(self):
        mesh,q=self.feature()
        self.assertIsNone(q['floor_end'])
        with self.assertRaisesRegex(FitFixError,'no floor'):resize_feature(mesh,q,6.,target_depth=4.)

    def test_diameter_and_depth_can_change_together(self):
        mesh,q=self.feature(pocket=True)
        out,report=resize_feature(mesh,q,8.,target_depth=5.)
        result=detect_features(prepare_mesh(out,mesh['f']))[0]
        self.assertAlmostEqual(result['radius']*2,8.,places=6)
        self.assertAlmostEqual(result['high']-result['low'],5.,places=6)
        self.assertAlmostEqual(report['diameter_change'],2.)
        self.assertAlmostEqual(report['depth_change'],1.)

    def test_magnet_plate_exposes_each_pocket_depth(self):
        v,f=magnet_plate()
        found=detect_features(prepare_mesh(v,f))
        signature=sorted((round(q['radius']*2,3),round(q['high']-q['low'],3),q['floor_end'] is not None) for q in found)
        self.assertEqual(signature,[(5.,6.,False),(6.,2.,True),(6.,3.2,True),(8.,2.6,True)])
        shallow=next(q for q in found if abs(q['radius']*2-6)<1e-6 and abs((q['high']-q['low'])-2)<1e-6)
        mesh=prepare_mesh(v,f)
        out,_=resize_feature(mesh,shallow,6.,target_depth=3.2)
        again=detect_features(prepare_mesh(out,mesh['f']))
        depths=sorted(round(q['high']-q['low'],3) for q in again if abs(q['radius']*2-6)<1e-6)
        self.assertEqual(depths,[3.2,3.2])

    def test_room_reports_material_under_the_floor_and_beside_the_wall(self):
        mesh,q=self.feature(pocket=True)
        room=feature_room(mesh,q)
        self.assertAlmostEqual(room['floor_remaining'],4,delta=.05)
        self.assertAlmostEqual(room['wall_clearance'],9,delta=.15)
        mesh,hole=self.feature()
        self.assertIsNone(feature_room(mesh,hole)['floor_remaining'])
        self.assertGreater(feature_room(mesh,hole)['wall_clearance'],.25)

    def test_magnet_plate_room_follows_each_pocket(self):
        mesh=prepare_mesh(*magnet_plate())
        rooms={}
        for feature in detect_features(mesh):
            if feature['floor_end'] is not None:
                rooms[round(feature['high']-feature['low'],3)]=feature_room(mesh,feature)
        self.assertAlmostEqual(rooms[2.]['floor_remaining'],4,delta=.05)
        self.assertAlmostEqual(rooms[3.2]['floor_remaining'],2.8,delta=.05)
        self.assertGreater(rooms[2.]['floor_remaining'],rooms[3.2]['floor_remaining'])

    def test_matching_pockets_change_in_one_mesh(self):
        v,f=magnet_plate();mesh=prepare_mesh(v,f);found=detect_features(mesh)
        pockets=[q for q in found if abs(q['radius']*2-6)<1e-6]
        edits=[{'feature':q,'index':i,'target_diameter':6.3,'target_depth':3.2} for i,q in enumerate(pockets)]
        out,report=resize_features(mesh,edits)
        self.assertEqual(len(report['changes']),2)
        self.assertEqual(report['skipped'],[])
        self.assertTrue(all(change['sampled_floor_clearance']>2.5 for change in report['changes']))
        self.assertTrue(report['unchanged_vertices_exact'])
        again=detect_features(prepare_mesh(out,mesh['f']))
        changed=sorted((round(q['radius']*2,3),round(q['high']-q['low'],3)) for q in again if abs(q['radius']*2-6.3)<1e-3)
        self.assertEqual(changed,[(6.3,3.2),(6.3,3.2)])
        others=sorted((round(q['radius']*2,3),round(q['high']-q['low'],3)) for q in again if abs(q['radius']*2-6.3)>=1e-3)
        self.assertEqual(others,[(5.,6.),(8.,2.6)])

    def test_one_unsafe_opening_is_left_unchanged(self):
        v,f=magnet_plate();mesh=prepare_mesh(v,f);found=detect_features(mesh)
        through=next(q for q in found if q['floor_end'] is None)
        wide=next(q for q in found if abs(q['radius']*2-8)<1e-6)
        out,report=resize_features(mesh,[{'feature':through,'index':0,'target_diameter':19.6,'target_depth':None},
                                         {'feature':wide,'index':3,'target_diameter':8.4,'target_depth':2.6}])
        self.assertEqual([change['feature'] for change in report['changes']],[3])
        self.assertEqual(report['skipped'][0]['feature'],0)
        self.assertIn('exceeds the material', report['skipped'][0]['error'])
        self.assertIn('largest diameter', report['skipped'][0]['error'])
        again=detect_features(prepare_mesh(out,mesh['f']))
        diameters=sorted(round(q['radius']*2,3) for q in again)
        self.assertEqual(diameters,[5.,6.,6.,8.4])

    def test_an_opening_already_at_the_target_does_not_block_the_others(self):
        v,f=magnet_plate();mesh=prepare_mesh(v,f);found=detect_features(mesh)
        shallow,deep=[q for q in found if abs(q['radius']*2-6)<1e-6]
        if shallow['high']-shallow['low']>deep['high']-deep['low']:shallow,deep=deep,shallow
        _,report=resize_features(mesh,[{'feature':shallow,'index':1,'target_diameter':6,'target_depth':3.2},
                                       {'feature':deep,'index':2,'target_diameter':6,'target_depth':3.2}])
        self.assertEqual(len(report['changes']),1)
        self.assertEqual(report['unchanged_openings'],1)
        self.assertEqual(report['skipped'],[])

    def test_shared_vertices_are_not_edited_together(self):
        mesh,q=self.feature()
        with self.assertRaisesRegex(FitFixError,'share'):
            resize_features(mesh,[{'feature':q,'target_diameter':6.4,'target_depth':None},
                                  {'feature':q,'target_diameter':6.5,'target_depth':None}])

    def test_counterbore_moves_the_ring_floor_and_keeps_the_screw_diameter(self):
        v,f=counterbore();mesh=prepare_mesh(v,f);found=detect_features(mesh)
        self.assertEqual(len(found),2)
        screw=next(q for q in found if q['floor_end'] is None)
        pocket=next(q for q in found if q['floor_end'] is not None)
        self.assertAlmostEqual(screw['radius']*2,4,delta=.02)
        self.assertAlmostEqual(pocket['radius']*2,10,delta=.02)
        self.assertAlmostEqual(pocket['high']-pocket['low'],3,delta=.02)
        room=feature_room(mesh,pocket)
        self.assertAlmostEqual(room['wall_clearance'],7,delta=.2)
        self.assertAlmostEqual(room['floor_remaining'],5,delta=.05)
        self.assertIsNone(feature_room(mesh,screw)['floor_remaining'])
        out,report=resize_feature(mesh,pocket,pocket['radius']*2,target_depth=(pocket['high']-pocket['low'])+1)
        self.assertAlmostEqual(report['target_depth'],4,delta=.02)
        self.assertGreater(report['sampled_floor_clearance'],.25)
        again=detect_features(prepare_mesh(out,mesh['f']))
        screw2=next(q for q in again if q['floor_end'] is None)
        pocket2=next(q for q in again if q['floor_end'] is not None)
        self.assertAlmostEqual(screw2['radius']*2,4,delta=.02)
        self.assertAlmostEqual(screw2['high']-screw2['low'],(screw['high']-screw['low'])-1,delta=.02)
        self.assertAlmostEqual(pocket2['radius']*2,10,delta=.02)
        self.assertAlmostEqual(pocket2['high']-pocket2['low'],4,delta=.02)
        wider,_=resize_feature(mesh,pocket,11,target_depth=pocket['high']-pocket['low'])
        widened=detect_features(prepare_mesh(wider,mesh['f']))
        self.assertAlmostEqual(next(q['radius']*2 for q in widened if q['floor_end'] is None),4,delta=.02)
        self.assertAlmostEqual(next(q['radius']*2 for q in widened if q['floor_end'] is not None),11,delta=.02)
        self.assertAlmostEqual(next(q['high']-q['low'] for q in widened if q['floor_end'] is None),screw['high']-screw['low'],delta=.02)
        i_screw=next(i for i,q in enumerate(found) if q is screw)
        i_pocket=next(i for i,q in enumerate(found) if q is pocket)
        first,second=sorted((i_screw+1,i_pocket+1))
        with self.assertRaisesRegex(FitFixError,f'Hole {first} and Hole {second} share a rim'):
            resize_features(mesh,[{'feature':screw,'index':i_screw,'target_diameter':4.4,'target_depth':None},
                                  {'feature':pocket,'index':i_pocket,'target_diameter':11,'target_depth':4}])

    def test_thin_ring_floor_is_measured(self):
        v,f=counterbore(pocket=10,screw=8.8,floor=5)
        mesh=prepare_mesh(v,f);found=detect_features(mesh)
        self.assertEqual(len(found),2)
        screw=next(q for q in found if abs(q['radius']*2-8.8)<.1)
        pocket=next(q for q in found if q['floor_end'] is not None)
        self.assertIsNone(screw['floor_end'])
        room=feature_room(mesh,pocket)
        self.assertAlmostEqual(room['floor_remaining'],5,delta=.05)

    def test_preset_adds_clearance_and_printer_offset(self):
        magnet=next(item for item in PRESETS if item['id']=='magnet-6x3')
        target=preset_target(magnet,.2,.2,.15)
        self.assertAlmostEqual(target['diameter'],6.35)
        self.assertAlmostEqual(target['depth'],3.2)
        insert=next(item for item in PRESETS if item['id']=='insert-m3')
        target=preset_target(insert,0,0,0)
        self.assertAlmostEqual(target['diameter'],4)
        self.assertAlmostEqual(target['depth'],6.7)
        with self.assertRaisesRegex(FitFixError,'positive'):preset_target(magnet,-10,0,0)

    def test_nearby_outside_wall_blocks_enlargement(self):
        mesh,q=self.feature(width=6.8)
        with self.assertRaisesRegex(FitFixError,'clearance'):resize_feature(mesh,q,6.6)

    def test_bound_errors_name_the_exceeded_limit(self):
        mesh,q=self.feature(pocket=True)
        with self.assertRaises(FitFixError) as raised:
            resize_feature(mesh,q,6.,target_depth=7.9)
        self.assertIn('exceeds the material under the floor', str(raised.exception))
        self.assertIn('deepest', str(raised.exception))
        self.assertGreater(raised.exception.bounds['limit_depth'], 7.5)
        self.assertLess(raised.exception.bounds['limit_depth'], 7.9)
        mesh,q=self.feature(width=6.8)
        with self.assertRaises(FitFixError) as raised:
            resize_feature(mesh,q,6.6)
        self.assertIn('exceeds the material beside this opening', str(raised.exception))
        self.assertIn('largest diameter', str(raised.exception))
        self.assertGreater(raised.exception.bounds['limit_diameter'], 6)
        self.assertLess(raised.exception.bounds['limit_diameter'], 6.6)
        mesh,q=self.feature(pocket=True)
        with self.assertRaises(FitFixError) as raised:
            resize_feature(mesh,q,6.,target_depth=10.5)
        self.assertIn('pass through the outside', str(raised.exception))
        self.assertLess(raised.exception.bounds['remaining'], 0)
        self.assertAlmostEqual(raised.exception.bounds['limit_depth'], 7.75, delta=.05)

    def test_far_origin_stays_accurate(self):
        v,f=bracket();v+=np.array([12345.,-9876.,456.])
        mesh=prepare_mesh(v,f);q=detect_features(mesh)[0]
        out,_=resize_feature(mesh,q,6.2)
        self.assertAlmostEqual(detect_features(prepare_mesh(out,mesh['f']))[0]['radius']*2,6.2,places=7)

    def test_uniform_rotated_mirrored_transform(self):
        mesh,q=self.feature()
        theta=.55;c=math.cos(theta);s=math.sin(theta)
        mat=np.array([[c,-s,0,31],[s,c,0,17],[0,0,1,5],[0,0,0,1.]])
        mat[:3,:3]*=2;mat[:3,0]*=-1
        self.assertAlmostEqual(uniform_scale(mat),2.)
        v,f=world_mesh(mesh['v'],mesh['f'],mat)
        self.assertAlmostEqual(prepare_mesh(v,f)['volume'],mesh['volume']*8,places=6)
        mat[0,0]*=2
        with self.assertRaisesRegex(FitFixError,'Nonuniform'):uniform_scale(mat)

    def test_export_roundtrip_and_never_overwrites(self):
        mesh,q=self.feature();out,report=resize_feature(mesh,q,6.4)
        with tempfile.TemporaryDirectory() as folder:
            paths=export_result(folder,'Part <&> "name"',out,mesh['f'],report)
            with zipfile.ZipFile(paths['3mf']) as z:
                root=ET.fromstring(z.read('3D/3dmodel.model'))
            ns={'m':'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'}
            self.assertEqual(root.attrib['unit'],'millimeter')
            vv=np.array([[float(e.attrib[k]) for k in 'xyz'] for e in root.findall('.//m:vertex',ns)])
            ff=np.array([[int(e.attrib[k]) for k in ['v1','v2','v3']] for e in root.findall('.//m:triangle',ns)])
            self.assertAlmostEqual(detect_features(prepare_mesh(vv,ff))[0]['radius']*2,6.4,places=7)
            self.assertEqual(len(Path(paths['stl']).read_bytes()),84+len(ff)*50)
            data=json.loads(Path(paths['json']).read_text())
            self.assertTrue(data['unchanged_vertices_exact'])
            other=export_result(folder,'Part <&> "name"',out,mesh['f'],report)
            self.assertNotEqual(paths['3mf'],other['3mf'])

    def test_pockets_on_different_faces_can_change_together(self):
        v,f=two_faces()
        mesh=prepare_mesh(v,f)
        found=detect_features(mesh)
        self.assertEqual(sorted(q['axis'] for q in found),[0,2])
        self.assertTrue(all(q['floor_end']=='low' for q in found))
        edits=[{'feature':q,'index':i,'target_diameter':7.+i,'target_depth':q['high']-q['low']} for i,q in enumerate(found)]
        out,report=resize_features(mesh,edits)
        self.assertEqual(len(report['changes']),2)
        self.assertEqual(report['skipped'],[])
        again=detect_features(prepare_mesh(out,mesh['f']))
        self.assertEqual(sorted(round(q['radius']*2,3) for q in again),[7.,8.])
        import view_mesh
        view_mesh.np = np
        view_mesh.world_mesh = world_mesh
        view=view_mesh.view_mesh_payload(mesh,{'matrix':np.eye(4),'scale':1.},found)
        directions=[np.array(o['face'])/np.linalg.norm(o['face']) for o in view['openings']]
        dominant=[int(np.argmax(np.abs(d))) for d in directions]
        self.assertEqual(sorted(dominant),[0,2])
        self.assertTrue(all(d[i]>0.9 for d,i in zip(directions,dominant)))
        self.assertLess(abs(float(np.dot(directions[0],directions[1]))),0.1)


class Panel:
    def __init__(self):self.messages=[]
    def post(self,message):self.messages.append(message)
    def is_open(self):return True
    def show(self):pass


class HostContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Host doubles use the names/shapes verified in the v2.5.0-alpha bindings.
        orca=types.ModuleType('orca')
        orca.script=types.SimpleNamespace(ScriptPluginCapabilityBase=object)
        orca.base=object;orca.plugin=lambda c:c;orca.register_capability=lambda c:None
        orca.ExecutionResult=types.SimpleNamespace(success=lambda *a:None)
        sys.modules['orca']=orca
        spec=importlib.util.spec_from_file_location('fitfix_test_plugin',Path(__file__).parent/'dist/fitfix_any.py')
        cls.plugin=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.plugin)
        cls.orca=orca

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.v,self.f=bracket()
        self.matrix=np.eye(4)
        self.mesh=types.SimpleNamespace(vertices=lambda:self.v,triangles=lambda:self.f)
        self.volume=types.SimpleNamespace(id=lambda:9,is_model_part=lambda:True,facets_count=lambda:len(self.f),
                     matrix=lambda:self.matrix,mesh=lambda:self.mesh,
                     is_fdm_support_painted=lambda:False,is_seam_painted=lambda:False,
                     is_mm_painted=lambda:False,is_fuzzy_skin_painted=lambda:False)
        self.obj=types.SimpleNamespace(id=lambda:7,name='Demo bracket',volume_count=lambda:1,
                 instance_count=lambda:1,volume=lambda i:self.volume,
                 instance=lambda i:types.SimpleNamespace(matrix=lambda:np.eye(4)))
        self.callback_context=threading.local()
        self.storage_calls=[]
        self.storage_root=Path(self.temp.name)
        def storage():
            if not getattr(self.callback_context,'active',False):
                raise RuntimeError('plugin.storage() must be called from a plugin callback')
            self.storage_calls.append(threading.get_ident())
            return str(self.storage_root)
        self.orca.host=types.SimpleNamespace(model=lambda:types.SimpleNamespace(objects=lambda:[self.obj]),
                 plugin=types.SimpleNamespace(storage=storage),
                 ui=types.SimpleNamespace(create_window=lambda **kw:Panel()))
        self.cap=self.plugin.FitFixCapability();self.execute_capability()

    def execute_capability(self):
        # Orca audits execute(), but not the later HTML panel message handler.
        self.callback_context.active=True
        try:return self.cap.execute()
        finally:self.callback_context.active=False

    def tearDown(self):self.temp.cleanup()

    def request(self,message):
        count=len(self.cap.panel.messages)
        self.cap.on_message(message)
        deadline=time.monotonic()+8
        while len(self.cap.panel.messages)==count and time.monotonic()<deadline:time.sleep(.005)
        self.assertGreater(len(self.cap.panel.messages),count,'worker did not respond')
        return self.cap.panel.messages[-1]

    def test_profiles_save_load_and_preserve_legacy_settings(self):
        self.request({'command':'offset','diameter_offset':.17})
        path=self.plugin.printer_offset_path(self.cap.export_folder)
        raw=json.loads(path.read_text());raw['unrelated']='keep';atomic_json(path,raw)
        first=self.request({'command':'profile_save','printer':'Q2','material':'PLA','offset':.17,
                           'clearance':{'magnet':{'diameter':.3,'depth':.25}}})
        self.assertNotIn('error',first)
        self.request({'command':'profile_save','printer':'Q2','material':'PETG','offset':-.1})
        result=self.request({'command':'profile_load','id':first['profile']['id']})
        self.assertAlmostEqual(result['profile']['offset'],.17)
        state=self.request({'command':'objects'})
        self.assertEqual(len(state['profiles']),2)
        self.assertAlmostEqual(state['clearance']['magnet']['diameter'],.3)
        self.assertEqual(json.loads(path.read_text())['unrelated'],'keep')
        self.assertEqual(self.storage_calls,[threading.get_ident()])

    def test_coupon_survives_reopen_and_winner_does_not_double_offset(self):
        generated=self.request({'command':'coupon_generate','printer':'Q2','material':'PLA','offset':.3})
        self.assertNotIn('error',generated)
        coupon=generated['coupon']
        self.assertAlmostEqual(coupon['samples'][3]['diameter'],6.6)
        self.assertTrue(Path(coupon['paths']['3mf']).is_file())
        self.cap.on_close();self.execute_capability()
        state=self.request({'command':'objects'})
        self.assertEqual(state['coupons'][0]['id'],coupon['id'])
        self.request({'command':'profile_save','printer':'Q2','material':'PLA','offset':0,
                      'clearance':{'insert':{'diameter':.45,'depth':.6}}})
        result=self.request({'command':'coupon_apply','id':coupon['id'],'number':4})
        self.assertNotIn('error',result)
        profile=result['profile']
        self.assertAlmostEqual(profile['offset'],.3)
        self.assertAlmostEqual(profile['clearance']['magnet']['diameter'],.3)
        self.assertAlmostEqual(profile['clearance']['insert']['diameter'],.45)
        size=preset_target(PRESETS[3],profile['clearance']['magnet']['diameter'],profile['clearance']['magnet']['depth'],profile['offset'])
        self.assertAlmostEqual(size['diameter'],6.6)
        self.assertEqual(self.storage_calls,[threading.get_ident()]*2)

    def test_coupon_can_be_generated_without_any_part_loaded(self):
        self.orca.host.model=lambda:types.SimpleNamespace(objects=lambda:[])
        self.assertEqual(self.request({'command':'objects'})['objects'],[])
        reply=self.request({'command':'coupon_generate','printer':'Q2','material':'PLA'})
        self.assertNotIn('error',reply)
        self.assertEqual(len(reply['coupon']['samples']),5)

    def test_coupon_does_not_replace_existing_corrected_export(self):
        self.request({'command':'scan','object_id':'7'})
        self.request({'command':'preview','feature':0,'diameter':6.4})
        exported=self.request({'command':'export'})['paths']
        proposed=self.cap.proposed.copy()
        generated=self.request({'command':'coupon_generate','printer':'Q2','material':'PLA'})
        self.assertNotIn('error',generated)
        self.assertEqual(self.cap.exports,exported)
        np.testing.assert_array_equal(self.cap.proposed,proposed)
        self.assertIn('error',self.request({'command':'coupon_generate','printer':'','material':'PLA'}))
        np.testing.assert_array_equal(self.cap.proposed,proposed)
        self.assertEqual(self.cap.exports,exported)

    def test_coupon_winner_requires_stored_id_and_valid_sample(self):
        self.assertIn('error',self.request({'command':'coupon_apply','id':'made-up','number':3}))
        result=self.request({'command':'coupon_generate','printer':'Q2','material':'PLA'})
        identity=result['coupon']['id']
        for number in (0,6,True,'3'):
            self.assertIn('error',self.request({'command':'coupon_apply','id':identity,'number':number}))

    def test_coupon_send_uses_its_own_file_and_never_retries(self):
        result=self.request({'command':'coupon_generate','printer':'Q2','material':'PLA'})
        coupon=result['coupon'];calls=[];old=self.plugin.send_model_to_this_orca
        self.plugin.send_model_to_this_orca=lambda path:calls.append(path) or {'requested':True}
        try:
            sent=self.request({'command':'coupon_send','id':coupon['id']})
            self.assertNotIn('error',sent)
            self.assertEqual(calls,[Path(coupon['paths']['stl']).resolve()])
        finally:self.plugin.send_model_to_this_orca=old

    def test_subset_of_matching_holes_leaves_excluded_hole_exact(self):
        self.v,self.f=magnet_plate()
        found=self.request({'command':'scan','object_id':'7'})
        indices=[f['index'] for f in found['features'] if f['pocket'] and abs(f['diameter']-6)<.01]
        selected,excluded=indices
        ids=self.cap.features[excluded]['vertex_ids']
        original=self.cap.mesh['v'].copy()
        result=self.request({'command':'preview','edits':[{'feature':selected,'diameter':6.4}]})
        self.assertNotIn('error',result)
        self.assertEqual(len(result['report']['changes']),1)
        np.testing.assert_array_equal(self.cap.proposed[ids],original[ids])

    def test_snapshot_preview_export_full_workflow(self):
        self.assertFalse(self.request({'command':'objects'})['objects'][0]['reason'])
        self.assertEqual(len(self.request({'command':'scan','object_id':'7'})['features']),1)
        result=self.request({'command':'preview','feature':0,'diameter':6.4})
        self.assertNotIn('error',result)
        result=self.request({'command':'export'})
        self.assertNotIn('error',result)
        self.assertTrue(Path(result['paths']['3mf']).is_file())
        self.assertEqual(self.storage_calls,[threading.get_ident()])
        np.testing.assert_array_equal(self.v,bracket()[0])

    def test_export_folder_is_refreshed_when_panel_reopens(self):
        self.execute_capability()  # Showing the already-open panel does not resolve storage again.
        self.assertEqual(len(self.storage_calls),1)
        self.cap.on_close()
        self.assertIsNone(self.cap.export_folder)
        self.storage_root=Path(self.temp.name)/'new-session'
        self.execute_capability()
        self.assertEqual(len(self.storage_calls),2)
        self.request({'command':'scan','object_id':'7'})
        self.request({'command':'preview','feature':0,'diameter':6.4})
        first=self.request({'command':'export'})
        self.assertNotIn('error',first)
        second=self.request({'command':'export'})
        self.assertNotIn('error',second)
        for ext in ['3mf','stl','json']:
            a=Path(first['paths'][ext]);b=Path(second['paths'][ext])
            self.assertNotEqual(a,b)
            self.assertTrue(a.is_file() and b.is_file())
            self.assertTrue(a.is_relative_to(self.storage_root/'fitfix_exports'))
        self.assertEqual(len(self.storage_calls),2)

    def test_source_change_blocks_preview_and_export(self):
        self.request({'command':'scan','object_id':'7'})
        self.request({'command':'preview','feature':0,'diameter':6.4})
        self.v=self.v.copy();self.v[0,0]+=.01
        self.assertIn('changed',self.request({'command':'export'})['error'])
        self.assertEqual(list(Path(self.temp.name).glob('**/*.3mf')),[])

    def test_send_uses_saved_stl_on_worker_and_preserves_source(self):
        self.request({'command':'scan','object_id':'7'})
        self.request({'command':'preview','feature':0,'diameter':6.4})
        saved=self.request({'command':'export'})
        calls=[];original=self.plugin.send_model_to_this_orca
        def send(path):
            calls.append((str(path),threading.get_ident()))
            return {'requested':True}
        self.plugin.send_model_to_this_orca=send
        try:
            result=self.request({'command':'send','path':'ignored-untrusted-client-value.exe'})
            self.assertTrue(result['requested'])
            self.assertEqual(calls[0][0],saved['paths']['stl'])
            self.assertNotEqual(calls[0][1],threading.get_ident())
            np.testing.assert_array_equal(self.v,bracket()[0])
        finally:self.plugin.send_model_to_this_orca=original

    def test_failed_send_keeps_saved_copy_and_preview(self):
        self.assertIn('Save',self.request({'command':'send'})['error'])
        self.request({'command':'scan','object_id':'7'})
        self.request({'command':'preview','feature':0,'diameter':6.4})
        saved=self.request({'command':'export'})
        original=self.plugin.send_model_to_this_orca
        def fail(path):raise self.plugin.FitFixError('Import timed out. Check the plate before retrying.')
        self.plugin.send_model_to_this_orca=fail
        try:
            result=self.request({'command':'send'})
            self.assertIn('timed out',result['error'])
            self.assertIsNotNone(self.cap.proposed)
            self.assertEqual(self.cap.exports,saved['paths'])
            self.assertTrue(Path(saved['paths']['stl']).is_file())
        finally:self.plugin.send_model_to_this_orca=original

    def test_painted_objects_and_nonuniform_scale_refused(self):
        self.volume.is_seam_painted=lambda:True
        self.assertIn('painting',self.request({'command':'scan','object_id':'7'})['error'])
        self.volume.is_seam_painted=lambda:False
        self.matrix[0,0]=2
        self.assertIn('nonuniform',self.request({'command':'scan','object_id':'7'})['error'])

    def test_pocket_depth_preview_uses_world_millimetres(self):
        self.v,self.f=bracket(pocket=True)
        found=self.request({'command':'scan','object_id':'7'})
        self.assertTrue(found['features'][0]['pocket'])
        self.assertAlmostEqual(found['features'][0]['depth'],4.)
        result=self.request({'command':'preview','feature':0,'diameter':6.,'depth':6.})
        self.assertNotIn('error',result)
        self.assertAlmostEqual(result['report']['target_depth'],6.)
        self.assertAlmostEqual(result['report']['old_depth'],4.)
        self.assertIn('under the floor',self.request({'command':'preview','feature':0,'diameter':6.,'depth':7.9})['error'])

    def test_scan_reports_room_presets_and_a_saved_printer_offset(self):
        self.v,self.f=bracket(pocket=True)
        found=self.request({'command':'scan','object_id':'7'})
        self.assertAlmostEqual(found['features'][0]['floor_remaining'],4,delta=.05)
        self.assertGreater(found['features'][0]['wall_clearance'],1)
        self.assertTrue(any(item['id']=='magnet-6x3' for item in found['presets']))
        calls=len(self.storage_calls)
        saved=self.request({'command':'offset','diameter_offset':.15})
        self.assertAlmostEqual(saved['diameter_offset'],.15)
        self.assertEqual(len(self.storage_calls),calls)
        self.assertIn('between -2 and 2',self.request({'command':'offset','diameter_offset':3})['error'])
        again=self.request({'command':'objects'})
        self.assertAlmostEqual(again['printer_offset'],.15)

    def test_saved_clearance_survives_an_offset_write(self):
        calls=len(self.storage_calls)
        saved=self.request({'command':'clearance','kind':'magnet','diameter':.15,'depth':.1})
        self.assertAlmostEqual(saved['diameter'],.15)
        self.assertAlmostEqual(saved['depth'],.1)
        self.assertEqual(len(self.storage_calls),calls)
        self.request({'command':'offset','diameter_offset':.2})
        again=self.request({'command':'objects'})
        self.assertAlmostEqual(again['printer_offset'],.2)
        self.assertAlmostEqual(again['clearance']['magnet']['diameter'],.15)
        self.assertAlmostEqual(again['clearance']['magnet']['depth'],.1)
        self.assertNotIn('insert',again['clearance'])
        self.assertIn('between -2 and 5',self.request({'command':'clearance','kind':'magnet','diameter':6,'depth':0})['error'])
        self.assertIn('magnet or insert',self.request({'command':'clearance','kind':'other','diameter':.2,'depth':.2})['error'])
        kept=self.request({'command':'objects'})
        self.assertAlmostEqual(kept['clearance']['magnet']['diameter'],.15)
        self.assertAlmostEqual(kept['printer_offset'],.2)

    def test_counterbore_preview_labels_the_ring_floor(self):
        self.v,self.f=counterbore()
        found=self.request({'command':'scan','object_id':'7'})
        self.assertEqual(len(found['features']),2)
        pocket_i=next(i for i,item in enumerate(found['features']) if item['pocket'])
        screw_i=next(i for i,item in enumerate(found['features']) if not item['pocket'])
        labels=np.frombuffer(base64.b64decode(found['mesh']['face_features']),dtype='<i4')
        pocket=self.cap.features[pocket_i]
        floors=set(int(i) for i in pocket['floor_face_ids'])
        walls=set(int(i) for i in pocket['face_ids'])
        self.assertTrue(floors)
        self.assertTrue(floors.isdisjoint(walls))
        self.assertEqual(set(int(i) for i in np.flatnonzero(labels==pocket_i)),walls|floors)
        deepened=self.request({'command':'preview','feature':pocket_i,
                                'diameter':found['features'][pocket_i]['diameter'],
                                'depth':found['features'][pocket_i]['depth']+1})
        self.assertNotIn('error',deepened)
        self.assertAlmostEqual(deepened['report']['target_depth'],found['features'][pocket_i]['depth']+1)
        shared=self.request({'command':'preview','edits':[
            {'feature':screw_i,'diameter':found['features'][screw_i]['diameter']+.4,'depth':None},
            {'feature':pocket_i,'diameter':found['features'][pocket_i]['diameter']+1,
             'depth':found['features'][pocket_i]['depth']+1}]})
        self.assertIn('share a rim',shared['error'])
        self.assertIn('Hole 1',shared['error'])
        self.assertIn('Hole 2',shared['error'])

    def test_one_copy_changes_every_matching_pocket(self):
        self.v,self.f=magnet_plate()
        found=self.request({'command':'scan','object_id':'7'})
        edits=[{'feature':item['index'],'diameter':6.3,'depth':3.2}
               for item in found['features'] if item['pocket'] and abs(item['diameter']-6)<.05]
        self.assertEqual(len(edits),2)
        result=self.request({'command':'preview','edits':edits})
        self.assertNotIn('error',result)
        self.assertEqual(len(result['report']['changes']),2)
        self.assertEqual(result['report']['skipped'],[])
        self.assertTrue(all(abs(change['target_diameter']-6.3)<1e-6 and abs(change['target_depth']-3.2)<1e-6
                            for change in result['report']['changes']))
        saved=self.request({'command':'export'})
        report=json.loads(Path(saved['paths']['json']).read_text())
        self.assertEqual(len(report['openings_world_mm']),2)
        self.assertTrue(all(abs(item['diameter_after']-6.3)<1e-6 for item in report['openings_world_mm']))

    def test_uniform_scale_diameter_is_world_units(self):
        self.matrix[:3,:3]*=2
        found=self.request({'command':'scan','object_id':'7'})
        self.assertAlmostEqual(found['features'][0]['diameter'],12.)
        result=self.request({'command':'preview','feature':0,'diameter':12.4})
        self.assertAlmostEqual(result['report']['target_diameter'],12.4)
        wider=self.request({'command':'preview','feature':0,'diameter':13.1})
        self.assertNotIn('error',wider)
        self.assertAlmostEqual(wider['report']['target_diameter'],13.1)
        self.assertIn('error',self.request({'command':'preview','feature':0,'diameter':47.8}))

    def test_bound_error_uses_world_millimetres(self):
        self.matrix[:3,:3]*=2
        self.v,self.f=bracket(pocket=True)
        self.request({'command':'scan','object_id':'7'})
        error=self.request({'command':'preview','feature':0,'diameter':12.,'depth':15.8})['error']
        self.assertIn('exceeds the material under the floor', error)
        self.assertIn('15.800 mm', error)
        self.assertIn('deepest', error)
        self.assertNotIn('7.900', error)

    def test_viewer_preview_is_the_same_geometry_as_export(self):
        self.matrix[:3,:3]=[[0,-2,0],[-2,0,0],[0,0,2]]
        self.matrix[:3,3]=[150,270,3]
        scan=self.request({'command':'scan','object_id':'7'})
        view=scan['mesh']
        original=np.frombuffer(base64.b64decode(view['vertices']),dtype='<f4').reshape(-1,3)
        faces=np.frombuffer(base64.b64decode(view['faces']),dtype='<u4').reshape(-1,3)
        labels=np.frombuffer(base64.b64decode(view['face_features']),dtype='<i4')
        expected,expected_faces=world_mesh(self.cap.mesh['v'],self.cap.mesh['f'],self.matrix)
        origin=self.cap.snapshot['view_origin']
        np.testing.assert_allclose(original,expected-origin,atol=1e-5)
        np.testing.assert_array_equal(faces,expected_faces)
        np.testing.assert_array_equal(np.flatnonzero(labels==0),self.cap.features[0]['face_ids'])
        self.assertAlmostEqual(view['openings'][0]['radius'],6.)
        preview=self.request({'command':'preview','feature':0,'diameter':12.4})
        proposed=np.frombuffer(base64.b64decode(preview['mesh']['vertices']),dtype='<f4').reshape(-1,3)
        exported=self.request({'command':'export'})
        with zipfile.ZipFile(exported['paths']['3mf']) as z:
            xml=ET.fromstring(z.read('3D/3dmodel.model'))
        ns={'m':'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'}
        saved=np.array([[float(p.attrib[a]) for a in ['x','y','z']] for p in xml.findall('.//m:vertex',ns)])
        np.testing.assert_allclose(proposed,saved-origin,atol=1e-5)
        moved=np.flatnonzero(np.any(proposed!=original,axis=1))
        np.testing.assert_array_equal(moved,self.cap.features[0]['vertex_ids'])

    def test_viewer_rebases_far_from_origin_coordinates(self):
        self.matrix[:3,3]=[1e9,-1e9,1e9]
        scan=self.request({'command':'scan','object_id':'7'})
        vertices=np.frombuffer(base64.b64decode(scan['mesh']['vertices']),dtype='<f4').reshape(-1,3)
        self.assertLess(np.abs(vertices).max(),20.)
        self.assertGreater(len(np.unique(vertices[:,0])),16)
        for opening in scan['mesh']['openings']:
            self.assertLess(np.abs(opening['ends']).max(),20.)

    def test_closing_panel_drops_inflight_result(self):
        started=threading.Event();release=threading.Event()
        original=self.plugin.detect_features
        def paused(mesh):started.set();release.wait(4);return original(mesh)
        self.plugin.detect_features=paused
        old=self.cap.panel
        try:
            self.cap.on_message({'command':'scan','object_id':'7'})
            self.assertTrue(started.wait(2))
            self.cap.on_close();self.execute_capability();fresh=self.cap.panel
            release.set();time.sleep(.2)
            self.assertEqual(fresh.messages,[])
            self.assertIsNone(self.cap.snapshot)
            self.assertEqual(old.messages,[])
        finally:self.plugin.detect_features=original;release.set()


class LinuxSendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        HostContractTests.setUpClass();cls.plugin=HostContractTests.plugin

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'Coupon ; Ω.stl';self.path.write_bytes(b'fixture')
        self.calls=[];self.owners={'10':(':1.10',42),'20':(':1.20',99)}
        self.fail_send=False;self.timeout=False

    def tearDown(self):self.temp.cleanup()

    def runner(self,args,**kwargs):
        import subprocess
        self.calls.append((args,kwargs))
        self.assertIn('--session',args)
        self.assertGreater(kwargs['timeout'],0);self.assertLessEqual(kwargs['timeout'],5)
        if any('.AnotherInstance' in a for a in args):
            if self.timeout:raise subprocess.TimeoutExpired(args,kwargs['timeout'])
            return types.SimpleNamespace(returncode=1 if self.fail_send else 0,stdout='')
        method=args[-1] if not args[-1].startswith('string:') else args[-2]
        if method.endswith('ListNames'):
            text='array [ '+''.join('string "com.orcaslicer.OrcaSlicer.InstanceCheck.Object'+k+'"' for k in self.owners)+' ]'
        elif method.endswith('GetNameOwner'):
            key=args[-1].split('Object')[-1];text='string "'+self.owners[key][0]+'"'
        elif method.endswith('GetConnectionUnixProcessID'):
            owner=args[-1][7:];pid=next(v[1] for v in self.owners.values() if v[0]==owner);text='uint32 '+str(pid)
        else:raise AssertionError(args)
        return types.SimpleNamespace(returncode=0,stdout=text)

    def deliver(self):return self.plugin.send_linux_model(self.path,self.runner,42,'/usr/bin/dbus-send')

    def sent(self):return [a for a,k in self.calls if any('.AnotherInstance' in x for x in a)]

    def test_send_pins_current_process_owner_not_first_or_other_orca(self):
        self.owners={'20':(':1.20',99),'10':(':1.10',42)}
        self.assertTrue(self.deliver()['requested'])
        sent=self.sent();self.assertEqual(len(sent),1)
        self.assertIn('--dest=:1.10',sent[0]);self.assertNotIn('--print-reply',sent[0])
        self.assertIn('/com/orcaslicer/OrcaSlicer/InstanceCheck/Object10',sent[0])
        self.assertEqual(sent[0][-1],'string:'+self.plugin.instance_open_payload(self.path.resolve()))
        self.assertTrue(all(k['check'] is False for a,k in self.calls))

    def test_foreign_missing_and_ambiguous_listeners_refuse_without_sending(self):
        for owners in ({},{'20':(':1.20',99)}, {'10':(':1.10',42),'11':(':1.11',42)}):
            self.owners=owners;self.calls=[]
            with self.assertRaisesRegex(self.plugin.FitFixError,'exactly one'):self.deliver()
            self.assertEqual(self.sent(),[])

    def test_send_timeout_is_not_retried_and_keeps_coupon_file(self):
        self.timeout=True
        with self.assertRaisesRegex(self.plugin.FitFixError,'Check the plate before retrying'):self.deliver()
        self.assertEqual(len(self.sent()),1);self.assertTrue(self.path.is_file())

    def test_delivery_failure_is_not_retried(self):
        self.fail_send=True
        with self.assertRaisesRegex(self.plugin.FitFixError,'could not deliver'):self.deliver()
        self.assertEqual(len(self.sent()),1)

    def test_missing_file_or_unsafe_payload_stops_before_bus_access(self):
        self.path.unlink()
        with self.assertRaisesRegex(self.plugin.FitFixError,'missing'):self.deliver()
        self.path=Path(self.temp.name)/'bad\nname.stl';self.path.write_bytes(b'fixture')
        with self.assertRaisesRegex(self.plugin.FitFixError,'unsupported character'):self.deliver()
        self.assertEqual(self.calls,[])

    def test_capability_visible_on_linux_with_dbus_tool(self):
        from unittest.mock import patch
        with patch.object(self.plugin.sys,'platform','linux'),patch.object(self.plugin.shutil,'which',return_value='/usr/bin/dbus-send'):
            self.assertTrue(self.plugin.model_send_available())
        with patch.object(self.plugin.sys,'platform','linux'),patch.object(self.plugin.shutil,'which',return_value=None):
            self.assertFalse(self.plugin.model_send_available())
        with patch.object(self.plugin.sys,'platform','win32'):
            self.assertTrue(self.plugin.model_send_available())


class WindowsSendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        HostContractTests.setUpClass()
        cls.plugin=HostContractTests.plugin

    def setUp(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes=ctypes;self.wintypes=wintypes
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'FitFix copy ; Ω.stl';self.path.write_bytes(b'fixture')
        self.windows={101:(99,True),202:(42,True),203:(42,False)}
        self.messages=[];self.timeout=False
        class Function:
            def __init__(self,fn):self.fn=fn
            def __call__(self,*args):return self.fn(*args)
        def enum(callback,_):
            for hwnd in self.windows:
                if not callback(hwnd,0):return 0
            return 1
        def pid(hwnd,pointer):
            ctypes.cast(pointer,ctypes.POINTER(wintypes.DWORD)).contents.value=self.windows[hwnd][0]
            return 1
        def name(hwnd,buffer,length):buffer.value='wxWindowNR';return len(buffer.value)
        class Packet(ctypes.Structure):
            _fields_=[('kind',ctypes.c_size_t),('size',wintypes.DWORD),('data',ctypes.c_void_p)]
        def send(hwnd,message,unused,address,flags,timeout,reply):
            data=ctypes.cast(address,ctypes.POINTER(Packet)).contents
            self.messages.append({'hwnd':hwnd,'message':message,'kind':data.kind,'size':data.size,
                                  'text':ctypes.wstring_at(data.data),'flags':flags,'timeout':timeout})
            return 0 if self.timeout else 1
        self.user=types.SimpleNamespace(EnumWindows=Function(enum),GetWindowThreadProcessId=Function(pid),
            GetClassNameW=Function(name),GetPropW=Function(lambda h,n:1 if self.windows[h][1] else 0),
            SendMessageTimeoutW=Function(send))
        self.kernel=types.SimpleNamespace(GetCurrentProcessId=Function(lambda:42))

    def tearDown(self):self.temp.cleanup()

    def deliver(self):return self.plugin.send_windows_model(self.path,self.user,self.kernel)

    def test_targets_only_the_current_process_main_window(self):
        self.assertTrue(self.deliver()['requested'])
        self.assertEqual(len(self.messages),1)
        m=self.messages[0]
        self.assertEqual(m['hwnd'],202);self.assertEqual(m['message'],0x004A)
        self.assertEqual(m['kind'],1);self.assertEqual(m['timeout'],5000)
        self.assertEqual(m['text'],self.plugin.instance_open_payload(self.path.resolve()))
        self.assertGreater(m['size'],len(m['text']))

    def test_missing_current_process_window_refuses_delivery(self):
        del self.windows[202]
        with self.assertRaisesRegex(self.plugin.FitFixError,'exactly one'):self.deliver()
        self.assertEqual(self.messages,[])

    def test_ambiguous_main_windows_refuse_delivery(self):
        self.windows[204]=(42,True)
        with self.assertRaisesRegex(self.plugin.FitFixError,'exactly one'):self.deliver()
        self.assertEqual(self.messages,[])

    def test_timeout_does_not_retry_or_remove_saved_model(self):
        self.timeout=True
        with self.assertRaisesRegex(self.plugin.FitFixError,'Check the plate before retrying'):self.deliver()
        self.assertEqual(len(self.messages),1);self.assertTrue(self.path.exists())

    def test_missing_or_non_stl_model_refused(self):
        self.path.unlink()
        with self.assertRaisesRegex(self.plugin.FitFixError,'missing'):self.deliver()
        self.path=Path(self.temp.name)/'not-a-model.exe';self.path.write_bytes(b'fixture')
        with self.assertRaisesRegex(self.plugin.FitFixError,'missing'):self.deliver()
        self.assertEqual(self.messages,[])

    def test_payload_escapes_windows_paths_and_keeps_unicode(self):
        path='C:\\Users\\Name\\copy ; Ω.stl'
        payload=self.plugin.instance_open_payload(path)
        self.assertEqual(payload,'"orca-slicer";"C:\\\\Users\\\\Name\\\\copy ; Ω.stl"')
        self.assertIn('\\"',self.plugin.instance_open_payload('quoted"name.stl'))
        with self.assertRaises(self.plugin.FitFixError):self.plugin.instance_open_payload('bad\npath.stl')


if __name__=='__main__':unittest.main(verbosity=2)

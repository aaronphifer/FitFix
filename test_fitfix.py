# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
import importlib.util
import base64
import json
import math
import struct
import os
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
from fixtures import bracket,chamfered,counterbore,magnet_plate,staggered,two_faces
from io_mesh import change_summary, export_result
from calibration import calibration_mesh,profile_updates,atomic_json,validated_fit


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

    def test_nut_coupon_has_hex_pockets_sized_across_flats(self):
        v,f,report=calibration_mesh({'printer':'Q2','material':'PLA','kind':'nut','diameter':5.5,'depth':2.4,
                                     'clearance':{'nut':{'diameter':.2,'depth':.2}},'step':.1})
        self.assertEqual(report['shape'],'hex')
        prepare_mesh(v,f)  # Closed, consistently wound, positive volume.
        floor=report['pocket_depth']
        height=max(4.,floor+2.)
        for row,i in zip(report['samples'],range(5)):
            x=(i-2)*report['size_mm'][0]/5
            cell=v[(np.abs(v[:,0]-x)<8)&(np.abs(v[:,1])<8)&(np.abs(v[:,2]-(height-floor))<1e-9)]
            apothem=row['diameter']/2
            self.assertAlmostEqual(np.abs(cell[:,0]-x).max(),apothem,places=6)
            self.assertAlmostEqual(np.abs(cell[:,1]).max(),apothem/math.cos(math.pi/6),places=6)
        self.assertAlmostEqual(report['samples'][2]['diameter'],5.7)

    def test_screw_presets_give_iso_normal_fit_holes_and_keep_depth(self):
        screws={p['id']:p for p in PRESETS if p['kind']=='screw'}
        self.assertEqual(sorted(screws),['screw-m2','screw-m2.5','screw-m3','screw-m4','screw-m5','screw-m6'])
        m3=screws['screw-m3']
        self.assertTrue(m3['keep_depth'])
        self.assertAlmostEqual(preset_target(m3,m3['clearance_diameter'],m3['clearance_depth'])['diameter'],3.4)
        self.assertFalse(next(p for p in PRESETS if p['kind']=='magnet')['keep_depth'])

    def test_screw_coupon_spans_close_to_loose_fit(self):
        _,_,report=calibration_mesh({'printer':'Q2','material':'PLA','kind':'screw','diameter':3,'depth':4,
                                     'clearance':{'screw':{'diameter':.4,'depth':0}},'step':.1})
        self.assertEqual(report['shape'],'round')
        self.assertEqual([round(r['diameter'],2) for r in report['samples']],[3.2,3.3,3.4,3.5,3.6])

    def test_nut_kind_has_default_clearance_and_presets(self):
        fit=validated_fit({})
        self.assertEqual(set(fit['clearance']),{'magnet','insert','nut','screw'})
        self.assertAlmostEqual(fit['clearance']['screw']['diameter'],.4)
        self.assertAlmostEqual(fit['clearance']['nut']['diameter'],.2)
        m3=next(p for p in PRESETS if p['id']=='nut-m3')
        self.assertEqual((m3['kind'],m3['diameter'],m3['depth']),('nut',5.5,2.4))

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

    def test_hexagonal_hole_is_found_and_sized_across_flats(self):
        # A hex opening (nut trap, or a coarse $fn=6 hole) fits hardware across its flats.
        v,f=bracket(segments=6)
        found=detect_features(prepare_mesh(v,f))
        self.assertEqual(len(found),1)
        self.assertEqual(found[0]['sides'],6)
        self.assertAlmostEqual(found[0]['radius']*2,6.)
        self.assertAlmostEqual(fit_radius(found[0])*2,6*math.cos(math.pi/6),places=6)

    def test_coarse_polygon_holes_are_found_with_their_fit_diameter(self):
        for sides in (5,6,8,10,12,14,16,24,32):
            for hole in (3.2,6.):
                with self.subTest(sides=sides,hole=hole):
                    found=detect_features(prepare_mesh(*bracket(hole=hole,segments=sides)))
                    self.assertEqual(len(found),1)
                    self.assertEqual(found[0]['sides'],sides)
                    self.assertAlmostEqual(fit_radius(found[0])*2,hole*math.cos(math.pi/sides),places=6)

    def test_fine_tessellation_keeps_the_nominal_diameter(self):
        for sides in (48,64,128):
            found=detect_features(prepare_mesh(*bracket(hole=6.,segments=sides)))
            self.assertAlmostEqual(fit_radius(found[0])*2,6.,places=7)

    def test_square_openings_are_not_round(self):
        self.assertEqual(detect_features(prepare_mesh(*bracket(segments=4))),[])

    def test_coarse_hole_resizes_to_the_fit_diameter(self):
        mesh=prepare_mesh(*bracket(hole=6.,segments=8))
        q=detect_features(mesh)[0]
        out,report=resize_feature(mesh,q,6.4)
        self.assertAlmostEqual(report['old_diameter'],6*math.cos(math.pi/8),places=6)
        self.assertAlmostEqual(report['target_diameter'],6.4)
        self.assertAlmostEqual(report['corner_diameter_after'],6.4/math.cos(math.pi/8),places=6)
        again=detect_features(prepare_mesh(out,mesh['f']))[0]
        self.assertEqual(again['sides'],8)
        self.assertAlmostEqual(fit_radius(again)*2,6.4,places=7)

    def test_coarse_hole_wall_limit_is_reported_as_a_fit_diameter(self):
        mesh=prepare_mesh(*bracket(hole=6.,width=12.,segments=8))
        q=detect_features(mesh)[0]
        room=feature_room(mesh,q)
        limit=fit_radius(q)*2+2*(room['wall_clearance']-.25)
        with self.assertRaises(FitFixError) as caught:
            resize_feature(mesh,q,limit+.3)
        bounds=caught.exception.bounds
        self.assertEqual(bounds['kind'],'wall')
        self.assertAlmostEqual(bounds['requested_diameter'],limit+.3)
        self.assertAlmostEqual(bounds['limit_diameter'],limit,delta=.05)
        resize_feature(mesh,q,limit-.05)  # Just inside the reported limit is accepted.

    def test_chamfered_hole_resizes_with_its_chamfer(self):
        mesh=prepare_mesh(*chamfered())
        skipped=[]
        found=detect_features(mesh,skipped)
        self.assertEqual(skipped,[])
        self.assertEqual(len(found),1)
        q=found[0]
        self.assertAlmostEqual(fit_radius(q)*2,6.,places=6)
        self.assertEqual(q['mouth'],(0.,1.))
        self.assertAlmostEqual(feature_depth(q),8.,places=6)
        out,report=resize_feature(mesh,q,6.4)
        self.assertAlmostEqual(report['old_depth'],8.,places=6)
        # The mouth moves out by the same 0.2 mm, so the chamfer keeps its 45 degrees.
        mouth=out[q['rim_vertex_ids']]
        self.assertTrue(np.allclose(np.linalg.norm(mouth[:,:2],axis=1),4.2))
        self.assertTrue(np.allclose(mouth[:,2],8.))
        again=detect_features(prepare_mesh(out,mesh['f']))
        self.assertAlmostEqual(fit_radius(again[0])*2,6.4,places=6)
        self.assertAlmostEqual(again[0]['mouth'][1],1.,places=6)

    def test_chamfered_pocket_depth_counts_from_the_face(self):
        mesh=prepare_mesh(*chamfered(floor=3.))
        q=detect_features(mesh)[0]
        self.assertEqual(q['floor_end'],'low')
        self.assertAlmostEqual(feature_depth(q),5.,places=6)
        out,report=resize_feature(mesh,q,6.,target_depth=4.)
        self.assertAlmostEqual(report['target_depth'],4.,places=6)
        self.assertTrue(np.allclose(out[q['floor_vertex_ids'],2],4.))

    def test_bore_ending_on_a_sloped_face_slides_along_it(self):
        # A wavy chamfer is not a surface of revolution, so its inner edge
        # stays on the chamfer surface instead of the chamfer moving whole.
        mesh=prepare_mesh(*chamfered(wave=.3))
        q=detect_features(mesh)[0]
        self.assertEqual(q['rim_vertex_ids'].size,0)
        ring=q['slope_vertex_ids']
        self.assertEqual(len(ring),48)
        out,report=resize_feature(mesh,q,6.2)
        # About a 45-degree cone (the wave tilts it locally): growing the
        # radius 0.1 mm raises the ring about 0.1 mm.
        self.assertTrue(np.allclose(out[ring,2]-mesh['v'][ring,2],.1,atol=.04))
        self.assertTrue(np.allclose(np.linalg.norm(out[ring,:2],axis=1),3.1))

    def test_steep_wavy_flare_is_reported_as_skipped(self):
        skipped=[]
        # Nearly parallel to the bore and not revolved: it reads as a tapered wall.
        found=detect_features(prepare_mesh(*chamfered(wave=.3,flare=.1)),skipped)
        self.assertEqual(found,[])
        self.assertEqual([s['reason'] for s in skipped],['uneven'])
        self.assertIn('chamfered',SKIP_REASONS['bevel'])

    def test_leaning_wall_triangles_on_a_straight_bore_are_found(self):
        # Every wall vertex is on the cylinder; only the triangulation leans.
        mesh=prepare_mesh(*staggered())
        tilt=np.abs(mesh['normals'][:,2])
        self.assertTrue(np.any((tilt>1e-3)&(tilt<.99)))
        skipped=[]
        found=detect_features(mesh,skipped)
        self.assertEqual(len(found),1)
        self.assertEqual(skipped,[])
        q=found[0]
        self.assertAlmostEqual(fit_radius(q)*2,6.,places=6)
        self.assertAlmostEqual(q['high']-q['low'],8.,places=6)
        self.assertIsNone(q['floor_end'])
        out,report=resize_feature(mesh,q,6.4)
        # The middle ring moves with the rest of the wall: the bore stays straight.
        walls=out[q['vertex_ids']]
        self.assertTrue(np.allclose(np.linalg.norm(walls[:,:2],axis=1),3.2))
        self.assertLess(report['after_volume'],report['before_volume'])
        again=detect_features(prepare_mesh(out,mesh['f']))
        self.assertAlmostEqual(fit_radius(again[0])*2,6.4,places=6)

    def test_tapered_bore_is_reported_not_dropped(self):
        skipped=[]
        found=detect_features(prepare_mesh(*staggered(taper=.3)),skipped)
        self.assertEqual(found,[])
        self.assertEqual([s['reason'] for s in skipped],['uneven'])
        self.assertIn('tapered',SKIP_REASONS['uneven'])

    def test_badly_damaged_mesh_is_refused(self):
        v,f=bracket()
        with self.assertRaisesRegex(FitFixError,'closed, manifold'):prepare_mesh(v,f[::3])
        flipped=f.copy();flipped[::4]=flipped[::4][:,[0,2,1]]
        with self.assertRaisesRegex(FitFixError,'winding'):prepare_mesh(v,flipped)

    def test_gap_touching_a_hole_skips_only_that_hole(self):
        v,f=bracket()
        # The last triangle is on the bottom face, against the bore's lower rim.
        mesh=prepare_mesh(v,f[:-1])
        skipped=[]
        self.assertEqual(detect_features(mesh,skipped),[])
        self.assertEqual([s['reason'] for s in skipped],['mesh'])
        self.assertIn('damaged',SKIP_REASONS['mesh'])

    def test_defect_away_from_holes_leaves_them_editable(self):
        v,f=magnet_plate()
        clean=detect_features(prepare_mesh(v,f))
        # Drop the outermost side triangle, far from every opening.
        centroid_x=v[f].mean(axis=1)[:,0]
        far=int(np.argmax(centroid_x))
        mesh=prepare_mesh(v,np.delete(f,far,axis=0))
        self.assertTrue(mesh['defect'].any())
        skipped=[]
        found=detect_features(mesh,skipped)
        self.assertEqual(len(found),len(clean))
        self.assertEqual(skipped,[])
        through=min(found,key=lambda q:q['center'][0])
        out,report=resize_feature(mesh,through,fit_radius(through)*2+.4)
        self.assertLess(report['after_volume'],report['before_volume'])

    def test_reversed_mesh_is_refused(self):
        v,f=bracket()
        with self.assertRaises(FitFixError):prepare_mesh(v,f[:,[0,2,1]])

    def test_one_flipped_triangle_away_from_the_hole_is_tolerated(self):
        v,f=magnet_plate()
        clean=detect_features(prepare_mesh(v,f))
        far=int(np.argmax(v[f].mean(axis=1)[:,0]))  # On the outer side face.
        f[far]=f[far,[0,2,1]]
        mesh=prepare_mesh(v,f)
        self.assertEqual(int(mesh['defect'].sum()),4)  # It and its three neighbours.
        self.assertEqual(len(detect_features(mesh)),len(clean))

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
            # Orca lists the import by file name: it must say what changed.
            self.assertRegex(Path(paths['stl']).name,r'^Part_name-FitFix-6\.00to6\.40mm-[0-9a-f]{6}\.stl$')
            named=export_result(folder,'Basev8.stl',out,mesh['f'],report)
            self.assertTrue(Path(named['stl']).name.startswith('Basev8-FitFix-'))

    def test_change_summary_names_the_change(self):
        hole=lambda d0,d1,h0=2.5,h1=2.5:{'diameter_before':d0,'diameter_after':d1,'depth_before':h0,'depth_after':h1}
        self.assertEqual(change_summary({'openings_world_mm':[hole(16.7,16.9)]}),'16.70to16.90mm')
        self.assertEqual(change_summary({'openings_world_mm':[hole(16.7,16.9)]*2}),'16.70to16.90mm-x2')
        self.assertEqual(change_summary({'openings_world_mm':[hole(6,6,2,3.2)]}),'depth2.00to3.20mm')
        self.assertEqual(change_summary({'openings_world_mm':[hole(3.4,3.6),hole(6,6.2)]}),'2holes')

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
        # 32 facets: the flats (what hardware fits) hit the target; corners sit further out.
        self.assertEqual(sorted(round(fit_radius(q)*2,3) for q in again),[7.,8.])
        self.assertTrue(all(q['radius']>fit_radius(q) for q in again))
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
        # Host tests never open the real session bus; send doubles receive no channel.
        self._open_channel=self.plugin.open_send_channel;self.plugin.open_send_channel=lambda:None
        self.cap=self.plugin.FitFixCapability();self.execute_capability()

    def execute_capability(self):
        # Orca audits execute(), but not the later HTML panel message handler.
        self.callback_context.active=True
        try:return self.cap.execute()
        finally:self.callback_context.active=False

    def tearDown(self):
        self.plugin.open_send_channel=self._open_channel
        self.temp.cleanup()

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
        self.plugin.send_model_to_this_orca=lambda path,channel=None:calls.append(path) or {'requested':True}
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
        def send(path,channel=None):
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
        def fail(path,channel=None):raise self.plugin.FitFixError('Import timed out. Check the plate before retrying.')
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

    def test_objects_reply_fills_the_fit_setup_from_orca_presets(self):
        bundle=types.SimpleNamespace(
            printers=types.SimpleNamespace(selected_preset_name=lambda:'Bambu Lab P1S 0.4 nozzle'),
            current_filament_preset_names=lambda:['Bambu PLA Basic @BBL P1S','PETG'],
            full_config_value=lambda key:'0.4,0.6' if key=='nozzle_diameter' else None)
        self.orca.host.preset_bundle=lambda:bundle
        try:
            reply=self.request({'command':'objects'})
            self.assertEqual(reply['setup'],{'printer':'Bambu Lab P1S 0.4 nozzle',
                                             'material':'Bambu PLA Basic @BBL P1S','nozzle':.4})
            def broken():raise RuntimeError('GUI not ready')
            self.orca.host.preset_bundle=broken
            self.assertIsNone(self.request({'command':'objects'})['setup'])
        finally:
            del self.orca.host.preset_bundle

    def test_scan_reports_fit_diameter_sides_and_skipped_openings(self):
        self.v,self.f=bracket(hole=6.,segments=8)
        scan=self.request({'command':'scan','object_id':'7'})
        opening=scan['features'][0]
        self.assertTrue(opening['faceted'])
        self.assertEqual(opening['sides'],8)
        self.assertAlmostEqual(opening['diameter'],6*math.cos(math.pi/8),places=6)
        self.assertAlmostEqual(opening['corner_diameter'],6.,places=6)
        self.assertEqual(scan['skipped'],[])
        self.v,self.f=staggered(taper=.3)
        scan=self.request({'command':'scan','object_id':'7'})
        self.assertEqual(scan['features'],[])
        self.assertEqual([s['reason'] for s in scan['skipped']],['uneven'])
        self.assertIn('tapered',scan['skipped'][0]['text'])

    def test_closing_panel_drops_inflight_result(self):
        started=threading.Event();release=threading.Event()
        original=self.plugin.detect_features
        def paused(mesh,*rest):started.set();release.wait(4);return original(mesh,*rest)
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


class FakeSessionBus:
    """A session bus on one end of a socket pair, speaking real D-Bus framing.

    owners maps an InstanceCheck suffix to (unique name, pid). It answers Hello,
    ListNames, GetNameOwner, GetConnectionUnixProcessID and GetId, records every
    call, and can stall (timeout) or hang up before AnotherInstance (drop).
    """

    def __init__(self,plugin,owners,stall_on=None,drop_before_send=False):
        import socket as sk
        self.plugin=plugin;self.owners=owners;self.stall_on=stall_on;self.drop=drop_before_send
        self.client,self.server=sk.socketpair(sk.AF_UNIX,sk.SOCK_STREAM)
        self.calls=[];self.closed=threading.Event()
        self.thread=threading.Thread(target=self.serve,daemon=True);self.thread.start()

    def recv(self,n):
        data=b''
        while len(data)<n:
            chunk=self.server.recv(n-len(data))
            if not chunk:raise EOFError
            data+=chunk
        return data

    def reply(self,serial,signature,values):
        W=self.plugin._Writer;body=W()
        for code,value in zip(signature.replace('as','A'),values):
            if code=='A':
                inner=W();inner.b=bytearray(body.b)
                body.u32(0);at=len(body.b)-4;start=len(body.b)
                for item in value:body.string(item)
                struct.pack_into('<I',body.b,at,len(body.b)-start)
            elif code=='s':body.string(value)
            elif code=='u':body.u32(value)
        w=W();w.b+=b'l';w.byte(2);w.byte(0);w.byte(1);w.u32(len(body.b));w.u32(9000+serial)
        w.u32(0);at=len(w.b)-4;w.align(8);start=len(w.b)
        for code,kind,value in ((5,'u',serial),(8,'g',signature)):
            w.align(8);w.byte(code);w.variant(kind,value)
        struct.pack_into('<I',w.b,at,len(w.b)-start);w.align(8)
        self.server.sendall(bytes(w.b+body.b))

    def serve(self):
        try:
            line=b''
            while not line.endswith(b'\r\n'):line+=self.recv(1)
            assert line.startswith(b'\0AUTH EXTERNAL '),line
            self.server.sendall(b'OK 0123456789abcdef0123456789abcdef\r\n')
            assert self.recv(7)==b'BEGIN\r\n'
            while True:
                head=self.recv(16);body_length,serial,fields_length=struct.unpack('<III',head[4:16])
                padded=fields_length+((-(16+fields_length))%8);rest=self.recv(padded+body_length)
                r=self.plugin._Reader(head+rest,True);r.pos=16;fields={}
                while r.pos<16+fields_length:
                    r.align(8);code=r.byte();fields[code]=r.value(r.signature())
                args=self.plugin._parse_body(self.plugin._Reader(rest[padded:],True),fields.get(8,''))
                member=fields[3];self.calls.append({'member':member,'dest':fields.get(6),'path':fields.get(1),
                    'interface':fields.get(2),'args':args,'no_reply':bool(head[2]&1)})
                if member==self.stall_on:time.sleep(2);return
                if member=='Hello':self.reply(serial,'s',[':1.99'])
                elif member=='ListNames':
                    self.reply(serial,'as',[['org.freedesktop.DBus',':1.5']+['com.orcaslicer.OrcaSlicer.InstanceCheck.Object'+k for k in self.owners]])
                elif member=='GetNameOwner':self.reply(serial,'s',[self.owners[args[0].split('Object')[-1]][0]])
                elif member=='GetConnectionUnixProcessID':
                    self.reply(serial,'u',[next(p for o,p in self.owners.values() if o==args[0])])
                    if self.drop and sum(c['member']=='GetConnectionUnixProcessID' for c in self.calls)==len(self.owners):
                        self.server.close();return
                elif member=='GetId':self.reply(serial,'s',['abc'])
        except (EOFError,OSError,AssertionError):
            pass
        finally:
            try:self.server.close()
            except OSError:pass
            self.closed.set()


class LinuxSendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        HostContractTests.setUpClass();cls.plugin=HostContractTests.plugin

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'Coupon ; Ω.stl';self.path.write_bytes(b'fixture')
        self.owners={'10':(':1.10',42),'20':(':1.20',99)}

    def tearDown(self):self.temp.cleanup()

    def deliver(self,**options):
        self.bus=FakeSessionBus(self.plugin,self.owners,**options)
        try:return self.plugin.send_linux_model(self.path,self.bus.client,own_pid=42,timeout=1.)
        finally:self.bus.closed.wait(3)

    def sent(self):return [c for c in self.bus.calls if c['member']=='AnotherInstance']

    def test_send_pins_current_process_owner_not_first_or_other_orca(self):
        self.owners={'20':(':1.20',99),'10':(':1.10',42)}
        self.assertTrue(self.deliver()['requested'])
        sent=self.sent();self.assertEqual(len(sent),1)
        self.assertEqual(sent[0]['dest'],':1.10');self.assertTrue(sent[0]['no_reply'])
        self.assertEqual(sent[0]['path'],'/com/orcaslicer/OrcaSlicer/InstanceCheck/Object10')
        self.assertEqual(sent[0]['interface'],'com.orcaslicer.OrcaSlicer.InstanceCheck.Object10')
        self.assertEqual(sent[0]['args'],[self.plugin.instance_open_payload(self.path.resolve())])
        self.assertEqual([c['member'] for c in self.bus.calls][:2],['Hello','ListNames'])

    def test_channel_is_always_closed(self):
        self.deliver()
        with self.assertRaises(OSError):self.bus.client.send(b'x')

    def test_foreign_missing_and_ambiguous_listeners_refuse_without_sending(self):
        for owners in ({},{'20':(':1.20',99)},{'10':(':1.10',42),'11':(':1.11',42)}):
            self.owners=owners
            with self.assertRaisesRegex(self.plugin.FitFixError,'exactly one'):self.deliver()
            self.assertEqual(self.sent(),[])

    def test_bus_timeout_before_sending_sends_nothing_and_keeps_file(self):
        with self.assertRaisesRegex(self.plugin.FitFixError,'Nothing was sent'):self.deliver(stall_on='ListNames')
        self.assertEqual(self.sent(),[]);self.assertTrue(self.path.is_file())

    def test_delivery_failure_is_not_retried(self):
        with self.assertRaisesRegex(self.plugin.FitFixError,'could not deliver'):self.deliver(drop_before_send=True)
        self.assertEqual(self.sent(),[])

    def test_missing_file_or_unsafe_payload_stops_before_bus_access(self):
        self.path.unlink()
        with self.assertRaisesRegex(self.plugin.FitFixError,'missing'):self.deliver()
        self.assertEqual(self.bus.calls,[])
        self.path=Path(self.temp.name)/'bad\nname.stl';self.path.write_bytes(b'fixture')
        with self.assertRaisesRegex(self.plugin.FitFixError,'unsupported character'):self.deliver()
        self.assertEqual(self.bus.calls,[])

    def test_session_bus_address_forms(self):
        f=self.plugin.session_bus_address
        self.assertEqual(f({'DBUS_SESSION_BUS_ADDRESS':'unix:path=/run/user/1000/bus'}),'/run/user/1000/bus')
        self.assertEqual(f({'DBUS_SESSION_BUS_ADDRESS':'unix:abstract=/tmp/dbus-AbC,guid=12'}),'\0/tmp/dbus-AbC')
        self.assertEqual(f({'DBUS_SESSION_BUS_ADDRESS':'tcp:host=x;unix:path=/a%20b'}),'/a b')
        self.assertIsNone(f({'DBUS_SESSION_BUS_ADDRESS':'tcp:host=x','XDG_RUNTIME_DIR':self.temp.name}))
        (Path(self.temp.name)/'bus').write_bytes(b'')
        self.assertEqual(f({'XDG_RUNTIME_DIR':self.temp.name}),str(Path(self.temp.name)/'bus'))

    def test_capability_visible_on_linux_with_a_session_bus(self):
        from unittest.mock import patch
        with patch.object(self.plugin.sys,'platform','linux'),patch.object(self.plugin,'session_bus_address',return_value='/run/user/1000/bus'):
            self.assertTrue(self.plugin.model_send_available())
        with patch.object(self.plugin.sys,'platform','linux'),patch.object(self.plugin,'session_bus_address',return_value=None):
            self.assertFalse(self.plugin.model_send_available())
        with patch.object(self.plugin.sys,'platform','win32'):
            self.assertTrue(self.plugin.model_send_available())


@unittest.skipUnless(sys.platform.startswith('linux') and os.environ.get('DBUS_SESSION_BUS_ADDRESS'),'needs a desktop session bus')
class RealSessionBusTests(unittest.TestCase):
    """Checks the built-in D-Bus framing against the machine's real bus daemon (read-only calls)."""

    @classmethod
    def setUpClass(cls):
        HostContractTests.setUpClass();cls.plugin=HostContractTests.plugin

    def test_wire_format_against_the_real_session_bus(self):
        import socket as sk
        sock=sk.socket(sk.AF_UNIX,sk.SOCK_STREAM);sock.settimeout(3);sock.connect(self.plugin.session_bus_address())
        try:
            bus=self.plugin._Bus(sock,time.monotonic()+5)
            bus.authenticate()
            unique=bus.call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','Hello')[0]
            self.assertTrue(unique.startswith(':'))
            names=bus.call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','ListNames')[0]
            self.assertIn('org.freedesktop.DBus',names);self.assertIn(unique,names)
            pid=bus.call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetConnectionUnixProcessID',(unique,))[0]
            self.assertEqual(pid,os.getpid())
            with self.assertRaises(self.plugin._BusError):
                bus.call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetNameOwner',('com.example.FitFix.DoesNotExist',))
        finally:sock.close()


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

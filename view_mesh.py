# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
"""Compact, rebased world-space mesh snapshots for FitFix's local viewer."""
import base64


def packed_array(values, dtype):
    return base64.b64encode(np.asarray(values, dtype=dtype).tobytes()).decode('ascii')


def view_mesh_payload(mesh, snapshot, features):
    vertices, faces = world_mesh(mesh['v'], mesh['f'], snapshot['matrix'])
    origin = (vertices.min(0) + vertices.max(0)) / 2
    snapshot['view_origin'] = origin
    labels = np.full(len(faces), -1, dtype='<i4')
    openings = []
    for index, feature in enumerate(features):
        labels[feature['face_ids']] = index
        rim = feature.get('rim_face_ids')
        if rim is not None and len(rim):
            labels[rim] = index
        floors = feature.get('floor_face_ids')
        if floors is not None and len(floors):
            free = labels[floors] < 0
            labels[floors[free]] = index
        points = []
        for height in [feature['low'], feature['high']]:
            point = np.zeros(3)
            point[feature['uv']] = feature['center']
            point[feature['axis']] = height
            points.append((snapshot['matrix'] @ np.r_[point, 1])[:3] - origin)
        low, high = points
        floor_end = feature.get('floor_end')
        if floor_end == 'low':
            face = (high - low).tolist()
        elif floor_end == 'high':
            face = (low - high).tolist()
        else:
            face = None
        openings.append({'ends': [p.tolist() for p in points],
                         # Rim overlay: across the flats for a faceted hole, so it hugs the walls.
                         'radius': feature.get('fit_radius', feature['radius']) * snapshot['scale'],
                         'through': floor_end is None, 'face': face})
    return {'vertices': packed_array(vertices - origin, '<f4'),
            'faces': packed_array(faces, '<u4'),
            'face_features': packed_array(labels, '<i4'),
            'vertex_count': len(vertices), 'face_count': len(faces),
            'openings': openings}


def view_proposed_payload(vertices, faces, snapshot):
    vertices, _ = world_mesh(vertices, faces, snapshot['matrix'])
    return {'vertices': packed_array(vertices - snapshot['view_origin'], '<f4')}

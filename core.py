# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
"""FitFix geometry core. No Orca calls, file writes, or live-mesh mutations."""
import hashlib
import math
import numpy as np

VERSION = '0.4.3'
MAX_FACES = 500_000
# Fewest wall facets accepted for a round opening. Exported STLs often carry
# coarse holes (OpenSCAD's defaults give small holes 5-6 sides); 4 is a square.
MIN_SIDES = 5
# Relative facet depth (1 - cos(half the widest facet angle)) at or below which
# a faceted wall counts as round, so a finely tessellated CAD hole keeps its
# nominal size. 0.25% is about 45+ sides. Resizing scales a polygon without
# changing its facet angles, so a hole is classified the same before and after.
ROUND_TOLERANCE = 0.0025
# Second pass: faces leaning up to SEED_TILT start a wall, and neighbours up to
# WALL_TILT join it when all their vertices lie on the same cylinder.
SEED_TILT = 0.1
WALL_TILT = 0.5
# A part may carry small defects away from its holes: a sliver triangle, an
# unstitched seam, a flipped face. Up to this share of faces may touch one; a
# hole whose wall, rim or floor touches a defect is skipped. Worse meshes are
# refused as before.
MAX_DEFECT_SHARE = 0.02
SKIP_REASONS = {
    'bevel': 'a chamfered, countersunk or tapered edge',
    'partial': 'a partial circle or slot',
    'rim': 'an edge that does not meet flat faces cleanly',
    'uneven': 'a wall that is tapered or not evenly round in the mesh',
    'mesh': 'a damaged mesh next to it (a gap, a sliver triangle or a flipped face)',
}


class FitFixError(ValueError):
    def __init__(self, message, bounds=None):
        super().__init__(message)
        self.bounds = bounds


def fingerprint(vertices, faces, matrix=None):
    h = hashlib.sha256()
    for a in [vertices, faces] + ([] if matrix is None else [matrix]):
        x = np.ascontiguousarray(a)
        h.update(str((x.shape, str(x.dtype))).encode())
        h.update(x.tobytes())
    return h.hexdigest()


def prepare_mesh(vertices, faces):
    v = np.array(vertices, dtype=np.float64, copy=True)
    f = np.array(faces, dtype=np.int64, copy=True)
    if v.ndim != 2 or v.shape[1] != 3 or f.ndim != 2 or f.shape[1] != 3:
        raise FitFixError('Expected a triangle mesh with 3D vertices.')
    if not 4 <= len(f) <= MAX_FACES:
        raise FitFixError(f'Use a part with 4–{MAX_FACES:,} triangles for this prototype.')
    if not np.isfinite(v).all() or f.min() < 0 or f.max() >= len(v):
        raise FitFixError('The mesh contains invalid coordinates or triangle indices.')
    # Exact welding handles STL triangle soup without rounding or snapping geometry.
    v, inverse = np.unique(v, axis=0, return_inverse=True)
    f = inverse.reshape(-1)[f]
    normals, volume, pairs, defects = topology(v, f)
    if defects['faces'].mean() > MAX_DEFECT_SHARE:
        if defects['degenerate'].any():
            raise FitFixError('The mesh has degenerate triangles; repair it before using FitFix.')
        if defects['open']:
            raise FitFixError('Use a closed, manifold mesh. FitFix does not repair open or non-manifold meshes.')
        raise FitFixError('Triangle winding is inconsistent; repair the mesh first.')
    if volume <= 1e-8:
        raise FitFixError('The mesh has reversed winding or no positive solid volume.')
    return {'v': v, 'f': f, 'normals': normals, 'volume': volume, 'pairs': pairs,
            'defect': defects['faces']}


def topology(v, f):
    """Normals, signed volume, manifold face pairs and defects.

    Pairs are the faces on each side of an edge shared by exactly two
    consistently wound triangles. Faces that are degenerate or sit on any
    other edge are defects: they are left out of pairs and never edited.
    """
    tri = v[f]
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    areas2 = np.linalg.norm(cross, axis=1)
    degenerate = areas2 < 1e-10
    edges = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    sorted_edges = np.sort(edges, axis=1)
    _, inv, counts = np.unique(sorted_edges, axis=0, return_inverse=True, return_counts=True)
    inv = inv.reshape(-1)
    direction = np.where(edges[:, 0] < edges[:, 1], 1, -1)
    winding = np.bincount(inv, weights=direction, minlength=len(counts))
    good = ((counts == 2) & (winding == 0))[inv]
    owners = np.tile(np.arange(len(f)), 3)
    defect = degenerate.copy()
    defect[owners[~good]] = True
    kept = np.flatnonzero(good)
    pairs = owners[kept[np.argsort(inv[kept], kind='stable')]].reshape(-1, 2)
    shifted = tri - v.mean(axis=0)
    volume = np.einsum('ij,ij->i', shifted[:, 0],
                       np.cross(shifted[:, 1], shifted[:, 2])).sum() / 6
    normals = np.zeros_like(cross)
    normals[~degenerate] = cross[~degenerate]/areas2[~degenerate, None]
    return normals, float(volume), pairs, {'faces': defect, 'degenerate': degenerate,
                                           'open': bool(np.any(counts != 2))}


def _components(mask, pairs):
    """Connected groups of the masked faces, each sorted, ordered by smallest face.

    Vectorised union-find: hook every edge to the smaller label, then jump
    pointers until each label is the smallest face index in its group.
    """
    faces = np.flatnonzero(mask)
    if not len(faces):
        return []
    edges = pairs[mask[pairs].all(axis=1)]
    label = np.arange(len(mask))
    while len(edges):
        a, b = label[edges[:, 0]], label[edges[:, 1]]
        if np.array_equal(a, b):
            break
        low = np.minimum(a, b)
        np.minimum.at(label, a, low)
        np.minimum.at(label, b, low)
        while True:
            jumped = label[label]
            if np.array_equal(jumped, label):
                break
            label = jumped
    roots = label[faces]
    order = np.argsort(roots, kind='stable')
    roots, ordered = roots[order], faces[order]
    cuts = np.flatnonzero(np.diff(roots))+1
    return [group.tolist() for group in np.split(ordered, cuts)]


def fit_radius(feature):
    """Radius of the largest round part that fits: the polygon's flats, not its corners."""
    return float(feature.get('fit_radius', feature['radius']))


def corner_ratio(feature):
    """Corner radius / fit radius (1 for a true circle, 1/cos(pi/n) for a regular n-gon)."""
    return float(feature['radius'])/fit_radius(feature)


def _adjacency(count, pairs):
    """Face neighbours as CSR arrays (built once per scan, not per hole)."""
    a = np.concatenate([pairs[:, 0], pairs[:, 1]])
    b = np.concatenate([pairs[:, 1], pairs[:, 0]])
    order = np.argsort(a, kind='stable')
    indptr = np.zeros(count+1, dtype=np.int64)
    np.add.at(indptr, a+1, 1)
    return np.cumsum(indptr), b[order]


def _neighbours(adjacency, faces):
    """All faces next to any of ``faces`` (with repeats)."""
    indptr, indices = adjacency
    starts, ends = indptr[faces], indptr[faces+1]
    lengths = ends-starts
    offsets = np.repeat(starts-np.cumsum(lengths)+lengths, lengths)+np.arange(lengths.sum())
    return indices[offsets]


def _fit_circle(points):
    """Least-squares circle through 2D points: (center, radius) or None."""
    origin = points.mean(axis=0)
    p = points - origin
    a = np.c_[2*p[:, 0], 2*p[:, 1], np.ones(len(p))]
    fit, _, rank, _ = np.linalg.lstsq(a, np.sum(p*p, axis=1), rcond=None)
    if rank < 3:
        return None
    radius2 = fit[2] + np.sum(fit[:2]**2)
    if radius2 <= 0:
        return None
    return fit[:2] + origin, float(np.sqrt(radius2))


def _round_tolerance(radius):
    return max(1e-4, radius*.002)


def detect_features(mesh, skipped=None):
    """Find straight round bores and flat-bottom pockets along the local axes.

    Coarse polygonal holes count as round. ``radius`` is the corner circle the
    wall vertices lie on; ``fit_radius`` is the inscribed circle, which is what
    hardware actually fits. Near misses (round walls rejected for a known
    reason) are appended to ``skipped`` when a list is given.

    Walls are found in two passes. The first takes faces exactly parallel to
    the axis. The second accepts tilted faces whose vertices still lie on one
    cylinder: exporters that place vertices at different heights around a bore
    make chord triangles that lean, although the hole itself is straight.
    Roundness is always judged from the vertices.
    """
    v, f, normals, pairs = (mesh[k] for k in ['v', 'f', 'normals', 'pairs'])
    defect = mesh.get('defect')
    if defect is None:
        defect = np.zeros(len(f), dtype=bool)
    damaged = np.zeros(len(v), dtype=bool)
    damaged[f[defect]] = True
    adjacency = _adjacency(len(f), pairs)
    features = []
    def miss(reason, axis, radius):
        if skipped is not None:
            skipped.append({'reason': reason, 'axis': axis, 'diameter': 2*radius})
    for axis in range(3):
        uv = [i for i in range(3) if i != axis]
        tilt = np.abs(normals[:, axis])
        used = defect.copy()
        deferred = []
        for exact in (True, False):
            mask = (tilt < 1e-5) if exact else (tilt < SEED_TILT)
            for group in _components(mask & ~used, pairs):
                group = np.array(group, dtype=np.int64)
                group = group[~used[group]]  # Part of it may have joined a wall grown earlier.
                if len(group) < 2*MIN_SIDES:
                    continue
                result = _bore(v, f, normals, pairs, adjacency, group, axis, uv, exact, used, damaged)
                if result is None:
                    continue
                kind, value, faces = result
                if exact and kind == 'miss':
                    deferred.append((value, faces))  # Maybe a fragment of a leaning wall.
                    continue
                used[faces] = True
                if kind == 'miss':
                    miss(value[0], axis, value[1])
                else:
                    features.append(value)
        # Exact-pass misses that the second pass did not explain stand as found.
        for value, faces in deferred:
            if not used[faces].any():
                used[faces] = True
                miss(value[0], axis, value[1])
    features.sort(key=lambda q: (q['axis'], q['center'][0], q['center'][1], q['low']))
    return features


def _grow_wall(v, f, tilt, adjacency, face_ids, uv, center, radius, used):
    """Add neighbouring faces whose three vertices lie on the same cylinder."""
    indptr, indices = adjacency
    tolerance = _round_tolerance(radius)
    inside = np.zeros(len(f), dtype=bool)
    inside[face_ids] = True
    frontier = face_ids
    while len(frontier):
        candidates = np.unique(_neighbours(adjacency, frontier))
        candidates = candidates[~inside[candidates] & ~used[candidates] & (tilt[candidates] < WALL_TILT)]
        if not len(candidates):
            break
        distance = np.linalg.norm(v[f[candidates]][:, :, uv]-center, axis=2)
        candidates = candidates[np.all(np.abs(distance-radius) <= tolerance, axis=1)]
        inside[candidates] = True
        frontier = candidates
    return np.flatnonzero(inside)


def _bore(v, f, normals, pairs, adjacency, face_ids, axis, uv, exact, used, damaged):
    """Judge one connected wall group: ('feature', dict, faces), ('miss', (reason, radius), faces) or None."""
    ids = np.unique(f[face_ids])
    circle = _fit_circle(v[ids][:, uv])
    if circle is None:
        return None
    center, radius = circle
    if not .5 <= radius <= 50:
        return None
    if not exact:
        # Growing only adds vertices on this circle, so a seed this far off can't recover.
        if np.max(np.abs(np.linalg.norm(v[ids][:, uv]-center, axis=1)-radius)) > .06*radius:
            return None
        face_ids = _grow_wall(v, f, np.abs(normals[:, axis]), adjacency, face_ids, uv, center, radius, used)
        ids = np.unique(f[face_ids])
        circle = _fit_circle(v[ids][:, uv])
        if circle is None:
            return None
        center, radius = circle
        if not .5 <= radius <= 50:
            return None
    points = v[ids][:, uv]
    distances = np.linalg.norm(points - center, axis=1)
    residual = float(np.max(np.abs(distances-radius)))
    z = v[ids, axis]
    low, high = float(z.min()), float(z.max())
    angles = np.unique(np.round(np.arctan2(points[:, 1]-center[1], points[:, 0]-center[0]), 7))
    if len(angles) < MIN_SIDES:
        return None
    gaps = np.diff(np.r_[angles, angles[0]+2*math.pi])
    full = gaps.max() <= 2*math.pi/MIN_SIDES+.0001
    wall_normals = normals[face_ids][:, uv]
    wall_normals = wall_normals/np.maximum(np.linalg.norm(wall_normals, axis=1), 1e-12)[:, None]
    centroids = v[f[face_ids]].mean(axis=1)[:, uv] - center
    centroids /= np.maximum(np.linalg.norm(centroids, axis=1), 1e-12)[:, None]
    inward = -np.sum(wall_normals*centroids, axis=1)
    if residual > _round_tolerance(radius):
        # A concave, closed ring that is not evenly round: a tapered bore or a
        # rough mesh. Say so rather than dropping it without a word.
        if not exact and full and high-low >= .25 and residual <= .06*radius and np.median(inward) >= .9:
            return 'miss', ('uneven', radius), face_ids
        return None
    if high-low < .25:
        return None
    if not full:
        return 'miss', ('partial', radius), face_ids
    # Inward wall normals distinguish cavities from cylindrical bosses.
    if np.min(inward) < .95:
        return None
    if damaged[ids].any():
        return 'miss', ('mesh', radius), face_ids
    selected = np.zeros(len(f), dtype=bool)
    selected[face_ids] = True
    boundary_pairs = pairs[selected[pairs[:, 0]] != selected[pairs[:, 1]]]
    if len(boundary_pairs) < 2*MIN_SIDES:
        return None
    adjacent = np.where(selected[boundary_pairs[:, 0]], boundary_pairs[:, 1], boundary_pairs[:, 0])
    rim_faces = rim_ids = np.empty(0, dtype=np.int64)
    mouth = (0., 0.)
    slope = None
    level = True
    for aa, bb in boundary_pairs:
        common = np.intersect1d(f[aa], f[bb])
        h = v[common, axis]
        if len(common) != 2 or not ((np.abs(h-low)<1e-5).all() or (np.abs(h-high)<1e-5).all()):
            level = False
            break
    flat = not np.any(np.abs(normals[adjacent, axis]) < .99999)
    if level and not flat:
        # A rounded or chamfered edge moves with the bore. Threads and knurls are refused.
        rim = _revolved_rim(v, f, normals, adjacency, face_ids, ids, adjacent, axis, uv,
                            center, radius, low, high, used)
        if rim is not None:
            rim_faces, rim_ids, mouth = rim
            if damaged[rim_ids].any() or damaged[f[rim_faces]].any():
                return 'miss', ('mesh', radius), face_ids
            flat = True
    if not (level and flat):
        # The bore may come out through a sloped or curved face instead.
        slope = _sloped_ends(v, f, normals, adjacency, boundary_pairs, selected, axis, uv, center, radius)
        if slope is None:
            return 'miss', ('rim' if flat else 'bevel', radius), face_ids
        if damaged[slope['ids']].any():
            return 'miss', ('mesh', radius), face_ids
    inscribed = radius*math.cos(float(gaps.max())/2)
    floor_end, floor_verts, floor_faces = _floor_cap(
        v, f, pairs, face_ids, axis, uv, center, radius, low, high, adjacency,
        openings=slope['ends'] if slope else ())
    if damaged[floor_verts].any():
        return 'miss', ('mesh', radius), face_ids
    if floor_end is not None and mouth[0 if floor_end == 'low' else 1]:
        return 'miss', ('bevel', radius), face_ids  # A rounded pocket floor edge.
    return 'feature', {'axis': axis, 'uv': uv, 'center': center,
                       'radius': radius, 'low': low, 'high': high,
                       'vertex_ids': ids, 'face_ids': face_ids,
                       'floor_end': floor_end, 'floor_vertex_ids': floor_verts,
                       'floor_face_ids': floor_faces,
                       'fit_error': residual,
                       'fit_radius': radius if 1-inscribed/radius <= ROUND_TOLERANCE else inscribed,
                       # An unevenly spaced ring of vertices is a round hole, not a polygon.
                       'sides': int(len(angles)) if gaps.max() <= 1.5*float(np.median(gaps)) else None,
                       'facet_error': radius*(1-math.cos(float(gaps.max())/2)),
                       'rim_vertex_ids': rim_ids, 'rim_face_ids': rim_faces,
                       'mouth': mouth,
                       'slope_vertex_ids': slope['ids'] if slope else np.empty(0, dtype=np.int64),
                       'slope_normals': slope['normals'] if slope else np.empty((0, 3)),
                       'sample_range': slope['sample_range'] if slope else (low, high)}, \
        np.concatenate([face_ids, rim_faces])


def _revolved_rim(v, f, normals, adjacency, wall_faces, wall_ids, adjacent, axis, uv,
                  center, radius, low, high, used):
    """A rounded or chamfered edge at the ends of a straight bore, or None.

    Returns (faces, vertices not on the wall, (extra depth at low, at high)).
    The edge must lie beyond the ends of the straight wall, be a surface of
    revolution about the bore's axis that widens steadily away from it (so
    a thread or knurl is refused), and end on one flat face outside the bore.
    """
    tolerance = _round_tolerance(radius)
    reach = 2*radius+2.
    tilt = np.abs(normals[:, axis])
    blocked = used.copy()
    blocked[wall_faces] = True
    rim = np.zeros(len(f), dtype=bool)
    frontier = np.unique(adjacent[tilt[adjacent] < .99999])
    while len(frontier):
        points = v[f[frontier]]
        r = np.linalg.norm(points[:, :, uv]-center, axis=2)
        z = points[:, :, axis]
        beyond = (z <= low+1e-5) | (z >= high-1e-5)
        ok = np.all(beyond, axis=1) & np.all(r >= radius-tolerance, axis=1) & np.all(r <= reach, axis=1)
        if not ok.all():
            return None  # The edge runs somewhere a revolved edge cannot.
        rim[frontier] = True
        candidates = np.unique(_neighbours(adjacency, frontier))
        frontier = candidates[~rim[candidates] & ~blocked[candidates] & (tilt[candidates] < .99999)]
    rim_faces = np.flatnonzero(rim)
    rim_ids = np.setdiff1d(np.unique(f[rim_faces]), wall_ids)
    if not len(rim_ids):
        return None
    # What borders the edge, other than the wall, must be flat and outside the bore.
    around = np.unique(_neighbours(adjacency, rim_faces))
    around = around[~rim[around] & ~np.isin(around, wall_faces)]
    if not len(around) or np.any(tilt[around] < .99999):
        return None
    if np.any(np.linalg.norm(v[f[around]].mean(axis=1)[:, uv]-center, axis=1) < radius):
        return None
    mouth = [0., 0.]
    rim_z = v[rim_ids, axis]
    rim_r = np.linalg.norm(v[rim_ids][:, uv]-center, axis=1)
    flat_next_to_wall = adjacent[tilt[adjacent] >= .99999]
    for end, (height, sign) in enumerate(((low, -1.), (high, 1.))):
        here = sign*(rim_z-height) > 1e-5
        if not here.any():
            continue
        # A wall end has either a flat rim or a revolved edge, not a mix.
        if np.any(np.abs(v[f[flat_next_to_wall], axis]-height).min(axis=1) < 1e-5):
            return None
        d, r = sign*(rim_z[here]-height), rim_r[here]
        order = np.argsort(d+r, kind='stable')
        if np.any(np.diff(d[order]) < -tolerance) or np.any(np.diff(r[order]) < -tolerance):
            return None  # Not a steadily widening profile: a thread or a knurl.
        face = height+sign*float(d.max())
        ends_here = around[np.abs(v[f[around], axis]-face).max(axis=1) < 1e-5]
        others = around[sign*(v[f[around], axis].mean(axis=1)-height) > 1e-5]
        if len(ends_here) != len(others):
            return None  # The edge does not end on one flat face.
        mouth[end] = float(d.max())
    return rim_faces, rim_ids, (mouth[0], mouth[1])


def _sloped_ends(v, f, normals, adjacency, boundary_pairs, selected, axis, uv, center, radius):
    """Ends of a straight bore that come out through a sloped or curved face.

    The wall must have exactly two boundary loops, one at each end. A loop
    that is not one flat face across the axis must border faces that lie
    outside the bore and lean no further than about 78 degrees from square
    to it. Each of its vertices is kept on those faces when the bore changes
    size. Returns None when that does not hold.
    """
    edges = []
    for aa, bb in boundary_pairs:
        common = np.intersect1d(f[aa], f[bb])
        if len(common) != 2:
            return None
        edges.append(common)
    edges = np.array(edges)
    # Group the boundary edges into loops.
    loop_of = {}
    def find(i):
        while loop_of.setdefault(i, i) != i:
            loop_of[i] = loop_of[loop_of[i]]
            i = loop_of[i]
        return i
    for a, b in edges:
        ra, rb = find(int(a)), find(int(b))
        if ra != rb:
            loop_of[rb] = ra
    roots = {find(i) for i in list(loop_of)}
    if len(roots) != 2:
        return None
    outer = np.where(selected[boundary_pairs[:, 0]], boundary_pairs[:, 1], boundary_pairs[:, 0])
    loops = []
    for root in roots:
        members = np.array(sorted(i for i in list(loop_of) if find(i) == root), dtype=np.int64)
        loops.append((float(v[members, axis].mean()), members))
    loops.sort(key=lambda item: item[0])
    ids, vertex_normals, ends = [], [], []
    sample = []
    indptr, indices = adjacency
    for end, (_, members) in zip(('low', 'high'), loops):
        z = v[members, axis]
        faces_here = outer[np.isin(edges, members).all(axis=1)]
        tilt = np.abs(normals[faces_here, axis])
        if np.ptp(z) < 1e-5 and np.all(tilt >= .99999):
            sample.append(float(z.mean()))
            continue
        # The faces around this end: everything touching its vertices except the wall.
        touching = np.flatnonzero(np.isin(f, members).any(axis=1) & ~selected)
        if np.any(np.abs(normals[touching, axis]) < .2):
            return None
        centroid = np.linalg.norm(v[f[touching]].mean(axis=1)[:, uv]-center, axis=1)
        if np.any(centroid < radius):
            return None  # A floor, or something inside the bore.
        # Average the surface normal at each vertex, weighted by face area.
        area = np.zeros((len(v), 3))
        tri = v[f[touching]]
        weighted = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
        for corner in range(3):
            np.add.at(area, f[touching, corner], weighted)
        n = area[members]
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
        if np.any(np.abs(n[:, axis]) < .2):
            return None
        ids.append(members)
        vertex_normals.append(n)
        ends.append(end)
        # Clearance rays stay where the wall is whole all the way round.
        sample.append(float(z.max() if end == 'low' else z.min()))
    if not ids:
        return None
    if sample[1]-sample[0] <= 0:
        return None
    return {'ids': np.concatenate(ids), 'normals': np.vstack(vertex_normals), 'ends': tuple(ends),
            'sample_range': (sample[0], sample[1])}


def feature_depth(feature):
    """Depth from the outer face, counting a rounded or chamfered mouth."""
    return feature['high']-feature['low']+sum(feature.get('mouth', (0., 0.)))


def _floor_cap(v, f, pairs, wall_faces, axis, uv, center, radius, low, high, adjacency=None, openings=()):
    """Return the flat interior cap of a pocket, or nothing for a through hole.

    A floor is the set of faces at one end whose surface lies inside the bore.
    An opening rim lies outside the bore. Exactly one floor means a pocket.
    """
    selected = np.zeros(len(f), dtype=bool)
    selected[wall_faces] = True
    boundary = pairs[selected[pairs[:, 0]] != selected[pairs[:, 1]]]
    adjacent = np.unique(np.where(selected[boundary[:, 0]], boundary[:, 1], boundary[:, 0]))
    ends = {}
    for name, height in (('low', low), ('high', high)):
        if name in openings:
            ends[name] = ([], False, height)  # Comes out through a sloped face.
            continue
        on_end = [int(face) for face in adjacent
                  if np.count_nonzero(np.abs(v[f[face], axis]-height) < 1e-5) >= 2]
        if not on_end:
            return None, np.empty(0, np.int64), np.empty(0, np.int64)
        radial = np.linalg.norm(v[f[on_end]].mean(1)[:, uv]-center, axis=1)
        ends[name] = (on_end, bool(np.median(radial) < radius*.98), height)
    inward = [name for name, info in ends.items() if info[1]]
    if len(inward) != 1:
        return None, np.empty(0, np.int64), np.empty(0, np.int64)
    floor_end = inward[0]
    height = ends[floor_end][2]
    wall = set(int(i) for i in np.asarray(wall_faces).tolist())
    indptr, indices = adjacency if adjacency is not None else _adjacency(len(f), pairs)
    seen = set(ends[floor_end][0])
    stack = list(seen)
    while stack:
        face = stack.pop()
        for other in indices[indptr[face]:indptr[face+1]].tolist():
            if other in seen or other in wall:
                continue
            if np.max(np.abs(v[f[other], axis]-height)) < 1e-4:
                seen.add(other)
                stack.append(other)
    floor_faces = np.array(sorted(seen), dtype=np.int64)
    return floor_end, np.unique(f[floor_faces]), floor_faces


def describe_bounds(bounds, scale=1.):
    """User-facing limit text. Distances in bounds are mesh units; scale converts them to world mm."""
    if not bounds:
        return None
    kind = bounds.get('kind')

    def mm(key):
        value = bounds.get(key)
        return None if value is None else float(value)*scale

    if kind == 'wall':
        requested, remaining, minimum = mm('requested_diameter'), mm('remaining'), mm('minimum')
        limit = max(mm('limit_diameter'), 0)
        if remaining < 0:
            return (f'Ø {requested:.3f} mm exceeds the material beside this opening. '
                    f'The new wall would pass the nearest sampled surface by about {abs(remaining):.2f} mm. '
                    f'The largest diameter this sample allows is about {limit:.2f} mm.')
        return (f'Ø {requested:.3f} mm exceeds the material beside this opening. '
                f'About {remaining:.2f} mm of wall clearance would remain, under the {minimum:.2f} mm minimum. '
                f'The largest diameter this sample allows is about {limit:.2f} mm.')
    if kind == 'floor':
        requested, remaining, minimum = mm('requested_depth'), mm('remaining'), mm('minimum')
        limit = max(mm('limit_depth'), 0)
        if remaining < 0:
            return (f'A depth of {requested:.3f} mm exceeds the material under the floor. '
                    f'The floor would pass through the outside by about {abs(remaining):.2f} mm. '
                    f'The deepest this sample allows is about {limit:.2f} mm.')
        return (f'A depth of {requested:.3f} mm exceeds the material under the floor. '
                f'About {remaining:.2f} mm would remain, under the {minimum:.2f} mm minimum. '
                f'The deepest this sample allows is about {limit:.2f} mm.')
    if kind == 'shallow':
        return (f'A depth of {mm("requested_depth"):.3f} mm is shallower than the {mm("minimum"):.2f} mm minimum for a pocket. '
                'Use a deeper pocket.')
    if kind == 'envelope':
        return 'The requested size exceeds the outside of the part. FitFix will not grow the outer envelope.'
    if kind == 'collapse':
        return 'The requested size exceeds what these triangles can move. They would collapse or reverse. Use a smaller diameter or depth.'
    if kind == 'batch':
        parts = []
        for item, message in zip(bounds.get('items') or [], bounds.get('messages') or []):
            parts.append(describe_bounds(item, scale) if item else message)
        unique = list(dict.fromkeys(part for part in parts if part))
        return 'None of the selected openings could be changed. ' + ' '.join(unique)
    return None


def _raise_bounds(bounds):
    raise FitFixError(describe_bounds(bounds), bounds=bounds)


def _sampled_clearance(mesh, feature, new_radius, minimum_wall=.25, enforce=True, fit_ratio=1.):
    """Sample radial wall clearance from the corner circle ``new_radius``.

    Not a general self-intersection proof. ``fit_ratio`` (fit/corner radius)
    converts the diameters in a refusal into fit diameters.
    """
    v, f = mesh['v'], mesh['f']
    keep = np.ones(len(f), dtype=bool)
    keep[feature['face_ids']] = False
    keep[feature.get('rim_face_ids', np.empty(0, dtype=np.int64))] = False
    axis, uv = feature['axis'], feature['uv']
    all_tri = v[f[keep]]
    span_low, span_high = all_tri[:, :, axis].min(axis=1), all_tri[:, :, axis].max(axis=1)
    best = float('inf')
    damaged = mesh.get('defect') is not None and bool(np.any(mesh['defect']))
    escaped = False
    # Sample on each side of the wall and its midpoint. Exclude coplanar end faces.
    low, high = feature.get('sample_range', (feature['low'], feature['high']))
    for h in np.linspace(low, high, 5)[1:-1]:
        # A ray at this height can only meet triangles that span it.
        tri = all_tri[(span_low <= h+1e-6) & (span_high >= h-1e-6)]
        a = tri[:, 0]
        e1, e2 = tri[:, 1]-a, tri[:, 2]-a
        origin = np.zeros(3)
        origin[axis] = h
        origin[uv] = feature['center']
        tvec = origin-a
        qvec = np.cross(tvec, e1)
        for angle in np.linspace(0, 2*math.pi, 48, endpoint=False):
            direction = np.zeros(3)
            direction[uv] = [math.cos(angle), math.sin(angle)]
            pvec = np.cross(np.broadcast_to(direction, e2.shape), e2)
            det = np.einsum('ij,ij->i', e1, pvec)
            valid = np.abs(det)>1e-10
            inv = np.zeros_like(det)
            inv[valid] = 1/det[valid]
            u = np.einsum('ij,ij->i', tvec, pvec)*inv
            w = (qvec @ direction)*inv
            distance = np.einsum('ij,ij->i', e2, qvec)*inv
            hit = valid & (u>=-1e-7) & (w>=-1e-7) & (u+w<=1+1e-7) & (distance>1e-6)
            escaped = escaped or not hit.any()
            if hit.any():
                # A surface inside this opening is the bore itself, such as the
                # screw hole through a pocket floor, not material beside the wall.
                distances = distance[hit]
                existing_radius = feature.get('clearance_inner_radius', feature['radius'])
                bore = existing_radius-max(1e-4, existing_radius*.002)
                outside = distances >= bore
                if outside.any():
                    best = min(best, float(distances[outside].min())-new_radius)
    if not math.isfinite(best) or (damaged and escaped):
        # In a closed mesh every ray from the bore meets the outside. One that
        # escapes passed through a gap, so the wall there was not measured.
        if not enforce:return None
        raise FitFixError('Wall clearance could not be checked, so FitFix cannot confirm this size stays inside the part.')
    if enforce and best < minimum_wall:
        _raise_bounds({'kind': 'wall', 'requested_diameter': new_radius*2*fit_ratio, 'remaining': best,
                       'minimum': minimum_wall, 'limit_diameter': (new_radius+best-minimum_wall)*2*fit_ratio})
    return best


def _floor_clearance(mesh, feature, new_floor, minimum_wall=.25, enforce=True):
    """Distance from the moved floor to the next face on the material side."""
    v, f = mesh['v'], mesh['f']
    keep = np.ones(len(f), dtype=bool)
    keep[feature['face_ids']] = False
    keep[feature.get('rim_face_ids', np.empty(0, dtype=np.int64))] = False
    floor_faces = feature.get('floor_face_ids')
    if floor_faces is not None and len(floor_faces):
        keep[floor_faces] = False
    tri = v[f[keep]]
    if len(tri) == 0:
        if not enforce:return None
        raise FitFixError('Material under this pocket floor could not be checked, so FitFix cannot confirm this depth stays inside the part.')
    a = tri[:, 0]
    e1, e2 = tri[:, 1]-a, tri[:, 2]-a
    axis, uv = feature['axis'], feature['uv']
    foot_low, foot_high = tri[:, :, uv].min(axis=1), tri[:, :, uv].max(axis=1)
    opening = feature['high'] if feature['floor_end'] == 'low' else feature['low']
    sign = -1. if feature['floor_end'] == 'low' else 1.
    direction = np.zeros(3)
    direction[axis] = sign
    best = float('inf')
    # The outer sample stays on a thin ring floor when the center is a screw hole.
    radii = [0., feature['radius']*.45, feature['radius']*.85, feature['radius']*.97]
    for radius in radii:
        count = 1 if radius == 0. else 8
        for step in range(count):
            origin = np.zeros(3)
            origin[axis] = new_floor+sign*1e-3
            if radius:
                angle = 2*math.pi*step/count
                origin[uv] = feature['center']+[radius*math.cos(angle), radius*math.sin(angle)]
            else:
                origin[uv] = feature['center']
            # A ray along the axis can only meet triangles whose footprint covers it.
            near = np.all((foot_low <= origin[uv]+1e-6) & (foot_high >= origin[uv]-1e-6), axis=1)
            ta, t1, t2 = a[near], e1[near], e2[near]
            tvec = origin-ta
            pvec = np.cross(np.broadcast_to(direction, t2.shape), t2)
            det = np.einsum('ij,ij->i', t1, pvec)
            valid = np.abs(det) > 1e-10
            inv = np.zeros_like(det)
            inv[valid] = 1/det[valid]
            u = np.einsum('ij,ij->i', tvec, pvec)*inv
            qvec = np.cross(tvec, t1)
            w = (qvec @ direction)*inv
            distance = np.einsum('ij,ij->i', t2, qvec)*inv
            hit = valid & (u >= -1e-7) & (w >= -1e-7) & (u+w <= 1+1e-7) & (distance > 1e-6)
            if hit.any():
                best = min(best, float(distance[hit].min()))
    depth = abs(new_floor-opening)
    if not math.isfinite(best):
        # A floor moved past the outside has nothing left to hit in the material direction.
        outer = float(v[:, axis].min() if feature['floor_end'] == 'low' else v[:, axis].max())
        outside = (new_floor-outer) if feature['floor_end'] == 'low' else (outer-new_floor)
        if outside < minimum_wall:
            best = outside
        elif not enforce:
            return None
        else:
            raise FitFixError('Material under this pocket floor could not be checked, so FitFix cannot confirm this depth stays inside the part.')
    if enforce and best < minimum_wall:
        _raise_bounds({'kind': 'floor', 'requested_depth': depth, 'remaining': best,
                       'minimum': minimum_wall, 'limit_depth': depth-minimum_wall+best})
    if enforce and depth < minimum_wall:
        _raise_bounds({'kind': 'shallow', 'requested_depth': depth, 'minimum': minimum_wall})
    return best


def resize_feature(mesh, feature, target_diameter, minimum_wall=.25, target_depth=None):
    """Move this hole's wall radially and, for a pocket, its floor axially.

    There is no fixed millimetre cap. A change is refused when it would
    collapse or reverse a triangle, extend the outside envelope, or leave
    less than minimum_wall of sampled side-wall or floor material.
    """
    # Diameters here are fit diameters (the flats). Corners scale by the same factor.
    target = float(target_diameter)
    old = fit_radius(feature)*2
    ratio = corner_ratio(feature)
    old_depth = feature_depth(feature)
    if not math.isfinite(target) or target <= 0:
        raise FitFixError('Enter a positive, finite diameter in millimetres.')
    depth = None if target_depth is None else float(target_depth)
    if depth is not None:
        if not math.isfinite(depth) or depth <= 0:
            raise FitFixError('Enter a positive pocket depth in millimetres.')
        if feature.get('floor_end') is None:
            if abs(depth-old_depth) > 1e-4:
                raise FitFixError('This opening goes through the part and has no floor to move. Depth can be changed on a flat-bottom pocket.')
            depth = None
        elif abs(depth-old_depth) < 1e-4:
            depth = None
    if abs(target-old) < .0001 and depth is None:
        raise FitFixError('Choose a different diameter or pocket depth.')
    v, f = mesh['v'], mesh['f']
    out = v.copy()
    ids, uv = feature['vertex_ids'], feature['uv']
    if abs(target-old) >= .0001:
        points = out[ids][:, uv]
        new_xy = feature['center']+(points-feature['center'])*(target/old)
        for i, coord in enumerate(uv):
            out[ids, coord] = new_xy[:, i]
        slope = feature.get('slope_vertex_ids')
        if slope is not None and len(slope):
            # Ends that come out through a sloped face slide along that face.
            shift = out[slope][:, uv]-v[slope][:, uv]
            n = feature['slope_normals']
            out[slope, feature['axis']] -= np.einsum('ij,ij->i', n[:, uv], shift)/n[:, feature['axis']]
        rim = feature.get('rim_vertex_ids')
        if rim is not None and len(rim):
            # A rounded or chamfered edge moves out with the bore and keeps its shape.
            offset = feature['radius']*(target/old-1)
            points = out[rim][:, uv]-feature['center']
            distance = np.linalg.norm(points, axis=1)
            moved = feature['center']+points*((distance+offset)/distance)[:, None]
            for i, coord in enumerate(uv):
                out[rim, coord] = moved[:, i]
    sample = dict(feature)
    floor_clearance = None
    if depth is not None:
        opening = feature['high'] if feature['floor_end'] == 'low' else feature['low']
        sign = -1. if feature['floor_end'] == 'low' else 1.
        # Depth counts from the outer face, past any chamfered mouth.
        mouth = feature.get('mouth', (0., 0.))[1 if feature['floor_end'] == 'low' else 0]
        new_floor = opening+sign*(depth-mouth)
        # Check against the existing envelope before a floor can pass outside it.
        _floor_clearance(mesh, dict(feature, radius=target/2), new_floor, minimum_wall)
        out[feature['floor_vertex_ids'], feature['axis']] = new_floor
        if feature['floor_end'] == 'low':
            sample['low'] = new_floor
        else:
            sample['high'] = new_floor
    moved = np.array(sorted(_feature_vertices(feature)), dtype=np.int64) if depth is not None else \
        np.unique(np.concatenate([ids, feature.get('rim_vertex_ids', np.empty(0, dtype=np.int64))]))
    before = v[f]
    after = out[f]
    a = np.cross(before[:, 1]-before[:, 0], before[:, 2]-before[:, 0])
    b = np.cross(after[:, 1]-after[:, 0], after[:, 2]-after[:, 0])
    denom = np.linalg.norm(a, axis=1)*np.linalg.norm(b, axis=1)
    sound = ~mesh['defect'] if mesh.get('defect') is not None else np.ones(len(f), dtype=bool)
    if np.any(denom[sound] < 1e-20) or np.any(np.einsum('ij,ij->i', a, b)[sound]/np.maximum(denom[sound], 1e-30) <= 1e-6):
        _raise_bounds({'kind': 'collapse'})
    volume = topology(out, f)[1]
    # Measurements must cover the resulting footprint, including an enlarged
    # floor's new annulus and any material moved by earlier edits in this copy.
    final_mesh = dict(mesh, v=out)
    sample['radius'] = target/2*ratio
    sample['clearance_inner_radius'] = feature['radius']
    clearance = _sampled_clearance(final_mesh, sample, target/2*ratio, minimum_wall, fit_ratio=1/ratio)
    if sample.get('floor_end') is not None:
        height = sample['low'] if sample['floor_end'] == 'low' else sample['high']
        # Floor samples stay inside the flats so a polygon's corners never miss the floor.
        floor_clearance = _floor_clearance(final_mesh, dict(sample, radius=target/2), height, minimum_wall)
    changed = np.flatnonzero(np.any(np.abs(out-v) > 1e-9, axis=1))
    affected = np.any(np.isin(f, changed), axis=1) if len(changed) else np.zeros(len(f), dtype=bool)
    keep = np.ones(len(v), dtype=bool)
    keep[moved] = False
    # A rim or floor move may not extend the outside envelope of the part.
    if np.any(out.min(0) < v.min(0)-1e-6) or np.any(out.max(0) > v.max(0)+1e-6):
        _raise_bounds({'kind': 'envelope'})
    final_depth = depth if depth is not None else old_depth
    return out, {'old_diameter': old, 'target_diameter': target,
                 'diameter_change': target-old, 'old_depth': old_depth,
                 'target_depth': final_depth, 'depth_change': final_depth-old_depth,
                 'pocket': feature.get('floor_end') is not None,
                 'sides': feature.get('sides'),
                 'corner_diameter_before': feature['radius']*2,
                 'corner_diameter_after': target*ratio,
                 'changed_vertices': int(len(changed)),
                 'affected_triangles': int(affected.sum()),
                 'before_volume': mesh['volume'], 'after_volume': volume,
                 'sampled_wall_clearance': clearance,
                 'sampled_floor_clearance': floor_clearance,
                 'fit_error': feature['fit_error'],
                 'unchanged_vertices_exact': bool(np.array_equal(v[keep], out[keep]))}


def feature_room(mesh, feature):
    """Sampled material beside the current wall and under a pocket floor.

    Distances are in mesh units. None means that side could not be measured.
    This uses the same rays as an edit check and is not a full clearance proof.
    """
    wall = _sampled_clearance(mesh, feature, feature['radius'], enforce=False)
    if wall is not None:
        # Measured from the corners; growing the fit radius by d moves corners d*ratio.
        wall /= corner_ratio(feature)
    floor = None
    if feature.get('floor_end') is not None:
        height = feature['low'] if feature['floor_end'] == 'low' else feature['high']
        floor = _floor_clearance(mesh, dict(feature, radius=fit_radius(feature)), height, enforce=False)
    return {'wall_clearance': wall, 'floor_remaining': floor}


def _feature_vertices(feature):
    ids = feature['vertex_ids']
    rim = feature.get('rim_vertex_ids')
    if rim is not None and len(rim):
        ids = np.unique(np.concatenate([np.asarray(ids), np.asarray(rim)]))
    floors = feature.get('floor_vertex_ids')
    if floors is not None and len(floors):
        ids = np.unique(np.concatenate([np.asarray(ids), np.asarray(floors)]))
    return set(int(i) for i in np.asarray(ids).tolist())


def final_material_reports(mesh, vertices, changes, features, minimum_wall=.25):
    """Remeasure all accepted edits against the same finished geometry."""
    result=[]
    final=dict(mesh,v=vertices)
    for report, feature in zip(changes,features):
        sample=dict(feature)
        ratio=corner_ratio(feature)
        sample['radius']=report['target_diameter']/2*ratio
        sample['clearance_inner_radius']=feature['radius']
        heights=vertices[feature['vertex_ids'],feature['axis']]
        sample['low'],sample['high']=float(heights.min()),float(heights.max())
        floor=None
        try:
            wall=_sampled_clearance(final,sample,sample['radius'],minimum_wall,fit_ratio=1/ratio)
            if sample.get('floor_end') is not None:
                height=sample['low'] if sample['floor_end']=='low' else sample['high']
                floor=_floor_clearance(final,dict(sample,radius=report['target_diameter']/2),height,minimum_wall)
        except FitFixError as error:
            index=report.get('feature')
            label=f'Hole {index+1}: ' if index is not None else ''
            raise FitFixError(label+str(error),bounds=error.bounds) from None
        result.append({**report,'sampled_wall_clearance':wall,'sampled_floor_clearance':floor})
    return result


def resize_features(mesh, edits, minimum_wall=.25):
    """Apply several opening edits to one mesh.

    Each edit is a dict with feature, target_diameter, target_depth, and an
    optional feature index. Openings that share vertices are refused together.
    An opening that fails its own check stays put and is listed in skipped.
    An opening already at the requested size is counted, not treated as a failure.
    """
    if not edits:
        raise FitFixError('Choose a detected opening.')
    groups = [_feature_vertices(edit['feature']) for edit in edits]
    for i, group in enumerate(groups):
        for j, other in enumerate(groups[i+1:], start=i+1):
            if not (group & other):
                continue
            a, b = edits[i].get('index'), edits[j].get('index')
            if a is None or b is None:
                raise FitFixError('These openings share vertices, so FitFix will not change them together. Edit one at a time.')
            first, second = sorted((int(a)+1, int(b)+1))
            raise FitFixError(f'Hole {first} and Hole {second} share a rim, so FitFix will not change them together. Edit one, then the other.')
    original = mesh['v']
    current = original
    applied = []
    applied_ids = []
    applied_features = []
    skipped = []
    unchanged = 0
    for edit, ids in zip(edits, groups):
        attempt = dict(mesh)
        attempt['v'] = current
        try:
            candidate, report = resize_feature(attempt, edit['feature'], edit['target_diameter'],
                                              minimum_wall=minimum_wall, target_depth=edit.get('target_depth'))
            report['feature'] = edit.get('index')
            # A later hole may consume material measured for an earlier hole.
            # Reject that later edit without changing the already accepted copy.
            checked=final_material_reports(mesh,candidate,applied+[report],
                                           applied_features+[edit['feature']],minimum_wall)
            current=candidate
            applied=checked
            applied_ids.append(ids)
            applied_features.append(edit['feature'])
        except FitFixError as error:
            text = str(error)
            if text == 'Choose a different diameter or pocket depth.':
                unchanged += 1
            else:
                skipped.append({'feature': edit.get('index'), 'error': text, 'bounds': getattr(error, 'bounds', None)})
    if not applied:
        if len(skipped) == 1:
            raise FitFixError(skipped[0]['error'], bounds=skipped[0].get('bounds'))
        if skipped:
            reasons = ' '.join(dict.fromkeys(item['error'] for item in skipped))
            raise FitFixError('None of the selected openings could be changed. ' + reasons,
                              bounds={'kind': 'batch', 'items': [item.get('bounds') for item in skipped],
                                      'messages': [item['error'] for item in skipped]})
        raise FitFixError('Choose a different diameter or pocket depth.')
    changed = np.flatnonzero(np.any(np.abs(current-original) > 1e-9, axis=1))
    affected = np.any(np.isin(mesh['f'], changed), axis=1) if len(changed) else np.zeros(len(mesh['f']), dtype=bool)
    keep = np.ones(len(original), dtype=bool)
    for ids in applied_ids:
        keep[list(ids)] = False
    volume = topology(current, mesh['f'])[1]
    report = {'changes': applied, 'skipped': skipped, 'unchanged_openings': unchanged,
              'changed_vertices': int(len(changed)), 'affected_triangles': int(affected.sum()),
              'before_volume': mesh['volume'], 'after_volume': volume,
              'unchanged_vertices_exact': bool(np.array_equal(original[keep], current[keep]))}
    if len(applied) == 1:
        report.update(applied[0])
    return current, report


def _preset(identifier, kind, label, diameter, depth, clearance_diameter, clearance_depth, note, keep_depth=False):
    # keep_depth: the hardware sets only the diameter; a pocket keeps its current depth.
    # depth is then just the pocket depth used on a fit-test coupon.
    return {'id': identifier, 'kind': kind, 'label': label, 'diameter': float(diameter), 'depth': float(depth),
            'clearance_diameter': float(clearance_diameter), 'clearance_depth': float(clearance_depth), 'note': note,
            'keep_depth': bool(keep_depth)}


# Magnet entries are the magnet's own size. Insert entries are typical brass-insert
# holes (about 1 mm deeper than a common insert length). Insert brands differ.
PRESETS = [
    _preset('magnet-4x2', 'magnet', '4×2 mm magnet', 4, 2, .2, .2, 'Nominal magnet size. Clearance is added.'),
    _preset('magnet-5x3', 'magnet', '5×3 mm magnet', 5, 3, .2, .2, 'Nominal magnet size. Clearance is added.'),
    _preset('magnet-6x2', 'magnet', '6×2 mm magnet', 6, 2, .2, .2, 'Nominal magnet size. Clearance is added.'),
    _preset('magnet-6x3', 'magnet', '6×3 mm magnet', 6, 3, .2, .2, 'Nominal magnet size. Clearance is added.'),
    _preset('magnet-8x3', 'magnet', '8×3 mm magnet', 8, 3, .2, .2, 'Nominal magnet size. Clearance is added.'),
    _preset('magnet-10x3', 'magnet', '10×3 mm magnet', 10, 3, .2, .2, 'Nominal magnet size. Clearance is added.'),
    _preset('magnet-10x5', 'magnet', '10×5 mm magnet', 10, 5, .2, .2, 'Nominal magnet size. Clearance is added.'),
    _preset('insert-m2', 'insert', 'M2 insert × 3 mm', 3.2, 4.0, 0, 0, 'Typical brass-insert hole, 3.2 mm wide and 4.0 mm deep. Brands differ; measure yours.'),
    _preset('insert-m3-short', 'insert', 'M3 short insert × 3 mm', 4.0, 4.0, 0, 0, 'Typical brass-insert hole, 4.0 mm wide and 4.0 mm deep. Brands differ; measure yours.'),
    _preset('insert-m3', 'insert', 'M3 insert × 5.7 mm', 4.0, 6.7, 0, 0, 'Typical brass-insert hole, 4.0 mm wide and 6.7 mm deep. Brands differ; measure yours.'),
    _preset('insert-m4', 'insert', 'M4 insert × 8.1 mm', 5.6, 9.1, 0, 0, 'Typical brass-insert hole, 5.6 mm wide and 9.1 mm deep. Brands differ; measure yours.'),
    _preset('insert-m5', 'insert', 'M5 insert × 9.5 mm', 6.4, 10.5, 0, 0, 'Typical brass-insert hole, 6.4 mm wide and 10.5 mm deep. Brands differ; measure yours.'),
    # ISO 4032 hex nuts: size is across the flats, depth is the nut's thickness.
    _preset('nut-m2', 'nut', 'M2 nut', 4.0, 1.6, .2, .2, 'Across flats. Fits a 6-sided pocket. Clearance is added.'),
    _preset('nut-m2.5', 'nut', 'M2.5 nut', 5.0, 2.0, .2, .2, 'Across flats. Fits a 6-sided pocket. Clearance is added.'),
    _preset('nut-m3', 'nut', 'M3 nut', 5.5, 2.4, .2, .2, 'Across flats. Fits a 6-sided pocket. Clearance is added.'),
    _preset('nut-m4', 'nut', 'M4 nut', 7.0, 3.2, .2, .2, 'Across flats. Fits a 6-sided pocket. Clearance is added.'),
    _preset('nut-m5', 'nut', 'M5 nut', 8.0, 4.0, .2, .2, 'Across flats. Fits a 6-sided pocket. Clearance is added.'),
    _preset('nut-m6', 'nut', 'M6 nut', 10.0, 5.0, .2, .2, 'Across flats. Fits a 6-sided pocket. Clearance is added.'),
    # Screw clearance holes: nominal thread size plus clearance (ISO 273 normal fit is about +0.4 mm).
    *[_preset(f'screw-m{size:g}', 'screw', f'M{size:g} screw', size, 4.0, .4, 0.,
              f'Clearance hole for an M{size:g} screw. +0.4 mm is a standard normal fit; less is a close fit, more is loose. '
              'The hole keeps its depth.', keep_depth=True)
      for size in (2, 2.5, 3, 4, 5, 6)],
]


def preset_target(preset, clearance_diameter, clearance_depth, printer_offset=0.):
    """Mesh size for a preset: nominal size, plus clearance, plus a printer offset on the diameter."""
    diameter = float(preset['diameter'])+float(clearance_diameter)+float(printer_offset)
    depth = float(preset['depth'])+float(clearance_depth)
    if not math.isfinite(diameter) or diameter <= 0 or not math.isfinite(depth) or depth <= 0:
        raise FitFixError('That preset, clearance, and printer offset do not make a positive size.')
    return {'diameter': diameter, 'depth': depth}


def uniform_scale(matrix):
    m = np.asarray(matrix, dtype=float)
    if m.shape != (4, 4) or not np.isfinite(m).all() or not np.allclose(m[3], [0, 0, 0, 1]):
        raise FitFixError('Invalid object transform.')
    singular = np.linalg.svd(m[:3, :3], compute_uv=False)
    if singular.min() <= 1e-9 or not np.allclose(singular, singular[0], rtol=1e-5):
        raise FitFixError('Nonuniform scaling would make the hole elliptical. Apply that scale in CAD before using this prototype.')
    return float(singular.mean())


def world_mesh(v, f, matrix):
    m = np.asarray(matrix)
    uniform_scale(m)
    world = (np.c_[v, np.ones(len(v))] @ m.T)[:, :3]
    faces = f[:, [0, 2, 1]].copy() if np.linalg.det(m[:3, :3])<0 else f.copy()
    return world, faces

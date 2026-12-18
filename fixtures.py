# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
import numpy as np


def bracket(hole=6., width=24., height=8., segments=64, pocket=False, floor=None):
    """Closed test part: square plate, one through hole or flat-bottom pocket."""
    angles = np.arange(segments)*2*np.pi/segments
    directions = np.c_[np.cos(angles),np.sin(angles)]
    inner = directions*hole/2
    outer = directions*(width/2/np.max(np.abs(directions),axis=1))[:,None]
    # rings: outer bottom, outer top, inner bottom, inner top
    bottom = (height/2 if floor is None else float(floor)) if pocket else 0.
    v = np.vstack([np.c_[outer,np.zeros(segments)], np.c_[outer,np.full(segments,height)],
                   np.c_[inner,np.full(segments,bottom)], np.c_[inner,np.full(segments,height)]])
    faces=[]
    def quad(a,b,c,d):faces.extend([[a,b,c],[a,c,d]])
    for i in range(segments):
        j=(i+1)%segments
        quad(i,j,segments+j,segments+i)
        quad(segments+i,segments+j,3*segments+j,3*segments+i)
        quad(2*segments+i,3*segments+i,3*segments+j,2*segments+j)
        if not pocket:quad(i,2*segments+i,2*segments+j,j)
    if pocket:
        v=np.vstack([v,[0,0,0],[0,0,bottom]])
        for i in range(segments):
            j=(i+1)%segments
            faces.extend([[4*segments,j,i],[4*segments+1,2*segments+i,2*segments+j]])
    return v,np.array(faces,dtype=np.int64)


def chamfered(hole=6., chamfer=1., width=24., height=8., segments=48, floor=None, wave=0., flare=None):
    """Through hole whose top edge is a 45-degree chamfer (a countersink-like bevel).

    ``floor`` makes it a flat-bottom pocket with its floor at that height.
    ``wave`` makes the chamfer's mouth rise and fall around the hole (mm), so
    the edge is no longer a surface of revolution. ``flare`` sets how far the
    mouth widens (default: as far as the chamfer is deep, 45 degrees).
    """
    angles = np.arange(segments)*2*np.pi/segments
    directions = np.c_[np.cos(angles),np.sin(angles)]
    outer = directions*(width/2/np.max(np.abs(directions),axis=1))[:,None]
    inner = directions*hole/2
    mouth = directions*(hole/2+(chamfer if flare is None else flare))
    bottom = 0. if floor is None else float(floor)
    n = segments
    # rings: outer bottom, outer top, inner bottom, inner at chamfer start, chamfer mouth (top)
    v = np.vstack([np.c_[outer,np.zeros(n)], np.c_[outer,np.full(n,height)],
                   np.c_[inner,np.full(n,bottom)], np.c_[inner,np.full(n,height-chamfer)],
                   np.c_[mouth,height+wave*np.sin(3*angles)]])
    faces=[]
    def quad(a,b,c,d):faces.extend([[a,b,c],[a,c,d]])
    for i in range(n):
        j=(i+1)%n
        quad(i,j,n+j,n+i)                      # outer side
        quad(n+i,n+j,4*n+j,4*n+i)              # top face, outer edge to chamfer mouth
        quad(3*n+i,4*n+i,4*n+j,3*n+j)          # chamfer cone
        quad(2*n+i,3*n+i,3*n+j,2*n+j)          # straight bore wall
        if floor is None:
            quad(i,2*n+i,2*n+j,j)              # bottom face
    if floor is not None:
        v=np.vstack([v,[0,0,0],[0,0,bottom]])
        for i in range(n):
            j=(i+1)%n
            faces.extend([[5*n,j,i],[5*n+1,2*n+i,2*n+j]])
    return v,np.array(faces,dtype=np.int64)


def staggered(hole=6., width=24., height=8., segments=48, taper=0.):
    """Through hole meshed like some CAD exporters do: a middle ring of wall
    vertices, offset half a step and at varying heights, so the wall triangles
    lean although every vertex lies on the cylinder. ``taper`` widens the top
    of the bore (mm)."""
    n = segments
    angles = np.arange(n)*2*np.pi/n
    directions = np.c_[np.cos(angles),np.sin(angles)]
    outer = directions*(width/2/np.max(np.abs(directions),axis=1))[:,None]
    offset = angles+np.pi/n
    middle = height/2+1.5*np.sin(3*offset)
    radius = lambda z: hole/2+taper*np.asarray(z)/height
    # rings: outer bottom, outer top, inner bottom, inner top, inner middle
    v = np.vstack([np.c_[outer,np.zeros(n)], np.c_[outer,np.full(n,height)],
                   np.c_[directions*radius(0.),np.zeros(n)],
                   np.c_[directions*radius(height),np.full(n,height)],
                   np.c_[np.c_[np.cos(offset),np.sin(offset)]*radius(middle)[:,None],middle]])
    faces=[]
    def quad(a,b,c,d):faces.extend([[a,b,c],[a,c,d]])
    b,t,m=2*n,3*n,4*n
    for i in range(n):
        j=(i+1)%n
        quad(i,j,n+j,n+i)
        quad(n+i,n+j,t+j,t+i)
        quad(i,b+i,b+j,j)
        faces.extend([[b+i,b+j,m+i],[m+i,b+j,m+j],[t+i,m+i,t+j],[m+i,m+j,t+j]])
    faces=np.array(faces,dtype=np.int64)
    # Orient the wall triangles so the solid's outward normal faces the axis.
    wall=np.all(faces>=b,axis=1)
    tri=v[faces[wall]]
    normal=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    flip=np.einsum('ij,ij->i',normal[:,:2],tri.mean(1)[:,:2])>0
    rows=np.flatnonzero(wall)[flip]
    faces[rows]=faces[rows][:,[0,2,1]]
    return v,faces


def counterbore(pocket=10., screw=4., width=24., height=8., floor=5., segments=48):
    """Flat magnet pocket with a smaller through hole in the floor.

    The floor is a ring. Its inner rim is the top of the screw hole, so moving
    the floor axially keeps the screw diameter and changes the screw length.
    """
    v, f = bracket(hole=pocket, width=width, height=height, segments=segments,
                   pocket=True, floor=floor)
    centers = (4*segments, 4*segments+1)
    f = f[~np.any(np.isin(f, centers), axis=1)]
    v = v[:4*segments]
    angles = np.arange(segments)*2*np.pi/segments
    ring = np.c_[np.cos(angles), np.sin(angles)]*(screw/2)
    screw_top = len(v)
    screw_bot = screw_top+segments
    v = np.vstack([v, np.c_[ring, np.full(segments, floor)], np.c_[ring, np.zeros(segments)]])
    faces = f.tolist()

    def quad(a, b, c, d):
        faces.extend([[a, b, c], [a, c, d]])

    floor_ring = 2*segments
    for i in range(segments):
        j = (i+1)%segments
        quad(screw_bot+i, screw_top+i, screw_top+j, screw_bot+j)
        quad(floor_ring+i, floor_ring+j, screw_top+j, screw_top+i)
        quad(screw_bot+i, screw_bot+j, j, i)
    return v, np.array(faces, dtype=np.int64)


def magnet_plate():
    """One plate with a through hole and three flat magnet pockets.

    Cells are welded on their touching side faces. Depths are measured from
    the top face: 6×2.0 mm, 6×3.2 mm, and 8×2.6 mm. The through hole is 5 mm.
    The plate is 6 mm thick, so the shallow pockets have material under them.
    """
    height = 6.
    cell = 20.
    specs = [
        (-30., 5., None),
        (-10., 6., 2.0),
        (10., 6., 3.2),
        (30., 8., 2.6),
    ]
    vertices = []
    triangles = []
    joins = (-20., 0., 20.)
    for x, diameter, depth in specs:
        pocket = depth is not None
        v, f = bracket(hole=diameter, width=cell, height=height, segments=48,
                       pocket=pocket, floor=None if not pocket else height-depth)
        v = np.round(v.copy(), 10)
        v[:, 0] += x
        on_join = np.zeros(len(f), dtype=bool)
        for plane in joins:
            on_join |= np.all(np.abs(v[f, 0]-plane) < 1e-8, axis=1)
        offset = sum(len(part) for part in vertices)
        triangles.append(f[~on_join]+offset)
        vertices.append(v)
    return np.vstack(vertices), np.vstack(triangles)


def two_faces():
    """Two pockets that open on different faces.

    The first opens upward. The second is turned so its opening faces +X,
    and it sits clear of the first. Both are closed solids in one mesh.
    """
    top_v, top_f = bracket(hole=6., width=20., height=12., segments=32, pocket=True, floor=8.)
    side_v, side_f = bracket(hole=6., width=20., height=8., segments=32, pocket=True, floor=4.)
    moved = np.c_[side_v[:, 2]+40., side_v[:, 0], side_v[:, 1]]
    return np.vstack([top_v, moved]), np.vstack([top_f, side_f+len(top_v)])


def two_holes():
    """Two adjacent fixture plates joined into one closed, two-hole mesh."""
    v,f=bracket();vertices=[];triangles=[]
    for side in [-1,1]:
        shifted=v.copy();shifted[:,0]+=side*12;shifted=np.round(shifted,10)
        keep=~np.all(np.abs(shifted[f,0])<1e-9,axis=1)
        triangles.append(f[keep]+len(v)*len(vertices));vertices.append(shifted)
    return np.vstack(vertices),np.vstack(triangles)

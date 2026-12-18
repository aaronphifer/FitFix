# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
import json
import re
import struct
import uuid
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
import numpy as np
from core import VERSION


def write_stl(path, vertices, faces):
    with Path(path).open('xb') as stream:
        stream.write(b'FitFix corrected copy, millimetres'.ljust(80, b'\0'))
        stream.write(struct.pack('<I', len(faces)))
        for tri in vertices[faces]:
            normal = np.cross(tri[1]-tri[0], tri[2]-tri[0])
            normal /= np.linalg.norm(normal)
            stream.write(struct.pack('<12fH', *normal, *tri.ravel(), 0))


def write_3mf(path, vertices, faces, name):
    ns = 'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
    ET.register_namespace('', ns)
    model = ET.Element(f'{{{ns}}}model', {'unit':'millimeter', '{http://www.w3.org/XML/1998/namespace}lang':'en-US'})
    meta = ET.SubElement(model, f'{{{ns}}}metadata', {'name':'Application'})
    meta.text = f'FitFix {VERSION} — geometry-only copy'
    resources = ET.SubElement(model, f'{{{ns}}}resources')
    obj = ET.SubElement(resources, f'{{{ns}}}object', {'id':'1', 'type':'model', 'name':name})
    mesh = ET.SubElement(obj, f'{{{ns}}}mesh')
    vs = ET.SubElement(mesh, f'{{{ns}}}vertices')
    for v in vertices:
        ET.SubElement(vs, f'{{{ns}}}vertex', dict(zip('xyz', (format(float(x), '.12g') for x in v))))
    fs = ET.SubElement(mesh, f'{{{ns}}}triangles')
    for a,b,c in faces:
        ET.SubElement(fs, f'{{{ns}}}triangle', {'v1':str(a),'v2':str(b),'v3':str(c)})
    build = ET.SubElement(model, f'{{{ns}}}build')
    ET.SubElement(build, f'{{{ns}}}item', {'objectid':'1'})
    with zipfile.ZipFile(path, 'x', compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr('3D/3dmodel.model', ET.tostring(model, encoding='utf-8', xml_declaration=True))


def _mm(value):
    return f'{float(value):.2f}'


def change_summary(report):
    """A short, file-name-safe note of what changed, such as '16.70to17.00mm-x2'.

    Orca lists an imported model by its file name, so this is how a user
    tells the corrected copy from the original, even for a 0.2 mm change.
    """
    openings = report.get('openings_world_mm')
    if openings is None:
        openings = [{'diameter_before': c['old_diameter'], 'diameter_after': c['target_diameter'],
                     'depth_before': c['old_depth'], 'depth_after': c['target_depth']}
                    for c in report.get('changes') or ([report] if 'old_diameter' in report else [])]
    if not openings:
        return 'copy'
    kinds = set()
    for o in openings:
        if abs(o['diameter_after']-o['diameter_before']) >= .005:
            kinds.add(f"{_mm(o['diameter_before'])}to{_mm(o['diameter_after'])}mm")
        else:
            kinds.add(f"depth{_mm(o['depth_before'])}to{_mm(o['depth_after'])}mm")
    if len(kinds) > 1:
        return f'{len(openings)}holes'
    return kinds.pop()+(f'-x{len(openings)}' if len(openings) > 1 else '')


def export_result(folder, name, vertices, faces, report):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    base = re.sub(r'\.(stl|3mf|obj|step|stp|amf)$', '', name.strip(), flags=re.I)
    slug = re.sub(r'[^a-zA-Z0-9_-]+', '_', base).strip('_')[:40] or 'part'
    stem = f'{slug}-FitFix-{change_summary(report)}-{uuid.uuid4().hex[:6]}'
    paths = {ext:folder/(stem+'.'+ext) for ext in ['3mf','stl','json']}
    write_3mf(paths['3mf'], vertices, faces, name+' — FitFix copy')
    write_stl(paths['stl'], vertices, faces)
    with paths['json'].open('x') as stream:
        json.dump({'plugin':'FitFix','version':VERSION,'units':'mm',**report}, stream, indent=2, allow_nan=False)
    return {k:str(v) for k,v in paths.items()}

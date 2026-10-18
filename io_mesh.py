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


def export_result(folder, name, vertices, faces, report):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r'[^a-zA-Z0-9_-]+', '_', name).strip('_')[:55] or 'part'
    stem = f'{slug}_FitFix_{uuid.uuid4().hex[:10]}'
    paths = {ext:folder/(stem+'.'+ext) for ext in ['3mf','stl','json']}
    write_3mf(paths['3mf'], vertices, faces, name+' — FitFix copy')
    write_stl(paths['stl'], vertices, faces)
    with paths['json'].open('x') as stream:
        json.dump({'plugin':'FitFix','version':VERSION,'units':'mm',**report}, stream, indent=2, allow_nan=False)
    return {k:str(v) for k,v in paths.items()}

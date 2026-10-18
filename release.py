# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
"""Build a clean release ZIP and Hub upload from the public source checkout."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tomllib
import zipfile
from core import VERSION
from fixtures import bracket,magnet_plate
from calibration import calibration_mesh
from io_mesh import write_3mf

root=Path(__file__).resolve().parent
if not (root/'LICENSE').is_file():raise SystemExit('Choose the publication license before creating the release.')
subprocess.run([sys.executable,str(root/'build.py')],check=True)
plugin=root/'dist/fitfix_any.py';text=plugin.read_text();ast.parse(text)
block=text.split('# /// script\n',1)[1].split('# ///',1)[0]
metadata=tomllib.loads('\n'.join(line[2:] if line.startswith('# ') else '' for line in block.splitlines()))
assert metadata['tool']['orcaslicer']['plugin']['version']==VERSION
assert metadata['tool']['orcaslicer']['plugin']['author']=='Aaron Phifer'
assert metadata['dependencies']==['numpy>=1.26,<3']
assert 'PUBLIC BETA · '+VERSION in text
for token in ('/home/','getbb.app','@@FITFIX_VERSION@@'):
    assert token not in text, 'Private path or unresolved template in plugin'
folder=root/'dist/demos';folder.mkdir(parents=True,exist_ok=True)
def demo(name,v,f):
    path=folder/name
    if path.exists():path.unlink()
    write_3mf(path,v,f,name.removesuffix('.3mf'))
for pocket,name in [(False,'FitFix-demo-through-hole.3mf'),(True,'FitFix-demo-pocket.3mf')]:demo(name,*bracket(pocket=pocket))
demo('FitFix-demo-magnet-pockets.3mf',*magnet_plate())
v,f,_=calibration_mesh({'printer':'Example printer','material':'Example material'})
demo('FitFix-demo-calibration-6x3.3mf',v,f)
archive=root/'dist'/f'FitFix-{VERSION}.zip'
with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
    z.write(plugin,'FitFix/fitfix_any.py')
    for name in ['README.md','LICENSE','NOTICE','CHANGELOG.md','ACKNOWLEDGMENTS.md']:
        z.write(root/name,'FitFix/'+name)
    for parent in ['docs','assets','tools']:
        for path in sorted((root/parent).rglob('*')):
            if path.is_file() and '__pycache__' not in path.parts:z.write(path,'FitFix/'+str(path.relative_to(root)))
    for path in sorted(folder.glob('*.3mf')):z.write(path,'FitFix/demos/'+path.name)
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    assert not any('..' in Path(n).parts for n in z.namelist())
manifest={'version':VERSION,'plugin':plugin.name,'plugin_sha256':hashlib.sha256(plugin.read_bytes()).hexdigest(),
          'zip':archive.name,'zip_sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}
(root/'dist/SHA256SUMS').write_text('\n'.join(f'{manifest[k+"_sha256"]}  {manifest[k]}' for k in ['plugin','zip'])+'\n')
(root/'dist/release-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(json.dumps(manifest,indent=2))

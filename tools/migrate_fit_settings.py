# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
"""Explicit local-to-Hub fit-setting migration; never rewrites model paths."""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import uuid

KEYS={'diameter_offset_mm','magnet_clearance_diameter_mm','magnet_clearance_depth_mm',
      'insert_clearance_diameter_mm','insert_clearance_depth_mm','fit_profiles',
      'active_profile','last_fit_context'}


def read_object(path):
    data=json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data,dict):raise ValueError('Fit settings must be a JSON object.')
    return data


def migrate(source,destination,dry_run=False):
    source=Path(source).resolve();destination=Path(destination).resolve()
    if source==destination:raise ValueError('Source and destination must be different files.')
    old=read_object(source);target=read_object(destination) if destination.exists() else {}
    updates={k:v for k,v in old.items() if k in KEYS}
    if not updates:raise ValueError('The source has no recognized fit settings.')
    for key,value in updates.items():
        if key.endswith('_mm'):
            limit=2 if key=='diameter_offset_mm' else 5
            low=-2
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not low<=value<=limit:
                raise ValueError('Invalid numeric fit setting: '+key)
        elif key=='fit_profiles' and (not isinstance(value,list) or any(not isinstance(p,dict) or not isinstance(p.get('id'),str) for p in value)):
            raise ValueError('Invalid fit profile list.')
        elif key=='last_fit_context' and value is not None and not isinstance(value,dict):
            raise ValueError('Invalid fit profile context.')
        elif key=='active_profile' and value is not None and not isinstance(value,str):
            raise ValueError('Invalid active profile identifier.')
    merged={**target,**updates}
    # A coupon record's absolute export paths belong to its original storage.
    # Source history is excluded; existing destination history is preserved.
    result={'keys':sorted(updates),'coupon_history_copied':False,'dry_run':dry_run,'backup':None}
    if dry_run:return result
    destination.parent.mkdir(parents=True,exist_ok=True)
    if destination.exists():
        backup=destination.with_name(destination.name+'.backup-'+uuid.uuid4().hex[:10])
        shutil.copyfile(destination,backup);backup.chmod(0o600);result['backup']=str(backup)
    temporary=destination.with_name(destination.name+'.tmp-'+uuid.uuid4().hex[:10])
    try:
        with temporary.open('x',encoding='utf-8') as stream:
            temporary.chmod(0o600)
            json.dump(merged,stream,indent=2,ensure_ascii=False,allow_nan=False);stream.write('\n')
        os.replace(temporary,destination)
    finally:temporary.unlink(missing_ok=True)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path);parser.add_argument('destination',type=Path)
    parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args()
    try:print(json.dumps(migrate(args.source,args.destination,args.dry_run),indent=2))
    except (ValueError,OSError) as error:parser.exit(1,str(error)+'\n')

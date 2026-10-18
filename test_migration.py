# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
import json
from pathlib import Path
import tempfile
import unittest
from tools.migrate_fit_settings import migrate

class MigrationTests(unittest.TestCase):
    def test_dry_run_does_not_create_destination_or_modify_source(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'old.json';destination=Path(folder)/'new'/'fit.json'
            source.write_text('{"diameter_offset_mm": 0.2, "calibration_history": [{"paths": "old path"}]}')
            original=source.read_bytes();result=migrate(source,destination,True)
            self.assertFalse(destination.exists());self.assertEqual(source.read_bytes(),original)
            self.assertEqual(result['keys'],['diameter_offset_mm'])

    def test_merge_keeps_destination_history_and_backs_up_existing_file(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'old.json';destination=Path(folder)/'new.json'
            source.write_text(json.dumps({'diameter_offset_mm':.15,'fit_profiles':[{'id':'fit','printer':'Q2','material':'PLA'}],
                                          'calibration_history':[{'paths':'old path'}]}))
            destination.write_text(json.dumps({'unrelated':'keep','calibration_history':[{'paths':'new path'}]}))
            original=destination.read_bytes();result=migrate(source,destination)
            self.assertEqual(Path(result['backup']).read_bytes(),original)
            actual=json.loads(destination.read_text());self.assertEqual(actual['diameter_offset_mm'],.15)
            self.assertEqual(actual['unrelated'],'keep');self.assertEqual(actual['calibration_history'],[{'paths':'new path'}])

    def test_bad_source_and_same_file_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'old.json';destination=Path(folder)/'new.json'
            source.write_text('{"diameter_offset_mm": 8}')
            with self.assertRaises(ValueError):migrate(source,destination)
            self.assertFalse(destination.exists())
            with self.assertRaises(ValueError):migrate(source,source)

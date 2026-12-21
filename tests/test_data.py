"""Publishing/privacy regressions and handling of shared profile files."""
import copy
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

import waydock


class PrivateFileTests(unittest.TestCase):
    def test_private_permissions_already_set_during_write(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            original_dump = json.dump

            def check_mode(data, stream, **kwargs):
                self.assertEqual(stat.S_IMODE(os.fstat(stream.fileno()).st_mode), 0o600)
                return original_dump(data, stream, **kwargs)

            with patch.object(waydock.json, 'dump', side_effect=check_mode):
                waydock.write_private_json(path, {'password': 'test-only'})
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(json.loads(path.read_text()), {'password': 'test-only'})

    def test_serialization_failure_preserves_original_and_removes_temporary(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text('{"original": true}')
            with self.assertRaises(TypeError):
                waydock.write_private_json(path, {'not_json': object()})
            self.assertEqual(path.read_text(), '{"original": true}')
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_failed_replace_preserves_original(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text('original')
            with patch.object(waydock.os, 'replace', side_effect=OSError('test failure')):
                with self.assertRaises(OSError):
                    waydock.write_private_json(path, {'new': True})
            self.assertEqual(path.read_text(), 'original')
            self.assertEqual(list(Path(directory).iterdir()), [path])


class ProfileFileTests(unittest.TestCase):
    def setUp(self):
        self.data = {'format': 1, 'app': 'waydock', 'zoom': 100,
                     'profiles': [dict(waydock.default_config()['profiles'][0], layouts={'1': 'dGVzdA=='})]}

    def test_existing_export_round_trip_does_not_mutate_input(self):
        original = copy.deepcopy(self.data)
        result = waydock.validate_profile_import(self.data)
        self.assertEqual(result, self.data['profiles'])
        self.assertEqual(self.data, original)

    def test_exports_and_imports_drop_undocumented_fields(self):
        profile = self.data['profiles'][0]
        profile['password'] = 'test-only'
        profile['panels'][0]['secret'] = 'test-only'
        self.assertNotIn('test-only', json.dumps(waydock.public_profile(profile)))
        self.assertNotIn('test-only', json.dumps(waydock.validate_profile_import(self.data)))

    def test_chat_emotes_survives_profile_export_and_import(self):
        profile = self.data['profiles'][0]
        profile['panels'].append(dict(id='chat', type='web', title='Chat', chat_emotes=True))
        self.data['profiles'] = [waydock.public_profile(profile)]
        self.assertIs(waydock.validate_profile_import(self.data)[0]['panels'][-1]['chat_emotes'], True)

    def test_invalid_top_level_data(self):
        for data in (None, [], {}, {'profiles': None}, {'profiles': []}, {'profiles': [None]}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                waydock.validate_profile_import(data)

    def test_invalid_panel_data(self):
        for field, value in (('page', 0), ('page', True), ('zoom', '100'), ('items', 'text'), ('chat_emotes', 'true'),
                             ('items', [1]), ('title', {}), ('login', 42), ('id', '../other')):
            data = copy.deepcopy(self.data)
            data['profiles'][0]['panels'][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                waydock.validate_profile_import(data)
        self.data['profiles'][0]['panels'] = [None]
        with self.assertRaises(ValueError):
            waydock.validate_profile_import(self.data)

    def test_invalid_layout_is_rejected_before_import(self):
        for layouts in ([], {'0': ''}, {'1': 'not base64!!!'}, {'1': None}):
            self.data['profiles'][0]['layouts'] = layouts
            with self.subTest(layouts=layouts), self.assertRaises(ValueError):
                waydock.validate_profile_import(self.data)

    def test_duplicate_identifiers_rejected(self):
        self.data['profiles'].append(copy.deepcopy(self.data['profiles'][0]))
        with self.assertRaises(ValueError):
            waydock.validate_profile_import(self.data)
        self.data['profiles'].pop()
        panels = self.data['profiles'][0]['panels']
        panels.append(copy.deepcopy(panels[0]))
        with self.assertRaises(ValueError):
            waydock.validate_profile_import(self.data)

    def test_defaults_contain_no_account_urls_or_credentials(self):
        config = waydock.default_config()
        self.assertEqual(config['obs']['password'], '')
        self.assertEqual(config['streamerbot']['password'], '')
        for profile in config['profiles']:
            for panel in profile['panels']:
                self.assertFalse(panel.get('url'))


if __name__ == '__main__':
    unittest.main()

"""Regression checks for media retention during interrupted upgrades."""
import base64
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'card'))
import install_card as installer

class UpgradeTests(unittest.TestCase):
    def test_upgrade_outcomes(self):
        for outcome in ('schema', 'connection', 'readback', 'success', 'dry'):
            with self.subTest(outcome=outcome):
                installer.failures.clear()
                media = {'_derp_chess_v16.js': b'old'}
                verified = []
                def anki(action, **p):
                    if action == 'modelNames':
                        return [installer.MODEL]
                    if action == 'modelFieldNames':
                        return ['unexpected'] if outcome == 'schema' else installer.FIELDS
                    if action == 'retrieveMediaFile':
                        return base64.b64encode(media[p['filename']]).decode() if p['filename'] in media else False
                    if action == 'storeMediaFile':
                        media[p['filename']] = base64.b64decode(p['data'])
                    elif action == 'getMediaFilesNames':
                        return list(media)
                    elif action == 'deleteMediaFile':
                        self.assertEqual(len(verified), len(installer.MODELS))
                        del media[p['filename']]
                    else:
                        raise AssertionError(action)
                def update(*args):
                    self.assertIn('_derp_chess_v16.js', media)
                    if outcome == 'connection':
                        raise RuntimeError('connection lost')
                    if outcome == 'readback':
                        installer.fail('template read-back differs')
                    verified.append(args[1])
                    return 'update'
                with (
                    patch.object(installer, 'media_files', return_value=[(installer.SCRIPT, b'new')]),
                    patch.object(installer, 'install_model', side_effect=update),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    if outcome == 'connection':
                        with self.assertRaises(RuntimeError):
                            installer.install_note_type(anki, False)
                    else:
                        result = installer.install_note_type(anki, outcome == 'dry')
                        self.assertEqual(result, None if outcome in ('schema', 'readback') else 'update')
                self.assertEqual('_derp_chess_v16.js' in media, outcome != 'success')
                if outcome in ('schema', 'dry'):
                    self.assertEqual(media, {'_derp_chess_v16.js': b'old'})
        installer.failures.clear()

if __name__ == '__main__':
    unittest.main()

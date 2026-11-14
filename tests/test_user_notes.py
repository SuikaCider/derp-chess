"""User comments remain second and untouched by regeneration."""
import unittest
import test_sync as fixtures
sync = fixtures.sync
installer = fixtures.install_card

class UserNotesTests(unittest.TestCase):
    def test_all_models_preserve_comments(self):
        for model, fields, *_ in installer.MODELS:
            with self.subTest(model=model):
                a = fixtures.FakeAnki()
                n = {'fields': {f: '' for f in fields} | {'Key': 'unique-key'}, 'tags': [], 'deck': 'Chess'}
                r = sync.Report(out=lambda _: None)
                sync.sync_notes(a, [n], False, r, model=model)
                nid = next(iter(a.notes))
                a.notes[nid]['fields'][installer.USER_NOTES] = 'Why not Nf6? <b>Please review.</b>'
                n['fields'][fields[-1]] = 'regenerated content'
                sync.sync_notes(a, [n], False, r, model=model)
                self.assertEqual(a.notes[nid]['fields'][installer.USER_NOTES], 'Why not Nf6? <b>Please review.</b>')
                self.assertFalse(r.failures)

    def test_second_field_migration(self):
        for model, fields, front, back in installer.MODELS:
            with self.subTest(model=model):
                a = fixtures.FakeModels(fields)
                # FakeModels exposes only the opening model; use its name for schema mechanics.
                installer.failures.clear()
                installer.install_model(a, installer.MODEL, fields, front, back, '', False)
                self.assertEqual(a.fields, fields[:1] + [installer.USER_NOTES] + fields[1:])
                installer.install_model(a, installer.MODEL, fields, front, back, '', False)
                self.assertEqual(a.added, [(installer.USER_NOTES, 1)])
                self.assertFalse(installer.failures)
                a.fields = [installer.USER_NOTES] + fields
                installer.install_model(a, installer.MODEL, fields, front, back, '', False)
                self.assertEqual(a.fields[0:2], ['Key', installer.USER_NOTES])

if __name__ == '__main__':
    unittest.main()

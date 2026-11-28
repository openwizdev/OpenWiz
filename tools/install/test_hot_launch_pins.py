#!/usr/bin/env python3
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import hot_launch_pins
from install import Refused

SCHEMA = 'openwiz.hot-update.v1'


def selection():
    return [
        dict(kind='kernel', id='kernel', version='0.2.3', path='/state/builds/kernel/0.2.3'),
        dict(kind='skills', id='build-ticket', version='0.3.0', path='/state/builds/skills/build-ticket/0.3.0'),
        dict(kind='driver', id='cloudroom', version='1.4.2', path='/state/builds/driver/cloudroom/1.4.2'),
        dict(kind='market-item', id='demo-item', version='2.0.0', path='/state/builds/market-item/demo-item/2.0.0'),
    ]


class LaunchPins(unittest.TestCase):
    def test_four_kinds_emit_the_at_start_record(self):
        pins = hot_launch_pins.snapshot(selection())
        self.assertEqual(pins.record, dict(
            schema=SCHEMA, record='launch-pins', resolution='at-start',
            components=[dict(kind=c['kind'], id=c['id'], version=c['version']) for c in selection()]))
        for c in selection():
            self.assertEqual(pins.path(c['kind'], c['id']), c['path'])

    def test_later_selection_changes_leave_the_old_snapshot_unchanged(self):
        source = selection()
        old = hot_launch_pins.snapshot(source)
        before = old.record
        source[0]['version'] = '0.2.4'
        source[0]['path'] = '/state/builds/kernel/0.2.4'
        source[1]['path'] = '/elsewhere'
        source.pop()
        self.assertEqual(old.record, before)
        self.assertEqual(old.path('kernel', 'kernel'), '/state/builds/kernel/0.2.3')
        self.assertEqual(old.path('skills', 'build-ticket'), '/state/builds/skills/build-ticket/0.3.0')
        self.assertEqual(old.path('market-item', 'demo-item'), '/state/builds/market-item/demo-item/2.0.0')
        new = hot_launch_pins.snapshot(source)
        self.assertEqual(new.record['components'][0]['version'], '0.2.4')
        self.assertEqual(new.path('kernel', 'kernel'), '/state/builds/kernel/0.2.4')

    def test_editing_a_returned_record_does_not_change_the_snapshot(self):
        pins = hot_launch_pins.snapshot(selection())
        pins.record['components'][0]['version'] = '9.9.9'
        pins.record['components'].clear()
        self.assertEqual(pins.record['components'][0]['version'], '0.2.3')

    def test_duplicate_identity_is_refused(self):
        source = selection()
        source.append(dict(source[0], version='0.2.4', path='/state/builds/kernel/0.2.4'))
        with self.assertRaisesRegex(Refused, 'duplicate'):
            hot_launch_pins.snapshot(source)

    def test_unpinned_lookup_is_refused(self):
        pins = hot_launch_pins.snapshot(selection())
        with self.assertRaisesRegex(Refused, 'not pinned'):
            pins.path('skills', 'other-skill')
        with self.assertRaisesRegex(Refused, 'not pinned'):
            pins.path('driver', 'build-ticket')

    def test_invalid_components_are_refused(self):
        for change in (dict(kind='plugin'), dict(id='Bad_Id'), dict(version='current'), dict(version='01.2.3'),
                       dict(path='relative/build'), dict(path=''), dict(extra='x')):
            with self.subTest(change=change):
                with self.assertRaises(Refused):
                    hot_launch_pins.snapshot([dict(selection()[0], **change)])
        with self.assertRaises(Refused):
            hot_launch_pins.snapshot([])


if __name__ == '__main__':
    unittest.main()

import hashlib
import json
from pathlib import Path
import unittest


FIXTURE = Path(__file__).resolve().parent
SYNTHETIC_PREFIX = "synthetic-"
REFUSAL = 'fetch integrity refused: MeMo training: sft_lora_pipeline.py'


class ModelIntegrityCases(unittest.TestCase):
    def test_local_snapshots(self):
        pin = json.loads((FIXTURE / 'pin.json').read_text(encoding='utf-8'))
        cases = json.loads((FIXTURE / 'cases.json').read_text(encoding='utf-8'))
        filenames = {'config.txt', 'weights.txt'}
        self.assertEqual(set(pin['synthetic_sha256']), {SYNTHETIC_PREFIX + name for name in filenames})
        expected_mismatches = {
            'valid': (False, set()),
            'changed-file': (False, {'weights.txt'}),
            'wrong-revision': (True, set()),
        }
        self.assertEqual(set(cases), {SYNTHETIC_PREFIX + name for name in expected_mismatches})
        for name, (wrong_revision, changed_files) in expected_mismatches.items():
            with self.subTest(case=name):
                snapshot = FIXTURE / name
                self.assertEqual(
                    {path.name for path in snapshot.iterdir()},
                    {'revision.txt', *filenames},
                )
                observed_revision = (snapshot / 'revision.txt').read_text(encoding='utf-8')
                self.assertTrue(observed_revision.endswith('\n'))
                self.assertEqual(observed_revision.count('\n'), 1)
                self.assertEqual(
                    observed_revision[:-1] != pin['synthetic_revision'], wrong_revision
                )
                self.assertEqual(
                    {
                        filename
                        for filename in filenames
                        if 'synthetic-sha256:' + hashlib.sha256(
                            (snapshot / filename).read_bytes()
                        ).hexdigest() != pin['synthetic_sha256'][SYNTHETIC_PREFIX + filename]
                    },
                    changed_files,
                )
                accepts = not (wrong_revision or changed_files)
                self.assertEqual(
                    cases[SYNTHETIC_PREFIX + name],
                    {
                        'synthetic_outcome': 'synthetic-accept' if accepts else 'synthetic-refuse',
                        'synthetic_refusal': None if accepts else 'synthetic-expected: ' + REFUSAL,
                        'synthetic_loader_marker': accepts,
                    },
                )


if __name__ == '__main__':
    unittest.main()

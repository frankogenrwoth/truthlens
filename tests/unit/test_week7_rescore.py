"""Publication-integrity regression tests using disposable synthetic artifacts."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.rescore_week7 import audit_publication
from scripts.week7_runner import RunnerError


class PublicationIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.hashes = {}
        for name in ('owner.json', 'run.json', 'result.json'):
            raw = b'{"synthetic":true}'
            (self.root / name).write_bytes(raw)
            self.hashes[name] = hashlib.sha256(raw).hexdigest()
        self.publish()

    def publish(self, status='execution_finished'):
        (self.root / 'COMPLETE.json').write_text(json.dumps({
            'publication_status': status, 'artifacts': self.hashes}), encoding='utf-8')

    def test_complete_publication_is_read_without_changing_bytes(self):
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        hashes = audit_publication(self.root)
        self.assertEqual(set(before), set(hashes))
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_modified_artifact_is_rejected_even_when_valid_json(self):
        (self.root / 'result.json').write_text('{"synthetic":false}', encoding='utf-8')
        with self.assertRaisesRegex(RunnerError, 'hash mismatch'):
            audit_publication(self.root)

    def test_unindexed_artifact_is_rejected(self):
        (self.root / 'extra.json').write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(RunnerError, 'unindexed'):
            audit_publication(self.root)

    def test_incomplete_or_aborted_publication_is_rejected(self):
        for status in ('aborted_harness_integrity', 'unknown'):
            self.publish(status)
            with self.assertRaisesRegex(RunnerError, 'did not finish'):
                audit_publication(self.root)
        self.hashes.pop('result.json')
        self.publish()
        with self.assertRaisesRegex(RunnerError, 'incomplete'):
            audit_publication(self.root)

    def test_index_cannot_escape_publication_directory(self):
        self.hashes['../outside.json'] = '0' * 64
        self.publish()
        with self.assertRaisesRegex(RunnerError, 'invalid indexed'):
            audit_publication(self.root)


if __name__ == '__main__':
    unittest.main()

import sys
import unittest
import tempfile
import sqlite3
import json
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from review_minutes_batch import classify, fingerprint, reviewed_audit
import review_minutes_batch as batch


class BatchReviewTests(unittest.TestCase):
    def test_absence(self):
        self.assertEqual(classify('Tricia Hackney, resident, was not present.')[0], 'no_comment')

    def test_absence_inside_speech_is_not_cleared(self):
        self.assertEqual(classify('Jane Doe spoke about housing. The mayor was not present.')[0], 'needs_review')

    def test_empty_hearing(self):
        self.assertEqual(classify('A public hearing was conducted on the proposed ordinance. Notice of public hearing was published October 29, 2026. Seeing no one present for comment, the Mayor declared the hearing closed.')[0], 'no_comment')

    def test_closing_does_not_swallow_speaker(self):
        self.assertEqual(classify('A public hearing was conducted on the proposed ordinance. Jane Doe spoke in support. Seeing no one present for comment, the Mayor declared the hearing closed.')[0], 'needs_review')

    def test_source_role_preserved(self):
        result = classify('The Rabhi from Temple Beth Israel spoke in support, expressing concern that the required distance should be farther from the property lines.')
        self.assertEqual(result[0], 'add_comment')
        self.assertEqual(result[2][0]['name'], 'The Rabhi from Temple Beth Israel')

    def test_official_not_public_comment(self):
        self.assertEqual(classify('The Mayor stated that the ordinance was adopted.')[0], 'needs_review')

    def test_stale_decision_not_applied(self):
        s = {'source_key': 'example', 'heading': 'PUBLIC COMMENT', 'status': 'needs_review', 'unresolved': ['None.']}
        decisions = {'example': {'fingerprint': fingerprint(s), 'passages': [{'text': 'None.', 'action': 'no_comment'}]}}
        self.assertEqual(reviewed_audit([s], decisions)[0]['status'], 'batch_review_resolved')
        s['unresolved'] = ['Jane Doe spoke in support.']
        self.assertEqual(reviewed_audit([s], decisions)[0]['status'], 'needs_review')

    def test_heading_not_combined_with_name(self):
        result = classify('EDWARD VIELMETTI\n\nMr. Vielmetti thanked Council for adding parkland.')
        self.assertEqual(result[2][0]['name'], 'EDWARD VIELMETTI')

    def test_apply_is_idempotent_and_dry_run_does_not_insert(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'data').mkdir()
            database = root / 'test.sqlite'
            with sqlite3.connect(database) as db:
                db.executescript((Path(__file__).resolve().parents[1] / 'schema.sql').read_text())
                db.execute("INSERT INTO meetings(id,date,source_url,raw_json) VALUES(1,'2026-11-05','https://example.org','{}')")
            source = {'meeting_id': 1, 'date': '2026-11-05', 'source_key': 'legacy-summary:1:10',
                      'heading': 'PUBLIC HEARINGS', 'status': 'needs_review', 'extracted': 0,
                      'unresolved': ['The Rabhi from Temple Beth Israel spoke in support.']}
            (root / 'data/minutes-extraction-audit.json').write_text(json.dumps([source]))
            def connect_test():
                db = sqlite3.connect(database)
                db.row_factory = sqlite3.Row
                return db
            def count():
                with sqlite3.connect(database) as db:
                    return db.execute('SELECT COUNT(*) FROM comments').fetchone()[0]
            for apply in (False, True, True):
                args = ['review_minutes_batch.py', '--output', str(root / 'report')] + (['--apply'] if apply else [])
                with patch.object(batch, 'ROOT', root), patch.object(batch, 'DECISIONS', root / 'data/minutes-review-decisions.json'), patch.object(batch, 'connect', connect_test), patch.object(sys, 'argv', args):
                    batch.main()
                self.assertEqual(count(), int(apply))
            with sqlite3.connect(database) as db:
                self.assertEqual(db.execute('SELECT speaker_as_recorded FROM comments').fetchone()[0], 'The Rabhi from Temple Beth Israel')


if __name__ == '__main__':
    unittest.main()

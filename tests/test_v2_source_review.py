import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from review_v2_complete import label, continuation, rowset


class V2SourceReviewTests(unittest.TestCase):
    def test_anonymous_speakers_keep_their_full_source_labels(self):
        self.assertEqual(label('A Ward 5 renter stated the ordinance will destroy the livelihood of property owners.'), 'A Ward 5 renter')
        self.assertEqual(label('An unidentified short-term rental host spoke in opposition.'), 'An unidentified short-term rental host')

    def test_clear_unrecognized_speech(self):
        self.assertEqual(label('Ken Garber, resident, clarified an earlier comment about the vote.'), 'Ken Garber')

    def test_a_hearing_list_is_not_one_speakers_continuation(self):
        source='PUBLIC HEARINGS\nA public hearing was conducted.\nThe following people spoke:\nAlice Smith\nBob Jones\n'
        existing=[{'speaker_as_recorded':'Alice Smith','text':'Alice Smith','id':1}]
        self.assertIsNone(continuation('Bob Jones',source,existing))

    def test_source_heading_attaches_a_real_continuation(self):
        source='ALICE SMITH\nAlice Smith, resident, said she supported the project.\nShe asked for a sidewalk.\nBOB JONES\nBob Jones spoke in opposition.'
        existing=[{'speaker_as_recorded':'Alice Smith','text':'Alice Smith, resident, said she supported the project.','id':1}]
        result=continuation('She asked for a sidewalk.',source,existing)
        self.assertEqual(result['existing_id'],1)
        self.assertIn('She asked for a sidewalk.',result['summary'])
        self.assertNotIn('Bob Jones',result['summary'])


if __name__=='__main__':unittest.main()

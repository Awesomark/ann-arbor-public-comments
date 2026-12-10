import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from reviewed_corrections import apply
from apply_reviewed_corrections import paragraph,BAD_NAMES

class ReviewCorrectionTests(unittest.TestCase):
    def test_patch_and_exclusion_use_source_keys_and_keep_sources(self):
        rows=[dict(id=1,_review_key='source:a',name='Fifth Streets',summary='Fragment.'),dict(id=2,_review_key='source:b',summary='Notice.')]
        result=apply(rows,{'patches':{'source:a':{'original_summary':'Fragment.','name':'Herb David','summary':'Full comment.'}},'excluded':{'source:b':{'original_summary':'Notice.'}}})
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['name'],'Herb David')
        self.assertNotIn('_review_key',result[0])
        self.assertEqual(rows[0]['summary'],'Fragment.')

    def test_source_change_requires_review(self):
        with self.assertRaises(ValueError):
            apply([dict(_review_key='a',summary='Changed source.')],{'patches':{'a':{'original_summary':'Old source.'}}})

    def test_reconstructs_wrapped_affiliation_without_merging_next_speaker(self):
        prior=set(BAD_NAMES)
        try:
            BAD_NAMES.add('American Civil Liberties Union')
            text='''JEROME STRONG - EVICTIONS
Jerome Strong, representing the
American Civil Liberties Union, stated his opposition.
Mr. Strong urged Council to act.
Jane Smith, resident, spoke in support.'''
            full=paragraph(text,'Jerome Strong','American Civil Liberties Union, stated his opposition.')
            self.assertIn('representing the American Civil Liberties Union',full)
            self.assertIn('Mr. Strong urged',full)
            self.assertNotIn('Jane Smith',full)
        finally:
            BAD_NAMES.clear();BAD_NAMES.update(prior)

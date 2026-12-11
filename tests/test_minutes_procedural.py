import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from minutes_procedural import procedural_reason
from extract_minutes import sections


class ProceduralTests(unittest.TestCase):
    def test_no_comment_before_misspelled_recess(self):
        text = 'None. RESCESS FOR A CLOSED SESSION Councilmember Hartwell moved that Council recess for an executive session to discuss privileged attorney-client communications.'
        self.assertIsNotNone(procedural_reason(text))
        parts = list(sections('PUBLIC COMMENTARY - GENERAL\nNone.\nRESCESS FOR A CLOSED SESSION\nCouncilmember Hartwell moved that Council recess.'))
        self.assertEqual(parts[0]['lines'], ['None.'])

    def test_rules_with_leading_ellipsis_and_ocr_numbers(self):
        self.assertIsNotNone(procedural_reason('…The total time allocation to Public Commentary - Reserved Time shall be 2733 minutes. A total of 911 speakers shall be allowed to address Council.'))

    def test_real_speech_and_continuations_are_preserved(self):
        for text in ['Jane Doe spoke about revising the total time allocation to Public Commentary.', 'He added that Council should change the ordinance.', 'A public hearing was conducted. The following people spoke in support: Jane Doe', 'An Ordinance to Amend Chapter 55. Jane Doe spoke in opposition.']:
            self.assertIsNone(procedural_reason(text))

    def test_empty_hearing_and_title(self):
        self.assertIsNotNone(procedural_reason('Revise: Amendment to Chapter 55, Rezoning of 0.88 acre (Ordinance No. 5-03)'))
        self.assertIsNotNone(procedural_reason('Dawson Property, 2640 Geddes Avenue. There being no one to speak, the Mayor declared the hearing closed.'))


if __name__ == '__main__':
    unittest.main()

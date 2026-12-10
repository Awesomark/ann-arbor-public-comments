import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from extract_minutes import split_summaries


class MinutesSpeakerTests(unittest.TestCase):
    def test_single_newline_separates_speakers(self):
        source=("An unknown speaker expressed concerns about industry zoning.\r\n"
                "Michelle Cooker, Fifth Street, spoke in opposition.\r\n"
                "Adam McCue, resident, spoke in support. He stated more housing is needed.\r\n"
                "An unidentified resident spoke about affordability. He urged Council to act.")
        rows,pending=split_summaries(source)
        self.assertEqual([r['name'] for r in rows],['An unknown speaker','Michelle Cooker','Adam McCue','An unidentified resident'])
        self.assertEqual(rows[0]['summary'],'An unknown speaker expressed concerns about industry zoning.')
        self.assertNotIn('Michelle Cooker',rows[0]['summary'])
        self.assertIn('He stated more housing',rows[2]['summary'])
        self.assertEqual(pending,[])

    def test_wrapped_lines_do_not_split_a_speaker(self):
        source='''JOHN SMITH - HOUSING
John Smith, resident, spoke about the need for
more housing and urged Council to act.
Mr. Smith said this would help his neighborhood.
He thanked Council.
JANE DOE - STREETS
Jane Doe, Ward 1, spoke about safer streets.'''
        rows,pending=split_summaries(source)
        self.assertEqual([r['name'] for r in rows],['John Smith','Jane Doe'])
        self.assertIn('Mr. Smith said',rows[0]['summary'])

    def test_unnamed_descriptions_are_preserved(self):
        rows,pending=split_summaries('A UM student and recent Pioneer High School graduate spoke in support.\nA caller named Ross spoke in support.\nA downtown property owner spoke in opposition.')
        self.assertEqual([r['name'] for r in rows],['A UM student and recent Pioneer High School graduate','A caller named Ross','A downtown property owner'])

    def test_no_comma_and_staff_not_mistaken_for_speakers(self):
        rows,pending=split_summaries('The Mayor stated that the hearing was open.\nMark Madonna spoke in support.\nThere being no further speakers, the hearing closed.')
        self.assertEqual([r['name'] for r in rows],['Mark Madonna'])

    def test_wrapped_parking_topics_are_not_speaker_names(self):
        examples=[
          ('Howard Frehsee', "Howard Frehsee, State Street Lofts developer, objected to the amendment to the State\nStreet Lofts Parking Agreement. He stated that the agreement was negotiated in good faith."),
          ('Stephen Bergman', "Stephen Bergman, President of the State Street Area Association,\nspoke in support of repairing the\nMaynard Parking Structure. Mr. Bergman stated that clean parking is essential."),
          ('David Noel', "David Noel, resident, thanked the Mayor for her stand on the proposed Kline's\nParking Structure. He said that housing should have been included.")]
        for name,source in examples:
            with self.subTest(name=name):
                rows,pending=split_summaries(source)
                self.assertEqual([r['name'] for r in rows],[name])
                self.assertEqual(rows[0]['summary'],' '.join(source.split()))
                self.assertEqual(pending,[])


if __name__=='__main__':
    unittest.main()

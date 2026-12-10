import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from extract_comments import parse_ecomments


class ECommentTests(unittest.TestCase):
    def test_page_break_inside_header_and_body(self):
        text='''--- Page 1 ---
City Council
10-19-26 19:00
Agenda Name Comments Support Oppose Neutral
Agenda Item: eComments for CA-7 Carey Street
Overall Sentiment
Jane Doe
Location:
--- Page 2 ---
Submitted At: 3:00pm 10-19-26
Please improve this
--- Page 3 ---
dangerous crossing.
John Doe
Location:
Submitted At: 2:00pm 10-19-26
I agree.
'''
        comments=parse_ecomments(text)
        self.assertEqual(len(comments),2)
        self.assertEqual(comments[0]['text'],'Please improve this\ndangerous crossing.')
        self.assertEqual(comments[0]['page_start'],1)
        self.assertEqual(comments[0]['page_end'],3)
        self.assertNotIn('John Doe',comments[0]['text'])

    def test_combined_report_preserves_meeting_and_agenda_boundaries(self):
        text='''--- Page 1 ---
City Council
10-19-26 19:00
Agenda Name Comments Support Oppose Neutral
Agenda Item: eComments for CA-7 Carey Street
Overall Sentiment
Jane Doe
Location:
Submitted At: 3:00pm 10-19-26
Please improve this crossing.
City Council
10-05-26 19:00
Agenda Name Comments Support Oppose Neutral
Sentiments for All Agenda Items
Agenda Item: eComments for C-2 Animal Welfare
Overall Sentiment
John Doe
Location:
Submitted At: 2:00pm 10-05-26
Please pass this ordinance.
'''
        comments=parse_ecomments(text)
        self.assertEqual(comments[0]['meeting_date'],'10-19-26')
        self.assertEqual(comments[1]['meeting_date'],'10-05-26')
        self.assertEqual(comments[0]['text'],'Please improve this crossing.')
        self.assertEqual(comments[1]['agenda'],'C-2 Animal Welfare')

    def test_malformed_name_boundary_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_ecomments('Submitted At: 3:00pm 10-19-26\nNo identified author')


if __name__=='__main__':
    unittest.main()

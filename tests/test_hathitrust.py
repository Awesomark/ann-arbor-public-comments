import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from import_hathitrust import parse

class HistoricalTests(unittest.TestCase):
    def test_sections_pages_and_business_boundaries(self):
        text='''## p. 1 (#1) ########
Council 1
December 7, 1987
REGULAR SESSION DECEMBER 7, 1987
The regular session was called to order.
AUDIENCE PARTICIPATION - Reserved Time
JANE SMITH - PARKS
Jane Smith, 123 Main, spoke in support.
PUBLIC HEARINGS
REZONING
A public hearing was conducted.
John Jones of Local Architects, spoke in opposition.
There being no one else to speak the hearing closed.
APPROVAL OF AGENDA
PUBLIC HEARING DATE FOR SEWER
Whereas, the department requested funds.
## p. 2 (#2) ########
Council 2
December 8, 1987
WORKING SESSION DECEMBER 8, 1987
The working session was called to order.
AUDIENCE PARTICIPATION - General
Jane Smith, resident, spoke in opposition.
'''
        meetings,review=parse(text,'test')
        self.assertEqual(meetings[0]['date'],'1987-12-07')
        self.assertEqual([(c['name'],c['type']) for c in meetings[0]['comments']],[('Jane Smith','Public comment'),('John Jones','Public hearing comment')])
        self.assertEqual(meetings[1]['comments'],[])
        self.assertEqual(meetings[0]['comments'][0]['page'],1)

    def test_wrapped_organization_and_written_letter(self):
        meetings,review=parse("""## p. 1 (#1) ########
Council 1
December 7, 1987
REGULAR SESSION DECEMBER 7, 1987
The regular session was called to order.
AUDIENCE PARTICIPATION - General
JEROME STRONG - EVICTIONS
Jerome Strong, representing the
American Civil Liberties Union, stated that eviction raises constitutional questions.
A communication was received from Jane Smith opposing the proposal.
She requested its rejection.
John Jones, resident, spoke in support.
ADJOURNMENT
""",'test')
        rows=meetings[0]['comments']
        self.assertEqual([r['name'] for r in rows],['Jerome Strong','John Jones'])
        self.assertIn('American Civil Liberties Union',rows[0]['summary'])
        self.assertNotIn('communication',rows[0]['summary'])

    def test_conflicting_date_is_withheld(self):
        meetings,review=parse('''## p. 1 (#1) ########
Council 1
March 10, 1988
SPECIAL SESSION MARCH 10, 1987
The special session was called to order.
''','test')
        self.assertIsNone(meetings[0]['date'])
        self.assertEqual(review[0]['reason'],'Conflicting session and page dates')

    def test_scan_number_and_repeated_heading(self):
        meetings, _ = parse("""## p. (#7) ########
November 23, 1987
REGULAR SESSION NOVEMBER 23, 1987
REGULAR SESSION NOVEMBER 23, 1987
The session was called to order.
PUBLIC COMMENTARY
Jane Smith, representing Conservation
Clubs, spoke in support.
City Attorney Bruce Jones stated the legal requirements.
John Jones, resident, spoke in opposition.
ADJOURNMENT
""", 'test')
        self.assertEqual(len(meetings), 1)
        self.assertEqual(meetings[0]['page'], 7)
        self.assertEqual([c['name'] for c in meetings[0]['comments']], ['Jane Smith', 'John Jones'])
        self.assertNotIn('City Attorney', meetings[0]['comments'][0]['summary'])

    def test_agenda_precedes_minutes_and_next_meeting(self):
        text="""## p. 1 (#5) ########
April 9, 1979
SPECIAL SESSION-MONDAY, APRIL 9, 1979
AGENDA - COUNCIL - SPECIAL SESSION
AUDIENCE PARTICIPATION
Reserved Time
1. Jane Smith Topic. Appeared
APPROVAL OF AGENDA
Other agenda entries
More agenda entries
The meeting was called to order by Mayor Belcher.
AUDIENCE PARTICIPATION
Jane Smith, resident, spoke in support.
REPORT OF PUBLIC HEARING
John Jones, resident, spoke in opposition.
ADJOURNMENT
## p. 2 (#6) ########
April 16, 1979
REGULAR SESSION-MONDAY, APRIL 16, 1979
AGENDA - COUNCIL - REGULAR SESSION
AUDIENCE PARTICIPATION
Another agenda list
Some more agenda entries
More entries
More entries
The meeting was called to order by Mayor Belcher.
PUBLIC COMMENTARY
Mary Brown, resident, spoke about parks.
ADJOURNMENT
"""
        meetings, _ = parse(text, 'test')
        self.assertEqual([m['date'] for m in meetings], ['1979-04-09', '1979-04-16'])
        self.assertEqual([(c['name'],c['type']) for c in meetings[0]['comments']], [('Jane Smith','Public comment'),('John Jones','Public hearing comment')])
        self.assertEqual([c['name'] for c in meetings[1]['comments']], ['Mary Brown'])

    def test_hyphenated_reserved_time_and_honorific_names(self):
        meetings, _ = parse("""## p. 1060 (#14) ########
September 9, 1968
REGULAR SESSION SEPTEMBER 9, 1968
The session was called to order.
REPORT OF PUBLIC HEARING
There being no further comment, the hearing closed.
AUDIENCE PARTICIPATION-RESERVED TIME
Mrs. Pearl Wander addressed Council relative to school traffic.
## p. 1061 (#15) ########
Mr. Leonard Hyman, Attorney for Maple Village Shopping Center
addressed Council requesting permission to issue occupancy permits.
Bill Krammler, Engineer for the developer, also spoke.
ORDINANCES
""", 'test')
        self.assertEqual([(c['name'],c['type']) for c in meetings[0]['comments']], [('Pearl Wander','Public comment'),('Leonard Hyman','Public comment'),('Bill Krammler','Public comment')])

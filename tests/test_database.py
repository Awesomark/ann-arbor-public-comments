import importlib.util
from pathlib import Path
import sqlite3
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('database', ROOT / 'scripts/database.py')
database = importlib.util.module_from_spec(spec)
spec.loader.exec_module(database)


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.executescript((ROOT / 'schema.sql').read_text())
        self.db.execute("INSERT INTO meetings(id,date,source_url,raw_json) VALUES(1,'2020-01-01','https://example.org','{}')")

    def tearDown(self):
        self.db.close()

    def item(self, id, sequence, title, number=None, note=None):
        return dict(EventItemId=id, EventItemAgendaSequence=sequence, EventItemTitle=title,
                    EventItemAgendaNumber=number, EventItemMinutesNote=note)

    def test_speaker_children_without_council_remarks(self):
        items = [self.item(1,1,'PUBLIC COMMENTARY - RESERVED TIME'),
                 self.item(2,2,'Jane Doe - Housing','1.','Jane discussed housing.'),
                 self.item(3,3,'COMMUNICATIONS FROM COUNCIL','CC','Mayor discussed housing.')]
        database.import_items(self.db,1,list(reversed(items)))
        self.assertEqual(self.db.execute('SELECT item_id FROM records').fetchall(),[(2,)])

    def test_reimport_updates_search_without_duplicates(self):
        items = [self.item(1,1,'PUBLIC COMMENT - GENERAL',note='Housing testimony')]
        database.import_items(self.db,1,items)
        items[0]['EventItemMinutesNote'] = 'Bicycle testimony'
        database.import_items(self.db,1,items)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM records').fetchone()[0],1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM records_fts WHERE records_fts MATCH 'housing'").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM records_fts WHERE records_fts MATCH 'bicycle'").fetchone()[0],1)

    def test_hearing_notice_is_not_testimony(self):
        self.assertEqual(database.category(self.item(1,1,'Public Hearing Notice','F-2')),'other')
        self.assertEqual(database.category(self.item(2,2,'Rezoning','PH-1')),'public_hearing')

    def test_written_references_not_claimed_as_comments(self):
        database.import_items(self.db,1,[self.item(1,1,'Agenda Response Memo and eComments','AC-1')])
        self.assertEqual(self.db.execute('SELECT kind FROM records').fetchone()[0],'written_reference')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM comments').fetchone()[0],0)


if __name__ == '__main__':
    unittest.main()

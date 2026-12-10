import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from legistar_table import collect,PAGE


class PublicOnlyTests(unittest.TestCase):
    def test_written_and_transcript_records_are_not_exported(self):
        db=sqlite3.connect(':memory:')
        db.row_factory=sqlite3.Row
        db.executescript((Path(__file__).resolve().parents[1]/'schema.sql').read_text())
        db.execute("INSERT INTO meetings(id,date,source_url,raw_json) VALUES(1,'2026-01-01','https://example.org','{}')")
        for key,kind,basis in [('public','spoken','minutes_summary'),('written','written','written_original'),('captions','spoken','automatic_transcript')]:
            db.execute('''INSERT INTO comments(meeting_id,speaker_as_recorded,kind,text,text_basis,source_url,source_key)
                VALUES(1,?,?,?,?,?,?)''',(key,kind,'Source text',basis,'https://example.org',key))
        for mid,description in [(2,'Work Session'),(3,'Joint Working Session with DDA'),(4,'City Council Planning Session'),(5,None)]:
            db.execute("INSERT INTO meetings(id,date,description,source_url,raw_json) VALUES(?,'2026-01-02',?,'https://example.org','{}')",(mid,description))
            db.execute("INSERT INTO comments(meeting_id,kind,text,text_basis,source_url) VALUES(?,'spoken','Work session comment','minutes_summary','https://example.org')",(mid,))
        db.execute("INSERT INTO items(id,meeting_id,title,category,raw_json) VALUES(1,5,'WS - WORK SESSION','other','{}')")
        db.execute("INSERT INTO items(id,meeting_id,title,category,raw_json) VALUES(2,1,'Approve Work Session Minutes of January 2','other','{}')")
        with patch('legistar_table.read_audit',return_value=[]):
            data=collect(db)
        self.assertEqual([r['name'] for r in data['rows']],['public'])
        self.assertEqual(data['totals'],{'public':1})
        self.assertEqual([m['meeting_id'] for m in data['coverage']],[1])
        self.assertNotIn('written',data['coverage'][0])
        self.assertNotIn('Written submission',PAGE)
        self.assertNotIn('Read submission',PAGE)
        self.assertNotIn('id="type"',PAGE)
        self.assertEqual(data['rows'][0]['type'],'Public comment')
        db.execute("INSERT INTO items(id,meeting_id,title,category,raw_json) VALUES(3,1,'Rezoning','public_hearing','{}')")
        db.execute("UPDATE comments SET item_id=3 WHERE source_key='public'")
        with patch('legistar_table.read_audit',return_value=[]):
            self.assertEqual(collect(db)['rows'][0]['type'],'Public hearing comment')
        db.execute("UPDATE comments SET item_id=NULL,source_locator=? WHERE source_key='public'",(json.dumps({'heading':'PUBLIC HEARINGS'}),))
        with patch('legistar_table.read_audit',return_value=[]):
            self.assertEqual(collect(db)['rows'][0]['type'],'Public hearing comment')
        db.close()


if __name__=='__main__':
    unittest.main()

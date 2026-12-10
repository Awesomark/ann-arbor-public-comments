import sys
from pathlib import Path
import unittest
import sqlite3
import json

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from source_policy import is_council_email_archive,apply_document_exclusions


class SourcePolicyTests(unittest.TestCase):
    def test_generic_headers_require_review_but_ecomments_remain(self):
        db=sqlite3.connect(':memory:')
        db.row_factory=sqlite3.Row
        schema=Path(__file__).resolve().parents[1]/'schema.sql'
        db.executescript(schema.read_text())
        db.execute("INSERT INTO meetings(id,date,source_url,raw_json) VALUES(1,'2022-01-03','https://example.org','{}')")
        db.execute("INSERT INTO documents(id,name,url) VALUES(1,'Agenda Response Memo.pdf','https://example.org/memo.pdf')")
        for key,method,status in [('memo','published_email_headers','extracted_unreviewed'),('public','structured_ecomment_pdf','extracted_unreviewed'),('reviewed','published_email_headers','verified_public_submission')]:
            db.execute('''INSERT INTO comments(meeting_id,document_id,speaker_as_recorded,kind,text,text_basis,source_url,source_locator,review_status,source_key)
                VALUES(1,1,?,'written','Source text','written_original','https://example.org',?,?,?)''',
                (key,json.dumps({'method':method}),status,key))
        apply_document_exclusions(db)
        apply_document_exclusions(db)
        self.assertEqual({r['source_key'] for r in db.execute('SELECT source_key FROM included_comments')},{'public','reviewed'})
        self.assertEqual(db.execute('SELECT COUNT(*) FROM comments').fetchone()[0],3)
        self.assertEqual(db.execute('SELECT COUNT(*) FROM comment_exclusions').fetchone()[0],1)
        db.close()

    def test_archive_name_variants(self):
        for name in ['Council Emails & Redaction List.10-18-10','Council E-mails 8-19-2013','CC Emails 6.15_Redacted.pdf','Redactions List and Emails.12-21-09.pdf']:
            with self.subTest(name=name):
                self.assertTrue(is_council_email_archive(name))

    def test_dedicated_submissions_are_kept(self):
        for name in ['ecomments_export.pdf','T. Whitaker opposition email.pdf','601 forest email to Mayor & Council','Letter regarding emails of council','Letter to Council on Argo Dam']:
            with self.subTest(name=name):
                self.assertFalse(is_council_email_archive(name))

    def test_redaction_log_identifies_generic_packet(self):
        self.assertTrue(is_council_email_archive('Attachment 1.pdf','--- Page 1 ---\nEmail Redactions List Pursuant to Council Resolution R-09-386'))

    def test_later_quoted_log_does_not_exclude_individual_letter(self):
        self.assertFalse(is_council_email_archive('Letter.pdf','--- Page 1 ---\nMy comments.\n--- Page 2 ---\nEmail Redactions List Pursuant to Council Resolution R-09-386'))


if __name__=='__main__':
    unittest.main()

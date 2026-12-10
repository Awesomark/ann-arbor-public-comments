"""Collection exclusions requested by the user; originals remain on disk."""
import re

RULE='council_email_archive'
REASON='General council email archive / redaction-log packet; excluded from the public comment collection.'


def is_council_email_archive(name,text=''):
    name=' '.join((name or '').lower().split())
    # Keep individual project letters/emails; these patterns identify archive
    # packets rather than every attachment that happens to mention email.
    if re.search(r'\b(?:council|cc)\s+e[ -]?mails?\b',name):
        return True
    if re.search(r'\bredactions?\s+list\b',name) and re.search(r'e[ -]?mails?\b|council',name):
        return True
    first_page=(text or '').split('--- Page 2 ---')[0][:10000]
    return bool(re.search(r'(?:e[ -]?mail\s+)?redactions?\s+list\s+pursuant\s+to\s+council\s+resolution',first_page,re.I))


def apply_document_exclusions(db):
    db.execute('DELETE FROM document_exclusions WHERE rule=?',(RULE,))
    excluded=[]
    for doc in db.execute('SELECT id,name,substr(extracted_text,1,10000) extracted_text FROM documents').fetchall():
        if is_council_email_archive(doc['name'],doc['extracted_text']):
            db.execute('INSERT OR IGNORE INTO document_exclusions(document_id,rule,reason) VALUES(?,?,?)',(doc['id'],RULE,REASON))
            excluded.append(doc['id'])
    apply_correspondence_review_gate(db)
    return excluded


def apply_correspondence_review_gate(db):
    rule='unclassified_correspondence'
    db.execute('DELETE FROM comment_exclusions WHERE rule=?',(rule,))
    db.execute('''INSERT OR IGNORE INTO comment_exclusions(source_key,rule,reason)
        SELECT c.source_key,?,? FROM comments c
        WHERE c.kind='written' AND json_extract(c.source_locator,'$.method')='published_email_headers'
        AND c.review_status!='verified_public_submission' AND c.source_key IS NOT NULL
        AND NOT EXISTS(SELECT 1 FROM document_exclusions d WHERE d.document_id=c.document_id)''',
        (rule,'Generic email/memo headers do not establish a public submission. Source classification is required before publication.'))

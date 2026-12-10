"""Extract individual eComments and separately identify named minutes summaries.

Written comment boundaries come from explicit name/Location/Submitted At fields.
Every written row retains its PDF pages and source agenda item. No staff memos,
reference-only agenda entries, absence notices, or full meetings become comments.
"""
import bisect
import argparse
import json
import hashlib
import re

from database import ROOT, connect
from source_policy import apply_document_exclusions

PERSON = re.compile(r'(?m)^(?P<name>[^\n]+)\nLocation:[^\n]*\n\s*Submitted At:\s*(?P<submitted>[^\n]+)\n')
AGENDA = re.compile(r'(?ms)^Agenda Item: eComments for (?P<title>.*?)\nOverall Sentiment\s*\n')
PAGE = re.compile(r'--- Page (\d+) ---\n')
MEETING = re.compile(r'(?m)^(?P<body>(?:City Council|Steffan Test)[^\n]*(?:\n(?!\d{2}-\d{2}-\d{2} \d{2}:\d{2}|Agenda Item:|Submitted At:)[^\n]*){0,8})\n(?P<date>\d{2}-\d{2}-\d{2}) \d{2}:\d{2}\nAgenda Name')


def parse_ecomments(raw):
    parts = list(PAGE.finditer(raw))
    clean, positions, page_numbers = '', [], []
    if parts:
        for n, marker in enumerate(parts):
            positions.append(len(clean))
            page_numbers.append(int(marker.group(1)))
            clean += raw[marker.end():parts[n+1].start() if n+1<len(parts) else len(raw)].strip('\n')+'\n'
    else:
        clean, positions, page_numbers = raw, [0], [1]
    people = list(PERSON.finditer(clean))
    headers = list(AGENDA.finditer(clean))
    meetings = list(MEETING.finditer(clean))
    if len(people) != clean.count('Submitted At:'):
        raise ValueError('Could not identify every Submitted At field')
    def page_at(offset):
        return page_numbers[max(0,bisect.bisect_right(positions,offset)-1)]
    comments = []
    for n,person in enumerate(people):
        end = people[n+1].start() if n+1<len(people) else len(clean)
        following = [h.start() for h in headers if h.start()>=person.end()]
        following += [m.start() for m in meetings if m.start()>=person.end()]
        if following:
            end = min(end,min(following))
        body = clean[person.end():end].strip()
        previous = [h for h in headers if h.end()<=person.start()]
        meeting = [m for m in meetings if m.end()<=person.start()]
        if not body or not previous:
            raise ValueError('Missing comment body or source agenda heading')
        comments.append(dict(speaker=person['name'].strip(), text=body,
                             submitted=person['submitted'].strip(),
                             agenda=' '.join(previous[-1]['title'].split()),
                             meeting_date=meeting[-1]['date'] if meeting else None,
                             council=not meeting or meeting[-1]['body'].startswith('City Council'),
                             page_start=page_at(person.start()), page_end=page_at(max(person.end(),end-1))))
    return comments


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--public-only',action='store_true',help='Extract named public comment summaries only; skip written material')
    args=parser.parse_args()
    audit=[]
    with connect() as db:
        if not args.public_only:
            apply_document_exclusions(db)
        if 'source_key' not in [row['name'] for row in db.execute('PRAGMA table_info(comments)')]:
            db.execute('ALTER TABLE comments ADD COLUMN source_key TEXT')
        db.execute('CREATE UNIQUE INDEX IF NOT EXISTS comments_source_key ON comments(source_key)')
        # Rebuild only this parser's unreviewed output atomically; preserve any
        # manually reviewed contributions and all other importers' records.
        if not args.public_only:
            db.execute("DELETE FROM comments WHERE source_key LIKE 'ecomment:%' AND review_status='extracted_unreviewed'")
        docs=[] if args.public_only else db.execute("SELECT * FROM documents WHERE lower(name) LIKE '%ecomment%' AND NOT EXISTS(SELECT 1 FROM document_exclusions e WHERE e.document_id=documents.id) ORDER BY id").fetchall()
        for doc in docs:
            text = doc['extracted_text'] or ''
            if 'Submitted At:' not in text:
                audit.append(dict(document_id=doc['id'],status='no_structured_comment_text',count=0))
                continue
            parsed=parse_ecomments(text)
            meetings=db.execute('''SELECT DISTINCT m.id,m.date FROM meetings m JOIN items i ON i.meeting_id=m.id
                JOIN item_documents x ON x.item_id=i.id WHERE x.document_id=? ORDER BY m.date''',(doc['id'],)).fetchall()
            mt=re.search(r'Meeting Time:\s*(\d{2})-(\d{2})-(\d{2})',text)
            if mt:
                actual_date=f'20{mt[3]}-{mt[1]}-{mt[2]}'
                meetings=[m for m in meetings if m['date']==actual_date]
            first_page=text.split('--- Page 2 ---')[0]
            totals=re.search(r'(?m)^\d+\s+(\d+)\s+\d+\s+\d+\s+\d+\s*$',first_page)
            expected=int(totals[1]) if totals and len(set(c['meeting_date'] for c in parsed))==1 else None
            if expected is not None and expected!=len(parsed):
                raise ValueError(f"Report {doc['id']}: expected {expected}, extracted {len(parsed)}")
            for n,comment in enumerate(parsed):
                if not comment['council']:
                    continue
                target=meetings
                if comment['meeting_date']:
                    mm,dd,yy=comment['meeting_date'].split('-')
                    target=db.execute('SELECT id,date FROM meetings WHERE date=?',(f'20{yy}-{mm}-{dd}',)).fetchall()
                if len(target)>1:
                    file_number=re.search(r'\b\d{2}-\d{3,6}\b',comment['agenda'])
                    agenda_number=comment['agenda'].split()[0]
                    if file_number:
                        allowed={r['meeting_id'] for r in db.execute('SELECT meeting_id FROM items WHERE agenda_number=? AND json_extract(raw_json,\'$.EventItemMatterFile\')=?',(agenda_number,file_number[0]))}
                        target=[m for m in target if m['id'] in allowed]
                    else:
                        linked={m['id'] for m in meetings}
                        target=[m for m in target if m['id'] in linked]
                if len(target)!=1:
                    audit.append(dict(document_id=doc['id'],status='ambiguous_comment_meeting',speaker=comment['speaker'],meeting_date=comment['meeting_date'],count=1))
                    continue
                identity='|'.join([str(target[0]['id']),comment['speaker'],comment['submitted'],comment['agenda'],' '.join(comment['text'].split())])
                key='ecomment:'+hashlib.sha256(identity.encode()).hexdigest()
                locator={k:comment[k] for k in ('page_start','page_end','submitted','agenda')}
                locator['method']='structured_ecomment_pdf'
                db.execute('''INSERT INTO comments(meeting_id,document_id,speaker_as_recorded,kind,text,text_basis,
                    source_url,source_locator,review_status,source_key) VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(source_key) DO NOTHING''',
                    (target[0]['id'],doc['id'],comment['speaker'],'written',comment['text'],'written_original',
                     doc['url'],json.dumps(locator),'extracted_unreviewed',key))
            audit.append(dict(document_id=doc['id'],status='extracted',count=len(parsed),expected=expected))
        # These are explicitly summaries, never the speaker's original words.
        for item in db.execute("""SELECT i.*,m.source_url FROM items i JOIN meetings m ON m.id=i.meeting_id
            WHERE i.category='public_comment' AND COALESCE(i.minutes_note,'')<>''""").fetchall():
            if not re.fullmatch(r'\d+\.?',item['agenda_number'] or ''):
                continue
            note=item['minutes_note'].strip()
            if re.search(r'\b(?:not present|did not (?:speak|appear)|absent|declined to speak)\b',note,re.I):
                continue
            speaker=re.split(r'\s+[–—-]\s+',item['title'],maxsplit=1)[0].strip()
            if len(speaker)>100 or not re.search(r'\b(?:spoke|addressed|expressed|urged|thanked|stated|asked|called|requested|discussed|commented)\b',note,re.I):
                continue
            db.execute('''INSERT INTO comments(meeting_id,item_id,speaker_as_recorded,kind,text,text_basis,
                source_url,source_locator,review_status,source_key) VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(source_key) DO UPDATE SET text=excluded.text,speaker_as_recorded=excluded.speaker_as_recorded''',
                (item['meeting_id'],item['id'],speaker,'spoken',note,'minutes_summary',item['source_url'],
                 json.dumps({'agenda_number':item['agenda_number'],'title':item['title']}),'extracted_unreviewed',f"minutes:{item['id']}"))
        db.commit()
        for row in db.execute('SELECT kind,text_basis,COUNT(*) n FROM comments GROUP BY kind,text_basis'):
            print(dict(row))
    if not args.public_only:
        (ROOT/'data/comment-extraction-audit.json').write_text(json.dumps(audit,indent=2))
        print('Report extraction:',{status:sum(x['status']==status for x in audit) for status in {x['status'] for x in audit}})


if __name__=='__main__':
    main()

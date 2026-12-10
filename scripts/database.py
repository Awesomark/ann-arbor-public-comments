"""Download public Ann Arbor Legistar records, preserving provenance and gaps.

Standard library only. Cached downloads allow interrupted backfills to resume.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
import html
import json
from pathlib import Path
import re
import sqlite3
import time
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / 'data/comments.sqlite'
API = 'https://webapi.legistar.com/v1/a2gov'


def connect():
    DB.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    had_comment_index = db.execute("SELECT 1 FROM sqlite_master WHERE name='comments_fts'").fetchone()
    db.executescript((ROOT / 'schema.sql').read_text())
    view=db.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name='included_comments'").fetchone()
    if view and 'comment_exclusions' not in view[0]:
        db.executescript('''DROP VIEW included_comments;
            CREATE VIEW included_comments AS SELECT c.* FROM comments c
            WHERE NOT EXISTS(SELECT 1 FROM document_exclusions e WHERE e.document_id=c.document_id)
            AND NOT EXISTS(SELECT 1 FROM comment_exclusions e WHERE e.source_key=c.source_key);''')
    if not had_comment_index:
        db.execute("INSERT INTO comments_fts(comments_fts) VALUES('rebuild')")
        db.commit()
    return db


def fetch(path, cache, refresh=False):
    if cache.exists() and not refresh:
        return json.loads(cache.read_text())
    for attempt in range(4):
        try:
            req = urllib.request.Request(API + path, headers={'User-Agent': 'AnnArborPublicCommentResearch/0.1'})
            with urllib.request.urlopen(req, timeout=60) as response:
                value = json.load(response)
            if not isinstance(value, list):
                raise ValueError('Expected an API list')
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix('.tmp')
            tmp.write_text(json.dumps(value, ensure_ascii=False))
            tmp.replace(cache)
            return value
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def plain(value):
    return html.unescape(re.sub(r'<[^>]*>', '', value or '')).strip()


def category(item):
    title = plain(item.get('EventItemTitle')).lower()
    number = item.get('EventItemAgendaNumber') or ''
    if re.search(r'e[ -]?comments?|correspondence|council emails|communications? from (?:the )?public', title):
        return 'written_candidate'
    if re.match(r'public comment(?:ary)?\b', title):
        return 'public_comment'
    if re.match(r'PH(?:-|\d)', number, re.I):
        return 'public_hearing'
    return 'other'


def index(db, cutoff, refresh=False):
    skip = 0
    total = 0
    while True:
        query = urllib.parse.urlencode({
            '$filter': f"EventBodyId eq 138 and EventDate le datetime'{cutoff}T23:59:59'",
            '$orderby': 'EventDate asc,EventId asc', '$top': 1000, '$skip': skip})
        events = fetch('/events?' + query, ROOT / f'data/raw/index-{cutoff}-{skip}.json', refresh)
        for e in events:
            db.execute('''INSERT INTO meetings(id,date,description,source_url,video_url,minutes_url,agenda_url,raw_json)
                VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                date=excluded.date,description=excluded.description,source_url=excluded.source_url,
                video_url=excluded.video_url,minutes_url=excluded.minutes_url,agenda_url=excluded.agenda_url,
                raw_json=excluded.raw_json''',
                (e['EventId'], e['EventDate'][:10], e.get('EventComment'), e['EventInSiteURL'],
                 e.get('EventMedia') or e.get('EventVideoPath'), e.get('EventMinutesFile'), e.get('EventAgendaFile'), json.dumps(e)))
        db.commit()
        total += len(events)
        if len(events) < 1000:
            break
        skip += len(events)
    print(f'Indexed {total} meetings through {cutoff}', flush=True)


def import_items(db, meeting_id, items):
    in_public_comment = False
    for i in sorted(items, key=lambda x: (x.get('EventItemAgendaSequence') is None,
                                         x.get('EventItemAgendaSequence') or 0)):
        cat = category(i)
        title = plain(i.get('EventItemTitle'))
        notes = plain(i.get('EventItemMinutesNote'))
        number = i.get('EventItemAgendaNumber') or ''
        numbered_speaker = bool(re.fullmatch(r'\d+\.?', number))
        if cat == 'public_comment':
            in_public_comment = True
        elif in_public_comment and (numbered_speaker or title.lower().startswith('alternates:')):
            cat = 'public_comment'
        else:
            in_public_comment = False
        db.execute('''INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            sequence=excluded.sequence,agenda_number=excluded.agenda_number,title=excluded.title,
            agenda_note=excluded.agenda_note,minutes_note=excluded.minutes_note,
            matter_id=excluded.matter_id,category=excluded.category,raw_json=excluded.raw_json''',
            (i['EventItemId'], meeting_id, i.get('EventItemAgendaSequence'), i.get('EventItemAgendaNumber'),
             title, plain(i.get('EventItemAgendaNote')), notes, i.get('EventItemMatterId'), cat, json.dumps(i)))
        if cat in ('public_comment', 'public_hearing') and notes:
            db.execute('''INSERT INTO records(item_id,kind,title,text) VALUES(?,?,?,?)
                ON CONFLICT(item_id) DO UPDATE SET kind=excluded.kind,title=excluded.title,text=excluded.text''',
                (i['EventItemId'], 'minutes_summary', title, notes))
        elif cat == 'written_candidate':
            db.execute('''INSERT INTO records(item_id,kind,title,text) VALUES(?,?,?,?)
                ON CONFLICT(item_id) DO UPDATE SET kind=excluded.kind,title=excluded.title,text=excluded.text''',
                (i['EventItemId'], 'written_reference', title, notes or plain(i.get('EventItemAgendaNote'))))
        for a in i.get('EventItemMatterAttachments') or []:
            if not a.get('MatterAttachmentHyperlink'):
                continue
            name = a.get('MatterAttachmentName') or ''
            candidate = int(cat == 'written_candidate' or bool(re.search(
                r'e[ -]?comment|correspondence|public comment', name, re.I)))
            db.execute('''INSERT INTO documents(id,name,url,candidate_written_comment) VALUES(?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name,url=excluded.url,
                candidate_written_comment=MAX(documents.candidate_written_comment,excluded.candidate_written_comment)''',
                (a['MatterAttachmentId'], name, a['MatterAttachmentHyperlink'], candidate))
            db.execute('INSERT OR IGNORE INTO item_documents VALUES(?,?)', (i['EventItemId'], a['MatterAttachmentId']))
    db.execute("UPDATE meetings SET items_status=?,items_error=NULL WHERE id=?",
               ('downloaded' if items else 'empty', meeting_id))
    db.commit()


def rebuild(db):
    """Reapply improved parsing to cached raw sources without network access."""
    for row in db.execute('SELECT id FROM meetings').fetchall():
        cache = ROOT / f"data/raw/items/{row['id']}.json"
        if cache.exists():
            import_items(db, row['id'], json.loads(cache.read_text()))


def backfill(db, workers, limit, refresh=False):
    if refresh:
        db.execute("UPDATE meetings SET items_status='pending'")
        db.commit()
    rows = db.execute("SELECT id FROM meetings WHERE items_status IN ('pending','error') ORDER BY date DESC").fetchall()
    if limit:
        rows = rows[:limit]
    def job(row):
        mid = row['id']
        return fetch(f'/events/{mid}/eventitems?AgendaNote=1&MinutesNote=1&Attachments=1',
                     ROOT / f'data/raw/items/{mid}.json', refresh)
    failures = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(job, row): row['id'] for row in rows}
        for n, f in enumerate(as_completed(futures), 1):
            mid = futures[f]
            try:
                import_items(db, mid, f.result())
            except Exception as error:
                failures += 1
                db.rollback()
                db.execute("UPDATE meetings SET items_status='error',items_error=? WHERE id=?", (str(error), mid))
                db.commit()
                print(f'Meeting {mid}: {error}', flush=True)
            if n % 50 == 0 or n == len(rows):
                print(f'Processed {n}/{len(rows)} meetings; {failures} failures', flush=True)
    if failures:
        raise SystemExit(1)


def report(db):
    for sql in [
        'SELECT COUNT(*) meetings,MIN(date) earliest,MAX(date) latest FROM meetings',
        'SELECT items_status,COUNT(*) meetings FROM meetings GROUP BY items_status',
        'SELECT category,COUNT(*) items FROM items GROUP BY category',
        'SELECT kind,COUNT(*) source_sections FROM records GROUP BY kind',
        'SELECT COUNT(*) linked_documents,SUM(candidate_written_comment) written_candidates FROM documents',
        'SELECT COUNT(*) individual_comments FROM comments',
    ]:
        for row in db.execute(sql):
            print(dict(row))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('sync')
    p.add_argument('--through', default=date.today().isoformat())
    p.add_argument('--workers', type=int, choices=range(1, 9), default=4)
    p.add_argument('--limit', type=int)
    p.add_argument('--refresh', action='store_true', help='Re-download current source data, including processed meetings')
    commands.add_parser('status')
    commands.add_parser('rebuild')
    p = commands.add_parser('search')
    p.add_argument('query', help='SQLite FTS5 query, e.g. "housing" or "bike AND safety"')
    p.add_argument('--limit', type=int, default=20)
    args = parser.parse_args()
    with connect() as db:
        if args.command == 'sync':
            date.fromisoformat(args.through)
            index(db, args.through, args.refresh)
            backfill(db, args.workers, args.limit, args.refresh)
            report(db)
        elif args.command == 'status':
            report(db)
        elif args.command == 'rebuild':
            rebuild(db)
            report(db)
        else:
            for row in db.execute('''SELECT m.date,c.speaker_as_recorded,c.kind,c.text_basis,
                snippet(comments_fts,1,'[',']',' … ',35) excerpt,c.source_url,c.source_locator
                FROM comments_fts JOIN comments c ON c.id=comments_fts.rowid
                JOIN meetings m ON m.id=c.meeting_id
                WHERE comments_fts MATCH ? AND NOT EXISTS(SELECT 1 FROM document_exclusions e WHERE e.document_id=c.document_id)
                AND NOT EXISTS(SELECT 1 FROM comment_exclusions e WHERE e.source_key=c.source_key) ORDER BY rank LIMIT ?''', (args.query,args.limit)):
                print(json.dumps(dict(row),ensure_ascii=False))
            for row in db.execute('''SELECT m.date,r.kind,r.title,
                snippet(records_fts,1,'[',']',' … ',35) excerpt,m.source_url
                FROM records_fts JOIN records r ON r.id=records_fts.rowid
                JOIN items i ON i.id=r.item_id JOIN meetings m ON m.id=i.meeting_id
                WHERE records_fts MATCH ? ORDER BY rank LIMIT ?''', (args.query, args.limit)):
                print(json.dumps(dict(row), ensure_ascii=False))
            for row in db.execute('''SELECT d.name,d.url,d.extraction_status,
                snippet(documents_fts,1,'[',']',' … ',35) excerpt
                FROM documents_fts JOIN documents d ON d.id=documents_fts.rowid
                WHERE documents_fts MATCH ? AND NOT EXISTS(SELECT 1 FROM document_exclusions e WHERE e.document_id=d.id) ORDER BY rank LIMIT ?''', (args.query, args.limit)):
                print(json.dumps(dict(row), ensure_ascii=False))
            for row in db.execute('''SELECT a.date,a.source_url,a.status,
                snippet(archive_fts,0,'[',']',' … ',35) excerpt
                FROM archive_fts JOIN archive_meetings a ON a.id=archive_fts.rowid
                WHERE archive_fts MATCH ? ORDER BY rank LIMIT ?''', (args.query, args.limit)):
                print(json.dumps(dict(row), ensure_ascii=False))
            for row in db.execute('''SELECT m.date,m.source_url,l.status,
                snippet(legacy_fts,0,'[',']',' … ',35) excerpt
                FROM legacy_fts JOIN legacy_minutes l ON l.meeting_id=legacy_fts.rowid
                JOIN meetings m ON m.id=l.meeting_id
                WHERE legacy_fts MATCH ? ORDER BY rank LIMIT ?''', (args.query, args.limit)):
                print(json.dumps(dict(row), ensure_ascii=False))


if __name__ == '__main__':
    main()

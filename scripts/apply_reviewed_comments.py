"""Apply an exact, reviewed JSON plan locally without network or AI calls.

Usage: python3 scripts/apply_reviewed_comments.py PLAN.json [--apply]
Plans contain source_key, text, and name copied verbatim from source minutes.
Dry run is the default; original audit passages are retained.
"""
import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from database import ROOT, connect
from review_minutes_batch import DECISIONS, fingerprint, normalized


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    audit = {r['source_key']: r for r in json.loads((ROOT / 'data/minutes-extraction-audit.json').read_text())}
    decisions = json.loads(DECISIONS.read_text())
    inserted = 0
    with connect() as db:
        # Validate the complete plan before making any changes.
        for row in plan:
            section = audit[row['source_key']]
            assert row['text'] in section['unresolved'], 'Source passage changed'
            assert row['name'] in row['text'], 'Name must be verbatim'
            old = decisions.get(row['source_key'], {})
            assert old.get('fingerprint') == fingerprint(section), 'Source fingerprint changed'
            saved = next(p for p in old['passages'] if p['text'] == row['text'])
            assert saved['action'] in ('needs_review', 'add_comment', 'already_extracted'), 'Conflicting saved disposition'
        if args.apply:
            backup = args.plan.parent / ('before-reviewed-comments-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '.sqlite')
            with sqlite3.connect(backup) as target:
                db.backup(target)
        for row in plan:
            key, text, name = row['source_key'], row['text'], row['name']
            section = audit[key]
            item_id = int(key.split(':')[1]) if key.startswith('group-summary:') else None
            existing = list(db.execute('SELECT speaker_as_recorded,text,source_locator FROM comments WHERE meeting_id=? AND item_id IS ?', (section['meeting_id'], item_id)))
            exact = any(normalized(r['text']) == normalized(text) for r in existing)
            same_speaker = any(r['speaker_as_recorded'] == name and json.loads(r['source_locator'] or '{}').get('source_block') == key for r in existing)
            if same_speaker and not exact:
                print('Retained for duplicate-appearance review:', key, name)
                continue
            if not args.apply:
                continue
            url = db.execute('SELECT source_url FROM meetings WHERE id=?', (section['meeting_id'],)).fetchone()[0]
            locator = json.dumps({'heading': section['heading'], 'comment_date': section['date'], 'source_block': key, 'method': 'reviewed_clear_speech'})
            digest = hashlib.sha256(text.encode()).hexdigest()[:20]
            if not exact:
                inserted += db.execute("""INSERT INTO comments(meeting_id,item_id,speaker_as_recorded,kind,text,text_basis,source_url,source_locator,review_status,source_key)
                    VALUES(?,?,?,'spoken',?,'minutes_summary',?,?,'reviewed_clear_comment',?) ON CONFLICT(source_key) DO NOTHING""", (section['meeting_id'], item_id, name, text, url, locator, key + ':' + digest)).rowcount
            saved = next(p for p in decisions[key]['passages'] if p['text'] == text)
            saved.update(action='already_extracted' if exact else 'add_comment', reason='Reviewed: clear named public testimony in source minutes', comments=[{'name': name, 'summary': text}], review_locked=True, review_method='reviewed_clear_speech')
        if args.apply:
            db.commit()
            temp = DECISIONS.with_suffix('.tmp')
            temp.write_text(json.dumps(decisions, ensure_ascii=False, indent=2) + '\n')
            temp.replace(DECISIONS)
    print(json.dumps({'mode': 'applied' if args.apply else 'dry_run', 'planned': len(plan), 'comments_inserted': inserted}))


if __name__ == '__main__':
    main()

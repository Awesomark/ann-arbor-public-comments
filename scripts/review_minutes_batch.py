"""Review flagged minutes locally; dry-run by default, no network or AI credits.

Decisions are keyed by exact passage hashes. Re-running --apply is safe.
Uncertain passages remain pending. Reports are UTF-8 CSV and JSON.
"""
import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from database import ROOT, connect
from extract_minutes import contributor_label, personal_name, ABSENT, OFFICIAL, VERB

VERSION = 1
DECISIONS = ROOT / 'data/minutes-review-decisions.json'


def normalized(text):
    return ' '.join(text.split())


def fingerprint(section):
    return hashlib.sha256(json.dumps(
        [section['heading'], section['unresolved']], ensure_ascii=False).encode()).hexdigest()


def classify(text):
    """Only resolve a whole passage when its complete disposition is clear."""
    original = text
    text = normalized(text)
    # Absence must describe the whole passage, not occur inside a real speech.
    if re.fullmatch(r'[^.!?]{1,180}\b(?:was not present|did not appear|declined to speak|did not speak)[.!]?', text, re.I):
        return 'no_comment', 'Explicit absence or declined speaking', []
    if re.fullmatch(r'(?:None|No one spoke|Not necessary|No speakers)[.!]?', text, re.I):
        return 'no_comment', 'Explicitly no speakers', []
    # Remove ONLY recognizable hearing-opening/notice sentences. A closing
    # sentence cannot clear an intervening speaker or an unrecognized passage.
    body = re.sub(r'^A public hearing was conducted[^\n]*?\.\s*', '', text, flags=re.I)
    body = re.sub(r'^Notice of public hearing was published[^.]*\.\s*', '', body, flags=re.I)
    if re.fullmatch(r'(?:Seeing|There being) no one (?:present for comment|for comment|present),? the Mayor declared the hearing closed[.!]?', body, re.I):
        return 'no_comment', 'Explicitly empty hearing', []
    if not ABSENT.search(text) and not OFFICIAL.match(text):
        name = contributor_label(text)
        blocks = re.split(r'\n\s*\n', original.strip())
        if len(blocks) > 1:
            heading = normalized(blocks[0])
            body = normalized(' '.join(blocks[1:]))
            # A capitalized heading is not part of the person's name.
            if heading.isupper() and personal_name(heading) and re.match(r'^(?:Mr\.|Ms\.|Mrs\.)\s+', body) and VERB.search(body):
                name = heading
            else:
                name = None
        role = re.match(r'^(The (?:Rabbi|Rabhi) from [A-Z][^.?!]{1,100}?)\s+spoke\b', text)
        if role:
            name = role[1]  # Preserve the source wording; do not guess a person's name.
        if name:
            return 'add_comment', 'Speaker and summary explicitly recorded', [{'name': name, 'summary': text}]
    return 'needs_review', 'Ambiguous wording; inspect the original minutes', []


def reviewed_audit(audit, decisions=None):
    """Overlay only decisions matching the current exact source contents."""
    if decisions is None:
        decisions = json.loads(DECISIONS.read_text()) if DECISIONS.exists() else {}
    result = []
    for source in audit:
        row = dict(source)
        decision = decisions.get(row['source_key'])
        if (row['status'] == 'needs_review' and decision
                and decision['fingerprint'] == fingerprint(row)):
            pending = [p['text'] for p in decision['passages'] if p['action'] == 'needs_review']
            row['unresolved'] = pending
            if not pending:
                row['status'] = 'batch_review_resolved'
        result.append(row)
    return result


def csv_safe(value):
    # Prevent a source passage from becoming a spreadsheet formula.
    value = str(value)
    return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Apply clear decisions; otherwise only write proposals')
    parser.add_argument('--output', type=Path, default=ROOT / 'outputs/minutes-review')
    parser.add_argument('--decisions-csv', type=Path, help='Reviewed copy of needs-review.csv; fill human_decision and human_notes')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    audit = json.loads((ROOT / 'data/minutes-extraction-audit.json').read_text())
    decisions = json.loads(DECISIONS.read_text()) if DECISIONS.exists() else {}
    reports, proposals = [], {}
    human = {}
    if args.decisions_csv:
        with args.decisions_csv.open(encoding='utf-8-sig', newline='') as stream:
            for row in csv.DictReader(stream):
                action = row.get('human_decision', '').strip()
                if not action:
                    continue
                if action not in ('add_comment', 'no_comment', 'needs_review') or not row.get('human_notes', '').strip():
                    raise ValueError('Human decisions require add_comment, no_comment or needs_review and human_notes')
                identity = (row['source_key'], row['passage'])
                if identity in human:
                    raise ValueError('Duplicate human decision: ' + str(identity))
                human[identity] = row
    used_human = set()
    inserted = 0
    with connect() as db:
        if args.apply:
            # A full SQLite backup also supports restoring a mistaken classification.
            import sqlite3
            backup = args.output / ('comments-before-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.sqlite')
            with sqlite3.connect(backup) as dest:
                db.backup(dest)
        for section in audit:
            if section['status'] != 'needs_review':
                continue
            key = section['source_key']
            previous = decisions.get(key)
            passages = []
            item_id = int(key.split(':')[1]) if key.startswith('group-summary:') else None
            meeting = db.execute('SELECT source_url FROM meetings WHERE id=?', (section['meeting_id'],)).fetchone()
            existing = {normalized(r['text']) for r in db.execute(
                'SELECT text FROM comments WHERE meeting_id=? AND item_id IS ?',
                (section['meeting_id'], item_id))}
            for text in section['unresolved']:
                action, reason, comments = classify(text)
                if previous and previous['fingerprint'] == fingerprint(section):
                    saved = next((p for p in previous['passages'] if p['text'] == text and p.get('human_review')), None)
                    if saved:
                        action, reason, comments = saved['action'], saved['reason'], saved['comments']
                human_review = bool(previous and previous['fingerprint'] == fingerprint(section) and any(
                    p['text'] == text and p.get('human_review') for p in previous['passages']))
                identity = (key, csv_safe(text))
                if identity in human:
                    row = human[identity]
                    used_human.add(identity)
                    action, reason = row['human_decision'].strip(), row['human_notes'].strip()
                    comments = []
                    human_review = True
                    if action == 'add_comment':
                        name, summary = row['proposed_names'].strip(), row['proposed_summaries'].strip()
                        if not name or not summary or normalized(name) not in normalized(text) or normalized(summary) not in normalized(text):
                            raise ValueError('Each added name and summary must appear in its source passage: ' + key)
                        comments = [{'name': name, 'summary': summary}]
                if comments and all(normalized(r['summary']) in existing for r in comments):
                    action, reason = 'already_extracted', 'Exact summary already exists in this source section'
                if args.apply and action == 'add_comment':
                    for comment in comments:
                        digest = hashlib.sha256(comment['summary'].encode()).hexdigest()[:20]
                        locator = {'heading': section['heading'], 'comment_date': section['date'],
                                   'source_block': key, 'method': 'deterministic_batch_review'}
                        inserted += db.execute('''INSERT INTO comments(meeting_id,item_id,speaker_as_recorded,
                            kind,text,text_basis,source_url,source_locator,review_status,source_key)
                            VALUES(?,?,?,'spoken',?,'minutes_summary',?,?,?,?)
                            ON CONFLICT(source_key) DO NOTHING''',
                            (section['meeting_id'], item_id, comment['name'], comment['summary'],
                             meeting['source_url'], json.dumps(locator), 'batch_rule_extracted',
                             f'{key}:{digest}')).rowcount
                        existing.add(normalized(comment['summary']))
                passage = {'text': text, 'action': action, 'reason': reason, 'comments': comments, 'human_review': human_review}
                passages.append(passage)
                reports.append({'date': section['date'], 'meeting_id': section['meeting_id'],
                    'source_key': key, 'heading': section['heading'], 'passage': text,
                    'action': action, 'reason': reason, 'proposed_names': '; '.join(r['name'] for r in comments),
                    'proposed_summaries': '\n\n'.join(r['summary'] for r in comments),
                    'source_url': meeting['source_url'], 'human_decision': '', 'human_notes': ''})
            proposals[key] = {'fingerprint': fingerprint(section), 'rule_version': VERSION,
                              'passages': passages}
        if used_human != set(human):
            raise ValueError('Some reviewed passages do not match current source text; no changes committed')
        if args.apply:
            db.commit()
    if args.apply:
        decisions.update(proposals)
        temp = DECISIONS.with_suffix('.tmp')
        temp.write_text(json.dumps(decisions, ensure_ascii=False, indent=2) + '\n')
        temp.replace(DECISIONS)
    (args.output / 'proposals.json').write_text(json.dumps(proposals, ensure_ascii=False, indent=2) + '\n')
    for filename, rows in [('all-passages.csv', reports), ('needs-review.csv', [r for r in reports if r['action'] == 'needs_review'])]:
        with (args.output / filename).open('w', newline='', encoding='utf-8-sig') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(reports[0]) if reports else ['date', 'passage', 'action'])
            writer.writeheader()
            writer.writerows({k: csv_safe(v) for k, v in row.items()} for row in rows)
    effective = reviewed_audit(audit, {**decisions, **proposals})
    summary = {'mode': 'applied' if args.apply else 'dry_run', 'flagged_sections': len(proposals),
        'passage_actions': dict(Counter(r['action'] for r in reports)), 'comments_inserted': inserted,
        'sections_remaining': sum(r['status'] == 'needs_review' for r in effective),
        'note': 'Automatic rule review, not manual verification. Ambiguous passages remain pending.'}
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()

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
from minutes_procedural import procedural_reason

VERSION = 2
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
    procedure = procedural_reason(text)
    if procedure:
        return 'no_comment', procedure, []
    if re.fullmatch(r'(?:No (?:overflow )?speakers|Withdrawn|This item was deleted from the agenda)[.!]?', text, re.I):
        return 'no_comment', 'Procedural entry; no speech recorded', []
    if re.match(r'^(?:Whereas[, ]|RESOLVED[, ])', text, re.I):
        return 'no_comment', 'Resolution language, not an individual public comment', []
    availability = re.fullmatch(r'(.{1,200}?) (?:(?:stated|said|indicated) (?:that )?(?:he|she|they) )?(?:was|were) (?:present|available) to answer (?:any )?questions[^.!?]*[.]?', text, re.I)
    if availability and not VERB.search(availability[1]):
        return 'no_comment', 'Available for questions only; no public testimony recorded', []
    if re.search(r'\b(?:was not able to speak|was unable to speak|was not available to speak)\b', text, re.I) and not VERB.search(text):
        return 'no_comment', 'Explicitly unable to speak; no comment recorded', []
    if re.fullmatch(r'Not present[.!]?', text, re.I):
        return 'no_comment', 'Explicit absence; signed up but did not speak', []
    # Absence must describe the whole passage, not occur inside a real speech.
    if re.fullmatch(r'[^!?]{1,180}\b(?:was not present(?: (?:for (?:public )?comment|and did not make comment))?|did not appear|declined to speak|did not speak)[.!]?', text, re.I) and not VERB.search(text):
        return 'no_comment', 'Explicit absence or declined speaking', []
    if re.fullmatch(r'(?:None|No one spoke|Not necessary|No speakers)[.!]?', text, re.I):
        return 'no_comment', 'Explicitly no speakers', []
    # Remove ONLY recognizable hearing-opening/notice sentences. A closing
    # sentence cannot clear an intervening speaker or an unrecognized passage.
    body = re.sub(r'^A public hearing was conducted[^\n]*?\.\s*', '', text, flags=re.I)
    body = re.sub(r'^Notice of public hearing was published[^.]*\.\s*', '', body, flags=re.I)
    # A complete publication notice is a reliable boundary even when the
    # ordinance title contains decimal numbers, initials or abbreviations.
    notice = re.match(r'^(?:A public hearing|Public hearings|The public hearing).*?Notice of (?:public )?hearing was published(?: on)? [A-Za-z]+ \d{1,2}, \d{4}\.\s*', text, re.I)
    if notice:
        body = text[notice.end():]
    if re.fullmatch(r'(?:Seeing|There being) no one (?:present for comment|for comment|present),? the Mayor declared the hearing closed[.!]?', body, re.I):
        return 'no_comment', 'Explicitly empty hearing', []
    if re.fullmatch(r'(?:Seeing|There being) no (?:one|persons?|speakers?)(?: (?:further|present|for comment|present for comment))*[, ]+(?:the )?Mayor(?: [A-Z][a-z]+)? declared the hearing closed[.!]?', body, re.I):
        return 'no_comment', 'Explicitly empty hearing', []
    if re.fullmatch(r'(?:The public hearing|A public hearing)[^.]*\bwas postponed[.!]?', text, re.I):
        return 'no_comment', 'Hearing postponed; no testimony recorded', []
    # Recover explicit lists without guessing names or composing new summaries.
    listed = re.search(r'(The following (?:persons|people|speakers) (?:were present to speak|spoke)(?: at the hearing)?(?: in (?:support|opposition)(?: of [^:]+)?)?:)\s*(.*)', body, re.I)
    if listed:
        lines = re.split(r'\r?\n', original)
        start = next((i for i, line in enumerate(lines) if normalized(line) == listed[1]), None)
        if start is not None:
            names = []
            for line in lines[start + 1:]:
                line = line.strip()
                if not line:
                    continue
                if re.match(r'^(?:Seeing|There being) no (?:one|further|more)', line, re.I):
                    break
                name = line.split(',', 1)[0].strip()
                if not personal_name(name) or VERB.search(line):
                    names = []
                    break
                names.append({'name': name, 'summary': listed[1] + '\n\n' + line})
            if names:
                return 'add_comment', 'Individual speakers explicitly listed under a shared source statement', names
    # Name/topic lists are valid minutes entries, as with the December 7 import.
    topic_comments = []
    for block in re.split(r'\n\s*\n', original.strip()):
        block = normalized(block)
        if not block:
            continue
        match = re.fullmatch(r'(?:\d+[.)]\s*)?(.{3,99}?)\s+[-–—]\s+(.+)', block)
        if not match or not personal_name(match[1]) or re.search(r'\s+\d+[.)]\s+', match[2]):
            topic_comments = []
            break
        topic_comments.append({'name': match[1], 'summary': match[2]})
    if topic_comments:
        return 'add_comment', 'Names and listed topics explicitly recorded in source minutes', topic_comments
    present_speaker = re.match(r'^(.{3,100}?),[^.]*?\bwas present to speak\b', text)
    if present_speaker and personal_name(present_speaker[1]):
        return 'add_comment', 'Source explicitly records speaking, not merely availability for questions', [{'name': present_speaker[1], 'summary': text}]
    if not ABSENT.search(text) and not OFFICIAL.match(text):
        name = contributor_label(text)
        if name and (re.search(r'\bstaff members:|\b(?:Each described|They each)\b', text, re.I)
                or re.search(r'[.;]\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}(?:\s+of\b|,)', text)
                or not re.search(r'[.!?;:)”"\']$', text)):
            name = None
        if name:
            # Do not attach a later speaker's action to an earlier bare name.
            for line in original.splitlines()[1:]:
                other = contributor_label(line.strip())
                if other and other != name:
                    name = None
                    break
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


def contextual_list(text, full_source):
    """Split withheld name-list fragments using their original source lines."""
    lines = full_source.splitlines()
    target = normalized(text)
    for start in range(len(lines)):
        if not lines[start].strip():
            continue
        fragment = ''
        for end in range(start, min(len(lines), start + 35)):
            fragment = normalized(fragment + ' ' + lines[end])
            if not target.startswith(fragment):
                break
            if fragment != target:
                continue
            intro = next((normalized(line) for line in reversed(lines[:start])
                if re.match(r'^The following (?:persons|people|speakers)\b', line.strip(), re.I)), '')
            if not intro or not re.search(r'\b(?:speak|spoke)\b', intro):
                continue
            comments = []
            for line in lines[start:end + 1]:
                line = line.strip()
                if not line:
                    continue
                name = line.split(',', 1)[0].strip()
                anonymous = re.fullmatch(r'An? (?:unidentified )?(?:(?:real estate|property) (?:professional|manager)|property manager(?: .+)?)', name, re.I)
                spoken_name = contributor_label(line)
                if spoken_name:
                    comments.append({'name': spoken_name, 'summary': line, 'context_recovered': True})
                    continue
                if not (personal_name(name) or anonymous):
                    comments = []
                    break
                comments.append({'name': name, 'summary': intro + '\n\n' + line, 'context_recovered': True})
            if comments:
                return comments
    return []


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
    parser.add_argument('--sheet-snapshot', type=Path, help='Saved connected-sheet snapshot; preserve user dispositions by source key and passage')
    parser.add_argument('--sheet-csv', type=Path, help='CSV export of a review Google Sheet using Public Comment / Not a Comment labels')
    args = parser.parse_args()
    if args.sheet_snapshot and args.sheet_csv:
        parser.error('Use either --sheet-snapshot or --sheet-csv, not both')
    args.output.mkdir(parents=True, exist_ok=True)
    audit = json.loads((ROOT / 'data/minutes-extraction-audit.json').read_text())
    decisions = json.loads(DECISIONS.read_text()) if DECISIONS.exists() else {}
    reports, proposals = [], {}
    human = {}
    sheet = {}
    if args.sheet_snapshot or args.sheet_csv:
        if args.sheet_snapshot:
            sheet_rows = json.loads(args.sheet_snapshot.read_text())['rows']
        else:
            with args.sheet_csv.open(encoding='utf-8-sig', newline='') as stream:
                sheet_rows = list(csv.reader(stream))
        headers = sheet_rows[0]
        for number, values in enumerate(sheet_rows[1:], 2):
            row = dict(zip(headers, values))
            if str(row.get('human_decision', '')).strip():
                row['sheet_row'] = number
                sheet[(row['source_key'], normalized(row['passage']))] = row
    sheet_used = set()
    conflicts = []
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
            full_source = db.execute('SELECT minutes_note FROM items WHERE id=?', (item_id,)).fetchone() if item_id else None
            existing = {normalized(r['text']) for r in db.execute(
                'SELECT text FROM comments WHERE meeting_id=? AND item_id IS ?',
                (section['meeting_id'], item_id))}
            same_block_names = {r['speaker_as_recorded'].casefold() for r in db.execute(
                'SELECT speaker_as_recorded,source_locator FROM comments WHERE meeting_id=? AND item_id IS ?',
                (section['meeting_id'], item_id)) if r['speaker_as_recorded'] and json.loads(r['source_locator'] or '{}').get('source_block') == key}
            for text in section['unresolved']:
                review_locked = False
                action, reason, comments = classify(text)
                if full_source and action != 'no_comment':
                    recovered = contextual_list(text, full_source['minutes_note'] or '')
                    if recovered:
                        action, reason, comments = 'add_comment', 'Names split from explicit speaker list using original source lines', recovered
                if previous and previous['fingerprint'] == fingerprint(section):
                    saved = next((p for p in previous['passages'] if p['text'] == text and (p.get('human_review') or p.get('review_locked'))), None)
                    if saved:
                        action, reason, comments = saved['action'], saved['reason'], saved['comments']
                        review_locked = saved.get('review_locked', False)
                human_review = bool(previous and previous['fingerprint'] == fingerprint(section) and any(
                    p['text'] == text and p.get('human_review') for p in previous['passages']))
                sheet_key = (key, normalized(text))
                if sheet_key in sheet:
                    row = sheet[sheet_key]
                    sheet_used.add(sheet_key)
                    label = str(row['human_decision']).strip().lower()
                    note = str(row.get('human_notes', '')).strip()
                    if label in ('not a comment', 'not a public comment'):
                        action, reason, comments = 'no_comment', 'User sheet review: ' + (note or row['human_decision']), []
                        human_review = True
                    elif label in ('public comment', 'public hearing comment'):
                        human_review = True
                        if action == 'no_comment':
                            conflicts.append({'source_key': key, 'sheet_row': row['sheet_row'], 'passage': text,
                                              'user_decision': row['human_decision'], 'reason': reason})
                            action, reason, comments = 'needs_review', 'Sheet marks a comment but source explicitly says no speech; decision retained for clarification', []
                        elif action == 'add_comment':
                            reason = 'User sheet review confirms comment; ' + reason
                            human_review = True
                        else:
                            reason = 'User sheet marks a comment; speaker segmentation still requires review'
                    else:
                        raise ValueError('Unrecognized sheet decision: ' + label)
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
                elif comments and 'listed topics' in reason and all(r['name'].casefold() in same_block_names for r in comments):
                    action, reason = 'already_extracted', 'Listed topic already represented by a summary for this speaker in the same source section'
                elif comments and any(r['name'].casefold() in same_block_names for r in comments):
                    action, reason = 'needs_review', 'Additional passage for an existing speaker in the same section; check before adding another appearance'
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
                passage = {'text': text, 'action': action, 'reason': reason, 'comments': comments, 'human_review': human_review, 'review_locked': review_locked}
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
        if set(sheet) - sheet_used:
            raise ValueError('Some sheet decisions do not match the current source audit; no changes committed')
        if args.apply:
            db.commit()
    if args.apply:
        decisions.update(proposals)
        temp = DECISIONS.with_suffix('.tmp')
        temp.write_text(json.dumps(decisions, ensure_ascii=False, indent=2) + '\n')
        temp.replace(DECISIONS)
    (args.output / 'proposals.json').write_text(json.dumps(proposals, ensure_ascii=False, indent=2) + '\n')
    (args.output / 'sheet-conflicts.json').write_text(json.dumps(conflicts, ensure_ascii=False, indent=2) + '\n')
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
    summary.update(sheet_decisions_matched=len(sheet_used), sheet_decisions_unmatched=len(set(sheet) - sheet_used), sheet_conflicts=len(conflicts))
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()

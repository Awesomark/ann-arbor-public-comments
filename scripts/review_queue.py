"""Write unresolved source passages and document inventory for human review."""
import json
import argparse
from database import ROOT,connect
from source_policy import apply_document_exclusions


def read(name):
    path=ROOT/'data'/name
    return json.loads(path.read_text()) if path.exists() else []


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--public-only',action='store_true')
    args=parser.parse_args()
    queue=[]
    from review_minutes_batch import reviewed_audit
    for item in reviewed_audit(read('minutes-extraction-audit.json')):
        if item['status']=='needs_review':
            queue.append(dict(kind='minutes_section',**item))
    if args.public_only:
        with (ROOT/'data/legistar-review-queue.jsonl').open('w') as out:
            for item in queue:
                out.write(json.dumps(item,ensure_ascii=False)+'\n')
        print(f'Public comment review queue: {len(queue):,} minutes sections.')
        return
    reports=read('comment-extraction-audit.json')+read('email-extraction-audit.json')
    parsed={r['document_id'] for r in read('comment-extraction-audit.json') if r['status']=='extracted'}
    for report in reports:
        if report['status'].startswith('ambiguous'):
            queue.append(dict(kind='comment_assignment',**report))
    with connect() as db:
        apply_document_exclusions(db)
        parsed.update(r['document_id'] for r in db.execute("SELECT DISTINCT document_id FROM included_comments WHERE kind='written' AND review_status='verified_public_submission'"))
        for row in db.execute('''SELECT c.id,c.source_key,c.document_id,c.speaker_as_recorded,e.reason FROM comments c
            JOIN comment_exclusions e ON e.source_key=c.source_key WHERE e.rule='unclassified_correspondence' '''):
            queue.append(dict(kind='correspondence_classification',**dict(row)))
        excluded={r['document_id'] for r in db.execute('SELECT document_id FROM document_exclusions')}
        queue=[r for r in queue if r.get('document_id') not in excluded]
        for d in db.execute('SELECT * FROM documents WHERE candidate_written_comment=1 AND NOT EXISTS(SELECT 1 FROM document_exclusions e WHERE e.document_id=documents.id) ORDER BY id'):
            if d['id'] not in parsed:
                queue.append(dict(kind='written_document',document_id=d['id'],name=d['name'],source_url=d['url'],
                    status=d['extraction_status'],local_path=d['local_path'],
                    reason='Needs OCR/text extraction' if d['extraction_status'] in ('pending','error','needs_ocr_or_page_review','ocr_error','ocr_partial_needs_review') else 'Needs classification or a parser for this document layout'))
    with (ROOT/'data/legistar-review-queue.jsonl').open('w') as out:
        for item in queue:
            out.write(json.dumps(item,ensure_ascii=False)+'\n')
    print(f'Review queue: {len(queue):,} source sections/documents. This is not a count of missing comments.')


if __name__=='__main__':
    main()

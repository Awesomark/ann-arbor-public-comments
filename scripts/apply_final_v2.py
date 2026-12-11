"""Apply the user's final V2 decisions and retain the Carrot Way aggregate.

Run locally: python3 scripts/apply_final_v2.py
No network access or AI calls. Input snapshot and source records remain intact.
"""
import hashlib
import json
from database import ROOT, connect
from review_minutes_batch import DECISIONS, normalized


def main():
    snapshot=ROOT/'outputs/v2-complete-review/final-user-decisions.json'
    rows=json.loads(snapshot.read_text())['rows']
    decisions=json.loads(DECISIONS.read_text())
    added=0
    with connect() as db:
        for row in rows[1:]:
            date,meeting_id,key,heading,text,decision,note,url,*_=row+['']*max(0,8-len(row))
            meeting_id=int(meeting_id)
            passage=next(p for p in decisions[key]['passages'] if normalized(p['text'])==normalized(text))
            if key=='legacy-summary:2181:46':
                metadata=json.loads(db.execute('SELECT raw_json FROM meetings WHERE id=2181').fetchone()[0] or '{}')
                metadata['reported_unindexed_hearing_comments']={'count':56,'support':41,'opposition':15,'source_key':key,'hearing':'Carrot Way Developments zoning, Ordinance 24-02','names_recorded':False}
                metadata['comment_coverage_note']='Minutes report 56 additional Carrot Way hearing speakers (41 in support, 15 opposed). Names and individual summaries are not recorded; these are included in meeting totals but are not individual searchable rows.'
                db.execute('UPDATE meetings SET raw_json=? WHERE id=2181',(json.dumps(metadata),))
                passage.update(action='aggregate_reported',reason=metadata['comment_coverage_note'],comments=[],human_review=True,review_locked=True)
                continue
            label=decision.strip().casefold()
            if label=='not in minutes':
                passage.update(action='no_comment',reason='User checked final minutes: not recorded as a speaker; exclude the unsupported sign-up entry',comments=[],human_review=True,review_locked=True,human_notes=note)
                continue
            if label not in ('comment','in minutes'):raise ValueError('Unrecognized final decision: '+decision)
            name=text.split(',',1)[0].strip()
            if note:
                summary=note;basis='minutes_summary'
            else:
                summary='User-confirmed participation; source lists topic only: '+heading.split(' - ',1)[-1]
                basis='minutes_summary'
            digest=hashlib.sha256((name+'\n'+summary).encode()).hexdigest()[:20]
            locator=json.dumps({'heading':heading,'comment_date':date,'source_block':key,'method':'user_final_minutes_review','summary_basis':'user_supplied_minutes_summary' if note else 'user_confirmed_participation_source_topic_only'})
            added+=db.execute("""INSERT INTO comments(meeting_id,item_id,speaker_as_recorded,kind,text,text_basis,source_url,source_locator,review_status,source_key) VALUES(?,?,?,'spoken',?,?,?,?,?,?) ON CONFLICT(source_key) DO NOTHING""",(meeting_id,int(key.split(':')[1]),name,summary,basis,url,locator,'user_reviewed_summary' if note else 'user_reviewed_topic_only',key+':user-reviewed:'+digest)).rowcount
            passage.update(action='add_comment',reason='User verified participation in source minutes; '+('summary supplied by user' if note else 'listed topic retained without inventing a summary'),comments=[{'name':name,'summary':summary}],human_review=True,review_locked=True,human_notes=note)
        db.commit()
    DECISIONS.write_text(json.dumps(decisions,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'comments_added':added,'noncomments_resolved':7,'aggregate_hearing_speakers_recorded':56}))


if __name__=='__main__':main()

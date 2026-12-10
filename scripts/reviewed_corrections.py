"""Apply reviewed publication edits without altering downloaded source records."""
import json
from database import ROOT


def apply(rows, policy=None):
    if policy is None:
        path=ROOT/'data/reviewed-corrections.json'
        policy=json.loads(path.read_text()) if path.exists() else {}
    output=[]
    for original in rows:
        row=dict(original)
        key=row.pop('_review_key',None)
        exclusion=policy.get('excluded',{}).get(key)
        patch=policy.get('patches',{}).get(key)
        for rule in (exclusion,patch):
            if rule and row['summary']!=rule['original_summary']:
                raise ValueError(f'Reviewed source changed: {key}; recheck before publishing')
        if exclusion:
            continue
        if patch:
            row.update({k:v for k,v in patch.items() if k in ('name','date','summary','type','context')})
            row['extraction_status']='historical_ocr_reviewed_corrected' if row.get('extraction_status','').startswith('historical_ocr') else 'reviewed_corrected'
        output.append(row)
    return output

"""Build persistent, source-keyed publication corrections from the reviewed rows."""
import json,re,hashlib,unicodedata,gzip
from database import ROOT,connect
from extract_minutes import PAGE,BOILERPLATE,VERB,is_heading
from import_hathitrust import plausible_name

def norm(s):return ' '.join(unicodedata.normalize('NFKC',s).replace('’',"'").split())
def clean_lines(text):
    out=[]
    for line in text.splitlines():
        line=line.strip()
        if not line or PAGE.fullmatch(line) or re.fullmatch(r'(?:(?:\d+\s+)?Council\s*[-–]?\s*[A-Za-z]+\s+\d+,\s+\d{4}(?:\s+\d+)?|\d+|## p\..*)',line,re.I):continue
        out.append(line)
    return out

BAD_NAMES={'Ashley Mews','Environmental Fund'}
def start_name(line):
    if BOILERPLATE.match(line):return None
    speech=VERB.search(line)
    prefix=line[:speech.start()] if speech else line
    value=re.split(r',|\s+(?:of|representing)\s+',prefix,maxsplit=1)[0].strip()
    if norm(value) in BAD_NAMES or not value[:1].isupper():return None
    initial_name=re.fullmatch(r'(?:[A-Z]\.){2,}\s+[A-Z][a-z]+',value)
    return value if (plausible_name(value) or initial_name) and (speech or ',' in line or re.search(r'\s+(?:of|representing)\s+',line)) else None

def paragraph(text,name,fragment):
    lines=clean_lines(text)
    source_name=name.split(' and ',1)[0]
    flat=norm(' '.join(lines));needle=norm(fragment)
    position=flat.find(needle)
    if position<0:position=flat.find(needle[:60])
    candidates=[];offset=0
    for i,line in enumerate(lines):
        # Title-case prose starts, excluding the all-capital topic heading.
        if norm(line).startswith(norm(source_name)) and not is_heading(line):candidates.append((i,offset))
        offset+=len(norm(line))+1
    if not candidates:raise ValueError('No source start for '+name)
    eligible=[c for c in candidates if c[1]<=position+2] if position>=0 else candidates
    start=(eligible[-1] if eligible else min(candidates,key=lambda c:abs(c[1]-position)))[0]
    buf=[]
    for i in range(start,len(lines)):
        line=lines[i]
        if i>start and (is_heading(line) or (start_name(line) and not any(norm(line).startswith(norm(n)) for n in name.split(' and ')[1:])) or re.match(r'^(?:There being|The following|A (?:communication|letter)|Notice of|Councilmember\s+[A-Z]|City Attorney|INTRODUCTIONS|APPROVAL OF|RESOLVED|Whereas)',line)):break
        buf.append(line)
    value=norm(' '.join(buf))
    if not value.startswith(norm(source_name)):raise ValueError('Source mismatch')
    return value

def main():
    before=json.loads(gzip.decompress((ROOT/'site/records.json.gz').read_bytes()))
    findings=json.loads((ROOT/'data/marked-review-findings.json').read_text())
    BAD_NAMES.update(norm(f['name']) for f in findings if f['outcome']=='Correct speaker / merge fragment' or f['outcome'].startswith('Remove '))
    byid={str(r['id']):r for r in before['rows']};patches={};excluded={};failures=[]
    with connect() as db:
        def key(r):
            if str(r['id']).startswith('hathi:'):return str(r['id'])
            return db.execute('SELECT source_key FROM comments WHERE id=?',(r['id'],)).fetchone()[0]
        def exclude(r,reason):excluded[key(r)]={'original_summary':r['summary'],'reason':reason}
        for f in findings:
            r=byid[f['id']];outcome=f['outcome']
            if outcome.startswith('Remove '):exclude(r,f['finding']);continue
            if outcome=='Normalize name only':
                patches[key(r)]={'original_summary':r['summary'],'name':f['suggested_speaker'],'reason':f['finding']};continue
            if outcome=='Correct speaker / merge fragment':
                if r['extraction_status']=='historical_ocr_unreviewed':
                    c=db.execute('SELECT * FROM historical_comments WHERE id=?',(r['id'],)).fetchone()
                    path=next((ROOT/'data/raw/hathitrust').glob('mdp-'+c['volume']+'-*'));text=path.read_text()
                else:
                    c=db.execute('SELECT * FROM comments WHERE id=?',(r['id'],)).fetchone()
                    text=db.execute('SELECT minutes_note FROM items WHERE id=?',(c['item_id'],)).fetchone()[0] if c['item_id'] else db.execute('SELECT text FROM legacy_minutes WHERE meeting_id=?',(c['meeting_id'],)).fetchone()[0]
                try:full=paragraph(text,f['suggested_speaker'],r['summary'])
                except ValueError as e:failures.append((f['sheetRow'],str(e)));continue
                patches[key(r)]={'original_summary':r['summary'],'name':f['suggested_speaker'],'summary':full,'reason':f['finding']}
                # Remove the truncated parent and other split-off fragments that
                # are already contained in this restored source paragraph.
                for other in before['rows']:
                    if other['id']!=r['id'] and other['meeting_id']==r['meeting_id'] and other['context']==r['context'] and norm(other['summary']) in full:
                        exclude(other,'Merged into the restored '+f['suggested_speaker']+' source paragraph.')
        if failures:print('FAILED',failures);raise SystemExit(1)
        # Both source titles/openings identify January 8, 2007. An erroneous
        # internal page header had supplied December 6, 2006.
        for r in before['rows']:
            if r['meeting_id'] in (2000,2033):
                patches.setdefault(key(r),{'original_summary':r['summary'],'reason':'Meeting title and opening paragraph give January 8, 2007.'})['date']='2007-01-08'
        # Exact duplicates across the source-record pairs established in review.
        pairs=[{2402,2385},{2398,2381},{2404,2387},{2000,2033}]
        for pair in pairs:
            seen={}
            for r in sorted((r for r in before['rows'] if r['meeting_id'] in pair),key=lambda r:(r['meeting_id'],str(r['id']))):
                k=key(r)
                if k in excluded:continue
                v={**r,**{a:b for a,b in patches.get(k,{}).items() if a in ('name','date','summary')}}
                signature=(v['date'],v['name'],v['type'],norm(v['summary']),v['context'])
                if signature in seen:exclude(r,'Exact duplicate testimony in duplicate Legistar source records; retained '+str(seen[signature])+'.')
                else:seen[signature]=r['id']
    data={'patches':patches,'excluded':excluded}
    (ROOT/'data/reviewed-corrections.json').write_text(json.dumps(data,indent=2))
    print('Prepared',len(patches),'source-keyed corrections and',len(excluded),'exclusions.')
if __name__=='__main__':main()

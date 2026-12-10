"""Import supplied HathiTrust OCR minutes; standard library, no network or AI calls.
Run: python3 scripts/import_hathitrust.py /path/to/mdp-*.txt
Re-running replaces each volume's imported rows, without duplicating them.
"""
import argparse
import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from database import ROOT, connect
from extract_minutes import START, STOP, VERB, OFFICIAL, ABSENT, BOILERPLATE, personal_name, is_heading

DATE=re.compile(r'\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),?\s+(\d{4})\b',re.I)
SESSION=re.compile(r'^(REGULAR|SPECIAL|WORKING|WORK|PUBLIC HEARING) SESSION\b',re.I)
PAGE=re.compile(r'^## p\.\s*(.*?)\s*\(#(\d+)\) #+')
END=re.compile(r'^(?:'+STOP.pattern[1:]+r'|COMMUNICATIONS|REPORTS|RESOLUTIONS|ORDINANCES|APPROVAL|MINUTES|PETITIONS|ANNOUNCEMENTS)\b',re.I)


def plausible_name(value):
    if re.search(r'\band$',value,re.I):return False
    if not value or value.isupper() or not value[0].isupper() or not personal_name(value) or len(value.split())>5:return False
    if re.search(r"\b(?:Mayor|Roll|Call|Big|Boy|CIB-CIP|Trail|AFSCME|Local|Amend|Chapter|Industries|Administration|Bicentennial|Bituminous|Surfacing|Newspapers|Lot|Split|Building|Products|Rezoning|Campus|Inn|Citizens|Clerk|Report|Councilman|Councilmen|Councilwoman|Damage|Deposits|Escrow|Districts|Due|Proof|Brothers|Theaters|Estimated|Cost|Life|Expansion|February|August|Federal|Fix|Enterprises|Golf|Course|High|Point|Parkway|Income|Tax|Inspection|Licensing|Least|Total|Architects|Meter|Size|Creek|Cities|Health|Fair|Motor|Vehicle|Emissions|Laboratory|Funeral|Chapel|Municipal|Airport|North|South|Outlet|Sewer|Plaza|Boulevard|Rentals|Policies|Systems|Sidewalk|Guild|Proclaiming|Proposed|Purchase|Use|Public|Acts|Works|Redemption|Fund|Reserve|Account|Sanitary|Seconds|Senate|Sewage|Treatment|Capacity|Lakes|Soil|Erosion|Special|Exception|Approval|Storm|Superintendent|Tee|Ski|United|States|Gardens|Distribution|Water|Main|Line|East|Amended|Capital|Improvements|Budget|Household|Members|Circuits|Section|Minutes|Dwellings|Sessions|Title|Westminster|Crestland|Village|WHEREAS|RESOLVED|HOLDING|NOTICE|CHARGE|Administrator|Reserved|Monthly|Zoning|Bonds|Revenue|Series|Loan|Bank|Trust|Company|Cooperative|Pond|Clinic|Farm|Connection|Costs|Continuing|Growth|Cooling|Contractors|County|Board|Records|Development|District|Regulations|Insurance|Program|Domestic|Violence|Dwelling|Liberty|Subdivision|Eastern|Time|Economic|Corporation|Articles|Drive|Historical|Foundation|Industrial|Highway|Information|Assistant|University|Michigan|Consulting|Reports|Lane|Station|Assessment|Circle|Township|Plat|Agreement|Preliminary|Final|Phase|Prohibited|Uses|Dr|Associates|Streets|Tentative|Co-op|Women|Lieutenants|Captains|Bargaining|Coordinator|America|Rights|Party|Clubs|Valley|Stores|Service|Month|Education|Property|Division|Dogs|Laboratories|Ordinance|Chair|Research|Referral|Unlimited|City|Engineer|Attorney|Trailblazers|Union|Coalition|Society|Commission|Committee|Acquisition|Ridge|Europe|Ward|Plant|Schools|Arbor|Project|Association|Council|Department|Director|Manager|Assessor|Authority|Court|Center|House|Services|Network|Church|Road|Rd|Street|St|Avenue|Park|Path|Extension|Plan|Policy|Force|Needs|Preservation|Group|Club|Week|Adolescents|Railroad|Passengers|Rescue|He|She|Mr|Ms)\b",value,re.I):return False
    return not any('.' in w and not re.fullmatch(r'[A-Z]\.',w) and w not in ('Dr.','Jr.','Sr.') for w in value.split())


def day(text):
    m=DATE.search(text)
    return datetime.strptime(' '.join(m.groups()),'%B %d %Y').date().isoformat() if m else None


def lines_with_pages(text):
    page=1
    for line in text.splitlines():
        m=PAGE.match(line)
        if m: page=int(m[2]);continue
        line=line.strip()
        if not line or line=='-' or line.isdigit() or re.fullmatch(r'(?:\d+\s+)?Council(?:\s+\d+)?',line,re.I) or re.match(r'^(?:\d+\s+)?Council\s*[-–]?\s*(?:January|February|March|April|May|June|July|August|September|October|November|December)\b',line,re.I):continue
        yield line,page


def parse(text,volume):
    lines=list(lines_with_pages(text));meetings=[];review=[];current=None
    page_dates={}
    for block in re.split(r'(?=^## p\.)',text,flags=re.M):
        pm=PAGE.search(block)
        if not pm:
            pm=re.search(r'^## p\. (.*?) \(#(\d+)\) #+',block,re.M)
        if pm:
            header_date=day(' '.join(block.splitlines()[1:8]))
            if header_date:page_dates[int(pm[2])]=header_date
    for n,(line,page) in enumerate(lines):
        sm=SESSION.match(line)
        following=' '.join(t for t,_ in lines[n:n+8])
        # A session title inside budget deliberations is not a new meeting.
        opening=bool(sm and (re.search(r'called to order|reconvened|ADMINISTRATION OF OATH',following,re.I) or (day(line) and re.search(r'AGENDA.*COUNCIL',following,re.I))))
        if opening:
            heading_date=day(' '.join(t for t,_ in lines[n:n+3]))
            # Compare the session title with the scan-page date header.
            date=heading_date or page_dates.get(page)
            if heading_date and page_dates.get(page) and heading_date!=page_dates[page]:
                review.append(dict(volume=volume,page=page,text=line,reason='Conflicting session and page dates',date=heading_date,page_date=page_dates[page]))
                date=None
            if current and (current['date'],current['session'],current['page'])==(date,sm[1].upper(),page):
                current['lines'].append((line,page))
                continue
            current={'date':date,'session':sm[1].upper(),'page':page,'lines':[],'comments':[]}
            meetings.append(current)
        if current:current['lines'].append((line,page))
    for meeting in meetings:
        if not meeting['date'] or meeting['session'] in ('WORK','WORKING'):
            continue
        if any(re.match(r'^AGENDA.*COUNCIL',t,re.I) for t,_ in meeting['lines'][:8]):
            order=next((i for i,(t,_) in enumerate(meeting['lines']) if re.search(r'called to order',t,re.I)),None)
            if order is None:
                review.append(dict(volume=volume,date=meeting['date'],page=meeting['page'],text='Agenda without located minutes opening',reason='Minutes opening not found'))
                continue
            meeting['lines']=meeting['lines'][order:]
        section=None;topic='';buffer=[];start_page=meeting['page'];speaker_hint=None;written=False
        def flush():
            nonlocal buffer,speaker_hint
            if not buffer:return
            summary=' '.join(buffer);buffer=[]
            speech=VERB.search(summary)
            prefix=summary[:speech.start()].strip() if speech else ''
            name=prefix.split(',',1)[0].split(' - ',1)[0].strip()
            name=re.split(r'\s+(?:of|representing)\s+|\s+\d',name,maxsplit=1)[0].strip()
            if speaker_hint and summary.lower().startswith(speaker_hint.lower()): name=speaker_hint
            speaker_hint=None
            if not speech or OFFICIAL.match(summary) or ABSENT.search(summary) or BOILERPLATE.match(summary):
                if len(summary)>60 and not BOILERPLATE.match(summary):review.append(dict(volume=volume,date=meeting['date'],page=start_page,text=summary,reason='Unresolved speaker'))
                return
            if not plausible_name(name) or len(summary)>5000 or re.search(r'\(\d+\)\s+[A-Z]',summary) or len(re.findall(r'\bspoke of the\b',summary,re.I))>1:
                review.append(dict(volume=volume,date=meeting['date'],page=start_page,text=summary,reason='Unresolved speaker or long passage'));return
            meeting['comments'].append(dict(name=name,summary=summary,page=start_page,type='Public hearing comment' if section=='hearing' else 'Public comment',context=topic))
        for index,(line,page) in enumerate(meeting['lines']):
            if re.match(r'^(?:AUDIENCE PARTICIPATION|PUBLIC COMMENT(?:ARY)?|(?:REPORT OF )?PUBLIC HEARINGS?)(?:\s|[-–]|$)',line):
                nearby=[t for t,_ in meeting['lines'][index+1:index+7]]
                if line.startswith('PUBLIC HEARING') and any(re.match(r'^(?:Recess|Table|Delete|Add|Revised Title):',t,re.I) for t in nearby):continue
                written=False
                flush();section='hearing' if re.match(r'^(?:REPORT OF )?PUBLIC HEARING',line) else 'comment';topic=line;continue
            if re.match(r'^(?:INDEX|RESOLUTIONS?|COMMUNICATIONS|REPORTS|APPROVAL OF|INTRODUCTION OF ORDINANCES|ORDINANCES? FIRST|ORDINANCES? SECOND)\b',line,re.I):
                flush();section=None;continue
            if section and END.match(line) and is_heading(line):flush();section=None;continue
            if not section or DATE.fullmatch(line):continue
            if re.fullmatch(r'\(\d+\)',line):flush();continue
            if is_heading(line):
                written=False
                flush();topic=line
                hint=re.split(r'\s+[-–]\s+',line)[0].strip()
                speaker_hint=hint.title() if personal_name(hint) else None
                continue
            if re.match(r'^(?:A public hearing|Notice of|The following|There being|Seeing no|None\b|No one\b)',line,re.I):flush();continue
            if re.match(r'^(?:A (?:communication|letter|petition) was received|Written (?:comments|communications))\b',line,re.I):
                flush();written=True;continue
            if re.match(r'^(?:City (?:Attorney|Engineer|Administrator|Clerk|Manager)|Administrator Sprenkel|Councilman|Councilmen|Councilwoman|Enter Council|The Clerk)\b',line,re.I):
                flush();written=True;continue
            # A new speaker begins a new summary; wrapped sentences stay together.
            line=re.sub(r'^\(?\d+\)?[.)]?\s+','',line)
            line=re.sub(r'^(?:Mr|Mrs|Ms)\.\s+(?=[A-Z][\w’\'-]+\s+[A-Z])','',line)
            speech=VERB.search(line)
            prefix=line[:speech.start()].split(',',1)[0].split(' - ',1)[0].strip() if speech else ''
            prefix=re.split(r'\s+(?:of|representing)\s+|\s+\d',prefix,maxsplit=1)[0].strip()
            comma_name=line.split(',',1)[0].strip()
            of_name=re.split(r'\s+(?:of|representing)\s+',line,maxsplit=1)[0].strip()
            starts_speaker=not BOILERPLATE.match(line) and ((speech and plausible_name(prefix)) or (',' in line and plausible_name(comma_name)) or (of_name!=line and plausible_name(of_name)))
            if written:
                if not starts_speaker:continue
                written=False
            if buffer and starts_speaker:flush()
            if not buffer:start_page=page
            buffer.append(line)
        flush()
    return meetings,review


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('files',nargs='+',type=Path);args=parser.parse_args()
    volumes={re.search(r'mdp[-.](\d+)',p.name)[1] for p in args.files}
    audit_path=ROOT/'data/hathitrust-import-audit.json'
    review_path=ROOT/'data/hathitrust-review.json'
    audit=[a for a in json.loads(audit_path.read_text()) if a['volume'] not in volumes] if audit_path.exists() else []
    review=[a for a in json.loads(review_path.read_text()) if a['volume'] not in volumes] if review_path.exists() else []
    with connect() as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS historical_meetings (
          id TEXT PRIMARY KEY,date TEXT NOT NULL,session TEXT NOT NULL,source_url TEXT NOT NULL,volume TEXT NOT NULL,page INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS historical_comments (
          id TEXT PRIMARY KEY,meeting_id TEXT NOT NULL,name TEXT NOT NULL,type TEXT NOT NULL,summary TEXT NOT NULL,context TEXT,source_url TEXT NOT NULL,page INTEGER NOT NULL,volume TEXT NOT NULL);''')
        for path in args.files:
            volume=re.search(r'mdp[-.](\d+)',path.name)[1];text=path.read_text()
            cache=ROOT/'data/raw/hathitrust'/path.name;cache.parent.mkdir(parents=True,exist_ok=True)
            if path.resolve()!=cache.resolve():shutil.copyfile(path,cache)
            meetings,pending=parse(text,volume);review.extend(pending)
            db.execute("DELETE FROM historical_comments WHERE volume=? AND id NOT LIKE '%:reviewed:%'",(volume,));db.execute('DELETE FROM historical_meetings WHERE volume=?',(volume,))
            count=0
            for m in meetings:
                if not m['date'] or m['session'] in ('WORK','WORKING'):continue
                mid=f'hathi:{volume}:{m["page"]}';url=f'https://hdl.handle.net/2027/mdp.{volume}?urlappend=%3Bseq={m["page"]}'
                db.execute('INSERT INTO historical_meetings VALUES(?,?,?,?,?,?)',(mid,m['date'],m['session'],url,volume,m['page']))
                for i,c in enumerate(m['comments']):
                    if db.execute("SELECT 1 FROM historical_comments WHERE meeting_id=? AND name=? AND id LIKE '%:reviewed:%'",(mid,c['name'])).fetchone():continue
                    cid=mid+':'+str(i);source=f'https://hdl.handle.net/2027/mdp.{volume}?urlappend=%3Bseq={c["page"]}'
                    db.execute('INSERT INTO historical_comments VALUES(?,?,?,?,?,?,?,?,?)',(cid,mid,c['name'],c['type'],c['summary'],c['context'],source,c['page'],volume));count+=1
            audit.append(dict(file=path.name,volume=volume,meetings=len(meetings),comments=count,review=len(pending),status='index_or_no_session_headings' if not meetings else 'imported_unreviewed'))
        db.commit()
    (ROOT/'data/hathitrust-import-audit.json').write_text(json.dumps(audit,indent=2))
    (ROOT/'data/hathitrust-review.json').write_text(json.dumps(review,indent=2))
    print(json.dumps(audit,indent=2));print('Imported',sum(a['comments'] for a in audit),'summaries; review',len(review),'passages.')

if __name__=='__main__':main()

"""Extract individual summaries from grouped and legacy Legistar minutes.

Conservative, deterministic rules: source summaries are preserved, not generated.
Ambiguous passages go to a review queue instead of becoming invented comments.
"""
import hashlib
import json
import re
from datetime import datetime
from database import ROOT, connect

START = re.compile(r'^(PUBLIC COMMENT(?:ARY)?|AUDIENCE PARTICIPATION|PUBLIC HEARINGS)\b', re.I)
STOP = re.compile(r'^(?:PUBLIC HEARINGS|INTRODUCTIONS|COMMUNICATIONS FROM|APPROVAL OF|CONSENT AGENDA|REPORTS OF|ADJOURN|MEETING RECESSED|RESCESS|RECESS|CLOSED SESSION|APPOINTMENTS|COUNCIL BUSINESS|MOTIONS AND RESOLUTIONS|UNFINISHED BUSINESS|NEW BUSINESS|ROLL CALL|PRESENTATIONS|CLERK.S REPORT)',re.I)
PAGE = re.compile(r'^\s*(?:\d+\s+)?Council\s*-\s+[A-Za-z]+\s+\d+,\s+\d{4}(?:\s+\d+)?\s*$')
VERB = re.compile(r'\b(?:spoke|addressed|expressed|urged|thanked|stated|asked|requested|demanded|discussed|commented|said|supported|opposed|objected|responded|questioned|informed|reported|presented|appeared|talked|praised|testified|provided|read|voiced|concurred|shared|introduced|applauded|encouraged|gave|raised|distributed|explained|announced|disagreed|reminded|congratulated|welcomed|advocated)\b', re.I)
ABSENT = re.compile(r'\b(?:not present|did not (?:speak|appear)|declined to speak)\b',re.I)
OFFICIAL = re.compile(r'^(?:The )?(?:Mayor|Council\s*member|Councilor|City Administrator|City Council|Recording Secretary)\b',re.I)
BOILERPLATE = re.compile(r'^(?:A public hearing|The following|There being|Notice of|On |In |At |Mr\.|Ms\.|Mrs\.|He |She |They )',re.I)


def personal_name(value):
    words=value.split()
    if re.search(r'\b(?:Commission|Commissioners|Committee|Resolution|Ordinance|Rezoning|Property|Section|Whereas|Council|Department|Plan|Planning|Financial|Definitions|Expense|Community Unity|The City|Negotiations|Designated|Public Commentary)\b', value, re.I):
        return False
    particles={'de','del','da','van','von','der','la','and'}
    # A sentence boundary followed by a pronoun/honorific belongs to the
    # current speaker, even when the wrapped topic happens to be title case.
    if re.search(r'\b(?:He|She|They|His|Her|Their|It|Its)\b',value):
        return False
    if any('.' in word and not re.fullmatch(r'[A-Z]\.',word)
           and word not in {'Jr.','Sr.','Dr.','Mr.','Ms.','Mrs.','St.'} for word in words):
        return False
    return 1<len(words)<9 and len(value)<100 and all(
        word in particles or (word[0].isupper() and re.fullmatch(r"[\w’'.-]+",word)) for word in words)


def contributor_label(paragraph):
    if re.match(r'^The violin monster\s+(?:spoke|stated|said)\b', paragraph, re.I):
        return paragraph[:re.search(r'\s+(?:spoke|stated|said)\b', paragraph, re.I).start()]
    if OFFICIAL.match(paragraph) or BOILERPLATE.match(paragraph):
        return None
    speech=VERB.search(paragraph)
    if not speech or speech.start()>350:
        return None
    raw_first=paragraph[:speech.start()].split(',',1)[0].strip()
    first=re.split(r'\s+(?:representing|of)\s+',raw_first,maxsplit=1)[0].strip()
    if personal_name(first):
        return first
    if re.match(r'^(?:An?|The)\s+',raw_first) and len(raw_first)<180 and re.search(
        r'\b(?:speaker|resident|renter|caller|student|graduate|representative|advisor|owner|landlord|woman|man|citizen|person|member|attendee|neighbor|realtor|teacher)\b',raw_first,re.I):
        return raw_first
    return None


def is_heading(line):
    letters=re.sub(r'[^A-Za-z]','',line)
    return len(letters)>3 and letters.isupper() and len(line)<220


def sections(text):
    """Return explicitly bounded public comment/hearing sections only."""
    current=None
    for n,line in enumerate(text.splitlines(),1):
        line=line.strip()
        if PAGE.fullmatch(line):
            continue
        if START.match(line):
            if current:
                yield current
            current={'heading':line,'line':n,'lines':[]}
        elif current and STOP.match(line) and is_heading(line):
            yield current
            current=None
        elif current:
            current['lines'].append(line)
    if current:
        yield current


def split_summaries(text):
    # All-capital speaker/topic headings separate paragraphs in older minutes.
    cleaned=[]
    for line in text.replace('\r\n','\n').splitlines():
        if PAGE.fullmatch(line.strip()):
            continue
        if is_heading(line.strip()):
            cleaned.extend(['',''])
        else:
            # Legistar often separates speakers with ONE newline, not a blank
            # paragraph. Preserve speaker starts before joining wrapped lines.
            # Pronoun/honorific continuation lines stay with their speaker.
            numbered=re.sub(r'^\d+[.)]\s*','',line.strip())
            name_prefix=numbered.split(',',1)[0]
            if contributor_label(numbered) or (',' in numbered and personal_name(name_prefix) and not BOILERPLATE.match(numbered) and not OFFICIAL.match(numbered)):
                cleaned.append('')
            cleaned.append(line)
    pieces=re.split(r'\n\s*\n','\n'.join(cleaned))
    accepted=[]
    unresolved=[]
    for piece in pieces:
        paragraph=' '.join(piece.split())
        if not paragraph:
            continue
        paragraph=re.sub(r'^\d+[.)]\s*','',paragraph)
        paragraph=re.sub(r'^(?:The following (?:persons|people|speakers) (?:appeared|spoke|were present[^:]*):)\s*','',paragraph,flags=re.I)
        if ABSENT.search(paragraph) or OFFICIAL.match(paragraph):
            continue
        speech=VERB.search(paragraph)
        if not speech:
            if len(paragraph)>80 and not re.match(r'^(?:A public hearing|Notice of|The following|There being|Seeing no|None\b|No one\b)',paragraph,re.I):
                unresolved.append(paragraph)
            continue
        first=contributor_label(paragraph)
        if not first:
            if not BOILERPLATE.match(paragraph):
                unresolved.append(paragraph)
            continue
        accepted.append({'name':first,'summary':paragraph})
    return accepted,unresolved


def main():
    audit=[]
    with connect() as db:
        db.execute("DELETE FROM comments WHERE (source_key LIKE 'legacy-summary:%' OR source_key LIKE 'group-summary:%') AND review_status='extracted_unreviewed'")
        sources=[]
        for row in db.execute('''SELECT i.*,m.date,m.source_url FROM items i JOIN meetings m ON m.id=i.meeting_id
            WHERE i.category IN ('public_comment','public_hearing') AND COALESCE(i.minutes_note,'')<>'' ''').fetchall():
            if db.execute("SELECT 1 FROM comments WHERE item_id=? AND text_basis='minutes_summary' AND source_key LIKE 'minutes:%'",(row['id'],)).fetchone():
                continue
            sources.append(dict(meeting_id=row['meeting_id'],item_id=row['id'],date=row['date'],url=row['source_url'],
                                heading=row['title'],text=row['minutes_note'],source_key=f"group-summary:{row['id']}"))
        for row in db.execute('''SELECT l.*,m.date,m.source_url FROM legacy_minutes l JOIN meetings m ON m.id=l.meeting_id
            WHERE COALESCE(l.text,'')<>'' ''').fetchall():
            source_date=row['date']
            match=re.search(r'Council\s*-\s*([A-Za-z]+\s+\d+,\s+\d{4})',row['text'])
            if match:
                try:
                    source_date=datetime.strptime(match[1],'%B %d, %Y').date().isoformat()
                except ValueError:
                    pass
            for section in sections(row['text']):
                sources.append(dict(meeting_id=row['meeting_id'],item_id=None,date=source_date,url=row['source_url'],
                    heading=section['heading'],text='\n'.join(section['lines']),source_key=f"legacy-summary:{row['meeting_id']}:{section['line']}"))
        for source in sources:
            parsed,pending=split_summaries(source['text'])
            for comment in parsed:
                digest=hashlib.sha256(comment['summary'].encode()).hexdigest()[:20]
                key=f"{source['source_key']}:{digest}"
                locator=json.dumps({'heading':source['heading'],'comment_date':source['date'],
                                    'method':'minutes_paragraph_extraction','source_block':source['source_key']})
                db.execute('''INSERT INTO comments(meeting_id,item_id,speaker_as_recorded,kind,text,text_basis,
                    source_url,source_locator,review_status,source_key) VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(source_key) DO NOTHING''',(source['meeting_id'],source['item_id'],comment['name'],
                    'spoken',comment['summary'],'minutes_summary',source['url'],locator,'extracted_unreviewed',key))
            explicit_none=bool(re.fullmatch(r'\W*(?:None|No one spoke|Not necessary|No speakers)[.!\s()]*',source['text'].strip(),re.I))
            audit.append(dict(meeting_id=source['meeting_id'],date=source['date'],source_key=source['source_key'],
                heading=source['heading'],extracted=len(parsed),status='explicit_none' if explicit_none else 'needs_review' if pending or not parsed else 'extracted_unreviewed',
                unresolved=pending if pending else ([source['text']] if not parsed and not explicit_none else [])))
        db.commit()
    (ROOT/'data/minutes-extraction-audit.json').write_text(json.dumps(audit,indent=2))
    print(f"Processed {len(audit)} source sections; extracted {sum(a['extracted'] for a in audit)} additional summaries; {sum(a['status']=='needs_review' for a in audit)} sections need review.")


if __name__=='__main__':
    main()

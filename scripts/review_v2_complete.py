"""Reproducible, source-grounded V2 review. Dry run unless --apply is supplied.

Reads the saved live-sheet snapshot; never accesses the network or spends AI credits.
Keeps exact excerpts, decisions and reasons in outputs/v2-complete-review/plan.json.
"""
import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path
from database import ROOT, connect
from extract_minutes import contributor_label, personal_name, PAGE, sections
from review_minutes_batch import normalized, fingerprint, DECISIONS

OUT = ROOT / 'outputs/v2-complete-review'


def rowset(spec):
    result = set()
    for part in spec.split(','):
        pair = [int(x) for x in part.split('-')]
        result.update(range(pair[0], pair[-1] + 1))
    return result


# Reviewed agenda descriptions, rules, administrative passages and empty hearings.
NONCOMMENT = rowset('18,29-30,34,62,72-73,86,94,101,108,114,152-153,162,165-167,175-186,189,191-193,195-197,199-204,216,218-220,223,228,230-232,235-238,241-242,248-314,317-319,327-328,330-331,334,341-342,356-358,362,382-383,400-401,425,427,433,436-438,442,452-453,455-457,459-461,463-464,468-473,476-477,479-480,495-496,505,510-511,513-515,516-536,541,545,552,578,586-591,596-597,609-611,613-615,638-641,645,648-652,659-661,672,679,684,690-700')

SPEECH = re.compile(r'\b(?:spoke|stated|said|expressed|urged|thanked|addressed|asked|requested|demanded|commented|explained|shared|introduced|voiced|objected|encouraged|testified|cautioned|criticized|noted|sang|clarified|echoed|apologized|believes|believed|continued reading|address|illustrated|dedicated|challenged|compared|detailed|described|recalled|recommended|accused|agreed|extended an invitation|repeated|pointed|gave|reviewed|performed|honored|emphasized|wanted|was unhappy|was not in support|had no objection|drew a parallel|speaking)\b', re.I)
ROLE = re.compile(r'^(?:An?|The)\b', re.I)
END = re.compile(r'\b(?:There being no|Seeing no|The Mayor (?:called|declared)|The Chair (?:called|declared)|Councilmember .{1,35} moved|On a voice vote)\b', re.I)
INTRO = re.compile(r'^(?:The following (?:people|persons?|speakers)|Some of the speakers|The following person)', re.I)
SPLIT_ROWS = rowset('2,4,9,15,17,21,24,42,54,64-66,70,76,79-81,91,95,106-107,109,112,157-158,163-164,169,174,187,198,207,209-211,214-215,221,224-225,229,233,240,245,247,316,320-321,345,347,351,369,375,378,384,389,399,403,440-441,458,462,485-486,553,580,592,594,636,657,666,686,715')
SINGLE_NAMES = {20:'An Attorney from Dickinson Wright',33:'Rev. Troy Patterson',47:'Mozghan Savabieasfahani',52:'State Representative Yousef Rabhi',55:'An Ann Arbor resident',61:'A local planner',67:'Mari Said',77:'Ms. Mooney',90:'A homeowner on Foxridge Court',105:'Wendy Carter-Xaxon',156:'Ann unidentified city resident',161:'Scott Shibault',170:'JOHN LAGOS',194:'thomas Partridge',217:'Aiji (A.G.) Pipho',332:'Thomas partridge',343:'Karen Wallace-Schultz',349:'Susan Lackey',355:'Thomas',379:'J.P. Denoyer',434:'Mr. Higgins',467:'Mary Bejian',482:'Rev. Matthew Lawrence',538:'Eunice Burns',543:'Paul Lambert',581:'James K. Delaney',582:'Andrew Wright',595:'Charlie Lewis',642:'Larry Fox',647:'David Raaflaub',653:'Mark Heiselman',677:'Joseph Mastenduno'}


def effective_comments(db, key, meeting_id):
    policy=json.loads((ROOT/'data/reviewed-corrections.json').read_text())
    result=[]
    for c in db.execute('SELECT * FROM comments WHERE meeting_id=? AND kind=\'spoken\'',(meeting_id,)):
        if not (json.loads(c['source_locator'] or '{}').get('source_block')==key or c['source_key'].startswith(key+':')):continue
        if c['source_key'] in policy.get('excluded',{}):continue
        c=dict(c);patch=policy.get('patches',{}).get(c['source_key'],{})
        c['text']=patch.get('summary',c['text']);c['speaker_as_recorded']=patch.get('name',c['speaker_as_recorded']);result.append(c)
    return result


def continuation(text, source, existing):
    # Speaker headings are reliable boundaries for wrapped paragraphs.
    lines=[s.strip() for s in source.splitlines() if not PAGE.fullmatch(s.strip())]
    target=normalized(text); whole=normalized('\n'.join(lines)); at=whole.find(target)
    if at<0:return None
    headings=[];cursor=0
    for i,line in enumerate(lines):
        if not line:continue
        pos=whole.find(normalized(line),cursor);cursor=max(cursor,pos+len(normalized(line)))
        letters=re.sub('[^A-Za-z]','',line)
        if len(letters)>3 and letters.isupper() and len(line)<220:headings.append((i,pos))
    previous=[h for h in headings if h[1]<=at]
    if not previous:return None
    start,pos=previous[-1];end=next((i for i,p in headings if p>at),len(lines))
    block=normalized(' '.join(lines[start+1:end]))
    if re.match(r'^(?:A public hearing|The following|Mayor|Public hearings|NO[.]?\s*\d|The public hearing)',block,re.I) or re.search(r'The following (?:people|persons|speakers)',block,re.I):return None
    matches=[c for c in existing if normalized(c['text']) in block or (normalized(c['speaker_as_recorded']) in block[:220] and normalized(c['text'])[:60] in block)]
    names={c['speaker_as_recorded'].casefold() for c in matches}
    if len(names)!=1 or not matches:return None
    first=matches[0]
    if target not in block:return None
    name=label(block)
    if not name and not source.startswith('The following people addressed council regarding A2D2'):return None
    if source.startswith('The following people addressed council regarding A2D2'):name=first['speaker_as_recorded']
    if name and name not in block[:250]:return None
    return {'name':name,'summary':block,'existing_id':first['id']}


def paragraph_for(text,source,existing):
    lines=[l.strip() for l in source.splitlines() if l.strip() and not PAGE.fullmatch(l.strip())]
    whole=normalized(' '.join(lines));at=whole.find(normalized(text))
    if at<0:return None
    starts=[];cursor=0
    for i,line in enumerate(lines):
        pos=whole.find(normalized(line),cursor);cursor=pos+len(normalized(line));starts.append((pos,i))
    index=max(i for pos,i in starts if pos<=at)
    def start_name(line):
        if line.isupper():return None
        if ',' not in line and not SPEECH.search(line):return None
        name=label(line)
        if name and personal_name(name) and not name.startswith(('The ','An ','A ')) and not re.search(r'\b(?:Commission|Committee|Council|Association|Plan|Programs|Hospital|Center|Board|University|Department|Union)\b',name):return name
    begin=index
    while begin>=0:
        name=start_name(lines[begin])
        if name:break
        if begin<index and lines[begin].isupper():return None
        begin-=1
    if begin<0:return None
    end=index+1
    while end<len(lines) and not start_name(lines[end]) and not lines[end].isupper() and not END.match(lines[end]) and not INTRO.match(lines[end]):end+=1
    paragraph=normalized(' '.join(lines[begin:end]));paragraph=END.split(paragraph,1)[0].strip()
    if normalized(text) not in paragraph:return None
    if not SPEECH.search(paragraph):return None
    matches=[c for c in existing if normalized(c['text']) in paragraph or paragraph in normalized(c['text']) or (c['speaker_as_recorded']==name and normalized(c['text'])[:60] in paragraph)]
    return dict(name=name,summary=paragraph,**({'existing_id':matches[0]['id']} if len(matches)==1 else {}))


def label(text):
    clean = re.sub(r'^[•·*\-]\s*', '', text).strip()
    clean = re.sub(r'^\d+[.)]\s*', '', clean)
    match = SPEECH.search(clean)
    if match and ROLE.match(clean) and match.start()<250:
        candidate=clean[:match.start()].strip().rstrip(',')
        if not re.search(r'\b(?:Mayor|Council|hearing|ordinance|City Clerk)\b',candidate,re.I):return re.sub(r'\s+who$','',candidate)
    prefix = clean[:match.start()].strip() if match else clean
    prefix = prefix.split(',', 1)[0].strip().rstrip(';:')
    prefix = re.split(r'\s+\d',prefix,maxsplit=1)[0]
    prefix = re.split(r'\s+(?:representing|from|of|on behalf of)\s+', prefix, maxsplit=1)[0]
    prefix = re.sub(r'\s+(?:resident|again)$', '', prefix)
    if prefix.startswith(('Mr.', 'Ms.', 'Mrs.', 'He ', 'She ', 'They ', 'There ', 'The following')):
        return None
    if personal_name(prefix) and not prefix.isupper():
        return prefix
    if prefix in ('The violin monster', 'The Violin Monster'):
        return prefix
    if ROLE.match(clean) and match and match.start() < 250:
        candidate = clean[:match.start()].strip().rstrip(',')
        if not re.search(r'\b(?:Mayor|Council|hearing|ordinance|City Clerk)\b', candidate, re.I):
            return candidate
    single = re.match(r'^(?:Rev\. |Pastor |AFSCME President )?([A-Z][\w’.-]+)(?:,|\s+(?:spoke|said|asked|suggested|addressed))', clean)
    if single and single[1] not in ('The', 'Council', 'City', 'Notice'):
        return single[1]
    return None


def source_for(db, key):
    parts = key.split(':')
    if parts[0] == 'group-summary':
        return db.execute('SELECT minutes_note FROM items WHERE id=?', (parts[1],)).fetchone()[0] or ''
    full = db.execute('SELECT text FROM legacy_minutes WHERE meeting_id=?', (parts[1],)).fetchone()[0]
    return next(('\n'.join(s['lines']) for s in sections(full) if s['line'] == int(parts[2])), '')


def source_lines_for(text, source):
    # Compare whitespace only; names/addresses are never guessed from merged text.
    lines = [x.strip() for x in source.splitlines() if x.strip() and not PAGE.fullmatch(x.strip())]
    target = normalized(text)
    for start in range(len(lines)):
        fragment = ''
        for end in range(start, min(len(lines), start + 100)):
            fragment = normalized(fragment + ' ' + lines[end])
            if not target.startswith(fragment):
                break
            if fragment == target:
                return lines[start:end + 1], '\n'.join(lines[max(0,start-10):start])
    return [], ''


def make_plan(db, rows):
    result = []
    for index, row in enumerate(rows[1:], 2):
        date, meeting_id, key, heading, text = row[:5]
        user = row[5].strip() if len(row)>5 else ''
        note = row[6] if len(row)>6 else ''
        source = source_for(db, key)
        entry = dict(row=index, date=date, meeting_id=int(meeting_id), source_key=key,
                     heading=heading, text=text, action='needs_review', comments=[],
                     reason='Source context must establish the speaker or participation', human_decision=user, human_notes=note)
        result.append(entry)
        if user.casefold() in ('not a comment', 'no comment', 'not a public comment'):
            entry.update(action='no_comment', reason='User reviewed as non-comment: '+(note or user));continue
        if index in NONCOMMENT:
            entry.update(action='no_comment', reason='Reviewed source: procedure, agenda language, written receipt, empty hearing or availability for questions only');continue
        existing=effective_comments(db,key,int(meeting_id))
        represented=[c for c in existing if normalized(text) in normalized(c['text'])]
        if represented:
            entry.update(action='already_extracted',reason='Exact passage already belongs to a published speaker summary; do not count a second appearance');continue
        merged=continuation(text,source,existing)
        if merged:
            entry.update(action='merge_comment',reason='Continuation restored to its speaker using original source heading boundaries',comments=[merged]);continue
        paragraph=paragraph_for(text,source,existing) if key.startswith('legacy-summary:') and not label(text) else None
        if paragraph and index not in SPLIT_ROWS and index not in SINGLE_NAMES:
            entry.update(action='merge_comment' if paragraph.get('existing_id') else 'add_comment',reason='Recovered the complete speaker paragraph from original source lines',comments=[paragraph]);continue
        if index in SINGLE_NAMES:
            entry.update(action='add_comment',reason='Reviewed: explicit speaker and testimony',comments=[{'name':SINGLE_NAMES[index],'summary':text}]);continue
        lines, before = source_lines_for(text, source)
        whole=normalized(source);position=whole.find(normalized(text))
        earlier=whole[:position] if position>=0 else ''
        # Lists may follow several paragraphs of collective testimony.
        context=re.split(r'There being no|Seeing no|declared the hearing closed',earlier,flags=re.I)[-1]
        explicit_list=bool(re.search(r'The following (?:people|persons?|speakers).*?(?:spoke|speak|appeared|expressed|addressed|asked|requested)',context,re.I))
        entry['source_match'] = bool(lines)
        # One definite speaker with a complete source summary.
        name = label(text)
        if name and SPEECH.search(text):
            parts = []
            for line in lines:
                candidate = label(line)
                if candidate and SPEECH.search(line):
                    parts.append({'name':candidate,'summary':line})
            # Don't treat wrapped affiliations or continuation lines as people.
            if index not in SPLIT_ROWS and len(parts) <= 1 and not key=='group-summary:22760':
                entry.update(action='add_comment', reason='Reviewed: explicit speaker and testimony', comments=[{'name':name,'summary':text}]);continue
        # A single or merged fragment under an explicit list of speakers.
        if lines and (explicit_list or re.search(r'The following (?:people|persons?|speakers).*(?:spoke|speak|appeared|expressed|addressed|asked|requested)', text, re.I|re.S) or re.search(r'(?:The following|people|persons|speakers).*(?:spoke|speak|appeared|expressed|addressed|asked|requested)', before, re.I|re.S)
                      or re.match(r'^(?:An?|The) ', text) and SPEECH.search(text)):
            candidates=[]
            in_list=not bool(INTRO.search(text))
            intro='Listed speaker in source minutes:'
            for line in lines:
                if INTRO.match(line):in_list=True;intro=line;continue
                if END.match(line):break
                if not in_list or line.startswith(('A public hearing','Notice of','Public hearings')):continue
                clipped = END.split(line, 1)[0].strip()
                if not clipped:continue
                name=label(clipped)
                if not name and (ROLE.match(clipped) or clipped in ('Ann Arbor resident','Member of the audience')):
                    name=clipped.split(',',1)[0]
                if name:candidates.append({'name':name,'summary':clipped if SPEECH.search(clipped) else intro+'\n\n'+clipped})
                else:
                    candidates=[];break
            if candidates:
                if index not in SPLIT_ROWS:
                    name=label(text)
                    if name:candidates=[{'name':name,'summary':'Listed speaker in source minutes:\n\n'+END.split(text,1)[0].strip()}]
                    else:continue
                entry.update(action='add_comment', reason='Reviewed original source lines under an explicit speaker list', comments=candidates)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    rows=json.loads((OUT/'before.json').read_text())['rows']
    with connect() as db:
        plan=make_plan(db,rows)
        finish_review(db,plan)
    (OUT/'plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n')
    print(dict(Counter(r['action'] for r in plan)))
    if args.apply:apply_plan(plan)


def apply_plan(plan):
    audit={r['source_key']:r for r in json.loads((ROOT/'data/minutes-extraction-audit.json').read_text())}
    decisions=json.loads(DECISIONS.read_text())
    policy_path=ROOT/'data/reviewed-corrections.json';policy=json.loads(policy_path.read_text())
    if not (OUT/'decisions-before.json').exists():(OUT/'decisions-before.json').write_text(json.dumps(decisions,ensure_ascii=False,indent=2))
    if not (OUT/'publication-policy-before.json').exists():(OUT/'publication-policy-before.json').write_text(json.dumps(policy,ensure_ascii=False,indent=2))
    inserted=updated=removed=0
    done=set()
    with connect() as db:
        backup=OUT/'comments-before.sqlite'
        if not backup.exists():
            with sqlite3.connect(backup) as target:db.backup(target)
        # Every disposition must match an original passage before any write.
        for row in plan:
            section=audit[row['source_key']]
            matches=[t for t in section['unresolved'] if normalized(t)==normalized(row['text']) or (row['row'] in (242,300) and not t.strip() and row['text']=='0')]
            if not matches:raise ValueError('Original passage does not match row '+str(row['row']))
        for row in plan:
            key=row['source_key'];section=audit[key];original=next(t for t in section['unresolved'] if normalized(t)==normalized(row['text']) or (row['row'] in (242,300) and not t.strip() and row['text']=='0'))
            saved=decisions.setdefault(key,{'fingerprint':fingerprint(section),'rule_version':2,'passages':[]})
            if saved['fingerprint']!=fingerprint(section):raise ValueError('Source changed: '+key)
            passage=next((p for p in saved['passages'] if normalized(p['text'])==normalized(original)),None)
            if passage is None:
                passage={'text':original};saved['passages'].append(passage)
            action=row['action']
            passage.update(action='already_extracted' if action=='merge_comment' else action,reason=row['reason'],comments=row['comments'],human_review=True,review_locked=True,review_method='complete_v2_source_review',human_notes=row['human_notes'])
            existing=effective_comments(db,key,row['meeting_id'])
            if action=='no_comment':
                for old in existing:
                    if normalized(old['text'])==normalized(original):
                        policy.setdefault('excluded',{})[old['source_key']]={'original_summary':db.execute('SELECT text FROM comments WHERE id=?',(old['id'],)).fetchone()[0],'reason':row['reason']};removed+=1
                continue
            if action not in ('add_comment','merge_comment'):continue
            for comment in row['comments']:
                name,summary=comment['name'],comment['summary']
                token=(key,name,normalized(summary))
                if token in done:continue
                done.add(token)
                if comment.get('existing_id'):
                    old=db.execute('SELECT * FROM comments WHERE id=?',(comment['existing_id'],)).fetchone()
                    # Persist the correction as a publication patch. Downloaded
                    # source text and original database summaries stay intact.
                    policy.setdefault('patches',{})[old['source_key']]={'original_summary':old['text'],'name':name,'summary':summary,'reason':row['reason']}
                    updated+=1;continue
                exact=next((old for old in existing if old['speaker_as_recorded'].casefold()==name.casefold() and (normalized(summary) in normalized(old['text']) or normalized(old['text']) in normalized(summary))),None)
                if exact:
                    if len(summary)>len(exact['text']):
                        original_db=db.execute('SELECT text FROM comments WHERE id=?',(exact['id'],)).fetchone()[0]
                        policy.setdefault('patches',{})[exact['source_key']]={'original_summary':original_db,'name':name,'summary':summary,'reason':row['reason']};updated+=1
                    continue
                meeting=db.execute('SELECT source_url FROM meetings WHERE id=?',(row['meeting_id'],)).fetchone()
                item=int(key.split(':')[1]) if key.startswith('group-summary:') else None
                locator=json.dumps({'heading':row['heading'],'comment_date':row['date'],'source_block':key,'method':'complete_v2_source_review'})
                digest=hashlib.sha256((name+'\n'+summary).encode()).hexdigest()[:20]
                inserted+=db.execute("""INSERT INTO comments(meeting_id,item_id,speaker_as_recorded,kind,text,text_basis,source_url,source_locator,review_status,source_key) VALUES(?,?,?,'spoken',?,'minutes_summary',?,?,'reviewed_source_context',?) ON CONFLICT(source_key) DO NOTHING""",(row['meeting_id'],item,name,summary,meeting[0],locator,key+':reviewed:'+digest)).rowcount
                existing.append({'speaker_as_recorded':name,'text':summary,'source_key':key+':reviewed:'+digest})
        db.commit()
    DECISIONS.write_text(json.dumps(decisions,ensure_ascii=False,indent=2)+'\n')
    policy_path.write_text(json.dumps(policy,ensure_ascii=False,indent=2)+'\n')
    result=dict(reviewed_rows=len(plan),resolved_rows=sum(r['action']!='needs_review' for r in plan),remaining_rows=sum(r['action']=='needs_review' for r in plan),comments_inserted=inserted,summaries_patched=updated,noncomments_excluded=removed)
    (OUT/'summary.json').write_text(json.dumps(result,indent=2)+'\n');print(result)


def finish_review(db,plan):
    """Row-specific judgments after inspecting the excerpts and source context."""
    force_single=rowset('19,63,110,113,171,246,360,371,374,380,394,397-398,402,404-405,409,411,413-414,418,421-423,426,429-431,443-444,446,493,539,547,549-550,557-577,599-605,617-635,678,680,703-712')
    names={19:'A caller during Public Hearing 3',63:'Gwen Nystuen',110:'Michael Benson',113:'Michael Yi',171:'Mike Cancannon',411:'Mr. Denoyer',446:'University of Michigan Business students'}
    multi={24:['A homeowner on Traver Rd.','Julie Lin','Syaufu Ma','Chingchi Chen','Melanie Cameron','Gary Abdirashid'],105:['Wendy Carter-Xaxon','Carol, McCabe'],109:['Ray Detter','Anne Eisem','Alex deParry','Brad Moore','John Zerman'],157:['Tom Partridge','Alex dePerry'],169:['Ken Koral','Carrie Chobanian','Margaret Bignall','Mary Koral','Debra Axelrood','Philip Stoll','Stephanie Rowden','Patrick McCauley','David Blanchard','Paul Green','Max Heirich','Susan Weinberg','William Simpson','Randall Jacob','Resident at 1509 Broadway','Ruth Mohr','Ethel Potts','Mary Ann Dunn','Thomas Partridge'],174:['Thomas Partridge','B.J. Alpern','Bart Fischer'],207:['Jim Dutche','Ray Detter','Chris Hildebrand'],209:['Michael Rein','Tom Covert'],211:['David Reed','Two unidentified members of the audience'],214:['Mozhgan Savabieasfani','Elaine Rumman','Henry Herskovitz','Laurel Federbush','Marcia Federbush'],221:['Sonia Schmerl','Kathy Clark','Bill Hanson'],225:['Jake Gunter','Amanda'],233:['Amir Mortazawi','Michael Homel','Elaine Rumman','Henry Herskovitz'],247:['Neal Johnson','Lisa Stelter'],351:['Marty Bealer'],369:['Christine Brummer','Monica (?)'],378:['Kumaris Fulbright','Tappan Middle School student involved with the Youth Empowerment Project'],389:['Gideon Yeager','Person in charge of volunteer development at the Rudolf Steiner School and parent of Rudolf Steiner Middle School students.'],403:['Dana Barton'],440:['Terry O=Reilly'],462:['Ulrich Stoll','Kermit Schlansker','Pat Ryan','Mike Garfield'],486:['Safiya Khalid','Homeless person','Speaker No. 8','Speaker No. 9','Student in School of Social Work'],580:['Peter Thompson','Lisa Thompson'],592:['Mary Borkowski'],594:['Molly Resnik','Marcine Root','Dale Griffith','Mark Bantula','Laura Burkey','Carol Tice','Ginger Austin'],636:['Joan Chesler','Nancy Moustakis'],657:['Hugo Quiroz','Claire (Fransway) Nichols'],666:['Dianne Baker','Bertha Gard','Nicki Galsgy','Paul Gilbert','Chuck Kieffer','Molly Resnick','Carolyn Hastings','Dr. Bagramian','Evy E. Mavrellis','Mike Garfield','Helen Rice','Marcene Root','Tessie Calumnus','Virginia Boyce','Susan Baskette','Letitia Byrd','Ann Bailey','Mary Ann Hinton','Kent Bernard'],686:['Lucille Porter','Terry Tucker'],715:['Ricky Banks','Gale Mulreed','Ronnie Perry','Kurt Sells','Randy Williams']}
    # Names-only structured entries cannot establish speech when final minutes
    # have not corroborated them. Do not turn these into invented summaries.
    uncertain=rowset('22-23,31,39-40,48-49,111,155,159-160,168,172-173,364,393,441,458,478')
    extra_no=rowset('22-23,316,387,393,441,458,478,542,555,593')
    for row in plan:
        i=row['row'];text=row['text'];key=row['source_key']
        if row['human_decision'].casefold() in ('not a comment','no comment','not a public comment'):continue
        if i in extra_no:
            reason='Checked the published July 6, 2020 final minutes PDF: this person is not recorded as a speaker; unsupported structured entry excluded' if i in (22,23) else 'Reviewed full original minutes: approval/correction of an earlier meeting’s minutes, not a new comment at this meeting' if i in (393,441,458,478) else 'Reviewed original context: agenda-only list, availability to answer questions, written receipt or council debate, not public testimony'
            row.update(action='no_comment',comments=[],reason=reason);continue
        if i in (26,27):
            name='Jessica Schwalb' if i==26 else 'Ian'
            intro='The following residents spoke in support of the adoption of the Living A2Zero Ann Arbor Carbon Neutrality Plan:'
            assert intro in normalized(source_for(db,key))
            row.update(action='add_comment',reason='Original full source explicitly lists this speaker under residents who spoke in support of the A2Zero plan',comments=[{'name':name,'summary':intro+'\n\n'+text}]);continue
        if i in uncertain:
            reason=('Minutes report 56 unnamed speakers; individual identities require the offline sign-up sheet' if i==364 else 'Amended minutes excerpt changes names or hearing placement; reconcile against the original hearing before counting' if i in (393,441,458,478) else 'Structured entry contains a name/topic only; participation is not corroborated by available final-minutes text')
            row.update(action='needs_review',comments=[],reason=reason);continue
        if i in force_single:
            name=names.get(i) or END.split(text,1)[0].split(',',1)[0].strip()
            summary=END.split(text,1)[0].strip()
            row.update(action='add_comment',reason='Reviewed complete source context: individual speaker testimony or speaker explicitly listed at the hearing',comments=[{'name':name,'summary':summary}])
        if i in multi:
            people=multi[i]
            assert all(n in text for n in people),(i,people)
            comments=[]
            for n,name in enumerate(people):
                at=text.index(name)
                end=text.index(people[n+1],at+len(name)) if n+1<len(people) else len(text)
                summary=END.split(text[at:end],1)[0].strip(' •·-;')
                # Jointly recorded speakers share the source's joint statement.
                if i in (580,686,715,666,594):summary=END.split(text,1)[0].strip()
                comments.append({'name':name,'summary':summary})
            row.update(action='add_comment',reason='Reviewed: separate speakers recovered from original lines or an explicit joint speaker statement',comments=comments)
        # Source testimony sometimes wraps over page headers or contains a
        # surname-only continuation. Preserve its actual speaker instead of
        # creating another person from the fragment.
        if i in (465,474,490,491,500,502,508,509,664):
            wanted={465:'Chris Graham',474:'Shanta Driver',490:None,491:'Christine Crockett',500:'Pastor Larry Davis',502:'Pastor Larry Davis',508:None,509:None,664:'Mike Schroer'}[i]
            existing=effective_comments(db,key,row['meeting_id'])
            source=normalized(source_for(db,key));at=source.find(normalized(text))
            if wanted:
                matches=[c for c in existing if wanted.lower() in c['speaker_as_recorded'].lower() or wanted in c['text']]
                if len(matches)==1:
                    c=matches[0];base=c['text'];summary=base if normalized(text) in normalized(base) else base+' '+text
                    row.update(action='merge_comment',reason='Reviewed source context identifies this as a continuation of the same speaker',comments=[{'name':wanted,'summary':summary,'existing_id':c['id']}])
            elif i==490:
                row.update(action='already_extracted',reason='Collective introductory summary for the named speakers that follow; not an additional appearance',comments=[])
            else:
                row.update(action='needs_review',reason='Wrapped continuation crosses a page boundary; confirm the preceding speaker before attaching it',comments=[])
        if i==419:
            existing=effective_comments(db,key,row['meeting_id'])
            match=next(c for c in existing if c['id']==35500)
            row.update(action='merge_comment',reason='Source identifies this as the continuation of Ron Emaus’s stormwater testimony',comments=[{'name':'Ron Emaus','summary':match['text']+' '+text,'existing_id':match['id']}])
        if i in (500,502):
            owner=next(r for r in plan if r['row']==(499 if i==500 else 501))
            if not owner['comments']:owner['comments']=[{'name':'Pastor Larry Davis','summary':owner['text']}]
            owner['comments'][0]['summary']=owner['text']+' '+text
            row.update(action='already_extracted',reason='Continuation attached to Pastor Larry Davis’s immediately preceding testimony; Brian Mackie is mentioned, not speaking',comments=[])
        if i in (508,509):
            existing=effective_comments(db,key,row['meeting_id'])
            matches=[c for c in existing if c['speaker_as_recorded']=='Elizabeth Rees']
            if matches:
                c=matches[0];row.update(action='merge_comment',reason='Source heading and preceding paragraph identify Elizabeth Rees; page header removed',comments=[{'name':'Elizabeth Rees','summary':c['text']+' '+text,'existing_id':c['id']}])
            else:
                row.update(action='already_extracted',reason='Duplicate legacy copy of Elizabeth Rees’s February 20, 1996 continuation, retained in the canonical meeting record',comments=[])
        if i==664:
            owner=next(r for r in plan if r['row']==663)
            owner['comments']=[{'name':'Mike Schroer','summary':owner['text']+' '+text}]
            row.update(action='already_extracted',reason='Wrapped affiliation and testimony attached to Mike Schroer’s preceding name',comments=[])
        if i==553:
            source=source_for(db,key);whole=normalized(source)
            at=whole.index('Deborah Pollock');end=whole.index('There being',at)
            row.update(action='add_comment',reason='Joint hearing statement identifies Deborah Pollock, Christine Kuen and Malini Scolna; affiliation is not a person',comments=[{'name':name,'summary':whole[at:end].strip()} for name in ['Deborah Pollock','Christine Kuen','Malini Scolna']])
        if i==399:
            if row['comments']:summary=row['comments'][0]['summary']
            else:summary=next(c['text'] for c in effective_comments(db,key,row['meeting_id']) if c['speaker_as_recorded']=='Ron Goldstone')
            row.update(action='add_comment',reason='Three named presenters jointly presented the proposed project at the hearing',comments=[{'name':name,'summary':summary} for name in ['Ron Goldstone','David Farbman','Michael Rein']])
        if i==491:
            source=normalized(source_for(db,key));at=source.index('Christine Crockett,');end=source.index('Brian Delaney',at)
            row.update(action='add_comment',reason='Wrapped affiliation belongs to Christine Crockett in the explicit opposition list',comments=[{'name':'Christine Crockett','summary':source[at:end].strip()}])
        if i==474:
            source=db.execute('SELECT text FROM legacy_minutes WHERE meeting_id=?',(row['meeting_id'],)).fetchone()[0]
            lines=[line for line in source.splitlines() if not PAGE.fullmatch(line.strip())]
            source=normalized(' '.join(lines));at=source.index('Shanta Driver, 999 Whitmore');end=source.index('TERRY BIVENS -',at)
            row.update(action='add_comment',reason='Recovered Shanta Driver’s complete testimony across the page break from the full original minutes',comments=[{'name':'Shanta Driver','summary':source[at:end].strip()}])
    # Attach the exact shared speech statement to list entries when available.
    for row in plan:
        if row['action']!='add_comment':continue
        source=normalized(source_for(db,row['source_key']));target=normalized(row['text']);at=source.find(target)
        for comment in row['comments']:
            if 'Listed speaker' not in comment['summary']:continue
            body=comment['summary'].split('\n\n')[-1]
            before=source[:at] if at>=0 else ''
            intros=list(re.finditer(r'The following (?:people|persons?|speakers)[^:]*:',before,re.I))
            if intros:comment['summary']=intros[-1][0]+'\n\n'+body


if __name__=='__main__':main()

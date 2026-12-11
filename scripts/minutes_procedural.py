"""Identify non-comment minutes passages without discarding speaker testimony."""
import re


def procedural_reason(passage):
    text = ' '.join(passage.split())
    lead = text.lstrip(' .…*(')
    if (re.search(r'The total time allocation to Public Commentary.+?shall be', text, re.I)
            and re.search(r'Speaking times are not transferable', text, re.I)
            and not re.search(r'\b(?:spoke|stated|said|read|asked|urged|commented|explained|shared|quoted)\b', text, re.I)):
        return 'Council rules for comment time allocation, sign-up and alternates'
    if re.match(r'^None[.]?\s+(?:RECESS|RESCESS|ADJOURN|CLOSED SESSION)\b', lead, re.I):
        # A new public-comment section would require a separate review.
        rest = re.split(r'\b(?:RECESS|RESCESS|ADJOURN|CLOSED SESSION)\b', lead, maxsplit=1, flags=re.I)[-1]
        if not re.search(r'PUBLIC COMMENT|AUDIENCE PARTICIPATION|The following (?:people|persons|speakers)', rest, re.I):
            return 'No public comment; remaining text is recess or closed-session procedure'
    if re.fullmatch(r'(?:None|There (?:was none|were no speakers)|There was no one present to speak)[.!]?(?:\s+\d+)?', lead, re.I):
        return 'Explicitly no public comment'
    if re.match(r'^(?:The total time allocation to Public Commentary|A total of \d+ speakers shall|No more than \d+ (?:names|speakers|ordinances)|During the time designated|Any citizen or group wishing|Persons speaking at a Public Hearing|Each person may speak a maximum|Speaking times are not transferable|Regular Council Meetings|The complete text of)', lead, re.I):
        return 'Council rules, speaking instructions or procedural boilerplate'
    if re.fullmatch(r'(?:Deleted from agenda|This hearing was removed from the agenda|.+ withdrew (?:her|his|their) request to speak|.+ was absent during public comment)[.!]?', lead, re.I):
        return 'Agenda removal, withdrawal or absence; no comment recorded'
    if re.match(r'^(?:In compliance with Council Rules, Public Comment was moved|Council (?:unanimously )?agreed to (?:continue|reopen) the Public (?:Commentary|hearing)|CITY ANTI-SUBSTANCE ABUSE POLICY STATEMENT \(Cont\.\) Council unanimously agreed to reopen|(?:Councilmember|Councilmemer|Council Member) .{1,50} (?:arrived|left|moved)|Council took a short recess)', lead, re.I):
        return 'Council attendance, motion, recess or hearing-management procedure'
    # Quoted speech and lists must survive even when their topic is an ordinance.
    testimony = re.search(r'\b(?:spoke|stated|said|expressed|urged|asked|thanked|addressed|explained|discussed|commented|shared|introduced|voiced|objected|encouraged|demanded|testified|cautioned|criticized|noted|sang)\b|The following (?:persons?|people|speakers)|\b(?:He|She|They)\s', text, re.I)
    if not testimony:
        if re.search(r'(?:There being (?:no|on) one|There being no present)(?: present)? (?:to speak|for comment|to address the Council)', text, re.I):
            return 'Hearing explicitly had no speakers'
        if re.fullmatch(r'(?:See|Seeing) no one further present to speak, Mayor .+ closed the Public Comment period[.]?', text, re.I):
            return 'Closing procedure, not a speaker comment'
        if re.match(r'^(?:(?:Revise|Revised|Added|Add|Amended)\s*:\s*)?(?:Amendment to|An? Ordinance\b|Ordinance No\.|Resolution (?:to|Accepting|Awarding|Establishing|Regarding|Supporting|Directing)|(?:Revised|Planned|Project|Condominium|Development|Union)?\s*Site Plan\b|(?:Minor|Major) (?:Change|Amendment)\b)', lead, re.I):
            return 'Agenda title or ordinance description without testimony'
        if re.match(r'^(?:Source of Funds Appropriation|Section (?:I|II)[, -]+(?:Revenue|Expense)|Presenters:|The Ann Arbor City Council working session|The purpose of the working session|Planning Director .+ reviewed the functions|Personnel/Human Rights Director .+ reviewed the functions)', lead, re.I):
            return 'Budget table, staff presentation or working-session material'
        if re.match(r'^(?:A written communication|A letter appealing the assessment|Letters objecting to the proposed special assessment)', lead, re.I):
            return 'Written correspondence receipt, not spoken testimony'
    return None

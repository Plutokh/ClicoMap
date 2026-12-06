"""Answer input-provenance questions from the same sealed record shown in the analysis."""

import re

from clicomap.planning.documents import fingerprint

from .comparison_basis import _original_text, question_kind
from .conversation_state import calculation_source, retain_turn, suspended_calculation
from .meeting_brief_question import RECORD, find_record
from .provider import ProviderError
from .source_selection import select


_NEW_TOPIC = re.compile(r'새\s*질문|처음부터|다른\s*(?:사업|정책|지역)으로')
_CURRENT = re.compile(r'(?:현재|지금|이번)\s*(?:의\s*)?(?:계산|기록|분석)')
_EDIT = re.compile(r'바꿔|바꾸|변경|수정|정정|조정|적용|반영|갱신|늘려|줄여|높여|낮춰|다시\s*계산')
_ANCHOR = re.compile(r'입력\s*(?:원문|값|근거|출처)|(?:그|이|해당)\s*(?:값|항목|근거|원문|출처)|^(?:원문|출처|근거)')
_SELECT_ALL = re.compile(r'모두|둘\s*다|양쪽|각각|전부')
_SHARED = re.compile(r'양쪽|둘\s*다|두\s*(?:쪽|대안|항목)|(?:기준|기존)\s*(?:과|와|·|/|및)\s*대안')
_DOCUMENT_BASIS = re.compile(r'(?:어떤|어느|무슨)\s*(?:공개\s*)?(?:시험\s*성적서|보고서|문서|PDF|쪽|페이지)'
                            r'[^.!?\n]{0,24}(?:근거|썼|써|넣었|가져|적용)|(?:보고서|PDF)\s*(?:몇|어느)\s*(?:쪽|페이지)'
                            r'|(?:보고서|PDF)(?:의)?\s*(?:쪽\s*수|페이지\s*번호)', re.I)
_RETROSPECTIVE = re.compile(r'(?:왜|어떻게)\s*[^.!?\n]{0,24}(?:썼|정했|잡았|넣었|가져\s*왔)')
_UNIT = re.compile(r'\s*\([^)]*\)\s*$')
_BASE_LABEL = re.compile(r'(?<![가-힣])(?:기존|현행)(?=\s)')
_PARTICLE = r'(?:의|은|는|을|를|이|가|도|과|와|랑|만|에서|에|으로|로|까지)'
_SOURCE_LINK = re.compile(r'https?://[^\s<>\[\]()]+')
_MARKDOWN = re.compile(r'([\\`*_{}\[\]<>()!|$])')


def _plain(value):
    return _MARKDOWN.sub(r'\\\1',str(value)).replace('\r',' ').replace('\n',' ')


def _name(text):
    return re.sub(r'[^a-z0-9가-힣]+','',_UNIT.sub('',text.casefold()))


def _label_matches(label, text):
    words=re.findall(r'[a-zA-Z0-9.]+|[가-힣]+',_BASE_LABEL.sub('기준',_UNIT.sub('',label)))
    if not words or len(_name(label))<2:
        return ()
    pattern=(r'(?<![a-zA-Z0-9가-힣])'+r'[\s·-]*'.join(map(re.escape,words))
             +r'(?='+_PARTICLE+r'?(?![a-zA-Z0-9가-힣]))')
    return re.finditer(pattern,text,re.I)


def _options(result, source):
    from clicomap.reporting.report_input_record import lookup_rows
    from .conversation_parse import LABELS
    from .structured_retry import _profile

    fields=result['adapter_request']['fields']
    profiles={}
    for field in _profile(result['kind'],fields):
        for label in (field.label,LABELS.get(field.key,field.label)):
            profiles.setdefault(_name(label),{})[field.key]=field
    proofs={(row['key'],_name(row['label'])):row for row in (source or {}).get('confirmed_inputs',())}
    entries=[]
    extra=lookup_rows(result)
    extra_labels={row['label'] for row in extra}
    extra_labels.update(row['alias'] for row in extra if row.get('alias'))
    visible=[*extra,*(row for row in result['inputs'] if row['label'] not in extra_labels)]
    for row in visible:
        label=row['label']
        name=_name(label)
        matches=profiles.get(name,{})
        applied_field=row.get('applied_field')
        if applied_field and applied_field in fields:
            exact=[item for item in proofs.values() if item['key']==applied_field and item['value']==fields[applied_field]]
        else:
            alternatives=[item for item in proofs.values() if _name(item['label'])==name or item['key'] in matches]
            exact=[item for item in alternatives if item['value']==row['value']]
        proof=exact[0] if len(exact)==1 else None
        names={label,*(field.label for field in matches.values()),
               *(alias for field in matches.values() for alias in field.aliases)}
        if alias:=row.get('alias'):
            names.add(alias)
        unit=row.get('unit')
        if not unit and len(matches)==1:
            found=_UNIT.search(next(iter(matches.values())).label)
            unit=found[0].strip()[1:-1] if found else ''
        entries.append((row,names,proof,unit))
    return entries


def _select_rows(entries, text):
    wording=_BASE_LABEL.sub('기준',text)
    spans={}
    for idx,(row,names,_,_) in enumerate(entries):
        short=_UNIT.sub('',row['label']).split()
        for alias in names | set(short[-1:]):
            for match in _label_matches(alias,wording):
                spans.setdefault(match.span(),set()).add(idx)
    picked=set()
    ambiguous=set()
    visible=[span for span in sorted(spans) if not any(a<=span[0] and span[1]<=b and (a,b)!=span for a,b in spans)]
    previous_end=0
    for start,end in visible:
        scope=spans[start,end]
        context=wording[max(previous_end,start-32):start]
        if len(scope)>1 and not _SHARED.search(context):
            qualifiers={}
            for idx in scope:
                parts=entries[idx][0]['label'].split()
                if len(parts)>1:
                    for match in _label_matches(parts[0],context):
                        qualifiers.setdefault(match.start(),set()).add(idx)
            if qualifiers:
                scope=qualifiers[max(qualifiers)]
        if len(scope)>1 and not _SELECT_ALL.search(text):
            ambiguous.update(scope)
        else:
            picked.update(scope)
        previous_end=max(previous_end,end)
    return sorted(picked),sorted(ambiguous)


def _inquiry(text):
    kind=question_kind(text)
    if kind in ('source','quote'):
        return kind
    if not _EDIT.search(text) and (_DOCUMENT_BASIS.search(text) or _RETROSPECTIVE.search(text)):
        return 'source'
    return None


def _record(state, text):
    references={int(match[1] or match[2]) for match in RECORD.finditer(text)}
    if references:
        return find_record(state,next(iter(references))) if len(references)==1 else None
    if not _CURRENT.search(text):
        if anchor:=(state.get('extraction') or {}).get('saved_result_view'):
            found=find_record(state,anchor['revision'])
            if found and found[1]['seal']==anchor['seal']:
                return found
    if found:=find_record(state):
        return found
    if held:=suspended_calculation(state):
        return held['revision'],held['result']
    return None


def _render(entry, kind):
    from clicomap.reporting.worked_model import _n

    row,_,proof,unit=entry
    value=row['value']
    shown=(_n(value,8) if type(value) in (int,float) else _plain(value)) if value is not None else '미입력'
    suffix=' '+_plain(unit) if unit and value is not None else ''
    details=[]
    if basis:=row.get('basis'):
        details.append(_plain(basis))
    citation=None
    if source:=row.get('source'):
        link=_SOURCE_LINK.search(source)
        citation='[자료 원문]('+link[0]+')' if link else None
        description=_SOURCE_LINK.sub('',source).strip(' ·')
        if description and description!=basis:
            details.append(_plain(description))
    if row.get('report_differs') and proof:
        details.append(_original_text(proof))
    elif kind=='quote' and not row.get('selected_report') and (proof or not citation):
        details.append(_original_text(proof))
    if citation:
        details.append(citation)
    return f'- **{_plain(row["label"])}** {shown}{suffix}'+(' · '+' · '.join(details) if details else '')


def lookup(state, text, *, config=None, regions=()):
    """Return a read-only reply and, when present, the independently requested edit."""
    from .emission_review_question import _followup_parts
    from .region_intake import resolve
    from clicomap.reporting.emission_review import supports

    if not state or _NEW_TOPIC.search(text):
        return None
    parts=[part for part,held in _followup_parts(text) if not held]
    queries=[(part,kind) for part in parts if (kind:=_inquiry(part))]
    if not queries:
        return None
    edits=[part for part in parts if all(part!=query for query,_ in queries)]
    if edits and not all(_EDIT.search(part) for part in edits):
        return None
    edit='\n'.join(edits) or None
    record=_record(state,text)
    if not record:
        if RECORD.search(text) and _ANCHOR.search(text):
            return retain_turn(state,text,'입력 근거를 확인할 계산 기록 번호를 하나 알려주세요.'),None
        return None
    revision,result=record
    if supports(result) or not result.get('adapter_request') or not result.get('inputs'):
        return None
    recorded=result['adapter_request']['fields']
    place,_=resolve(' '.join(part for part,_ in queries),regions)
    if place and recorded.get('region') and place!=recorded['region']:
        return retain_turn(state,text,'다른 지역의 계산 기록입니다. 요청하신 지역의 계산 기록을 선택해 주세요.'),None
    if result.get('seal')!=fingerprint({key:value for key,value in result.items() if key!='seal'}):
        return retain_turn(state,text,'저장된 계산 기록의 무결성을 확인할 수 없습니다.'),None
    source=calculation_source(state,result,revision=revision)
    entries=_options(result,source)
    selections={}
    ambiguity=set()
    for query,kind in queries:
        matched,unclear=_select_rows(entries,query)
        if not (matched or unclear) and _ANCHOR.search(query):
            previous=state.get('input_evidence') or {}
            if previous.get('seal')==result['seal'] and previous.get('revision')==revision:
                matched=[idx for idx,(row,*_) in enumerate(entries) if row['label'] in previous['labels']]
        ambiguity.update(unclear)
        for idx in matched:
            if idx not in selections or kind=='quote':
                selections[idx]=kind
    if not selections and not ambiguity and not any(_ANCHOR.search(part) for part,_ in queries):
        return None
    reply=retain_turn(state,text,'')
    if not selections and not ambiguity:
        reply['messages'][-1]['content']='근거를 확인할 입력 항목을 알려주세요. 계산 기록에 적힌 항목 이름으로 물어볼 수 있어요.'
        return reply,edit
    if ambiguity:
        labels=list(dict.fromkeys(entries[idx][0]['label'] for idx in sorted(ambiguity)))
        reply['messages'][-1]['content']='어느 입력의 근거를 확인할까요? '+', '.join(map(_plain,labels[:6]))
        return reply,edit
    labels=list(dict.fromkeys(entries[idx][0]['label'] for idx in selections))
    reply['input_evidence']=dict(revision=revision,seal=result['seal'],labels=labels)
    reply['extraction']['saved_result_view']=dict(revision=revision,seal=result['seal'])
    body='**계산 기록 #'+str(revision)+'의 입력 근거**\n'+'\n'.join(_render(entries[idx],kind) for idx,kind in selections.items())
    if config is not None:
        candidates=[dict(key='record_input_lookup',label='저장 기록에서 조회할 입력 항목',value=labels,quote='\n'.join(part for part,_ in queries))]
        evidence=candidates[0]['quote']
        try:
            select(evidence,candidates,'이번 요청에서 확인할 입력 항목을 대조합니다. 계산 조건을 바꾸거나 값을 생성하지 마세요.',config)
        except ProviderError as error:
            reply['interpreter']='local_fallback'
            reply['extraction'].update(interpreter='local_fallback',failure_code=error.code)
            body='AI 확인을 완료하지 못해 기록에 표시된 입력을 기준으로 안내합니다.\n\n'+body
        else:
            reply['interpreter']='compatible_llm'
            reply['extraction']['interpreter']='compatible_llm'
    reply['messages'][-1]['content']=body
    return reply,edit

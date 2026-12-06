"""Keep a farm's NH₃ record when a follow-up asks about outcomes beyond the site."""

import re

from clicomap.planning.documents import fingerprint

from .decision_context import declines_metric
from .emission_review_question import _followup_parts
from .policy_assessment_handoff import NEW_CASE
from .regional_iam_conversation import HEALTH_OUTCOME, PUBLIC_CASE, RESIDENT_CONCENTRATION
from .turn_scope import _remove_spans


_ROUTES = {'manure_storage','compost_control'}
_PARTICLES = r'PM\s*2\.5|초미세먼지|미세먼지'
_REQUEST = re.compile(r'어떻|얼마|환산|알려|보여|봐\s*(?:줘|주)|계산|추정|평가|궁금|될까|있을까|보고\s*싶|낮아|줄어|영향')
_ELIDED_QUESTION = re.compile(r'(?:^|(?<=\s))(?:얼마나|어떻게|어느\s*정도|몇\s*퍼센트)')
_ENDPOINTS = {
    'air': re.compile(rf'(?:{_PARTICLES})(?:\s*(?:의|대기|주민))?\s*(?:농도|노출)'
                      rf'|(?:{_PARTICLES})(?=.{{0,45}}(?:환산|변환|이어지))'
                      r'|(?:주변|인근|지역|마을)\s*(?:주민\s*)?(?:대기\s*)?농도|대기\s*화학'
                      r'|(?:주민의?|인구\s*가중)\s*(?:노출|농도)|'+RESIDENT_CONCENTRATION,re.I),
    'health': re.compile(HEALTH_OUTCOME+r'|건강\s*효과|주민\s*건강',re.I),
    'odor': re.compile(r'악취|냄새'),
}
_HOLD_OR_SKIP = re.compile(r'^\s*(?:는|은|을|를|이|가|도)?\s*(?:말고|빼고|제외|그대로|기존대로|유지하)')
_SOURCE_MEASUREMENT = re.compile(r'(?:세정\s*탑|덕트|배출구|굴뚝).{0,25}(?:입구|출구|농도|풍량)'
                                 r'|(?:입구|출구|덕트).{0,20}(?:질량률|측정)|mg\s*/\s*m[³3]',re.I)
_NEEDED = {
    'air': ('주변 농도·노출', '배출원 위치와 시간대별 배출량, 기상·배경농도를 맞춘 시행·미시행 대기모의가 필요합니다.'),
    'health': ('건강편익', '주민의 농도·노출 변화에 대상 인구, 기저 발생률, 농도–반응 함수를 연결해야 합니다.'),
    'odor': ('주변 악취', '개선 전후 복합악취 측정, 측정 위치와 풍향·풍속이 필요합니다.'),
}


def _input_span(state, phrase, regions):
    if not phrase.strip():
        return None
    from .dialogue_updates import _LITERAL_LINK, _operands, literal_correction

    if link := _LITERAL_LINK.search(phrase):
        tail = _ELIDED_QUESTION.search(phrase,link.end())
        edited_phrase = phrase[:tail.start()] if tail else phrase
        if edit := literal_correction(edited_phrase,_operands(state,regions),embedded=True):
            start = phrase.index(edit.quote)
            return start,start+len(edit.quote)
    if state['route']=='manure_storage':
        from .manure_storage_intake import extract
    else:
        from .compost_control_intake import extract
    try:
        proposals = extract(phrase,None,state['fields'],infer_purpose=False)
    except ValueError:
        return 0,len(phrase)  # Let the existing intake ask which conflicting value applies.
    start = min((phrase.index(item['quote']) for item in proposals.values() if item['quote'] in phrase),default=None)
    return (start,len(phrase)) if start is not None else None


def split_request(state, text, regions=()):
    """Isolate outcome clauses while preserving the exact words of any input edits."""
    if state.get('route') not in _ROUTES or NEW_CASE.search(text) or re.search(PUBLIC_CASE,text,re.I):
        return None
    cursor = 0
    excluded = []
    endpoints = set()
    clauses = list(_followup_parts(text))
    for index,(part,held) in enumerate(clauses):
        first = text.index(part,cursor)
        cursor = first+len(part)
        ellipsis = (part.endswith('면') and index+1<len(clauses)
                    and _ELIDED_QUESTION.match(clauses[index+1][0]))
        if held or not (ellipsis or _REQUEST.search(part) or '?' in text[cursor:cursor+1]):
            continue
        found = [
            (key,match.start()) for key,pattern in _ENDPOINTS.items() for match in pattern.finditer(part)
            if not (declines_metric(part,match.end()) or _HOLD_OR_SKIP.match(part[match.end():]))
            and (key!='odor' or not _SOURCE_MEASUREMENT.search(part))
        ]
        if found:
            cutoff = min(index for _,index in found)
            if before := _input_span(state,part[:cutoff],regions):
                excluded.append((first+before[1],cursor))
            elif (source := _input_span(state,part,regions)) and source[0]>cutoff:
                excluded.append((first,first+source[0]))
                tail=min((start for _,start in found if start>source[0]),default=source[1])
                excluded.append((first+min(tail,source[1]),cursor))
            else:
                excluded.append((first,cursor))
            if ellipsis:
                tail = clauses[index+1][0]
                tail_start = text.index(tail,cursor)
                excluded.append((tail_start,tail_start+len(tail)))
            endpoints.update(key for key,_ in found)
    if endpoints:
        return _remove_spans(text,excluded),endpoints
    return None


def recorded_mass(state):
    result = state.get('result') or {}
    if result.get('kind') not in _ROUTES or result['kind']!=state.get('route'):
        return ''
    try:
        if result.get('seal')!=fingerprint({key:value for key,value in result.items() if key!='seal'}):
            return ''
    except (TypeError, ValueError):
        return ''
    work = result['document']['trace']
    scope = result['adapter_request']['fields'].get('region_name')
    prefix = f'{scope} 계산 기록' if scope else '현재 계산 기록'
    if result['kind']=='manure_storage':
        arm = work.get('arms',{}).get('days_b',{})
        if 'reduction' in arm:
            return f'{prefix}에서 {arm["days"]}일 반출 조건의 덮개 감축 추정은 **{arm["reduction"]:,.2f} kg NH₃/년**입니다.'
        if 'total' in work:
            return f'{prefix}의 축사·저장조·운반 배출 합계 추정은 **{work["total"]:,.2f} kg NH₃/년**입니다.'
    else:
        duct = work['duct']
        if 'facility_kg' in duct:
            return f'{prefix}의 시설 전체 감축 추정은 **{duct["facility_kg"]:,.2f} kg NH₃/월**입니다.'
        if 'duct_kg' in duct:
            return f'{prefix}의 세정탑 감축 추정은 **{duct["duct_kg"]:,.2f} kg NH₃/월**입니다.'
    return ''


def notice(endpoints):
    rows = '\n'.join(f'- **{label}** · {detail}' for key,(label,detail) in _NEEDED.items() if key in endpoints)
    return ('이 사업의 현재 계산은 직접 NH₃ 배출 범위입니다. 요청하신 효과를 산정하려면 다음 자료가 필요합니다.\n\n'
            +rows)

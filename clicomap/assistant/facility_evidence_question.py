"""Guide facility comparisons from source identity to a monthly calculation."""

from copy import deepcopy
import re

from clicomap.reporting.facility_evidence import KIND, build, empty

from .conversation_state import archive_result, result_revision
from .facility_evidence_intake import BASIS, FACTOR, IDENTITY, LOAD, MONTH, MONTH_ONLY, OBSERVED_ONLY, PERIOD, parse
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


SITE = re.compile(r'시설|배출구|굴뚝|설비|업체\s*설명')
DESIGN = re.compile(r'설계\s*(?:기준|계수|감축|값|조건|자료)|업체\s*(?:설명|사양)')
OBSERVED = re.compile(r'실측|현장\s*(?:관측|변화|측정)|지자체\s*관측')
NEW = re.compile(r'새\s*(?:질문|대화)|처음부터')
TOPICS = (
    ('match',re.compile(r'(?:두\s*(?:출처|자료).{0,30})?(?:시설|배출구|공정|처리량).{0,28}(?:같은지|동일한지|일치하는지)')),
    ('estimate',re.compile(r'설계\s*(?:기준|값|계수|참고값).{0,36}(?:적용하면|추정|적용해)|추정\s*범위')),
    ('missing',re.compile(r'실측이?\s*(?:없|빠진).{0,12}(?:달|월)|미관측\s*(?:월|달)|결측\s*(?:달|월)')),
    ('impact',re.compile(r'조건부\s*(?:감축|배출)|현장\s*변화.{0,15}(?:차이|표)')),
    ('separate',re.compile(r'각각\s*(?:계산|보기)|구분해|나란히')),
)


def try_respond(previous,text,resources,*,config=None):
    from .conversation import new_state

    previous = previous or {}
    active = previous.get('route')==KIND and not NEW.search(text)
    opening = SITE.search(text) and DESIGN.search(text) and OBSERVED.search(text)
    if not (opening or active):
        return None
    topical = next(((name,match[0]) for name,pattern in TOPICS if (match:=pattern.search(text))),None)
    regions = resources.get('regions',[])
    code,issue = resolve(text,regions)
    update = MONTH_ONLY.fullmatch(text) or any(pattern.search(text) for pattern in (PERIOD,IDENTITY,BASIS,FACTOR,LOAD,MONTH,OBSERVED_ONLY))
    if active and not (opening or topical or update or code and is_region_reply(text,code,regions)):
        from .extraction_grounding import ALIASES
        if not any(re.fullmatch(pattern+r'\s*(?:입니다|이에요|이요)?[.!]?',text,re.I) for pattern in ALIASES.values()):
            return None

    old = deepcopy(previous or new_state())
    revision = result_revision(old)
    archive_result(old)
    base = deepcopy(old['fields']) if active else empty()
    state = new_state()
    state.update(route=KIND,fields=deepcopy(base),revision=old['revision']+1,history=old['history'],
                 question=((old['question']+'\n' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(message,pending=False):
        if pending:
            state['clarification']=dict(prompt=message,choices=[],reason='시설·공정·월별 범위가 확인된 값만 비교합니다.')
            state['view_request']='대화'
            if last:=previous.get('result'):
                state.update(result=last,result_revision=revision)
        state['messages'].append(dict(role='assistant',content=message))
        return state

    if issue:
        return reply(str(issue),True)
    if code:
        name = next(row['name'] for row in regions if row['code']==code)
        if base['region'] not in (None,name):
            base = empty()
        base['region'] = name
    try:
        fields,items = parse(text,base)
        if code:
            items.append(dict(key='region',value=name,quote=text,label='검토 지역'))
        if topical:
            fields['intent'],quote = topical
            items.append(dict(key='question_focus',value=fields['intent'],quote=quote,label='확인할 설계·실측 조건'))
        elif opening and not items:
            items.append(dict(key='question_focus',value=fields['intent'],quote=DESIGN.search(text)[0],label='설계와 실측을 각각 비교'))
        if config is not None and items:
            approved = select(text,items,'설비의 설계·현장 실측과 값을 구분하세요. 각 전후 배출량, 처리량, 월과 설계 감축계수 범위를 원문대로 확인합니다. 계산하거나 비어 있는 값을 만들지 마세요.',config)
            values = {row['key']:row['value'] for row in approved}
            state['interpreter']='compatible_llm'
            state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                reason='산정 역할과 단위·월을 원문에서 확인') for row in approved])
        result = build(fields,state['question'])
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('이번 입력의 설계 조건이나 실측 수치를 확인하지 못했습니다. 바꾸려는 항목을 단위와 함께 다시 알려주세요.',True)
    except ValueError as error:
        return reply(str(error),True)
    state.update(fields=fields,result=result,result_revision=state['revision'])
    return reply(result['summary'])

"""Keep a facility's data sources and a proposed hours change in the same review."""

from copy import deepcopy
import re

from clicomap.reporting.industrial_provenance import KIND, build

from .conversation_state import archive_result
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .industrial_reference_question import SPECIES, _facilities
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


INDUSTRY=re.compile(r'집진기|집진\s*(?:장치|시설)|공장.{0,12}집진|굴뚝')
REVIEW=re.compile(r'모델.{0,6}적용\s*범위|보고서.{0,16}적용\s*범위|가동시간.{0,28}배출계수|현장.{0,14}대용값|근거.{0,15}아직\s*확인|원자료\s*링크')
HOUR_WORD=r'(?:연간?\s*)?가동\s*시간\s*(?:은|는|을|만|:)?'
PAIR=re.compile(rf'{HOUR_WORD}\s*(?P<before>{NUM})\s*(?:시간)?\s*(?:에서|→|대비)\s*(?P<after>{NUM})\s*시간')
SINGLE=re.compile(rf'(?:{HOUR_WORD}|연간?\s*)\s*(?P<value>{NUM})\s*시간')
HOURS_ONLY=re.compile(rf'^\s*(?P<value>{NUM})\s*시간(?:으로|입니다|이요|요)?[.!]?\s*$')
COST=re.compile(rf'총\s*설치비\s*(?:은|는|를|을|:)?\s*(?P<value>{MONEY_NUM})\s*원')
YEARS=re.compile(rf'(?<![\d,.])(?P<value>{NUM})\s*년\s*(?:동안|간|으로|평가)|평가기간\s*(?:은|는|:)?\s*(?P<period>{NUM})\s*년')
PUBLIC=re.compile(r'(?:공개|보고서|KEI)\s*(?:비교\s*)?(?:참고\s*값|대용\s*값|표본)(?:으로|을\s*사용|을\s*적용|\s*사용|\s*적용)',re.I)
AVERAGE=re.compile(r'(?:보고서|공개|표본)(?:의)?\s*(?:표본\s*)?평균\s*(?:총\s*)?설치비')
ANNUAL=re.compile(r'연간\s*(?:기준|가동\s*시간)|각각\s*연간|연\s*(?=\d)|연간\s*\d')
LINKS=re.compile(r'원자료\s*링크.{0,18}(?:먼저|만|보여|있)|링크가\s*있는\s*값')
SITE_ONLY=re.compile(r'(?:현장\s*)?(?:실측|측정)(?:값|자료)?만|대용\s*값.{0,12}(?:말고|사용하지|쓰지|빼|제외)|공개\s*참고\s*값.{0,8}(?:빼|제외)')
FOLLOWS=re.compile(r'가동\s*시간|총\s*설치비|평가기간|연간\s*기준|집진|관측치|실측|대용값|근거|원자료|보고서|배출계수|절대\s*감축|PM\s*(?:2[.]5|10)|총\s*먼지|\b(?:TSP|NOx|SOx|THC)\b',re.I)


def _changes(text,fields,regions):
    updates=[]

    def add(key,value,label,quote):
        updates.append(dict(key=key,value=value,label=label,quote=quote))

    code,issue=resolve(text,regions)
    if issue:
        raise ValueError(str(issue))
    if code:
        place=next(row['name'] for row in regions if row['code']==code)
        add('region',dict(code=code,name=place),'사업장 지역',text)
    facilities=_facilities(text)
    if len(facilities)>1:
        raise ValueError('같은 시설의 시간만 비교합니다. 한 설비 종류를 골라주세요.')
    if facilities:
        add('facility',facilities[0],'비교시설',text)
    pollutants=[(key,match[0]) for key,pattern in {**SPECIES,'TSP':r'\bTSP\b|총\s*먼지'}.items()
                if (match:=re.search(pattern,text,re.I)) and not re.match(NEG,text[match.end():])]
    if len(pollutants)>1:
        raise ValueError('가동시간 비교에서 검토할 직접 배출 물질을 하나 지정해 주세요.')
    if pollutants:
        name,quote=pollutants[0]
        add('species',name,'직접 배출 물질',quote)
    pairs=list(PAIR.finditer(text))
    if len(pairs)>1:
        raise ValueError('기준과 변경의 가동시간을 각각 하나로 알려주세요.')
    if pairs:
        pair=pairs[0]
        if re.match(NEG,text[pair.end():]):
            raise ValueError('가동시간을 적용할지 유지할지 알려주세요.')
        for key,part,label in (('old_hours','before','기준 가동시간'),('new_hours','after','변경 가동시간')):
            add(key,number_value(pair[part]),label,pair[0])
    elif (hours:=list(SINGLE.finditer(text)) or ([bare] if (bare:=HOURS_ONLY.fullmatch(text)) else [])):
        if len(hours)!=1 or re.match(NEG,text[hours[0].end():]):
            raise ValueError('적용할 가동시간 값 하나를 알려주세요.')
        match=hours[0]
        old_requested=re.search(r'기준|기존',text[max(0,match.start()-6):match.start()])
        key='old_hours' if old_requested or ('old_hours' not in fields and 'new_hours' in fields and match.re is HOURS_ONLY) else 'new_hours'
        add(key,number_value(match['value']),'기준 가동시간' if key=='old_hours' else '변경 가동시간',match[0])
    if match:=ANNUAL.search(text):
        if re.search(r'아닌|아니|말고|제외',text[match.end():match.end()+10]):
            raise ValueError('연간 시간인지 특정 기간의 합계인지 알려주세요.')
        add('annual',True,'연간 단위',match[0])
    if match:=SITE_ONLY.search(text):
        add('reference',False,'공개 대용값 제외',match[0])
    elif match:=PUBLIC.search(text):
        add('reference',not bool(re.search(r'말고|제외|사용하지|빼고',text[match.start():match.end()+17])),'공개 대용값 적용',match[0])
    costs=list(COST.finditer(text))
    if len(costs)>1 or costs and AVERAGE.search(text):
        raise ValueError('적용할 총설치비를 사용자 금액 또는 보고서 표본 평균 중 하나로 정해 주세요.')
    if costs:
        match=costs[0]
        if re.match(NEG,text[match.end():]):
            raise ValueError('총설치비는 적용할 값 하나를 알려주세요.')
        add('cost',number_value(match['value']),'총설치비',match[0])
    if match:=AVERAGE.search(text):
        if re.match(NEG,text[match.end():]):
            raise ValueError('보고서 평균 대신 사용할 총설치비를 알려주세요.')
        add('average',True,'보고서 평균 총설치비 적용',match[0])
    periods=[match for match in YEARS.finditer(text) if number_value(match['value'] or match['period'])<1900]
    if len(periods)>1:
        raise ValueError('설치 후 평가기간을 한 가지로 알려주세요.')
    if periods:
        match=periods[0]
        if re.match(NEG,text[match.end():]):
            raise ValueError('평가기간은 적용할 값 하나를 알려주세요.')
        add('years',number_value(match['value'] or match['period']),'설치 후 평가기간',match[0])
    if match:=LINKS.search(text):
        add('linked',True,'출처 있는 값 먼저 표시',match[0])
    if not updates and (match:=REVIEW.search(text) or FOLLOWS.search(text)):
        add('view','evidence','근거 대조',match[0])
    return updates


def try_respond(previous,text,regions,*,config=None):
    from clicomap.reporting.industrial_load import MODE as LOAD_MODE

    fresh=bool(re.search(r'새\s*질문|처음부터',text))
    active=(previous or {}).get('route')==KIND and (previous or {}).get('fields',{}).get('mode')!=LOAD_MODE and not fresh
    opening=bool(INDUSTRY.search(text) and (REVIEW.search(text) or PAIR.search(text)))
    if not (opening or active and (FOLLOWS.search(text) or YEARS.search(text) or HOURS_ONLY.fullmatch(text))):
        if not active:
            return None
        code,_=resolve(text,regions)
        if not code or not is_region_reply(text,code,regions):
            return None
    if re.search(r'mg\s*/\s*(?:N?m[³3]|㎥)',text,re.I) and re.search(r'배출\s*량|감축\s*량',text):
        return None
    if not opening and re.search(r'도로\s*청소|차량|보일러|항만|밭|농경지',text):
        return None

    from .conversation import new_state

    old=deepcopy(previous or new_state())
    archive_result(old)
    state=new_state()
    state.update(route=KIND,revision=old['revision']+1,history=old['history'],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)],
                 question=((old['question']+'\n' if active else '')+text)[-4000:])
    baseline=deepcopy(old['fields']) if active else {}
    state['fields']=baseline

    def finish(note,prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='현장 자료와 공개 대용값을 구분해 적용합니다.')
            note+=' '+prompt
        state['messages'].append(dict(role='assistant',content=note.strip()))
        return state

    try:
        if re.search(r'시간당.{0,12}(?:효율|감축|배출).{0,12}(?:달라|변경|늘|줄)|(?:시간|년)\s*이상.{0,10}(?:달성|목표)',text):
            raise ValueError('시간당 저감이나 목표가 함께 바뀌면 가동시간만의 변화로 환산할 수 없습니다. 시간 구간별 전후 농도·유량과 가동시간을 알려주세요.')
        candidates=_changes(text,baseline,regions)
        patch={row['key']:row['value'] for row in candidates if row['key']!='view'}
        fields=deepcopy(baseline)
        if 'region'in patch and 'region'in fields and patch['region']!=fields['region']:
            fields={}
        if 'cost'in patch:
            fields.pop('average',None)
        if 'average'in patch:
            fields.pop('cost',None)
        if patch.get('reference') is False:
            if 'average'in patch:
                raise ValueError('현장 자료만 볼지, 보고서 평균으로 참고 계산할지 하나를 골라주세요.')
            fields.pop('average',None)
        if any(key in patch for key in ('old_hours','new_hours','reference','cost','years')):
            fields.pop('linked',None)
        fields.update(patch)
        for key,max_value,label in (('old_hours',8760,'기준 가동시간'),('new_hours',8760,'변경 가동시간'),
                                    ('cost',10**15,'총설치비'),('years',100,'평가기간')):
            if key in fields and not 0<fields[key]<=max_value:
                raise ValueError(f'{label}의 값과 단위를 확인해 주세요. 이번 변경을 적용하지 않았습니다.')
        approved=select(text,candidates,'집진기의 사용자 가동시간과 보고서 대용값 적용을 구분하고 현재 질문에 있는 입력만 확인하세요.',config) if config is not None and candidates else []
        result=build(fields,state['question'])
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return finish('이번 입력을 확인하지 못했습니다.','바꿀 값과 단위를 다시 알려주세요.')
    except ValueError as error:
        return finish('',str(error))
    state['fields']=fields
    state['result']=result
    if approved:
        values={row['key']:row['value'] for row in approved}
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문과 단위를 대조') for row in approved])
    prompt=None
    if fields.get('reference'):
        if not fields.get('facility'):
            prompt='공개 참고값을 적용할 설비 종류를 알려주세요. 예를 들어 여과집진입니다.'
        elif not all(key in fields for key in ('old_hours','new_hours')):
            prompt='비교할 기준과 변경의 연간 가동시간을 알려주세요.'
        elif not fields.get('annual'):
            prompt='두 값이 각각 연간 가동시간인가요? 맞으면 “연간 기준”이라고 알려주세요.'
        elif not fields.get('average') and 'cost' not in fields:
            prompt='총설치비를 알려주세요. 비교시설의 보고서 평균 설치비도 명시해 사용할 수 있습니다.'
        elif 'years' not in fields:
            prompt='설치 후 평가기간을 몇 년으로 볼까요?'
    return finish(result['summary'],prompt)

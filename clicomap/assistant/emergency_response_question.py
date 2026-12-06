"""Ground a high-pollution response budget, follow-up replay, and published notices."""
from copy import deepcopy
import re

from clicomap.planning.emergency_response import ACTIONS, HISTORY, PRIORITIES, THRESHOLD
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.emergency_response import KIND, build, evidence_for

from . import provider
from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, find_money, number_value
from .forecast_replay_actions import DAILY_LABEL, read_cost
from .forecast_review_intake import period
from .joint_day_budget import DAILY_COSTS, _won
from .novice_language import budget_range_issue, budget_reply, negative_budget_issue
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select


MEASURE = re.compile(r'(?P<traffic>(?:경유차|차량|노후차)\s*(?:(?:운행|통행)\s*)?(?:제한|규제))|'
                     r'(?P<industry>(?:공장|사업장)\s*(?:가동|운영|조업)\s*(?:조정|제한|단축))')
FOCUS = re.compile(r'고농도.{0,7}(?:예보|대응)|비상\s*저감\s*조치')
PLAN = re.compile(r'(?:동시|같이|함께|둘\s*다).{0,16}(?:며칠|몇\s*일)|예산상\s*시행\s*일수')
REPLAY = re.compile(r'하루\s*(?:최대\s*)?한\s*(?:가지\s*)?조치|하루에\s*하나|미탐|오탐|보관\s*점예측|예보\s*모의')
HISTORICAL = re.compile(r'실제\s*(?:공식\s*)?발령|발령\s*(?:공고|내역|기록)')
CRITERION = re.compile(r'(?<![-−.\d])([-−]?\d+(?:\.\d+)?)\s*(?:㎍/㎥|(?:[µμu]g)\s*/\s*m(?:3|³))\s*(?:를|을)?\s*(초과|이상|넘(?:으면|는|을\s*때)|미만|이하)')
EXIT = re.compile(r'새\s*질문|처음부터|다른\s*정책|설치비|감축량|건강\s*편익|확률')
CONFIRM = re.compile(r'두\s*조치\s*비용은\s*둘\s*다\s*(?:실제\s*)?하루당\s*지출\s*가정입니다[.!]?')


def _conditions(text, mode, fields, proposals, pending):
    def put(key,value,quote,label):
        if key in proposals and proposals[key]['value']!=value:
            raise ValueError(label+'에 적용할 값을 하나로 알려주세요.')
        proposals[key] = dict(key=key,value=value,quote=quote,label=label)

    if mode != 'history':
        mentions = list(MEASURE.finditer(text))
        if (each:=DAILY_COSTS.search(text)) and set(m.lastgroup for m in mentions if m.start()<each.start())==set(ACTIONS):
            order = list(dict.fromkeys(m.lastgroup for m in mentions if m.start()<each.start()))
            for key,raw in zip(order,each.groups(),strict=True):
                put(key,_won(number_value(raw)),each[0],RESPONSE_ACTIONS[key]+' 하루 비용')
        else:
            for i,match in enumerate(mentions):
                end = mentions[i+1].start() if i+1<len(mentions) else len(text)
                value,issue = read_cost(text[match.end():end],DAILY_LABEL)
                if issue: raise ValueError(issue)
                if value is not None:
                    put(match.lastgroup,_won(value),text[match.start():end].strip(),RESPONSE_ACTIONS[match.lastgroup]+' 하루 비용')
                suffix = re.split(r'[.,;!?\n]',text[match.end():end],maxsplit=1)[0]
                if re.match(r'\s*(?:은|는|을|를|이|가)?\s*(?:우선|먼저)',suffix) and not re.search(r'말고|아니|제외',suffix):
                    put('priority',match.lastgroup,text[match.start():match.end()+len(suffix)].strip(),'하루 한 조치 우선순위')
        if issue:=budget_range_issue(text) or negative_budget_issue(text):
            raise ValueError(str(issue))
        if re.search(r'예산\s*(?:은|만|을|상한)?\s*'+MONEY_NUM,text):
            if (budget:=find_money(text,'예산')) is not None:
                put('budget',_won(budget*1e6,allow_zero=True),text,'총예산 상한')
        elif (amount:=budget_reply(text)) is not None:
            if pending==('budget',):
                put('budget',_won(amount*1e6,allow_zero=True),text,'총예산 상한')
            elif len(pending)==1 and pending[0] in ACTIONS:
                put(pending[0],_won(amount*1e6),text,RESPONSE_ACTIONS[pending[0]]+' 하루 비용')
            elif set(pending)==set(ACTIONS):
                raise ValueError('어느 조치의 하루 비용인지 이름과 함께 알려주세요.')
    if mode=='replay':
        if re.search(r'(?:예측|예보|범위|구간)\s*(?:의\s*)?(?:상한|하한)|이틀\s*전\s*관측',text):
            raise ValueError('이 운영안 비교는 전날 관측까지 사용한 보관 점예측 기준입니다. 점예측으로 비교할 조건을 알려주세요.')
        window,issue = period(text,fields.get('window'))
        if issue: raise ValueError(issue)
        if window: put('window',list(window),text,'보관 예측 평가 기간')
        if pending==('priority',) and (match:=re.fullmatch(r'(차량|경유차|공장|사업장)(?:부터|\s*(?:먼저|우선))?[.!]?',text)):
            put('priority','traffic' if match[1] in ('차량','경유차') else 'industry',text,'하루 한 조치 우선순위')
        for match in CRITERION.finditer(text):
            threshold = float(match[1].replace('−','-'))
            if match[2] in ('미만','이하') or not 0<=threshold<=1000:
                raise ValueError('고농도 기준은 0~1,000㎍/㎥의 초과 또는 이상으로 알려주세요.')
            if re.search(r'^\s*(?:이|가)?\s*(?:아니|말고|제외)',text[match.end():]):
                raise ValueError('적용할 농도 기준과 비교 방향을 알려주세요.')
            put('criterion',dict(threshold=threshold,operator='ge' if match[2]=='이상' else 'gt'),match[0],
                '점예측·관측 비교 농도 기준')
    if CONFIRM.fullmatch(text):
        put('costs_confirmed',True,text,'하루 비용은 시나리오 가정')


def _next(fields):
    mode = fields['mode']
    if mode=='history': return (), '', []
    if 'place' not in fields: return ('place',),'어느 시군구에서 두 조치를 검토할까요?',[]
    if 'budget' not in fields: return ('budget',),'두 조치가 함께 쓰는 총예산을 알려주세요.',[]
    if missing:=tuple(key for key in ACTIONS if key not in fields.get('costs',{})):
        return missing,' · '.join(RESPONSE_ACTIONS[key] for key in missing)+'의 하루 지출 가정을 알려주세요.',[]
    if mode=='plan': return (), '', []
    if 'window' not in fields:
        return ('window',),'보관 예측으로 비교할 시작일과 종료일을 알려주세요.',[HISTORY] if fields['place'].get('code')=='31140' else []
    if 'criterion' not in fields:
        return ('criterion',),'점예측과 관측에 공통으로 적용할 농도 기준을 알려주세요.',[THRESHOLD]
    if 'priority' not in fields:
        return ('priority',),'같은 날 두 조치가 기준을 넘으면 하루 한 조치안에서 무엇을 먼저 시행할까요?',list(PRIORITIES.values())
    return (), '', []


def try_respond(previous, text, regions, *, config=None):
    active = (previous or {}).get('route')==KIND
    measures = {m.lastgroup for m in MEASURE.finditer(text)}
    opening = FOCUS.search(text) if measures==set(ACTIONS) else None
    if EXIT.search(text) or not (active or opening and regions and (PLAN.search(text) or REPLAY.search(text) or HISTORICAL.search(text))):
        return None
    old = previous or {}
    before = deepcopy(old['fields']) if active else {'mode':'plan'}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    place,place_quote,issue = _place(text,regions)
    region_reply = place and place.get('code') and is_region_reply(text,place['code'],regions)
    if not (opening or region_reply or re.search(r'(?:대상\s*)?지역(?:은|을)\s',text)):
        place,place_quote,issue = None,None,None
    transition = None
    if text==HISTORY or (opening or active) and (match:=HISTORICAL.search(text)) and not REPLAY.search(text):
        mode,transition = 'history',text if text==HISTORY else match[0]
    elif match:=REPLAY.search(text):
        mode,transition = 'replay',match[0]
    elif match:=PLAN.search(text):
        mode,transition = 'plan',match[0]
    else:
        mode = before['mode']

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=before,question=question,revision=saved['revision']+1,
                 history=saved['history'],messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt='',choices=()):
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin='model_missing_input')
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='공고, 관측과 예측 모의의 범위를 확인합니다.')
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt,keys=('conditions',)):
        if old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',keys,prompt)

    try:
        if issue: return hold(str(issue),('place',))
        if mode=='history' and (date_range:=period(text)[0]) and date_range not in (
                ('2023-01-06','2023-01-07'),('2023-01-06','2023-01-06'),('2023-01-07','2023-01-07')):
            return hold('연결한 울산 공고는 2023년 1월 6일과 7일 두 건입니다. 요청한 기간의 발령 여부는 확인할 자료가 필요합니다.',
                        ('history',))
        proposals = {}
        if transition: proposals['mode'] = dict(key='mode',value=mode,quote=transition,label='검토 방식')
        if place: proposals['place'] = dict(key='place',value=place,quote=place_quote,label='대상 지역')
        _conditions(text,mode,before,proposals,pending)
        if not proposals: return None
        updates = {key:row['value'] for key,row in proposals.items()}
        fields = deepcopy(before)
        if place and fields.get('place') not in (None,place):
            fields = {}
        fields.update({key:value for key,value in updates.items() if key not in ACTIONS},mode=mode)
        costs = {key:updates[key] for key in ACTIONS if key in updates}
        if costs: fields['costs'] = {**fields.get('costs',{}),**costs}
        accepted = select(text,list(proposals.values()),
            '고농도 대응의 조치와 하루 비용, 공통 예산, 기간, 평가 기준, 우선순위, 공개 공고 조회 의도를 확인하세요. '
            '하루 비용과 총예산은 서로 다른 값입니다.',config) if config is not None else []
        result = build(fields,question,evidence_for(fields))
    except provider.ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 모두 확인하지 못했습니다. 바꿀 조건과 단위를 다시 알려주세요.',tuple(proposals) or ('conditions',))
    except ValueError as error:
        return hold(str(error))
    state.update(result=result,fields=fields)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문에서 적용 항목 확인') for row in accepted])
    return finish(result['summary'],*_next(fields))

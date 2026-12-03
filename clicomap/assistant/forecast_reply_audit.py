"""Connect questions about external forecast replies to a saved comparison."""

from copy import deepcopy
import re

from clicomap.reporting.forecast_reply_audit import KIND, build

from .conversation_state import archive_result, result_revision
from .forecast_review_intake import OTHER_SPECIES, period
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


EXTERNAL = re.compile(r'외부\s*(?:AI|LLM|모형|모델|서비스)|다른\s*(?:AI|LLM)|Chat\s*GPT|Claude|챗\s*GPT|클로드',re.I)
PREDICTION = re.compile(r'대기질|예측|예보|전망|PM\s*2[.]5|초미세먼지|관측\s*원장',re.I)
ARCHIVE = re.compile(r'(?:보관|실제\s*받은|저장)\s*(?:비교|실험|응답|답안)')
RESET = re.compile(r'새\s*(?:질문|대화)|처음부터')
DATE = re.compile(r'(?<!\d)(?:20\d{2}\s*년|20\d{2}[-./]\d|\d{1,2}\s*월)')
TARGET_DATE = re.compile(r'대상\s*일|예측\s*(?:날짜|기간)|관측\s*(?:일|기간)')
CLAUDE = re.compile(r'Claude|클로드',re.I)
ALL_CASES = re.compile(r'전체\s*(?:보관\s*)?(?:실험|문항|6\s*지역)|6\s*(?:개\s*)?지역\s*전체|24\s*(?:개\s*)?문항\s*전체')
TOPICS = (
    ('missing',re.compile(r'결측|빠진\s*(?:날|답안)|미응답|답변이\s*없|자료(?:가)?\s*없(?:는|어)|0\s*으로\s*처리|답변을?\s*생성하지\s*않')),
    ('proof',re.compile(r'오차|채점|절대\s*편향|실행\s*(?:했|여부)|모형을?\s*실행|답안\s*출처')),
    ('timing',re.compile(r'(?:답변|응답|수집|전송|발표|실행)\s*(?:시각|시간)|실제\s*관측\s*원장')),
    ('alignment',re.compile(r'같은\s*(?:지역|날짜|대상일|단위|조건)|동일\s*(?:지역|날짜|대상일|단위|조건)|두\s*답(?:안|변).{0,38}비교|대상일.{0,10}단위')),
)


def try_respond(previous, text, resources, *, config=None):
    from .conversation import new_state

    previous = previous or {}
    active = previous.get('route')==KIND and not RESET.search(text)
    context = previous.get('fields',{}) if active else {}
    if not active and not (EXTERNAL.search(text) and (PREDICTION.search(text) or ARCHIVE.search(text))):
        return None
    topical = next(((kind,matched[0]) for kind,pattern in TOPICS if (matched:=pattern.search(text))),None)
    named = EXTERNAL.search(text)
    date_given = DATE.search(text)
    all_cases = ALL_CASES.search(text)
    regions = resources.get('regions',[])
    region, issue = resolve(text,regions)
    if not topical and not (named or all_cases or date_given or region and is_region_reply(text,region,regions)):
        return None
    if active and not named and re.search(r'가동\s*조정|사업비|방지시설|설치\s*운영비|운행\s*규제|정책\s*효과를\s*계산|내일\s*농도',text):
        return None
    if topical:
        intent,quote = topical
    else:
        intent,quote = context.get('intent','alignment'), None

    old = deepcopy(previous or new_state())
    revision = result_revision(old)
    archive_result(old)
    state = new_state()
    state.update(route=KIND,fields=deepcopy(context),revision=old['revision']+1,history=old['history'],
                 question=((old['question']+'\n' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(message, pending=False):
        if pending:
            state['clarification']=dict(prompt=message,choices=[],reason='비교 대상과 단위·날짜를 훈련 자료나 발표 기록으로 대신하지 않습니다.')
            state['view_request']='대화'
            if last:=previous.get('result'):
                state.update(result=last,result_revision=revision)
        state['messages'].append(dict(role='assistant',content=message))
        return state

    if issue:
        return reply(str(issue),True)
    if all_cases and region:
        return reply('보관 실험의 모든 지역과 특정 지역 중 하나를 알려주세요.',True)
    if any(not re.match(r'\s*(?:은|는|을|를)?\s*(?:말고|제외|아니|빼)',text[match.end():])
           for match in OTHER_SPECIES.finditer(text)):
        return reply('보관 비교는 PM2.5 일평균 답안입니다. 요청하신 물질의 같은 지역·날짜 관측과 두 답변을 제공해 주세요.',True)
    window = context.get('window')
    entered = None
    if all_cases:
        window = None
    elif date_given and (intent!='timing' or TARGET_DATE.search(text)):
        entered, problem = period(text,window)
        if problem:
            return reply(problem,True)
        if entered:
            window = list(entered)
    code = None if all_cases else region or context.get('region')
    name = next((row['name'] for row in regions if row['code']==code),None)
    unsubmitted = bool(CLAUDE.search(text))
    fields = dict(intent=intent,region=code,region_name=name,window=window,unsubmitted=unsubmitted)

    candidates = []
    if quote:
        candidates.append(dict(key='question_focus',label='확인할 비교 조건',quote=quote,value=intent))
    if region:
        candidates.append(dict(key='region',label='요청 지역',quote=text,value=region))
    if entered:
        candidates.append(dict(key='window',label='예측 대상일 범위',quote=text,value=window))
    if all_cases:
        candidates.append(dict(key='scope',label='비교 범위',quote=all_cases[0],value='all_saved_cases'))
    if unsubmitted:
        candidates.append(dict(key='requested_comparator',label='확인할 비교 대상',quote=CLAUDE.search(text)[0],value='Claude'))
    try:
        if config is not None and candidates:
            approved = select(text,candidates,'외부 예측 비교의 대상 지역·대상일·비교 항목을 원문에서 확인하세요. 응답 시각은 예측의 대상일이 아닙니다. 농도값이나 점수를 계산하지 마세요.',config)
            values = {row['key']:row['value'] for row in approved}
            state['interpreter']='compatible_llm'
            state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                reason='사용자가 요청한 비교 범위를 원문에서 확인') for row in approved])
        result = build(fields,state['question'])
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('이번 질문에서 비교 조건을 확정하지 못했습니다. 보고 싶은 지역·대상일이나 항목을 하나씩 알려주세요.',True)
    except (OSError,KeyError,TypeError):
        return reply('보관한 관측·예측 자료를 열 수 없습니다. 원자료를 확인한 뒤 비교할 수 있습니다.',True)
    except ValueError as error:
        return reply(str(error),True)
    state.update(result=result,result_revision=state['revision'],fields=fields)
    return reply(result['summary'])

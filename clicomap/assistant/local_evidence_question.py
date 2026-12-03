"""Separate a read-only source question from a new calculation or an evidence override."""

from copy import deepcopy
import re

from clicomap.reporting.local_observations import KIND, build

from .conversation_state import archive_result, result_revision
from .meeting_brief_question import RECORD, find_record
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


COVERAGE = re.compile(r'어디까지|(?:어느|어떤)\s*(?:범위|계산|결과|항목)|무엇(?:까지|을)|뭘|얼마나\s*(?:확인|계산)|가능(?:한|해|할|합)')
LOCAL = re.compile(r'(?:현장|관내|우리\s*(?:시|구|군)|이\s*지역).{0,16}(?:실측|관측)|실측(?:값|\s*자료)?(?:으?로)?\s*만')
PROXY = re.compile(r'시도\s*평균|시·도\s*평균|대용(?:값|치)|다른\s*지역(?:의)?\s*(?:자료|평균|값)|빌려\s*쓴')
QUERY = re.compile(r'어떤|어느|뭐|무엇|있는지|인지|썼|사용했|보여|알려|어디|구분|출처')
SAVED = re.compile(r'지금|이\s*(?:계산|분석|결과)|방금|기존|기록|앞서|사용한\s*값')
EDIT = re.compile(r'새\s*질문|다시\s*계산|재계산|다른\s*정책|바꿔|바꾸어|빼서\s*계산|'
                  r'(?:쓰지|사용하지|넣지)\s*마|(?:적용|사용)\s*(?:해\s*(?:줘|주세)|하겠|할게)')
PERIOD = re.compile(r'(?<!\d)(20\d{2})\s*(?:년\s*(?:(1[0-2]|0?[1-9])\s*월)?|[-/](1[0-2]|0[1-9])(?!\d))')
YEAR_RANGE = re.compile(r'(20\d{2})\s*년?\s*[~∼–-]\s*(20\d{2})\s*년')
PERIOD_UPDATE = re.compile(r'^(?:그럼\s*|이제\s*)?(?:20\d{2}\s*년\s*(?:\d{1,2}\s*월\s*)?|20\d{2}[-/]\d{1,2}|\d{1,2}\s*월)'
                           r'\s*(?:만|도|으로|은|는)?\s*(?:보여\s*줘(?:요)?|주세요|부탁해요|확인해\s*줘|비교해\s*줘|요)?[.!?]?\s*$')
MONTH_UPDATE = re.compile(r'^(?:그럼\s*|이제\s*)?(\d{1,2})\s*월')
PERIOD_LIST = re.compile(r'(?:그럼\s*|이제\s*)?@(?:\s*(?:과|와|및|,|그리고)\s*@)*\s*(?:만|도|으로|을|를)?\s*'
                         r'(?:보여\s*줘(?:요)?|확인해\s*줘(?:요)?|비교해\s*줘(?:요)?|비교(?:요)?|요)?[.!?]?')


def review_requested(text,state):
    if not state or not (state.get('result') or state.get('history')) or EDIT.search(text):
        return False
    return bool((SAVED.search(text) or RECORD.search(text) or state.get('source_review')) and QUERY.search(text) and
                (PROXY.search(text) or LOCAL.search(text) and COVERAGE.search(text) or
                 re.search(r'실측.*(?:가정|참고)|(?:가정|참고).*실측|근거의\s*구분',text)))


def review_result(state):
    marker = state.get('source_review')
    if marker is None:
        return None
    saved = find_record(state,marker['revision'])
    return saved[1] if saved and saved[1]['seal']==marker['seal'] else None


def input_review(result):
    """Classify the stated evidence basis. A source link alone proves no local coverage."""
    rows = []
    for row in result['inputs']:
        basis = str(row.get('basis',''))
        label, value = row['label'],row.get('value')
        if value is None or str(value) in ('미확보','미입력','보류') or re.search(r'미확보|자료\s*필요',basis):
            category = '근거 확인 필요'
        elif re.search(r'대용|참고|전용|시도 평균|공개 매뉴얼',basis):
            category = '공개 참고·대용'
        elif re.search(r'사용자|질문|직접 입력|시나리오|가정|설계',basis):
            category = '입력·가정'
        elif re.search(r'실측|관측',basis):
            category = '관측으로 표기'
        elif re.search(r'공표|공개|통계|공고',basis):
            category = '공표 자료'
        else:
            category = '출처 범위 확인 필요'
        rows.append({'항목':label,'실제 적용값':value,'단위':row.get('unit',''),'구분':category,
                     '기록에 표시된 근거':basis,'출처':row.get('source','')})
    return sorted(rows,key=lambda row:row['구분'] not in ('공개 참고·대용','근거 확인 필요'))


def _begin(state,text):
    from .conversation import new_state

    answer = deepcopy(state or new_state())
    if answer.get('result'):
        answer['result_revision'] = result_revision(answer)
        prior = answer.get('extraction') or {}
        if not prior.get('read_only') and prior.get('applied_fields')==answer['result'].get('adapter_request',{}).get('fields'):
            steps = [*answer.get('extraction_history',[]),{key:value for key,value in prior.items() if key!='prior_steps'}]
            answer['extraction_history'] = steps[-12:]
    answer['revision'] += 1
    answer['messages'].append(dict(role='user',content=text))
    answer.pop('ai_reply',None)
    answer['extraction'] = dict(message=text,interpreter='local',ai_updates={},applied_fields={},read_only=True)
    return answer


def _confirm(answer,text,items,config):
    if config is None or not items:
        return True
    try:
        chosen = select(text,items,'이번 질문에 적힌 자료 범위와 지역·집계 기간만 고르세요. 자료나 계산 결과를 추가로 만들지 마세요.',config)
    except ProviderError as error:
        answer['extraction'].update(interpreter='llm_rejected',failure_code=error.code)
        return False
    applied = {row['key']:row['value'] for row in chosen}
    answer['extraction'].update(interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
        proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                        reason='자료 범위와 질문의 원문을 대조') for row in chosen])
    return True


def _item(key,label,value,quote):
    return dict(key=key,label=label,value=value,quote=quote)


def _review(state,text,regions,config):
    from .conversation import _say

    answer = _begin(state,text)
    answer['view_request'] = '대화'
    matches = list(RECORD.finditer(text))
    numbers = {int(match[1] or match[2]) for match in matches}
    pinned = (state.get('source_review') or {}).get('revision')
    saved = find_record(state,next(iter(numbers),pinned)) if len(numbers)<=1 else None
    if saved is None:
        return _say(answer,'확인할 계산 기록을 하나 지정하거나 기록 메뉴에서 해당 분석을 열어 주세요.')
    revision,result = saved
    region,issue = resolve(text,regions)
    doc = result['document']
    fields = result.get('adapter_request',{}).get('fields',{})
    current = (doc.get('request') or {}).get('region') or fields.get('region') or fields.get('place')
    if isinstance(current,dict):
        current = current.get('code')
    if issue or region and region!=current:
        return _say(answer,str(issue) if issue else '열린 분석의 지역과 질문의 지역을 일치시킬 수 없습니다. 해당 지역의 기록을 열어 주세요.')
    quote = (PROXY.search(text) or QUERY.search(text))[0]
    proposals = [_item('view','저장 분석의 자료 구분','source_review',quote)]
    if matches:
        proposals.append(_item('record','읽을 계산 기록 번호',revision,matches[0][0]))
    if not _confirm(answer,text,proposals,config):
        return _say(answer,'AI가 확인할 자료 범위를 읽지 못했습니다. 기록은 보존했습니다. “이 계산에 어떤 대용값을 썼나요?”라고 다시 물어 주세요.')
    answer['source_review'] = dict(revision=revision,seal=result['seal'])
    answer['view_request'] = '조건·근거'
    reference = [row['항목'] for row in input_review(result) if row['구분']=='공개 참고·대용']
    notice = ', '.join(reference[:4])+'에서 공개 참고값을 확인했습니다.' if reference else '입력 원장의 표기에서 공개 참고·대용 항목을 특정하지 못했습니다.'
    return _say(answer,f'계산 기록 #{revision}의 자료 구분을 열었습니다. {notice} 출처와 현장 자료의 확인 상태를 함께 볼 수 있습니다.')


def _periods(text):
    if re.search(r'(?:20\d{2}[-/]\d{1,2}[-/]\d{1,2}|20\d{2}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일|20\d{2}\s*년\s*(?:0|1[3-9]|[2-9]\d)\s*월)',text):
        raise ValueError('이 화면은 연도 또는 연·월별로 집계합니다. 예를 들어 “2025년 12월”이라고 알려주세요.')
    if match := YEAR_RANGE.search(text):
        low, high = map(int,match.groups())
        if not 0<=high-low<=2:
            raise ValueError('서로 다른 세 개 이내의 연도 또는 연·월을 알려주세요.')
        return [str(year) for year in range(low,high+1)],match[0]
    matches = list(PERIOD.finditer(text))
    values = {f'{year}-{int(a or b):02d}' if a or b else year for year,a,b in (match.groups() for match in matches)}
    if len(values)>3:
        raise ValueError('서로 다른 세 개 이내의 연도 또는 연·월을 알려주세요.')
    return sorted(values),text[matches[0].start():matches[-1].end()] if matches else ''


def try_respond(state,text,regions,*,config=None):
    if review_requested(text,state):
        return _review(state,text,regions,config)
    old = state or {}
    continuing = old.get('route')==KIND
    available = LOCAL.search(text) and COVERAGE.search(text) and not EDIT.search(text)
    region,issue = resolve(text,regions) if (continuing or available) else (None,None)
    period_list = PERIOD_LIST.fullmatch(PERIOD.sub('@',YEAR_RANGE.sub('@',text))) if continuing else None
    if not available and not (continuing and not EDIT.search(text) and (
            PERIOD_UPDATE.fullmatch(text) or period_list
            or region and is_region_reply(text,region,regions) or issue and LOCAL.search(text))):
        return None
    from clicomap.data_access.municipal_context import load_context
    from clicomap.planning.municipal_context import unavailable
    from .conversation import _say

    answer = _begin(state,text)
    answer['view_request'] = '대화'
    previous_fields = old.get('fields',{}) if continuing else {}
    place = previous_fields.get('place')
    if issue:
        return _say(answer,str(issue))
    items = []
    if available:
        items.append(_item('scope','실측 자료로 확인 가능한 범위','observed_coverage',LOCAL.search(text)[0]))
    if region:
        place = next(row for row in regions if row['code']==region)
        if quote:=next((name for name in reversed(place['name'].split()) if name in text),None):
            items.append(_item('place','조회 지역',place['name'],quote))
    try:
        periods,quote = _periods(text)
    except ValueError as error:
        return _say(answer,str(error))
    if not quote and PERIOD_UPDATE.fullmatch(text) and (match := MONTH_UPDATE.match(text)):
        years = {p[:4] for p in previous_fields.get('periods',())}
        month = int(match[1])
        if len(years)!=1 or not 1<=month<=12:
            return _say(answer,'월별 실측을 보려면 연도와 월을 알려주세요. 예를 들어 “2025년 12월”이라고 입력할 수 있습니다.')
        periods,quote = [f'{years.pop()}-{month:02d}'],match[0]
    if quote:
        items.append(_item('periods','조회할 연도·월',periods,quote))
    elif place==previous_fields.get('place'):
        periods = previous_fields.get('periods',[])
    if not _confirm(answer,text,items,config):
        return _say(answer,'AI가 이번 지역이나 기간을 확인하지 못했습니다. 기존 기록을 보존했습니다. 지역 또는 기간을 다시 알려주세요.')
    archive_result(answer)
    answer.pop('source_review',None)
    answer.update(route=KIND,fields=dict(place=place,periods=periods),result=None,clarification=None)
    if place is None:
        prompt = '실측만 확인할 시도·시군구를 알려주세요.'
        answer['clarification'] = dict(prompt=prompt,choices=[],reason='해당 지역의 관측만 조회합니다.')
        return _say(answer,prompt)
    try:
        context = load_context(place['code'],periods=periods or None)
    except (OSError,TypeError,ValueError,KeyError):
        context = unavailable(place['code'],'관측 자료의 형식과 출처를 확인하지 못했습니다.')
    answer['question'] = text
    answer['result'] = build(place,periods,context,text)
    answer['extraction'].pop('read_only',None)
    answer['view_request'] = '결과'
    return _say(answer,answer['result']['summary'])

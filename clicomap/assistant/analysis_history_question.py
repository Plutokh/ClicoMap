"""Recognize a request to compare two previously saved analyses."""
from copy import deepcopy
import re

from .conversation_state import result_revision


SOURCE_FILTER = re.compile(r'공개\s*시점|(?:발행|발표|공표)\s*(?:시점|시각|시간)|(?:자료|원장|입력)\s*버전|파일\s*지문')
ORIGINAL = re.compile(r'(?:이전|원래|기존)\s*(?:파일|기록|결과).{0,12}(?:유지|보존|수정하지|바꾸지)')
SAVED = re.compile(r'저장(?:한|된|\s*분석)|기록에\s*(?:있는|남은)|작년에\s*본|지난\s*번|(?:지난|이전|과거)\s*(?:계산|분석|정책안)|(?:계산|분석)(?:해|하여)\s*저장')
CONDITIONS = re.compile(r'같은\s*지표|계산\s*조건|조건.{0,12}(?:그대로|표시)|지역과\s*날짜')
COMPARE = re.compile(r'비교|차이|달라진|바뀐\s*(?:점|항목)|바뀌었는지|바꿨는지|확인하고\s*싶|표.{0,6}표시|구분해')
PROJECT_REVIEW = re.compile(r'기록에서\s*확인|입력\s*변경표|두\s*(?:계산|분석).{0,24}서로\s*다른')
PAIR_ORDER = re.compile(r'(?:첫|처음).{0,16}기준.{0,20}최근.{0,16}대안')
THRESHOLD = re.compile(r'(?P<value>\d{1,4}(?:\.\d+)?)\s*(?:[μµu]g\s*/\s*m[³3]\s*)?(?P<op>초과|이상|미만|이하)',re.I)
MODE_CHANGE = re.compile(r'(?:파일|보관\s*자료)\s*(?:지문|버전)만|(?:공개|발행|발표|공표)\s*시각\s*조건.{0,5}(?:해제|빼)|모든\s*저장\s*분석')
UNSELECTED_RECORDS = re.compile(r'(?:선택하지\s*않은|제외한|보류한)\s*대안.{0,12}(?:기존|이전|저장(?:한|된)?)\s*(?:분석|기록).{0,12}(?:확인|열|비교|보고)')


def requested(text, state=None):
    state = state or {}
    comparison = re.search(r'비교|차이|달라진|바뀐\s*(?:점|항목)|바뀌었는지', text)
    saved = SAVED.search(text)
    analyses = re.search(r'계산|분석|정책안|입력과\s*결과', text)
    forecast = re.search(r'예보|예측|전망',text)
    if saved and forecast and (COMPARE.search(text) or SOURCE_FILTER.search(text)):
        return True
    history = state.get('history_compare') or {}
    if history.get('kind') == 'general' and PAIR_ORDER.search(text):
        return True
    if history.get('kind') == 'forecast' and (ORIGINAL.search(text) or MODE_CHANGE.search(text) or
            (SOURCE_FILTER.search(text) or CONDITIONS.search(text)) and COMPARE.search(text)):
        return True
    if saved and analyses and PROJECT_REVIEW.search(text):
        return True
    if UNSELECTED_RECORDS.search(text):
        return True
    return bool(comparison and saved and analyses and re.search(r'다시|나란히|한\s*화면|두\s*(?:개|건)|기록|저장', text))


def _forecast_inputs(state,text,regions):
    from .region_intake import resolve

    old=(state or {}).get('history_compare') or {}
    if old.get('kind') == 'general':
        old = {}
    if not re.search(r'예보|예측|전망',text) and not old:
        return None,[]
    fields={'kind':'forecast',**old}
    inputs=[]

    def accept(key,value,label,quote):
        fields[key]=value
        inputs.append(dict(key=key,value=value,label=label,quote=quote))

    code,issue=resolve(text,regions)
    if issue and re.search(r'시군구|시도|지역',str(issue)):
        raise ValueError(str(issue))
    if code:
        place=next(row['name'] for row in regions if row['code']==code)
        accept('region',dict(code=code,name=place),'저장 분석 지역',text)
    years=list(re.finditer(r'(?<!\d)(20\d{2})\s*년',text))
    if len({match[1] for match in years})==1:
        accept('year',int(years[0][1]),'평가 대상 연도',years[0][0])
    if mode_change:=MODE_CHANGE.search(text):
        accept('strict',False,'비교할 자료 기준',mode_change[0])
    elif source:=SOURCE_FILTER.search(text):
        accept('strict',True,'실제 발표 시각과 입력 버전 일치',source[0])
    matches=list(THRESHOLD.finditer(text))
    if len(matches)==2 and COMPARE.search(text):
        accept('thresholds',[[float(item['value']),item['op']] for item in matches],'기준과 대안의 농도 기준',text)
    elif not inputs and (clause:=COMPARE.search(text)):
        inputs.append(dict(key='view',value='forecast_records',label='저장 예보 분석 비교',quote=clause[0]))
    return fields,inputs


def respond(state, text, regions=(),*,config=None):
    from .conversation import new_state
    from .provider import ProviderError
    from .source_selection import select

    updated = deepcopy(state if state is not None else new_state())
    if updated.get('result'):
        updated['result_revision'] = result_revision(updated)
    updated['revision'] += 1
    updated['view_request'] = '기록 비교'
    message='기록 비교에서 기준과 대안으로 볼 저장 분석을 골라주세요. 각 분석의 입력과 결과, 사용한 근거를 나란히 볼 수 있습니다.'
    if PAIR_ORDER.search(text):
        message='기록 비교에서 처음 저장한 계산을 기준으로, 최근 계산을 대안으로 선택해 주세요. 두 분석의 입력 변경, 근거와 결과를 나란히 볼 수 있습니다.'
    try:
        fields, inputs=_forecast_inputs(state,text,regions)
        if fields is not None:
            if config is not None and inputs:
                applied=select(text,inputs,'현재 문장에서 저장 분석을 고를 조건만 확인하세요. 원래 분석에 적용할 수치를 새로 만들거나 바꾸지 마세요.',config)
                values={row['key']:row['value'] for row in applied}
                updated['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                           proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                           reason='저장 기록 비교 조건을 확인') for row in applied])
            updated['history_compare']=fields
            if fields.get('strict'):
                message='같은 예보 발표 시각과 실제 입력 자료 버전을 확인할 저장 분석 두 건을 골라주세요. 저장 파일 지문과 당시 발표·입력 기록을 따로 대조합니다.'
            elif fields.get('thresholds'):
                message='저장 분석 두 건을 고르면 지역·대상 날짜·입력 마감·자료와 계산 기준을 대조해 말씀하신 농도 기준만 달라졌는지 확인합니다.'
            else:
                message='기준과 대안으로 저장한 예보 분석을 골라주세요. 원본 계산은 보관하고 사용 범위와 채점 조건을 대조합니다.'
        else:
            updated['history_compare'] = {'kind': 'general'}
            if review := UNSELECTED_RECORDS.search(text):
                if config is not None:
                    candidate = dict(key='review_saved_alternatives',label='기존 기록과 선택하지 않은 대안 검토',value=True,quote=review[0])
                    applied = select(text,[candidate],'저장 분석을 확인하는 요청으로 구분하세요. 새 계산 조건은 적용하지 마세요.',config)
                    values = {row['key']:row['value'] for row in applied}
                    updated['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values)
                message = ('기록 비교에서 기존 분석과 이번에 선택하지 않은 대안의 저장 기록을 각각 골라주세요. '
                           '저장 이력이 없는 외부 검토는 관련 원장이나 계산서를 올려 주시면 범위를 확인할 수 있습니다.')
    except ProviderError as error:
        updated.pop('view_request',None)
        updated['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        message='이번 기록 비교 조건을 AI가 확인하지 못했습니다. 비교할 범위나 기준을 다시 알려주세요.'
    except ValueError as error:
        updated.pop('view_request',None)
        message=str(error)
    updated['messages'] = [*updated['messages'][-38:],
                           dict(role='user', content=text),
                           dict(role='assistant', content=message)]
    return updated

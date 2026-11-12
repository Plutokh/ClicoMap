"""Answer direct road observation and registered-action queries."""
import re

from clicomap.data_access.road_cleaning_alerts import DISTRICTS
from clicomap.data_access.road_dust_observations import PUBLIC_URL, by_segment
from clicomap.reporting.road_observation import KIND, build

from .conversation_state import archive_result
from .forecast_review_intake import period
from .region_intake import resolve


RECORD = re.compile(r'관측|실측|측정|농도|시계열|공개\s*(?:자료|값|기록)|알림|완료\s*등록|청소\s*(?:전후|전·후|후|이후|뒤)')
ROAD_SUBJECT = re.compile(r'재비산|도로\s*먼지|도로\s*청소|기준초과\s*도로')
ROAD_WORD = re.compile(r'(?<![가-힣0-9])([가-힣][가-힣0-9·-]{1,24}(?:대로|로|길))(?=(?:에서|의|은|는|이|가|를|을|만|부터|까지)?(?:\s|[,.?]|$))')
NON_ROAD = {'자료로', '수치로', '그래프로', '시계열로', '년도별로', '연도별로', '구간별로', '시간별로', '전체로', '앞으로', '반대로'}
YEAR_RANGE = re.compile(r'(?<!\d)(20\d{2})\s*(?:년\s*)?(?:~|–|-|부터)\s*(20\d{2})\s*년')
TWO_YEARS = re.compile(r'(20\d{2})\s*년\s*(?:과|와|및|,|·)\s*(20\d{2})\s*년')
ACTION = re.compile(r'청소|조치|기준초과|알림|작업\s*전후|효과')


def date_window(text, previous):
    if re.search(r'내일|모레|내년|내후년', text):
        return None, '공개 관측은 이미 측정한 기간에서 조회합니다. 확인할 과거 날짜를 알려주세요.'
    span = YEAR_RANGE.search(text)
    pair = TWO_YEARS.search(text)
    if span or pair:
        start, end = map(int, (span or pair).groups())
        if start > end or (pair and end-start != 1):
            return None, '조회할 연도를 오름차순의 연속 기간으로 알려주세요.'
        return (f'{start}-01-01', f'{end}-12-31'), None
    if len(re.findall(r'20\d{2}\s*년', text)) > 1 and not re.search(r'월', text):
        return None, '조회할 기간을 하나로 알려주세요. 예를 들어 2025~2026년입니다.'
    if re.search(r'\d+\s*(?:년|월|일)\s*(?:이후|이전)', text):
        return None, '조회할 시작일과 종료일을 함께 알려주세요.'
    return period(text, previous)


def try_respond(previous, text, regions):
    old = previous or {}
    active = old.get('route') == KIND and not re.search(r'새\s*질문|처음부터', text)
    # Keep forecasts and two-option application scenarios on their own routes.
    if re.search(r'예보|예측|전망|예산|사업비|지원\s*한도|\d[\d,.]*\s*(?:억|만)\s*(?:원|을|를)|(?:A|B)\s*안\s*(?:일정|살포)|약제.{0,8}유효\s*기간', text, re.I):
        return None
    if not active and not re.search(r'재비산|기준초과|완료\s*등록', text) and re.search(r'황사|산불|청소\s*사업|정책\s*시작|노출|건강', text):
        return None
    words = set(ROAD_WORD.findall(text))-NON_ROAD
    if not active and not (RECORD.search(text) and (ROAD_SUBJECT.search(text) or words)):
        return None
    region, issue = resolve(text, regions)
    if not active and not ROAD_SUBJECT.search(text) and region not in DISTRICTS:
        return None
    if not active and not ROAD_SUBJECT.search(text):
        try:
            local_roads = {key[0] for key in by_segment(region)}
        except (OSError, ValueError):
            return None
        if not words.intersection(local_roads):
            return None
    if active and not (RECORD.search(text) or ROAD_SUBJECT.search(text)) and re.search(r'차량|버스|발전|집진|보일러|비용|설치|건강|보조금', text):
        return None
    update = RECORD.search(text) or words or region or issue or re.search(r'20\d{2}|\d{1,2}\s*월|PM\s*(?:10|2\.5)|전체\s*기간|도로\s*목록', text, re.I)
    if not update:
        return None

    from .conversation import new_state

    saved = dict(old or new_state())
    archive_result(saved)
    fields = dict(old.get('fields', {})) if active else {}
    if not active and old.get('route') == 'road_treatment' and not issue and not region:
        fields.update({k: old['fields'][k] for k in ('region', 'region_name') if k in old['fields']})
    state = new_state()
    state.update(route=KIND, revision=saved['revision']+1, history=saved['history'], question=text, fields=fields,
                 messages=[*saved['messages'][-38:], dict(role='user', content=text)])

    def answer(message, pending=False):
        if pending:
            state['clarification'] = dict(prompt=message, choices=[], reason='실제 공표값은 지정한 지역·도로·측정일에 맞춰 조회합니다.')
        state['messages'].append(dict(role='assistant', content=message))
        return state

    if region:
        if fields.get('region') and region != fields['region']:
            fields.pop('road', None)
        fields.update(region=region, region_name=next(row['name'] for row in regions if row['code'] == region))
    if ACTION.search(text):
        fields['action_interest'] = True
    window, date_issue = date_window(text, fields.get('window'))
    if date_issue:
        fields['needs_date_confirmation'] = True
        return answer(date_issue, pending=True)
    if window:
        fields['window'] = list(window)
        fields.pop('needs_date_confirmation', None)
    elif re.search(r'전체\s*기간', text):
        fields.pop('window', None)
        fields.pop('needs_date_confirmation', None)
    elif fields.get('needs_date_confirmation'):
        return answer('앞서 요청한 기간을 확인할 수 없습니다. 조회할 날짜나 “전체 기간”을 알려주세요.', pending=True)
    pm25 = re.search(r'PM\s*2\.5|초미세먼지', text, re.I)
    pm10 = re.search(r'PM\s*10', text, re.I)
    if pm25 and not pm10:
        fields['needs_pm10_confirmation'] = True
    if pm10:
        fields.pop('needs_pm10_confirmation', None)
        fields['pm25_requested'] = bool(pm25)
    if issue:
        fields.pop('region', None)
        fields.pop('region_name', None)
        if len(words) == 1:
            fields['road'] = next(iter(words))
        return answer(str(issue), pending=True)
    if not fields.get('region'):
        if len(words) == 1:
            fields['road'] = next(iter(words))
        return answer('어느 시군구의 도로 관측을 볼까요? 광주 북구와 서울 강남구 자료가 연결돼 있습니다.', pending=True)

    try:
        local_roads = {key[0] for key in by_segment(fields['region'])}
        selected = words & local_roads
        if len(selected) > 1:
            return answer('지정한 도로 중 먼저 볼 도로 하나를 알려주세요. “도로 목록”으로 요청하면 연결된 구간을 각각 볼 수 있습니다.', pending=True)
        if selected:
            fields['road'] = selected.pop()
        elif re.search(r'도로\s*(?:목록|전체)|전체\s*도로', text):
            fields.pop('road', None)
        elif words and any(word.endswith(('길', '대로')) or re.search(re.escape(word)+r'(?:에서|의)', text) for word in words):
            return answer('요청한 도로명이 이 지역의 공개 관측 목록에서 확인되지 않습니다. 도로명이나 “도로 목록”을 알려주세요.', pending=True)
        if fields.get('needs_pm10_confirmation'):
            return answer('이 도로 원표는 재비산 PM10을 공개합니다. PM10 관측을 보려면 PM10으로 조회해 달라고 알려주세요.', pending=True)
        result = build(fields, text)
    except (OSError, ValueError, KeyError) as error:
        message = str(error) if isinstance(error, ValueError) else '보존한 도로 관측 자료를 불러오지 못했습니다.'
        return answer(message+f' [한국환경공단 원표]({PUBLIC_URL})', pending=True)
    state['result'] = result
    return answer(result['summary'])

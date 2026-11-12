"""Answer retrospective road-cleaning questions from the published field study."""
import re

from clicomap.data_access import road_cleaning_study as data
from clicomap.reporting.road_cleaning_study import KIND, build

from .conversation_state import archive_result
from .region_intake import resolve
from .road_observation_question import NON_ROAD, ROAD_WORD, date_window


SUBJECT = re.compile(r'도로\s*(?:청소|세척)|분진\s*흡입(?:차|청소)|고압\s*살수|진공\s*노면')
HISTORY = re.compile(r'전\s*[·ㆍ/]?\s*후|실측|실제|얼마나\s*줄었|측정\s*(?:결과|자료|값)')
STUDY = re.compile(r'제?\s*3\s*차\s*(?:미세먼지\s*)?계절관리제|집중관리도로\s*35\s*(?:개\s*)?구간')
PROVINCE = re.compile(r'(?<![가-힣])(서울|인천|경기|대전)(?:특별시|광역시|시|도)?(?=\s|전체|[,.?]|과|와|에서|의|$)')
RESET = re.compile(r'전국|조사\s*전체|전체\s*지역|전체\s*35\s*구간')
VEHICLES = {'분진흡입': r'분진\s*흡입', '고압살수': r'고압\s*살수|물청소차', '진공노면': r'진공\s*노면'}


def _start_or_continue(text, active):
    if re.search(r'예보|예측|전망|예산|사업비|\d\s*(?:억|만)\s*원|(?:하면|한다면|한다고|하려는데)|약제|저감제|A안|B안|정책\s*시작|서로\s*다른\s*달', text, re.I):
        return False
    if active:
        return not re.search(r'새\s*질문|처음부터', text)
    if not STUDY.search(text) and re.search(r'완료\s*등록|알림|\b20(?:2[3-9]|[3-9]\d)(?=\s*년|[-./]\d)', text):
        return False
    return bool(STUDY.search(text) and re.search(r'도로|청소|살수', text) or SUBJECT.search(text) and HISTORY.search(text))


def try_respond(previous, text, regions):
    old = previous or {}
    active = old.get('route') == KIND
    if not _start_or_continue(text, active):
        return None
    area_reset = RESET.search(text)
    provinces = set(PROVINCE.findall(text))
    words = set(ROAD_WORD.findall(text))-NON_ROAD
    vehicles = [kind for kind, pattern in VEHICLES.items() if re.search(pattern, text)]
    region, area_issue = resolve(text, regions)
    if active and not (SUBJECT.search(text) or HISTORY.search(text) or area_reset or provinces or words or vehicles or region or area_issue
                       or re.search(r'20\d{2}|\d{1,2}\s*월|전체\s*기간|PM\s*(?:10|2\.5)|초미세먼지|지속|인과|대조|모든\s*차종|모든\s*유형', text, re.I)):
        return None

    from .conversation import new_state

    saved = dict(old or new_state())
    archive_result(saved)
    fields = dict(old.get('fields', {})) if active else {}
    state = new_state()
    state.update(route=KIND, revision=saved['revision']+1, history=saved['history'], question=text, fields=fields,
                 messages=[*saved['messages'][-38:], dict(role='user', content=text)])

    def answer(message, pending=None, choices=None):
        if pending:
            fields[f'pending_{pending}'] = True
        if pending or choices:
            state['clarification'] = dict(prompt=message, choices=choices or [], reason='공개 현장 조사에 기록된 조건을 확인합니다.')
        state['messages'].append(dict(role='assistant', content=message))
        return state

    try:
        measurements = data.read(data.PATH)['measurements']
    except (OSError, ValueError, KeyError):
        return answer('보존한 도로 청소 전후 측정표를 불러오지 못했습니다. [환경부 발표 원문](https://eiec.kdi.re.kr/policy/materialView.do?num=225490)')

    window, date_issue = date_window(text, fields.get('window'))
    pm25 = re.search(r'PM\s*2\.5|초미세먼지', text, re.I)
    pm10 = re.search(r'PM\s*10', text, re.I)
    if len(provinces) > 1 or area_issue:
        return answer(str(area_issue or '조회할 시도를 하나 알려주세요. 조사 전체를 보면 네 시도의 구간을 모두 확인할 수 있습니다.'), 'area')
    if area_reset or region or provinces:
        for key in ('region', 'province', 'district', 'road'):
            fields.pop(key, None)
        if region:
            name = next(row['name'] for row in regions if row['code'] == region)
            province, *_, district = name.split()
            short = re.sub(r'(?:특별시|광역시|특별자치도|도)$', '', province)
            fields.update(region=region, province=short, district=district)
        elif provinces:
            fields['province'] = next(iter(provinces))
        fields.pop('pending_area', None)

    selected_roads = words & {row['road'] for row in measurements}
    if len(selected_roads) > 1:
        return answer('도로를 하나 지정해 주세요. 도로명을 생략하고 지역을 입력하면 해당 지역 조사 구간을 확인할 수 있습니다.', 'road')
    if selected_roads:
        fields['road'] = selected_roads.pop()
        fields.pop('pending_road', None)
    elif any(word.endswith(('대로', '길')) or re.search(re.escape(word)+r'(?:에서|의)', text) for word in words):
        return answer('말씀하신 도로가 제3차 계절관리제의 공개 측정표에 없습니다. 도로명을 다시 확인하거나 시군구 단위로 조회해 주세요.', 'road')
    elif area_reset or region or provinces:
        fields.pop('pending_road', None)

    if len(vehicles) == 1:
        fields['vehicle'] = vehicles[0]
    elif vehicles or re.search(r'모든\s*(?:유형|차종)|차종별|차량별', text):
        fields.pop('vehicle', None)
    if date_issue:
        return answer(date_issue, 'date')
    if window or re.search(r'전체\s*기간', text):
        if window:
            fields['window'] = list(window)
        else:
            fields.pop('window', None)
        fields.pop('pending_date', None)
    if pm25 and not pm10:
        fields['needs_pm10'] = True
    if pm10:
        fields.pop('needs_pm10', None)
    if fields.get('needs_pm10'):
        return answer('이 조사에서 공개한 측정값은 도로 재비산 PM10입니다. PM10으로 볼까요?', choices=['PM10으로 보여주세요'])
    for pending, label in (('area', '지역'), ('road', '도로'), ('date', '기간')):
        if fields.get(f'pending_{pending}'):
            return answer(f'앞서 확인하지 못한 {label}을 알려주세요.', pending)

    try:
        result = build(fields, text)
    except ValueError as exc:
        return answer(str(exc))
    state['result'] = result
    return answer(result['summary'])

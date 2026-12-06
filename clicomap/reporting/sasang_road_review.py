"""Reproduce urban-air observations alongside the bounds of a public work sample."""

from copy import deepcopy
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path

from clicomap.planning.documents import fingerprint
from clicomap.planning.observation_aggregation import common_daily, common_totals

from .worked_model import EquationValue, _n


KIND = 'sasang_road_review'
VERSION = 'urban-road-work-observation-v1'
PATH = Path(__file__).resolve().parents[1] / 'data/static/sasang_road_observation.json'
SHA256 = '59ecbf34b1c671a2ae11935bf6777a249e0b5c53690328dd804a994925d63e76'
WORK_DATE = date(2021, 1, 4)
END_DATE = WORK_DATE + timedelta(days=6)
MIN_HOURS = 18
PM = {'pm10': 'PM10', 'pm25': 'PM2.5'}
SITES = {'221181': '학장동', '221282': '덕포동'}
OBSERVATIONS = '실제 관측·예측 범위'
ASSUMPTIONS = '자료·계산 조건'
OPERATIONS = '작업 표본'
HISTORY = '모형·자료 지문'
CALCULATION = '수치 대입과 검산'
METHOD = ('두 도시대기 측정소 각각 유효 시간 농도의 합을 유효 시간 수로 나눕니다. '
          '물질별로 두 측정소 모두 유효 시간이 18시간 이상인 날짜에 한해 두 지점 평균을 계산하고, 날짜별 평균에 같은 가중치를 줍니다. '
          '결측을 0으로 대체하지 않으며 작업지의 감축량이나 정책 미적용 농도는 따로 산정하지 않습니다.')
SOURCES = (
    dict(title='부산환경공단 미세먼지 작업량 공개 표본', url='https://www.data.go.kr/data/15154400/fileData.do'),
    dict(title='에어코리아 2021년 1월 확정 시간자료', url='https://airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123'),
    dict(title='학장동·덕포동 도시대기 측정소', url='https://heis.busan.go.kr/environmental/air005.aspx'),
    dict(title='사상구 엄궁농산물도매시장 위치', url='https://www.sasang.go.kr/index.sasang?menuCd=DOM_000000109001004000'),
    dict(title='부산시 가야대로 감전동 연결', url='https://www.busan.go.kr/news/totalnews01/view?dataNo=29470&gugun=Prev'),
)
LIMITS = [
    '같은 날짜의 도시대기 농도는 전후 도로 재비산 PM10이나 정책 효과를 측정한 값과 다릅니다.',
    '원본 CSV에는 시간·좌표·차량 및 작업 식별자가 없고 동일 기록이 반복됩니다. 노선 전체 거리나 반복 행으로 사상구의 실제 작업거리와 횟수를 계산할 수 없습니다.',
    '사업 감축량의 기준값에는 관내 작업 거리·횟수와 지역 기준의 방출계수 또는 직접 배출 실측이 필요합니다. 농도 효과에는 작업 시각·교통·기상과 같은 구간의 적절한 대조 자료가 필요합니다.',
]


def read():
    raw = PATH.read_bytes()
    if sha256(raw).hexdigest() != SHA256:
        raise ValueError('보관한 사상구 자료의 지문을 확인할 수 없습니다.')
    return json.loads(raw)


def _period(fields):
    start = date.fromisoformat(fields.get('start', WORK_DATE.isoformat()))
    end = date.fromisoformat(fields.get('end', start.isoformat()))
    if not WORK_DATE <= start <= end <= END_DATE:
        raise ValueError('연결한 사상구 관측에서 2021년 1월 4일부터 10일까지 조회할 수 있습니다. 확인할 날짜를 이 범위에서 알려주세요.')
    return start.isoformat(), end.isoformat()


def _daily(records):
    return common_daily(records, SITES, PM, MIN_HOURS)


def _totals(daily):
    return common_totals(daily, PM)


def _observations(daily, key):
    rows = []
    for row in daily:
        day = row['date']
        station_entries = {name: column[key] for name, column in row['stations'].items()}
        rows.append({'날짜': day, '물질': PM[key], '청소 작업 표본': '연결 후보 있음' if day == WORK_DATE.isoformat() else '표본에 없음',
                     '학장동 (µg/m³)': _shown(station_entries['학장동']['mean']), '학장동 유효시간': station_entries['학장동']['hours'],
                     '덕포동 (µg/m³)': _shown(station_entries['덕포동']['mean']), '덕포동 유효시간': station_entries['덕포동']['hours'],
                     '두 지점 관측 평균 (µg/m³)': _shown(row['pairs'][key]), '정책 적용·미적용 예측': '연결 근거 없음'})
    return rows


def _shown(value):
    return round(value, 2) if value is not None else None


def build(fields, question):
    material = read()
    start, end = _period(fields)
    selected = fields.get('species', 'pm10')
    if selected not in PM:
        raise ValueError('PM10 또는 PM2.5 관측을 선택해 주세요.')
    span = start if start == end else f'{start} ~ {end}'
    records = [row for row in material['air']['rows'] if start <= row['date'] <= end]
    daily, operations = _daily(records), material['operations']
    totals = _totals(daily)
    retained = start <= WORK_DATE.isoformat() <= end
    scope = (f'공개 CSV에 사상구와 연결되는 노선 표기 {len(operations["candidates"])}개가 한 날짜에 있습니다.'
             if retained else '선택 기간에는 사상구와 연결되는 노선의 작업 표본이 없습니다.')
    value = totals[selected]
    if value['days']:
        observed = f"{PM[selected]} 도시대기 두 지점 평균은 {_n(value['mean'], 2)}µg/m³입니다(공통 관측 {value['days']}/{len(daily)}일)."
    else:
        observed = f"{PM[selected]}는 두 지점 모두 {MIN_HOURS}시간 이상 유효한 날이 없어 평균을 표시하지 않습니다."
    summary = f'{scope} {observed} 작업 전후 또는 정책 적용·미적용 차이를 계산할 자료는 확인되지 않았습니다.'
    if len(daily) > 1:
        summary += ' 기간을 늘려도 농도 단위는 µg/m³이며, 기간의 유효 관측을 평균합니다.'
    versions = {'모형': VERSION, '작업 CSV SHA-256': operations['sha256'],
                '대기 XLSX SHA-256': material['air']['sha256'], '추출본 SHA-256': SHA256}
    prior = fields.get('prior', {})
    if fields.get('view') == HISTORY:
        if prior:
            same = all(prior['versions'].get(key) == item for key, item in versions.items())
            summary = (f'앞선 기록 {prior["seal"][:12]}과 이 검산에 사용한 모형 및 자료 지문이 '
                       f'{"모두 일치합니다" if same else "일부 다릅니다"}. 조회 기간·물질도 아래에서 대조할 수 있습니다.')
        else:
            summary = '현재 모형과 자료 지문을 표시합니다. 비교할 이전 사상구 기록이 선택되면 같은 버전인지 확인할 수 있습니다.'

    work = [
        {'도로': item['road'], '노선 표기': item['endpoints'], '원문 줄': ', '.join(map(str, item['lines'])),
         '동일 표기 행': len(item['lines']), '관할·거리 확인': item['scope']}
        for item in operations['candidates'] if retained]
    assumptions = [
        {'변수': '대기 배경 관측', '구분': '공개 실측', '적용·필요 조건': '학장동·덕포동, 한국 날짜로 대응. 도로 노면 농도와 구분.'},
        {'변수': '작업 표본 범위', '구분': '공개 기록', '적용·필요 조건':
         '포털 표기 205행. 실제 파일은 2021-01-04 205행과 2023-09-14 66행. 반복 표기는 운행 횟수로 사용하지 않음.'},
        {'변수': '관측 유효 기준', '구분': '집계 기준', '적용·필요 조건':
         f'물질별로 양쪽 18시간 이상 유효한 날짜 사용. 조회일 {len(daily)}일 중 PM10 {totals["pm10"]["days"]}일 · PM2.5 {totals["pm25"]["days"]}일.'},
        {'변수': '직접 PM10 감축 기준량', '구분': '현장 근거 필요', '적용·필요 조건': '같은 관내 노선·기간의 작업거리·횟수와 거리당 직접 배출 기준계수 및 제거율.'},
        {'변수': '정책 적용·미적용 농도', '구분': '근거 필요', '적용·필요 조건': '상세 작업 시각·위치와 같은 기간의 교통·기상 및 대조 관측 또는 짝 모의.'},
    ]
    version_table = [
        {'항목': '날짜·물질', '현재': f'{span} · {PM[selected]}', '비교할 기록': prior.get('conditions', '이전 기록 선택 필요'), '대조': ''},
        *({'항목': key, '현재': value, '비교할 기록': prior.get('versions', {}).get(key, '이전 기록 선택 필요'),
           '대조': ('일치' if prior['versions'].get(key) == value else '다름') if prior else ''}
          for key, value in versions.items()),
    ]
    inputs = [
        dict(label='대상과 기간', value=f'부산 사상구 · {span}', unit='', basis='사용자 조건' if 'start' in fields or 'end' in fields else '공개 작업 확인일', source='한국 날짜'),
        dict(label='관측 선택', value=f'{PM[selected]} · 학장동·덕포동', unit='', basis='도시대기 실측', source=SOURCES[1]['url']),
        dict(label='최소 유효시간', value=MIN_HOURS, unit='시간/측정소·일', basis='모형 집계 기준', source='물질별로 두 지점 적용'),
        dict(label='작업 표본', value=f'{operations["rows"]}행 · 날짜 2개', unit='', basis='다운로드한 공개 CSV', source=SOURCES[0]['url']),
    ]
    tab = fields.get('view', ASSUMPTIONS)
    result = dict(kind=KIND, title='부산 사상구 도로 청소 · 관측과 계산 근거', summary=summary,
                  inputs=inputs, metrics=[dict(label=f'{name} 두 지점 관측 평균', value=_shown(totals[key]['mean']), unit='µg/m³',
                      basis=f'유효 공통일 {totals[key]["days"]}/{len(daily)}일') for key, name in PM.items()],
                  rows=[], limitations=LIMITS.copy(),
                  tables={ASSUMPTIONS: assumptions, OBSERVATIONS: _observations(daily, selected),
                          OPERATIONS: work, HISTORY: version_table},
                  document=dict(region='26530', days=daily, period=[start,end], species=selected, primary=tab, totals=totals,
                      work_date=WORK_DATE.isoformat(), work_retained=retained, data_versions=versions, model_version=VERSION,
                      source_snapshot={'sources': list(SOURCES), 'observation_rows': records}, method=METHOD),
                  adapter_request=dict(fields=deepcopy(fields), question=question))
    result['tables'][CALCULATION] = [{'항목': row.label, '수치와 적용 조건': row.expression} for row in columns(result)[1]]
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if result != build(request['fields'], request['question']):
        raise ValueError('사상구 공개자료와 보관한 계산 기록이 일치하지 않습니다.')


def columns(result):
    doc = result['document']
    totals = doc['totals']
    selected = doc['species']
    first = next((row for row in doc['days'] if row['pairs'][selected] is not None), None)
    terms = []
    if first:
        for station, data in first['stations'].items():
            row = data[selected]
            terms.append(f"{station} {_n(row['total'])}÷{row['hours']} = {_n(row['mean'], 2)}")
    workings = [EquationValue(f'{first["date"]} {PM[selected]} · 시간 → 일평균', ' · '.join(terms)+' µg/m³')] if first else []
    outputs = []
    for key, name in PM.items():
        row = totals[key]
        if row['days']:
            workings.append(EquationValue(f'{name} · 공통일 평균', f"{_n(row['sum'], 4)} ÷ {row['days']} ≈ {_n(row['mean'], 2)} µg/m³"))
        outputs.append(EquationValue(f'{name} · 공개 관측', f"{_n(row['mean'], 2)} µg/m³ · {row['days']}/{len(doc['days'])}일"
                                     if row['days'] else '유효 공통일 0일'))
    return ([EquationValue(item['label'], f"{item['value']} {item['unit']}".strip()) for item in result['inputs'][:3]],
            [*workings, EquationValue('정책효과 산정 보류', '작업 전후 동일구간·대조 조건 미확인')],
            [*outputs, EquationValue('정책 적용·미적용 예측', '이 사례에 연결된 예측 없음')])

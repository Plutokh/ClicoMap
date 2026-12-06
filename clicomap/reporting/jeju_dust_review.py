"""Report the observed concentration sensitivity to KMA dust-date selection."""

from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

from clicomap.planning.documents import fingerprint
from clicomap.planning.observation_aggregation import common_daily, common_totals

from .worked_model import EquationValue, _n


KIND = 'jeju_dust_review'
VERSION = 'kma-dust-observation-sensitivity-v1'
PATH = Path(__file__).resolve().parents[1] / 'data/static/jeju_dust_observation.json'
SHA256 = '1aea82a085c763cd5310b3a0c81608be2dab7a22e1222dfc106ee4e94e3e2eae'
YEARS = (2024, 2025)
MONTHS = (3, 4, 5)
MIN_HOURS = 18
PM = {'pm10': 'PM10', 'pm25': 'PM2.5'}
GROUPS = {'urban': ('도시대기 · 이도동·연동', ('339111', '339112')),
          'roadside': ('도로변대기 · 노형로', ('339211',)),
          'background': ('국가배경농도 · 고산리', ('339312',))}
COMPARISON = '황사 목측일 포함·제외'
DAILY = '날짜별 목측과 농도'
FORECAST = '예보와 실제 관측'
EVIDENCE = '자료 출처와 적용 범위'
RECORDS = '수치 대입과 검산'
NOTES = '입력과 적용 기준'
UNIT = 'µg/m³'
METHOD = ('측정소별 일평균은 유효 시간 농도 합계 ÷ 유효 시간 수입니다. '
          '선택한 측정소 모두에서 18시간 이상 유효한 날짜만 쓰고, 지점별 일평균과 기간의 날짜별 평균에 같은 가중치를 줍니다. '
          '기상청 제주 184의 황사 목측 날짜를 해당 날짜에 연결합니다. 평균 차이는 집계 표본을 바꾼 결과입니다.')
LIMITS = [
    '황사 목측 기록이 없는 날은 황사 부재나 목측 수행을 보장하지 않습니다.',
    '날짜 구성에 따른 농도 차이는 황사의 물리적 기여량, 도로 청소 효과, 지역 배출량 또는 주민 노출 변화로 환산할 수 없습니다.',
    '청소의 효과를 비교하려면 시행 시간·노선·작업량, 교통·기상, 같은 조건의 대조 관측 또는 정책 적용·미적용 모의가 필요합니다.',
    '목측 시점의 날짜와 예보 발표 시각·대상일은 별개입니다. 제주 지역의 원문 예보에서 그 정보를 짝지을 자료는 연결되지 않았습니다.',
]


def _read():
    raw = PATH.read_bytes()
    if sha256(raw).hexdigest() != SHA256:
        raise ValueError('저장한 제주 황사·농도 자료의 지문이 일치하지 않습니다.')
    return json.loads(raw)


def _sources(year):
    return [
        dict(title=f'기상청 제주 184 · {year}년 황사 목측 날짜',
             url=f'https://www.weather.go.kr/w/hazard/dust/dust-obs-days.do?type=2&stnId=184&year={year}',
             basis='관측 · 현상', use='황사 기록 유무와 날짜'),
        dict(title='기상청 제주 184 · 황사 월별 목측 건수',
             url='https://www.weather.go.kr/w/hazard/dust/dust-obs-days.do?type=1&stnId=184',
             basis='관측 · 집계 확인', use='3~5월의 날짜표 건수와 대조'),
        dict(title='에어코리아 최종확정 시간자료',
             url='https://airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123',
             basis='관측 · 농도', use='측정소별 PM10·PM2.5 및 유효 시간'),
        dict(title='기상청 황사 실황과 모델 예측',
             url='https://www.weather.go.kr/w/hazard/dust.do',
             basis='예보 · 별도 자료', use='황사 예보의 발표 시각과 대상일 확인 경로'),
        dict(title='국가미세먼지정보센터 배출량',
             url='https://www.air.go.kr/contents/view.do?contentsId=1&menuId=24',
             basis='배출 인벤토리', use='배출원·물질별 기간 배출량. 일별 농도 또는 청소 기여분은 별도 근거 필요'),
    ]


def _records(data, station_codes, months):
    records = []
    for stamp, stations in sorted(data['days'].items()):
        if int(stamp[5:7]) not in months:
            continue
        for code in station_codes:
            first, last, n10, sum10, n25, sum25 = stations[code]
            records.append(dict(date=stamp, code=code, first_row=first, last_row=last,
                                pm10=dict(hours=n10, total=sum10), pm25=dict(hours=n25, total=sum25)))
    return records


def _summarize(daily):
    groups = {'all': daily, 'recorded': [item for item in daily if item['dust']],
              'unrecorded': [item for item in daily if not item['dust']]}
    counts = {tag: common_totals(days, PM) for tag, days in groups.items()}
    totals = {}
    for key in PM:
        values = {tag: stats[key] for tag, stats in counts.items()}
        if values['all']['days'] and values['unrecorded']['days']:
            delta = values['unrecorded']['mean'] - values['all']['mean']
        else:
            delta = None
        totals[key] = {**values, 'change': delta}
    return totals


def _value(value):
    return round(value, 2) if value is not None else None


def _readings(totals):
    return [{'물질': PM[key], '포함 평균 (µg/m³)': _value(row['all']['mean']), '포함 일수': row['all']['days'],
             '제외 평균 (µg/m³)': _value(row['unrecorded']['mean']), '제외 후 일수': row['unrecorded']['days'],
             '제외−포함 (µg/m³)': _value(row['change']),
             '목측일 평균 (µg/m³)': _value(row['recorded']['mean']), '유효 목측일': row['recorded']['days']}
            for key, row in totals.items()]


def _daily_table(daily, sites):
    return [{
        '한국 날짜': row['date'], '황사 목측': '기록 있음' if row['dust'] else '기록 없음',
        'PM10 (µg/m³)': _value(row['pairs']['pm10']), 'PM2.5 (µg/m³)': _value(row['pairs']['pm25']),
        '예보 원문·대상일': '미연결',
        '유효시간 PM10 · PM2.5': ' / '.join(
            f"{site} {row['stations'][site]['pm10']['hours']} · {row['stations'][site]['pm25']['hours']}" for site in sites),
    } for row in daily]


def _period(fields):
    year = fields.get('year', 2024)
    months = fields.get('months', MONTHS)
    if year not in YEARS or not months or any(month not in MONTHS for month in months):
        raise ValueError('제주 관측은 2024년과 2025년 3~5월을 연결했습니다. 범위 안의 연도와 월을 알려주세요.')
    normalized = sorted(set(months))
    if selected := fields.get('day'):
        stamp = date(year, *selected)
        if normalized != [stamp.month]:
            raise ValueError('조회 날짜와 월을 맞춰 주세요.')
        return year, normalized, f'{year}년 {stamp.month}월 {stamp.day}일'
    return year, normalized, f'{year}년 ' + ('봄 (3~5월)' if normalized == list(MONTHS) else ', '.join(f'{month}월' for month in normalized))


def _summary(view, period, group, events, totals):
    if view == FORECAST:
        return (f'{period} 기상청 제주 184의 황사 목측 날짜는 {len(events)}일입니다. 아래에 실제 목측 날짜와 농도를 표시했습니다. '
                '발표 시각과 대상일을 함께 확인할 예보 원문은 미연결이며, 예보와 목측의 일치 여부는 확인할 수 없습니다.')
    if view == EVIDENCE:
        return ('황사 현상은 기상청 제주 184의 목측 날짜표, 농도는 에어코리아의 측정소별 시간자료에서 확인합니다. '
                '외부 유입량과 도로 청소의 기여분을 구하려면 배출원별 모의 또는 현장·대조 자료가 필요합니다.')
    if view == DAILY:
        actual = ' · '.join(f"{PM[key]} {_n(row['all']['mean'], 2)} {UNIT}" if row['all']['days'] else f'{PM[key]} 유효 관측 부족'
                            for key, row in totals.items())
        return f'{period} {group}의 유효 관측 평균입니다. {actual}. 황사 목측은 날짜별 표에서 확인할 수 있습니다.'
    changes = []
    for key, row in totals.items():
        if row['change'] is not None:
            change = f'{row["change"]:+.2f}' if row['change'] else '0.00'
            changes.append(f"{PM[key]} {_n(row['all']['mean'], 2)} → {_n(row['unrecorded']['mean'], 2)} ({change})")
        else:
            changes.append(f'{PM[key]} 비교에 필요한 유효일 부족')
    values = ' · '.join(changes)
    if not events:
        note = '선택 기간의 목측 날짜표에 황사가 표시된 날이 없어 날짜 제외로 바뀐 표본은 없습니다.'
    elif len(events) == 1:
        note = '목측일이 한 날이므로 차이는 그 날짜를 포함했을 때의 표본 변화입니다.'
    else:
        note = '청소의 감축 효과를 계산하려면 작업과 대조 자료가 필요합니다.'
    return f'{period} {group}에서 황사 목측일 {len(events)}일을 제외한 관측 평균은 {values} {UNIT}입니다. {note}'


def build(fields, question):
    archive = _read()
    year, months, period = _period(fields)
    group = fields.get('group', 'urban')
    if group not in GROUPS:
        raise ValueError('도시대기, 노형로 도로변대기, 고산리 국가배경 중 하나를 알려주세요.')
    label, codes = GROUPS[group]
    data = archive['years'][str(year)]
    sites = {code: data['stations'][code]['name'] for code in codes}
    originals = _records(data, codes, months)
    if selected := fields.get('day'):
        stamp = date(year, *selected).isoformat()
        originals = [row for row in originals if row['date'] == stamp]
    daily = common_daily(originals, sites, PM, MIN_HOURS)
    events = set(data['event_dates'])
    for day in daily:
        day['dust'] = day['date'] in events
    selected_events = [day['date'] for day in daily if day['dust']]
    totals = _summarize(daily)
    view = fields.get('view', COMPARISON)
    sources = _sources(year)
    period_basis = '사용자 지정' if 'year' in fields else '기본 연도 · 요청 기간' if 'months' in fields else '기본 비교 기간'
    notes = [
        {'변수': '조회 연도·월', '처리': period_basis,
         '적용': period, '영향': '선택 기간의 날짜만 포함. 연도 생략 시 목측일이 더 많은 2024년 봄.'},
        {'변수': '측정망·지점', '처리': '공개 관측', '적용': label,
         '영향': '도시대기·도로변·국가배경을 섞지 않음. 선택한 지점별 시간 농도로 일평균 산출.'},
        {'변수': '황사 표기', '처리': '공개 목측 날짜', '적용': f'제주 184 · 선택 범위 {len(selected_events)}일',
         '영향': '관측 표기가 있는 날짜를 제외한 경우와 유효 관측 전체를 비교.'},
        {'변수': '유효 시간과 누락', '처리': '모형 집계 기준', '적용': f'{MIN_HOURS}시간/지점·일',
         '영향': '선택한 모든 지점이 기준을 통과해야 물질별로 같은 날짜를 포함. 농도 결측은 0으로 채우지 않음.'},
        {'변수': '예보·사업 효과', '처리': '추가 자료 필요', '적용': '예보 발표·대상일과 청소 작업·대조 기록 미연결',
         '영향': '예보 검증, 외부 유입량의 추정과 지역 정책의 감축량 산정에 각각 사용.'},
    ]
    inputs = [dict(label=row['변수'], value=row['적용'], unit='', basis=row['처리'], source=row['영향']) for row in notes]
    versions = {'통합 추출본 SHA-256': SHA256, 'KMA 날짜표 SHA-256': data['kma_sha256'],
                'KMA 월합계 SHA-256': archive['kma_monthly_sha256']}
    files = {str(month): data['air_files'][str(month)] for month in months}
    versions.update({f'AirKorea {month}월 XLSX SHA-256': book['sha256'] for month, book in files.items()})
    metrics = []
    for pollutant, row in totals.items():
        metrics.append(dict(label=f'{PM[pollutant]} · 제외−포함', value=_value(row['change']), unit=UNIT,
                            basis=f"유효 {row['all']['days']} → {row['unrecorded']['days']}일"))
    date_table = _daily_table(daily, sites.values())
    forecast_days = [row for row in date_table if row['황사 목측'] == '기록 있음']
    result = dict(kind=KIND, title='제주시 황사 목측일과 PM10·PM2.5 관측', summary=_summary(view, period, label, selected_events, totals),
                  inputs=inputs, metrics=metrics, limitations=LIMITS.copy(), rows=[],
                  tables={COMPARISON: _readings(totals), DAILY: date_table, FORECAST: forecast_days, NOTES: notes,
                          EVIDENCE: [{'자료': item['title'], '구분': item['basis'], '확인하는 값': item['use'], '원문': item['url']}
                                     for item in sources]},
                  document=dict(model_version=VERSION, region='50110', year=year, period=period, months=months, primary=view,
                                group=group, sites=sites, events=selected_events, days=daily, totals=totals, method=METHOD,
                                data_versions=versions, source_snapshot={'sources': sources, 'air_files': files,
                                    'station_rows': originals, 'station_identity': {code: data['stations'][code] for code in codes}}),
                  adapter_request=dict(fields=deepcopy(fields), question=question))
    result['tables'][RECORDS] = [{'단계': item.label, '대입·적용': item.expression} for item in columns(result)[1]]
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('제주 황사 평균과 보존한 관측·조건 기록이 일치하지 않습니다.')


def columns(result):
    doc = result['document']
    applied = [EquationValue(row['label'], row['value']) for row in result['inputs'][:4]]
    equations, output = [], []
    for key, row in doc['totals'].items():
        all_days, clean = row['all'], row['unrecorded']
        if row['change'] is None:
            if all_days['days']:
                equations.append(EquationValue(f'{PM[key]} · 포함 평균',
                    f"{_n(all_days['sum'], 4)}÷{all_days['days']} ≈ {_n(all_days['mean'], 2)} {UNIT}"))
                output.append(EquationValue(f'{PM[key]} · 실제 관측',
                    f"{_n(all_days['mean'], 2)} {UNIT} · 제외 후 유효일 부족"))
            else:
                equations.append(EquationValue(f'{PM[key]} · 평균 보류', '유효 날짜가 부족합니다.'))
                output.append(EquationValue(f'{PM[key]} · 실제 관측', '유효 날짜 부족'))
            continue
        equations.append(EquationValue(f'{PM[key]} · 포함 → 제외',
                    f"{_n(all_days['sum'], 4)}÷{all_days['days']} → {_n(clean['sum'], 4)}÷{clean['days']} {UNIT}"))
        output.append(EquationValue(f'{PM[key]} · 제외−포함',
                    f"{_n(all_days['mean'], 2)} → {_n(clean['mean'], 2)} {UNIT} · {row['change']:+.2f}"))
    equations.append(EquationValue('정책효과 산정 보류', '날짜 선택에 따른 관측 평균만 계산'))
    output.append(EquationValue('예보·정책 효과', '발표 시각·대상일 / 작업·대조 관측 필요'))
    return applied, equations, output

"""Preserve reproducible paired-day arithmetic and the monitoring evidence boundary."""

from copy import deepcopy

from clicomap.data_access.neighbor_pm import DIGEST, load_archive
from clicomap.planning.documents import fingerprint
from clicomap.planning.neighbor_pm import CITIES, DIRECTIONS, GROUPS, HALF_WIDTH, MIN_HOURS, MIN_WIND, assess


KIND = 'neighbor_pm'
TITLE = '서산·당진 PM2.5 관측 비교'
OVERVIEW, TIMELINE, SOURCES = '기간 평균', '날짜별 관측', '자료 연결'
UNIT = 'µg/m³'
REFERENCES = (
    dict(label='에어코리아 · 시간별 PM2.5 관측', coverage='2024년 12월~2025년 2월과 2025년 12월 · 도시대기 측정소 4곳',
         use='유효 시간의 합 ÷ 개수로 직접 집계', url='https://airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123'),
    dict(label='Copernicus ERA5 · 지상 10m 바람', coverage='2025년 1월 · 시군구 면적가중 재분석',
         use='한국 날짜의 시간 성분을 벡터 평균 · 현장 기상 대용', url='https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels?tab=overview'),
    dict(label='CAPSS · 배출원별 배출목록', coverage='지역·배출원·물질별 연간 통계',
         use='배출원 후보 식별 · 날짜별 사업장 가동량이나 배출량은 별도 확인', url='https://air.go.kr/contents/view.do?contentsId=1&menuId=24'),
    dict(label='한국환경공단 · 굴뚝자동측정(TMS)', coverage='굴뚝, 일시, 오염물질과 측정 결과 확인 경로',
         use='2025년 해당 시설 가동·유량과 배출 원장은 미연결', url='https://www.data.go.kr/data/15136837/fileData.do'),
)
LIMITS = (
    '측정소별 일평균은 에어코리아 한국 시간 01~24시 종료 표시 중 유효 농도 18개 이상을 사용합니다. 비교 평균에는 두 측정소가 모두 유효한 날짜를 같은 가중치로 포함합니다.',
    '해안 산업 인접·도심/내륙 그룹은 측정소 위치에 따른 이 화면의 비교 구분입니다. 도시 전체나 주민 평균 노출을 나타내려면 추가 관측과 인구가 필요합니다.',
    'ERA5 시군구 재분석을 바람 대용으로 씁니다. 방향 제외 전후는 24개 바람 성분이 모두 있고 평균 벡터 세기가 0.5m/s 이상인 공통일만 비교합니다. 나머지 날은 일자별 표에 표시합니다.',
    '바람과 함께 달라진 농도는 관측 표본의 차이입니다. 시설 가동·유량, 동시에 발생한 배출, 강수·확산과 지역 간 수송을 통제한 효과 분석은 별도입니다.',
)


def number(value, places=2):
    return '자료 미확보' if value is None else f'{value:,.{places}f}'.rstrip('0').rstrip('.')


def summary(fields,work):
    if fields.get('intent')=='sources':
        return 'PM2.5 관측과 바람 자료는 한국 날짜로 맞출 수 있어요. 일별 시설 가동·배출 원장은 추가로 확보해야 합니다.'
    if not work['period']:
        return '서산·당진의 해안 산업 인접 측정소와 도심·내륙 측정소를 각각 같은 날짜로 비교할 수 있어요.'
    if not any(group['overall']['days'] for group in work['groups'].values()):
        return '요청 기간에 두 곳 모두에서 PM2.5 일평균을 계산할 수 있는 날짜가 없습니다.'
    if work['excluded_direction']:
        filtered=[f"{GROUPS[key][0]} **{number(row['before']['gap'])} → {number(row['after']['gap'])} {UNIT}**"
                  for key,row in work['groups'].items() if row['after']['days']]
        if filtered:
            return f"{work['excluded_direction']} 계열을 제외한 뒤 당진과 서산의 평균 농도 차이예요. "+' · '.join(filtered)+'.'
        return '바람과 두 측정소 자료가 모두 있고 필터를 통과한 날짜가 없습니다. 전체 공통일 평균은 표에서 볼 수 있어요.'
    pairs=[f"{GROUPS[key][0]} 서산 **{number(row['overall']['seosan'])}** · 당진 **{number(row['overall']['dangjin'])} {UNIT}** ({row['overall']['days']}일)"
           for key,row in work['groups'].items() if row['overall']['days']]
    return '같은 날의 PM2.5 평균이에요. '+' / '.join(pairs)+'.'


def _tables(work, archive):
    overview, timeline = [], []
    for tag, part in work['groups'].items():
        group, a, b = GROUPS[tag]
        named=archive['station_versions']['2025-01']
        for label,key in (('전체 공통일','overall'),('바람 확인일 · 제외 전','before'),('바람 방향 제외 후','after')):
            if key!='overall' and not work['excluded_direction']:
                continue
            estimate=part[key]
            overview.append({'그룹':group,'비교 표본':label,'공통 일수':estimate['days'],
                             '서산 PM2.5':estimate['seosan'],'당진 PM2.5':estimate['dangjin'],'당진−서산':estimate['gap']})
        for row in part['rows']:
            state='PM 공통일 제외' if not row['paired'] else '비교 포함'
            if work['excluded_direction'] and row['paired']:
                if row['excluded'] is None:
                    state='바람 자료 또는 방향 미확인'
                elif row['excluded']:
                    state='선택한 바람 방향으로 제외'
            timeline.append({'날짜':row['date'],'그룹':group,'서산 측정소':named[a]['name'],'당진 측정소':named[b]['name'],
                             '서산 PM2.5':row['stations']['seosan']['mean'],'당진 PM2.5':row['stations']['dangjin']['mean'],
                             '당진−서산':row['gap'],'서산 유효 시간':row['stations']['seosan']['hours'],
                             '당진 유효 시간':row['stations']['dangjin']['hours'],'바람 방향(°)':row['wind']['from_deg'],
                             '바람 유효 시간':row['wind']['hours'],'포함 상태':state})
    sources=[{'공개 자료':row['label'],'확인 범위':row['coverage'],'사용 및 추가 확인':row['use']} for row in REFERENCES]
    return {OVERVIEW:overview,TIMELINE:timeline,SOURCES:sources}


def build(fields,question,archive):
    work=assess(fields,archive)
    tables=_tables(work,archive)
    metrics=[]
    for tag,part in work['groups'].items():
        for key,title in (('overall','전체 공통일'),('before','제외 전'),('after','제외 후')):
            if key!='overall' and not work['excluded_direction']:
                continue
            for side,label in (('seosan','서산'),('dangjin','당진'),('gap','당진−서산')):
                value=part[key][side]
                if value is not None:
                    metrics.append(dict(label=f'{GROUPS[tag][0]} · {title} · {label}',value=value,unit=UNIT,basis='같은 날 현장 관측'))
    inputs=[dict(label='관측 자료',value='에어코리아 도시대기 측정소',unit='',basis='실제 시간 관측',source=REFERENCES[0]['url']),
            dict(label='측정소별 일평균 최소 유효시간',value=MIN_HOURS,unit='시간',basis='일별 유효성 기준',source=REFERENCES[0]['url'])]
    if work['period']:
        inputs.append(dict(label='한국 날짜 비교 기간',value=' ~ '.join(work['period']),unit='',basis='대화 입력',source='사용자 지정'))
    if wind:=work['excluded_direction']:
        inputs.extend([dict(label='제외할 바람',value=f'{CITIES[work["wind_city"]]} · {wind} {DIRECTIONS[wind]}° ±{HALF_WIDTH}°',
                            unit='',basis='사용자 방향 · ERA5 바람 대용',source=REFERENCES[1]['url']),
                       dict(label='방향 분류 최소 벡터 세기',value=MIN_WIND,unit='m/s',basis='이 화면의 분류 기준',source=REFERENCES[1]['url'])])
    month_keys=sorted({row['date'][:7] for part in work['groups'].values() for row in part['rows']} & archive['sources'].keys())
    source_snapshot=dict(archive_sha256=DIGEST, pm_sources={month:archive['sources'][month] for month in month_keys},
                         wind_sources=archive['weather_manifest'],stations=archive['station_versions']['2025-01'],references=list(REFERENCES))
    document=dict(version='neighbor-pm-v1',work=work,source_snapshot=deepcopy(source_snapshot))
    result=dict(kind=KIND,title=TITLE,summary=summary(fields,work),metrics=metrics,inputs=inputs,rows=[],tables=tables,
                document=document,limitations=list(LIMITS),adapter_request=dict(fields=deepcopy(fields),question=question))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if result!=build(request['fields'],request['question'],load_archive()):
        raise ValueError('같은 날짜의 두 지역 농도나 바람 제외 계산이 재현되지 않습니다.')

"""Replay observations from the selected municipality and calendar period only."""

from calendar import isleap, monthrange
from math import fsum
import re

from clicomap.planning.municipal_context import validate

from .worked_model import EquationValue, _n


KIND = 'local_observations'
METHOD = '같은 시군구의 유효한 PM2.5 일별 관측값을 더해 유효일수로 나눕니다. 달력 일수는 자료 포함률의 분모입니다.'
LIMITS = [
    '보간일·결측일을 제외합니다. 이 평균은 보관 일별 집계의 유효일 평균이며 공식 월보·연보와 집계 방식이 다를 수 있습니다.',
    '참여 측정소와 관측 완결성이 날짜에 따라 달라질 수 있습니다. 고정 측정소나 개별 시설의 측정과 구분합니다.',
    '시설·도로별 효과에는 같은 대상의 시행 전후 배출 또는 활동량, 비교 기간·대조 자료와 기상 조건이 필요합니다. 관측 농도만으로 정책 감축·건강편익·실제 지출을 산정하지 않습니다.',
]


def period_rows(context, periods):
    """A requested period outside the loaded history remains a visible empty row."""
    for value in periods:
        if not re.fullmatch(r'20\d{2}(?:-(?:0[1-9]|1[0-2]))?',value):
            raise ValueError('관측 집계 기간을 연도 또는 연·월로 확인해 주세요.')
    if len(periods)>3 or sorted(set(periods))!=periods:
        raise ValueError('관측 기간을 서로 다른 세 개 이내로 알려주세요.')
    daily = context['snapshot']
    selected = periods or sorted({row['date'][:4] for row in daily})
    rows = []
    for period in selected:
        year = int(period[:4])
        expected = monthrange(year,int(period[5:]))[1] if len(period)>4 else 365+isleap(year)
        observations = [row['pm25'] for row in daily if row['date'].startswith(period) and row['status']=='observed']
        days = len(observations)
        total = fsum(observations) if days else None
        rows.append(dict(period=period, days=days, expected=expected, total=total, mean=total/days if days else None))
    return rows


def build(place, periods, observation, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    validate(observation,place['code'])
    if periods and observation['snapshot'] and observation.get('periods')!=periods:
        raise ValueError('저장한 관측이 요청한 기간과 일치하지 않습니다.')
    rows = period_rows(observation,periods)
    observed = [row for row in observation['snapshot'] if row['status']=='observed']
    bounds = f"{observed[0]['date']}~{observed[-1]['date']}" if observed else '선택 범위에서 사용할 관측 없음'
    available = [row for row in rows if row['days']]
    source = observation['source'].get('url','')
    sources = [dict(title='에어코리아 · 시군구 관측 집계의 원자료',url=source)] if source else []
    desc = [f"{place['name']}에서 선택한 범위 안의 PM2.5 유효 관측은 {bounds}입니다." if observed else
            f"{place['name']}의 보관 실측을 확인하지 못했습니다. {observation['reason']}"]
    for row in rows:
        period, days, expected = (row[key] for key in ('period','days','expected'))
        stat = f"{_n(row['mean'],2)}µg/m³ · 유효 {days}/{expected}일" if days else '선택 기간에 사용할 보관 관측 없음'
        desc.append(f"- **{period}** {stat}")
    desc.append('이 자료로 관측 농도와 자료 포함률을 확인할 수 있습니다. 검토할 시설이나 도로, 시행 기간을 알려주면 정책 효과에 더 필요한 자료를 짚어드립니다.')
    scope = ', '.join(periods) if periods else '보관된 최근 3개 달력연도'
    inputs = [_input('대상 지역',place['name'],'','사용자 지정 시군구'),_input('집계 기간',scope,'','보관 기간 조회',source),
              _input('집계에 사용한 유효 관측 범위',bounds,'','해당 시군구의 실관측 일별 집계',source)]
    metrics = [_metric(row['period']+' PM2.5 관측 평균',row['mean'],'µg/m³',f"유효 {row['days']}/{row['expected']}일") for row in available]
    table = [{'기간':row['period'],'PM2.5(µg/m³)':row['mean'],'유효일수':row['days'],'달력 일수':row['expected']} for row in rows]
    doc = dict(method=METHOD,request=dict(region=place['code'],region_name=place['name']),observation=observation,
               periods=rows,source_snapshot={'sources':sources},data_versions={'관측판본':observation['source'].get('sha256','')})
    summary = '\n\n'.join(part for part in (desc[0],'\n'.join(desc[1:-1]),desc[-1]) if part)
    return _envelope(KIND,'시군구 실측으로 확인할 수 있는 범위',summary,
                     metrics,[],inputs,doc,LIMITS,adapter_request=dict(fields=dict(place=place,periods=periods),question=question),
                     tables={'기간별 관측과 유효일':table})


def validate_result(result):
    request = result['adapter_request']
    fields = request['fields']
    if build(fields['place'],fields['periods'],result['document']['observation'],request['question'])!=result:
        raise ValueError('저장된 지역 관측의 범위 또는 유효일 집계가 일치하지 않습니다.')


def columns(result):
    inputs = [EquationValue(row['label'],str(row['value'])) for row in result['inputs']]
    equations, outputs = [], []
    for row in result['document']['periods']:
        period,days,expected = (row[key] for key in ('period','days','expected'))
        value = _n(row['mean'],2)+' µg/m³' if days else '유효 관측 없음'
        equations.append(EquationValue(period, f"{_n(row['total'],6)} ÷ {days} ≈ {value}" if days else
                                       f'유효 {days}일 · 평균 산정 보류'))
        outputs.append(EquationValue(period,f'{value} · 유효 {days}/{expected}일'))
    if not equations:
        equations.append(EquationValue('수치 계산 보류','이 지역에서 검증한 관측을 불러오지 못했습니다.'))
        outputs.append(EquationValue('공개 실측 자료','미연결'))
    return inputs,equations,outputs

"""Build and replay a descriptive comparison around a supplied date."""

from datetime import date, timedelta
from math import fsum, isfinite

from .worked_model import EquationValue, _n


KIND = 'policy_window'
DEFAULT_DAYS = 7
SERIES = {
    'pm25': ('PM2.5 관측', 'µg/m³'),
    'wind': ('10m 풍속 재분석', 'm/s'),
    'activity': ('폐기물 처리량', '톤/일'),
}
METHOD = ('시군구·한국 표준시 날짜를 맞춥니다. 기준일 전과 기준일을 포함한 이후의 기간을 같은 일수로 나누어 '
          '각 지표의 유효일 평균과 이후−이전 차이를 계산합니다.')
LIMITS = [
    '입력한 기준일을 표시합니다. 농도 차이는 관측된 변화이며 정책에 의한 감축량을 추정하려면 비교 대상과 기상 보정이 필요합니다.',
    'PM2.5는 시군구 측정소 유효 관측의 일평균입니다. 풍속은 ERA5 재분석 구역 평균이며 시설 현장 풍속과 구분합니다.',
    '처리량은 선택한 호기의 일별 공개 기록입니다. 기록에 없는 날과 0톤 표기로 운전 상태를 확인하지 못한 날은 비교 평균에서 제외합니다.',
]


def periods(daily, days):
    result = {}
    for key in SERIES:
        sides = []
        for rows in (daily[:days], daily[days:]):
            values = [row[key] for row in rows if row[key] is not None]
            total = fsum(values) if values else None
            sides.append(dict(count=len(values),total=total,mean=total/len(values) if values else None))
        before, after = sides
        change = after['mean']-before['mean'] if before['count'] and after['count'] else None
        result[key] = dict(before=before,after=after,change=change)
    return result


def build(fields, snapshot, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    anchor = date.fromisoformat(fields['anchor'])
    days = fields.get('days', DEFAULT_DAYS)
    if type(days) is not int or not 1<=days<=31:
        raise ValueError('기준일 전후의 일수를 각각 1~31일 범위로 입력해 주세요.')
    first = anchor-timedelta(days=days)
    calendar = [(first+timedelta(days=i)).isoformat() for i in range(2*days)]
    daily = snapshot['daily']
    if [row['date'] for row in daily] != calendar or any(
            type(value) not in (int,float) or not isfinite(value) or value<0
            for row in daily for key in SERIES if (value:=row[key]) is not None):
        raise ValueError('같은 날짜의 비교용 원장과 수치를 확인해 주세요.')
    if any((row['pm25'] is not None)!=(row['pm_status']=='observed') or
           (row['activity'] is not None)!=(row['activity_status']=='호기별 공개 처리량') for row in daily):
        raise ValueError('비교에 사용한 관측·가동 상태가 원장 값과 일치하지 않습니다.')
    if not fields.get('furnaces') and any(row['activity'] is not None for row in daily):
        raise ValueError('가동량을 연결한 시설·호기를 확인해 주세요.')
    if fields.get('include_wind') is False and any(row['wind'] is not None for row in daily):
        raise ValueError('재분석을 제외한 조회에는 풍속값을 사용할 수 없습니다.')
    place, source = fields['place'], snapshot['sources']
    values = periods(daily,days)
    inputs = [_input('대상 시군구',place['name'],'','대상 대기질·풍속의 동일 시군구'),
              _input('그래프 기준일',anchor.isoformat(),'KST','사용자가 제시한 비교 기준일'),
              _input('기간',days,'일씩','사용자 지정' if 'days' in fields else '기본 전후 7일 · 기준일은 이후에 포함')]
    if furnaces := fields.get('furnaces'):
        inputs.append(_input('처리량 범위','청주권 광역소각시설 · '+'·'.join(furnaces),'',
                             '청주도시공사 호기별 공개 처리량',source[-1]['url']))
    metrics, aggregate = [], []
    summary = [f"**{place['name']} · {anchor.isoformat()} 기준**으로 전후 {days}일씩 비교했습니다."]
    for key, (label,unit) in SERIES.items():
        stat = values[key]
        before, after = stat['before'], stat['after']
        low,high = before['mean'],after['mean']
        aggregate.append({'지표':label,'단위':unit,'이전 평균':low,'이후 평균':high,'이후−이전':stat['change'],
                          '이전 유효일':before['count'],'이후 유효일':after['count']})
        if low is None and high is None:
            if key=='wind' and fields.get('include_wind') is False:
                summary.append(f'- **{label}** 요청에 따라 제외')
            elif key!='activity' or furnaces:
                summary.append(f'- **{label}** 해당 기간 자료 미확보')
            continue
        if stat['change'] is not None:
            metrics.append(_metric(label+' 평균 차이',stat['change'],unit,
                                   f"이후−이전 · 유효일 {before['count']}/{days} → {after['count']}/{days}"))
        def show(mean, count):
            return f'{_n(mean,2)} {unit} ({count}/{days}일)' if count else '자료 없음'
        summary.append(f"- **{label}** {show(low,before['count'])} → {show(high,after['count'])}")
    if not furnaces:
        summary.append('가동량을 함께 보려면 시설이나 장비를 알려주세요. 확인한 대상의 공개 일별 기록을 연결합니다.')
    summary.append('기상과 가동량을 함께 보면 관측 변화의 맥락을 확인할 수 있습니다. 정책 효과를 판정하려면 별도 비교가 필요합니다.')
    table = [{'날짜':row['date'],'PM2.5(µg/m³)':row['pm25'],'PM2.5 상태':row['pm_status'],
              '측정소 수':row['stations'],'재분석 풍속(m/s)':row['wind'],'처리량(톤/일)':row['activity'],
              '처리량 상태':row['activity_status']} for row in daily]
    doc = dict(method=METHOD,request=dict(region=place['code'],region_name=place['name'],anchor=anchor.isoformat(),
               days=days,first=calendar[0],last=calendar[-1]),source_snapshot={'sources':source},daily=daily,stats=values)
    return _envelope(KIND,'기준일 전후 농도·풍속·가동 기록','\n\n'.join(summary),metrics,[],inputs,doc,LIMITS,
                     adapter_request=dict(fields=fields,question=question),
                     tables={'전후 유효일 평균':aggregate,'같은 날짜의 일별 기록':table})


def validate_result(result):
    request = result['adapter_request']
    doc = result['document']
    snapshot = dict(daily=doc['daily'],sources=doc['source_snapshot']['sources'])
    if build(request['fields'],snapshot,request['question'])!=result:
        raise ValueError('전후 비교의 저장 원장과 재계산 결과가 일치하지 않습니다.')


def columns(result):
    doc = result['document']
    days = doc['request']['days']
    inputs = [EquationValue(row['label'], str(row['value']) + (' '+row['unit'] if row['unit'] else ''))
              for row in result['inputs']]
    equations, outputs = [], []
    for key,(label,unit) in SERIES.items():
        row = doc['stats'][key]
        before, after = row['before'],row['after']
        expressions = [f"{_n(side['total'],4)} ÷ {side['count']}" if side['count'] else '유효 0일'
                       for side in (before,after)]
        means = [f"{_n(side['mean'],2)}" if side['count'] else '자료 없음' for side in (before,after)]
        equations.append(EquationValue(label+' 평균 · 이전 → 이후',' → '.join(expressions)))
        counts = f"유효 {before['count']}/{days} → {after['count']}/{days}일"
        change = row['change']
        delta = f" · 차이 {change:+.2f} {unit}" if change is not None else ''
        outputs.append(EquationValue(label, ' → '.join(means)+f' {unit}{delta} · {counts}'))
    return inputs, equations, outputs

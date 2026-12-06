"""Replay the requested dates and show their arithmetic alongside the counts."""

from datetime import date

from clicomap.planning.calendar_count import DAY_NAMES, count_days, weekday_label
from .worked_model import EquationValue


KIND = 'calendar_count'
TITLE = '정책 시행일수 계산'


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    extra = {key:fields[key] for key in ('end','days','months','excluded') if key in fields}
    work = count_days(fields['start'],weekdays=fields['weekdays'],**extra)
    if fields.get('holiday_dates_required'):
        raise ValueError('제외할 공휴일 날짜를 확인해 주세요.')
    weekdays = weekday_label(fields['weekdays'])
    period = f"{work['start']} ~ {work['end']}"
    excluded = sum(work['removed'])
    limit = ('달력의 요일만 적용합니다. 공휴일은 별도로 제외하지 않았습니다.' if not work['excluded_days'] else
             '명시한 제외일만 반영했습니다. 다른 공휴일은 요일 규칙에 따라 집계됩니다.')
    inputs = [_input('시행 날짜',period,'','양 끝 날짜 포함'),_input('시행 요일',weekdays)]
    if fields.get('end_year_basis'):
        inputs.append(_input('종료일 연도',work['end'][:4],'년',fields['end_year_basis']))
    if work['excluded_days']:
        inputs.append(_input('제외일',', '.join(work['excluded_days'])))
    metrics = [_metric('시행일수',work['active'],'일'),_metric('달력 기간',work['total'],'일'),
               _metric('요일 규칙·예외로 제외',work['total']-work['active'],'일')]
    rows = [{'요일':day+'요일','달력 일수':work['counts'][i],'요일 조건':i in fields['weekdays'],
             '추가 제외':work['removed'][i],'시행일수':work['included'][i]} for i,day in enumerate(DAY_NAMES)]
    summary = f"{period}의 달력 {work['total']:,}일 중 {weekdays} 시행일수는 **{work['active']:,}일**입니다."
    if excluded:
        summary += f' 지정한 날짜 중 적용 요일에 해당하는 {excluded:,}일을 뺐습니다.'
    return _envelope(KIND,TITLE,summary+' '+limit,metrics,rows,inputs,
                     dict(model='civil_calendar_v1',work=work,start=work['start'],end=work['end'],source_snapshot={'sources':[]}),[limit],
                     adapter_request=dict(fields=fields,question=question),tables={'요일별 계산':rows})


def validate_result(result):
    adapter = result['adapter_request']
    if build(adapter['fields'],adapter['question'])!=result:
        raise ValueError('시행일수 기록의 입력과 재계산 결과가 일치하지 않습니다.')
    return result


def columns(result):
    work = result['document']['work']
    fields = result['adapter_request']['fields']
    weeks,remainder = work['weeks'],work['remainder']
    counted = ' + '.join(str(work['counts'][day]) for day in fields['weekdays'])
    removed = sum(work['removed'])
    chosen = weekday_label(fields['weekdays'])
    if removed:
        counted = '('+counted+f') − {removed}'
        exclusions = [day for day in work['excluded_days'] if date.fromisoformat(day).weekday() in fields['weekdays']]
        chosen += ' · 제외 '+', '.join(exclusions[:2])
        if len(exclusions)>2:
            chosen += f' 외 {len(exclusions)-2:,}일'
    period = f"{work['start']} ~ {work['end']} · 양 끝 포함"
    if fields.get('end_year_basis'):
        period += ' · '+fields['end_year_basis']
    rows = (
        ('달력 기간',period,f"7 × {weeks} + {remainder} = {work['total']:,}일",work['total']),
        ('시행일수',chosen,f"{counted} = {work['active']:,}일",work['active']),
        ('요일 규칙·예외로 제외','달력 기간 전체의 요일과 지정 제외일',
         f"{work['total']:,} − {work['active']:,} = {work['total']-work['active']:,}일",work['total']-work['active']),
    )
    inputs,equations,outputs = [],[],[]
    for label,given,formula,value in rows:
        inputs.append(EquationValue(label,given))
        equations.append(EquationValue(label,formula))
        outputs.append(EquationValue(label,f'{value:,}일'))
    return inputs,equations,outputs

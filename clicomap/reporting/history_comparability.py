"""Shared calendar/observation support display from the frozen diagnostic only."""
from html import escape
from collections import Counter

LABELS={'wind_speed_mean_ms':'풍속 m/s','pblh_m':'혼합높이 m','precipitation_mm':'일강수 mm/일','temperature_2m_c':'기온 °C'}
QUALITY={'reanalysis':'재분석','asos_idw':'ASOS 관측 기반 공간 대용'}


def _mix(values):return ' · '.join(f'{day}{n}' for day,n in zip('월화수목금토일',values) if n) or '미확보'
def _number(value):return '미산출' if value is None else f'{value:,.4f}'.rstrip('0').rstrip('.')
def _same(value):return '미확보' if value is None else '같음 · 보정 아님' if value else '다름 · 보정 안 됨'


def summary(context):
    case=next((c for c in context['comparisons'] if c['left']=='case-before'),None)
    note='공고 전후3일의 달력 요일 구성이 '+('같습니다.' if case['calendar_weekday_mix_equal'] else '다릅니다.') if case else '조회기간과 과거 창의 달력·관측 지원 범위를 함께 점검했습니다.'
    return note+' 아래 PM·기상 동시 자료일은 자료 지원 범위이며, 날씨 일치·기상보정·정책 검증·신뢰도 점수가 아닙니다.'


def period_rows(context):
    def source_kinds(period):
        counts=Counter()
        for r in period['weather_source_records']:counts[QUALITY.get(r['quality_flag'],'품질 메타데이터 미확보')]+=r['valid_days']
        return ' · '.join(f'{k} {v}일' for k,v in counts.items()) or '기상 자료 미확보'
    return [dict(구간=p['label'],시작=p['start'],종료=p['end'],달력요일구성=_mix(p['calendar_weekday_counts']),
        PM유효요일구성=_mix(p['pm_weekday_counts']),PM유효일=f"{p['pm_valid_days']}/{p['expected_days']}",
        PM와4기상동시존재일=f"{p['joint_pm_all_weather_days']}/{p['expected_days']}",
        기상근거종류=source_kinds(p),기상출처일부누락일=p['weather_metadata_missing_days']) for p in context['periods']]


def source_rows(context):
    return [dict(구간=p['label'],시작=p['start'],종료=p['end'],기상종류=QUALITY.get(r['quality_flag'],'미확보'),
        기상출처=r['source'] or '미확보',원본SHA256=r['source_sha256'] or '미확보',공간집계=r['aggregation'] or '미확보',
        유효변수존재일=r['valid_days'],출처정보='확보' if r['metadata_complete'] else '일부 미확보') for p in context['periods'] for r in p['weather_source_records']]


def comparison_rows(context):
    index={p['id']:p for p in context['periods']}
    return [dict(비교=c['label'],왼쪽시작=index[c['left']]['start'],오른쪽시작=index[c['right']]['start'],
        달력요일구성=_same(c['calendar_weekday_mix_equal']),PM유효일요일구성=_same(c['valid_pm_weekday_mix_equal']),
        **{name:_number(c['full_weather_difference_right_minus_left'][field]) for field,name in LABELS.items()}) for c in context['comparisons']]


def label_rows(context):
    return [dict(구간=p['label'],시작=p['start'],교통량원문요일=' · '.join(f'{k} {v}일' for k,v in p['traffic_reported_day_labels'].items()) or '미확보',
        속도원문요일=' · '.join(f'{k} {v}일' for k,v in p['speed_reported_day_labels'].items()) or '미확보') for p in context['periods']]


def _table(rows):
    if not rows:return '<p>비교 행 없음</p>'
    keys=list(rows[0]);return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in keys)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape(str(r[k]))+'</td>' for k in keys)+'</tr>' for r in rows)+'</table></div>'


def fragment(doc):
    context=doc.get('comparability_context')
    if context is None:return ''
    return ('<h3>비교 기간의 요일·PM·기상 자료 점검</h3><p>'+escape(summary(context))+'</p>'+_table(period_rows(context))+
        '<p>기상 차이는 오른쪽−왼쪽, 양쪽 전기간이 완비된 변수만 표시합니다. 인과효과 보정이 아닙니다.</p>'+_table(comparison_rows(context))+
        '<details><summary>도로 자료의 원문 요일 표시</summary>'+_table(label_rows(context))+'</details><ul>'+
        ''.join('<li>'+escape(v)+'</li>' for v in context['limitations'])+'</ul><details><summary>PM과 분리한 기상 행의 출처·해시</summary>'+_table(source_rows(context))+'</details>')

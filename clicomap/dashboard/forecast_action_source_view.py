"""Compare archived forecast choices, operational decisions, and compute effort."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant import forecast_action_rule_question as intake
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.reporting.forecast_action_rule_replay import CUSTOM, rule_label, short_model

from .forecast_action_rule_view import _budget, _date_buttons, _dates, report
from .forecast_policy_budget_view import _table, _won


def _time(value):
    return f'{value:.3g}ms' if value is not None else '미측정'


def _name(key, row):
    return '조치별 예보' if key == CUSTOM else row['label']


def _evidence(result):
    configured = result['variants'][CUSTOM]
    common = result['variants'][result['models'][0]]
    st.caption(f'{common["label"]} → 조치별 예보')
    rows = []
    for key, row in configured['threshold_evidence'].items():
        reference = common['threshold_evidence'][key]
        rows.append({'조치': RESPONSE_ACTIONS[key], '실측 중 경보': f'{reference["caught"]} → {row["caught"]} / {row["high"]}일',
                     '기준 밖 경보': f'{reference["false_alarms"]} → {row["false_alarms"]} / {row["ordinary"]}일'})
    _table(rows, label='조치별 예보의 운영일 경보 성능')
    st.caption('각 조치의 발동 농도와 운영일 기준으로 채점했습니다. 집행 예산을 적용하기 전의 경보입니다.')


def _summary(result):
    st.caption(f'같은 예산 {_won(result["budget"])} · 실측 고농도 {result["variants"][CUSTOM]["stats"]["observed_events"]}일')
    _table([{'예보 구성': _name(key, row), '고농도 / 평상시': f'{row["stats"]["events_served"]} / {row["stats"]["non_events_served"]}일',
             '가정 집행액': _won(row['stats']['spent_krw'])}
            for key, row in result['variants'].items()], label='조치별 예보와 공통 예보의 대응 비교')


def export(status, value, context):
    result = value if status == 'summary' else value['result']
    if status not in ('summary', 'skill'):
        return report(status, value, context)
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    header = ['비교 조건', '시행안', '예보 구성', '조치', '사용 예보', '경보 기준', '운영일 실측 기준일', '경보로 잡은 기준일',
              '운영일 실측 기준 밖', '기준 밖 경보', '예산 한도(원)', '고농도 대응일', '평상시 대응일', '가정 집행액(원)',
              '예보별 CPU 중앙값 합(ms)']
    writer.writerow(header)
    for key, variant in result['variants'].items():
        stats = variant['stats']
        for action, row in variant['threshold_evidence'].items():
            writer.writerow([context, result['plan'], _name(key, variant), RESPONSE_ACTIONS[action], short_model(row['model']),
                RESPONSE_RULES[row['rule']], row['high'], row['caught'], row['ordinary'], row['false_alarms'], result['budget'],
                stats['events_served'], stats['non_events_served'], stats['spent_krw'], variant['compute_ms']])
    return stream.getvalue().encode('utf-8-sig')


def render(status, value, context, identity):
    from .conversation_workspace import _queue

    result = value if status == 'summary' else value['result']
    configured = result['variants'][CUSTOM]
    st.caption(f'{result["plan"]} · {configured["label"]}')
    if status != 'dates':
        st.caption(rule_label(configured['rules']))
    if status == 'summary':
        _summary(result)
    elif status == 'skill':
        _evidence(result)
    elif status == 'budget':
        _budget(value)
    else:
        _dates(value)
    if status != 'dates':
        times = ' · '.join(f'{_name(key, row)} {_time(row["compute_ms"])}' for key, row in result['variants'].items())
        st.caption(f'예보별 CPU 중앙값 합 · {times}. 같은 예보는 한 번만 셌습니다.')
    if status == 'summary':
        minimum, dates, skill = st.columns(3)
        minimum.button('최소 예산', key='source_budget_' + identity, on_click=_queue, args=(intake.MINIMUM,), width='stretch')
        model = result['models'][0]
        dates.button('바뀐 날짜', key='source_dates_' + identity, on_click=_queue,
                     args=(f'공통 {short_model(model)}와 달라진 날',), width='stretch')
        skill.button('경보 성능', key='source_skill_' + identity, on_click=_queue,
                     args=(intake.source_input.SKILL,), width='stretch')
    elif status == 'dates' and (value['rows'] or 'focus' in value):
        _date_buttons(value, _queue, identity)
    else:
        st.button('대응·비용 비교', key='source_summary_' + identity, on_click=_queue, args=(intake.SUMMARY,), width='stretch')
    st.download_button('CSV 저장', export(status, value, context), f'forecast-action-sources-{status}.csv',
                       'text/csv', key='source_csv_' + identity, on_click='ignore')

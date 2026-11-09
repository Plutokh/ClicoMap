"""Compare archived forecast choices, operational decisions, and compute effort."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant import forecast_action_rule_question as intake
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.reporting.forecast_action_rule_replay import CLOCK_LABELS, CUSTOM, rule_label, short_model, source_label

from .forecast_action_rule_view import _budget, _date_buttons, _dates, report
from .forecast_policy_budget_view import _table, _won


def _time(value):
    return f'{value:.3g}ms' if value is not None else '미측정'


def _name(key, row, result):
    return intake.configured_label(result) if key == CUSTOM else row['label']


def _evidence(result):
    configured = result['variants'][CUSTOM]
    common = result['variants'][result['clock_reference'] or result['models'][0]]
    st.caption(f'{common["label"]} → {intake.configured_label(result)}')
    rows = []
    for key, row in configured['threshold_evidence'].items():
        reference = common['threshold_evidence'][key]
        rows.append({'조치': RESPONSE_ACTIONS[key], '실측 중 경보': f'{reference["caught"]} → {row["caught"]} / {row["high"]}일',
                     '기준 밖 경보': f'{reference["false_alarms"]} → {row["false_alarms"]} / {row["ordinary"]}일'})
    _table(rows, label='조치별 예보의 운영일 경보 성능')
    st.caption('각 조치의 발동 농도와 운영일 기준으로 채점했습니다. 집행 예산을 적용하기 전의 경보입니다.')


def _accuracy(result):
    common = result['variants'][result['clock_reference']]
    configured = result['variants'][CUSTOM]
    st.caption(f'{common["label"]} → 조치별 관측 시점 · 같은 운영일')

    def paired(before, after, key):
        if before[key] is None or after[key] is None:
            return '해당 운영일 없음'
        return f'{before[key]:.2f} → {after[key]:.2f}'

    rows = []
    for key, row in configured['threshold_evidence'].items():
        baseline = common['threshold_evidence'][key]
        rows.append({'조치': RESPONSE_ACTIONS[key], '평균 절대오차': paired(baseline, row, 'mae'),
                     '예측구간 점수': paired(baseline, row, 'interval_score')})
    _table(rows, label='조치별 관측 시점의 예측 오차와 구간 점수')
    st.caption('값이 작을수록 오차가 적고 구간 예측이 더 좋습니다. 두 공통 시점의 값은 CSV에서 확인할 수 있습니다.')


def _summary(result):
    st.caption(f'같은 예산 {_won(result["budget"])} · 실측 고농도 {result["variants"][CUSTOM]["stats"]["observed_events"]}일')
    _table([{'비교 조건': _name(key, row, result), '고농도 / 평상시': f'{row["stats"]["events_served"]} / {row["stats"]["non_events_served"]}일',
             '가정 집행액': _won(row['stats']['spent_krw'])}
            for key, row in result['variants'].items()], label='조치별 예보와 공통 예보의 대응 비교')


def export(status, value, context):
    result = value if status == 'summary' else value['result']
    if status not in ('summary', 'skill', 'accuracy'):
        return report(status, value, context)
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    header = ['비교 조건', '시행안', '예보 구성', '조치', '사용 예보', '경보 기준', '운영일 실측 기준일', '경보로 잡은 기준일',
              '운영일 실측 기준 밖', '기준 밖 경보', '예산 한도(원)', '고농도 대응일', '평상시 대응일', '가정 집행액(원)',
              '예보별 CPU 중앙값 합(ms)', '마지막 관측일 간격(일)', '운영일 점예측 평균 절대오차',
              '운영일 예측구간 점수']
    writer.writerow(header)
    for key, variant in result['variants'].items():
        stats = variant['stats']
        for action, row in variant['threshold_evidence'].items():
            writer.writerow([context, result['plan'], _name(key, variant, result), RESPONSE_ACTIONS[action], short_model(row['model']),
                RESPONSE_RULES[row['rule']], row['high'], row['caught'], row['ordinary'], row['false_alarms'], result['budget'],
                stats['events_served'], stats['non_events_served'], stats['spent_krw'], variant['compute_ms'], row['horizon'],
                row.get('mae'), row.get('interval_score')])
    return stream.getvalue().encode('utf-8-sig')


def render(status, value, context, identity):
    from .conversation_workspace import _queue

    result = value if status == 'summary' else value['result']
    configured = result['variants'][CUSTOM]
    clock_mode = result['action_clocks'] is not None
    st.caption(f'{result["plan"]} · {configured["label"]}')
    if status != 'dates':
        if clock_mode:
            st.caption(source_label(configured['action_models']))
        else:
            st.caption(rule_label(configured['rules']))
    if status == 'summary':
        _summary(result)
    elif status == 'skill':
        _evidence(result)
    elif status == 'accuracy':
        _accuracy(result)
    elif status == 'budget':
        _budget(value)
    else:
        _dates(value)
    if status != 'dates':
        times = ' · '.join(f'{_name(key, row, result)} {_time(row["compute_ms"])}' for key, row in result['variants'].items())
        st.caption(f'예보별 CPU 중앙값 합 · {times}')
        if clock_mode:
            st.caption(intake.clock_input.SCOPE + ' 같은 모델·관측 시점은 한 번만 셌습니다.')
        else:
            st.caption('같은 예보는 한 번만 셌습니다.')
    if status == 'summary':
        minimum, dates, skill = st.columns(3)
        minimum.button('최소 예산', key='source_budget_' + identity, on_click=_queue, args=(intake.MINIMUM,), width='stretch')
        model = result['models'][0]
        reference = (f'공통 {CLOCK_LABELS[result["threshold_reference_horizon"]]}과 달라진 날' if clock_mode
                     else f'공통 {short_model(model)}와 달라진 날')
        dates.button('바뀐 날짜', key='source_dates_' + identity, on_click=_queue,
                     args=(reference,), width='stretch')
        skill.button('경보 성능', key='source_skill_' + identity, on_click=_queue,
                     args=(intake.source_input.SKILL,), width='stretch')
    elif status == 'dates' and (value['rows'] or 'focus' in value):
        _date_buttons(value, _queue, identity)
    else:
        st.button('대응·비용 비교', key='source_summary_' + identity, on_click=_queue, args=(intake.SUMMARY,), width='stretch')
    download, alternate = st.columns(2)
    download.download_button('CSV 저장', export(status, value, context), f'forecast-action-sources-{status}.csv',
                             'text/csv', key='source_csv_' + identity, on_click='ignore')
    if not clock_mode:
        alternate.button('조치별 관측 시점', key='source_clock_' + identity, on_click=_queue, args=(intake.clock_input.OPEN,))
    elif status == 'dates':
        other = next(label for label, key in intake.clock_input.REFERENCES.items() if key != value['reference'])
        alternate.button(other, key='source_clock_reference_' + identity, on_click=_queue, args=(other,))
    elif status == 'skill':
        alternate.button('오차·구간', key='source_accuracy_' + identity, on_click=_queue, args=(intake.clock_input.ACCURACY,))
    elif status in ('summary', 'budget'):
        alternate.button('사전 확정·환급', key='source_advance_' + identity, on_click=_queue, args=(intake.advance_input.OPEN,))

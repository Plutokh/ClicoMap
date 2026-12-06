"""Display the result of one controlled change to a saved operating pause."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_advance_input import PAUSE_COMPARISON, PAUSE_MODELS, SUMMARY
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

from .forecast_advance_models_view import _millions
from .forecast_advance_view import _status
from .forecast_policy_budget_view import _table, _won


def _summary(review):
    yield '전체', review['before'], review['after']
    for row in review['actions']:
        yield RESPONSE_ACTIONS[row['action']], row['before'], row['after']


def _change_label(row):
    return '중단일 변경' if row['direct'] else '연쇄 변화'


def _status_for(review, row, side):
    return _status({'closures': review['closures'][side]}, row)


def export(review, focus=None):
    stream = StringIO(newline='')
    output = csv.writer(stream)
    output.writerow(['구분', '날짜', '조치', '실측 고농도일', '변화 유형', '변경 전 고농도 대응일', '변경 후 고농도 대응일',
                     '변경 전 평상시 대응일', '변경 후 평상시 대응일', '변경 전 순집행액(원)', '변경 후 순집행액(원)',
                     '변경 전 판정', '변경 후 판정', '변경 전 확정 잔액(원)', '변경 후 확정 잔액(원)',
                     '변경 전 시행 잔액(원)', '변경 후 시행 잔액(원)', '변경 전 예약금(원)', '변경 후 예약금(원)',
                     '변경 전 환급액(원)', '변경 후 환급액(원)', '변경 전 환급일', '변경 후 환급일'])
    for label, before, after in _summary(review):
        output.writerow(['요약', None, label, None, None, before['high'], after['high'], before['ordinary'], after['ordinary'],
                         before['spent_krw'], after['spent_krw'], *([None] * 12)])
    for row in review['changed']:
        before, after = row['before'], row['after']
        if focus and after['day'] != focus:
            continue
        cash = [side.get(key) for key in ('decision_available_krw', 'service_available_krw', 'hold_krw', 'refund_krw', 'refund_credit_day')
                for side in (before, after)]
        output.writerow(['날짜', after['day'], RESPONSE_ACTIONS[after['action']], int(after['observed_high']), _change_label(row),
                         None, None, None, None, before['spent_krw'], after['spent_krw'],
                         _status_for(review, before, 'before'), _status_for(review, after, 'after'), *cash])
    return stream.getvalue().encode('utf-8-sig')


def _change_dates(review, identity, focus=None):
    groups = {}
    for row in review['changed']:
        groups.setdefault(row['after']['day'], []).append(row)
    if focus:
        chosen = focus
        if chosen not in groups:
            st.caption(f'{chosen} · 중단 변경 전후의 확정·시행 판정과 집행액이 같습니다.')
            return
        st.caption(f'시행일 {chosen} · ' + ('실측 고농도' if groups[chosen][0]['after']['observed_high'] else '평상시'))
    else:
        dates = sorted(groups, key=lambda day: (all(row['direct'] for row in groups[day]), day))
        chosen = st.selectbox('달라진 시행일', dates, format_func=lambda day: f'{day} · ' +
                              ('실측 고농도' if groups[day][0]['after']['observed_high'] else '평상시'),
                              key='pause_review_date_' + identity)
    _table([{'조치': RESPONSE_ACTIONS[row['after']['action']], '변경 전': _status_for(review, row['before'], 'before'),
             '변경 후': _status_for(review, row['after'], 'after'), '변화 유형': _change_label(row)}
            for row in groups[chosen]], label='운영 중단 변경일의 조치 판정')
    cash = []
    for label, field in (('예약금', 'hold_krw'), ('순집행액', 'spent_krw')):
        before, after = (_millions(sum(row[side][field] for row in groups[chosen])) for side in ('before', 'after'))
        cash.append(f'{label} {before} → {after}')
    st.caption('달라진 조치의 합계 · ' + ' · '.join(cash) + ' (백만 원)')


def render(value, identity):
    from .conversation_workspace import _queue

    review = value['pause_review']
    focus = value.get('focus')
    st.caption(f'같은 총예산 {_won(value["amount"])} · 실측 고농도 {review["observed_high_days"]}일')
    st.caption('현재 예보·지급·예약 조건에서 중단 일정만 비교합니다. 변경 일정은 확정 전에 알았다고 가정합니다.')
    if focus:
        view = '달라진 날짜'
    elif review['changed']:
        view = st.segmented_control('중단 비교 보기', ('요약', '달라진 날짜'), default='요약', label_visibility='collapsed',
                                    key='pause_review_panel_' + identity)
    else:
        view = '요약'
    if view == '달라진 날짜':
        _change_dates(review, identity, focus)
        st.caption('연쇄 변화는 해당 조치·날짜의 중단 조건이 같지만 확정·시행 또는 집행액이 바뀐 경우입니다.')
    else:
        _table([{'조치': label, '고농도': f'{before["high"]} → {after["high"]}', '평상시': f'{before["ordinary"]} → {after["ordinary"]}',
                 '순집행액': f'{_millions(before["spent_krw"])} → {_millions(after["spent_krw"])}'}
                for label, before, after in _summary(review)], label='운영 중단 변경 전후 대응과 비용')
        days = len({row['after']['day'] for row in review['changed']})
        spill = len({row['after']['day'] for row in review['changed'] if not row['direct']})
        st.caption(f'변경 전 → 후 · 금액 백만 원 · 달라진 날짜 {days}일, 이 중 연쇄 변화 {spill}일')
        if value['target'] is not None:
            first, last = (review[side]['minimum'] for side in ('before', 'after'))
            st.caption('목표 최소 예산 · ' + ' → '.join(_won(amount) if amount is not None else '목표 미충족' for amount in (first, last)))
    download, models, back = st.columns(3)
    download.download_button('CSV 저장', export(review, focus), 'forecast-pause-review.csv', 'text/csv',
                             key='pause_review_csv_' + identity, on_click='ignore')
    models.button('예보별로 보기', key='pause_review_models_' + identity, on_click=_queue, args=(PAUSE_MODELS,))
    back_label = PAUSE_COMPARISON if focus else SUMMARY
    back.button(back_label, key='pause_review_back_' + identity, on_click=_queue, args=(back_label,))

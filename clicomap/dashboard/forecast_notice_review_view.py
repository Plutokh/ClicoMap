"""Display notice-date comparisons and the associated cash movements."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_advance_input import SUMMARY
from clicomap.assistant.forecast_advance_notice_input import MODELS
from clicomap.assistant.forecast_notice_search_input import OPEN as NOTICE_SEARCH
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_notice_review import SIDES, matches_day

from .forecast_advance_models_view import _millions, notice_caption
from .forecast_advance_view import STATUS
from .forecast_policy_budget_view import _table, _won


def _status(review, side, row):
    if (side == 'early' and row['status'] == 'calendar'
            and any(item.covers(row['day'], row['action']) for item in review['notices'])):
        return '예약 전 중단 확정'
    return STATUS[row['status']]


def export(review, focus=None):
    stream = StringIO(newline='')
    output = csv.DictWriter(stream, fieldnames=[
        '구분', '방식', '날짜', '조치', '공지일', '중단 시작일', '중단 종료일', '실측 고농도일', '판정',
        '고농도 대응일', '평상시 대응일', '목표 최소 예산(원)', '확정일', '확정 전 잔액(원)', '시행 전 잔액(원)',
        '취소일', '예약금(원)', '환급 예정액(원)', '환급 예정일', '기간 내 입금액(원)', '순집행액(원)',
        '누적 지급액(원)', '마감 잔액(원)', '마감 예약금(원)', '마감 환급 대기액(원)', '적용 공지일',
        '적용 중단 시작일', '적용 중단 종료일', '공지 취소 건수', '공지 취소 비용(원)'])
    output.writeheader()
    shared = {}
    for part in review['notice_breakdown']:
        notice = part['notice']
        dates = {'공지일': notice.announced, '중단 시작일': notice.start, '중단 종료일': notice.end}
        if len(review['notices']) == 1:
            shared = dates
        else:
            output.writerow({'구분': '공지 조건', '조치': RESPONSE_ACTIONS[notice.action],
                             '공지 취소 건수': part['cancelled'], '공지 취소 비용(원)': part['retained'], **dates})
    for method, row in review['stats'].items():
        output.writerow({'구분': '요약', '방식': method, '고농도 대응일': row['high'], '평상시 대응일': row['ordinary'],
                         '순집행액(원)': row['spent_krw'], '목표 최소 예산(원)': row.get('minimum'), **shared})
    for group in review['rows']:
        if focus and not matches_day(group, focus):
            continue
        for side, method in SIDES.items():
            row = group[side]
            output.writerow({'구분': '조치', '방식': method, '날짜': row['day'], '조치': RESPONSE_ACTIONS[row['action']],
                             '실측 고농도일': int(row['observed_high']), '판정': _status(review, side, row),
                             '확정일': row['decision_day'], '확정 전 잔액(원)': row.get('decision_available_krw'),
                             '시행 전 잔액(원)': row.get('service_available_krw'), '취소일': row.get('cancelled_on'),
                             '예약금(원)': row['hold_krw'], '환급 예정액(원)': row['refund_krw'],
                             '환급 예정일': row.get('refund_credit_day'), '기간 내 입금액(원)': row.get('refund_credited_krw', 0),
                             '순집행액(원)': row['spent_krw'], '적용 공지일': row.get('notice_day'),
                             '적용 중단 시작일': row.get('notice_start'), '적용 중단 종료일': row.get('notice_end'), **shared})
    for day, methods in sorted(review['balances'].items()):
        if focus and day != focus:
            continue
        for method, row in methods.items():
            output.writerow({'구분': '일 마감', '방식': method, '날짜': day, '누적 지급액(원)': row['released_krw'],
                             '마감 잔액(원)': row['available_krw'], '마감 예약금(원)': row['held_krw'],
                             '마감 환급 대기액(원)': row['pending_refund_krw'], '순집행액(원)': row['spent_krw'], **shared})
    return stream.getvalue().encode('utf-8-sig')


def _summary(review, target):
    _table([{'방식': method, '고농도': row['high'], '평상시': row['ordinary'], '순집행액': _millions(row['spent_krw'])}
            for method, row in review['stats'].items()], label='공지 시점별 대응일과 비용')
    st.caption(f'지정일 공지 · 예약 취소 {review["cancelled"]}건 · 취소 비용 {_won(review["retained"])}')
    st.caption(f'공지 취소 환급 · 기간 내 입금 {_won(review["credited"])} · 대기 {_won(review["pending"])}')
    if target is not None:
        minimum = ' · '.join(f'{label} ' + (_won(row['minimum']) if row['minimum'] is not None else '목표 미충족')
                             for label, row in review['stats'].items())
        st.caption(f'목표 최소 예산 · {minimum}')


def _details(review, day, identity):
    if not day:
        notice_days = {item.announced for item in review['notices']}
        days = set(notice_days)
        for group in review['rows']:
            row = group['dated']
            days.add(row['day'])
            if row.get('refund_credit_day') in review['balances']:
                days.add(row['refund_credit_day'])
        choices = sorted(days, key=lambda item: (item not in notice_days, item))
        day = st.selectbox('확인할 날짜', choices, key='notice_review_date_' + identity)
    st.caption(f'{day} 마감 · 아래 금액은 백만 원')
    if methods := review['balances'].get(day):
        _table([{'방식': method, '잔액': _millions(row['available_krw']), '예약금': _millions(row['held_krw']),
                 '환급 대기': _millions(row['pending_refund_krw'])}
                for method, row in methods.items()], label='공지 시점별 날짜 마감 잔액')
    groups = sorted((group for group in review['rows'] if matches_day(group, day)),
                    key=lambda group: group['dated']['status'] != 'notice_cancelled')
    for group in groups[:2]:
        row = group['dated']
        timing = f' · 취소 {row["cancelled_on"]}' if row.get('cancelled_on') else ''
        if credit := row.get('refund_credit_day'):
            timing += f' · 환급 {_won(row["refund_krw"])} ({credit})'
        earlier, dated = _status(review, 'early', group['early']), _status(review, 'dated', row)
        changed = f'{earlier} → {dated}' if earlier != dated else dated
        st.caption(f'{row["day"]} {RESPONSE_ACTIONS[row["action"]]} · {changed}{timing}')
    if len(groups) > 2:
        st.caption(f'관련 조치 {len(groups)}건의 전체 내역은 CSV에서 확인할 수 있습니다.')


def render(value, identity):
    from .conversation_workspace import _queue

    review = value['notice_review']
    notices, focus = review['notices'], value.get('focus')
    st.caption(notice_caption(notices))
    st.caption('공지일의 새 예약과 시행 결제 전에 취소합니다. 순집행액은 백만 원입니다.')
    tabs = ('요약', '공지 일정', '날짜별 잔액') if len(notices) > 1 else ('요약', '날짜별 잔액')
    view = '날짜별 잔액' if focus else st.segmented_control('공지 비교 보기', tabs, default='요약',
                    label_visibility='collapsed', key='notice_review_panel_' + identity)
    if view == '날짜별 잔액':
        _details(review, focus, identity)
    elif view == '공지 일정':
        rows = []
        for part in review['notice_breakdown']:
            notice = part['notice']
            stop = notice.start if notice.start == notice.end else f'{notice.start}–{notice.end}'
            rows.append({'조치': RESPONSE_ACTIONS[notice.action], '공지일 / 중단일': f'{notice.announced} / {stop}',
                         '취소': f'{part["cancelled"]}건 · {_millions(part["retained"])}'})
        _table(rows, label='조치별 중단 공지 일정')
        st.caption('취소 비용은 백만 원입니다. 중단일이 겹치면 해당 조치에 먼저 적용되는 공지를 사용합니다.')
    else:
        _summary(review, value['target'])
    download, models, dates, back = st.columns(4)
    download.download_button('CSV 저장', export(review, focus), 'forecast-pause-notice.csv', 'text/csv',
                             key='notice_review_csv_' + identity, on_click='ignore')
    models.button('예보별로 보기', key='notice_review_models_' + identity, on_click=_queue, args=(MODELS,))
    dates.button('공지일 후보', key='notice_review_search_' + identity, on_click=_queue, args=(NOTICE_SEARCH,))
    back.button(SUMMARY, key='notice_review_back_' + identity, on_click=_queue, args=(SUMMARY,))

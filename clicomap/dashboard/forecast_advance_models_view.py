"""Show deployment outcomes and forecast evidence in separate compact views."""
import csv
from dataclasses import asdict
from io import StringIO
import json

import streamlit as st

from clicomap.assistant.forecast_advance_input import PAUSE_COMPARISON, SUMMARY
from clicomap.assistant.forecast_advance_notice_input import SUMMARY as NOTICE_SUMMARY
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_action_rule_replay import CLOCK_LABELS

from .forecast_policy_budget_view import _table, _won


def notice_caption(notices):
    first, last = notices[0], notices[-1]
    if len(notices) == 1:
        return f'{RESPONSE_ACTIONS[first.action]} · {first.announced} 공지 · {first.start}–{first.end} 중단'
    days = first.announced if first.announced == last.announced else f'{first.announced}–{last.announced}'
    return f'중단 공지 {len(notices)}건 · 공지일 {days}'


def export(review):
    stream = StringIO(newline='')
    output = csv.writer(stream)
    notices = review.get('notices', ())
    single = notices[0] if len(notices) == 1 else None
    basis = ['비교 기준'] if review.get('pause_changed') or notices else []
    extra_fields = ['공지일', '중단 시작일', '중단 종료일', '기존 일정 고농도 대응일', '기존 일정 평상시 대응일',
                    '기존 일정 순집행액(원)', '기존 일정 목표 최소 예산(원)', '지정일 공지 취소 건수',
                    '지정일 공지 취소 비용(원)', '기간 내 입금된 환급(원)', '마감 환급 대기액(원)'] if notices else []
    calendar = []
    if len(notices) > 1:
        extra_fields.append('공지 목록(JSON)')
        calendar.append(json.dumps([asdict(item) for item in notices], ensure_ascii=False))
    before_label, after_label = ('예약 전 공지', '지정일 공지') if notices else ('기존', '변경')

    def paired(label):
        return [f'{before_label} {label}', f'{after_label} {label}']

    output.writerow([*basis, '예보', '총예산(원)', '관측 고농도일', *paired('고농도 대응일'), *paired('평상시 대응일'),
                     *paired('순집행액(원)'), '목표 고농도 대응일', '목표 평상시 상한',
                     *paired('목표 최소 예산(원)'), '마지막 관측 시점(일 전)', '채점 고농도일',
                     '고농도 MAE', '고농도 과소예측 비율', '구간 포함률', '평균 구간 폭', '구간 점수', '별도 CPU 1건 중앙값(ms)',
                     *extra_fields])
    prefix = ['예약 전 공지 → 지정일 공지'] if notices else ['운영 중단 전후'] if basis else []
    for row in review['rows']:
        before, after = row['before'], row['after']
        extra = []
        if notices:
            regular = row['regular']
            cash = row['cancellation']
            dates = [single.announced, single.start, single.end] if single else [None] * 3
            extra = [*dates, regular['high'], regular['ordinary'], regular['spent_krw'], regular.get('minimum'),
                     cash['cancelled'], cash['retained'], cash['credited'], cash['pending'], *calendar]
        for horizon, metrics in row['metrics'].items():
            output.writerow([*prefix, row['label'], review['amount'], review['event_days'], before['high'], after['high'], before['ordinary'],
                             after['ordinary'], before['spent_krw'], after['spent_krw'], review['target'], review['max_ordinary'],
                             before.get('minimum'), after.get('minimum'), horizon, metrics['n'], metrics['mae'], metrics['under_rate'],
                             metrics['coverage'], metrics['width'], metrics['interval_score'], metrics['cpu_ms'], *extra])
    return stream.getvalue().encode('utf-8-sig')


def _millions(amount):
    return f'{amount / 1_000_000:,.6f}'.rstrip('0').rstrip('.')


def _policy_rows(review):
    rows = []
    notice = review.get('notices')
    changed = review['payout_changed'] or review.get('pause_changed') or notice
    for record in review['rows']:
        before, after = record['before'], record['after']
        values = (record['regular'], before, after) if notice else (before, after) if changed else (after,)
        row = {'예보': record['label']}
        for label, key, formatter in (('고농도', 'high', str), ('평상시', 'ordinary', str), ('순집행액', 'spent_krw', _millions)):
            row[label] = ' → '.join(formatter(value[key]) for value in values)
        if review['target'] is not None:
            minima = values if notice else (after,)
            row['목표 최소 예산'] = ' → '.join(_millions(value['minimum']) if value['minimum'] is not None else '목표 미충족' for value in minima)
        rows.append(row)
    return rows


def _accuracy_rows(review, horizon):
    rows = []
    for row in review['rows']:
        metrics = row['metrics'][horizon]
        n = metrics['n']
        cpu = metrics['cpu_ms']
        rows.append({'예보': row['label'], 'MAE / 구간 점수': f'{metrics["mae"]:.2f} / {metrics["interval_score"]:.2f}' if n else '고농도 관측 없음',
                     '포함률 / 평균 폭': f'{metrics["coverage"]:.0%} / {metrics["width"]:.2f}' if n else '고농도 관측 없음',
                     'CPU ms': f'{cpu:.2f}' if cpu is not None else '측정 없음'})
    return rows


def render(review, identity):
    from .conversation_workspace import _queue
    from . import forecast_notice_model_date_view as date_view

    st.caption(f'총예산 {_won(review["amount"])} · 실측 고농도 {review["event_days"]}일 / {review["archive_days"]}일')
    notices = review.get('notices', ())
    tabs = ('대응·집행', '취소·환급', date_view.PANEL, '예보 오차·시간') if notices else ('대응·집행', '예보 오차·시간')
    if notices:
        st.caption(notice_caption(notices))
    default = date_view.PANEL if review.get('focus') else '대응·집행'
    view = st.segmented_control('예보 비교 보기', tabs, default=default,
                                label_visibility='collapsed', key='advance_model_panel_' + identity)
    date_result = None
    if view == '예보 오차·시간':
        horizons = review['horizons']
        horizon = (st.segmented_control('마지막 관측일', horizons, format_func=CLOCK_LABELS.get, default=horizons[0],
                                        label_visibility='collapsed', key='advance_model_clock_' + identity) or horizons[0])
        _table(_accuracy_rows(review, horizon), label='고농도일 예측 오차·구간과 별도 CPU 측정')
        st.caption('MAE와 평균 폭은 µg/m³입니다. CPU는 미리 준비한 입력 1건의 별도 측정값입니다.')
    elif view == '취소·환급':
        rows = []
        for row in review['rows']:
            cash = row['cancellation']
            rows.append({'예보': row['label'], '취소 건수': cash['cancelled'], '취소 비용': _millions(cash['retained']),
                         '입금 / 대기': f'{_millions(cash["credited"])} / {_millions(cash["pending"])}'})
        _table(rows, label='지정일 공지 후 예보별 예약 취소 비용과 환급')
        st.caption('지정일 공지로 취소된 예약만 포함 · 금액 단위 백만 원')
    elif view == date_view.PANEL:
        date_result = date_view.render(review, identity)
    else:
        basis = ('기존 일정 → 예약 전 공지 → 지정일 공지' if notices else
                 '운영 중단 변경 전 → 후' if review.get('pause_changed') else
                 '기존 → 변경 지급일' if review['payout_changed'] else '기존 지급 일정')
        st.caption(f'{basis} · 금액 단위 백만 원 · 각 예보를 모든 조치에 동일하게 적용')
        table_label = '같은 공지 조건에서 예보별 대응일과 집행액' if notices else '같은 지급 조건에서 예보별 대응일과 집행액'
        _table(_policy_rows(review), label=table_label)
        st.caption('대응일과 순집행액은 저장한 예약·환급 조건을 적용한 과거 모의 결과입니다.')
    if review['omitted']:
        st.caption(f'이 비교의 관측 시점에 자료가 부족한 예보 · {", ".join(review["omitted"])}')
    download, back = st.columns(2)
    payload, filename = ((date_view.export(*date_result), 'forecast-notice-model-date.csv') if date_result
                         else (export(review), 'forecast-advance-models.csv'))
    download.download_button('CSV 저장', payload, filename, 'text/csv',
                             key='advance_models_csv_' + identity, on_click='ignore')
    back_label = NOTICE_SUMMARY if notices else PAUSE_COMPARISON if review.get('pause_changed') else SUMMARY
    back.button(back_label, key='advance_models_back_' + identity, on_click=_queue, args=(back_label,))

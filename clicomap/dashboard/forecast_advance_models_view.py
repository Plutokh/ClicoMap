"""Show deployment outcomes and forecast evidence in separate compact views."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_advance_input import PAUSE_COMPARISON, SUMMARY
from clicomap.reporting.forecast_action_rule_replay import CLOCK_LABELS

from .forecast_policy_budget_view import _table, _won


def export(review):
    stream = StringIO(newline='')
    output = csv.writer(stream)
    basis = ['비교 기준'] if review.get('pause_changed') else []
    output.writerow([*basis, '예보', '총예산(원)', '관측 고농도일', '기존 고농도 대응일', '변경 고농도 대응일', '기존 평상시 대응일',
                     '변경 평상시 대응일', '기존 순집행액(원)', '변경 순집행액(원)', '목표 고농도 대응일', '목표 평상시 상한',
                     '기존 목표 최소 예산(원)', '변경 목표 최소 예산(원)', '마지막 관측 시점(일 전)', '채점 고농도일',
                     '고농도 MAE', '고농도 과소예측 비율', '구간 포함률', '평균 구간 폭', '구간 점수', '별도 CPU 1건 중앙값(ms)'])
    for row in review['rows']:
        before, after = row['before'], row['after']
        for horizon, metrics in row['metrics'].items():
            output.writerow([*(['운영 중단 전후'] if basis else []), row['label'], review['amount'], review['event_days'], before['high'], after['high'], before['ordinary'],
                             after['ordinary'], before['spent_krw'], after['spent_krw'], review['target'], review['max_ordinary'],
                             before.get('minimum'), after.get('minimum'), horizon, metrics['n'], metrics['mae'], metrics['under_rate'],
                             metrics['coverage'], metrics['width'], metrics['interval_score'], metrics['cpu_ms']])
    return stream.getvalue().encode('utf-8-sig')


def _millions(amount):
    return f'{amount / 1_000_000:,.6f}'.rstrip('0').rstrip('.')


def _policy_rows(review):
    rows = []
    changed = review['payout_changed'] or review.get('pause_changed')
    for record in review['rows']:
        before, after = record['before'], record['after']
        row = {'예보': record['label']}
        for label, key, formatter in (('고농도', 'high', str), ('평상시', 'ordinary', str), ('순집행액', 'spent_krw', _millions)):
            current = formatter(after[key])
            row[label] = f'{formatter(before[key])} → {current}' if changed else current
        if review['target'] is not None:
            row['목표 최소 예산'] = _millions(after['minimum']) if after['minimum'] is not None else '목표 미충족'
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

    st.caption(f'총예산 {_won(review["amount"])} · 실측 고농도 {review["event_days"]}일 / {review["archive_days"]}일')
    view = st.segmented_control('예보 비교 보기', ('대응·집행', '예보 오차·시간'), default='대응·집행',
                                label_visibility='collapsed', key='advance_model_panel_' + identity)
    if view == '예보 오차·시간':
        horizons = review['horizons']
        horizon = (st.segmented_control('마지막 관측일', horizons, format_func=CLOCK_LABELS.get, default=horizons[0],
                                        label_visibility='collapsed', key='advance_model_clock_' + identity) or horizons[0])
        _table(_accuracy_rows(review, horizon), label='고농도일 예측 오차·구간과 별도 CPU 측정')
        st.caption('MAE와 평균 폭은 µg/m³입니다. CPU는 미리 준비한 입력 1건의 별도 측정값입니다.')
    else:
        basis = ('운영 중단 변경 전 → 후' if review.get('pause_changed') else
                 '기존 → 변경 지급일' if review['payout_changed'] else '기존 지급 일정')
        st.caption(f'{basis} · 금액 단위 백만 원 · 각 예보를 모든 조치에 동일하게 적용')
        _table(_policy_rows(review), label='같은 지급 조건에서 예보별 대응일과 집행액')
        st.caption('대응일과 순집행액은 저장한 예약·환급 조건을 적용한 과거 모의 결과입니다.')
    if review['omitted']:
        st.caption(f'이 비교의 관측 시점에 자료가 부족한 예보 · {", ".join(review["omitted"])}')
    download, back = st.columns(2)
    download.download_button('CSV 저장', export(review), 'forecast-advance-models.csv', 'text/csv',
                             key='advance_models_csv_' + identity, on_click='ignore')
    back_label = PAUSE_COMPARISON if review.get('pause_changed') else SUMMARY
    back.button(back_label, key='advance_models_back_' + identity, on_click=_queue, args=(back_label,))

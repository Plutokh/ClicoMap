"""Compact same-date forecast evidence alongside a budget decision."""
import csv
from io import StringIO

import streamlit as st

from clicomap.planning.forecast_decision import RESPONSE_RULES
from clicomap.reporting.forecast_action_rule_replay import short_model

from .forecast_policy_budget_view import _table


def export(evidence):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['비교 시작일', '비교 종료일', '실측 분류 기준', '공통 경보값', '마지막 관측까지 간격(일)', '예보', '평가일',
                     '평균절대오차(µg/m³)', '평균 구간 폭(µg/m³)', '구간 점수', '실측 기준일', '실측 기준일 포함',
                     '실측 기준일 과소예측률', '경보 미탐일', '경보 오탐일', '별도 CPU 추론 중앙값(ms)', '추론 측정 범위'])
    fields = ('n', 'mae', 'width', 'interval_score', 'event_n', 'event_hits', 'event_under_rate', 'misses', 'false_alarms', 'cpu_ms')
    for row in evidence['rows']:
        writer.writerow([*evidence['window'], evidence['threshold'], RESPONSE_RULES[evidence['rule']], row['horizon'],
                         short_model(row['model']), *(row[key] for key in fields), evidence['timing_scope']])
    return stream.getvalue().encode('utf-8-sig')


def render(evidence, identity):
    clock, mode = st.columns(2)
    horizon = clock.selectbox('예보에 쓴 관측 시점', evidence['horizons'], format_func=lambda days: '전날 자료' if days == 1 else '이틀 전 자료',
                              label_visibility='collapsed', key='notice_forecast_horizon_' + identity)
    panel = mode.segmented_control('예보 성능 보기', ('오차·범위', '경보·시간'), default='오차·범위',
                                   label_visibility='collapsed', key='notice_forecast_skill_' + identity)
    scores = [row for row in evidence['rows'] if row['horizon'] == horizon]
    if panel == '경보·시간':
        table = [{'예보': short_model(row['model']), '미탐': f'{row["misses"]}일', '오탐': f'{row["false_alarms"]}일',
                  '1건 ms': '미측정' if row['cpu_ms'] is None else f'{row["cpu_ms"]:.3g}'} for row in scores]
        st.caption(f'공통 경보 · {RESPONSE_RULES[evidence["rule"]]} {evidence["threshold"]} · CPU 추론만 별도 측정')
    else:
        table = [{'예보': short_model(row['model']), '평균절대오차': f'{row["mae"]:.2f}', '기준일 포함': f'{row["event_hits"]}/{row["event_n"]}',
                  '구간 점수': f'{row["interval_score"]:.2f}'} for row in scores]
        st.caption(f'실측 {evidence["threshold"]}인 날 {scores[0]["event_n"]}일 · 평균오차와 구간 점수는 낮을수록 좋습니다.')
    _table(table, label='같은 날짜와 관측 시점의 예보 성능')
    st.caption(f'같은 관측 {scores[0]["n"]}일 · 조치별 경보와 운영 조건은 예산 계산에 반영했습니다.')
    st.download_button('예보 근거 CSV', export(evidence), 'forecast-notice-model-evidence.csv', 'text/csv',
                       key='notice_forecast_evidence_csv_' + identity, on_click='ignore')

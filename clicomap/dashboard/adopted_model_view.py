"""Verification of the forecast actually used in the historical outlook."""
import csv
from io import StringIO

import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook

from .theme import style_fig


def monthly_scores(evaluation):
    return [{'period': key, **period['hybrid']} for key, period in sorted(evaluation['by_period'].items())
            if key != 'all']


def monthly_figure(rows):
    figure = go.Figure()
    for label, value, count, color in [('전체 관측', 'coverage', 'n', '#447d7a'),
                                        ('고농도 관측', 'high_coverage', 'high_n', '#9a653c')]:
        figure.add_scatter(x=[row['period'] for row in rows], y=[100*row[value] for row in rows],
                           customdata=[row[count] for row in rows], name=label, mode='lines+markers',
                           line=dict(color=color),
                           hovertemplate='%{x} · %{y:.1f}%<br>관측 %{customdata:,}건<extra></extra>')
    figure.add_hline(y=90, line_dash='dot', line_color='#777b78')
    figure.update_layout(height=155, margin=dict(l=5, r=5, t=12, b=5),
                         legend=dict(orientation='h', y=1.19),
                         yaxis=dict(title='포함률', range=[0, 105], ticksuffix='%'),
                         xaxis=dict(type='category'))
    return style_fig(figure)


def monthly_csv(rows):
    stream = StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode('utf-8-sig')


def render(evaluation, *, show_months=False):
    protocol = evaluation['protocol']
    adopted = evaluation['by_period']['all']['hybrid']
    start, end = protocol['evaluation_start'], protocol['evaluation_end']
    st.caption(f'다음날 PM2.5 과거 재현 · {start}~{end} · 전국 {adopted["regions"]}개 시군구 · '
               f'관측 {adopted["n"]:,}건 중 고농도 {adopted["high_n"]:,}건')
    error, overall, high = st.columns(3)
    error.metric('평균 절대오차', f'{adopted["mae"]:.2f} µg/m³',
                 help='예측값과 실제 관측값의 차이 크기를 평균한 값입니다.')
    overall.metric('전체 범위 포함률', f'{adopted["coverage"]:.1%}')
    high.metric('고농도일 범위 포함률', f'{adopted["high_coverage"]:.1%}')
    difference = 100*(adopted['coverage']-.90)
    relation = '목표와 같은 수준이었습니다.'
    if round(abs(difference), 1):
        relation = f'목표보다 {abs(difference):.1f}%p ' + ('낮았습니다.' if difference < 0 else '높았습니다.')
    st.caption(f'예측 범위 목표는 90%입니다. 실제 전체 포함률은 {relation} '
               '포함률은 지역별 값의 중앙값입니다.')
    rows = monthly_scores(evaluation)
    if show_months:
        st.plotly_chart(monthly_figure(rows), theme=None, width='stretch', key='cw_adopted_monthly_skill',
                        config={'displayModeBar': False})
        st.caption('월별 포함률 · 점선은 목표 90% · 고농도는 각 지역 학습기간의 상위 20% 기준 초과')
    with st.popover('채택 근거와 검증 범위'):
        baseline = evaluation['by_period']['all']['baseline']
        st.write('앱의 기존 점예측을 중심으로 사용합니다. 직전 96일 관측을 받은 Timestral의 하단·상단 간격을 '
                 '그 중심에 옮겨 예상 범위를 계산합니다.')
        st.write(f'점예측은 같고, 고농도일 범위 포함률이 {baseline["high_coverage"]:.1%}에서 '
                 f'{adopted["high_coverage"]:.1%}로 늘었습니다. 평균 범위 폭은 '
                 f'{baseline["width"]:.2f} → {adopted["width"]:.2f}µg/m³, 범위 밖 오차까지 반영한 구간 점수는 '
                 f'{baseline["interval_score"]:.2f} → {adopted["interval_score"]:.2f}였습니다. 구간 점수는 낮을수록 좋습니다.')
        st.write('2025년 자료로 결합 방식을 정한 뒤 2026년 1~4월 자료로 평가했습니다. 고농도 기준은 '
                 '각 시군구의 2018~2023년 학습 관측 상위 20%입니다.')
        st.write('이 검증은 과거 관측과 기상 재분석을 사용했습니다. 실시간 자료가 들어온 시각과 '
                 '여름·가을의 동일 모형 성능은 추가 확인이 필요합니다.')
        st.download_button('채택 모형 월별 검증 CSV', monthly_csv(rows), 'adopted-outlook-monthly-validation.csv',
                           'text/csv', key='adopted_model_monthly_csv', on_click='ignore')


def render_overview():
    try:
        _, _, evaluation = load_outlook(DataPaths.from_environment())
    except (OSError, ValueError, KeyError, TypeError):
        st.info('이 환경에서는 검증된 다음날 농도 자료를 열 수 없습니다.')
        return
    render(evaluation, show_months=True)
    st.caption('위 수치는 농도 예측의 성능입니다. 정책 효과는 공개 사례와 이번 질문의 계산 근거에서 별도로 확인할 수 있습니다.')

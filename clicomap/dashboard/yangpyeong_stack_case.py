"""Show which observations can support a stack-emissions comparison."""
import plotly.graph_objects as go
import streamlit as st

from ..data_access import yangpyeong_stack_history as history
from .theme import style_fig


def figure(values, unit, show_extrema):
    years = [row['year'] for row in values]
    averages = [row['mean'] for row in values]
    chart = go.Figure(go.Scatter(x=years, y=averages, name='공표 평균', mode='lines+markers'))
    if show_extrema:
        chart.add_scatter(x=years, y=[row['maximum'] for row in values], name='공표 최댓값', mode='markers')
        chart.add_scatter(x=years, y=[row['minimum'] for row in values], name='공표 최솟값', mode='markers')
    chart.update_xaxes(tickvals=years)
    chart.update_layout(height=174, yaxis_title=unit, legend=dict(orientation='h', y=1.12),
                        margin=dict(l=5, r=5, t=10, b=6))
    return style_fig(chart)


def _budget():
    st.caption('2023~2025년 소각시설 운영 결산 · 단위 백만원')
    settled = history.settlement_rows(history.SETTLEMENTS)
    st.dataframe([
        {'회계연도': row['year'], '운영 예산현액': row['budget_krw'] / 1e6,
         '운영 실제 지출': row['spent_krw'] / 1e6, '운영 집행잔액': row['balance_krw'] / 1e6,
         '증설 이월액': row['expansion_carryover_krw'] / 1e6, '결산서': row['source']}
        for row in settled
    ], hide_index=True, width='stretch', column_config={'결산서': st.column_config.LinkColumn(display_text='양평군 원문')})
    st.caption('2023~2025년 증설사업비 322.95백만원은 각 결산에서 전액 다음 해로 이월됐습니다. 운영 결산은 시설 전체 비용이며 계절관리제에 추가로 든 비용은 별도 집행 자료가 필요합니다.')
    st.caption('2026년 양평군 운영 예산 · 단위 백만원')
    st.dataframe([
        {'항목': label, '본예산': initial / 1e6, '1차 추경': amended / 1e6}
        for label, (initial, amended) in (*history.OPERATING_BUDGET.items(), ('시설 운영 전체', history.OPERATING_TOTAL))
    ], hide_index=True, width='stretch')
    st.caption('시설 운영 전체에는 표에 생략한 경비가 포함됩니다. 2026년 자료는 편성액입니다.')
    st.link_button('양평군 2026년 1차 추경 예산서', history.BUDGET_SOURCE)


def _operations():
    try:
        rows, extract = history.load_sludge()
    except (OSError, ValueError):
        st.info('양평 하수처리시설의 월별 처분 자료를 읽을 수 없습니다.')
        return
    st.caption('같은 부지의 두 집계 · 옥천면 경강로 1496')
    st.dataframe([
        {'연도': year,
         '소각로 소각량 (톤)': history.INCINERATED_TONNES.get(year),
         '소각로 유지관리비 (백만원)': history.INCINERATOR_MAINTENANCE_MILLION_KRW.get(year),
         '하수처리장 처분량 (톤)': total['disposed_t'],
         '하수처리장 처분비 (백만원)': total['cost_krw'] / 1e6}
        for year in range(2019, 2026)
        for total in [history.sludge_totals(rows, f'{year}-01', f'{year}-12')]
    ], hide_index=True, width='stretch')
    st.caption('소각로 전체 소각량은 2024년까지, 유지관리비는 2021~2024년 실적을 확인했습니다. '
               '하수처리장 1곳의 처분비는 별도 집계이며 소각로 유지관리비에 합산하지 않습니다.')
    st.dataframe([
        {'겨울 기간': f'{year}년 12월~{year + 1}년 3월',
         '하수처리장 처분량 (톤)': total['disposed_t'],
         '하수처리장 처분비 (백만원)': total['cost_krw'] / 1e6,
         '평균 처분비 (원/톤)': round(total['cost_per_t']) if total['cost_per_t'] is not None else None}
        for year in (2022, 2023, 2024)
        for total in [history.sludge_totals(rows, f'{year}-12', f'{year + 1}-03')]
    ], hide_index=True, width='stretch')
    st.caption('기간별 평균 처분비는 처분비 합계를 처분량 합계로 나눴습니다. 가동 조정으로 늘거나 줄어든 비용을 구하려면 처분 방식별 실적과 정산 내역이 필요합니다.')
    st.link_button('양평군 소각시설 운영 실적', history.INCINERATOR_SOURCE)
    for year, (report, row) in history.WASTE_REPORTS.items():
        st.link_button(f'{year}년 전국 폐기물 통계 · 공공소각 {row}행', history.WASTE_SOURCE.format(report))
    st.link_button('한국환경공단 월별 찌꺼기 처분 원자료', history.SLUDGE_SOURCE)
    st.download_button('월별 하수찌꺼기 처분 CSV', extract, 'yangpyeong-sludge-disposal.csv', 'text/csv', on_click='ignore')


def render():
    try:
        rows, extract = history.load()
    except (OSError, ValueError, KeyError):
        st.info('양평군 배출구 관측 자료를 읽을 수 없습니다.')
        return

    left, right = st.columns([2, 1])
    measure = left.selectbox('관측 지표', list(history.MEASURES), key='cw_yangpyeong_measure')
    show_extrema = right.toggle('최솟값·최댓값 표시', key='cw_yangpyeong_extrema')
    unit = history.MEASURES[measure][1]
    values = history.series(rows, measure)
    means = {row['year']: row['mean'] for row in values}
    change = history.change_pct(means[2023], means[2024])
    change_text = f' ({change:+.1f}%)' if change is not None else ''
    st.caption(f'배출구 1번 · 2023년 공표 평균 {means[2023]:g} → 2024년 {means[2024]:g}{change_text} · {unit}')
    st.plotly_chart(figure(values, unit, show_extrema), theme=None, width='stretch',
                    key='cw_yangpyeong_stack_chart', config={'displayModeBar': False})
    st.caption('양평군은 제5차 계절관리제에 겨울철 월 1회 이상 가동을 멈추고 배출농도 관리기준을 강화했습니다. '
               '차트의 연도별 집계에는 계절관리제 기간이 섞여 있습니다.')
    before, after = (history.INCINERATED_TONNES[year] for year in (2023, 2024))
    activity_change = history.change_pct(before, after)
    st.caption(f'소각로 처리량 {before:,.1f} → {after:,.1f}톤 ({activity_change:+.1f}%). '
               '정책 감축량을 구하려면 가동·정지 일시와 같은 시각의 농도·유량이 필요합니다.')

    with st.popover('관측 원본과 계산 기준'):
        st.write('공표 최솟값·최댓값은 관측 범위입니다. 2025년 11월 2일 기준 공개 파일은 '
                 '2025년 측정의 시작일·종료일과 집계에 포함된 측정 건수를 명시하지 않습니다.')
        st.write('총부유먼지와 유량의 단위는 공표 파일 표기를 따랐습니다. 질량 계산에는 '
                 '농도와 유량의 단위·산소 보정 기준을 맞추고 시간 구간별로 곱해 합산해야 합니다. '
                 '초미세먼지 배출량은 별도의 입경별 자료가 필요합니다.')
        st.write('군 시설 페이지의 ‘2023년 기준자료’에 표시된 먼지·NOx·SOx·염화수소·CO 값은 '
                 '공공데이터포털 파일의 2022년 평균과 일치합니다. 그래프에는 측정기간 열이 있는 포털 원자료를 사용했습니다.')
        st.dataframe([{'연도': row['year'], '평균': row['mean'], '최솟값': row['minimum'], '최댓값': row['maximum']}
                      for row in values], hide_index=True, width='stretch')
        st.link_button('공공데이터포털 관측 원본', history.SOURCE)
        st.link_button('양평군 계절관리제 이행 자료', history.POLICY_SOURCE)
        st.download_button('화면에 연결된 관측 CSV', extract, 'yangpyeong-outlet-1-summary.csv', 'text/csv', on_click='ignore')

    with st.popover('소각량·월별 처분비'):
        _operations()
    with st.popover('시설 운영 예산·결산'):
        _budget()

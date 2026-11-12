"""Show a fixed-model seasonal check and the days its range missed."""
import plotly.graph_objects as go
import streamlit as st

from clicomap.reporting.outlook_validation import (
    monthly_csv, monthly_seoul_scores, range_flags, regional_range_summary, threshold_summary,
)

from .theme import style_fig


def high_event_days(rows):
    scored = rows.join(range_flags(rows))
    high = scored.loc[scored.high_day.fillna(False)]
    return high.groupby('date', sort=True).agg(total=('observed', 'count'), hits=('within_range', 'sum'),
        above=('above_upper', 'sum'), below=('below_lower', 'sum'), observed=('observed', 'mean'),
        center=('center', 'mean'), previous=('previous', 'mean')).reset_index()


def event_figure(days):
    chart = go.Figure()
    for title, field, color in [('범위 안', 'hits', '#487e79'), ('상한 초과', 'above', '#a84e2a'),
                                ('하한 미만', 'below', '#4a6a96')]:
        if days[field].sum():
            chart.add_bar(x=days.date.dt.strftime('%m/%d'), y=days[field].astype(int),
                          name=title, marker_color=color, hovertemplate='%{y}개 구<extra></extra>')
    chart.update_layout(height=145, barmode='stack', margin=dict(l=0, r=3, t=2, b=0),
                        legend=dict(orientation='h', y=1.23),
                        xaxis=dict(type='category'), yaxis=dict(title='관측 구 수', rangemode='tozero'))
    return style_fig(chart)


def render_monthly(holdout, may, summer):
    months = monthly_seoul_scores(holdout, may, summer)
    end_month = int(months[-1]['period'][-2:])
    st.caption(f'다음날 PM2.5 검증 · 같은 서울 25개 구 · 2026년 1–{end_month}월')
    if summer is None:
        st.info('6–7월 검증 자료를 확인할 수 없어 1–5월 자료를 표시합니다.')
    else:
        recent = threshold_summary(summer)
        st.markdown(f'**6~7월** · 평균 절대오차 **{recent["mae"]:.2f} µg/m³** · '
                    f'예상 범위에 **{recent["within"]:,}/{recent["observed"]:,}건 '
                    f'({recent["within"]/recent["observed"]:.1%})** 포함')
        if not recent['high']:
            st.caption('6~7월에는 35 µg/m³ 초과 관측이 0건이어서 해당 농도에서의 성능은 평가할 수 없습니다.')
    st.dataframe([{'월': month['period'], '유효 관측': month['observed'],
                   '평균 절대오차 (µg/m³)': f'{month["mae"]:.2f}' if month['observed'] else '관측 없음',
                   '전체 범위 포함률': f'{month["within"]/month["observed"]:.1%}' if month['observed'] else '관측 없음',
                   '35 초과 범위 포함': f'{month["high_within"]}/{month["high"]}건' if month['high'] else '해당 관측 없음',
                   '35 초과 날짜 수': month['high_dates']} for month in months],
                 width='stretch', hide_index=True)
    local_period = f'5–{end_month}월' if end_month > 5 else '5월'
    st.caption(f'관측은 1–4월 에어코리아, {local_period} 서울시 잠정 자료입니다. '
               '두 자료는 집계 정밀도가 다릅니다. 날짜 수는 여러 구에서 같은 날 초과했을 때 한 번만 셉니다.')
    with st.popover('서울 검증 자료 다운로드'):
        st.download_button(f'서울 1~{end_month}월 월별 검증 CSV', monthly_csv(months), 'outlook-validation-seoul-monthly.csv',
                           'text/csv', key='cw_adopted_seoul_monthly_csv', on_click='ignore')
        if summer is not None:
            st.download_button('서울 6~7월 일별 검증 CSV', summer.to_csv(index=False).encode('utf-8-sig'),
                               'outlook-validation-seoul-summer-daily.csv', 'text/csv',
                               key='cw_adopted_seoul_summer_csv', on_click='ignore')


def render(rows, study, trace):
    scores = regional_range_summary(rows.join(range_flags(rows)))
    n, high = scores['observed'], scores['high']
    if not n:
        st.info('유효한 5월 관측이 없습니다.')
        return
    st.caption('같은 모형의 다음날 PM2.5 검증 · 2026년 5월 · 서울 25개 구 · 서울시 잠정 관측')
    mae, overall, upper = st.columns(3)
    mae.metric('평균 절대오차', f'{scores["mae"]:.2f} µg/m³')
    overall.metric('전체 범위 포함률', f'{scores["within"]/n:.1%}')
    upper.metric('고농도 관측 포함', f'{scores["high_within"]}/{high}건')
    days = high_event_days(rows)
    st.caption(f'전체 {n:,}건 중 고농도 {high:,}건 · 고농도 날짜 {len(days)}일 · '
               f'상한 초과 {scores["high_above"]}건 · 포함률은 서울 관측 건수 기준')
    threshold = threshold_summary(rows)
    if threshold['high']:
        st.markdown(f'**35 µg/m³ 초과 관측** · {threshold["high_dates"]}일 {threshold["high"]}건 중 '
                    f'예상 범위 **{threshold["high_within"]}/{threshold["high"]}건**, '
                    f'중심 예측 35 초과 **{threshold["high_point"]}/{threshold["high"]}건**')
    if not days.empty:
        most_missed = days.loc[days.above.idxmax()]
        if most_missed.above:
            st.markdown(f'**{most_missed.date:%m월 %d일} 고농도 관측** · {most_missed.total}개 구 중 '
                        f'{most_missed.above}개 구가 예상 상한을 넘었습니다. 고농도를 기록한 구의 평균은 '
                        f'전날 관측 {most_missed.previous:.1f} → 다음날 예상 **{most_missed.center:.1f}** · '
                        f'실제 관측 **{most_missed.observed:.1f} µg/m³**였습니다.')
        st.plotly_chart(event_figure(days), theme=None, width='stretch', key='cw_adopted_may_events',
                        config={'displayModeBar': False})
    st.caption('고농도는 각 구의 학습기간 상위 20% 기준 초과입니다. 같은 날 여러 구의 관측은 함께 움직일 수 있습니다.')
    with st.popover('5월 검증 기준과 자료'):
        mean = trace.mean()
        st.markdown(f'**5월 2일 중심 예측 계산 · 25개 구 평균**  \n'
                    f'학습 기준값 {mean.intercept:.2f} · 과거 농도 {mean.prior_pm:+.2f} · '
                    f'달력 {mean.calendar:+.2f} · 전날 기상 {mean.weather:+.2f} '
                    f'→ 중심 예측 {mean.center:.2f} µg/m³')
        st.caption('모형 안에서 각 입력이 더하거나 뺀 값을 반올림해 표시했습니다. 실제 농도가 오른 원인을 확인하려면 별도의 근거가 필요합니다.')
        base, adopted = (study['pooled'][key] for key in ('baseline', 'hybrid'))
        st.write(f'고농도일 중심 예측과 관측의 평균 차이는 {scores["high_bias"]:+.1f} µg/m³였습니다. '
                 f'같은 중심 예측의 기존 범위와 비교하면 고농도 포함이 {base["high_inside"]}/{high}건에서 '
                 f'{adopted["high_inside"]}/{high}건으로 늘었고, 전체 포함률은 {base["coverage"]:.1%}에서 '
                 f'{adopted["coverage"]:.1%}로 줄었습니다. 범위 폭과 이탈을 함께 반영한 점수는 '
                 f'{base["interval_score"]:.2f}에서 {adopted["interval_score"]:.2f}으로 낮아졌습니다.')
        st.write('서울시의 확정 전 일평균 자료는 정수로 제공됩니다. 유효 시간 수와 실시간 자료 도착 시각은 '
                 '추가 확인이 필요합니다. 1~4월 전국 요약은 시군구별 포함률의 중앙값입니다.')
        st.download_button('서울 5월 일별 검증 CSV', rows.to_csv(index=False).encode('utf-8-sig'),
                           'outlook-validation-seoul-may.csv', 'text/csv', key='cw_adopted_may_csv', on_click='ignore')
        st.download_button('5월 2일 계산 과정 CSV', trace.to_csv().encode('utf-8-sig'),
                           'outlook-validation-seoul-may02-trace.csv', 'text/csv',
                           key='cw_adopted_may_trace_csv', on_click='ignore')

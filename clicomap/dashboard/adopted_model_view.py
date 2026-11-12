"""Verification of the forecast actually used in the historical outlook."""
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook
from clicomap.data_access.pm_outlook_seasonal import load_may, load_summer
from clicomap.reporting.outlook_validation import (
    holdout_rows, monthly_csv, national_range_summary, regional_daily, regional_range_summary, threshold_summary,
)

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


def regional_figure(daily):
    figure = go.Figure()
    figure.add_scatter(x=daily.date, y=daily.hybrid_lower, mode='lines', line=dict(width=0),
                       hoverinfo='skip', showlegend=False, connectgaps=False)
    figure.add_scatter(x=daily.date, y=daily.hybrid_upper, mode='lines', line=dict(width=0),
                       fill='tonexty', fillcolor='rgba(73,125,121,0.20)', name='예상 범위',
                       customdata=daily.hybrid_lower, connectgaps=False,
                       hovertemplate='범위 %{customdata:.1f}–%{y:.1f}<extra></extra>')
    figure.add_scatter(x=daily.date, y=daily.center, mode='lines', name='예상 농도',
                       line=dict(color='#497d79', dash='dot'), connectgaps=False,
                       hovertemplate='예상 %{y:.1f}<extra></extra>')
    figure.add_scatter(x=daily.date, y=daily.observed, mode='lines', name='실제 관측',
                       line=dict(color='#202e38'), connectgaps=False,
                       hovertemplate='관측 %{y:.1f}<extra></extra>')
    for label, field, color, symbol in [('상한 초과', 'above_upper', '#a84e2a', 'triangle-up'),
                                        ('하한 미만', 'below_lower', '#4a6a96', 'triangle-down')]:
        misses = daily.loc[daily[field].fillna(False)]
        figure.add_scatter(x=misses.date, y=misses.observed, mode='markers', name=label,
                           marker=dict(color=color, symbol=symbol, size=7), hoverinfo='skip')
    figure.update_layout(height=196, margin=dict(l=0, r=8, t=6, b=0), hovermode='x unified',
                         legend=dict(orientation='h', y=-.21, font=dict(size=10)),
                         yaxis=dict(title='µg/m³', rangemode='tozero'), xaxis=dict(tickformat='%m/%d'))
    return style_fig(figure)


def render_regional(rows, protocol, region, name, key):
    daily = regional_daily(rows, protocol, region)
    summary = regional_range_summary(daily)
    count, hits = summary['observed'], summary['within']
    high, high_hits = summary['high'], summary['high_within']
    if not count:
        st.info(f'{name}의 검증 기간에는 예측과 짝지을 수 있는 유효 관측이 없습니다.')
        return
    st.markdown(f'**{name}** · 평균 절대오차 **{summary["mae"]:.2f} µg/m³** · '
                f'전체 범위 포함 **{hits}/{count}일 ({hits/count:.1%})**')
    st.caption(f'예측 {summary["forecasts"]}일 중 유효 관측 {count}일 · '
               f'상한 초과 {summary["above"]}일 · 하한 미만 {summary["below"]}일')
    if high:
        bias = summary['high_bias']
        direction = '낮았습니다' if bias < 0 else '높았습니다' if bias > 0 else '같았습니다'
        st.caption(f'고농도일 포함 {high_hits}/{high}일 ({high_hits/high:.1%}) · '
                   f'고농도 상한 초과 {summary["high_above"]}일 · '
                   f'중심 예측은 관측보다 평균 {abs(bias):.2f} µg/m³ {direction}.')
    else:
        st.caption('지역 학습 기준을 초과한 유효 관측이 없어 고농도일 포함률을 계산할 수 없습니다.')
    st.plotly_chart(regional_figure(daily), theme=None, width='stretch', key=key+'_chart',
                    config={'displayModeBar': False})
    st.caption('고농도 기준은 해당 지역 학습기간의 상위 20%입니다. 관측이 비어 있는 날은 포함률 계산에서 제외합니다.')
    st.download_button('지역별 검증 자료 CSV', daily.to_csv(index=False).encode('utf-8-sig'),
                       f'outlook-validation-{region}.csv', 'text/csv', key=key+'_csv', on_click='ignore')


def render(evaluation, forecasts, *, show_months=False, region_names=None, preferred_region=None,
           fixed_region=None):
    protocol = evaluation['protocol']
    adopted = evaluation['by_period']['all']['hybrid']
    start, end = protocol['evaluation_start'], protocol['evaluation_end']
    paths = DataPaths.from_environment()
    try:
        may = load_may(evaluation, paths)
    except (OSError, ValueError, KeyError, TypeError):
        may = None
    scopes = ['전국 요약', '지역별 관측 대조']
    if show_months:
        scopes.append('고농도 이탈 사례')
    if may is not None:
        scopes.extend(['다른 기간 검증', '서울 월별 대조', '서울 5월 검증'])
    switch, settings = (st, st) if show_months else st.columns([3, 2], vertical_alignment='center')
    scope = switch.segmented_control('검증 범위', scopes, default='전국 요약',
                                     required=True, label_visibility='collapsed', key='adopted_validation_scope')
    holdout = holdout_rows(forecasts, protocol)
    if scope == '다른 기간 검증':
        from .adopted_reliability_view import render_extension

        render_extension(evaluation, may, region_names or {})
        return
    if scope == '고농도 이탈 사례':
        from .adopted_high_events_view import render as render_events

        render_events(holdout, region_names or {}, evaluation['files']['forecast_days.parquet'])
        return
    if scope == '서울 월별 대조' and may is not None:
        from .adopted_season_view import render_monthly

        try:
            summer = load_summer(may[0], may[1])
        except (OSError, ValueError, KeyError, TypeError):
            summer = None
        render_monthly(holdout, may[0], summer)
        return
    if scope == '서울 5월 검증' and may is not None:
        from .adopted_season_view import render as render_may

        render_may(*may)
        return
    if scope == '지역별 관측 대조':
        names = {code: (region_names or {}).get(code, code) for code in holdout.region.unique()}
        codes = sorted(names, key=names.__getitem__)
        if not codes:
            st.info('지역별 검증 자료를 열 수 없습니다.')
            return
        region = fixed_region
        if region is None:
            default = preferred_region if preferred_region in codes else '11680'
            region = settings.selectbox('검증 지역', codes, index=codes.index(default) if default in codes else 0,
                                        format_func=names.__getitem__, label_visibility='collapsed',
                                        key='adopted_validation_region')
        if show_months or fixed_region is not None:
            from .adopted_local_season_view import render_if_available

            if render_if_available(evaluation, region, names.get(region, region), regional_figure):
                return
        st.caption(f'다음날 PM2.5 과거 재현 · {start}~{end} · AirKorea 잠정 관측')
        render_regional(holdout, protocol, region, names.get(region, region), 'adopted_regional')
        return

    st.caption(f'다음날 PM2.5 과거 재현 · {start}~{end} · 전국 {adopted["regions"]}개 시군구 · '
               f'관측 {adopted["n"]:,}건 중 고농도 {adopted["high_n"]:,}건')
    error, overall, high = st.columns(3)
    error.metric('평균 절대오차', f'{adopted["mae"]:.2f} µg/m³',
                 help='예측값과 실제 관측값의 차이 크기를 평균한 값입니다.')
    overall.metric('전체 범위 포함률', f'{adopted["coverage"]:.1%}')
    high.metric('지역 고농도 범위 포함률', f'{adopted["high_coverage"]:.1%}',
                help='각 지역의 학습기간 상위 20% 기준을 초과한 관측을 평가합니다.')
    difference = 100*(adopted['coverage']-.90)
    relation = '목표와 같은 수준이었습니다.'
    if round(abs(difference), 1):
        relation = f'목표보다 {abs(difference):.1f}%p ' + ('낮았습니다.' if difference < 0 else '높았습니다.')
    st.caption(f'예측 범위 목표는 90%입니다. 실제 전체 포함률은 {relation} '
               '포함률은 지역별 값의 중앙값입니다.')
    totals = national_range_summary(holdout)
    st.caption(f'목표 달성 {totals["regions_at_target"]}/{totals["regions"]}개 시군구 · '
               f'범위 밖 관측은 상한 초과 {totals["above"]:,}건, 하한 미만 {totals["below"]:,}건')
    threshold = threshold_summary(holdout)
    if threshold['high']:
        high_count = threshold['high']
        range_hits, point_hits = threshold['high_within'], threshold['high_point']
        st.markdown(f'**PM2.5 35 µg/m³ 초과 관측 {high_count:,}건** 중 예상 범위에 든 것은 '
                    f'**{range_hits:,}건 ({range_hits/high_count:.1%})**, '
                    f'중심 예측으로 35 초과를 포착한 것은 **{point_hits:,}건 ({point_hits/high_count:.1%})**.')
    if may is not None:
        recent = threshold_summary(may[0])
        if recent['high']:
            st.caption(f'서울 5월에 35를 초과한 날짜는 총 {recent["high_dates"]}일이며, '
                       f'해당 관측 {recent["high"]}건 중 예상 범위에 든 것은 {recent["high_within"]}건입니다. '
                       '「다른 기간 검증」에서 지역별 결과를 확인할 수 있습니다.')
    months = monthly_scores(evaluation)
    if show_months:
        st.plotly_chart(monthly_figure(months), theme=None, width='stretch', key='cw_adopted_monthly_skill',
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
        st.write(f'35 초과 비교는 유효 관측을 지역·일 단위로 합산합니다. 중심 예측이 35를 넘었지만 '
                 f'관측은 35 이하였던 경우는 {threshold["false_high_point"]:,}건입니다. '
                 '35는 국내 PM2.5 일평균 예보 등급 경계를 참고했습니다. 이 검증에서는 소수점 관측을 그대로 사용합니다. '
                 '[에어코리아 예보 등급](https://www.airkorea.or.kr/web/dustForecast)')
        st.write('이 검증은 과거 관측과 기상 재분석을 사용했습니다. 실제 제공 시각 기준 성능과 '
                 '8월 이후의 동일 모형 성능은 추가 확인이 필요합니다.')
        st.download_button('채택 모형 월별 검증 CSV', monthly_csv(months), 'adopted-outlook-monthly-validation.csv',
                           'text/csv', key='adopted_model_monthly_csv', on_click='ignore')


def render_overview(regions=(), preferred_region=None):
    try:
        forecasts, _, evaluation = load_outlook(DataPaths.from_environment())
    except (OSError, ValueError, KeyError, TypeError):
        st.info('이 환경에서는 검증된 다음날 농도 자료를 열 수 없습니다.')
        return
    names = {str(row['code']): row['name'] for row in regions}
    render(evaluation, forecasts, show_months=True, region_names=names, preferred_region=preferred_region)
    st.caption('위 수치는 농도 예측의 성능입니다. 정책 효과는 공개 사례와 이번 질문의 계산 근거에서 별도로 확인할 수 있습니다.')

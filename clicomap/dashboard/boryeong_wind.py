"""Wind-conditioned evaluation attached to the historical shutdown comparison."""

import plotly.graph_objects as go
import streamlit as st

from .result_overview import _draw


def _pm(value):
    return '표본 부족' if value is None else f'{value:.2f}'


def summary(report):
    metric = report['daily']['holdout']
    errors = metric['mae']
    st.caption(f"**풍향 재검증 · 5–6월 같은 {metric['days']}일**　"
               f"평균 절대오차 보정 전 {errors['without']:.2f} / 고정 보정 {errors['fixed']:.2f} / "
               f"풍향 보정 **{errors['wind_adjusted']:.2f} µg/m³**")


def _error_chart(rows):
    chart = go.Figure()
    for key, label, color, dash in (
        ('without', '보정 전', '#617488', 'dash'),
        ('fixed', '고정 보정', '#a26943', 'dot'),
        ('wind_adjusted', '풍향 보정', '#16796a', 'solid'),
    ):
        errors = [abs(float(row[key]) - float(row['observed'])) if row['observed'] and row[key] else None for row in rows]
        chart.add_scatter(x=[row['date'] for row in rows], y=errors, name=label, connectgaps=False,
                          mode='lines', line=dict(color=color, dash=dash),
                          hovertemplate='%{y:.2f} µg/m³<extra>%{fullData.name}</extra>')
    chart.update_xaxes(tickformat='%-m월 %-d일')
    chart.update_yaxes(title='일별 절대오차 (µg/m³)', rangemode='tozero')
    chart.update_layout(hovermode='x unified')
    return chart


def _paired_stats(report):
    return [
        {'풍향 근거': label, '보령 대천2동': direction, '비교한 날': metric['matched_days'],
         '동시 관측 시각': metric['matched_slots'],
         '보령−태안 (µg/m³)': _pm(metric['mean_target_minus_reference']),
         'MAE 보정 전': _pm(metric['mae']['without']), 'MAE 보정 후': _pm(metric['mae']['adjusted'])}
        for source, label in (('isd', 'NOAA 실측'), ('era5', 'ERA5 재분석'))
        for exposure, direction in (('target_downwind', '하풍'), ('target_upwind', '상풍'))
        for metric in (report['pairs'][source][exposure]['holdout'],)
    ]


def _paired_detail(report, pairs):
    st.markdown('### 두 측정소의 같은 시각 대조')
    geometry = report['geometry']
    a, b = (geometry[site] for site in ('target', 'reference'))
    st.caption(f"발전소 기준 보령 대천2동은 {a['bearing_deg']:.0f}°·{a['distance_km']:.1f} km, "
               f"태안 이원면은 {b['bearing_deg']:.0f}°·{b['distance_km']:.1f} km입니다. "
               "풍속 1 m/s 이상에서 두 측정소가 동시에 상·하풍 조건에 들어간 시각만 맞췄습니다.")
    st.dataframe(_paired_stats(report), hide_index=True, width='stretch', key='cw_boryeong_wind_pairs')
    st.caption('NOAA 보령 풍향은 3시간 간격입니다. 관측 풍향·농도가 유효한 시각이 하루 2회 이상이면 평가했고, '
               'ERA5는 4회 이상을 사용했습니다. 표의 날짜 수는 두 풍향 자료에서 서로 다릅니다.')
    st.caption('대천2동 상풍은 비교 방향으로만 사용했습니다. 태안 이원면까지의 수송 시간과 굴뚝 높이의 풍향은 '
               '확인되지 않아 지역 배경과 다른 배출원의 영향을 함께 받을 수 있습니다.')

    source = st.radio('짝지은 농도 시계열의 풍향 자료', ('NOAA 실측', 'ERA5 재분석'), horizontal=True,
                      key='cw_boryeong_wind_pair_source')
    engine = 'isd' if source == 'NOAA 실측' else 'era5'
    chart = go.Figure()
    for exposure, label, color in (
        ('target_downwind', '보령 하풍 · 태안 상풍', '#16796a'),
        ('target_upwind', '보령 상풍 · 태안 하풍', '#617488'),
    ):
        rows = [row for row in pairs if row['wind_source'] == engine and row['exposure'] == exposure
                and '2018-05-01' <= row['date'] <= '2018-06-30']
        if rows:
            chart.add_scatter(x=[row['date'] for row in rows],
                              y=[float(row['observed']) - float(row['upstream_or_reverse_site']) for row in rows],
                              name=label, mode='markers', marker=dict(color=color, size=7),
                              customdata=[int(row['slots']) for row in rows],
                              hovertemplate='%{y:+.2f} µg/m³ · %{customdata}개 동시 관측<extra>%{fullData.name}</extra>')
    chart.add_hline(y=0, line_color='#a2a8ad', line_width=1)
    chart.update_xaxes(range=['2018-05-01', '2018-06-30'], tickformat='%-m월 %-d일')
    chart.update_yaxes(title='보령−태안 (µg/m³)')
    _draw(chart, 'cw_boryeong_wind_pair_chart', height=180)


def detail(spec, report, rows, pairs):
    daily = report['daily']
    conditions = daily['diagnostics']
    early, may, june = (conditions[key]['mean_observed_minus_without'] for key in ('calibration', 'may', 'june'))
    st.markdown('### 오차가 커진 이유')
    st.write(f"관측−미시행 추정 평균은 3–4월 {early:+.2f}, 5월 {may:+.2f}, 6월 {june:+.2f} µg/m³였습니다. "
             f"3–4월의 차이를 매일 똑같이 내리자 5–6월 {daily['holdout']['days']}일 중 "
             f"{daily['holdout_fixed_worsened_days']}일에서 오차가 커졌습니다.")
    summary(report)
    low, high = daily['holdout_improvement_interval']
    placebo = daily['placebo']['mae']
    st.caption(f"풍향 보정−보정 전의 오차 차이 범위는 7일 블록 재표집에서 {low:+.2f} ~ {high:+.2f} µg/m³입니다. "
               f"조치 지정 기간 밖 10–12월에도 가상 풍향 보정으로 MAE가 {placebo['without']:.2f}에서 "
               f"{placebo['wind_adjusted']:.2f}로 내려갔습니다. 오차가 일관되게 개선됐다는 근거가 부족합니다.")
    scored_range = [row for row in rows if '2018-05-01' <= row['date'] <= '2018-06-30']
    _draw(_error_chart(scored_range), 'cw_boryeong_wind_daily_errors', height=190)
    scored = {row['date']: row for row in scored_range if row['observed'] and row['wind_adjusted']}
    day = scored[st.selectbox('풍향 보정 대입값을 볼 날짜', list(scored), key='cw_boryeong_wind_date')]
    hours, all_hours = int(day['aligned_hours']), int(day['wind_hours'])
    st.code(f"풍향 보정 = max(0, {float(day['without']):.2f} + ({daily['wind_full_exposure_shift']:+.3f}) × {hours}/{all_hours})"
            f" = {float(day['wind_adjusted']):.2f} µg/m³\n관측 {float(day['observed']):.2f} µg/m³", language=None)
    st.caption('분자는 대천2동 쪽 ±45°로 향하고 풍속이 1 m/s 이상이었던 ERA5 시간 수입니다. 계수는 3–4월 자료로 고정했습니다.')
    _paired_detail(report, pairs)
    st.markdown(f"[에어코리아 확정 농도]({spec['sources']['air']}) · "
                f"[NOAA의 보령 풍향 기록]({spec['wind_sources']['isd']}) · "
                f"[ERA5 시간별 바람]({spec['wind_sources']['era5']})")

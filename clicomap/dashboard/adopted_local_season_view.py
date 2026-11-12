"""Show the adopted forecast and independent observations for the same district."""
import pandas as pd
import streamlit as st

from clicomap.data_access.pm_outlook_local import REGIONS, load_local_holdout
from clicomap.reporting.outlook_validation import PM25_THRESHOLD, range_flags, threshold_summary


def render_if_available(evaluation, region, name, regional_figure):
    if region not in REGIONS:
        return False
    try:
        ledger, protocol, traces = load_local_holdout(evaluation)
    except (OSError, ValueError, TypeError, KeyError):
        return False
    period = st.segmented_control('검증 기간', ['5~7월', '1~4월'], default='5~7월', required=True,
                                  label_visibility='collapsed', key='adopted_local_period')
    if period == '1~4월':
        return False
    daily = ledger.loc[ledger.region.eq(region)].copy()
    forecast_exists = daily[['center', 'hybrid_lower', 'hybrid_upper']].notna().all(axis=1)
    daily = daily.join(range_flags(daily).where(forecast_exists, pd.NA, axis=0))
    scores = threshold_summary(daily)
    paired, high = scores['observed'], scores['high']
    high_observed = daily.observed.gt(PM25_THRESHOLD)
    actual_high = int(high_observed.sum())
    st.caption(f'{name} · 다음날 PM2.5 독립 평가 · 2026년 5~7월 · 에어코리아 확정 전 관측')
    if not paired:
        st.info('예측과 짝지을 수 있는 관측이 없습니다.')
        return True
    accuracy, coverage, extreme = st.columns(3)
    accuracy.metric('평균 절대오차', f'{scores["mae"]:.2f} µg/m³')
    coverage.metric('예상 범위 포함', f'{scores["within"]}/{paired}일', f'{scores["within"]/paired:.1%}', delta_color='off')
    extreme.metric('35 µg/m³ 초과 관측', f'{actual_high}일')
    if actual_high:
        missed = daily.loc[high_observed & daily.above_upper.fillna(False)]
        st.caption(f'고농도 관측 중 예측과 비교한 날 {high}/{actual_high}일 · '
                   f'예상 범위 안 {scores["high_within"]}일 · 상한 초과 {scores["high_above"]}일')
        if not missed.empty:
            biggest = missed.loc[missed.observed.sub(missed.hybrid_upper).idxmax()]
            st.markdown(f'**{biggest.date:%m월 %d일}** · 전날 관측 {biggest.previous:.1f} → 중심 예측 {biggest.center:.1f} · '
                        f'예상 상한 {biggest.hybrid_upper:.1f} · 실제 관측 **{biggest.observed:.1f} µg/m³**')
    else:
        st.caption('이 기간에 35 µg/m³ 초과 관측이 없어 고농도 성능을 평가할 수 없습니다.')
    st.plotly_chart(regional_figure(daily), theme=None, width='stretch', config={'displayModeBar': False},
                    key='adopted_local_series')
    if region in traces:
        from .adopted_high_events_view import render_trace

        with st.popover('고농도일 입력별 계산'):
            render_trace(traces[region])
    start, end = protocol['dates']
    with st.popover('관측 기준과 일별 자료'):
        st.write(f'{start}부터 {end}까지 {len(daily)}일 중 관측과 예측이 모두 있는 {paired}일을 평가했습니다. '
                 f'예측은 {daily.center.count()}일, 유효 관측은 {daily.observed.count()}일입니다.')
        st.write(f'{daily.registered_stations.max()}개 도시대기 측정소에서 하루 18시간 이상 유효한 곳의 일평균을 같은 비중으로 합쳤습니다. '
                 '5·6월 측정소별 유효 일수와 최고 일평균을 국립환경과학원 월보와 대조했습니다.')
        st.write('학습 설정과 예측 범위 계산을 고정한 과거 재현입니다. 당시 실제 발행 시각의 자료 도착 여부는 검증 범위 밖입니다.')
        st.caption('[에어코리아 관측 자료](https://www.airkorea.or.kr/web/board/5/317/?pMENU_NO=144) · '
                   '[국립환경과학원 월보](https://airkorea.or.kr/web/detailViewDown?pMENU_NO=125)')
        st.download_button('선택 지역 일별 검증 CSV', daily.to_csv(index=False).encode('utf-8-sig'),
                           f'adopted-pm25-may-july-{region}.csv', 'text/csv', on_click='ignore', key='adopted_local_csv')
    return True

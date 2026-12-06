"""Show later-period observed skill and explain the limits of alternate weather inputs."""
import pandas as pd
import streamlit as st

from clicomap.data_access.pm_outlook_autumn import load
from clicomap.reporting.outlook_validation import range_flags, threshold_summary


def render(area, parent, names):
    from .adopted_model_view import regional_figure

    try:
        ledger, study = load(area, parent)
    except (OSError, ValueError, TypeError, KeyError):
        st.info('가을 검증 원장을 열 수 없습니다.')
        return
    if area == 'gyeongju':
        score = threshold_summary(ledger)
        gate = study['source']['gates']
        st.caption('2026년 8~10월 · 경주시 · 에어코리아 확정 전 관측과 동일 모형의 다음날 예측')
        error, coverage, high = st.columns(3)
        error.metric('평균 절대오차', f'{score["mae"]:.2f} µg/m³')
        coverage.metric('예상 범위 포함', f'{score["within"]}/{score["observed"]}일',
                        f'{score["within"]/score["observed"]:.1%}', delta_color='off')
        high.metric('35 µg/m³ 초과 관측', f'{score["high"]}일')
        if not score['high']:
            st.caption('35 µg/m³를 넘은 관측이 없어 이 기준의 고농도 성능은 평가할 수 없습니다.')
        st.plotly_chart(regional_figure(ledger.join(range_flags(ledger))), theme=None, width='stretch',
                        key='adopted_gyeongju_autumn_chart', config={'displayModeBar': False})
        with st.popover('기상·측정소 검증 기준'):
            st.write(f'7월 한 달(31일)의 기상자료를 각각 대입했을 때 경주의 중심 예측 최대 차이는 '
                     f'{gate["47130"]["max_center_shift"]:.3f} µg/m³로 사전 기준 0.30 이내였습니다. '
                     f'수원 팔달구의 최대 차이는 {gate["41115"]["max_center_shift"]:.3f}으로 8~10월 성능 집계에서 보류했습니다.')
            st.write('경주의 도시대기 측정소 4곳에서 하루 18시간 이상 측정한 곳의 일평균을 같은 비중으로 합쳤습니다.')
            st.caption('[에어코리아 관측 자료](https://www.airkorea.or.kr/web/board/5/317/?pMENU_NO=144) · '
                       '[NCAR ERA5](https://gdex.ucar.edu/datasets/d633000/) · '
                       '[Open-Meteo ERA5](https://open-meteo.com/en/docs/historical-weather-api)')
    else:
        scores = study['result']['all']
        nominal, bounds = scores['nominal'], scores['bounds']
        high = scores['local_p80']
        st.caption('2026년 8~10월 · 서울 25개 구의 확정 전 관측 · 강수 정밀도 민감도 평가')
        st.markdown(f'예측·관측 **{nominal["n"]:,}건** · 전체 포함률 **{nominal["coverage"]:.1%}** · '
                    f'강수 반올림을 반영한 범위 **{bounds["guaranteed_hits"]/bounds["n"]:.1%}~'
                    f'{bounds["possible_hits"]/bounds["n"]:.1%}**')
        if high:
            low, upper = high['guaranteed_hits'], high['possible_hits']
            included = str(low) if low == upper else f'{low}~{upper}'
            st.caption(f'지역별 학습 상위 20% 기준 초과 {high["n"]}건은 {nominal["high_days"]}일에 관측됐습니다. '
                       f'강수 범위 내에서도 예상 범위에 든 것은 {included}건입니다.')
        if not scores['threshold']['high']:
            st.caption('35 µg/m³를 넘은 관측은 0건입니다.')
        if study['traces']:
            trace = study['traces'][0]
            day = pd.Timestamp(trace['date'])
            region = trace['region']
            label = names.get(region, '서울 서초구' if region == '11650' else '서울 '+region)
            st.markdown(f'**{day:%m월 %d일} {label}** · 실제 {trace["observed"]:.1f} · '
                        f'중심 예측 {trace["center"]:.1f} · 상한 {trace["hybrid_upper"]:.1f} µg/m³')
            sample = ledger.loc[ledger.region.eq(region) & ledger.date.between(day-pd.Timedelta(days=4),
                                                                              day+pd.Timedelta(days=4))]
            st.plotly_chart(regional_figure(sample.join(range_flags(sample))), theme=None, width='stretch',
                            key='adopted_seoul_autumn_chart', config={'displayModeBar': False})
            with st.popover('이 날의 입력별 계산'):
                from .adopted_high_events_view import render_trace

                render_trace(trace)
        with st.popover('자료 민감도와 적용 범위'):
            source = study['original_source_check']
            overlap = study['prepared']['july_overlap']
            st.write(f'7월 같은 날짜·지역 대조에서 중심 예측은 최대 {source["max_absolute"]:.3f} µg/m³ 달라 '
                     '사전 기준 0.30을 초과했습니다. 이 자료는 채택 모형의 추가 검증 집계에서 별도로 표시합니다.')
            st.write(f'가정한 강수 범위에 7월 원자료 {overlap["rain_enclosed"]}/{overlap["pairs"]}건이 들어왔습니다. '
                     f'중심 예측 기준으로는 {overlap["center_enclosed"]}/{overlap["center_pairs"]}건이 들어왔습니다. '
                     '민감도 범위에는 다른 기상 변수나 관측의 변경이 포함되지 않습니다.')
            st.caption('[서울시 일평균 대기질](https://cleanair.seoul.go.kr/statistics/dayAverage) · '
                       '[NCAR ERA5](https://gdex.ucar.edu/datasets/d633000/) · '
                       '[Open-Meteo ERA5](https://open-meteo.com/en/docs/historical-weather-api)')
    st.download_button('8~10월 일별 대조 CSV', ledger.to_csv(index=False).encode('utf-8-sig'),
                       f'adopted-outlook-{area}-aug-oct.csv', 'text/csv', key=f'adopted_autumn_{area}_csv',
                       on_click='ignore')

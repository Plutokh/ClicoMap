"""Observed daily changes and published evidence for the June 2017 shutdown."""
from hashlib import sha256
from io import BytesIO
import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.paths import REPOSITORY

from .theme import style_fig


BUNDLE = REPOSITORY/'data/coal_shutdown/2017-06'
POLLUTANTS = {'PM25': '초미세먼지 PM2.5', 'NO2': '이산화질소 NO₂', 'SO2': '아황산가스 SO₂'}
VIEWS = ('관측 시계열', '비교 계산', '시행·연구 근거')


def load():
    result = json.loads((BUNDLE/'replay.json').read_text(encoding='utf-8'))
    protocol = (BUNDLE/'protocol.json').read_bytes().replace(b'\r\n', b'\n')
    ledger = (BUNDLE/'daily-observations.csv').read_bytes().replace(b'\r\n', b'\n')
    if (sha256(protocol).hexdigest() != result['protocol_sha256']
            or sha256(ledger).hexdigest() != result['ledger_sha256']):
        raise ValueError('영동 관측 근거의 자료 지문을 확인하세요.')
    source = json.loads((BUNDLE/'published.json').read_text(encoding='utf-8'))
    return pd.read_csv(BytesIO(ledger), parse_dates=['date']), result, json.loads(protocol), source, ledger


def observed_figure(rows, year, unit):
    local = rows.loc[rows.date.dt.year.eq(year)]
    chart = go.Figure()
    for field, name, color in [('near', '강릉 옥천동', '#337a78'), ('reference', '삼척 남양동1', '#53697f')]:
        chart.add_scatter(x=local.date, y=local[field], mode='lines', name=name,
                          line={'color': color, 'width': 1.6}, connectgaps=False,
                          customdata=local.paired_hours,
                          hovertemplate=f'%{{y:.2f}} {unit}<br>동시 유효 %{{customdata}}시간<extra>{name}</extra>')
    chart.add_vrect(x0=f'{year}-06-01', x1=f'{year}-07-01', layer='below', fillcolor='#d8e7e3',
                    opacity=.65, line_width=0)
    chart.update_layout(height=236, margin=dict(l=0, r=5, t=10, b=0), hovermode='x unified',
                        xaxis=dict(tickformat='%m/%d'), yaxis=dict(title=unit, rangemode='tozero'),
                        legend=dict(orientation='h', y=-.2))
    return style_fig(chart)


def load_weather():
    result = json.loads((BUNDLE/'weather-comparison.json').read_text(encoding='utf-8'))
    ledger = (BUNDLE/'weather-daily.csv').read_bytes().replace(b'\r\n', b'\n')
    protocol = (BUNDLE/'weather-protocol.json').read_bytes().replace(b'\r\n', b'\n')
    if (sha256(ledger).hexdigest() != result['ledger_sha256']
            or sha256(protocol).hexdigest() != result['protocol_sha256']):
        raise ValueError('영동 기상 비교의 자료 지문을 확인하세요.')
    return result, ledger


def render_weather_comparison():
    try:
        result, ledger = load_weather()
        raw = result['estimates']['observed_gap']['gap_change_ug_m3']
        weather = result['estimates']['local_weather']['gap_change_ug_m3']
        combined = result['estimates']['weather_and_background']
        adjusted = combined['gap_change_ug_m3']
        low, high = combined['leave_week_out_ug_m3']
        days = result['matched_days']
    except (OSError, ValueError, KeyError, TypeError):
        st.caption('기상·배경농도 비교 자료를 확인할 수 없습니다.')
        return
    st.markdown(f'**기상·배경농도 반영 후 {adjusted:+.2f} µg/m³**')
    st.caption(f'관측을 모두 확보한 같은 {days}일을 비교하면, 보정 전 격차 변화는 {raw:+.2f} µg/m³였습니다. '
               '이 수치로 가동중단 자체의 효과를 확정할 수는 없습니다.')
    with st.popover('관측이 계산에 반영된 과정'):
        st.markdown(f'**같은 날짜로 비교** · {days}일 중 2017년 6월은 {result["days_by_month"]["2017-06"]}/30일')
        st.markdown(f'1. 강릉−삼척 격차의 5→6월 변화를 전년과 비교하면 **{raw:+.2f} µg/m³**입니다.\n'
                    f'2. 두 지역의 최저·최고 기온, 평균 풍속과 최대 순간 풍속 차이를 반영하면 **{weather:+.2f} µg/m³**입니다.\n'
                    f'3. 백령도 배경농도까지 반영하면 **{adjusted:+.2f} µg/m³**입니다.')
        st.caption(f'한 주씩 제외하면 {low:+.2f}~{high:+.2f} µg/m³였습니다. '
                   '백령도 농도는 두 지역에 공통으로 영향을 주는 배경 오염의 대용값입니다. '
                   '강수량은 공란의 의미를 두 관측소에서 일관되게 확인하기 어려워 계산에서 제외했습니다.')
        st.caption('[강릉 기상 관측](https://data.kma.go.kr/data/grnd/selectAsosRltmList.do?pgmNo=36) · '
                   '[삼척 기상 관측](https://data.kma.go.kr/data/grnd/selectAwsRltmList.do?pgmNo=56) · '
                   '[백령도 대기 관측](https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=125)')
        st.download_button('기상·배경농도 일별 자료 CSV', b'\xef\xbb\xbf'+ledger, 'yeongdong-weather-observations.csv',
                           'text/csv', on_click='ignore', key='yeongdong_weather_csv')


def render_calculation(summary, unit, include_weather=False):
    changes = summary['may_to_june']
    value = summary['seasonal_gap_change']
    if value is None:
        st.info('유효 관측이 20일 이상인 달만 비교할 수 있습니다.')
    else:
        st.markdown(f'**전년과 비교한 관측 격차 변화 {value:+.2f} {unit}**')
        st.caption(f'강릉 − 삼척 격차의 5월 → 6월 변화는 2017년 {changes["2017"]["gap"]:+.2f}, '
                   f'2016년 {changes["2016"]["gap"]:+.2f} {unit}입니다. 두 변화의 차이를 계산했습니다.')
    if include_weather:
        render_weather_comparison()
    st.dataframe([{'월': month, '강릉': f'{values["near"]:.2f}' if values['days'] else '관측 부족',
                   '삼척': f'{values["reference"]:.2f}' if values['days'] else '관측 부족',
                   '강릉 − 삼척': f'{values["gap"]:+.2f}' if values['days'] else '관측 부족',
                   '유효 관측일': f'{values["days"]}/{values["possible_days"]}일'}
                  for month, values in summary['months'].items() if not month.endswith('-07')],
                 hide_index=True, width='stretch')
    sensitivity = summary['seasonal_gap_change_excluding_first_five']
    if sensitivity is not None:
        st.caption(f'두 해의 6월 첫 5일을 제외하면 격차 변화의 차이는 {sensitivity:+.2f} {unit}입니다.')
    st.caption('동일 시간대의 관측을 비교했습니다. 기상, 외부 유입, 발전원 변화가 함께 작용했을 수 있습니다.')


def render_evidence(source):
    implemented, reported, emissions, study = (source[key] for key in (
        'implementation', 'government', 'emissions', 'published_estimate'))
    plants = implemented['plants']
    scope = ', '.join(f'{row["name"]} {row["units"]}' for row in plants)
    st.markdown(f'**가동중단 대상 8기 · 정격 용량 합계 {sum(row["capacity_mw"] for row in plants):,} MW**  \n{scope}')
    st.caption(implemented['operator_transition']+' 호기별 발전량과 대체 전원 비용은 공개 근거에서 확인되지 않았습니다.')
    st.markdown(f'**충남 보령·서천 4기** · 배출 감축 추정 NOx {emissions["nox_tonnes"]:,}톤, '
                f'SOx {emissions["sox_tonnes"]:,}톤, 총먼지 {emissions["tsp_tonnes"]:,}톤')
    st.caption(f'PM2.5 환산 {emissions["pm25_equivalent_tonnes"]}톤은 2차 생성분을 포함한 추정입니다.')
    st.markdown(f'**충남 농도** · 공표 관측 {reported["observed_pm25_reference"]} → '
                f'{reported["observed_pm25_shutdown"]} µg/m³ · 가동중단에 따른 대기질 모의 감소 '
                f'{reported["estimated_pm25_reduction"]:.1f} µg/m³')
    st.caption(reported['observed_scope']+' '+reported['modeled_scope'])
    st.markdown(f'**영동 인근 연구** · 기상을 고려한 비교에서 PM2.5 감소 '
                f'{study["reduction_low"]}–{study["reduction_high"]} µg/m³를 추정했습니다.')
    st.caption('영동 연구는 강릉·삼척 측정소를 비교했고, 정부 모의 결과의 범위는 충남 권역입니다.')
    st.caption(f'[정부 발표]({reported["url"]}) · [배출 산정 연구]({emissions["url"]}) · '
               f'[영동 연구]({study["url"]}) · [운영사 연혁]({implemented["operator_url"]})')


def render():
    try:
        ledger, result, protocol, source, csv_bytes = load()
    except (OSError, ValueError, KeyError, TypeError):
        st.info('영동 발전 사례의 확인된 관측 자료를 열 수 없습니다.')
        return
    modes, settings = st.columns([3, 2], vertical_alignment='center')
    mode = modes.segmented_control('영동 사례 보기', VIEWS, default=VIEWS[0], required=True,
                                   label_visibility='collapsed', key='yeongdong_case_view')
    if mode == VIEWS[2]:
        render_evidence(source)
        return
    pollutant = settings.selectbox('관측 물질', list(POLLUTANTS), format_func=POLLUTANTS.__getitem__,
                                   key='yeongdong_pollutant')
    unit = protocol['pollutants'][pollutant]['unit']
    if mode == VIEWS[1]:
        render_calculation(result['summary'][pollutant], unit, include_weather=pollutant == 'PM25')
    else:
        year = st.segmented_control('관측 연도', (2016, 2017), default=2017, required=True,
                                    label_visibility='collapsed', key='yeongdong_observed_year')
        st.plotly_chart(observed_figure(ledger.loc[ledger.pollutant.eq(pollutant)], year, unit),
                        theme=None, width='stretch', config={'displayModeBar': False}, key='yeongdong_observed_plot')
        window = '가동중단 대상 기간' if year == 2017 else '같은 달 비교 기간'
        st.caption(f'음영은 {year}년 6월 {window}입니다. 강릉은 발전소에서 약 7km, 삼척은 약 40km입니다.')
    with st.popover('관측 기준과 자료'):
        st.caption('두 지점에서 동시에 유효한 시간만 사용합니다. 하루 18시간 이상일 때 일평균을 계산하고 '
                   '월 비교에는 유효 일평균 20일 이상이 필요합니다. 결측일은 그래프에서 비워 둡니다.')
        st.caption('NO₂와 SO₂는 에어코리아 원자료의 ppm에 1,000을 곱해 ppb로 표시했습니다.')
        st.link_button('에어코리아 확정 자료', source['airkorea_url'])
        st.download_button('영동 사례 일별 관측 CSV', b'\xef\xbb\xbf'+csv_bytes,
                           'yeongdong-shutdown-observations.csv', 'text/csv', on_click='ignore',
                           key='yeongdong_observations_csv')

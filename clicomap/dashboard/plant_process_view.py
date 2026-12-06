"""Expose the frozen Namjeju production and emissions replay as an inspectable process."""
import csv
from hashlib import sha256
from io import StringIO
import json
from math import fsum, isclose
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from .theme import style_fig


DATA = Path(__file__).resolve().parents[2]/'data/plant_replay/namjeju_bio_2014'
TABLES = ('annual_panel.csv', 'emissions_unit_month.csv', 'comparison_2013_2015.csv', 'sensitivity_2012_2015.csv')
POLLUTANTS = {'NOx': '질소산화물', 'SOx': '황산화물', 'total_dust': '총먼지'}
MODES = ('발전량·집약도', '월별 배출', '변화의 구성')


@st.cache_data(show_spinner=False)
def load():
    manifest = json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    bodies = {name: (DATA/name).read_bytes() for name in (*TABLES, 'sources.json')}
    if any(sha256(body).hexdigest() != manifest[name] for name, body in bodies.items()):
        raise ValueError('보관한 발전소 자료의 식별값을 확인하지 못했습니다.')
    tables = {name: list(csv.DictReader(StringIO(bodies[name].decode('utf-8-sig')))) for name in TABLES}
    for row in tables['annual_panel.csv']:
        monthly = [float(month['reported_kg']) for month in tables['emissions_unit_month.csv']
                   if month['month'].startswith(row['year']) and month['pollutant'] == row['pollutant']]
        if len(monthly) != 24 or not isclose(fsum(monthly), float(row['reported_emissions_kg']), abs_tol=1e-7):
            raise ValueError('발전소 월별 합계와 연간 공표 배출량을 대조하지 못했습니다.')
    return dict(tables=tables, downloads=bodies, sources=json.loads(bodies['sources.json']))


def selected(evidence, pollutant, baseline):
    annual = [row for row in evidence['tables']['annual_panel.csv'] if row['pollutant'] == pollutant]
    table = 'comparison_2013_2015.csv' if baseline == 2013 else 'sensitivity_2012_2015.csv'
    change = next(row for row in evidence['tables'][table] if row['pollutant'] == pollutant)
    return annual, change


def figure(evidence, pollutant, baseline, mode):
    annual, change = selected(evidence, pollutant, baseline)
    chart = go.Figure()
    unit = '기준연도 = 100'
    if mode == '월별 배출':
        rows = [row for row in evidence['tables']['emissions_unit_month.csv'] if row['pollutant'] == pollutant]
        months = sorted({row['month'] for row in rows})
        chart.add_scatter(x=[month+'-01' for month in months],
                          y=[fsum(float(row['reported_kg']) for row in rows if row['month'] == month)/1000 for month in months],
                          name='공표 월별 총배출', mode='lines+markers', marker=dict(size=3), connectgaps=False)
        chart.add_vline(x='2014-07-01', line_dash='dot', line_color='#9a4b20')
        unit = '배출량 (톤)'
    elif mode == '변화의 구성':
        start = next(row for row in annual if int(row['year']) == baseline)
        values = [float(start['reported_emissions_kg']), float(change['activity_component_kg']),
                  float(change['intensity_component_kg']), 0]
        chart.add_waterfall(x=[f'{baseline} 총량', '발전량 변화분', '단위배출 변화분', '2015 총량'],
                            y=[value/1000 for value in values], measure=['absolute', 'relative', 'relative', 'total'],
                            increasing=dict(marker=dict(color='#a65c34')), decreasing=dict(marker=dict(color='#316b58')),
                            totals=dict(marker=dict(color='#4e6377')))
        unit = '배출량 (톤)'
    else:
        start = next(row for row in annual if int(row['year']) == baseline)
        for key, label in [('generation_mwh', '발전량'), ('intensity_kg_per_mwh', '단위발전량당 배출'), ('reported_emissions_kg', '총배출')]:
            chart.add_scatter(x=[row['year'] for row in annual],
                              y=[100*float(row[key])/float(start[key]) for row in annual], name=label, mode='lines+markers')
        chart.update_xaxes(type='category')
    chart.update_layout(height=156, yaxis_title=unit, legend=dict(orientation='h', y=1.16),
                        margin=dict(l=5, r=5, t=10, b=6))
    return style_fig(chart)


def render():
    try:
        evidence = load()
    except (OSError, ValueError) as exc:
        st.info(str(exc))
        return
    left, middle, right = st.columns([1, 1, 2])
    pollutant = left.selectbox('공표 물질', list(POLLUTANTS), format_func=POLLUTANTS.__getitem__)
    baseline = middle.selectbox('비교 기준연도', (2013, 2012))
    mode = right.selectbox('관측 보기', MODES)
    annual, change = selected(evidence, pollutant, baseline)
    name = POLLUTANTS[pollutant]
    st.caption(f'{baseline} → 2015년 · 발전량 {float(change["generation_change_pct"]):+.2f}% · '
               f'단위발전량당 {name} {float(change["intensity_change_pct"]):+.2f}% · '
               f'{name} 총배출 {float(change["emissions_change_pct"]):+.2f}%')
    st.plotly_chart(figure(evidence, pollutant, baseline, mode), theme=None, width='stretch',
                    key='cw_namjeju_process_chart', config={'displayModeBar': False})
    if mode == '월별 배출':
        st.caption('점선은 2014년 7월 1일 사용전 검사 완료 기준일 · 호기별 실제 가동일과 연료 혼합률은 추가 확인이 필요합니다.')
    elif mode == '변화의 구성':
        st.caption(f'발전량 변화 {float(change["activity_component_kg"])/1000:+.2f}톤 + '
                   f'단위배출 변화 {float(change["intensity_component_kg"])/1000:+.2f}톤 = '
                   f'관측 총량 차이 {float(change["observed_change_kg"])/1000:+.2f}톤')
    else:
        st.caption(f'{baseline}년을 100으로 맞춘 연간 추이 · 2014년은 전환 과정이 포함되어 전후 비교에서 제외')
    with st.popover('자료와 계산 단계'):
        start = next(row for row in annual if int(row['year']) == baseline)
        end = next(row for row in annual if row['year'] == '2015')
        e0, e1 = (float(row['reported_emissions_kg']) for row in (start, end))
        g0, g1 = (float(row['generation_mwh']) for row in (start, end))
        st.write(f'① 발전량은 {g0/1000:,.0f} → {g1/1000:,.0f}GWh입니다.')
        st.write(f'② 공표 배출량을 발전량으로 나누면 {e0/g0:.5f} → {e1/g1:.5f}kg/MWh입니다.')
        st.write(f'③ {baseline}년 단위배출을 유지하고 2015년 발전량을 적용하면 '
                 f'{float(change["same_post_generation_baseline_intensity_kg"])/1000:.2f}톤입니다. '
                 f'실제 공표 배출량은 {e1/1000:.2f}톤입니다.')
        st.caption('기준 집약도 고정 → 발전량 변화 적용 → 이후 집약도 적용 순서로 총량 차이를 분해했습니다.')
        st.dataframe([{'연도': row['year'], '발전량 (GWh)': float(row['generation_mwh'])/1000,
                       '배출량 (톤)': float(row['reported_emissions_kg'])/1000,
                       '단위배출 (kg/MWh)': float(row['intensity_kg_per_mwh'])} for row in annual],
                      hide_index=True, width='stretch')
        st.write('분석 범위는 기력발전소 전체 200MW이고, 공식 발표의 바이오중유 도입 규모는 100MW입니다. '
                 '연료비중·정비·부하 변동과 처리 호기를 확인해야 정책의 기여를 따로 추정할 수 있습니다.')
        comparison_name = 'comparison_2013_2015.csv' if baseline == 2013 else 'sensitivity_2012_2015.csv'
        st.dataframe([{'물질': POLLUTANTS[row['pollutant']], '총배출 변화 (%)': float(row['emissions_change_pct']),
                       '단위배출 변화 (%)': float(row['intensity_change_pct'])}
                      for row in evidence['tables'][comparison_name]], hide_index=True, width='stretch')
        if pollutant == 'total_dust':
            st.write('총먼지는 굴뚝에서 보고한 먼지 질량입니다. PM2.5 비율과 지역 농도는 추가 자료가 필요합니다.')
        for source in evidence['sources']:
            st.link_button(source['title'], source['url'])
        st.download_button('월별 배출 원장 CSV', evidence['downloads']['emissions_unit_month.csv'],
                           'namjeju-monthly-reported-emissions.csv', 'text/csv', on_click='ignore')
        st.download_button('연간 발전량·배출 CSV', evidence['downloads']['annual_panel.csv'],
                           'namjeju-annual-generation-emissions.csv', 'text/csv', on_click='ignore')
    st.caption('공표 실적을 이용한 총량 변화의 분해 · 바이오중유 도입의 인과효과는 별도 검증이 필요합니다.')

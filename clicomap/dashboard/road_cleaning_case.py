"""Show roadside PM10 measurements and the separately reported cleaning workload."""
import csv
from io import StringIO

import plotly.graph_objects as go
import streamlit as st

from .theme import style_fig


def measured_changes(field):
    return [{**row, 'drop_ug_m3': row['before']-row['after'],
             'drop_from_published_means_pct': 100*(row['before']-row['after'])/row['before']}
            for row in field['seasons']]


def workload_rows(program):
    return [{**row, 'km_ratio': row['cleaned_km']/row['designated_km']}
            for row in [program['report_national'], *program['regions']]]


def render_measurements(case):
    field = case['field']
    seasons = measured_changes(field)
    fourth = seasons[-1]
    st.caption(f'{", ".join(field["regions"])} · 집중관리도로 {field["roads"]}곳 · 이동측정차량의 도로 재비산 PM10')
    chart = go.Figure()
    for key, title, color in [('before', '청소 전', '#7c827b'), ('after', '청소 후', '#487e79')]:
        chart.add_bar(x=[row['name'] for row in seasons], y=[row[key] for row in seasons], name=title,
                      marker_color=color, text=[row[key] for row in seasons], textposition='inside',
                      hovertemplate='%{y} µg/m³<extra>%{fullData.name}</extra>')
    chart.update_layout(height=164, barmode='group', margin=dict(l=0, r=3, t=2, b=0),
                        legend=dict(orientation='h', y=1.15), yaxis=dict(title='µg/m³', rangemode='tozero'))
    st.plotly_chart(style_fig(chart), theme=None, width='stretch', key='cw_road_pm10_before_after',
                    config={'displayModeBar': False})
    st.write(f'제4차 청소 전후 평균 차이 **{fourth["drop_ug_m3"]} µg/m³ 감소** · '
             f'환경부 공표 감소율 **{fourth["published_drop_pct"]:.1f}%**')
    pre, post = field['pre_minutes'], field['post_minutes']
    st.caption(f'제4차는 청소 시작 {pre[0]}~{pre[1]}분 전과 완료 {post[0]}~{post[1]}분 후에 측정했습니다. '
               '시간대별 교통량·기상과 청소하지 않은 비교도로 자료가 있어야 청소의 순효과를 추정할 수 있습니다.')
    with st.popover('측정과 집계 기준'):
        st.write(f'공개된 전후 평균으로 계산하면 {fourth["drop_from_published_means_pct"]:.1f}% 감소입니다. '
                 f'환경부의 {fourth["published_drop_pct"]:.1f}% 집계에 쓰인 구간별 원자료와 가중치는 보도자료에서 확인되지 않습니다.')
        st.write('차량 타이어 뒤에서 측정한 PM10에서 배경 PM10을 뺀 값입니다. '
                 '주민이 노출된 대기 중 PM₂.₅나 배출 감축량을 계산하려면 별도의 자료가 필요합니다.')
        st.link_button('한국환경공단 측정 방법', 'https://www.keco.or.kr/web/lay1/S1T166C1022/contents.do')


def render_workload(case):
    program = case['program']
    rows = workload_rows(program)
    places = {row['region']: row for row in rows}
    selected = places[st.selectbox('집행 지역', list(places), key='cw_road_workload_region')]
    designated, length, cleaned = st.columns(3)
    designated.metric('지정 도로', f'{selected["roads"]:,}개')
    length.metric('지정 도로 길이', f'{selected["designated_km"]:,.1f} km')
    cleaned.metric('누적 청소거리', f'{selected["cleaned_km"]:,} km')
    st.caption(f'누적 청소거리는 지정 도로 길이의 {selected["km_ratio"]:,.1f}배입니다. 개별 구간의 청소 횟수는 공개 집계에서 확인하기 어렵습니다.')
    plan = ' · '.join(f'{row["period"]} 하루 {row["passes"]}회 이상' for row in program['cleaning_min_daily_frequency'])
    fleet = program['vehicle_counts']
    difference = rows[0]['cleaned_km']-program['previous_cleaned_km']
    st.caption(f'전국 운영 기준 · {plan} · 제3차 대비 누적 청소거리 {difference:,} km 증가')
    st.write(f'**전국 PM10 {program["published_pm10_estimate_t"]:,}톤 감축 추정** · '
             f'부처가 청소차 {sum(fleet.values()):,}대에 차종별 단위 제거량을 적용한 값입니다.')
    st.caption('시도별 감축량을 산정하려면 각 지역의 차종별 운행 기록과 제거계수가 필요합니다.')
    with st.popover('산정 근거와 집행 자료'):
        st.write(' · '.join(f'{kind} {count:,}대' for kind, count in fleet.items()))
        support = program['four_year_purchase_support_krw']//100_000_000
        st.write(f'과거 4년간 전국 청소차 {program["four_year_supported_vehicles"]:,}대 구매에 국비 {support:,}억 원을 지원했습니다. '
                 '이 사례 기간의 지역별 설치비와 운영비는 공개 집계에서 확인할 수 없습니다.')
        stream = StringIO(newline='')
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        st.download_button('시도별 도로청소 집행 CSV', stream.getvalue().encode('utf-8-sig'),
                           'road-cleaning-2023-by-region.csv', 'text/csv', key='cw_road_workload_csv', on_click='ignore')


def render(case):
    display = st.segmented_control('도로청소 사례 보기', ['현장 측정', '집행 실적'], default='현장 측정',
                                   required=True, label_visibility='collapsed', key='cw_road_case_view')
    if display == '현장 측정':
        render_measurements(case)
    else:
        render_workload(case)
    st.link_button('환경부 원자료 열기', case['source'])

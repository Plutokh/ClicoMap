"""Show recorded construction and maintenance payments with their contract scope."""
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.yeongwol_filter_payments import LABELS, load, reconcile
from clicomap.data_access.yeongwol_incinerator_activity import (
    OUTSOURCING_LABELS, compare_activity, load as load_activity, project_cashflow, reconcile_outsourcing,
)
from .theme import palette, style_fig


def _activity(case, completion):
    comparison = compare_activity(load_activity()['rows'], case['site_address'], completion)
    rows = comparison['rows']
    metric = st.segmented_control('연도별 공표 지표', ['소각 처리량', '연간 유지관리비', '일평균 가동시간'],
                                  default='소각 처리량', required=True, key='cw_yeongwol_activity_measure')
    field, unit = {'소각 처리량': ('treated_tonnes', '톤/년'),
                   '연간 유지관리비': ('maintenance_million_krw', '백만원/년'),
                   '일평균 가동시간': ('reported_hours_per_day', '시간/일')}[metric]
    colors = palette()
    chart = go.Figure()
    for matched, label, color in ((False, '이전 장부 표기', colors['text_muted']),
                                  (True, '교체 계약 주소와 일치', colors['accent'])):
        group = [row for row in rows if row['address_match'] == matched]
        chart.add_bar(x=[str(row['year']) for row in group], y=[row[field] for row in group], name=label,
                      marker_color=color, text=[f"{row[field]:,.1f}".removesuffix('.0') for row in group],
                      textposition='outside', cliponaxis=False,
                      hovertemplate='%{x}년 · %{y:,.1f} '+unit+'<extra>%{fullData.name}</extra>')
    chart.update_layout(height=165, yaxis_title=unit, xaxis_type='category', xaxis_categoryorder='category ascending',
                        legend=dict(orientation='h', y=1.3), margin=dict(l=4, r=8, t=16, b=3))
    st.plotly_chart(style_fig(chart), theme=None, width='stretch', key='cw_yeongwol_activity_chart',
                    config={'displayModeBar': False})
    zero = next((row for row in reversed(rows) if row['address_match'] and row['phase'] == '공사 이후'
                 and row['treated_tonnes'] == 0 and row['reported_hours_per_day'] == 0), None)
    if zero:
        st.caption(f"{zero['year']}년은 처리량 0톤, 일평균 가동시간 0시간, "
                   f"시설 유지관리비 {zero['maintenance_million_krw']:,.0f}백만원으로 공표됐습니다.")
    if not comparison['comparable_active_years']:
        st.info('공사 전후 같은 주소와 허가일로 확인된 가동 연도 쌍을 확보하지 못했습니다. 교체 효과를 평가하려면 공사 전후에 가동한 날의 배출구 측정과 처리량이 필요합니다.')
    st.caption(f'{completion} 본공사 장부 준공일 · 공사 연도 처리량은 연간 합계입니다. 시설 유지관리비와 별도 계약 지급액의 중복 여부를 확인해야 합산할 수 있습니다.')
    with st.popover('연도별 원표와 주소 확인'):
        st.dataframe([{'연도': row['year'], '공표 시설명': row['facility'], '공표 주소': row['address'],
                       '공표 허가일': row['permit_date_reported'], '시설용량 (톤/일)': row['rated_tonnes_per_day'],
                       '처리량 (톤/년)': row['treated_tonnes'], '가동시간 (시간/일)': row['reported_hours_per_day'],
                       '유지관리비 (백만원/년)': row['maintenance_million_krw'],
                       '처리 톤당 시설 유지관리비 (원)': (f"{row['facility_cost_per_tonne_krw']:,.0f}" if row['facility_cost_per_tonne_krw'] is not None
                                               else '처리량 0톤' if row['address_match'] else '주소 표기 대조 필요'),
                       '출처': row['source']['url']} for row in rows], hide_index=True, width='stretch', height=170,
                     column_config={'출처': st.column_config.LinkColumn(display_text='공공소각 원표 열기')})
        st.caption('2021~2022년은 지번과 허가일 표기가 다릅니다. 원표 값은 함께 제시하고 배출구 연속성은 별도로 확인합니다.')


def _outsourcing(register):
    annual = register['annual_outsourcing']
    annual_ledger = reconcile_outsourcing(annual)
    contract = register['outsourcing']
    ledger = reconcile_outsourcing(contract)
    st.caption(f"생활폐기물 연간 위탁 계약 지급 {annual_ledger['paid_krw']:,}원 · 계약번호 {annual['contract_id']}")
    st.caption(f"소각폐기물 하반기 위탁 · 최초 {contract['original_krw'] / 1e6:,.1f}백만원 → "
               f"변경 계약 {contract['amended_krw'] / 1e6:,.1f}백만원 → 지급 {ledger['paid_krw'] / 1e6:,.1f}백만원")
    chart = go.Figure()
    for key, entry, color in zip(OUTSOURCING_LABELS, (annual_ledger, ledger), ('accent', 'text_muted'), strict=True):
        payments = entry['payments_by_month']
        chart.add_bar(x=list(payments), y=[amount/1e6 for amount in payments.values()], name=OUTSOURCING_LABELS[key],
                      marker_color=palette()[color], hovertemplate='%{x|%Y-%m} · %{y:,.2f}백만원<extra>%{fullData.name}</extra>')
    chart.update_layout(height=170, barmode='group', yaxis_title='월 지급액 (백만원)', xaxis_type='date',
                        legend=dict(orientation='h', y=1.25), margin=dict(l=4, r=8, t=10, b=3))
    st.plotly_chart(style_fig(chart), theme=None, width='stretch', key='cw_yeongwol_outsourcing_chart',
                    config={'displayModeBar': False})
    dates = ' · '.join(annual['shutdown_change_dates'])
    st.caption(f'연간 계약의 {dates} 변경 사유에 소각시설 가동중지가 기록돼 있습니다.')
    st.caption(f"하반기 계약은 {contract['amended_date']}에 예정 물량 {contract['reduction_planned_tonnes']:,}톤 감량과 분담비율 변경을 기록했습니다. "
               '실제 위탁 반입량과 처리처 배출을 확인해야 처리 장소가 바뀐 영향까지 계산할 수 있습니다.')
    source_a, source_b = st.columns(2)
    source_a.link_button('연간 위탁처리 계약 원문', annual['source']['url'])
    source_b.link_button('하반기 위탁처리 계약 원문', contract['source']['url'])


def render():
    case = load()
    records = case['records']
    summary = reconcile(records)
    register = load_activity()
    project, service = st.columns(2)
    project.metric('교체 사업 확인 지급액', f"{summary['totals']['investment'] / 10_000:,.1f}만원",
                   help='2023년 본공사·실시설계·관급자재 3건의 지급총액을 합산했습니다.')
    service.metric('별도 여과포·청소 확인 지급액', f"{summary['totals']['maintenance'] / 10_000:,.1f}만원",
                   help='2021~2024년 확인된 관련 계약 5건의 지급총액입니다.')
    history, activity, outsourced, details = st.tabs(['실제 지급 시계열', '처리량·유지관리비', '외부 위탁 지급', '지급 내역과 출처'])
    with history:
        colors = palette()
        cash = project_cashflow(records, register['verified_projects'])
        chart = go.Figure()
        for (scope, label), color in zip(LABELS.items(), ('accent', 'text_muted'), strict=True):
            chart.add_bar(x=list(cash[scope]), y=[amount/1e6 for amount in cash[scope].values()], name=label,
                          marker_color=colors[color], hovertemplate='%{x|%Y-%m} · %{y:,.2f}백만원<extra>%{fullData.name}</extra>')
        chart.update_layout(height=172, barmode='group', yaxis_title='월 지급액 (백만원)', xaxis_type='date',
                            legend=dict(orientation='h', y=1.21),
                            margin=dict(l=4, r=8, t=8, b=3))
        st.plotly_chart(style_fig(chart), theme=None, width='stretch', key='cw_yeongwol_paid_chart',
                        config={'displayModeBar': False})
        st.caption('영월군 최신 장부에서 확인한 회차별 지급을 실제 지급월에 모았습니다. 막대는 연결된 계약의 지급만 포함합니다.')
    with activity:
        completed = next(row['completed'] for row in records if row['id'] == '202300112230')
        _activity(case, completed)
    with outsourced:
        _outsourcing(register)
    with details:
        by_id = {item['id']: item for item in register['verified_projects']}
        st.dataframe([{'구분': LABELS[row['scope']], '항목': row['label'], '계약일': row['signed'],
                       '장부 준공일': row['completed'],
                       '지급일': ' · '.join(payment['day'] for payment in by_id[row['id']]['payments']),
                       '선금 (원)': row['advance_krw'], '준공금 (원)': row['final_krw'],
                       '지급총액 (원)': row['paid_krw'], '공개 원문': by_id[row['id']]['source']['url']} for row in records],
                     hide_index=True, height=170, width='stretch',
                     column_config={'공개 원문': st.column_config.LinkColumn(display_text='원문 열기')})
    st.caption('정비비는 영월군 소각시설 명칭으로 확인된 계약의 합계입니다. 개별 배출구의 교체 전후 농도·유량과 날짜별 처리량은 추가 자료가 필요합니다.')

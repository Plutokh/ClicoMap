"""Domain-specific result panels over already validated conversation records."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .answer_presentation import VOC_MATERIAL_SIDES, is_voc_material_result, voc_material_label
from .compact_review_board import _panels,_table
from .adaptive_result_board import _display
from .theme import style_fig


def _shore(result):
    doc=result['document'];x=doc['results'];proxy=doc['request']['profile_use']=='other_site_proxy'
    status='자체 수요·부하·단가 가정 · 공개 기술계수·제조사 곡선 전용 · 전체 사업 경제성과 별도' if proxy else '요청한 선박·연도의 공개 발표 기록 · 다른 항만의 정책효과와 별도'
    if x['energy_cost_difference_krw'] is not None and x['energy_cost_difference_krw']<0:status+=' · 운전 에너지비 증가'
    if x['net_nox_kg'] is not None and x['net_nox_kg']<0:status+=' · NOx 순증가'
    if any(r['판정']=='미충족' for r in result.get('tables',{}).get('명시 목표의 판정',[])):status+=' · NOx 감축 목표 미충족'
    def operating():
        st.caption('동일 공급 전력의 연료비−전기 변동비입니다. 기본·수요·접속 요금, 설치·정비·노무·전체 NPV는 포함하지 않습니다.')
        _table([{'항목':label,'값(원)':_display(x[key]) if x[key] is not None else '단가·가격연도 필요','구분':basis} for key,label,basis in [
            ('fuel_cost_krw','발전기 연료비','제조사 곡선·명시 연료단가 가정'),('shore_cost_krw','육상전력 비용','자체 변동비 가정' if proxy else '해당 연도 발표 전기요금'),
            ('energy_cost_difference_krw','운전 에너지비 차이','양수는 감소 · 음수는 증가')]],height=140,row_height=24)
    def load_curve():
        from clicomap.planning.energy_profiles import interpolate_sfoc
        rated=doc['request']['rated_shaft_kw'];loads=np.linspace(.25,1,76)
        rates=[rated*l*interpolate_sfoc(doc['source_snapshot']['engine'],float(l))/1000 for l in loads]
        fig=go.Figure(go.Scatter(x=loads*100,y=rates,mode='lines',name='제조사 곡선 전용'))
        fig.add_scatter(x=[r['load_fraction']*100 for r in doc['segments']],y=[r['fuel_kg']/r['hours'] for r in doc['segments']],mode='markers',name='선택한 구간')
        fig.update_layout(height=170,xaxis_title='부하 (%)',yaxis_title='연료율 (kg/h)',margin=dict(l=5,r=5,t=5,b=5),legend=dict(orientation='h',y=-.3))
        st.caption('시간당 연료율은 출력×SFOC로 계산합니다. 다른 현장 실측곡선이 아니며 25% 미만은 외삽하지 않습니다.')
        st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_shore_load_chart',config={'displayModeBar':False})
    def historical():
        st.caption('나라호 한 선박의 연간 발표 기록입니다. 새 사업의 수요·요금으로 전용하지 않습니다.')
        _table([{'연도':r['year'],'전력(kWh)':r['shore_kwh'],'발표 전기요금(원)':r['electricity_krw']} for r in doc['source_snapshot']['case']['records']],height=170,row_height=24)
    def boundaries():
        items=[('onsite_nox_kg','현장 NOx 대체량','kg','기술파일·효율 전용 가정'),
            ('grid_nox_kg','전력 공급 NOx','kg','소비단 전력계수 필요'),('net_nox_kg','NOx 순대체량','kg','현장−전력 공급 · 음수는 증가'),
            ('pm25_kg','PM2.5 감축량','kg','현장·전력 배출계수 필요'),('capex_krw','설치 사업비','원','같은 설비의 정산자료 필요'),
            ('full_opex_krw','전체 운영비','원','접속·정비·노무 등 필요'),('npv_krw','순현재가치','원','수명·전체 현금흐름 필요'),
            ('health_benefit_krw','건강편익','원','농도·노출·건강반응 필요')]
        _table([{'항목':label,'값':_display(x[key]) if x[key] is not None else '근거 필요','단위':unit,'구분':basis} for key,label,unit,basis in items],height=202,row_height=18)
    panels=[('부하·연료' if proxy else '과거 공개 기록',load_curve if proxy else historical),('운전 에너지비',operating),('배출·경제성 경계',boundaries)]
    if proxy:
        panels.append(('부하별 원장',lambda:_table(result['tables']['부하별 공급과 연료'],height=190,row_height=22)))
        if x['energy_cost_difference_krw'] is not None:panels[0],panels[1]=panels[1],panels[0]
        if result.get('tables',{}).get('명시 목표의 판정'):
            def targets():
                _table(result['tables']['명시 목표의 판정'],height=90,row_height=28)
                st.caption('기술계수를 다른 현장에 전용한 조건부 판정입니다. 전력 공급 NOx를 차감한 순대체량이며, 미충족 시 실행안으로 추천하지 않습니다.')
            panels.insert(0,('NOx 목표 판정',targets))
    return status,panels


def _voc(result):
    from clicomap.reporting.voc import display

    doc=result['document'];x=doc['result'];material=is_voc_material_result(result)
    if material:
        status = ('입력한 비율로 공기 중 배출량을 추정했습니다.' if x['complete'] else
                  '공기 중 배출량을 비교하려면 기존·신규 용제가 공기로 나가는 비율(%)을 입력해 주세요.')
    else:
        status = '선택한 사업·연도의 공개 산정식을 재계산한 결과'
    def balances():
        if material:
            rows = []
            for label, metric, difference, missing in (
                ('재료에 든 VOC (kg)', 'contained_voc_kg', 'conditional_contained_voc_change_kg', '미산출'),
                ('공기로 나간 VOC 추정량 (kg)', 'conditional_air_voc_kg', 'conditional_air_voc_change_kg',
                 '공기배출분율 필요'),
            ):
                cells = {name: x[f'{side}_{metric}'] for side, name in VOC_MATERIAL_SIDES}
                cells['기존−신규'] = x[difference]
                rows.append({'항목': label, **{name: missing if value is None else display(value)
                                             for name, value in cells.items()}})
            st.table(pd.DataFrame(rows).set_index('항목'))
        else:
            _table([{'항목':'원문 발표 변화','값(kg/년)':x['reported_change_kg_per_year']},
                {'항목':'표시 입력·식 재계산','값(kg/년)':x['recalculated_change_kg_per_year']},
                {'항목':'원문−재계산 차이','값(kg/년)':x['reported_minus_recalculated_change_kg_per_year']}],height=135,row_height=26)
    def limits():
        st.write('공개 사업 산정·제품 함유량·조건부 공기방출량은 구분합니다. PM2.5·오존·2차 유기에어로졸·건강편익은 이 물질수지로 자동 계산하지 않습니다.')
        st.write('지원사업 전체의 발표 지원액은 이 현장의 실제 설치비·추가 운영비·편익과 다른 범위입니다.')
        if doc.get('selected_cost_reference'):_table([doc['selected_cost_reference']])
    ledger = ([dict(row, 항목=voc_material_label(row['항목'])) for row in result['rows']]
              if material else result['rows'])
    panels=[('물질수지' if material else '공개 산정 대조',balances),('상세 원장',lambda:_table(ledger)),('비용·대기 영향 경계',limits)]
    targets=result.get('tables',{}).get('명시 목표의 판정')
    if targets:
        if any(row['판정']=='미충족' for row in targets):status+=' · VOC 감축 목표 미충족'
        panels.insert(0,('VOC 목표 판정',lambda:_table(targets,height=100,row_height=28)))
    if material and x['conditional_air_voc_change_kg'] is not None and x['conditional_air_voc_change_kg']<0:status+=' · 공기방출 VOC 증가'
    return status,panels


def render(result, *, actions=None):
    from clicomap.reporting.voc import display as display_voc

    status,panels=_shore(result) if result['kind']=='shore' else _voc(result)
    st.subheader(result['title']);st.caption(status)
    metrics = result['metrics']
    if is_voc_material_result(result):
        metrics = [next(metric for metric in metrics if metric['label']=='공기방출 VOC 감소')]
    with st.container(key='cw_compact_result_summary'):
        for col,m in zip(st.columns(len(metrics)),metrics):
            formatter=display_voc if result['kind']=='voc' else _display
            value='공기배출분율 필요' if m['value'] is None and result['kind']=='voc' else '근거 필요' if m['value'] is None else formatter(m['value'])+(' '+m['unit'] if m['unit'] else '')
            col.metric(m['label'],value,help=m['basis'])
    if actions:
        actions()
    _panels(panels,'cw_domain_'+result['seal'],bounded=False)


def render_voc_details(result):
    _, panels = _voc(result)
    _panels(panels,'cw_domain_'+result['seal'],bounded=False)

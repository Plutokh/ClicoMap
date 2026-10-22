"""Review 47 pathways and calculate only explicit, bounded mechanism branches."""
from copy import deepcopy

import pandas as pd
import streamlit as st

from clicomap.data_access.policy_methods import load_methods
from clicomap.planning.documents import dumps, fingerprint
from clicomap.planning.policy_workspace import (EVIDENCE, MODELS, PATH_MODELS, COST_ITEMS,
    parameter_rows, readiness, assessment, calculate, cashflow)
from clicomap.reporting.policy_workspace import html_report, csv_report, LABELS


def render(plan):
    st.subheader('정책 검토 작업공간')
    st.caption('지역·기간·대상 범위를 정하고, 확보 자료와 가정을 구분합니다. 입력 변경 시 이전 결과와 다운로드를 숨깁니다.')
    try:
        methods = load_methods()
    except (OSError, ValueError, KeyError) as exc:
        st.error('방법론 근거를 확인하지 못했습니다: '+str(exc)); return
    token = fingerprint([plan['question'], [r['id'] for r in plan['pathways']]])[:12]
    def key(s): return 'pw_'+token+'_'+s
    region = st.text_input('평가 지역·시설·실', key=key('region'))
    period = st.text_input('평가 시작·종료 및 시간 범위', placeholder='예: 2026-11-01 00시~11-03 00시, 총 48시간', key=key('period'))
    boundary = st.text_area('사업 대상·기준선·정책 후 조건', placeholder='배출구/설비/선박군/실의 범위와 같은 서비스를 비교하는 방법', key=key('boundary'))
    names = {r['id']:r['name'] for r in plan['pathways']}
    pathway = st.selectbox('물리모델을 검토할 정책', list(names), format_func=names.get, key=key('pathway'))
    pollutants = next(r['pollutants'] for r in plan['pathways'] if r['id']==pathway)
    pollutant = st.selectbox('이번 계산·검토의 오염물질', pollutants, key=key('pollutant_'+pathway))
    with st.expander('지역 자료 확보 상태 검토', expanded=False):
        st.caption('자동 확보된 현장값은 없습니다. “사용자 제공 관측”은 출처를 입력해도 아직 검증 전입니다. 이 표의 상태만으로 계산 입력값을 채우지 않습니다.')
        checklist = st.data_editor(pd.DataFrame(readiness(plan['pathways'])), hide_index=True,
            disabled=['pathway_id','pathway','requirement'], key=key('readiness'),
            column_config={'pathway_id':None, 'pathway':st.column_config.TextColumn('정책'),
                'requirement':st.column_config.TextColumn('필요 자료'),
                'status':st.column_config.SelectboxColumn('근거 구분', options=EVIDENCE, required=True),
                'reference':st.column_config.TextColumn('출처·기간·지역·가정 사유')}).to_dict('records')
    model = PATH_MODELS.get(pathway)
    effect = None
    effect_issue = '선택 정책의 정량 효과는 아직 계산하지 않았습니다.'
    rows, confirmed = [], False
    if model:
        info = MODELS[model]
        st.write('지원하는 세부 가지: '+info['name'])
        st.write(info['structure'])
        st.code(info['formula'], language=None)
        st.warning(info['boundary'])
        example_key = key('example_'+pathway)
        example = st.checkbox('설명용 가상 예제로 입력값 채우기', key=example_key)
        if example:
            st.warning('모든 예제 수치는 가정입니다. 실제 사업의 예측·관측·투자 근거가 아닙니다.')
        rows = st.data_editor(pd.DataFrame(parameter_rows(model, example)), hide_index=True,
            key=key('parameters_'+pathway+'_'+str(example)),
            disabled=['parameter','label','unit'],
            column_config={'parameter':None, 'label':st.column_config.TextColumn('변수'),
                'unit':st.column_config.TextColumn('단위'), 'value':st.column_config.NumberColumn('값', format='%.6f'),
                'evidence':st.column_config.SelectboxColumn('근거 구분', options=EVIDENCE, required=True),
                'source':st.column_config.TextColumn('출처·지역·기간 또는 가정 사유')}).to_dict('records')
        # Pandas converts nullable numbers to NaN; convert back to JSON-safe missing.
        for row in rows:
            if pd.isna(row['value']): row['value'] = None
        confirmed = st.checkbox('같은 오염물질·기간·단위·모델 경계와 입력값 근거를 확인했습니다', key=key('confirmed_'+pathway))
    else:
        st.info('이 정책의 물리적 효과 계산기는 아직 없습니다. 자료·모델 검토표와 사업 현금흐름 검토는 사용할 수 있습니다. 차량 정책은 위 차량군 계산 경로에서 평가합니다.')
        effect_issue = '선택 정책의 전용 물리모델 미구현; 배출·농도·건강 효과 미산출.'
    st.write('사업비·투자 검토 항목')
    st.caption(' · '.join(COST_ITEMS))
    finance_on = st.checkbox('이 사업의 현금흐름도 검토', key=key('finance_on'))
    finance_args = None
    finance_issue = '현금흐름 미검토; 사업비·투자성 미산출.'
    if finance_on:
        perspective = st.radio('비용 부담 관점', ['공공 예산','민간 사업'], horizontal=True, key=key('perspective'))
        st.caption('이 사업 전체의 원장입니다. 복수 정책 각각의 비용으로 중복 합산하지 않습니다. 건강편익·사회적 비용편익비·투자 추천은 계산하지 않습니다.')
        years = st.number_input('현금흐름 종료 연도 t (0은 즉시, 1~50년)', min_value=1, max_value=50, value=5, key=key('years'))
        price_year = st.number_input('가격·할인 기준연도 (불변가격 KRW)', min_value=1900, max_value=2200, value=None, key=key('price_year'))
        discount = st.number_input('실질 연 할인율 (%)', min_value=0., max_value=100., value=None, key=key('discount'))
        st.caption('0년 지출에는 초기 설치비, 이후 지출에는 운영·정비·교체비를 반영하세요. 절감·수입·잔존가치는 해당 연도 수입에 기록합니다. 없는 항목도 확인 후 0을 직접 입력하세요.')
        flows = st.data_editor(pd.DataFrame([dict(year=i, cost_krw=None, receipts_krw=None,
            evidence='미확보', source='') for i in range(years+1)]), disabled=['year'], hide_index=True,
            key=key('flows_'+str(years)), column_config={
                'year':st.column_config.NumberColumn('t'), 'cost_krw':st.column_config.NumberColumn('지출 (원)', min_value=0.),
                'receipts_krw':st.column_config.NumberColumn('수입·절감 (원)', min_value=0.),
                'evidence':st.column_config.SelectboxColumn('근거 구분', options=EVIDENCE, required=True),
                'source':st.column_config.TextColumn('물량×단가·가격연도·부담주체·근거')}).to_dict('records')
        for row in flows:
            row['year'] = int(row['year'])
            for col in ('cost_krw','receipts_krw'):
                if pd.isna(row[col]): row[col] = None
        finance_args = [flows, None if discount is None else discount/100, price_year, perspective]
    current = dict(plan=plan, context=[region,period,pollutant,boundary], checklist=checklist,
                   pathway=pathway, parameters=rows, confirmed=confirmed,
                   finance_args=finance_args, method_versions=methods['versions'])
    stamp = fingerprint(current)
    record_key = key('record')
    if st.button('자료·조건을 검토하고 보고서 만들기', type='primary', key=key('build')):
        issues = []
        if model:
            try:
                effect = dict(calculate(model, rows, confirmed=confirmed), pathway_id=pathway, pathway_name=names[pathway])
            except ValueError as exc:
                effect_issue = str(exc)
        if effect is None: issues.append(effect_issue)
        finance = None
        if finance_args:
            try: finance = cashflow(*finance_args)
            except ValueError as exc: finance_issue = str(exc)
        if finance is None: issues.append(finance_issue)
        try:
            doc = assessment(plan, checklist, region=region, period=period, pollutant=pollutant, boundary=boundary,
                             effect=effect, finance=finance, issues=issues, method_sources=methods['sources'])
            doc['source_versions'] = deepcopy(methods['versions'])
            st.session_state[record_key] = dict(stamp=stamp, document=doc)
        except ValueError as exc:
            st.session_state.pop(record_key, None)
            st.error(str(exc))
    record = st.session_state.get(record_key)
    if not record or record['stamp'] != stamp:
        if record: st.info('조건이 바뀌었습니다. 검토를 다시 실행하면 새 보고서를 받을 수 있습니다.')
        return
    doc = record['document']
    st.subheader('정책 검토 결과')
    if doc['conditional_effect']:
        result = doc['conditional_effect']
        st.warning('조건부 결과입니다. 입력값의 관측 주장은 미검증이며, 가상 예제의 결과를 실 정책 효과로 사용하지 마세요. 음수 감소량은 증가입니다.')
        for k,v in result['values'].items(): st.metric(LABELS[k], f'{v:,.6g}')
    else: st.info('정량 효과 미산출. 필요한 지역 자료와 모델 연결을 보고서에 정리했습니다.')
    if doc['finance']:
        for k in ('pv_cost_krw','pv_receipts_krw','net_present_cashflow_krw'):
            st.metric(LABELS[k], f"{doc['finance'][k]:,.0f}")
    for issue in doc['issues']: st.write('확인 필요: '+issue)
    st.caption(doc['limitation'])
    st.download_button('정책 검토 보고서 HTML', html_report(doc), 'policy-assessment.html', 'text/html', key=key('html'))
    st.download_button('정책 검토표 CSV', csv_report(doc), 'policy-assessment.csv', 'text/csv', key=key('csv'))
    st.download_button('정책 검토 입력·결과 JSON', dumps(doc), 'policy-assessment.json', 'application/json', key=key('json'))

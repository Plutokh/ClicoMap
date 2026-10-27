"""Offline source-backed examples, never silent defaults for the policy model."""
import pandas as pd
import streamlit as st

from clicomap.data_access.domestic_cases import load_cases
from clicomap.planning.domestic_cases import report
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.domestic_cases import html_report,csv_report
from clicomap.reporting.policy_workspace import LABELS


def render():
    with st.expander('국내 공개자료 사례 · 산업·난방·항만·실내 정화',expanded=False):
        st.caption('공개 관측·공시의 원단위로 계산 가능한 부분을 먼저 보여줍니다. 다른 사업의 계약·지급·예산은 구분하고, 미확보 입력은 0으로 채우지 않습니다.')
        try: data=load_cases()
        except (OSError,ValueError,KeyError) as exc:
            st.warning('국내 사례 근거 확인 실패: '+str(exc));return
        lookup={c['id']:c for c in data['cases']}
        selected=st.selectbox('국내 사례 선택',['']+list(lookup),
            format_func=lambda x:lookup[x]['name'] if x else '사례를 선택하세요',key='domestic_case_select')
        if not selected:return
        case=lookup[selected]
        st.write(case['region']+' · '+case['period'])
        st.warning('공개 보고값의 계산입니다. 정책의 인과효과·도시 농도·건강편익을 검증한 결과가 아닙니다.')
        rows=report(case,data['versions'])['observed_calculation']['values']
        st.dataframe(pd.DataFrame(rows).rename(columns={'label':'항목','value':'값','unit':'단위·범위','formula':'계산 근거'}),hide_index=True)
        st.write('확보한 현장 자료와 출처')
        st.dataframe(pd.DataFrame(case['evidence']).rename(columns={'item':'자료','status':'자료 성격','source_id':'출처','locator':'원문 위치'}),hide_index=True)
        st.write('실제 금액·계약·지급 원장 (대상 범위 확인 필요)')
        st.dataframe(pd.DataFrame(case['costs']).rename(columns={'item':'비용 항목','value_krw':'금액 (원)','value':'단가',
            'unit':'단위','kind':'금액 성격','scope':'대상·범위','price_year':'가격연도','source_id':'출처','locator':'원문 위치','target_match':'선택 현장과 일치'}),hide_index=True)
        st.info('선택한 현장·기간의 전체 설치·운영비 원장은 미확보입니다. 타 사업비를 자동 배분하지 않으며 현장별 NPV는 미산출입니다.')
        st.write('기존 물리모델에 연결할 입력값')
        st.dataframe(pd.DataFrame(case['scenario_parameters']).drop(columns=['parameter']).rename(columns={
            'label':'변수','unit':'단위','value':'값','status':'자료 구분','source_id':'출처','note':'출처·전용·가정 사유'}),hide_index=True)
        for note in case['caveats']:st.caption('한계·불일치: '+note)
        st.write('추가 확보 필요: '+' · '.join(case['gaps']))
        scenario=st.checkbox('공개값 전용·대용값·가정이 포함된 비교도 검토',key='dc_scenario_'+selected)
        confirmed=False
        if scenario:
            confirmed=st.checkbox('표시한 대용값·가정과 평가 경계를 확인했습니다',key='dc_confirmed_'+selected)
        doc=report(case,data['versions'],include_scenario=scenario and confirmed,confirmed=confirmed)
        s=doc['conditional_scenario']
        if s:
            if s['status']=='not_calculated_missing_inputs':st.warning('정량 비교 미산출. 미확보 입력: '+' · '.join(s['missing']))
            else:
                st.warning('명시적 가정에 따른 조건부 비교이며 원 관측일 재현·실측 효과가 아닙니다.')
                for k,v in s['values'].items():st.metric(LABELS[k],f'{v:,.6g}')
        elif scenario:st.info('가정 확인 전에는 공개값 재계산 보고서만 제공합니다.')
        used={r['source_id'] for r in case['evidence']+case['costs']}
        for key in sorted(used):
            ref=data['sources'][key]
            st.markdown('['+key+']('+ref['url']+')')
        st.caption('입력·결과 지문: '+fingerprint(doc))
        st.download_button('국내 사례 보고서 HTML',html_report(doc,data['sources']),'domestic-policy-case.html','text/html',key='dc_html')
        st.download_button('국내 사례 근거·계산 CSV',csv_report(doc),'domestic-policy-case.csv','text/csv',key='dc_csv')
        st.download_button('국내 사례 입력·결과 JSON',dumps(doc),'domestic-policy-case.json','application/json',key='dc_json')

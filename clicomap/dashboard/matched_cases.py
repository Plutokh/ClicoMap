"""Supplemental public evidence and user-confirmed native-unit comparisons."""
import pandas as pd
import streamlit as st

from clicomap.data_access.matched_cases import load_cases
from clicomap.planning.matched_cases import report
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.matched_cases import html_report,csv_report


def _results(rows):
    frame=pd.DataFrame(rows).astype(object)
    st.dataframe(frame.where(pd.notna(frame),'미산출').rename(columns={'label':'항목','value':'값','unit':'단위·기간','formula':'계산·해석','status':'자료 구분'}),hide_index=True)


def render():
    with st.expander('추가 수집 · 산업·난방·항만의 같은 경계 배출·비용',expanded=False):
        st.caption('기존4종 사례는 유지합니다. 추가 원문11건에서 산업3년·난방43일·나라호5년 기록과 양평 설치·난방비를 확인했습니다.')
        try:data=load_cases()
        except (OSError,ValueError,KeyError) as exc:
            st.warning('추가 현장 근거 확인 실패: '+str(exc));return
        lookup={c['id']:c for c in data['cases']}
        selected=st.selectbox('추가 현장 사례',['']+list(lookup),format_func=lambda x:lookup[x]['name'] if x else '사례를 선택하세요',key='matched_case_select')
        if not selected:return
        c=lookup[selected]
        st.write(c['scope']+' · '+c['period'])
        st.warning('같은 현장·회사에 관한 공개 기록도 설비·기간 경계가 다를 수 있습니다. 실제 지급 증빙과 설비별 완전 비용원장은 미확보이며 NPV·원/kg·건강편익은 미산출입니다.')
        doc=report(c,data['versions'])
        st.write('확보 기록의 재계산');_results(doc['record_calculation']['rows'])
        st.write('설치·운영 금액과 범위')
        costs=pd.DataFrame(c['costs']).drop(columns=['key']).astype(object)
        st.dataframe(costs.where(pd.notna(costs),'미확보').rename(columns={'label':'항목','value':'금액','unit':'단위·시점','price_year':'가격연도','status':'금액 성격','scope':'대상 범위','source_id':'원문','locator':'원문 위치'}),hide_index=True)
        st.info(c['connection'])
        for note in c['limitations']:st.caption('해석·불일치: '+note)
        st.write('대용값·가정·미확보 입력')
        scenario=st.checkbox('대용값·가정을 포함한 비교 검토',key='mc_scenario_'+selected)
        overrides={};service=False;confirmed=False
        if c['parameters']:
            frame=pd.DataFrame(c['parameters']).rename(columns={'key':'변수명','label':'변수','value':'값','unit':'단위','status':'기본값 구분','source_id':'기본값 근거','note':'사유'})
            if scenario:
                edited=st.data_editor(frame,disabled=[k for k in frame.columns if k!='값'],hide_index=True,key='mc_inputs_'+selected,
                    column_config={'값':st.column_config.NumberColumn('값',min_value=0.0)})
                for r in edited.to_dict('records'):
                    v=r['값'];v=None if pd.isna(v) else float(v)
                    original=next(x['value'] for x in c['parameters'] if x['key']==r['변수명'])
                    if v!=original:overrides[r['변수명']]=v
                st.caption('변경한 값은 출처와 무관하게 사용자 가정으로 저장됩니다. 빈 입력은0이 아닙니다. 전력 계수는 소비단 kg/kWh 기준입니다.')
            else:st.dataframe(frame,hide_index=True)
        if scenario:
            if c['method']=='metered_heat':
                service=st.checkbox('서로 다른 두 구역군의 유효 난방서비스가 같다고 가정합니다',key='mc_service_'+selected)
            confirmed=st.checkbox('자료 범위·대용값·가정과 미산출 항목을 확인했습니다',key='mc_confirmed_'+selected)
        if scenario and confirmed:
            try:doc=report(c,data['versions'],include_scenario=True,confirmed=True,service_equivalent=service,overrides=overrides)
            except ValueError as exc:
                st.error(str(exc));return
            s=doc['scenario']
            if s['rows']:
                st.warning('조건부 반사실 비교입니다. 대용계수·서비스·운전조건의 전용 결과를 실제 정책효과로 해석하지 마세요.')
                _results(s['rows'])
            if s['missing']:st.info('미산출·추가 입력: '+' · '.join(s['missing']))
        elif scenario:st.info('확인 전 보고서에는 공개 기록 재계산만 포함합니다.')
        st.write('필수 미확보: '+' · '.join(c['gaps']))
        with st.expander('현장 원단위 기록과 원문'):
            st.dataframe(pd.DataFrame(c['records']),hide_index=True)
            for ref in sorted({r['source_id'] for r in c['evidence']+c['costs']+c['parameters'] if r['source_id']}):
                st.markdown('['+ref+']('+data['sources'][ref]['url']+')')
        st.caption('입력·결과 지문: '+fingerprint(doc))
        st.download_button('추가 현장 보고서 HTML',html_report(doc,data['sources']),'matched-policy-case.html','text/html',key='mc_html')
        st.download_button('추가 현장 근거·계산 CSV',csv_report(doc),'matched-policy-case.csv','text/csv',key='mc_csv')
        st.download_button('추가 현장 입력·결과 JSON',dumps(doc),'matched-policy-case.json','application/json',key='mc_json')

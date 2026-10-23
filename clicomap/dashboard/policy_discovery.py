"""Show useful evidence requirements for policies outside numerical support."""
import streamlit as st

from clicomap.data_access.policy_research import load_research
from clicomap.planning.policy_discovery import discover, research_plan
from clicomap.planning.documents import dumps, fingerprint


def render(text):
    try:
        data=load_research()
    except (OSError,ValueError,KeyError) as exc:
        st.warning('정책 근거 목록을 확인하지 못했습니다: '+str(exc));return
    catalog=data['catalog']
    st.subheader('정책별 자료·모델 찾기')
    st.caption(f"공식 계획·기술자료를 검토한 {len(catalog['entries'])}개 경로입니다. 검색 결과는 정책 후보이며 효과가 검증된 계산 결과는 아닙니다.")
    from clicomap.dashboard.domestic_cases import render as render_domestic_cases
    render_domestic_cases()
    from clicomap.dashboard.matched_cases import render as render_matched_cases
    render_matched_cases()
    from clicomap.dashboard.energy_profiles import render as render_energy_profiles
    render_energy_profiles()
    hits=discover(text,catalog)
    if hits:
        st.write('질문에서 찾은 후보: '+' · '.join(r['name'] for r in hits))
    sectors=['전체']+list(dict.fromkeys(r['sector'] for r in catalog['entries']))
    sector=st.selectbox('정책 분야',sectors,key='discovery_sector')
    options=[r for r in catalog['entries'] if sector=='전체' or r['sector']==sector]
    labels={r['id']:r['name'] for r in options}
    all_paths=st.checkbox('이 분야의 모든 경로 검토',key='discovery_all_'+sector)
    chosen=st.multiselect('검토할 정책 경로',list(labels),default=[r['id'] for r in hits if r['id'] in labels],
                          format_func=labels.get,key='discovery_pathways_'+fingerprint([sector,text]))
    if all_paths:
        chosen=list(labels)
    selected=[r for r in options if r['id'] in chosen]
    for row in selected:
        with st.expander(row['name'],expanded=len(selected)<=2):
            st.write(f"대상: {', '.join(row['pollutants'])} · 기간: {row['horizon']} · 평가종점: "+
                     {'emissions':'배출 질량','exposure':'노출·공간 농도','enabling':'관측·이행 지원'}[row['endpoint']])
            st.write('필요한 지역 자료: '+'; '.join(row['required_local_data']))
            st.write('모델 연결: '+row['model_extension'])
            st.warning(row['caveat'])
            from clicomap.planning.policy_workspace import PATH_MODELS
            st.caption('현재 상태: '+('세부 가지의 조건부 물리식 검토 지원; 아래 작업공간 이용' if row['id'] in PATH_MODELS else
                '기존 조건부 시나리오 경로 있음; 이 사업의 실측 효과는 미확정' if row['implementation_status']=='conditional_existing_path' else '연구 경로 정리; 전용 정량 계산기는 미구현'))
            for ref in row['source_refs']:
                label=('국내 종합계획 PDF '+','.join(map(str,ref['pdf_pages']))+'쪽' if ref.get('pdf_pages') else '공식 기술·분류 근거')
                st.markdown('['+label+']('+ref['url']+')')
    if selected and text.strip():
        plan=research_plan(text,selected,catalog)
        plan['source_versions']=data['versions']
        st.download_button('정책 자료·모델 검토표 JSON',dumps(plan),'policy-research-plan.json','application/json',key='policy_research_download')
        from clicomap.planning.policy_workspace import assessment, readiness
        from clicomap.reporting.policy_workspace import html_report, csv_report
        review=assessment(plan,readiness(selected),region='미정 (자료 수집 검토)',period='미정',pollutant='미정',
            boundary='선택한 정책 경로의 자료 요건 검토; 현장 대상 미확정',issues=['지역·사업·기간·비용 자료 미확보; 정량 효과 미산출'])
        st.download_button('정책 자료·모델 검토표 HTML',html_report(review),'policy-research-review.html','text/html',key='policy_research_html')
        st.download_button('정책 자료·모델 검토표 CSV',csv_report(review),'policy-research-review.csv','text/csv',key='policy_research_csv')
        from clicomap.dashboard.policy_workspace import render as render_workspace
        render_workspace(plan)
    st.caption('사업 설치·운영·정비 비용과 투자 수익, 사회적 비용·건강편익은 별도입니다. 지역 활동량·검증된 농도 반응이 없으면 수치 결과를 만들지 않습니다.')

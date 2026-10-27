"""Show evidence-backed points and partial ranges before the legacy detail."""
import streamlit as st

from clicomap.planning.documents import dumps
from clicomap.planning.joint_stationary import assess,matrix_rows
from clicomap.reporting.joint_stationary import html_report,csv_report,rows


def controls():
    extra={}
    with st.expander('다른 물질의 방지효율·성분 경계'):
        st.caption('효율을 몰라도0~100%의 물리적 범위로 계산합니다. 특정 효율이나 평균을 가정하려면 해당 물질에 직접 입력하세요.')
        for species in ('SOx','VOC','NH3','CO','PM10','TSP'):
            if st.checkbox(species+' 방지효율 가정을 지정합니다',key='cb_joint_'+species+'_enabled'):
                extra[species]=st.number_input(species+' 방지효율 가정 (%)',min_value=0.,max_value=100.,value=0.,step=1.,key='cb_joint_'+species)/100
        particles=st.checkbox('같은 배출 경계에서 BC⊆PM2.5≤PM10≤TSP의 성분 상한을 사용합니다 (경계 가정)',value=True,key='cb_joint_particles')
        st.caption('성분 분율이나 물질별 점값을 만들어 넣지 않습니다. 이 경계를 끄면 해당 상한도 사용하지 않습니다.')
    return extra,particles


def render(data,site,power,actuals,native,extra,particles):
    from clicomap.data_access.joint_stationary import load_joint_stationary
    try:
        source=load_joint_stationary()
        request=dict(native['inputs'],joint_control_efficiencies=extra,fine_particle_boundary_confirmed=particles)
        joint=assess(data,site,power,actuals,source,request)
    except (OSError,ValueError,KeyError) as error:
        st.info('공동 물질별 계수를 확인해 주세요: '+str(error));return
    st.subheader('9종 물질의 현장·전력 통합 평가')
    st.caption('단위 kg/사례기간 · 양수는 감축, 음수는 증가. 점값과 입력 경계의 하한~상한을 함께 표시합니다. 통계적 신뢰구간이 아닙니다.')
    st.dataframe(matrix_rows(joint),hide_index=True,width='stretch')
    coverage=joint['coverage']
    st.caption(f"{coverage['total']}개 물질·발전원 조합 중 점값 {coverage['point_estimates']}개, 유한한 범위 {coverage['finite_bounds']}개. 국내 편람8종 계수와 동일 발전원 연구표를 사용합니다.")
    increases=[r for r in joint['species_ledger'] if r['direction']=='increase_within_bounds']
    if increases:
        names=' · '.join(dict.fromkeys(r['scenario_label']+' / '+r['pollutant'] for r in increases))
        st.warning('입력 범위 전체에서 배출 증가: '+names)
    with st.expander('물질별 방향과 근거·추가로 확인할 자료'):
        detail=rows(joint)
        st.dataframe([{k:r[k] for k in ('발전원','물질','판정','현장계수근거','상류계수근거','미확보')} for r in detail],hide_index=True,width='stretch')
        st.caption('0.000 표기는 무배출이 아니므로 반올림 범위만 사용합니다. 효율 미입력의0~100%는 균등분포·평균50%를 뜻하지 않습니다. 활동량·계수 전용의 전체 오차는 아직 정량화하지 않았습니다.')
        st.caption('고정 계수 아래 물질수지와 부분식별 계산입니다. 농도·대기화학·건강효과는 별도로 검증해야 합니다.')
        for factor in source['sources'].values():
            st.markdown('['+factor['id']+']('+factor['url']+')')
    st.download_button('공동 물질별 평가 보고서',html_report(joint),'joint-stationary-review.html','text/html',key='cb_joint_bounds_html')
    st.download_button('공동 물질별 결과 CSV',csv_report(joint),'joint-stationary-review.csv','text/csv',key='cb_joint_bounds_csv')
    st.download_button('공동 물질별 계산 기록 JSON',dumps(joint),'joint-stationary-review.json','application/json',key='cb_joint_bounds_json')

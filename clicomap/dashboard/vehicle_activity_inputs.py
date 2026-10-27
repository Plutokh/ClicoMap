"""Explicit 2025 measurement-proxy selection and non-spliced year references."""
import streamlit as st
from clicomap.data_access.vehicle_activity import load_activity,revisions
from clicomap.data_access.road_activity import province_proxy
from clicomap.planning.vehicle_activity import selected_row,basis


@st.cache_data(max_entries=32,show_spinner=False)
def _load(revision,region):return load_activity(region)


def render(region,profile,use,legacy_activity):
    revision=None
    try:
        revision=revisions();material=_load(revision,region)
        row=selected_row(material,region=region,vehicle_type=profile[0],fuel=profile[1],use=use)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        st.warning('2025년 주행거리 대용값을 적용하지 못했습니다: '+str(exc))
        return None,None,dict(status='unavailable',revision=revision),False
    st.warning('2025년부터 산출방식이 달라졌습니다. 2023·2024년 가중 추정치와2025년 측정치 요약을 이어 붙여 증가율·추세를 만들지 않습니다. 2025년 연간 총 주행거리는 제공되지 않습니다.')
    st.caption('시도×용도×차종×연료의 공개 요약입니다. 표본수·차령별 구성·차종 규모와 연료의 결합은 미확보이며, 대상 구의 도로 주행량이 아닙니다.')
    comparisons=[]
    for year in (2023,2024):
        old=province_proxy(legacy_activity,region,year,*profile,use)
        comparisons.append(dict(통계연도=year,주행거리_km_대_일=None if old is None else old['daily_km'],산출방식='가중 추정치',지역범위=material['province']))
    comparisons.append(dict(통계연도=2025,주행거리_km_대_일=row['value'],산출방식='공개 측정치 요약 · 방법 단절',지역범위=material['province']))
    st.dataframe(comparisons,hide_index=True,width='stretch')
    with st.expander('별도 규모별 측정치 · 연료별 표와 결합하지 않음'):
        rows=[r for r in material['rows'] if r['dimension']=='type_size' and r['vehicle_type']==row['vehicle_type'] and r['use']==use]
        st.dataframe([dict(유형=r['category'],규모=r['size'],공개측정치_km_대_일=r['value'],집계행중복=r['aggregate_row'],원문_SEQ=r['source_row']) for r in rows],hide_index=True,width='stretch')
        st.caption('규모별 표의 연료 구분은 미확보입니다. 연료별 평균과 곱하거나 결합하지 않으며, 계 행은 상세 행과 중복됩니다.')
    scope=(region,*profile,use)
    if st.session_state.get('vc_activity_2025_scope')!=scope:
        st.session_state['vc_activity_2025_scope']=scope;st.session_state['vc_activity_2025_confirmed']=False
    acknowledgement=st.checkbox('2025년 측정치 요약을 시도·차종·연료·평가기간 대용값으로 전용하고, 방법 단절·표본수·연식별 현장 VKT 미확보를 확인했습니다.',key='vc_activity_2025_confirmed')
    proxy=None if row['value'] is None or row['value']<=0 else dict(daily_km=row['value'],basis=basis(row),status='measurement_summary_proxy',
        source_file=row['source_file'],source_row=row['source_row'],year=2025,region=material['province'])
    return material,proxy,material['source_version'],acknowledgement

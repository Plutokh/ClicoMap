"""Optional whole-route evidence within the existing question history journey."""
import streamlit as st
from clicomap.data_access.bus_operations import revisions, load_routes, load_operations
from clicomap.reporting import bus_operations as report


@st.cache_data(max_entries=4, show_spinner=False)
def _routes(revision, region):
    return load_routes(region)


@st.cache_data(max_entries=8, show_spinner=False)
def material(revision, region, route):
    return load_operations(region, route)


def _clear_confirmation():
    st.session_state['qh_bus_scope_confirmed'] = False


def selector(region):
    revision = revisions()
    if st.session_state.get('qh_bus_region') != region:
        # Explicit values also reset a previously rendered browser widget.
        st.session_state['qh_bus_route']=None
        st.session_state['qh_bus_scope_confirmed']=False
        st.session_state['qh_bus_region']=region
    if not region or not region.startswith('11'):
        st.session_state.pop('qh_bus_route',None)
        st.session_state.pop('qh_bus_scope_confirmed',None)
        return None, revision
    with st.expander('서울 버스 노선 운행건수 비교 (선택)', expanded=False):
        st.caption('서울 노선명 전체 구간의 행정 정산 자료입니다. 시군구 내부 통행·차량별 주행거리와 다릅니다. 2022-11-03~2025-02-28 확보.')
        try:
            routes = _routes(revision, region)
        except (OSError,ValueError,KeyError,TypeError) as exc:
            st.info('버스 원문을 검증하지 못해 선택하지 못했습니다: '+str(exc))
            return None, revision
        route = st.selectbox('정산 운행건수를 비교할 서울 버스 노선명',[r['route'] for r in routes],index=None,
                             key='qh_bus_route',on_change=_clear_confirmation)
        confirmed = st.checkbox('노선 전체 구간이며 선택 시군구 내부·연료별 주행량이 아님을 확인했습니다.',
                                key='qh_bus_scope_confirmed')
        st.caption('거리 헤더 m의 단위는 미검증입니다. 소수 운행건수도 보존하며 거리·비용·배출 계산에 자동 전용하지 않습니다.')
        if route and not confirmed:
            st.info('범위를 확인하면 아래 과거 관측 조회에 선택 노선 비교를 포함합니다.')
    return route if confirmed else None, revision


def render(doc):
    context = doc.get('bus_operations_context')
    if not context:
        return
    with st.expander('선택 버스 노선의 과거 정산 운행건수',expanded=False):
        st.write(report.summary(context))
        st.markdown(report.chart_svg(context),unsafe_allow_html=True)
        st.dataframe(report.window_rows(context),hide_index=True,width='stretch')
        case = context.get('case_comparison')
        if case:
            st.caption('공고 직후−직전3일 완비 평균 차이 '+report.value(case['after_minus_before_full_trip_mean'])+
                       ' · 공고일−전주 같은 요일 '+report.value(case['event_minus_prior_week_full_trip_mean'])+' · 정책효과 아님')
        with st.expander('확보한 연료 차량대수·정산지침과 남은 결합 조건'):
            fuel=context['supporting_evidence']['fleet_fuel']
            st.write('2024-10-04 회사별 연료 보유대수 보고: CNG '+str(fuel['totals']['cng'])+
                     ', 수소 '+str(fuel['totals']['hydrogen'])+', 전기 '+str(fuel['totals']['electric'])+'대. 노선별 연료 주행량은 미확보입니다.')
            st.caption('공란을0으로 바꾸지 않았습니다. 2024 정산지침은 표준단가이며 실제 지출이 아닙니다. 실제 연료비·전체 O&M·차량별 투입 기록이 더 필요합니다.')
        st.dataframe(report.daily_rows(context),hide_index=True,width='stretch')
        for note in context['limitations']:
            st.caption(note)

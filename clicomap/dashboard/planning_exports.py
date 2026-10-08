"""Explicit, session-scoped exports from the displayed calculation snapshot."""
import streamlit as st

from clicomap.data_access.paths import DataPaths
from clicomap.planning.documents import fingerprint
from clicomap.reporting.daily_download import daily_download
from clicomap.reporting.detailed_report import detailed_report_html
from . import planning_data as data


def render(calculation, inputs, names, *, stale=False, editing=False):
    blocked = stale or editing
    st.download_button('상세 보고서 내려받기', detailed_report_html(calculation, names, stale=stale),
                       'clicomap-detailed.html', 'text/html', disabled=blocked,
                       key='pw_detailed_report', width='stretch')
    project = calculation['input'].get('project_kind') in ('long_term', 'short_term')
    if 'emission_analysis' in calculation:
        st.session_state.pop('planning_daily_export', None)
        st.caption('이 계산은 선택 시군구의 다물질 원장입니다. 결과 화면의 다물질 CSV와 공동 모형 전달 자료를 사용하세요.')
        return
    if not project:
        st.session_state.pop('planning_daily_export', None)
        return
    identity = fingerprint(calculation)
    prepared = st.session_state.get('planning_daily_export')
    if blocked or (prepared and prepared['identity'] != identity):
        st.session_state.pop('planning_daily_export', None)
        prepared = None
    st.caption('전체 지역 일별 자료는 현재 계산과 같은 자료 버전으로 생성합니다. CSV와 계산 조건을 ZIP으로 묶어 내려받습니다.')
    if st.button('전체 지역 일별 CSV 준비', key='pw_prepare_daily', disabled=blocked):
        st.session_state.pop('planning_daily_export', None)
        prepared = None
        try:
            if inputs.cache_key != data.input_revision():
                raise ValueError('자료가 변경되었습니다. 새로고침한 뒤 다시 계산해 주세요.')
            with st.spinner('전체 지역의 일별 자료를 생성하고 요약과 대조합니다…'):
                progress = st.empty()
                try:
                    prepared = daily_download(calculation, inputs, names, DataPaths.from_environment(),
                        progress=lambda year, end: progress.caption(f'{year}년 내보내는 중 · 종료 {end}년'))
                finally:
                    progress.empty()
            if inputs.cache_key != data.input_revision():
                raise ValueError('내보내는 중 자료가 변경되었습니다. 다시 계산해 주세요.')
            prepared['identity'] = identity
            st.session_state['planning_daily_export'] = prepared
        except (ValueError, OSError) as exc:
            prepared = None
            st.error(f'전체 지역 CSV를 생성하지 못했습니다: {exc}')
    if prepared:
        st.download_button('전체 지역 일별 CSV 내려받기 (ZIP)', prepared['data'],
                           'clicomap-daily.zip', 'application/zip', key='pw_daily_csv',
                           disabled=blocked, width='stretch')
        st.caption(f'{prepared["row_count"]:,}행 · 빈칸은 자료 부족 또는 미산출이며 0이 아닙니다.')

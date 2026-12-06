"""Workspace navigation and links to the current record evidence."""
from html import escape

import streamlit as st


CONCENTRATION_MAP_VIEW = '정책 농도 지도'
DETAILS = (
    ('evidence', '조건·출처'),
    ('health', '대기·건강'),
    ('outlook', '농도 전망'),
    ('concentration', CONCENTRATION_MAP_VIEW),
    ('validation', '모형 검증'),
)
TARGET = dict(evidence='조건·근거', health='대기·건강', outlook='내일 농도',
              concentration=CONCENTRATION_MAP_VIEW, validation='모형 검증')


def open_view(view, *, from_sector=False):
    st.session_state.pop('cw_record_audit_proof',None)
    st.session_state['cw_next_view'] = view
    st.session_state['cw_assurance_focus'] = from_sector and view == '모형 검증'


def navigation(view, has_result, render_resources):
    with st.container(key='cw_mode_nav', horizontal=True, vertical_alignment='center'):
        st.button('대화', key='cw_nav_chat', type='primary' if view == '대화' else 'tertiary', on_click=open_view, args=('대화',))
        if has_result or view == '결과':
            st.button('결과', key='cw_nav_analysis',
                      type='primary' if view == '결과' else 'tertiary', on_click=open_view, args=('결과',))
        if view not in ('대화', '결과'):
            title = {TARGET[key]: label for key, label in DETAILS}.get(view, view)
            st.html(f'<span class="cw-location">{escape(title)}</span>')
        with st.popover('자료 둘러보기'):
            st.button('모형 구현', key='cw_nav_model', on_click=open_view, args=('모형 구현',), width='stretch')
            for key, label in DETAILS[1:]:
                st.button(label, key='cw_browse_'+key, on_click=open_view, args=(TARGET[key],), width='stretch')
            render_resources()


def result_region(state):
    result = state.get('result') or {}
    doc = result.get('document', {})
    fields = state.get('fields', {})
    region = fields.get('region') or (doc.get('request') or {}).get('region') or doc.get('region') or (state.get('forecast_context') or {}).get('region')
    if isinstance(region,dict):
        region = region.get('code') or region.get('key')
    return region if isinstance(region,str) else None


def render_validation_link():
    with st.container(key='cw_sectors'):
        st.button('이 결과의 검증 기록', key='cw_sector_open_validation', on_click=open_view,
                  args=('모형 검증',), kwargs={'from_sector': True}, width='stretch')

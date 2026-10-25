"""Explicit link/period/weight choices shared by history and cohort screens."""
from datetime import date, timedelta
import json
import streamlit as st
from clicomap.data_access.traffic_speed import load_links, load_speed, revisions


@st.cache_data(max_entries=32, show_spinner=False)
def _links(revision, region):
    return load_links(region)


@st.cache_data(max_entries=16, show_spinner=False)
def _material(revision, region, link_id):
    return load_speed(region, link_id)


def _clear_link_inputs(prefix):
    for key in list(st.session_state):
        if key.startswith(prefix) and key not in (prefix+'region',prefix+'link'):
            del st.session_state[key]


def _clear_weight_confirmations():
    for key in ('vc_source_weights','vc_source_uniform_confirmed','vc_source_transfer'):
        st.session_state.pop(key,None)


def _choose(region, prefix, label):
    revision = revisions()
    try: links = _links(revision, region) if region else []
    except (OSError, ValueError, KeyError, TypeError) as exc:
        st.info('공개 속도 원본·목록을 검증하지 못했습니다: '+str(exc)); return None, revision
    if st.session_state.get(prefix+'region') != region:
        # Clear all dependent assumptions when changing region, including form values.
        for key in list(st.session_state):
            if key.startswith(prefix): del st.session_state[key]
        st.session_state[prefix+'region'] = region
    if not links:
        st.caption('이 지역의 동일 날짜 링크별 공개 속도는 아직 연결하지 못했습니다. 다른 지역 속도로 대신 채우지 않습니다.')
        return None, revision
    by_id = {r['link_id']: r for r in links}
    if st.session_state.get(prefix+'link') not in by_id: st.session_state[prefix+'link'] = None
    chosen = st.selectbox(label, list(by_id), index=None, key=prefix+'link',on_change=_clear_link_inputs,args=(prefix,),
        format_func=lambda k: by_id[k]['road']+' · '+by_id[k]['start_node_name']+'→'+by_id[k]['end_node_name']+' · '+by_id[k]['direction']+' · '+k)
    st.caption('확보 기간:2024년1월·2025년1월. 선택은 단일 링크 근거에만 적용됩니다. 교통량 검지기와 자동 결합하지 않습니다.')
    return chosen, revision


def history_selector(region):
    with st.expander('동일 기간의 단일 도로 속도도 확인하기 (선택)'):
        link, _ = _choose(region, 'qh_speed_', '과거 속도를 대조할 링크')
        st.caption('선택하지 않으면 기존 대기·교통량 비교만 제공합니다. 공식 일평균 대신24개 공개 시간대 속도의 산술평균을 별도로 계산합니다.')
    return link


def cohort_selector(region):
    with st.expander('계산에 쓸 실제 시간대 속도와 전용 가정', expanded=True):
        link, revision = _choose(region, 'vc_source_', '기준 속도의 공개 링크')
        a, b = st.columns(2)
        first = a.date_input('속도 원문 시작일', value=None, min_value=date(2000,1,1), max_value=date(2100,12,31), key='vc_source_start',on_change=_clear_weight_confirmations)
        days = b.number_input('속도 원문 일수 (1~4일)', 1, 4, value=2, step=1, key='vc_source_days',on_change=_clear_weight_confirmations)
        basis = st.selectbox('시간 열별 VKT 가중치 방식', ['user_supplied','uniform_assumption'], index=None,
            format_func=lambda k: {'user_supplied':'별도 확보한 VKT 비중 직접 입력','uniform_assumption':'시간 열마다 동일 VKT라는 가정'}[k], key='vc_source_weight_basis')
        raw_weights = ''
        uniform_confirmed = False
        if basis == 'user_supplied':
            raw_weights = st.text_area('날짜순·원문24개 시간 열 순서의 VKT 비중 JSON 배열 (합계1)', key='vc_source_weights', max_chars=10000)
        if basis == 'uniform_assumption':
            uniform_confirmed = st.checkbox('실제 시간대별 차량군 주행량을 확보하지 못해 모든 시간 열의 VKT 비중이 같다고 가정합니다.', key='vc_source_uniform_confirmed')
        note = st.text_area('이 링크 속도·VKT 비중을 해당 차량군에 적용하는 근거·가정', key='vc_source_note', max_chars=3000)
        transfer = st.checkbox('원문 기간과 평가 기간·일수가 다를 경우, 위 근거에 따라 속도 패턴을 전용한다는 가정을 확인했습니다.', key='vc_source_transfer')
        st.caption('원문 시간대 속도는 차량군별 관측 분포가 아닙니다. 결측·0·5km/h 미만은 양의 VKT 비중에 사용할 수 없습니다. 총 주행거리·정책 후 속도는 별도 조건입니다.')
        if link and first:
            try:
                material = _material(revision, region, link)
                rows = [r for r in material['rows'] if first.isoformat() <= r['date'] < (first+timedelta(days=days)).isoformat()]
                st.dataframe([dict(날짜=r['date'],원문행=r['source_row'],유효시간=r['valid_hours'],배출계수지원시간=r['ef_supported_hours'],
                    시간대산술평균_kmh=r['complete_arithmetic_mean_kmh']) for r in rows], hide_index=True, width='stretch')
            except (OSError, ValueError, KeyError, TypeError) as exc: st.info('속도 원문 미확보: '+str(exc))
    return dict(link_id=link, source_start=None if first is None else first.isoformat(), source_days=days,
        weight_basis=basis, raw_weights=raw_weights, weights_confirmed=uniform_confirmed,
        transfer_confirmed=transfer, transfer_note=note), revision


def selected_material(selection, region, revision):
    if not selection['link_id'] or not selection['source_start']:
        raise ValueError('속도 원문 링크와 시작일을 먼저 선택하세요.')
    inputs = {k:v for k,v in selection.items() if k != 'raw_weights'}
    try: inputs['weights'] = json.loads(selection['raw_weights']) if selection['weight_basis'] == 'user_supplied' else None
    except (ValueError, TypeError): raise ValueError('VKT 비중은 JSON 숫자 배열로 입력하세요.') from None
    return _material(revision, region, selection['link_id']), inputs

"""Compare saved inputs and outputs without recalculating them."""
from collections import Counter
import sqlite3

import streamlit as st

from clicomap.reporting import forecast_record_audit as audit


def _value(row):
    value = row.get('value')
    if value is None:
        return '값 없음'
    return f'{value:,}' if type(value) in (int, float) else str(value)


def _evidence(row):
    return ' · '.join(part for part in (row.get('basis'), row.get('source')) if part)


def compare_rows(base, alternative, section, *, align_labels=False):
    """Only pair unique, identically defined rows from the same analysis kind."""
    def key(row):
        return row['label'], row['unit'], row.get('basis') if section == 'metrics' and not align_labels else None

    def record(left, right):
        label, unit, _ = key(left or right)
        if left is None or right is None:
            status = '한쪽 기록에만 있음'
        elif left.get('value') != right.get('value'):
            status = '값 변경'
        elif _evidence(left) != _evidence(right):
            status = '근거 변경'
        else:
            status = '동일'
        return {'항목': label, '단위': unit, '기준': _value(left) if left else '—',
                '대안': _value(right) if right else '—', '변경': status,
                '기준 근거': _evidence(left) if left else '', '대안 근거': _evidence(right) if right else ''}

    left_rows, right_rows = base.get(section, ()), alternative.get(section, ())
    left_counts, right_counts = Counter(map(key, left_rows)), Counter(map(key, right_rows))
    matches = {key(row): row for row in right_rows if base['kind'] == alternative['kind']
               and left_counts[key(row)] == right_counts[key(row)] == 1}
    rows = [record(row, matches.get(key(row))) for row in left_rows]
    rows.extend(record(None, row) for row in right_rows if key(row) not in matches)
    return rows


def _selection(store, owner, side, label, preferred=None):
    saved_query_key = 'cw_compare_saved_query_'+side
    with st.popover(label + ' 기록 검색'):
        query = st.text_input('저장 날짜·지역·질문으로 찾기', key='cw_compare_query_' + side,
                              value=st.session_state.get(saved_query_key,''),
                              placeholder='예: 2026-11 또는 인천 남동구').strip()
    st.session_state[saved_query_key] = query
    choices = {row['id']: row for row in store.analyses(owner, query)}

    def caption(key):
        row = choices[key]
        scope = row.get('scope') or row['title']
        saved = row['saved'][:19].replace('T', ' ')
        return f"{saved} · {scope} · 계산 {row['revision']}"

    ids=list(choices)
    return st.selectbox(label, ids, format_func=caption, index=ids.index(preferred) if preferred in choices else None, key='cw_compare_' + side,
                        placeholder='저장한 분석을 골라주세요.' if choices else '일치하는 분석이 없습니다.')


def _show_proof(base,alternative,request):
    from .analysis_sectors import open_view

    open_view('모형 구현')
    st.session_state['cw_record_audit_proof']=(base,alternative,request)
    st.session_state['cw_record_audit_pair']=(base,alternative)


def _forecast_result_rows(base, alternative, report):
    rows=compare_rows(base,alternative,'metrics',align_labels=True)
    for row in rows:
        if row['변경']=='한쪽 기록에만 있음':
            continue
        if not report['comparable']:
            row['변경']='공통 범위·자료 확인 필요'
        elif report['changes'] or row['기준 근거']!=row['대안 근거']:
            row['변경']='계산 조건 다름 · 각각의 저장값'
    return rows


def _forecast_render(base,alternative,report,base_id,alternative_id,request):
    st.markdown('**'+audit.summary(report)+'**')
    st.button('비교 판정 계산 기록',on_click=_show_proof,args=(base_id,alternative_id,request),key='cw_compare_proof')
    evidence,conditions,results,files=st.tabs(['자료 일치','계산 조건','저장 결과','파일 지문'],
        default='계산 조건' if report['has_thresholds'] and not report['strict'] else '자료 일치')
    with evidence:
        st.dataframe(audit.evidence_rows(report),hide_index=True,width='stretch',height='auto',row_height=26)
        st.caption(audit.NOTE)
    with conditions:
        st.dataframe(audit.setting_rows(report),hide_index=True,width='stretch',height=180,row_height=26)
    with results:
        if report['strict']:
            st.caption('발표 시각과 실제 입력 버전을 모두 확인할 수 없어 점수 비교를 보류했습니다.')
        else:
            rows=_forecast_result_rows(base,alternative,report)
            if rows:
                st.dataframe(rows,hide_index=True,width='stretch',height=180,row_height=26)
            else:
                st.caption('표시할 저장 결과가 없습니다.')
    with files:
        first,second=(record['files'] for record in report['records'])
        st.dataframe([{'파일':name,'기준 SHA-256':first.get(name,'미확인'),'대안 SHA-256':second.get(name,'미확인')}
                      for name in sorted(set(first)|set(second))],hide_index=True,width='stretch',height=180,row_height=26)


def render_proof(store,owner,selection):
    from .analysis_sectors import open_view
    from .model_implementation import _architecture,_record_summary

    base_id,alternative_id,request=selection
    st.subheader('모형 구현')
    st.button('저장된 분석 비교로 돌아가기',on_click=open_view,args=('기록 비교',),key='cw_audit_return')
    try:
        base,alt=(store.load_saved_result(owner,key) for key in (base_id,alternative_id))
        report=audit.compare(base,alt,request)
    except (OSError,sqlite3.Error,ValueError,KeyError,TypeError):
        st.warning('보관 분석의 비교 근거를 확인할 수 없습니다.')
        return
    st.caption('현재 계산 기록 · 저장 예보 분석의 자료 일치 판정')
    columns = audit.columns(report)
    _architecture('saved_comparison', columns=columns)
    _record_summary(columns)
    st.caption(audit.NOTE)


def render(store, owner, open_record, *, request=None, preferred=None):
    st.subheader('저장된 분석 비교')
    request=request or {}
    if request.get('kind') == 'general':
        request = {}
    if request:
        description=[request.get('region',{}).get('name'),str(request['year'])+'년 평가' if 'year' in request else None]
        description.append('당시 발표·입력 버전 일치만 비교' if request.get('strict') else '선택한 저장 예보 분석의 조건 확인')
        st.caption(' · '.join(part for part in description if part))
    left, right = st.columns(2, gap='medium')
    previous=st.session_state.get('cw_record_audit_pair',(None,None))
    try:
        with left:
            base_id = _selection(store, owner, 'base', '기준',previous[0] or preferred)
        with right:
            alternative_id = _selection(store, owner, 'alternative', '대안',previous[1])
        st.session_state['cw_record_audit_pair']=(base_id,alternative_id)
        if not base_id or not alternative_id or base_id == alternative_id:
            st.caption('기준과 대안에 서로 다른 분석을 선택하면 입력·근거와 결과를 나란히 볼 수 있습니다.')
            return
        base,alternative=(store.load_saved_result(owner,key) for key in (base_id,alternative_id))
        is_forecast=all(record['kind'] in audit.SUPPORTED for record in (base,alternative))
        if request and not is_forecast:
            st.caption('이 요청에는 저장된 농도 전망 또는 예보 검증 기록 두 건을 골라주세요.')
            return
        if is_forecast:
            report=audit.compare(base,alternative,request)
        else:
            base,alternative=(store.load(owner,key,analysis=True)['state']['result'] for key in (base_id,alternative_id))
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        st.warning('선택한 분석의 기록을 확인할 수 없습니다. 다른 기록을 선택해 주세요.')
        return
    with left:
        st.button('기준 분석 상세', on_click=open_record, args=(base_id, True), key='cw_compare_open_base')
    with right:
        st.button('대안 분석 상세', on_click=open_record, args=(alternative_id, True), key='cw_compare_open_alternative')
    if is_forecast:
        _forecast_render(base,alternative,report,base_id,alternative_id,request)
        return
    pair = (base_id, alternative_id)
    previous_pair, previous_tab = st.session_state.get('cw_comparison_tab',(None,'입력·근거'))
    tab_key = f'cw_compare_sections_{base_id}_{alternative_id}'
    conditions, results = st.tabs(['입력·근거', '결과'],key=tab_key,
        default=previous_tab if previous_pair==pair else '입력·근거',
        on_change=lambda: st.session_state.update(cw_comparison_tab=(pair,st.session_state[tab_key])))
    for tab, section in ((conditions, 'inputs'), (results, 'metrics')):
        with tab:
            rows = compare_rows(base, alternative, section)
            if rows:
                rows.sort(key=lambda row: row['변경']=='동일')
                st.dataframe(rows, hide_index=True, width='stretch', height=194)
            else:
                st.caption('이 기록에는 비교 표에 표시할 항목이 없습니다. 각 분석 상세에서 원래 자료를 볼 수 있습니다.')

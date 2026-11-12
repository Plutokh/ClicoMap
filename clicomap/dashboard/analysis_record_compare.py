"""Compare saved inputs and outputs without recalculating them."""
from collections import Counter
import sqlite3

import streamlit as st


def _value(row):
    value = row.get('value')
    if value is None:
        return '값 없음'
    return f'{value:,}' if type(value) in (int, float) else str(value)


def _evidence(row):
    return ' · '.join(part for part in (row.get('basis'), row.get('source')) if part)


def compare_rows(base, alternative, section):
    """Only pair unique, identically defined rows from the same analysis kind."""
    def key(row):
        return row['label'], row['unit'], row.get('basis') if section == 'metrics' else None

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


def _selection(store, owner, side, label):
    with st.popover(label + ' 기록 검색'):
        query = st.text_input('저장 날짜·지역·질문으로 찾기', key='cw_compare_query_' + side,
                              placeholder='예: 2026-11 또는 인천 남동구').strip()
    choices = {row['id']: row for row in store.analyses(owner, query)}

    def caption(key):
        row = choices[key]
        scope = row.get('scope') or row['title']
        saved = row['saved'][:19].replace('T', ' ')
        return f"{saved} · {scope} · 계산 {row['revision']}"

    return st.selectbox(label, list(choices), format_func=caption, index=None, key='cw_compare_' + side,
                        placeholder='저장한 분석을 골라주세요.' if choices else '일치하는 분석이 없습니다.')


def render(store, owner, open_record):
    st.subheader('저장된 분석 비교')
    left, right = st.columns(2, gap='medium')
    try:
        with left:
            base_id = _selection(store, owner, 'base', '기준')
        with right:
            alternative_id = _selection(store, owner, 'alternative', '대안')
        if not base_id or not alternative_id or base_id == alternative_id:
            st.caption('기준과 대안에 서로 다른 분석을 선택하면 입력·근거와 결과를 나란히 볼 수 있습니다.')
            return
        base, alternative = (store.load(owner, key, analysis=True)['state']['result']
                             for key in (base_id, alternative_id))
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        st.warning('선택한 분석의 기록을 확인할 수 없습니다. 다른 기록을 선택해 주세요.')
        return
    with left:
        st.button('기준 분석 상세', on_click=open_record, args=(base_id, True), key='cw_compare_open_base')
    with right:
        st.button('대안 분석 상세', on_click=open_record, args=(alternative_id, True), key='cw_compare_open_alternative')
    conditions, results = st.tabs(['입력·근거', '결과'])
    for tab, section in ((conditions, 'inputs'), (results, 'metrics')):
        with tab:
            rows = compare_rows(base, alternative, section)
            if rows:
                st.dataframe(rows, hide_index=True, width='stretch', height=194)
            else:
                st.caption('이 기록에는 비교 표에 표시할 항목이 없습니다. 각 분석 상세에서 원래 자료를 볼 수 있습니다.')

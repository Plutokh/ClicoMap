"""Show modeled directions, municipal spending and counts in the current analysis."""

import streamlit as st

from clicomap.planning.boundary_traffic import day_label
from clicomap.reporting.boundary_traffic import COST, DETAIL, DIRECTION, OBSERVATION, SUMMARY, DEDUP_TEXT, n


def _table(rows):
    rows=[{key:n(value) if value is None or type(value) in (int,float) else value for key,value in row.items()} for row in rows]
    if rows:
        st.dataframe(rows,hide_index=True,width='stretch',height='auto')


def render(result):
    fields=result['adapter_request']['fields']
    work=result['document']['work']
    tables=result['tables']
    snapshot=result['document']['source_snapshot']
    observed=snapshot['observed']
    intent=fields.get('intent')
    focus=work['focus']
    preferred=OBSERVATION if intent in ('observation','dedup') else COST if intent=='cost' else DIRECTION if focus=='pause' or intent=='directions' else SUMMARY
    st.subheader(result['title'])
    st.markdown(result['summary'])
    if work['plans']:
        a,b=(fields[side]['short'] for side in ('a','b'))
    if preferred==OBSERVATION and observed:
        st.caption('공개 교통량 · '+observed['date']+' · 검지선별 통과 대수')
    elif work['plans'] and preferred!=OBSERVATION:
        st.caption(f"{a} · {b} · {fields['days']:.0f}일 · {fields['species']} 직접 배출 · 입력 시나리오")
    labels=[SUMMARY,DIRECTION,COST,OBSERVATION] if work['plans'] else [OBSERVATION]
    if preferred in labels:
        labels.remove(preferred)
        labels.insert(0,preferred)
    for tab,title in zip(st.tabs(labels),labels,strict=True):
        with tab:
            if title==OBSERVATION:
                if tables[OBSERVATION]:
                    # Preserve direction and missingness ahead of long location names.
                    rows=[{key:row[key] for key in ('검지기','주소 기준 구','방향','24시간 합계(대)','기록 시간 수','구간')} for row in tables[OBSERVATION]]
                    _table(rows)
                elif observed:
                    st.caption(observed['scope']+'.')
                else:
                    st.caption('관측 날짜와 검지기 번호를 알려주면 방향별 기록을 확인합니다.')
                with st.expander('원문과 중복 확인 방법'):
                    st.caption(DEDUP_TEXT)
                    for source in snapshot['sources']:
                        st.markdown(f"[{source['title']}]({source['url']})")
            elif title==DIRECTION:
                result_label=day_label(fields,focus)
                _table([row for row in tables[title] if row['시행안']==result_label])
                st.caption(f'{result_label} · 정방향 {a} → {b} · 역방향 {b} → {a}')
                with st.expander('다른 시행안의 방향별 통행'):
                    _table([row for row in tables[title] if row['시행안']!=result_label])
            elif title==COST:
                _table(tables[title])
                st.caption('공동비는 두 지역 부담액에 배분되며 전체 지출에는 한 번만 포함됩니다.')
            else:
                _table(tables[title])
                st.caption('순감축의 음수는 미시행보다 직접 배출이 늘어난 경우입니다.')
                with st.expander(DETAIL):
                    _table(tables[DETAIL])

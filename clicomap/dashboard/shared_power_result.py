"""Lead with the requested tariff, capacity, or meter-data comparison."""

import streamlit as st

from clicomap.planning.shared_power import SCOPES,SLOTS
from clicomap.reporting.shared_power import EVIDENCE,n,validate_result


def _table(rows,*,height='auto'):
    if rows:
        st.dataframe([{key:n(value) if value is None or type(value) in (int,float) else value for key,value in row.items()}
                      for row in rows],hide_index=True,width='stretch',height=height)


def render(result):
    validate_result(result)
    fields=result['adapter_request']['fields']
    document=result['document']
    tables=result['tables']
    st.subheader(result['title'])
    st.markdown(result['summary'])
    details=['입력 시나리오']
    if fields.get('region_name'):
        details.append(fields['region_name'])
    if 'days' in fields:
        details.append(f"{n(fields['days'])} 운영일")
    if 'scope' in fields:
        details.append(SCOPES[fields['scope']])
    st.caption(' · '.join(details))
    tabs=['요금별 최적 조합','시간대별 전력','계량 자료']
    if fields.get('intent')=='evidence':
        tabs.insert(0,tabs.pop(2))
    elif fields.get('intent')=='capacity' or not tables[tabs[0]]:
        tabs.insert(0,tabs.pop(1))
    for tab,title in zip(st.tabs(tabs),tabs,strict=True):
        with tab:
            if title=='계량 자료':
                rows=[{'시간대':name,'사용자 제시 자료':fields[slot+':source'],'확인 상태':'원문 미검증'}
                      for slot,name in SLOTS.items() if slot+':source' in fields]
                _table(rows)
                for line in EVIDENCE[:2]:
                    st.caption(line)
                with st.expander('공개자료와 적용 범위'):
                    st.caption(EVIDENCE[2])
                    for source in document['source_snapshot']['sources']:
                        st.markdown(f"[{source['title']}]({source['url']})")
                    for line in result['limitations']:
                        st.caption(line)
            elif title=='시간대별 전력':
                if tables[title]:
                    _table(tables[title])
                    st.caption('필요 인입은 기존 부하에 선택 장치의 최대 kW를 더한 값입니다.')
                    with st.expander('전체를 동시에 요청하면'):
                        _table(tables['동시 요청 용량'])
                else:
                    _table(tables['동시 요청 용량'])
            else:
                _table(tables[title])
                if tables[title]:
                    st.caption('선박·차량 수는 시간대별 접속 건수입니다.')
                    with st.expander('선택 조합의 사용량·비용·감축'):
                        _table(tables['선택 조합 원장'],height=180)
                else:
                    st.caption('비용과 단위당 감축을 확인하면 조합을 비교할 수 있습니다.')
    if document['work']['questions']:
        with st.expander('확인할 입력'):
            for question in document['work']['questions']:
                st.caption(question)

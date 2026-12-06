"""Lead with the requested operating, sequence, or evidence comparison."""

import streamlit as st

from clicomap.reporting.shared_stack import EVIDENCE,num,period,validate_result


def _table(rows):
    if rows:
        st.dataframe([{key:num(value) if value is None or type(value) in (int,float) else value for key,value in row.items()}
                      for row in rows],hide_index=True,width='stretch')


def render(result):
    validate_result(result)
    fields=result['adapter_request']['fields']
    document=result['document']
    st.subheader(result['title'])
    st.markdown(result['summary'])
    scope='기준 배출 상한으로 계산' if document['work']['cap_only'] else '입력한 기준 배출로 계산'
    st.caption(' · '.join((fields['region_name'],fields['species'],period(fields),scope)))
    choices=['운영별 감축 비교','두 순서의 공통 배출 계산','배출량 근거']
    front=2 if fields.get('review_evidence') else 1 if fields.get('compare_orders') else 0
    choices.insert(0,choices.pop(front))
    for tab,title in zip(st.tabs(choices),choices,strict=True):
        with tab:
            if title=='배출량 근거':
                if fields.get('baseline_source') or fields.get('upper_source'):
                    names={'baseline_source':'기준 배출량','upper_source':'상한'}
                    _table([{'항목':label,'제시 자료':fields[key],'확인 상태':'사용자 제시 · 원문 미검증'}
                            for key,label in names.items() if key in fields])
                for line in EVIDENCE[:2]:
                    st.caption(line)
                with st.expander('자료와 적용 범위'):
                    for item in document['source_snapshot']['sources']:
                        st.markdown(f"[{item['title']}]({item['url']})")
                    for line in result['limitations']:
                        st.caption(line)
            else:
                rows=result['tables'][title]
                if title.startswith('두 순서'):
                    _table([{key:value for key,value in row.items() if key not in ('운영 조건','단독 합−병행(kg)')} for row in rows])
                    note=' · 두 조치를 함께 돌릴 수 있다고 놓은 참고 계산입니다.' if document['work']['operation']!='joint' else ''
                    st.caption('공통 배출에서 두 번째 조치는 첫 번째 조치 후 남은 양에 적용합니다.'+note)
                else:
                    _table(rows)
                    with st.expander('기준 배출의 네 갈래'):
                        _table(result['tables']['기준 배출의 네 갈래'])
    for prompt in document['work']['questions']:
        st.caption(prompt)

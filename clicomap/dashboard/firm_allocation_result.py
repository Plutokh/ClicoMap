"""Keep grant shares, target tradeoffs, and plant-level conversion inspectable."""

import streamlit as st

from clicomap.planning.firm_allocation import DENOMINATORS,SCOPES
from clicomap.reporting.firm_allocation import GUIDANCE,n,validate_result


def _table(rows,height='auto'):
    if rows:
        st.dataframe([{key:n(value) if value is None or type(value) in (int,float) else value for key,value in row.items()}
                      for row in rows],hide_index=True,width='stretch',height=height)


def _target_comparison(rows,options):
    plans={row['방안']:{'방안':row['방안'],'NOx':'선택 가능한 조합 없음','PM2.5':'선택 가능한 조합 없음'}
           for row in options}
    for row in rows:
        stats=plans[row['방안']]
        amount=f"{n(row['감축(kg)'])}kg"
        target=row['목표(kg)']
        if target is not None:
            amount+=f' / {n(target)}kg'
        stats[row['물질']]=f"{amount} · {row['판정']}"
    return list(plans.values())


def render(result):
    validate_result(result)
    fields=result['adapter_request']['fields']
    tables=result['tables']
    st.subheader(result['title'])
    st.markdown(result['summary'])
    cap=fields.get('firm_cap')
    protection=f"{DENOMINATORS[fields['denominator']]}의 {n(fields['share'])}% 이상"
    scope=f"{fields['region_name']} · {n(fields['years'])}년 · {SCOPES[fields['scope']]} {n(fields['budget'])}원 · {protection}"
    st.caption('입력 시나리오 · '+scope+(f' · 업체당 지원 {n(cap)}원 이하' if cap is not None else ''))
    options=['보호 배분·감축 비교','목표 달성 판정','공장별 단위 환산']
    preferred={'targets':1,'normalization':2}.get(fields.get('intent'),0)
    options.insert(0,options.pop(preferred))
    for tab,title in zip(st.tabs(options),options,strict=True):
        with tab:
            if title=='공장별 단위 환산':
                _table(tables[title],height=180)
                st.caption(GUIDANCE[0])
                with st.expander('단위·적격성 근거 확인'):
                    st.caption(GUIDANCE[1])
                    for line in result['limitations']:
                        st.caption(line)
                    for item in result['document']['source_snapshot']['sources']:
                        st.markdown(f"[{item['title']}]({item['url']})")
            elif title=='목표 달성 판정':
                st.caption('예상 감축량 / 목표 감축량')
                _table(_target_comparison(tables[title],tables['보호 배분·감축 비교']))
                if result['document']['work']['questions']:
                    st.caption(result['document']['work']['questions'][-1])
            else:
                _table(tables[title])
                with st.expander('선정된 업체와 사업'):
                    _table(tables['선정된 업체와 사업'],height=180)

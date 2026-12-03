"""Display both target feasibility and each pollutant's maximum in one panel."""

import streamlit as st

from clicomap.reporting.joint_targets import case_title,effect_source,n,spend_check,validate_result


def _table(rows,height='auto'):
    if not rows:
        st.caption('비교할 물량과 감축 근거를 확인하고 있습니다.')
        return
    table=[]
    for row in rows:
        missing='—' if row.get('실행 조합')=='해당 없음' and row.get('판정')!='자료 부족으로 계산 보류' else '자료 미확보'
        table.append({key:n(value) if type(value) in (int,float) else missing if value is None else value
                      for key,value in row.items()})
    st.dataframe(table,hide_index=True,width='stretch',height=height)


def render(result,*,case_change_notice=None):
    validate_result(result)
    st.subheader(result['title'])
    if case_change_notice:
        st.caption(case_change_notice)
    st.markdown(result['summary'])
    fields=result['adapter_request']['fields']
    work=result['document']['work']
    tables=result['tables']
    has_spend_bound='budget_relation' in fields or 'budget_min' in fields
    if work['targets'] or has_spend_bound or work.get('budget_cases') or 'industry_cap' in fields:
        constraints=[*(f'{s} ≥ {n(v)}kg' for s,v in work['targets'].items())]
        if work.get('budget_cases'):
            constraints.insert(0,'예산 한도 '+', '.join(case_title(work,index) for index in range(1,len(work['budget_cases'])+1)))
            if 'budget_min' in fields:
                constraints.append('공통 최소 지출 '+n(fields['budget_min'])+'원 '+('초과' if fields.get('budget_min_relation')=='gt' else '이상'))
        elif has_spend_bound and 'budget' in fields:
            constraints.insert(0,spend_check(fields))
        if 'site_cap' in fields:
            constraints.append(f"사업장 ≤ {n(fields['site_cap'])}곳")
        if 'industry_cap' in fields:
            constraints.append(f"산업시설 ≤ {n(fields['industry_cap'])}곳")
        st.caption('입력 시나리오 · '+' · '.join(constraints))
    order=['목표별 실행 조합','후보 계수와 출처','후보별 비용과 감축 기여']
    if fields.get('review'):
        order[:2]=reversed(order[:2])
    for tab,title in zip(st.tabs(order),order,strict=True):
        with tab:
            if title=='후보 계수와 출처':
                rows=[{'후보':name,'기간':'연간' if row.get('effect_basis')=='annual' else '평가기간 누계',
                       **{s:f"{n(row['effects'][s])}kg / {effect_source(row,s)}" if row['effects'].get(s) is not None else '자료 미확보'
                          for s in work.get('species',work['targets'])},'상태':', '.join(row['gaps']) or '계산에 사용'} for name,row in work['rows'].items()]
                st.caption('계수는 단위 실행량당 kg입니다. 사용자 제시 자료는 원문을 대조하기 전까지 시나리오 입력으로 표시합니다.')
            else:
                rows=tables[title]
            _table(rows,height=180 if len(rows)>=4 else 'auto')
    if work['questions']:
        st.caption(' '.join(work['questions']))

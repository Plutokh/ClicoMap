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


def _allocation(result):
    tables = result['tables']
    work = result['document']['work']
    plan = work['plans'][0]
    chosen = tables['정책별 배분']
    st.markdown(result['summary'])
    tabs = st.tabs(['예산·기여도','예산별·단일 비교' if work.get('other') else '단일 사업과 비교','공동 배출','선택 근거','전체 경로','계산 방식'])
    with tabs[0]:
        if chosen:
            import pandas as pd
            data = pd.DataFrame(chosen)
            st.dataframe(data,hide_index=True,width='stretch',
                         column_config={'예산 비중(%)':st.column_config.ProgressColumn(
                             '예산 비중',format='%.1f%%',min_value=0,max_value=100)})
        else:
            _table(tables['후보별 선택 근거'],235)
        st.caption('이어서 “예산을 9,500만원으로”, “굴착기 최대 2대”, “버스 제외”, “NOx 최대화”처럼 변경할 수 있습니다.')
    with tabs[1]:
        _table(tables['단일 사업과 비교'])
        st.caption('단일 사업은 한 종류만 허용하고, 복수 사업 수 조건만 해제합니다. 필수 물량과 물질별 하한은 유지합니다.')
        if alternatives:=tables.get('사업별 단독 시행'):
            _table(alternatives,225)
    with tabs[2]:
        _table(tables['공동 배출'],290)
        st.caption(result['limitations'][-1])
    with tabs[3]:
        if sources:=tables.get('추가 사업 근거'):
            refs = {row['사업']:row for row in sources}
            options = sorted(refs,key=lambda name:not plan.get('quantities',{}).get(name))
            ref = refs[st.selectbox('추가 사업의 공개자료와 가정',options)]
            st.markdown(f"**공개자료**　{ref['공개자료']} · 비교 상한 {ref['참고 상한']}")
            st.caption('적용 가정　'+ref['적용 가정'])
            st.markdown('　'.join(f'[{label}]({url})' for label,url in ref['출처'].items()))
        _table(tables['후보별 선택 근거'],245)
    with tabs[4]:
        st.caption('같은 기간과 비용 범위의 단가·가용 물량·직접 감축계수가 있으면 새 사업을 대화에서 추가할 수 있습니다.')
        st.code('산업 A공장: 단위 비용 3천만원, 최대 1곳, PM10 150kg, NOx 30kg',
                language=None, wrap_lines=True)
        _table(work['review'],265)
    with tabs[5]:
        st.caption('사업별 정수 물량 x, 단가 c, 예산 B, 감축 하단 e, 시행 여부 y, 상한 U')
        cost = result['adapter_request']['fields'].get('least_cost')
        st.latex(r'\min\sum_i c_i x_i' if cost else r'\max\sum_i e_{i,'+plan['primary']+r'} x_i')
        st.latex(r'\sum_i c_i x_i\le B,\quad y_i\le x_i\le U_i y_i,\quad \sum_i e_{ip} x_i \ge T_p')
        st.caption('물질별 목표 T를 모두 충족한 뒤 동률이면 '+('감축이 큰' if cost else '지출이 적은')+' 조합을 선택합니다.')
        _table([{'조건':i['label'],'적용값':str(i['value'])+i['unit'],'근거':i['basis']} for i in result['inputs']],212)
        for limit in result['limitations']:
            st.caption(limit)


def render(result,*,case_change_notice=None):
    validate_result(result)
    st.subheader(result['title'])
    if result['adapter_request']['fields'].get('catalog_mode'):
        _allocation(result)
        return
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

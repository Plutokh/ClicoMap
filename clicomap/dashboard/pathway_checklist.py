"""Editable policy inputs with a visible value and its actual provenance."""

from urllib.parse import urlsplit

import streamlit as st

from clicomap.planning.pathway_service import fiscal_schema


SPECS = (
    ('stock','적격 재고(대·곳)',False), ('capacity','첫 달 설치 상한(대·곳)',True),
    ('lead_months','설치 준비(개월)',False), ('lag_months','효과 지연(개월)',False),
    ('ramp_months','효과 상승 시간상수(개월)',False), ('life_months','효과 수명(개월)',False),
    ('decay_annual','연 성능 저하율(%)',False), ('opex_krw','대당 첫 달 변동 관리비(원)',True),
)


def rows(request, policy, draft):
    provenance=request['provenance']
    pid=policy['id']
    overrides=set(provenance.get('checklist_user_inputs',{}).get(pid, ()))
    overrides.update(op['field'] for op in draft.get('literal_operations',{}).values()
                     if op.get('policy')==pid and 'command' not in op)
    if len(request['policies'])==1:
        overrides.update(draft.get('timing',{}))
    bounds=provenance.get('derived_delivery_bounds',{}).get(pid,{})
    specs=SPECS+((('fixed_opex_krw','대당 첫 달 고정 관리비(원)',True),) if fiscal_schema(request)>=2 else ())
    for key,label,monthly in specs:
        value=policy.get(key)
        if monthly and value:
            value=value[0]
        if value is None:
            status='미입력'
        elif key in overrides or policy['domain']=='user_design' and key in ('stock','capacity','opex_krw') or key in bounds and bounds.get(key) is False:
            status='사용자 입력'
        elif bounds.get(key) is True:
            status='예산·참고 단가로 산출'
        elif key=='life_months' and pid=='bus' and value==36:
            status='참고 자료 · 공개 장치 적용 범위'
        else:
            status='검토 가정'
        yield key,label,monthly,value,status


def render(request, draft, suffix):
    st.markdown('**후보별 실행조건 체크리스트**')
    st.caption('각 입력의 현재 출처를 표시합니다. 바꾼 값은 사용자 입력으로 적용합니다. 월별 상세값은 아래에서 확인할 수 있습니다.')
    provenance=request['provenance']
    for policy in request['policies']:
        pid=policy['id']
        with st.expander(policy['name']+' · 입력과 근거',expanded=len(request['policies'])==1):
            columns=st.columns(2)
            overrides=set(provenance.get('checklist_user_inputs',{}).get(pid,()))
            for index,(key,label,monthly,current,status) in enumerate(rows(request,policy,draft)):
                shown=current*100 if current is not None and key=='decay_annual' else current
                digits=key in ('ramp_months','decay_annual')
                coerce=float if digits else int
                with columns[index%2]:
                    updated=st.number_input(label,min_value=coerce(0),value=None if shown is None else coerce(shown),
                                            step=.1 if digits else 1,key=f'pathway_check_{suffix}_{pid}_{key}',
                                            disabled=request['schema']==5 and key in ('lag_months','ramp_months'))
                    changed=updated!=shown
                    st.caption('사용자 입력' if changed and updated is not None else '미입력' if updated is None else status)
                if updated is None:
                    raise ValueError(label+'을 입력해 주세요.')
                if not changed:
                    continue
                if monthly:
                    policy[key]=[updated]*request['months']
                else:
                    policy[key]=updated/100 if key=='decay_annual' else updated
                bounds=provenance.get('derived_delivery_bounds',{}).get(pid)
                if bounds and key in ('stock','capacity'):
                    bounds[key]=False
                overrides.add(key)
            if overrides:
                provenance.setdefault('checklist_user_inputs',{})[pid]=sorted(overrides)
            sample=next(iter(policy['effects_annual_kg'].values()))
            linked=any(value is not None for value in sample.values())
            cost_status='사용자 입력' if policy['domain']=='user_design' else '참고 자료 · 공개 지원 단가'
            effect_status='미입력' if not linked else '사용자 입력' if policy['domain']=='user_design' else '참고 자료 · 공개 계수 적용'
            st.caption('대당 설치·지원비 · '+cost_status)
            st.caption('물질별 감축계수 · '+effect_status)

    sources=provenance.get('sources',())
    if sources:
        with st.expander('참고 자료와 처리 범위'):
            st.caption('검토에 맞춘 공개 단가와 배출계수를 사용합니다. 지역의 실측 재고나 이 사업의 실적과는 별도로 표시합니다.')
            for source in sources:
                url=source.get('url','')
                if urlsplit(url).scheme in ('https','http'):
                    st.link_button(source.get('title',source.get('id','공개 자료')),url)

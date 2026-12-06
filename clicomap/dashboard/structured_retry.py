"""Let users replace missing or rejected inputs without another AI call."""

from html import escape

import streamlit as st

from clicomap.assistant.grounded_reply import turn_extraction
from clicomap.assistant.source_draft import SourceDraft
from clicomap.assistant.structured_retry import checklist, to_question


def render(state, regions, on_submit, *, outstanding_only=False, show_prompt=True):
    extraction=turn_extraction(state)
    failed=extraction.get('interpreter') in ('llm_rejected','local_fallback')
    if not (failed or state.get('clarification') or state.get('route')=='transit_demand') or state.get('route')=='pathway':
        return
    rows=checklist(state,regions)
    if not rows:
        return
    staged={item['key']:item['value'] for item in SourceDraft(state,state['route'],True).saved.get('items', ())}
    scope=f"{st.session_state.get('cw_thread_id','thread')}_{state['revision']}"
    with st.container(key='cw_retry_panel'):
        if outstanding_only:
            if show_prompt:
                st.caption(state['clarification']['prompt'])
            editor=st.popover('조건 보완하기',width='stretch')
        else:
            heading, actions=st.columns([3, 1], vertical_alignment='center')
            heading.markdown('**입력 체크리스트**')
            with actions:
                editor=st.popover('조건 직접 입력',width='stretch')
        if failed:
            st.caption('이번 문장에서 확인되지 않은 값을 직접 고칠 수 있습니다.')
        focus = set((state.get('pending_recheck') or {}).get('keys',())) if state.get('route') in ('facility_ranking','traffic_compliance','capss_basis','regional_traffic','industrial_city','corridor_restriction','carfree','school_idling','emergency_response','lez_window','freight_electrification','school_bus_transition','bus_lifecycle','delivery_moto','sweeper_transition','forklift_priority','excavator_upgrade','quarry_transport','pump_replacement','coal_transfer') and not failed else set()
        items=[]
        for spec,value,status in sorted(rows,key=lambda row: row[2] not in ('재확인 필요','미입력')):
            if focus and spec.key not in focus:
                continue
            if spec.key in staged and status!='재확인 필요':
                value,status=staged[spec.key],'보관한 입력 · 계산 대기'
            if outstanding_only and status not in ('재확인 필요','미입력','보관한 입력 · 계산 대기'):
                continue
            shown=dict(spec.options).get(value,value) if spec.options else value
            if type(shown) in (int,float):
                shown=str(shown) if spec.key=='year' else f'{shown:,.12g}'
            detail=status if value is None or status=='재확인 필요' else f'{shown} · {status}'
            if state.get('route')=='stack_mass' and value is None and status=='재확인 필요':
                detail='입력 필요'
            items.append('<li><span>'+escape(spec.label)+'</span><small>'+escape(str(detail))+'</small></li>')
        st.html('<style>.cw-retry-status{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,245px),1fr));'
                'gap:0 1rem;margin:0;padding:0;list-style:none;font-size:.81rem}.cw-retry-status li{display:flex;'
                'justify-content:space-between;gap:.55rem;align-items:baseline;border-top:1px solid #e3e7e5;padding:.3rem 0}'
                '.cw-retry-status span,.cw-retry-status small{word-break:keep-all;overflow-wrap:anywhere}'
                '.cw-retry-status small{color:#495951;text-align:right}</style>'
                '<ul class="cw-retry-status" aria-label="현재 입력 출처">'+''.join(items)+'</ul>')
    with editor:
        with st.form('cw_structured_'+scope,border=False):
            edits={}
            if state.get('route')=='stack_mass':
                st.caption('입력 항목을 아래로 내리면 교체 후 조건을 볼 수 있습니다.')
            with st.container(height=310,border=False):
                for spec,saved,status in rows:
                    initial=None if status=='재확인 필요' else saved
                    key='cw_structured_'+scope+'_'+spec.key
                    hint='현재 상태 · '+status
                    if spec.options:
                        labels=dict(spec.options)
                        values=list(labels)
                        value=st.radio(spec.label,values,key=key,index=values.index(initial) if initial in values else None,
                                       format_func=labels.__getitem__,help=hint,horizontal=True)
                    elif spec.kind=='string':
                        value=st.text_input(spec.label,value=initial or '',key=key,help=hint,max_chars=350 if spec.key=='question' else 100)
                    else:
                        number_type=int if spec.kind=='integer' else float
                        value=st.number_input(spec.label,value=None if initial is None else number_type(initial),
                                              step=number_type(spec.step),format='%d' if number_type is int else '%g',
                                              key=key,help=hint,placeholder='입력')
                    st.caption(status)
                    comparison=(initial or '') if spec.kind=='string' and not spec.options else initial
                    if value is not None and value!='' and value!=comparison:
                        edits[spec.key]=value
            if st.form_submit_button('입력값 적용',type='primary',width='stretch'):
                try:
                    question=to_question(rows,edits)
                except ValueError as error:
                    st.warning(str(error))
                else:
                    on_submit(question)

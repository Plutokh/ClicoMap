"""Visible, independent long-term budget exploration; no A/B prerequisite."""
from .evidence_notes import caption as evidence_caption
from copy import deepcopy
import pandas as pd
import streamlit as st
from clicomap.planning import long_term_candidates as engine
from clicomap.planning.documents import fingerprint
from clicomap.planning.state import update_draft
from . import planning_state


def _apply(result,capss,versions):
    mode=st.session_state.pw_mode;document=st.session_state.planning_documents[mode]
    try:
        changed=engine.apply(document['draft'],result,st.session_state.lt_selected,st.session_state.lt_destination,capss,versions)
        destination=st.session_state.lt_destination
        buffers=planning_state.preserve_active_editor()
        buffers.pop(planning_state.PACKAGES[destination],None)
        st.session_state.planning_documents[mode]=update_draft(document,changed)
        planning_state.set_from_draft(changed)
        from .planning_keys import editor_key
        st.session_state[editor_key('rp_package')]=planning_state.PACKAGES[destination]
        st.session_state['planning_purpose_'+mode]='정책 비교'
        st.session_state['regional_notice']='선택 후보를 해당 안에 저장했습니다. 다른 안은 유지했습니다. 같은 조건에서 비교해 보세요.'
    except (ValueError,KeyError,TypeError) as exc:st.session_state['lt_error']=str(exc)


def render(draft,capss,versions,*,blocked=False):
    st.subheader('예산 내 장기 정책 후보')
    evidence_caption('- 전기차 전환·산업 저감시설을 0·25·50·75·100% 조합으로 비교합니다.\n\n- 입력한 비용·환산 가정 안의 최대 감축 후보이며, 모든 정책의 최적해나 PM2.5 농도 예측은 아닙니다.\n\n- 비용은 평가기간 전체의 추가 공공 지출입니다. 비율에 선형 비례한다고 가정하며 사회적 비용·건강편익은 예산에서 차감하지 않습니다.')
    scope=fingerprint(engine.scope(draft))
    if st.session_state.get('lt_scope')!=scope:
        st.session_state['lt_scope']=scope
        st.session_state.pop('lt_result',None)
    with st.form('lt_search_form'):
        kinds=st.multiselect('탐색할 정책',list(engine.KINDS),default=list(engine.KINDS),format_func=engine.KINDS.get,key='lt_kinds')
        budget=st.number_input('탐색 예산 · 기간 전체 (백만원)',min_value=0.,max_value=1e12,value=None,step=10.,key='lt_budget')
        costs={}
        for kind,column in zip(engine.KINDS,st.columns(2)):
            costs[kind]=column.number_input(engine.KINDS[kind]+' 100% 실행 시 총공공지출 (백만원)',min_value=0.,max_value=1e12,value=None,step=10.,key='lt_cost_'+kind)
        source=st.text_input('비용 근거 또는 가정',key='lt_source',placeholder='예: 기간 전체 집행 견적, 또는 예비검토용 선형 비용 가정')
        search=st.form_submit_button('예산 내 후보 찾기',type='primary',disabled=blocked)
    config=dict(kinds=kinds,budget=budget,full_costs=costs,source=source)
    error=st.session_state.pop('lt_error',None)
    if error:st.warning(error)
    if search:
        try:st.session_state['lt_result']=engine.explore(draft,capss,config,versions)
        except (ValueError,KeyError,TypeError) as exc:st.warning(str(exc))
    result=st.session_state.get('lt_result')
    if not result:return
    stale=result['source_hash']!=engine.source_hash(draft,capss,config,versions)
    if stale:st.warning('탐색 조건이 바뀌었습니다. 다시 탐색하면 적용할 수 있습니다.')
    best=next(row for row in result['candidates'] if row['candidate_id']==result['best_id'])
    a,b=st.columns(2);a.metric('검토한 후보 중 최대 감축',f'{best["reduction_tonnes"]:,.2f} t');b.metric('추가 공공 지출',f'{best["public_outlay"]:,.1f} 백만원')
    st.write(' · '.join(engine.KINDS[key]+f' {rate:g}%' for key,rate in best['rates'].items()))
    rows=[dict(후보=row['candidate_id'],**{engine.KINDS[k]+' (%)':v for k,v in row['rates'].items()},공공지출=row['public_outlay'],감축량=row['reduction_tonnes'],예산충족=row['feasible']) for row in result['candidates']]
    st.dataframe(pd.DataFrame(rows),hide_index=True,width='stretch')
    options=[row['candidate_id'] for row in result['candidates'] if row['feasible']]
    if st.session_state.get('lt_selected') not in options:st.session_state['lt_selected']=result['best_id']
    st.selectbox('저장할 후보',options,key='lt_selected')
    st.radio('저장할 안',['A','B'],horizontal=True,key='lt_destination')
    evidence_caption('선택한 안의 기존 정책을 교체합니다. 다른 안은 유지하며 기존 직접 비용 총액은 재검토를 위해 비웁니다.')
    st.button('선택 후보를 안에 저장',on_click=_apply,args=(result,capss,versions),disabled=stale or blocked,key='lt_apply')
    st.download_button('장기 후보 비교 CSV',pd.DataFrame(rows).to_csv(index=False).encode('utf-8-sig'),file_name='clicomap-long-term-candidates.csv')
